# Milestone 11: background jobs and server-sent progress

Jobs are temporary execution requests. Tasks/actions are the existing persistent
SQLite history. A job receives its own UUID immediately and later links to the
agent task UUID, if task creation succeeds. Job metadata and events are never
written to SQLite. Restarting the process forgets every job and resumes nothing;
the existing `/tasks` history remains available.

## Files and dependencies

| New file | Purpose |
| --- | --- |
| `agent/progress.py` | Small, immutable, metadata-only observer interface |
| `api/jobs.py` | Bounded FIFO queue, job/event retention, synchronization and one dedicated worker |
| `api/job_schemas.py` | Public job status and event models with fixed field/value types |
| `api/job_routes.py` | Four job endpoints, SSE generator, framing and disconnect finalization |
| `tests/test_jobs.py` | Manager, lifecycle, HTTP, real offline execution and compatibility tests |
| `tests/test_job_streams.py` | Async heartbeat, notification, replay-gap and disconnect tests |
| `jobs_demo.py` | Actual Uvicorn loopback streaming/reconnect demonstration |
| `api/JOBS.md` | This file: implementation and request lifecycles |
| `diagnostics/milestone-11-report.md` | Actual test results, measured demo trace and limitations |

Existing edits: `api/main.py` assembles the worker lifespan, router and safe error
codes and applies the JSON boundary to `/jobs`; `api/service.py` accepts an optional
observer; `agent/controller.py` reports actual execution milestones through that
observer. README files link this guide. No persistence schema/redaction, browser
engine, model configuration, dependency or async-reader changes are required.

The implementation uses standard-library `threading`, `collections.deque`,
`asyncio`, UUIDs and dataclasses, plus existing Pydantic/FastAPI/Starlette.
There is no Redis, Celery, WebSocket transport or new agent/SSE framework.
[`StreamingResponse`](https://starlette.dev/responses/#streamingresponse) supplies
the existing ASGI streaming transport; our generator supplies SSE frames.

## Run and use locally

From `Browsing-AI` in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m api
```

The unchanged launcher binds `127.0.0.1:8000` with one process. In another terminal:

```powershell
$submittedJob = Invoke-RestMethod http://127.0.0.1:8000/jobs -Method Post `
  -ContentType application/json -Body '{"query":"Milestone 11"}'
Invoke-RestMethod "http://127.0.0.1:8000/jobs/$($submittedJob.job_id)"
curl.exe -N "http://127.0.0.1:8000/jobs/$($submittedJob.job_id)/events"
```

To cancel a job **while queued**:

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/jobs/$($submittedJob.job_id)/cancel" -Method Post
```

To reconnect after a known progress event:

```powershell
curl.exe -N -H 'Last-Event-ID: 6' "http://127.0.0.1:8000/jobs/$($submittedJob.job_id)/events"
```

Run the self-contained, offline real-HTTP demonstration:

```powershell
.\.venv\Scripts\python.exe jobs_demo.py
```

It starts/stops its own loopback server, uses a temporary SQLite file, scripts model
decisions and gates a real model-client call with an Event so idle streaming and
reconnect are visible. It makes **zero paid/live model calls**.

## Configuration and bounds

`JobConfig` is a frozen dataclass, passed through `create_app(job_config=...)` in
Python or read from the following environment variables at application creation:

| Environment variable | Default | Accepted bounds |
| --- | ---: | --- |
| `BROWSING_AI_QUEUE_SIZE` | 8 | 1–1,000 waiting jobs, excluding the executing job |
| `BROWSING_AI_RETAINED_JOBS` | 100 | Queue capacity + 1 through 10,000 records |
| `BROWSING_AI_EVENT_HISTORY` | 100 | 2–1,000 events per job |
| `BROWSING_AI_MAX_STREAMS` | 32 | 1–1,000 active subscriptions across this app |
| `BROWSING_AI_HEARTBEAT_SECONDS` | 15 | Finite value from 0.01 through 60 seconds |

`__post_init__` validates the bounds and rejects Boolean integer substitutes.
`from_environment()` converts settings and raises a generic configuration error
without echoing invalid values. Increase retained-job capacity too if increasing
the queue beyond what existing retention can fit.

Admission first checks worker readiness and waiting-queue capacity. If metadata is
full, it evicts the oldest-created terminal job without an active subscriber.
Running/queued jobs and subscribed terminal jobs are not evicted. If nothing can
be evicted, admission returns 503. Evicted/unknown IDs return 404; no unbounded
tombstone list is kept. Retention is count-based, not a time-based TTL.

Events are one shared `deque(maxlen=event_history_size)` per job. Slow subscribers
can temporarily hold a copied event batch of at most that size. The stream cap
bounds these copies and event-loop references. Subscribers do not have growing
per-client event queues. New streams above the cap receive 429.

## Routes and schemas

All five Milestone 10 routes remain available, including synchronous `POST /tasks`.

| New route | Behavior |
| --- | --- |
| `POST /jobs` | Validates the existing `TaskRequest`; 202 with a queued `JobResponse` and `Location: /jobs/{id}` |
| `GET /jobs/{job_id}` | 200 with current sanitized `JobResponse`; 404 unknown/evicted ID, 422 malformed UUID |
| `GET /jobs/{job_id}/events` | SSE 200 with replay/live events; 204 if already caught up with a terminal job |
| `POST /jobs/{job_id}/cancel` | 200 for queued → cancelled; 409 for running or any terminal state, including repeated cancellation |

A queued acceptance snapshot can already be stale by the time the HTTP response
arrives; GET/status and events provide subsequent transitions. Query validation is
identical to `/tasks`: strict bounded ASCII search text, no URLs/commands/goals,
selectors, model selection or budget overrides. The existing local peer/Host/
Origin checks, 4 KiB body bound, JSON media type and sanitized validation errors
apply. Job submission never launches a browser on the request thread.

Additional fixed error envelopes use the existing `ErrorResponse` shape:

- 429 `queue_full` or `stream_limit`, with `Retry-After: 1`.
- 503 `worker_unavailable` or `job_retention_full`.
- 404 `job_not_found`; 409 `job_not_queued` or `invalid_event_cursor`.
- 410 `events_expired` for a reconnect cursor behind retained history.

`JobResponse` contains UUID job/task IDs, state, UTC created/started/finished times,
a fixed optional error code, and oldest/latest retained event IDs. It contains no
query. `JobEvent` is frozen and adds event ID, UTC timestamp, fixed `kind`, current
job state and optional safe iteration/tool/success/task-status fields. `JobState`,
`JobErrorCode` and `EventKind` are explicit Literal unions. Both response models
forbid extra fields. Known tool names are included; selectors and arguments are not.

## States, queue and synchronization

```mermaid
stateDiagram-v2
    [*] --> queued: accepted
    queued --> running: worker claims under lock
    queued --> cancelled: queued cancel or shutdown
    running --> completed: service returns verified task after cleanup
    running --> failed: service/worker failure
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

The queue is a standard-library `deque` plus `threading.Condition`. Every append,
claim, removal, state transition, event append, retention eviction and subscriber
change holds this same condition's reentrant lock. This makes the compound queue
operations thread-safe; the code does not rely on the GIL or individual deque
operations being atomic. A removable deque avoids cancelled tombstones filling a
`queue.Queue` and lets cancellation free capacity immediately without private queue
internals. FIFO applies to jobs that remain queued.

Cancellation and worker claim are mutually exclusive under that lock. If cancel
wins, the job is removed, query cleared and no execution occurs. If claim wins,
state becomes running before releasing the lock, so cancellation receives 409.
The condition is released for all browser/model/SQLite work and thread joins.
Waiters use `wait_for(predicate)` and are notified after transitions; they recheck
their predicates when awakened rather than depending on wakeup timing.

`running` means the worker claimed the job; it can still fail before browser/task
creation. The worker calls the existing `TaskService.execute`, which takes the
existing process-wide execution lock. If a legacy synchronous `/tasks` request
already holds that lock, the background job fails with safe code `task_busy`.
It is not retried or silently requeued. If a background job holds the lock, legacy
POST requests retain their 409 behavior. There is never overlapping agent
execution through these paths, including separate app instances in one process.

## Threads and application lifecycle

`create_app` constructs the manager but starts no thread. Its async context-manager
`lifespan` calls `manager.start()` before serving requests and awaits shutdown in
`finally`. Nested TestClient lifespans reuse a live worker without taking shutdown
ownership. A stopped manager cannot restart; a new application gets a new empty
manager. This follows FastAPI's [application lifespan pattern](https://fastapi.tiangolo.com/advanced/events/).

- **Dedicated job worker:** one named non-daemon `browsing-ai-job-worker` thread per
  application. It waits on the queue condition and directly calls synchronous
  `TaskService.execute`. The entire Playwright driver/browser/context/page/model
  lifetime stays on this thread, including ExitStack cleanup.
- **Existing HTTP pool:** FastAPI's ordinary synchronous routes handle submission,
  status, cancellation and legacy task/history requests. They share only protected
  metadata and the service's database path, never Playwright objects/connections.
- **ASGI event loop:** the async SSE endpoint/generator handles network waits and
  subscription Events. It performs only brief metadata reads under the state lock.
- **Shutdown join helper:** lifespan uses `await asyncio.to_thread(manager.stop)`
  so joining the execution thread does not block ASGI delivery of final events.
  This helper never executes browser work.

`stop()` closes admission, atomically cancels/clears all waiting jobs, wakes the
worker and joins it outside the lock. An executing job finishes normally before
the worker exits. It is not forcibly interrupted. Uvicorn may wait for open HTTP
streams before entering lifespan shutdown; clients should close unused streams.
Forced termination, a hung browser/driver or an indefinitely blocked local client
can delay orderly shutdown; there is no new hard process watchdog.

## Every manager function and private record

| Function/type | Purpose |
| --- | --- |
| `utc_now` | UTC wall-clock timestamps; IDs, not timestamp resolution, establish order |
| `JobError` | Carries only an application-owned error code to the HTTP handler |
| `_Job` | Private mutable job record, bounded event deque, optional pending query and subscriber map |
| `Subscription` | Token, job ID, last delivered cursor, event loop and coalescing wakeup Event |
| `JobManager.__init__` | Creates queue, record map, one Condition, lifecycle flags and stream counter |
| `start` | Creates the single worker once and returns lifecycle ownership |
| `stop` | Rejects admission, cancels waiting jobs and joins active work safely |
| `worker_alive` / `stream_count` | Lock-protected diagnostic properties |
| `_find` / `_snapshot` / `get` | Find retained job or 404; project a query-free status snapshot |
| `_emit` | Appends a sequenced immutable event, signals subscriber loops and condition waiters |
| `submit` | Checks limits, evicts eligible metadata, creates UUID/record and enqueues atomically |
| `_finish` | Clears query, sets one terminal state/error/time and emits its terminal event |
| `cancel` | Atomic queued-only removal and cancellation |
| `_observe` | Accepts only `ProgressNotice`, associates task ID and projects safe progress fields |
| `_work` | Claims FIFO work, executes outside the lock, handles failures, clears local query and finalizes |
| `wait_for_state` | Predicate/Condition synchronization for local tooling and deterministic tests |
| `_read` / `read_events` | Check cursor bounds and copy only retained events after that cursor |
| `subscribe` | Validates replay cursor, reserves a bounded stream slot and pins the record |
| `_unsubscribe` / `unsubscribe` | Idempotently release a stream slot/pin and notify waiters |

The executor section of `_work` catches even `BaseException` raised by a
request-owned client (including `SystemExit`) so it cannot silently kill the
long-lived worker. Failures become `failed` with a fixed error code; no raw
exception is stored/logged. Main-thread process signals are not handled here.
The next queued job can still run. This does not promise recovery from interpreter
termination, corrupted bookkeeping or exhausted process resources.

The private record holds pending query text only while waiting. Claim moves that
reference to a worker-local variable and clears the record. Cancellation/shutdown
clear it immediately; the worker sets its local reference to `None` after service
execution on success/failure. This releases application references, not a secure
erasure guarantee for Python strings. No query enters status/events, job IDs,
SQLite job metadata or logs.

## Minimal observer and actual execution milestones

`ProgressNotice` in `agent/progress.py` is frozen, forbids extra fields, and permits
only fixed kinds, UUID task ID, iteration, known tool name, success flag and existing
task status. `ProgressObserver` is a synchronous callable taking that notice.
`notify` catches observer exceptions and logs a fixed warning without exception
text, allowing execution and persistence to continue. Observers are diagnostics,
not decisions; they cannot change permissions or declare task completion.

The controller's optional `_progress` helper returns immediately when no observer
was supplied. Existing calls therefore retain their prior behavior. With an observer:

| Kind | Actual triggering milestone |
| --- | --- |
| `browser_ready` | Service has navigated the authorized local fixture |
| `task_created` | Controller's existing SQLite task creation returned an ID |
| `observation_ready` | Controller finished collecting its observation, without copying observation data |
| `model_request` | Controller counted an actual model-client request attempt, before invoking `chat` |
| `action_finished` | Action attempt outcome was persisted; includes only tool name, iteration and success |
| `completion_verified` | Existing independent page-state completion checker returned true |
| `task_finished` | Controller persisted the terminal task status, including failure finalization when it succeeds |
| `resources_closed` | Service ExitStack finished closing all request-owned resources normally |

`TaskService.execute(query, observer=...)` captures the task ID as soon as it is
reported, so even an unexpected later controller exception can be associated with
the persistent task. It passes the observer only when supplied; existing controller
options/defaults remain intact. It reports resource closure after the stack exits.
`completed`/`failed` job events occur only after `execute` returns/raises, so a task's
`task_finished` event is not the job's terminal event: cleanup/readback can still fail.
An already-completed SQLite task can belong to a failed job if later cleanup fails.
No automatic retry claims exactly-once execution across such external effects.

## SSE generator and reconnect lifecycle

`submit_job`, `get_job` and `cancel_job` are thin synchronous routes. `job_events`
is async because subscription creation needs the active event loop. It validates
the UUID and optional `Last-Event-ID` (at most 20 ASCII digits), reserves the stream
before headers are sent, and returns `JobEventResponse` or caught-up terminal 204.

`sse_frame` generates the standard blank-line-delimited format:

```text
id: 7
event: action_finished
data: {"event_id":7,"timestamp":"...","job_id":"...","kind":"action_finished",...}

```

Every retained execution event has a job-scoped monotonic integer ID and UTC
timestamp. Only fixed event names and JSON-encoded schema data are framed, so raw
strings cannot inject SSE lines. No webpage text, argument, credential or internal
model reasoning is available in these schemas. See the [SSE format reference](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events#event_stream_format).

The async generator `event_frames` works as follows:

1. Check `await request.is_disconnected()`, then clear the subscriber's wakeup Event.
2. Read an atomic snapshot/event batch after its cursor. Clearing **before** reading
   prevents an event arriving between read and wait from being lost.
3. Yield retained events in ID order and advance the subscription cursor. A terminal
   snapshot closes the generator after its final event is delivered.
4. Otherwise `await asyncio.wait_for(wakeup.wait(), heartbeat_seconds)`. Worker
   notifications use `loop.call_soon_threadsafe(wakeup.set)`; asyncio Events are
   only operated on their own event loop. Notifications coalesce, while actual
   event data stays in the bounded shared deque.
5. On idle timeout, yield a structured `heartbeat` frame with job ID/timestamp.
   Heartbeats have no ID, are not retained and never advance the replay cursor.
6. `finally` unsubscribes. A disconnected stream never calls job cancellation.

Reconnect rules:

- Without a header, replay the currently retained tail, then follow live events.
- With cursor N, replay IDs strictly greater than N. The oldest acceptable cursor
  is `oldest_event_id - 1`; an older one receives 410 before streaming starts.
- A cursor ahead of this job's latest event receives 409. Invalid header syntax
  receives the existing sanitized 422. IDs are scoped to the requested job.
- If history expires while an already-open slow stream falls behind, it sends an
  unsequenced `history_expired` control frame with job ID/timestamp, then closes.
  Read the job snapshot and reconnect without the header to receive the new tail.
- Terminal replay closes after its terminal event; an already-caught-up terminal
  reconnect returns 204. Browser EventSource clients should call `close()` when
  receiving completed/failed/cancelled; 204 also tells a reconnecting client to stop.

`JobEventResponse.__call__` wraps Starlette streaming in `try/finally`, explicitly
`await`s the generator's `aclose()` and idempotently releases its subscription.
This also handles socket failure while the generator is suspended at `yield`, when
a generator-only finalizer would not necessarily run immediately. Response headers
disable caching and request proxy buffering be disabled. A stream uses no browser,
SQLite connection or dedicated OS thread.

## Demonstration and tests

`jobs_demo.open_events` opens a direct loopback SSE request with optional cursor;
`read_frames` is a synchronous generator parsing complete frames as the socket
delivers lines. `demonstrate` submits a job, observes real live progress plus idle
heartbeats, fills the queue, verifies 429 and queued cancellation, verifies running
cancellation conflict, closes the stream, confirms the job remains running, then
reconnects and releases the scripted model gate. It checks contiguous IDs through
terminal completion, zero leftover subscriptions, persistent task/action history
and a final 204 reconnect. The nested `check` validates HTTP statuses; `record`
collects only public trace metadata. `main` owns the temporary database/socket,
Uvicorn helper thread and graceful stop; its nested model uses a threading Event
to pause an actual offline client call without spending API credits. Startup-only
server readiness polling is separate from job/stream synchronization.

Tests use Events, Conditions, Queues, a Barrier and bounded waits, rather than
sleep-based execution assertions. `ControlledService` exposes an execution-start
Queue and release Event; manager tests exercise FIFO, capacity, atomic cancellation,
reference release, failure recovery, retention and shutdown. HTTP tests use existing
FastAPI TestClient with temporary SQLite and explicit loopback peers, plus actual
offline Chrome runs. A real run records Playwright context entry/exit on the dedicated
worker thread; a new app forgets its job ID but retrieves its persistent task.
The legacy-route lock conflict is tested while an actual offline job is held.

Async stream tests drive `event_frames` directly for heartbeat/wakeup/replay-gap
behavior and exercise `JobEventResponse` with a failing ASGI socket send. An
Event subclass signals when the generator enters a wait so cancellation cleanup
is deterministic. Streams, stream caps and pinned retention are checked independently
of HTTPX TestClient's whole-response buffering. The actual HTTP demo verifies live
delivery over a real socket, not only buffered terminal replay.

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_jobs tests.test_job_streams -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Remaining limitations

One process, one worker and an in-memory queue are appropriate for this local
milestone, not distributed/durable job scheduling. Accepted queued work is lost on
crash/restart, event/job IDs expire, and tasks are not automatically resumed.
There is no running cancellation, idempotency key, retry policy or durable job/task
association. Direct legacy POSTs can make a dequeued job fail `task_busy`; no hidden
retry spends model credits. Existing SQLite/agent deadline/cleanup limitations remain.

Slow clients can pin terminal records until their stream disconnects; caps bound
memory, and admission may temporarily reject when all retained records are pinned.
There is no new socket send-timeout or hard worker kill. Idle disconnect recognition
depends on transport notification/heartbeat activity. Observers are best-effort
diagnostics: a failed observer logs a fixed warning without stopping execution.
Wall-clock timestamps can coincide or move; event IDs establish order.

The service remains unauthenticated and local-only with existing origin/peer checks;
trusted local processes can still use it. Offline remains the default. No live-mode
Groq request was made for this milestone; the model remains `openai/gpt-oss-20b`.
The pre-existing Starlette/HTTPX TestClient deprecation warning remains visible.
