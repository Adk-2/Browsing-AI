"""Pin vetted numeric addresses while retaining HTTPS Host/SNI verification."""

import asyncio
import ipaddress
import ssl

import httpx

from .models import ResearchFailure
from .policy import public_address, resolve_public


class PublicTransport(httpx.AsyncBaseTransport):
    def __init__(self,policy,budgets,*,resolver=resolve_public,network_transport=None,ssl_context=None):
        context=ssl_context or ssl.create_default_context()
        if not isinstance(context,ssl.SSLContext) or context.verify_mode!=ssl.CERT_REQUIRED or not context.check_hostname:
            raise ValueError("Public HTTPS requires certificate and hostname verification")
        self.policy,self.budgets,self.resolver=policy,budgets,resolver
        # No authority-sharing TLS reuse when two approved names resolve to one IP.
        self.network=network_transport or httpx.AsyncHTTPTransport(verify=context,trust_env=False,retries=0,
            limits=httpx.Limits(max_connections=budgets.concurrency,max_keepalive_connections=0))

    async def handle_async_request(self,request):
        url=str(request.url)
        if request.method!="GET" or not self.policy.request_allowed(url):
            raise ResearchFailure("unauthorized_url")
        try:
            addresses=await asyncio.wait_for(self.resolver(request.url.host),self.budgets.connect_seconds)
        except TimeoutError:
            raise ResearchFailure("timeout") from None
        except OSError:
            raise ResearchFailure("dns_failed") from None
        if not addresses or len(addresses)>64 or not all(public_address(value) for value in addresses):
            raise ResearchFailure("destination_rejected")
        headers=dict(request.headers)
        for name in ("cookie","authorization","proxy-authorization"):
            headers.pop(name,None)
        headers["host"]=request.url.netloc.decode('ascii')
        address=min(addresses,key=lambda value:ipaddress.ip_address(value).version)
        pinned=httpx.Request("GET",request.url.copy_with(host=address),headers=headers,
                             extensions={**request.extensions,"sni_hostname":request.url.host})
        return await self.network.handle_async_request(pinned)

    async def aclose(self):
        await self.network.aclose()
