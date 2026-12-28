"""Controlled synthetic HTML server and static, independently authored qrels."""

import json
import threading
from contextlib import contextmanager
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from .models import Source
from .policy import StoragePolicy


FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "knowledge"


def corpus_documents():
    return json.loads((FIXTURES / "corpus.json").read_text(encoding="utf-8"))


def evaluation_questions():
    return json.loads((FIXTURES / "questions.json").read_text(encoding="utf-8"))


@contextmanager
def corpus_server(documents=None):
    documents = documents if documents is not None else corpus_documents()
    pages = {"/" + item["source_id"]: item for item in documents}
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            requests.append(self.path)
            item = pages.get(self.path)
            if item is None:
                self.send_error(404)
                return
            body = (f"<!doctype html><html><head><title>{escape(item['title'])}</title></head>"
                    f"<body><article>{escape(item['text'])}</article></body></html>").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, name="knowledge-fixture-http")
    thread.start()
    sources = [Source(source_id=item["source_id"], url=f"http://127.0.0.1:{server.server_port}/{item['source_id']}")
               for item in documents]
    try:
        yield SimpleNamespace(sources=sources, policy=StoragePolicy({s.source_id: s.url for s in sources}),
                              requests=requests, pages=pages)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
