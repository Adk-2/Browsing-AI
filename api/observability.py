"""Bounded metadata-only diagnostics. No payloads, dynamic labels or remote exporter."""

import json
import logging
import math
import re
import threading
from collections import deque
from contextvars import ContextVar
from datetime import datetime, timezone
from time import perf_counter
from uuid import UUID, uuid4

from starlette.datastructures import MutableHeaders


request_id = ContextVar("webweaver_request_id", default=None)
job_id = ContextVar("webweaver_job_id", default=None)
BUCKETS = (.005, .025, .1, .5, 2., 10., 60., float("inf"))
NODES = {"ingest", "setup", "retrieve", "prepare_context", "construct_answer", "validate_output", "finalize", "framework_stop"}
OUTCOMES = {"ok", "invalid", "blocked", "error", "finalized"}
LOGGER = logging.getLogger("webweaver.metadata")


def configure_logs():
    if not LOGGER.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        LOGGER.addHandler(handler)
    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False


def identifier(value):
    try:
        return str(UUID(str(value))) if value is not None else None
    except (ValueError, TypeError, AttributeError):
        return None


def number(value):
    return min(float(value), 2**53) if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0 else 0.


def route_name(path):
    fixed = {"/": "workspace", "/health": "health", "/research/query": "research_query",
             "/research/collections": "collections", "/tasks": "tasks", "/jobs": "jobs",
             "/diagnostics/metrics": "metrics", "/diagnostics/ready": "ready"}
    if path in fixed:
        return fixed[path], None, None
    if path.startswith("/assets/"):
        return "assets", None, None
    match = re.fullmatch(r"/(jobs|tasks)/([0-9a-fA-F-]{36})(/events|/cancel|/actions)?", path)
    if match and identifier(match[2]):
        kind, value, suffix = match.groups()
        allowed = {("jobs", None): "job", ("jobs", "/events"): "job_events",
                   ("jobs", "/cancel"): "job_cancel", ("tasks", None): "task",
                   ("tasks", "/actions"): "actions"}
        if (kind, suffix) in allowed:
            return allowed[kind, suffix], value if kind == "jobs" else None, value if kind == "tasks" else None
    return "unknown", None, None


class Histogram:
    def __init__(self):
        self.count = 0
        self.total = 0.
        self.buckets = [0] * len(BUCKETS)

    def observe(self, value):
        value = number(value)
        self.count = min(self.count + 1, 2**53)
        self.total = min(self.total + value, 2**53)
        for index, limit in enumerate(BUCKETS):
            if value <= limit:
                self.buckets[index] = min(self.buckets[index] + 1, 2**53)
                break

    def snapshot(self):
        return {"count": self.count, "sum_seconds": round(self.total, 6), "buckets": list(self.buckets)}


class Telemetry:
    def __init__(self):
        self.lock = threading.Lock()
        self.records = deque(maxlen=256)
        self.requests, self.jobs, self.stages, self.models = {}, {}, {}, {}

    def emit(self, event, **fields):
        # All call sites below construct fixed schemas; arbitrary dictionaries never enter here.
        record = {"event": event, "timestamp": datetime.now(timezone.utc).isoformat(), **fields}
        with self.lock:
            self.records.append(record)
        try:
            LOGGER.info(json.dumps(record, separators=(",", ":"), allow_nan=False))
        except Exception:
            pass  # Diagnostic failure must not change execution or streaming.

    def request(self, route, method, status, duration, first_byte, completed, correlation, job=None, task=None):
        method = method if method in {"GET", "POST"} else "OTHER"
        group = f"{status // 100}xx" if 100 <= status <= 599 else "none"
        with self.lock:
            histogram = self.requests.setdefault((route, method, group), Histogram())
            histogram.observe(duration)
        self.emit("request", request_id=identifier(correlation), job_id=identifier(job), task_id=identifier(task),
                  route=route, method=method, status=status, complete=completed,
                  duration_seconds=round(number(duration), 6), first_byte_seconds=round(number(first_byte), 6))

    def job_finished(self, *, outcome, duration, running, correlation, job, task, code):
        outcome = outcome if outcome in {"completed", "failed", "cancelled"} else "failed"
        code = code if code in {None, "task_busy", "task_failed", "storage_unavailable", "model_not_configured",
                               "browser_failed", "internal_error"} else "internal_error"
        with self.lock:
            self.jobs.setdefault(outcome, Histogram()).observe(duration)
        self.emit("job_finished", request_id=identifier(correlation), job_id=identifier(job), task_id=identifier(task),
                  outcome=outcome, code=code, duration_seconds=round(number(duration), 6),
                  running_seconds=round(number(running), 6))

    def job_queued(self, correlation, job):
        self.emit("job_queued", request_id=identifier(correlation), job_id=identifier(job))

    def research_stage(self, node, outcome, code, duration, run):
        from research_workflow.operations import SAFE_CODES

        node = node if node in NODES else "setup"
        outcome = outcome if outcome in OUTCOMES else "error"
        code = code if code in SAFE_CODES or code in {"public_fetch_failed", "research_unavailable"} else "workflow_error"
        with self.lock:
            self.stages.setdefault((node, outcome), Histogram()).observe(duration)
        self.emit("research_stage", request_id=identifier(request_id.get()), run_id=identifier(run),
                  node=node, outcome=outcome, code=code, duration_seconds=round(number(duration), 6))

    def model_usage(self, *, mode, calls, tokens, task=None):
        mode = mode if mode in {"offline", "live", "research_offline"} else "offline"
        with self.lock:
            counters = self.models.setdefault(mode, {"requests": 0, "tokens": 0})
            counters["requests"] = min(counters["requests"] + int(number(calls)), 2**53)
            counters["tokens"] = min(counters["tokens"] + int(number(tokens)), 2**53)
        self.emit("model_usage", request_id=identifier(request_id.get()), job_id=identifier(job_id.get()),
                  task_id=identifier(task), mode=mode, requests=int(number(calls)), tokens=int(number(tokens)))

    def lifecycle(self, event, worker_alive, streams):
        self.emit("lifecycle", phase=event if event in {"startup", "shutdown"} else "shutdown",
                  worker_alive=bool(worker_alive), streams=int(number(streams)))

    def snapshot(self):
        with self.lock:
            return {"bucket_upper_seconds": ["+Inf" if math.isinf(n) else n for n in BUCKETS],
                    "bucket_type": "noncumulative", "process_local": True,
                    "requests": [{"route": key[0], "method": key[1], "status_class": key[2], **value.snapshot()}
                                 for key, value in sorted(self.requests.items())],
                    "jobs": [{"outcome": key, **value.snapshot()} for key, value in sorted(self.jobs.items())],
                    "research": [{"node": key[0], "outcome": key[1], **value.snapshot()}
                                 for key, value in sorted(self.stages.items())],
                    "model_usage": {key: dict(value) for key, value in self.models.items()},
                    "retained_log_records": len(self.records), "log_record_limit": self.records.maxlen}


class ObservabilityMiddleware:
    def __init__(self, app, telemetry):
        self.app, self.telemetry = app, telemetry

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        correlation = str(uuid4())  # Never trust a client-supplied correlation value.
        token = request_id.set(correlation)
        started = perf_counter()
        route, job, task = route_name(scope.get("path", ""))
        status, first_byte, completed = 0, 0., False

        async def observed_send(message):
            nonlocal status, first_byte, completed
            if message["type"] == "http.response.start":
                status = message["status"]
                first_byte = perf_counter() - started
                MutableHeaders(scope=message)["X-Request-ID"] = correlation
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                completed = True

        try:
            await self.app(scope, receive, observed_send)
        finally:
            try:
                self.telemetry.request(route, scope["method"], status, perf_counter()-started,
                                       first_byte, completed, correlation, job, task)
            finally:
                request_id.reset(token)
