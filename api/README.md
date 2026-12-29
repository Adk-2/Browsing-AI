# Milestone 10: local FastAPI backend

Milestone 18 adds a separate offline-only web entry point, `python -m api.web`,
serving the React production build and narrow approved-collection research routes.
All routes described here remain intact. See the
[WebWeaver integration guide](../frontend/README.md) for startup and security boundaries.

Milestone 11 adds background jobs while preserving these routes. See
[background jobs and SSE](JOBS.md) for queue/worker configuration, new endpoints,
progress replay, lifecycle, cancellation and the local streaming demonstration.

The backend exposes local search execution and sanitized SQLite task history.
It calls the existing `AgentController`, `ToolDispatcher`, `BrowserEngine` and
`MemoryRepository`. The synchronous controller, permission allowlist, completion
checker, model and execution budgets retain their previous defaults. The
asynchronous batch reader is unchanged and is not used by these routes.

## Files and responsibilities

| File | Responsibility |
| --- | --- |
| `api/__init__.py` | Marks the package; importing it starts nothing |
| `api/__main__.py` | `main()` starts Uvicorn on `127.0.0.1:8000`, with one process, no reload, no proxy-header trust and no access log |
| `api/main.py` | App factory, local request middleware and fixed error responses |
| `api/schemas.py` | Pydantic HTTP input/output contracts |
| `api/routes.py` | Five synchronous HTTP routes and their parameter validation |
| `api/service.py` | Process-wide execution lock, scripted offline client, synchronous browser lifecycle and public metadata projection |
| `api/README.md` | This architecture, schema and lifecycle guide |
| `api_demo.py` | Real localhost HTTP demonstration with Uvicorn, a temporary database and scripted model output |
| `tests/test_api.py` | FastAPI TestClient tests with temporary SQLite files and offline decisions |
| `diagnostics/milestone-10-report.md` | Actual baseline, validation and demonstration results |

Existing files changed for this milestone:

- `requirements.txt` adds FastAPI, Uvicorn and an explicit HTTPX test dependency.
- `memory/repository.py` adds optional `offset` to `list_tasks` and optional
  `limit`/`offset` to `get_actions`. SQL parameters remain bound. Existing callers
  retain the previous default task limit and unlimited per-task action history.
  Redaction, schemas, transaction boundaries and writes are unchanged.
- `llm/client.py` adds `LLMClient.close()` to close the existing Groq HTTP transport
  when the API owns that client's lifetime. No request/model behavior changed.
- `README.md` links this guide and the validation report. All pre-existing Git
  changes are preserved; no generated database or output file is added.

## Dependencies and running locally

The tested additions are **FastAPI 0.169.1** and **Uvicorn 0.58.0**, pinned for
reproducibility. FastAPI validates HTTP data and dispatches routes. Uvicorn runs
the ASGI application. **HTTPX >=0.27,<1** is explicitly declared for FastAPI's
`TestClient`; HTTPX 0.29.0 was already installed through Groq. Existing Pydantic v2
provides validation. FastAPI brings Starlette and its other runtime dependencies
transitively; no additional application framework, queue or database is introduced.

From `Browsing-AI` in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m api
```

The supported launcher binds only IPv4 loopback, uses one process, disables
reload, ignores forwarded proxy headers, and suppresses request access logs.
Do not change its binding or put this development service behind a public proxy.
Local interactive documentation is available at `http://127.0.0.1:8000/docs` and
the schema at `/openapi.json`. The standard Swagger UI loads its assets from a
CDN; the Python demo and tests do not load that UI or make those asset requests.

In a second PowerShell terminal:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
$createdTask = Invoke-RestMethod http://127.0.0.1:8000/tasks -Method Post `
  -ContentType application/json -Body '{"query":"Milestone 10"}'
Invoke-RestMethod 'http://127.0.0.1:8000/tasks?limit=10&offset=0'
Invoke-RestMethod "http://127.0.0.1:8000/tasks/$($createdTask.task_id)"
Invoke-RestMethod "http://127.0.0.1:8000/tasks/$($createdTask.task_id)/actions"
```

The normal server uses the existing `AGENT_DB_PATH` setting or project `agent.db`.
For a self-contained demo that starts and stops its own loopback server and deletes
its temporary database, run:

```powershell
.\.venv\Scripts\python.exe api_demo.py
```

## Routes and HTTP behavior

| Route | Successful result | Errors |
| --- | --- | --- |
| `GET /health` | 200 `HealthResponse`; checks SQLite accessibility, reports model mode and execution-lock state | 503 for storage failure |
| `POST /tasks` | 201 `TaskResponse`, after verified completion and cleanup; `Location: /tasks/{id}` | 409 busy, 422 validation, 502 unverified/failed agent run, 503 browser/storage/model configuration, 500 unexpected failure |
| `GET /tasks` | 200 `TaskPage`, newest task start first with task ID as deterministic tie-breaker | 422 pagination, 503 storage |
| `GET /tasks/{task_id}` | 200 `TaskResponse` from SQLite | 404 unknown UUID, 422 malformed UUID, 503 storage |
| `GET /tasks/{task_id}/actions` | 200 `ActionPage`, actions in creation/row order; empty list for a known task with no actions | 404 unknown task, 422 UUID/pagination, 503 storage |

Both history routes accept `limit` (default 20, range 1–100) and `offset` (default
0, range 0–100,000). They return `items`, `limit`, `offset` and `next_offset`.
The service requests one extra row to detect a next page; `next_offset` is null
at the end. Empty pages return 200. Pages are individually consistent SQLite
reads, but offset pagination can shift if tasks are inserted between requests.

`POST /tasks` accepts only `{"query":"Milestone 10"}`. A query is a strict string
of 1–200 characters, starts with an ASCII letter/digit, and contains only ASCII
letters/digits, spaces, `_` or `-`. Trailing spaces are stripped. URLs, shell
syntax, extra fields such as `goal`, `command`, `url`, model selections and budget
overrides are rejected. The server constructs `Search for {query}` and always
opens the existing local interaction fixture; the client cannot choose a task
operation, browser destination or selector.

Every API error uses this shape:

```json
{"error":{"code":"task_busy","message":"Another task is active. Try again after it finishes.","task_id":null}}
```

A busy response includes `Retry-After: 1`; it creates no task and queues nothing.
A 502 failed-run response includes its persisted task ID when the controller
returned one. If execution raises before returning state, that ID may be absent,
even if the controller already wrote a failed record. Existing history remains
queryable. Other boundary responses include 403 for nonlocal/cross-origin requests,
413 for a body over 4,096 bytes, 415 for a non-JSON task body, 404 for an unknown
endpoint, and 405 for an unsupported method. Errors never echo request values,
validation contexts, raw exception text, filesystem paths or model diagnostics.

## Every schema

All models inherit `APIModel`, which forbids extra fields.

| Schema | Fields / purpose |
| --- | --- |
| `TaskRequest` | Bounded strict `query`; `trim_query` removes trailing spaces after validation |
| `TokenUsage` | Nonnegative `prompt_tokens`, `completion_tokens`, `total_tokens`, defaulting to zero |
| `TaskResponse` | UUID task ID, fixed redacted goal label, existing agent status, UTC start/update/finish timestamps, nonnegative API-call count, token counters and finite nonnegative latency |
| `TaskPage` | List of task metadata, limit, offset and optional next offset |
| `ActionResponse` | UUID action/task IDs, iteration, known tool name, known execution status/error category and timestamps; no argument/result fields |
| `ActionPage` | List of action metadata and the same pagination fields |
| `HealthResponse` | `status="ok"`, `model_mode` (`offline` or `live`) and Boolean `task_active` |
| `ErrorDetail` | Fixed application code/message and optional UUID task ID |
| `ErrorResponse` | Wraps `ErrorDetail` under `error` |

`public_task(row)` projects only fields declared by `TaskResponse`, rechecks the
stored goal against fixed redacted labels, and selects only known token counters.
Action projection also selects only declared fields. Raw `final_result`, action
arguments, conversation, observations, page contents, cookies, credentials and
model text are never returned. Existing SQLite redaction remains in force;
projection is an additional boundary, including for older/untrusted stored data.

## Service, routes and end-to-end execution

FastAPI runs ordinary `def` routes in its worker thread pool. The route calls its
synchronous service directly, so the entire browser lifecycle stays in that same
worker thread. A dependency must not create Playwright resources and hand them
to a later route, because separate dependency/route calls need not use the same
thread. This follows [FastAPI's synchronous-route behavior](https://fastapi.tiangolo.com/async/#path-operation-functions).

1. Uvicorn accepts a local HTTP connection. `LocalRequestBoundary.__call__` checks
   the actual peer is loopback, permits only `127.0.0.1`/`localhost` Host values,
   and rejects any supplied Origin that differs from the request's own origin.
   A task POST must declare `application/json`. Middleware reads request chunks
   only up to 4,096 bytes, including bodies without Content-Length, before passing
   the collected body onward with its nested `replay_body` coroutine.
2. FastAPI validates JSON against `TaskRequest`, query bounds or UUID path types.
   `get_service(request)` returns the configured service object without creating
   a browser or database connection. `create_task` runs in a worker and calls
   `TaskService.execute(query)` directly.
3. `execute` acquires the module-level `EXECUTION_LOCK` without blocking. Another
   request or app/service instance in this process gets `task_busy` immediately.
   History and health do not acquire this lock and remain available.
4. `repository()` creates a `MemoryRepository` around the configured `Database`
   path. The object holds no open shared SQLite connection. Each existing
   transaction opens its own connection in the calling thread and closes it
   before returning; no transaction spans browser/model work.
5. `execute` enters `ExitStack`, starts synchronous Playwright, launches fresh
   headless Chrome, creates an isolated context and page, and registers closers
   as soon as resources exist. Service workers/downloads are blocked. It installs
   `authorize_fixture_request`, which aborts page requests to anything other than
   `DEFAULT_ALLOWED_URL`, then navigates to that exact local file fixture.
6. `_client(query)` selects offline responses by default. It then constructs
   `AgentController(client, ToolDispatcher(BrowserEngine(page)), memory_repository=...)`
   with no budget, permission or completion-checker overrides. The unchanged
   controller persists the task and runs observe → decide → validate → authorize
   → execute → observe. It verifies the requested result from actual page state.
7. `ExitStack` closes the request-owned model transport (if it has `close`), page,
   context, browser and Playwright driver in reverse registration order. It still
   attempts later enclosing closers if an earlier closer raises. This all happens
   in the same worker thread that created/operated those resources.
8. A completed controller state is reread from SQLite and projected to
   `TaskResponse`. Other terminal states raise `task_failed`; known storage/model/
   browser exceptions become fixed service codes. `finally` always releases the
   execution lock after cleanup, including unexpected failures.
9. Routes set 201 and Location or return a history/health schema. Registered error
   handlers convert service, persistence, validation and HTTP exceptions into
   fixed envelopes. The middleware's `tracked_send` records whether headers were
   sent; unexpected errors before headers produce a generic 500 without sending
   raw exception text to Uvicorn's error logger. No route streams response data.

`health`, `list_tasks`, `get_task` and `get_actions` in `routes.py` simply delegate
to the matching service method. `get_task` validates existence; `get_actions`
checks the parent task before returning a bounded action page. There is no SQL
in routing or orchestration. Only `MemoryRepository` performs SQL.

## Assembly functions and asynchronous middleware

`create_app(database_path=None, model_mode=None, client_factory=None)` builds the
app, service, middleware, router and exception handlers. Configuration/injection
is available to Python tests and launchers only. Creating/importing the app starts
no browser, model connection or database transaction. The module-level `app` is
the Uvicorn entry point. `error_response` constructs the Pydantic envelope, fixed
HTTP status and optional busy header; handler functions choose the fixed code.
The exception handler functions never include `str(error)` or request values.

Only the ASGI boundary uses `async def`: `await receive()` reads HTTP chunks,
`await response(scope, receive, send)` sends an early error, `await self.app(...)`
passes control to FastAPI, and `await send(message)` forwards response events.
`replay_body` returns the buffered body once, then awaits the original receive
channel for later events. These awaits are HTTP transport operations; none touches
Playwright or the existing async batch reader. All five routes are synchronous.

## Offline and explicitly enabled live modes

`OfflineModel.__init__` stores two scripted native tool responses: fill the
allowlisted search input with the query, then click the allowlisted search button.
`OfflineModel.chat` emits one response per call with unique IDs and zero token/
latency counters; an exhausted script returns a completion claim. The controller
still independently checks the DOM. This mode demonstrates the HTTP/browser/
persistence integration, not new autonomous model decisions. `api_calls` retains
the controller's existing model-client call counter, so it is 2 for a normal
offline run even though **paid/live requests are zero**.

The API ignores existing Groq credentials for mode selection. Only explicit
server-side `BROWSING_AI_MODEL_MODE=live` (or Python `model_mode="live"`) permits
`LLMClient` creation. The model remains `openai/gpt-oss-20b` on Groq and uses the
existing credential-loading behavior. Missing configuration returns a generic 503.
Live mode is optional and was **not executed** during implementation, tests or
demonstration. Keep the mode unset or `offline` to avoid API-credit consumption.

## Demonstration and test helper functions

`api_demo.request_json` uses standard-library urllib directly on loopback with
environment proxies bypassed, serializes a bounded public payload and decodes
success/error JSON. `demonstrate` checks all five routes, an empty pagination page,
invalid URL rejection and an unknown UUID. Its nested `check` verifies status codes
and records public responses. It confirms completion, fill/click history, offline
mode and absence of query/page/argument content from returned data. `main` uses a
temporary database, reserves an OS-selected loopback port, runs a Uvicorn server
on a helper thread, waits for startup, times the requests with `perf_counter`, and
requests graceful shutdown/join before removing the temporary database. Only
Uvicorn runs on that helper thread; the browser still lives in one request worker.

`tests/test_api.py` keeps the existing unittest test runner and uses
[FastAPI's TestClient](https://fastapi.tiangolo.com/tutorial/testing/). `APITestCase`
creates a temporary database/app, supplies an explicit loopback test peer and
patches live client creation to fail before any network call. `seed_task` creates
redacted history through the real repository. Endpoint tests cover successful
real-browser execution, invalid inputs, both history pages, errors and redaction.
`BlockingModel.chat` pauses the first request at an event so concurrency tests can
verify 409 responses and readable running history before releasing it.
`RecordingRuntime` supplies context-manager doubles and records thread IDs for
every browser/model operation and closer. Resource tests inject failures during
creation, execution and each close; they verify enclosing cleanup and lock release.
The real-browser false-completion test confirms model prose cannot complete a task.

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_api -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip check
```

## Remaining limits

This is an unauthenticated, single-process local development service. Any trusted
local process can use it; peer/Host/Origin checks are not user authentication.
There is no background queue, resume/cancel endpoint, idempotency key, streaming,
distributed lock or multi-process execution coordination. POST keeps its worker
and connection occupied until execution/cleanup finishes. A client disconnect does
not stop synchronous work; avoid automatic POST retries because a prior request
may already have produced a persisted task or browser effects. Graceful server
shutdown should allow the active worker to finish; forced process termination
cannot guarantee cleanup. Existing agent deadlines are cooperative checks between
operations, and no new hard browser/process watchdog is introduced.

Only the existing local search fixture is supported; queries deliberately use a
small ASCII alphabet. History is offset-based and can shift during new writes.
Health checks SQLite accessibility but does not launch Chrome or test live model
credentials. SQLite lock contention/storage failure returns 503 after the existing
database timeout. A failed final write can leave an incomplete record, as already
documented in Milestone 08. Browser-internal background traffic is outside the page
request guard; the fixture itself makes no external requests. Installed Chrome is
required. Current Starlette emits a third-party deprecation warning for the existing
HTTPX-based TestClient; it remains functional in the tested pinned FastAPI version.
