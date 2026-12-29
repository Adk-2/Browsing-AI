"""Exact caller grants and public-address checks, independent of browser permissions."""

import asyncio
import ipaddress
import re
import socket
from urllib.parse import urlsplit

import httpx

from knowledge.models import Source

from .models import ResearchFailure


TRANSITION_NETWORKS=tuple(ipaddress.ip_network(net) for net in
                         ("64:ff9b::/96","64:ff9b:1::/48","2001::/32","2002::/16"))


def public_address(value):
    try:
        address=ipaddress.ip_address(value)
        return ("%" not in value and address.is_global and not address.is_multicast
                and not address.is_reserved and not address.is_unspecified and not address.is_loopback
                and not address.is_link_local and not address.is_private
                and not getattr(address,"ipv4_mapped",None)
                and not any(address.version==net.version and address in net for net in TRANSITION_NETWORKS))
    except ValueError:
        return False


def valid_https(url):
    if (not isinstance(url,str) or len(url)>2048 or any(c.isspace() or ord(c)<32 or ord(c)==127 for c in url)
            or any(c in url for c in ("\\","#"))):
        return False
    try:
        parts=urlsplit(url)
        host=parts.hostname
        if (parts.scheme!="https" or parts.username is not None or parts.password is not None
                or parts.port not in (None,443) or not host or parts.netloc not in {host,host+':443'}
                or not host.isascii() or host.endswith('.') or '%' in host):
            return False
        if host.endswith((".localhost",".local",".internal",".home.arpa",".onion")) or host=="localhost":
            return False
        labels=host.split('.')
        if len(labels)<2 or not re.fullmatch(r"[a-z]{2,63}",labels[-1]):
            return False
        if any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",label) for label in labels):
            return False
        return not re.search(r"%(?![0-9A-Fa-f]{2})",parts.path+parts.query)
    except ValueError:
        return False


class PublicPolicy:
    def __init__(self,approved_sources=None,*,restrictions_reviewed=False):
        entries=approved_sources or {}
        if entries and restrictions_reviewed is not True:
            raise ValueError("Source approval requires explicit review of applicable website restrictions")
        self.sources=tuple(Source(source_id=key,url=value) for key,value in entries.items())
        if len(self.sources)>8 or any(not valid_https(s.url) for s in self.sources):
            raise ValueError("Approved sources must be exact public DNS-name HTTPS URLs on port 443")
        self._by_url={s.url:s for s in self.sources}
        canonical={str(httpx.URL(s.url)) for s in self.sources}
        if len(self._by_url)!=len(self.sources) or len(canonical)!=len(self.sources):
            raise ValueError("Each approved source needs a distinct URL")
        self.robots_urls=frozenset(origin(s.url)+"/robots.txt" for s in self.sources)
        self._requests=canonical | {str(httpx.URL(url)) for url in self.robots_urls}

    def source(self,url):
        return self._by_url.get(url) if isinstance(url,str) and valid_https(url) else None

    def request_allowed(self,url):
        return valid_https(url) and url in self._requests


def origin(url):
    parts=urlsplit(url)
    return "https://"+parts.hostname  # Explicit :443 is the same pacing/robots origin.


async def resolve_public(host):
    """OS resolution is off the event loop; callers apply their DNS/deadline timeout."""
    try:
        records=await asyncio.get_running_loop().getaddrinfo(host,443,type=socket.SOCK_STREAM)
        addresses=tuple(dict.fromkeys(record[4][0] for record in records))
    except OSError:
        raise ResearchFailure("dns_failed") from None
    return addresses
