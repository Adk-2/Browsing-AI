"""Exercise actual localhost HTTP endpoints with offline decisions and a temp DB."""

import json
import socket
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

import uvicorn

from api.main import create_app


def request_json(base_url, method, path, payload=None):
    """Use loopback directly, bypassing environment-configured HTTP proxies."""
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(base_url + path, data=data, method=method,
                      headers={"Content-Type": "application/json"})
    opener = build_opener(ProxyHandler({}))
    try:
        response = opener.open(request, timeout=30)
    except HTTPError as error:
        response = error  # Expected 4xx responses still contain useful safe JSON.
    with response:
        return response.status, json.load(response)


def demonstrate(base_url):
    """Check every endpoint, pagination and safe rejection over real HTTP."""
    results = []

    def check(method, path, expected_status, payload=None):
        status, body = request_json(base_url, method, path, payload)
        if status != expected_status:
            raise RuntimeError("Local endpoint demonstration returned an unexpected status")
        results.append({"method": method, "path": path, "http_status": status, "body": body})
        return body

    health = check("GET", "/health", 200)
    if health["model_mode"] != "offline":
        raise RuntimeError("Demonstration must stay offline")
    task = check("POST", "/tasks", 201, {"query": "Milestone 10"})
    if task["status"] != "completed":
        raise RuntimeError("Local fixture completion was not verified")
    task_id = task["task_id"]
    check("GET", "/tasks?limit=1&offset=0", 200)
    check("GET", "/tasks?limit=1&offset=1", 200)
    check("GET", f"/tasks/{task_id}", 200)
    actions = check("GET", f"/tasks/{task_id}/actions", 200)
    if [item["tool_name"] for item in actions["items"]] != ["fill", "click"]:
        raise RuntimeError("Local action history was not verified")
    check("POST", "/tasks", 422, {"query": "https://unauthorized.invalid/"})
    check("GET", f"/tasks/{uuid4()}", 404)
    serialized = json.dumps(results)
    for private in ("Milestone 10", "Results for:", "https://unauthorized.invalid/", "arguments"):
        if private in serialized:
            raise RuntimeError("Local demonstration exposed unexpected raw data")
    return results


def main() -> None:
    """Start one temporary loopback server, demonstrate it, then shut it down."""
    with TemporaryDirectory() as temporary, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        app = create_app(Path(temporary) / "demo.sqlite3", model_mode="offline")
        server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=port, workers=1, proxy_headers=False,
            access_log=False, log_level="error", ws="none",
        ))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]},
                                  name="local-api-demo")
        thread.start()
        try:
            deadline = time.perf_counter() + 10
            while not server.started:
                if not thread.is_alive() or time.perf_counter() >= deadline:
                    raise RuntimeError("Local demonstration server did not start")
                time.sleep(0.01)
            started = time.perf_counter()
            results = demonstrate(f"http://127.0.0.1:{port}")
            print(json.dumps({"model_mode": "offline", "live_api_calls": 0,
                              "elapsed_seconds": time.perf_counter() - started,
                              "requests": results}, indent=2))
        finally:
            server.should_exit = True
            thread.join(timeout=35)
            if thread.is_alive():
                raise RuntimeError("Local demonstration server did not stop promptly")


if __name__ == "__main__":
    main()
