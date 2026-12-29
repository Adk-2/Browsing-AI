"""Actual loopback HTTP server for frontend integration, with owned resource cleanup."""

import socket
import threading
from contextlib import contextmanager

import uvicorn


class DisconnectOnce:
    """Test-only real HTTP stream truncation; never fabricates a progress frame."""

    def __init__(self, app):
        self.app = app
        self.drop_kind = None
        self.dropped = threading.Event()

    async def __call__(self, scope, receive, send):
        async def network_send(message):
            await send(message)
            if (self.drop_kind and scope.get("path", "").endswith("/events")
                    and message["type"] == "http.response.body"
                    and ("event: " + self.drop_kind + "\n").encode() in message.get("body", b"")):
                self.drop_kind = None
                self.dropped.set()
                raise ConnectionResetError("Test-only real progress connection interruption")

        await self.app(scope, receive, network_send)


@contextmanager
def web_server(app):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    port = listener.getsockname()[1]
    ready = threading.Event()

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            ready.set()

    server = Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="critical",
                                   access_log=False, proxy_headers=False, timeout_graceful_shutdown=3))
    thread = threading.Thread(target=lambda: server.run(sockets=[listener]), name="web-integration-http")
    thread.start()
    try:
        if not ready.wait(15) or not server.started:
            raise RuntimeError("Local test HTTP server did not start")
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=40)
        listener.close()
        if thread.is_alive():
            raise RuntimeError("Local test HTTP server did not stop")
        application = app if hasattr(app, "state") else app.app
        manager = application.state.job_manager
        if manager.worker_alive or manager.stream_count:
            raise RuntimeError("Local test job worker or progress subscription leaked")
