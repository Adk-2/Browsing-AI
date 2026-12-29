"""Bounded asynchronous public HTTPS reads with robots and no automatic redirects."""

import asyncio
import codecs
import re
import threading
import zlib
from datetime import datetime, timezone
from itertools import islice
from time import perf_counter

import httpx

from knowledge.chunking import digest, normalize

from .html import extract_html
from .models import FetchResult, HTTPBudgets, ResearchFailure, failure
from .policy import origin, resolve_public
from .robots import RobotsRules, USER_AGENT, parse_robots
from .transport import PublicTransport


async def finish_close(awaitable):
    """Finish resource closure even when the caller cancels again during cleanup."""
    task=asyncio.create_task(awaitable)
    cancelled=False
    while not task.done():
        try: await asyncio.shield(task)
        except asyncio.CancelledError: cancelled=True
    task.result()
    if cancelled: raise asyncio.CancelledError


def decode_document(body,content_type):
    match=re.search(r'charset\s*=\s*["\']?([A-Za-z0-9._-]+)',content_type,re.I)
    encoding=match.group(1) if match else 'utf-8'
    try:
        encoding=codecs.lookup(encoding).name
        if encoding not in {'utf-8','ascii','iso8859-1','cp1252'}:
            raise ResearchFailure('invalid_encoding')
        return body.decode(encoding,errors='strict')
    except (LookupError,UnicodeError):
        raise ResearchFailure('invalid_encoding') from None


class PublicHTTPReader:
    def __init__(self,policy,*,budgets=None,resolver=resolve_public,network_transport=None,ssl_context=None):
        self.policy=policy
        self.budgets=budgets or HTTPBudgets()
        self.resolver,self.network_transport,self.ssl_context=resolver,network_transport,ssl_context
        self._busy=threading.Lock()
        self._last_request={}
        self._intervals={}

    async def read_batch(self,urls):
        if isinstance(urls,str): raise TypeError('Expected an iterable of URLs')
        inputs=list(islice(urls,self.budgets.max_sources+1))
        if len(inputs)>self.budgets.max_sources: raise ValueError('Public source batch limit exceeded')
        if not all(isinstance(url,str) for url in inputs): raise TypeError('URLs must be strings')
        if not inputs: return []
        if not self._busy.acquire(blocking=False): raise ResearchFailure('reader_busy')
        deadline=asyncio.get_running_loop().time()+self.budgets.overall_seconds
        client=None
        transport=None
        tasks=[]
        try:
            transport=PublicTransport(self.policy,self.budgets,resolver=self.resolver,
                                      network_transport=self.network_transport,ssl_context=self.ssl_context)
            timeout=httpx.Timeout(connect=self.budgets.connect_seconds,read=self.budgets.read_seconds,
                                  write=self.budgets.read_seconds,pool=self.budgets.connect_seconds)
            client=httpx.AsyncClient(transport=transport,trust_env=False,follow_redirects=False,timeout=timeout,
                                    headers={'User-Agent':USER_AGENT,'Accept':'text/html, text/plain;q=0.5',
                                             'Accept-Encoding':'identity'})
            semaphore=asyncio.Semaphore(self.budgets.concurrency)
            locks={origin(s.url):asyncio.Lock() for s in self.policy.sources}
            cache={}
            blocked={}
            tasks=[asyncio.create_task(self._read(url,client,semaphore,locks,cache,blocked,deadline)) for url in inputs]
            return await asyncio.gather(*tasks)
        finally:
            async def cleanup():
                for task in tasks:
                    if not task.done(): task.cancel()
                if tasks: await asyncio.gather(*tasks,return_exceptions=True)
                if client is not None: await client.aclose()
                elif transport is not None: await transport.aclose()
            try: await finish_close(cleanup())
            finally: self._busy.release()

    async def _pace(self,site):
        interval=self._intervals.get(site,self.budgets.min_origin_interval)
        remaining=self._last_request.get(site,0)+interval-perf_counter()
        if remaining>0: await asyncio.sleep(remaining)

    async def _request(self,client,url,*,robots,meta):
        site=origin(url)
        await self._pace(site)
        response=None
        try:
            request=client.build_request('GET',url)
            request.headers.pop('cookie',None)
            response=await client.send(request,stream=True,follow_redirects=False)
            meta['http_status']=response.status_code
            if 300<=response.status_code<400: raise ResearchFailure('redirect_rejected')
            if response.status_code==429: raise ResearchFailure('rate_limited')
            if response.status_code in (401,402,403):
                raise ResearchFailure('robots_denied' if robots else 'access_restricted')
            if robots and response.status_code in (404,410): return b'',response.headers
            if response.status_code!=200: raise ResearchFailure('robots_unavailable' if robots else 'http_error')
            content_type=response.headers.get('content-type','').split(';',1)[0].strip().casefold()
            if content_type!=('text/plain' if robots else 'text/html'):
                raise ResearchFailure('robots_content_type' if robots else 'unsupported_content_type')
            if not robots and any(rule in response.headers.get('x-robots-tag','').casefold()
                                  for rule in ('noindex','noarchive','nosnippet','none')):
                raise ResearchFailure('access_restricted')
            limit=self.budgets.max_robots_bytes if robots else self.budgets.max_decoded_bytes
            wire_limit=min(self.budgets.max_wire_bytes,limit) if robots else self.budgets.max_wire_bytes
            try:
                length=int(response.headers.get('content-length','0'))
                if length<0: raise ValueError
            except ValueError: raise ResearchFailure('http_error') from None
            if length>wire_limit: raise ResearchFailure('response_too_large')
            encoding=response.headers.get('content-encoding','identity').strip().casefold()
            if encoding not in {'identity','gzip'}: raise ResearchFailure('unsupported_encoding')
            decoder=zlib.decompressobj(16+zlib.MAX_WBITS) if encoding=='gzip' else None
            content=bytearray()
            async for chunk in response.aiter_raw(chunk_size=16384):
                meta['wire_bytes']=meta.get('wire_bytes',0)+len(chunk)
                if meta['wire_bytes']>wire_limit: raise ResearchFailure('response_too_large')
                try:
                    decoded=decoder.decompress(chunk,limit-len(content)+1) if decoder else chunk
                except zlib.error: raise ResearchFailure('invalid_encoding') from None
                content.extend(decoded)
                meta['decoded_bytes']=len(content)
                if len(content)>limit: raise ResearchFailure('response_too_large')
                if decoder and (decoder.unused_data or decoder.unconsumed_tail):
                    raise ResearchFailure('invalid_encoding')
            if decoder and not decoder.eof: raise ResearchFailure('invalid_encoding')
            return bytes(content),response.headers
        finally:
            self._last_request[site]=perf_counter()
            if response is not None: await finish_close(response.aclose())

    async def _rules(self,client,site,cache,blocked):
        if site in cache: return cache[site]
        meta={}
        try:
            body,headers=await self._request(client,site+'/robots.txt',robots=True,meta=meta)
            if meta['http_status'] in (404,410):
                rules=RobotsRules(interval=self.budgets.min_origin_interval,status='absent_'+str(meta['http_status']))
            else:
                try: text=body.decode('utf-8-sig',errors='strict')
                except UnicodeError: raise ResearchFailure('robots_invalid') from None
                rules=parse_robots(text,self.budgets.min_origin_interval)
            cache[site]=rules
            self._intervals[site]=rules.interval
            return rules
        except ResearchFailure as error:
            blocked[site]=error.code
            raise
        except httpx.HTTPError:
            blocked[site]='robots_unavailable'
            raise ResearchFailure('robots_unavailable') from None

    async def _read(self,url,client,semaphore,locks,cache,blocked,deadline):
        started=perf_counter()
        source=self.policy.source(url)
        if source is None:
            return FetchResult(error=failure('unauthorized_url'),duration_seconds=perf_counter()-started)
        meta={}
        robots_status='not_checked'
        try:
            async with asyncio.timeout_at(deadline):
                async with semaphore,locks[origin(url)]:
                    site=origin(url)
                    if site in blocked: raise ResearchFailure(blocked[site])
                    rules=await self._rules(client,site,cache,blocked)
                    robots_status=rules.status
                    if not rules.permits(url): raise ResearchFailure('robots_denied')
                    body,headers=await self._request(client,url,robots=False,meta=meta)
                    title,content=extract_html(decode_document(body,headers.get('content-type','')),self.budgets.max_text_bytes)
                    if asyncio.get_running_loop().time()>=deadline: raise ResearchFailure('deadline_exceeded')
                    return FetchResult(source_id=source.source_id,url=url,title=title,content=content,
                        retrieved_at=datetime.now(timezone.utc),content_hash=digest(normalize(content)),success=True,
                        duration_seconds=perf_counter()-started,robots_status=robots_status,**meta)
        except TimeoutError: code='deadline_exceeded'
        except httpx.TimeoutException: code='timeout'
        except ResearchFailure as error: code=error.code
        except httpx.HTTPError: code='network_error'
        except Exception: code='extraction_error'
        if code in {'rate_limited','access_restricted'}: blocked[origin(url)]=code
        return FetchResult(source_id=source.source_id,url=url,error=failure(code),robots_status=robots_status,
                           duration_seconds=perf_counter()-started,**meta)
