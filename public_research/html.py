"""Static main-content extraction using the standard library, without execution."""

import re
from html.parser import HTMLParser

from knowledge.chunking import normalize

from .models import ResearchFailure


SKIP={'script','style','noscript','template','nav','footer','header','aside','svg','form','iframe','object',
      'button','select','textarea'}
VOID={'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}
BLOCK={'p','div','section','article','main','h1','h2','h3','h4','li','pre','tr','br','dt','dd'}


class StaticHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]
        self.title=[]
        self.body=[]
        self.main=[]
        self.restricted=False

    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        hidden=('hidden' in attrs or attrs.get('aria-hidden','').casefold()=='true'
                or bool(re.search(r'display\s*:\s*none|visibility\s*:\s*hidden',attrs.get('style',''),re.I)))
        inherited=self.stack[-1][1] if self.stack else False
        skip=inherited or tag in SKIP or hidden or attrs.get('role','').casefold() in {
            'navigation','banner','contentinfo','complementary'}
        if (tag=='input' and attrs.get('type','').casefold()=='password'
                or any(marker in (attrs.get('id','')+' '+attrs.get('class','')).casefold()
                       for marker in ('g-recaptcha','h-captcha','cf-chl-','paywall','subscription-wall',
                                      'members-only','gated-content')) or 'data-paywall' in attrs):
            self.restricted=True
        if tag=='meta' and attrs.get('itemprop','').casefold()=='isaccessibleforfree' and attrs.get('content','').casefold()=='false':
            self.restricted=True
        if tag=='meta' and attrs.get('name','').casefold() in {'robots','browsingairesearch'}:
            if any(rule in attrs.get('content','').casefold() for rule in ('noindex','noarchive','nosnippet','none')):
                self.restricted=True
        if tag in BLOCK and not skip: self._append('\n')
        if tag not in VOID:
            self.stack.append((tag,skip))
            if len(self.stack)>256: raise ResearchFailure('extraction_error')

    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in VOID: self.handle_endtag(tag)

    def handle_endtag(self,tag):
        for index in range(len(self.stack)-1,-1,-1):
            if self.stack[index][0]==tag:
                del self.stack[index:]
                break
        if tag in BLOCK: self._append('\n')

    def _append(self,text):
        if self.stack and self.stack[-1][1]: return
        self.body.append(text)
        if any(tag in {'main','article'} for tag,_ in self.stack):
            self.main.append(text)

    def handle_data(self,data):
        if any(tag=='title' for tag,_ in self.stack):
            self.title.append(data)
        elif not any(tag=='head' for tag,_ in self.stack):
            if not any(tag=='pre' for tag,_ in self.stack):
                data=re.sub(r'\s+',' ',data)
            self._append(data)


def extract_html(text,max_text_bytes):
    parser=StaticHTML()
    parser.feed(text)
    parser.close()
    title=' '.join(''.join(parser.title).split())[:300]
    if parser.restricted or any(marker in title.casefold() for marker in ('just a moment','verify you are human','access denied')):
        raise ResearchFailure('access_restricted')
    lines=[' '.join(line.split()) for line in ''.join(parser.main or parser.body).splitlines()]
    content=normalize('\n'.join(line for line in lines if line))
    if not content: raise ResearchFailure('empty_document')
    if len(content.encode('utf-8'))>max_text_bytes: raise ResearchFailure('document_size_limit')
    return title,content
