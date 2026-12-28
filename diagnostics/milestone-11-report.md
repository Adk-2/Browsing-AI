# Milestone 11 validation — 2026-12-28

Delivered background execution, bounded ephemeral job/event retention, queued-only
cancellation and actual SSE progress. See [api/JOBS.md](../api/JOBS.md) for every
new file, thread, queue, generator, state transition, synchronization mechanism,
observer hook and request lifecycle.

## Inspection and Git state

Inspected the FastAPI routes/app factory, local request boundary, synchronous
TaskService/Playwright lifecycle, process-wide execution lock, controller
diagnostics/completion verification, SQLite repository, async reader, tests and
dependencies before changes. The initial repository HEAD was `37ed341`, with the
existing Milestone 07.1–10 changes in the working tree. During implementation,
another workspace action advanced HEAD to `305bfd0` (`Milestones 07.1-11: memory,
async reader, FastAPI service, and background jobs`), including part of the new
job implementation. That checkpoint was retained. This session performed no
staging, commit, reset or deletion; remaining refinements/tests/docs sit on top.

The baseline command was:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Actual pre-implementation result: **106 tests in 47.547 seconds — OK**.

## Architectural decisions and delivered behavior

- A standard-library deque with one `threading.Condition` forms a bounded,
  removable FIFO. Cancellation, claim, queue slots and status changes are atomic
  under its lock. A cancelled job frees a slot immediately without tombstones.
- One non-daemon execution worker starts in FastAPI lifespan and shuts down through
  it. Shutdown closes admission, cancels queued jobs and joins active execution
  outside the state lock. No job is resumed after app/process restart.
- The worker directly reuses TaskService and its process-wide execution lock. All
  synchronous Playwright allocation, use and cleanup stay on the dedicated worker
  thread. The original synchronous `/tasks` route still works and shares the gate.
- Queued/running/completed/failed/cancelled metadata and progress are ephemeral.
  Existing SQLite tasks/actions are unchanged; job task IDs are linked as soon as
  the controller reports persisted task creation, including on later failure.
- Configurable defaults: 8 waiting jobs, 100 retained records, 100 events/job,
  32 concurrent streams and a 15-second idle heartbeat. Config validation bounds
  every setting. Only eligible terminal records are evicted; pinned capacity can
  reject admission. No unbounded subscriber or tombstone queue is introduced.
- A minimal optional typed observer emits actual milestones without observations,
  arguments, model text/reasoning or secrets. Existing controller permissions,
  budgets, persistence and independent completion checks remain intact.
- SSE uses existing StreamingResponse and async generators, not a new transport
  framework. Each subscriber has a cursor and a coalescing Event. Thread-safe loop
  notifications wake clients; the shared event deque stores the actual history.
- A missing Last-Event-ID starts at the retained tail. A valid cursor replays
  strictly later IDs. Expired cursors return 410, future cursors 409 and malformed
  headers 422. Mid-stream history loss produces an unsequenced `history_expired`
  frame and closes. Terminal events close streams; caught-up terminal reconnects
  receive 204. Idle heartbeat frames are timestamped but unsequenced/unretained.
- Explicit response/generator finalization releases pins on disconnect, generator
  cancellation and socket send failure. Stream disconnect never cancels work.
- Query references remain only in pending private records/active execution and are
  cleared after cancellation, shutdown or execution. Public metadata/events never
  contain query text. Errors use fixed codes and existing sanitized envelopes.

All five prior endpoints remain available. New operations are `POST /jobs` (202),
`GET /jobs/{id}` (200), `GET /jobs/{id}/events` (SSE/204), and
`POST /jobs/{id}/cancel` (200 queued, 409 otherwise). Full queues/stream caps return
429; unavailable worker/retention returns 503; unknown/evicted jobs return 404.
Existing local peer/Host/Origin checks, validated query schema, JSON/body-size
limits and fixture-only execution are preserved. Model mode remains offline by
default; Groq model remains `openai/gpt-oss-20b`. No dependencies were added.

## Actual test results

Focused development run:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_jobs tests.test_job_streams -v
```

Actual result: **27 tests in 10.287 seconds — OK**. The existing focused API suite
also passed after lifecycle integration: **22 tests in 9.893 seconds — OK**.
Subsequent refinements strengthened the actual-worker-thread/restart assertions
and were included in the final full run:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

**Final result: 133 tests in 84.476 seconds — OK**, exit code 0, no failures,
errors or skips. This includes all 106 previous tests plus 27 new tests:

| New group | Count | Verified behavior |
| --- | ---: | --- |
| JobManager | 10 | Unique IDs, state/timestamp transitions, FIFO and one execution thread, capacity, query-reference release, cancellation conflicts/race, exception/SystemExit recovery, shutdown join, bounded record/event retention, configuration and observer isolation |
| Job HTTP/integration | 9 | 202/Location, queue-full 429, cancellation 200/409, local/input restrictions, worker readiness, status/unknown IDs, ordered replay/204, invalid and expired cursors, real offline browser history, persistent IDs after failures/restart and shared legacy execution lock |
| Async SSE | 8 | Idle heartbeat, wakeup ordering, terminal closure, disconnect/cancellation/socket-failure cleanup, stream/pinned-record bounds, mid-stream expiry and shared history with independent cursors |

Tests synchronize with Conditions, Events, an execution-start Queue, Barrier and
bounded waits. They do not assert execution order by arbitrary sleeps. The heartbeat
test intentionally exercises its configured timer. Actual Chrome integration verifies
the Playwright context entered and exited on the dedicated job worker, then confirms
the new app forgets the job UUID while retrieving its completed SQLite task.

An actual offline browser job is held in its client call to test that legacy
POST /tasks returns 409 and GET /health remains responsive. Queued cancellation
does not execute the cancelled query. A real controller exception persists a failed
task, retains its job/task association and does not kill the worker; a later job
completes. Stream tests also cover failure while the async generator is suspended
at yield, which exercises the response-level `aclose` safeguard.

The pre-existing Starlette/HTTPX TestClient deprecation warning remained visible.
The full run also printed one asyncio debug slow-task diagnostic (0.109 seconds)
in an existing async-reader lifecycle test; that test passed. Neither diagnostic
was suppressed or counted as a test failure.

## Actual localhost streaming demonstration

Command:

```powershell
.\.venv\Scripts\python.exe jobs_demo.py
```

Final recorded run: exit code 0, **3.5420505 seconds** for the demonstrated request/
stream sequence after server startup. It used a temporary SQLite database,
OS-selected IPv4 loopback port, one Uvicorn server, one job worker and a gated
offline client on the existing local interaction fixture.

- 15 retained progress events arrived in exact ID order, with no reconnect gap or
  duplicate. The first connection received through event 6; reconnect used
  `Last-Event-ID: 6` and continued with event 7.
- 23 idle heartbeat frames were observed with the demo's 0.1-second interval;
  heartbeats did not consume event IDs.
- Disconnecting the first stream left the job **running**. Its subscription was
  released before reconnecting.
- Queue capacity was exercised with a second accepted job and excess admission
  rejected with 429. The waiting job was cancelled with 200; cancellation of the
  executing job returned 409.
- The terminal job was completed only after independent fixture verification and
  service cleanup. Persistent task/action GETs returned completed status and
  succeeded fill/click history.
- Final terminal reconnect returned 204. Active subscriptions after completion:
  **0**. Server and worker were stopped/joined before temporary files were removed.

The demo made nine verified JSON HTTP requests plus three SSE connections (initial,
reconnect and caught-up terminal). This is a functional streaming demonstration,
not a throughput benchmark or model-latency claim.

Observed execution trace (elapsed arrival time measured with `perf_counter`):

| Event ID | Actual event | Job state | Arrival seconds |
| ---: | --- | --- | ---: |
| 1 | queued | queued | 0.155 |
| 2 | running | running | 0.155 |
| 3 | browser_ready | running | 1.625 |
| 4 | task_created | running | 1.632 |
| 5 | observation_ready | running | 1.992 |
| 6 | model_request | running | 1.992 |
| 7 | action_finished | running | 2.647 |
| 8 | observation_ready | running | 2.855 |
| 9 | model_request | running | 2.856 |
| 10 | action_finished | running | 2.903 |
| 11 | observation_ready | running | 3.081 |
| 12 | completion_verified | running | 3.081 |
| 13 | task_finished | running | 3.089 |
| 14 | resources_closed | running | 3.390 |
| 15 | completed | completed | 3.393 |

Actual UTC event timestamps ranged from `2026-12-28T13:00:19.481126Z` through
`2026-12-28T13:00:22.792245Z`. Equal timestamps are possible at system clock
resolution; integer IDs establish ordering. The demo checked that query text,
page result text, raw arguments and model reasoning did not appear in its public
trace output. **Live LLM requests: 0. API credits consumed: 0.**

## Hygiene and remaining limitations

`pip check` reported **No broken requirements found.** OpenAPI generated all nine
operations, and importing the app did not start its worker. `git diff --check`
passed; Git printed existing Windows LF/CRLF normalization notices. Ignore checks
confirmed credentials, virtual environment, Python caches, SQLite files/sidecars
and browser test outputs remain excluded. This is a curated validation record;
no new raw logs, databases, profiles or generated trace files were added.

Limits: this is a single-process local service, not a durable/distributed job
system. Accepted work/history can disappear after a crash/restart/eviction; no
automatic resumption or retry occurs. A legacy direct task can make a claimed
job fail `task_busy`. Running jobs cannot be cancelled, and graceful shutdown
waits for active work; Uvicorn may first wait for open streams. There is no hard
worker/process kill or socket send timeout. Slow subscribers can pin records and
temporarily cause admission rejection, within configured caps. Observer delivery
is best effort and does not alter execution. Releasing Python query references
does not guarantee memory erasure. Existing SQLite uncertain-outcome/locking,
cooperative agent deadlines, local authentication and browser-internal background
traffic limitations remain. Live-mode execution was not called, to preserve the
zero-credit requirement.
