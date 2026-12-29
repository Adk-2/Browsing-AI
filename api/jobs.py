"""Bounded removable FIFO queue, one execution thread, and shared event history."""

import asyncio
import math
import os
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID, uuid4
from time import perf_counter

from agent.progress import ProgressNotice

from .job_schemas import JobEvent, JobResponse
from .service import ServiceError
from .observability import request_id as request_context, job_id as job_context


TERMINAL = {"completed", "failed", "cancelled"}
SAFE_ERRORS = {"task_busy", "task_failed", "storage_unavailable", "model_not_configured",
               "browser_failed", "internal_error"}


def utc_now():
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class JobConfig:
    max_queue_size: int = 8
    max_retained_jobs: int = 100
    event_history_size: int = 100
    max_streams: int = 32
    heartbeat_seconds: float = 15.0

    def __post_init__(self):
        for value, maximum in ((self.max_queue_size, 1000), (self.max_retained_jobs, 10_000),
                               (self.event_history_size, 1000), (self.max_streams, 1000)):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError("Job limits must be bounded positive integers")
        if self.max_retained_jobs < self.max_queue_size + 1 or self.event_history_size < 2:
            raise ValueError("Retention must fit the queue plus worker; at least two events are required")
        if (isinstance(self.heartbeat_seconds, bool)
                or not isinstance(self.heartbeat_seconds, (int, float))
                or not math.isfinite(self.heartbeat_seconds)
                or not 0.01 <= self.heartbeat_seconds <= 60):
            raise ValueError("Heartbeat must be between 0.01 and 60 seconds")

    @classmethod
    def from_environment(cls):
        try:
            return cls(
                max_queue_size=int(os.getenv("BROWSING_AI_QUEUE_SIZE", "8")),
                max_retained_jobs=int(os.getenv("BROWSING_AI_RETAINED_JOBS", "100")),
                event_history_size=int(os.getenv("BROWSING_AI_EVENT_HISTORY", "100")),
                max_streams=int(os.getenv("BROWSING_AI_MAX_STREAMS", "32")),
                heartbeat_seconds=float(os.getenv("BROWSING_AI_HEARTBEAT_SECONDS", "15")),
            )
        except ValueError:
            raise ValueError("Invalid background job configuration") from None


class JobError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


@dataclass
class Subscription:
    token: str
    job_id: str
    cursor: int
    loop: asyncio.AbstractEventLoop
    wakeup: asyncio.Event


@dataclass
class _Job:
    job_id: str
    query: str | None
    events: deque
    state: str = "queued"
    created_at: datetime = field(default_factory=utc_now)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    task_id: str | None = None
    error_code: str | None = None
    sequence: int = 0
    subscribers: dict[str, Subscription] = field(default_factory=dict)
    request_id: str | None = None
    created_clock: float = field(default_factory=perf_counter)
    started_clock: float | None = None


class JobManager:
    def __init__(self, service, config: JobConfig | None = None, *, telemetry=None):
        self.service = service
        self.config = config or JobConfig()
        self.changed = threading.Condition()
        self._pending = deque()
        self._jobs: dict[str, _Job] = {}
        self._thread = None
        self._accepting = False
        self._stopping = False
        self._stream_count = 0
        self.telemetry = telemetry

    def start(self):
        """Return ownership so nested test lifespans cannot stop another owner."""
        with self.changed:
            if self._thread is not None:
                if self._thread.is_alive() and not self._stopping:
                    return False
                raise RuntimeError("A stopped job manager cannot be restarted")
            self._accepting = True
            self._thread = threading.Thread(target=self._work, name="browsing-ai-job-worker")
            self._thread.start()
            return True

    def stop(self):
        """Reject submissions, cancel waiting work, then join active execution."""
        with self.changed:
            self._accepting = False
            self._stopping = True
            while self._pending:
                job = self._jobs[self._pending.popleft()]
                self._finish(job, "cancelled")
            self.changed.notify_all()
            thread = self._thread
        if thread is not None:
            thread.join()

    @property
    def worker_alive(self):
        with self.changed:
            return self._thread is not None and self._thread.is_alive()

    @property
    def stream_count(self):
        with self.changed:
            return self._stream_count

    def _find(self, job_id):
        job = self._jobs.get(str(job_id))
        if job is None:
            raise JobError("job_not_found")
        return job

    def _snapshot(self, job):
        return JobResponse(
            job_id=job.job_id, state=job.state, created_at=job.created_at,
            started_at=job.started_at, finished_at=job.finished_at, task_id=job.task_id,
            error_code=job.error_code, oldest_event_id=job.events[0].event_id,
            last_event_id=job.sequence,
        )

    def get(self, job_id):
        with self.changed:
            return self._snapshot(self._find(job_id))

    def _emit(self, job, kind, **metadata):
        job.sequence += 1
        job.events.append(JobEvent(
            event_id=job.sequence, timestamp=utc_now(), job_id=job.job_id,
            kind=kind, state=job.state, task_id=job.task_id, error_code=job.error_code,
            **metadata,
        ))
        for subscription in list(job.subscribers.values()):
            try:
                subscription.loop.call_soon_threadsafe(subscription.wakeup.set)
            except RuntimeError:
                self._unsubscribe(job, subscription.token)
        self.changed.notify_all()

    def submit(self, query):
        with self.changed:
            if not self._accepting:
                raise JobError("worker_unavailable")
            if len(self._pending) >= self.config.max_queue_size:
                raise JobError("queue_full")
            if len(self._jobs) >= self.config.max_retained_jobs:
                victim = next((key for key, job in self._jobs.items()
                               if job.state in TERMINAL and not job.subscribers), None)
                if victim is None:
                    raise JobError("job_retention_full")
                del self._jobs[victim]
            job_id = str(uuid4())
            job = _Job(job_id, query, deque(maxlen=self.config.event_history_size))
            job.request_id = request_context.get()
            self._jobs[job_id] = job
            self._pending.append(job_id)
            self._emit(job, "queued")
            if self.telemetry is not None:
                self.telemetry.job_queued(job.request_id, job.job_id)
            return self._snapshot(job)

    def _finish(self, job, state, error_code=None):
        job.query = None
        job.state = state
        job.error_code = error_code
        job.finished_at = utc_now()
        self._emit(job, state)
        if self.telemetry is not None:
            now = perf_counter()
            self.telemetry.job_finished(outcome=state, duration=now-job.created_clock,
                running=now-job.started_clock if job.started_clock is not None else 0,
                correlation=job.request_id, job=job.job_id, task=job.task_id, code=error_code)

    def cancel(self, job_id):
        with self.changed:
            job = self._find(job_id)
            if job.state != "queued":
                raise JobError("job_not_queued")
            self._pending.remove(job.job_id)
            self._finish(job, "cancelled")
            return self._snapshot(job)

    def _observe(self, job_id, notice):
        if not isinstance(notice, ProgressNotice):
            return
        with self.changed:
            job = self._find(job_id)
            if job.state != "running":
                return
            if notice.task_id is not None:
                job.task_id = str(notice.task_id)
            self._emit(job, notice.kind, iteration=notice.iteration,
                       tool_name=notice.tool_name, success=notice.success,
                       task_status=notice.task_status)

    def _work(self):
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self._pending or self._stopping)
                if self._stopping:
                    return
                job = self._find(self._pending.popleft())
                query, job.query = job.query, None
                job.state = "running"
                job.started_at = utc_now()
                job.started_clock = perf_counter()
                self._emit(job, "running")
            error_code = None
            task_id = None
            request_token = request_context.set(job.request_id)
            job_token = job_context.set(job.job_id)
            try:
                result = self.service.execute(
                    query, observer=lambda notice, job_id=job.job_id: self._observe(job_id, notice),
                )
                task_id = str(UUID(str(result.task_id)))
            except ServiceError as error:
                error_code = error.code if error.code in SAFE_ERRORS else "internal_error"
                if error.task_id is not None:
                    try:
                        task_id = str(UUID(str(error.task_id)))
                    except ValueError:
                        pass
            except BaseException:
                # A request-owned client must not terminate this long-lived worker.
                error_code = "internal_error"
            finally:
                query = None
                job_context.reset(job_token)
                request_context.reset(request_token)
            with self.changed:
                if task_id is not None:
                    job.task_id = task_id
                self._finish(job, "failed" if error_code else "completed", error_code)

    def wait_for_state(self, job_id, states=TERMINAL, timeout=10):
        """Condition-based synchronization for local callers and deterministic tests."""
        with self.changed:
            job = self._find(job_id)
            if not self.changed.wait_for(lambda: job.state in states, timeout):
                raise TimeoutError("Job did not reach the requested state")
            return self._snapshot(job)

    def _read(self, job, cursor):
        if cursor < job.events[0].event_id - 1:
            raise JobError("events_expired")
        if cursor > job.sequence:
            raise JobError("invalid_event_cursor")
        return [event for event in job.events if event.event_id > cursor], self._snapshot(job)

    def subscribe(self, job_id, cursor=None):
        """Reserve a bounded stream slot before HTTP headers are sent."""
        loop = asyncio.get_running_loop()
        with self.changed:
            job = self._find(job_id)
            if cursor is None:
                cursor = job.events[0].event_id - 1
            self._read(job, cursor)
            if self._stream_count >= self.config.max_streams:
                raise JobError("stream_limit")
            subscription = Subscription(str(uuid4()), job.job_id, cursor, loop, asyncio.Event())
            job.subscribers[subscription.token] = subscription
            self._stream_count += 1
            return subscription

    def read_events(self, subscription):
        with self.changed:
            return self._read(self._find(subscription.job_id), subscription.cursor)

    def _unsubscribe(self, job, token):
        if job.subscribers.pop(token, None) is not None:
            self._stream_count -= 1
            self.changed.notify_all()

    def unsubscribe(self, subscription):
        with self.changed:
            job = self._jobs.get(subscription.job_id)
            if job is not None:
                self._unsubscribe(job, subscription.token)
