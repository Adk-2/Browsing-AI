"""Bounded robots groups, longest rules and conservative origin pacing."""

import fnmatch
import math
from dataclasses import dataclass
from urllib.parse import urlsplit

from .models import ResearchFailure


PRODUCT="BrowsingAIResearch"
USER_AGENT=PRODUCT+"/0.1 (read-only approved technical research)"
UNRESERVED=frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")


def path_octets(value):
    output=[]
    i=0
    while i<len(value):
        c=value[i]
        if c=='%':
            if i+2>=len(value):
                raise ResearchFailure('robots_invalid')
            try: byte=int(value[i+1:i+3],16)
            except ValueError: raise ResearchFailure('robots_invalid') from None
            output.append(chr(byte) if chr(byte) in UNRESERVED else '%'+format(byte,'02X'))
            i+=3
        else:
            output.append(c if ord(c)<128 else ''.join('%'+format(b,'02X') for b in c.encode('utf-8')))
            i+=1
    return ''.join(output)


@dataclass(frozen=True)
class RobotsRules:
    rules: tuple[tuple[str,bool],...]=()
    interval: float=1.0
    status: str="rules_loaded"

    def permits(self,url):
        parts=urlsplit(url)
        target=path_octets((parts.path or '/')+('?' + parts.query if parts.query else ''))
        matches=[]
        for path,allow in self.rules:
            anchored=path.endswith('$')
            pattern=path[:-1] if anchored else path
            # Only '*' is a wildcard. '?' and brackets in paths remain literal.
            glob=''.join({'?':'[?]','[':'[[]',']':'[]]'}.get(c,c) for c in pattern)
            if not anchored: glob+='*'
            if fnmatch.fnmatchcase(target,glob):
                matches.append((len(path.replace('*','').rstrip('$')),allow))
        return max(matches,default=(0,True))[1]  # Equal specificity favors Allow.


def parse_robots(text,min_interval):
    groups=[]
    agents,rules,delays=[],[],[]
    seen_directive=False
    for raw in text.lstrip('\ufeff').splitlines():
        line=raw.split('#',1)[0].strip()
        if not line: continue
        if ':' not in line: raise ResearchFailure('robots_invalid')
        key,value=(part.strip() for part in line.split(':',1))
        key=key.casefold()
        if key=='user-agent':
            if seen_directive:
                groups.append((agents,rules,delays))
                agents,rules,delays=[],[],[]
                seen_directive=False
            if not value or len(value)>128 or ('*' in value and value!='*'):
                raise ResearchFailure('robots_invalid')
            agents.append(value.casefold())
        elif key in {'allow','disallow','crawl-delay','request-rate'}:
            if not agents: raise ResearchFailure('robots_invalid')
            seen_directive=True
            if key in {'allow','disallow'}:
                if value:
                    if not value.startswith('/') or len(value)>1024 or any(c.isspace() for c in value):
                        raise ResearchFailure('robots_invalid')
                    rules.append((path_octets(value),key=='allow'))
            else:
                try:
                    # A full rate-window gap is deliberately slower than N requests/window.
                    delay=float(value) if key=='crawl-delay' else float(value.split('/')[1])
                    if key=='request-rate' and (len(value.split('/'))!=2 or int(value.split('/')[0])<1): raise ValueError
                    if key=='request-rate' and delay<=0: raise ValueError
                    if not math.isfinite(delay) or delay<0 or delay>86400: raise ValueError
                    delays.append(delay)
                except (ValueError,IndexError): raise ResearchFailure('robots_invalid') from None
        # Sitemap/Host and unrelated extension records do not authorize extra requests.
        if sum(len(g[1]) for g in groups)+len(rules)>1000 or len(groups)>100:
            raise ResearchFailure('robots_invalid')
    groups.append((agents,rules,delays))
    scored=[(max((len(a) for a in agents if a!='*' and a in PRODUCT.casefold()),default=0),agents,rules,delays)
            for agents,rules,delays in groups]
    specificity=max((g[0] for g in scored),default=0)
    selected=[g for g in scored if g[0]==specificity and (specificity>0 or '*' in g[1])]
    combined=tuple(rule for _,_,rules,_ in selected for rule in rules)
    interval=max([min_interval,*[delay for _,_,_,delays in selected for delay in delays]])
    return RobotsRules(combined,interval)
