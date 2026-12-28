# Milestone 10 validation — 2026-12-28

Implemented the local FastAPI backend with synchronous request-owned browser
execution and sanitized persistent task/action history. See
[api/README.md](../api/README.md) for every new file, route, schema, dependency,
service function, resource lifetime and end-to-end HTTP request flow.

## Inspected baseline and Git state

The application repository is `Browsing-AI/.git`, nested inside WebWeaver. HEAD
remains `37ed341` (`Baseline: Milestone 07.1 before permission diagnostics`).
Milestones 07.1–09 already existed as working-tree changes: modified `.gitignore`,
README, controller/state, live agent demo, engine and agent tests; untracked
memory, async-reader, fixture, test and diagnostic files. All were retained.
No commit, staging, reset, deletion or credential-file edit was performed.

Inspected `AgentController`, `BrowserEngine`, Pydantic tools, LLM configuration,
SQLite repository/transactions/redaction, local fixture, existing tests and
requirements before implementation. FastAPI and Uvicorn were absent; HTTPX
0.29.0 was already installed as a Groq dependency.

Before changes:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Actual baseline: **84 tests in 50.189 seconds — OK**, exit code 0.

## Architecture delivered

- `api/main.py`: app factory, peer/Host/Origin checks, bounded JSON transport and
  sanitized errors; `api/schemas.py`: Pydantic HTTP contracts; `api/routes.py`:
  five thin synchronous routes; `api/service.py`: orchestration and offline model.
- `api/__main__.py`: supported local launcher, bound to `127.0.0.1:8000`, one
  worker process, no reload, no forwarded-header trust or request access logs.
- `api_demo.py`: actual Uvicorn/HTTP loopback demonstration with temporary SQLite.
  No server remains running after it exits normally.
- Existing controller/engine/dispatcher are reused directly. The only controller
  override is the injected repository; all permission, budget, retry and
  independent completion-check defaults remain intact.
- All synchronous Playwright construction, navigation, controller work and cleanup
  run directly within one synchronous route worker. No Playwright resource is
  created in a dependency or shared across threads. `ExitStack` attempts every
  enclosing closer even when another closer raises.
- A module-level, nonblocking `threading.Lock` is shared across service/app
  instances in one process. Overlapping execution returns 409 with Retry-After
  and creates no task. GET history/health remain available during execution.
- SQL stays in `MemoryRepository`; its backward-compatible optional pagination
  parameters use bound SQL values. Every transaction still creates/closes a
  separate connection. No transaction spans browser or model work.
- `LLMClient.close()` was added solely for request-owned transport cleanup.
  The async reader and existing agent/model behavior are unchanged.

The request accepts only a bounded ASCII search query, not URLs, arbitrary goals,
commands, selectors, model choices or budget overrides. The service always loads
the existing authorized interaction fixture. Page requests to other destinations
are aborted. Peer/Host/Origin checks reject nonlocal/cross-origin use. Request
bodies, including chunked bodies, are limited to 4,096 bytes before JSON validation.

Public responses whitelist metadata fields. Goal labels are rechecked against a
fixed redacted set. Action arguments, webpage content, raw results, credentials,
conversation, observations and exception text are excluded. Database redaction
and persistence semantics remain unchanged.

Default model mode is `offline`, regardless of existing Groq credentials.
`OfflineModel` scripts allowlisted fill/click decisions and still runs the actual
controller's DOM completion verification. Only explicit server-side
`BROWSING_AI_MODEL_MODE=live` enables `LLMClient` with the existing
`openai/gpt-oss-20b` model. The live branch was tested with an injected mock, never
a real Groq request.

## Dependencies and verification

New direct requirements: `fastapi==0.169.1`, `uvicorn==0.58.0`, and explicit
`httpx>=0.27,<1`. Tested transitive/runtime versions included Starlette 1.11.2,
HTTPX 0.29.0 and existing Pydantic 2.14.4. Installation was restricted to the
project's existing virtual environment. The first network attempt was sandbox
blocked; the authorized retry exposed the local certificate-store configuration.
Installation succeeded with pip's `--use-feature=truststore`; certificate
verification was kept enabled.

Final validation:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip check
git diff --check
```

Actual results:

- **106 tests in 63.065 seconds — OK**, exit code 0, with no failures, errors or
  skips. This is all 84 previous tests plus 22 API tests.
- The focused final API suite also passed: **22 tests in 9.327 seconds — OK**.
- `pip check`: **No broken requirements found.**
- `git diff --check`: passed.
- OpenAPI generated successfully and documented all five operations across four
  paths. `TaskRequest` exposes only the `query` field.
- `git check-ignore` confirmed `.env`, virtual-environment files, Python caches,
  SQLite files/sidecars, browser test outputs and traces remain excluded.

The installed Starlette prints a deprecation warning for its existing HTTPX-based
TestClient and suggests HTTPX2. The tests remain functional; no warnings were
suppressed and no additional HTTP client migration was introduced.

| API test group | Count | Evidence |
| --- | ---: | --- |
| Endpoint tests | 15 | Health, actual offline browser execution, malformed/bounded/extra input, pagination, unknown IDs, action metadata, redaction, false completion, storage/unexpected failures, local Host/Origin/peer restrictions |
| Concurrency | 1 | First model decision paused; overlapping requests receive 409, health/history show running task, another app in the same process shares the lock, original run completes after release |
| Resources/configuration | 6 | Single worker thread identity; failures at launch/context/page/navigation/controller and each closer; enclosing cleanup; lock release; exact fixture guard; explicit live gating; missing model config; HTTP transport closure |

Resource failure subcases cover launch, context creation, page creation,
navigation, controller execution, client close, page close, context close and
browser close. Every owned enclosing resource is still closed, and the process
lock is released. The real false-completion test returns a model completion claim
without executing browser tools; the unchanged controller rejects it, persists a
failed task and the API returns a sanitized 502 with a task ID.

The real successful endpoint test executes an actual fill/click on the local
fixture, then checks completed task metadata and successful action history. The
same test verifies the private query is absent from public responses and the
SQLite file. Another test inserts raw fields into a temporary database to verify
the public metadata projection still excludes arguments/results and redacts goals.

## Actual localhost demonstration

Command:

```powershell
.\.venv\Scripts\python.exe api_demo.py
```

Actual result: exit code 0, **8 verified HTTP requests in 3.0829131 seconds**.
This elapsed value measures the request sequence after server startup, including
the POST's browser lifecycle; it is a demonstration duration, not a throughput
benchmark. The server used an OS-selected `127.0.0.1` port and a temporary SQLite
file; startup/shutdown completed, and the server thread was joined before deleting
the database.

| Request | Actual status/result |
| --- | --- |
| `GET /health` | 200, `ok`, `offline`, no active task |
| `POST /tasks` with a local search query | 201, completed; 2 scripted client calls, 0 tokens, 0 model latency |
| `GET /tasks?limit=1&offset=0` | 200, one redacted completed task |
| `GET /tasks?limit=1&offset=1` | 200, empty page, no next offset |
| `GET /tasks/{created_id}` | 200, matching persisted task metadata |
| `GET /tasks/{created_id}/actions` | 200, successful fill and click, no arguments or raw results |
| `POST /tasks` with a URL-shaped query | 422, fixed `invalid_request` envelope |
| `GET /tasks/{unknown_uuid}` | 404, fixed `task_not_found` envelope |

The demo also asserted that raw query text, page result text, denied URL text and
action arguments did not appear in the response collection. **Live LLM calls: 0;
API credits consumed: 0.** Every browser destination used was the existing local
fixture. No public server binding or public website navigation was introduced.

## Remaining limitations

- Local development only; trusted local processes can call the API. Loopback,
  Host and Origin restrictions are not user authentication. No public deployment
  or reverse-proxy configuration is provided.
- The execution lock is per process. The supported launcher uses one process;
  multiple independent server processes would not share the gate.
- Synchronous POST holds its worker/connection until the run ends. Disconnects
  do not cancel work. There is no queue, cancellation endpoint, idempotency,
  distributed coordination, resume or streaming. Automatic POST retries can
  duplicate runs if a prior response was lost after execution.
- Existing cooperative budgets remain in place; no hard process watchdog is
  introduced. Forced termination cannot guarantee browser cleanup. A failed
  final database write can leave incomplete historical state.
- Only the authorized local search fixture and a deliberately small ASCII query
  alphabet are supported. Real live-mode API execution was not re-verified because
  this milestone explicitly forbids consuming live credits.
- Offset pages can shift while new tasks arrive. Health probes SQLite but not
  Chrome availability or live credentials. Existing SQLite lock timeout still
  applies. Browser-internal background traffic is outside the page request guard.
- Installed Chrome is required; the third-party TestClient deprecation warning
  should be addressed in a future deliberate HTTP client/dependency upgrade.
