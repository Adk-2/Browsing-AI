"""Controlled loopback-only HTTP pages shared by async tests and the benchmark."""

import socket
import threading
import time
from contextlib import contextmanager
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


class LocalFixture:
    """Track overlapping HTTP handlers without involving any Playwright objects."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.active = 0
        self.peak_active = 0
        self.requests: list[str] = []
        self.started = threading.Event()
        self.base_url = ""

    def url(self, path: str) -> str:
        return self.base_url + path

    def reset(self) -> None:
        """Clear counters between measurements, after all responses complete."""
        with self.lock:
            if self.active:
                raise RuntimeError("Cannot reset while a handler is active")
            self.peak_active = 0
            self.requests.clear()
            self.started.clear()


@contextmanager
def local_http_fixture():
    """Bind an OS-selected port on 127.0.0.1 and join all threads on exit."""
    fixture = LocalFixture()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args) -> None:
            pass  # No request URLs or browser errors are printed.

        def do_GET(self) -> None:
            with fixture.lock:
                fixture.requests.append(self.path)
                fixture.active += 1
                fixture.peak_active = max(fixture.peak_active, fixture.active)
                fixture.started.set()
            try:
                parts = urlsplit(self.path)
                query = parse_qs(parts.query)
                delay = min(3.0, max(0.0, float(query.get("delay", ["0"])[0])))
                time.sleep(delay)  # Only this HTTP handler sleeps, never the event loop.
                if parts.path == "/disconnect":
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.connection.close()
                    return
                if parts.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", query.get("target", ["/target"])[0])
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 503 if parts.path == "/unavailable" else 200
                name = escape(parts.path.strip("/"))
                extra = ""
                if parts.path == "/subresources":
                    extra = '<img src="/blocked-image"><iframe src="/blocked-frame"></iframe>'
                body = (
                    f"<!doctype html><html><head><title>Fixture {name}</title></head>"
                    f"<body><h1>Research {name}</h1><p>Controlled local content.</p>"
                    f"{extra}</body></html>"
                ).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass  # Expected when a timeout/cancellation closes the browser page.
            finally:
                with fixture.lock:
                    fixture.active -= 1

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    fixture.base_url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, name="local-http-fixture")
    thread.start()
    try:
        yield fixture
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
