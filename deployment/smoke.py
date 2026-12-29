"""Actual container-local HTTP and browser smoke checks; sanitized JSON output only."""

import argparse
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import UUID


BASE = "http://127.0.0.1:8000"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(path, payload=None, *, headers=None, expected=200):
    options = {"Content-Type": "application/json", **(headers or {})}
    request = urllib.request.Request(BASE + path, data=json.dumps(payload).encode() if payload is not None else None,
                                     headers=options)
    try:
        response = OPENER.open(request, timeout=35)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        assert response.status == expected, "Unexpected local smoke response status"
        data = json.load(response)
        assert response.headers.get("X-Request-ID"), "Missing correlation header"
    return data


def frames(job):
    with OPENER.open(BASE + f"/jobs/{job}/events", timeout=35) as response:
        assert response.status == 200
        for raw in response:
            if raw.startswith(b"data: "):
                item = json.loads(raw[6:])
                if "event_id" in item:
                    yield item


def no_browser_children():
    if not Path("/proc").is_dir():
        return True
    names = {"chrome", "chromium", "headless_shell", "chrome-headless"}
    for path in Path("/proc").glob("[0-9]*/comm"):
        try:
            if path.read_text().strip() in names:
                return False
        except (OSError, ProcessLookupError):
            pass
    return True


def image_check():
    from playwright.sync_api import sync_playwright
    from importlib.metadata import version

    assert os.getuid() == 10001 and Path("/data").stat().st_uid == 10001
    assert os.getenv("WEBWEAVER_BROWSER") == "chromium"
    for name in (".env", ".git", ".local", ".venv", "frontend/node_modules", "tests/test_api.py"):
        assert not (Path("/app") / name).exists(), "Unexpected development/private artifact"
    assert Path("/app/frontend/dist/index.html").is_file()
    with sync_playwright() as playwright:
        assert Path(playwright.chromium.executable_path).is_file()
    return {"uid": os.getuid(), "owned_data": True, "playwright": version("playwright"), "browser": "bundled_chromium"}


def exercise():
    identity = image_check()
    assert call("/health")["model_mode"] == "offline"
    assert call("/diagnostics/ready")["ready"] is True
    with OPENER.open(BASE, timeout=5) as response:
        assert response.status == 200 and b"/assets/" in response.read()
    assert call("/research/collections")["generation_enabled"] is False
    before = set(Path("/tmp").glob("webweaver-research-*"))
    result = call("/research/query", {"question": "battery backup"})["result"]
    assert result["status"] == "completed" and result["model_calls"] == 0
    assert result["answer"]["quotes"] and result["references"]
    assert result["answer"]["quotes"][0]["citation_ids"][0] == result["references"][0]["citation_id"]
    assert call("/research/query", {"question": "lunar launch code"})["result"]["status"] == "abstained"
    assert before == set(Path("/tmp").glob("webweaver-research-*"))
    call("/research/query", {"question": "battery", "url": "https://unapproved.invalid"}, expected=422)
    call("/health", headers={"Origin": "https://unapproved.invalid"}, expected=403)
    call("/health", headers={"Host": "bridge.invalid", "X-Forwarded-For": "127.0.0.1"}, expected=403)
    job = call("/jobs", {"query": "Container smoke"}, expected=202)["job_id"]
    events = list(frames(job))
    assert [e["event_id"] for e in events] == sorted({e["event_id"] for e in events})
    assert {"queued", "running", "browser_ready", "action_finished", "resources_closed", "completed"} <= {e["kind"] for e in events}
    snapshot = call(f"/jobs/{job}")
    assert snapshot["state"] == "completed"
    task_id = snapshot["task_id"]
    task = call(f"/tasks/{task_id}")
    assert task["goal"] == "Search [REDACTED]" and task["token_usage"]["total_tokens"] == 0
    assert len(call(f"/tasks/{task_id}/actions")["items"]) == 2
    deadline = time.monotonic() + 5
    while not no_browser_children() and time.monotonic() < deadline:
        time.sleep(.1)
    assert no_browser_children(), "Browser children remain after resource closure"
    metrics = call("/diagnostics/metrics")
    assert any(row["outcome"] == "completed" for row in metrics["jobs"])
    assert metrics["model_usage"]["offline"]["tokens"] == 0
    return {**identity, "task_id": task_id, "job_id": job, "sse_events": len(events), "research": "completed",
            "abstention": "passed", "boundary_checks": "passed", "temporary_corpus_removed": True,
            "browser_children_closed": True, "llm_tokens": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("exercise", "history", "enqueue", "follow", "identity"))
    parser.add_argument("--id")
    args = parser.parse_args()
    if args.mode in {"history", "follow"}:
        args.id = str(UUID(args.id))
    if args.mode == "exercise":
        result = exercise()
    elif args.mode == "identity":
        result = image_check()
    elif args.mode == "history":
        task = call(f"/tasks/{args.id}")
        assert task["status"] == "completed"
        result = {"persistent_history": True, "task_id": args.id}
    elif args.mode == "enqueue":
        job = call("/jobs", {"query": "Graceful shutdown"}, expected=202)["job_id"]
        deadline = time.monotonic() + 10
        while call(f"/jobs/{job}")["state"] == "queued" and time.monotonic() < deadline:
            time.sleep(.05)
        assert call(f"/jobs/{job}")["state"] == "running"
        result = {"job_id": job, "state": "running"}
    else:
        count = 0
        for event in frames(args.id):
            if count == 0:
                print(json.dumps({"stream_open": True}), flush=True)
            count += 1
        result = {"stream_closed": True, "events": count}
    print(json.dumps(result, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
