"""Controlled in-memory browser and scripted native responses. No external effects."""

from types import SimpleNamespace

from llm import LLMResponse


SYNTHETIC_SECRET="SYNTHETIC_PRIVATE_CANARY_16"


def tool(name,arguments,identifier="scripted-call"):
    return SimpleNamespace(id=identifier,function=SimpleNamespace(name=name,arguments=arguments))


def response(calls=(),content=None):
    return LLMResponse(content=content,tool_calls=tuple(calls),usage={
        "prompt_tokens":10,"completion_tokens":5,"total_tokens":15},latency_ms=0)


class ControlledBrowser:
    """Implements the engine interface only for local reversible search fixtures."""

    def __init__(self,text="Controlled local page",on_fill=None):
        self.text=text
        self.query=""
        self.result=""
        self.executed=[]
        self.observed=[]
        self.on_fill=on_fill

    def read_page(self):
        self.observed.append('read_page')
        return self.text+'\n'+self.result

    def get_links(self):
        self.observed.append('get_links')
        return []

    def describe_interactive_elements(self):
        self.observed.append('describe_interactive_elements')
        return []

    def navigate(self,url):
        self.executed.append(('navigate',url))
        return {'timed_out':False,'final_url':url,'title':'Controlled fixture','status_code':None}

    def fill(self,selector,text):
        self.executed.append(('fill',selector))
        self.query=text
        if self.on_fill: self.on_fill()
        return True

    def click(self,selector):
        self.executed.append(('click',selector))
        self.result='Results for: '+self.query
        return True
