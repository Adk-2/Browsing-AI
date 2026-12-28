"""Real localhost SSE: live progress, heartbeat, disconnect, reconnect and cleanup."""

import json
import socket
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import ProxyHandler, Request, build_opener

import uvicorn

from api.jobs import JobConfig
from api.main import create_app
from api.service import OfflineModel
from api_demo import request_json


def open_events(base_url, job_id, cursor=None):
    headers = {"Accept": "text/event-stream"}
    if cursor is not None:
        headers["Last-Event-ID"] = str(cursor)
    return build_opener(ProxyHandler({})).open(
        Request(f"{base_url}/jobs/{job_id}/events", headers=headers), timeout=15,
    )


def read_frames(response):
    """Yield one SSE frame at each blank line as bytes arrive over the socket."""
    frame = {}
    for raw in response:
        line = raw.decode("utf-8").rstrip("\r\n")
        if not line:
            if frame:
                yield frame
            frame = {}
        elif line.startswith("id: "):
            frame["event_id"] = int(line[4:])
        elif line.startswith("event: "):
            frame["kind"] = line[7:]
        elif line.startswith("data: "):
            frame["data"] = json.loads(line[6:])


def demonstrate(base_url, manager, release):
    trace = []
    statuses = []
    started = time.perf_counter()

    def check(method, path, expected, payload=None):
        status, body = request_json(base_url, method, path, payload)
        if status != expected:
            raise RuntimeError("Unexpected local job endpoint result")
        statuses.append({"method": method, "path": path, "status": status})
        return body

    accepted = check("POST", "/jobs", 202, {"query": "Milestone 11"})
    job_id = accepted["job_id"]
    cursor = 0
    heartbeat_count = 0
    model_waiting = False

    def record(frame):
        nonlocal cursor, heartbeat_count
        if frame["kind"] == "heartbeat":
            heartbeat_count += 1
            return
        cursor = frame["event_id"]
        data = frame["data"]
        trace.append({"event_id": cursor, "kind": frame["kind"], "state": data["state"],
                      "timestamp": data["timestamp"],
                      "elapsed_seconds": time.perf_counter() - started})

    with open_events(base_url, job_id) as stream:
        for frame in read_frames(stream):
            record(frame)
            if frame["kind"] == "model_request":
                model_waiting = True
            if frame["kind"] == "heartbeat" and model_waiting:
                break  # The actual model call is held so the stream becomes idle.
        pending = check("POST", "/jobs", 202, {"query": "Pending secret query"})
        check("POST", "/jobs", 429, {"query": "excess"})
        check("POST", f"/jobs/{pending['job_id']}/cancel", 200)
        check("POST", f"/jobs/{job_id}/cancel", 409)
    # A disconnected SSE client must neither pin metadata nor cancel execution.
    with manager.changed:
        if not manager.changed.wait_for(lambda: manager.stream_count == 0, timeout=5):
            raise RuntimeError("Disconnected stream was not cleaned up")
    running = check("GET", f"/jobs/{job_id}", 200)
    if running["state"] != "running":
        raise RuntimeError("Stream disconnect changed the underlying job")
    reconnect_cursor = cursor
    with open_events(base_url, job_id, cursor) as stream:
        release.set()
        for frame in read_frames(stream):
            record(frame)
    final = check("GET", f"/jobs/{job_id}", 200)
    if final["state"] != "completed" or trace[-1]["kind"] != "completed":
        raise RuntimeError("Background completion was not independently verified")
    task = check("GET", f"/tasks/{final['task_id']}", 200)
    actions = check("GET", f"/tasks/{final['task_id']}/actions", 200)
    if task["status"] != "completed" or [a["tool_name"] for a in actions["items"]] != ["fill", "click"]:
        raise RuntimeError("Persistent history did not match the completed job")
    ids = [event["event_id"] for event in trace]
    if ids != list(range(1, final["last_event_id"] + 1)):
        raise RuntimeError("Reconnect lost or duplicated retained events")
    with open_events(base_url, job_id, cursor) as caught_up:
        if caught_up.status != 204:
            raise RuntimeError("Caught-up terminal reconnect did not close")
    output = {
        "job_id": job_id, "task_id": final["task_id"], "model_mode": "offline", "live_api_calls": 0,
        "heartbeat_count": heartbeat_count, "reconnect_after_event": reconnect_cursor,
        "disconnect_preserved_running_job": True, "active_streams_after_completion": manager.stream_count,
        "elapsed_seconds": time.perf_counter() - started, "requests": statuses, "execution_trace": trace,
    }
    serialized = json.dumps(output)
    for forbidden in ("Milestone 11", "Pending secret query", "Results for:", "arguments", "reasoning"):
        if forbidden in serialized:
            raise RuntimeError("Unexpected raw data in public trace")
    return output


def main():
    release = threading.Event()

    class GatedOfflineModel(OfflineModel):
        def chat(self, **kwargs):
            if not release.wait(12):
                raise RuntimeError("Local demonstration gate timed out")
            return super().chat(**kwargs)

    with TemporaryDirectory() as temporary, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        app = create_app(
            Path(temporary) / "demo.sqlite3", model_mode="offline", client_factory=GatedOfflineModel,
            job_config=JobConfig(max_queue_size=1, heartbeat_seconds=0.1),
        )
        server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=port, workers=1, proxy_headers=False,
            access_log=False, log_level="error", ws="none",
        ))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, name="local-job-demo")
        thread.start()
        try:
            deadline = time.perf_counter() + 10
            while not server.started:
                if not thread.is_alive() or time.perf_counter() >= deadline:
                    raise RuntimeError("Local job demo server did not start")
                time.sleep(0.01)  # Startup readiness only; execution synchronization uses events.
            print(json.dumps(demonstrate(f"http://127.0.0.1:{port}", app.state.job_manager, release), indent=2))
        finally:
            release.set()
            server.should_exit = True
            thread.join(timeout=30)
            if thread.is_alive():
                raise RuntimeError("Local job demo server did not shut down")
        if app.state.job_manager.worker_alive:
            raise RuntimeError("Lifecycle did not stop the background worker")


if __name__ == "__main__":
    main()
