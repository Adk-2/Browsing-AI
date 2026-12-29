# Milestone 18 — WebWeaver frontend and backend integration, 2026-12-29

Implemented a local React/strict TypeScript/Vite application with approved research,
actual fixture browser jobs and SSE, and paginated sanitized browser history.
Production HTML/assets are served by FastAPI through the new offline-only web entry
point. Read the [implementation and startup guide](../frontend/README.md) for component
responsibilities, contracts, full request flow, lifecycle and security details.

**Live LLM requests: 0. Provider tokens: 0. LLM credits consumed: 0.** No actual public
research fetch, model download or paid generation was performed. Official dependency
documentation and npm metadata were accessed separately for implementation verification.

## Preserved work and implementation scope

Local HEAD remains `81a8b9e`. The existing Milestone 15–17 modifications/untracked work
were inspected and preserved, including controller/dispatcher security fixes, research
experiments, frozen answer-quality fixtures, reports and tests. Nothing was staged,
committed, reset, deleted or pushed. The legacy API entry point remains available.

Production changes for this milestone:

| File | Change |
| --- | --- |
| `frontend/` | Exact dependency pins/lockfile, strict TypeScript, React screen components, same-origin API client, replayable SSE consumer, responsive CSS, build configuration and integration-test launcher. |
| `api/research.py` | Two narrow research routes, validated request/response contracts, approved fixture collection, trusted public-grant loader, one-request research concurrency and owned temporary corpus lifecycle. |
| `api/web.py` | Offline-only web factory/CLI, FastAPI production asset serving, security headers, no wildcard HTML routing. |
| `api/main.py` | Fixed web error codes and extension of the existing JSON-only POST boundary to `/research/query`. Existing routes/permissions are preserved. |
| `.gitignore` | Ignore generated frontend dependencies/build; retain the lockfile and source. |
| `tests/test_web_api.py` | Thirteen new boundary, workflow, resource, consent and configuration tests. |
| `tests/test_web_integration.py`, `tests/web_server.py` | Ten new real HTTP/Chrome integration tests and owned loopback server/network-fault helpers. |
| README/API guide, this report, frontend guide | Startup, architecture, contracts, official API references, measurements and limitations. |

No backend dependency, browser permission, model, agent budget, repository schema,
credential file, database volume, public reader policy or existing retrieval/selection
default was changed. Frontend dependencies were installed only into the workspace.
Existing Python requirements passed `pip check` without an install or version change.

## Architecture and end-to-end behavior

`App` owns navigation and connection status. `ResearchWorkspace` discovers approved
collections and submits questions. It displays the actual `ResearchResult`: quotations,
citation IDs and source/version/chunk/retrieval metadata, abstentions, failures and
validation limits. `BrowserTasks` submits existing jobs, and `JobCard`/`useJob` render
actual progress and queued-only cancellation. `TaskHistory`/`ActionHistory` consume
existing server pagination. The shared API client uses relative same-origin requests.

Offline research creates a fresh temporary SQLite corpus from the fourteen existing
approved synthetic documents, then calls the existing TF-IDF and LangGraph workflow.
The original lexical gates, five-chunk/6000-character context and extractive answer
path remain in force. Results are materialized and the temporary corpus is removed.
Research questions/results never enter persistent browser history. Screens remain
mounted while navigating, but reload discards research state. Only up to twelve job
UUIDs enter tab-scoped storage so server-retained progress can be recovered.

The web entry point forces `TaskService(model_mode="offline")` regardless of legacy
live-mode configuration. The research workflow has no generation adapter and retains
a zero-model-call budget. The existing real Chrome/controller/fixture verification
path is used for browser tasks; scripted offline decisions are clearly labelled.
The frontend does not claim arbitrary website interactions.

The only new research routes are `GET /research/collections` and `POST /research/query`.
POST accepts a bounded plain-text question, one fixed collection ID and a strict
boolean public-fetch consent field. Pydantic forbids all extra fields. It accepts no
destination URL, corpus path, persistence, source grants, model or generation settings.
Both routes use existing local request and sanitized error boundaries.

Public research requires a reviewed server-side grants file and separate per-request
checkbox consent. The existing exact-URL public reader, isolated public session,
ingestor and workflow are reused. There is no user/model destination discovery, and
any incomplete public collection fails rather than silently omitting failed pages.
Success/failure/cancellation paths drain owned work before temporary cleanup and
lock release. Cancellation remains cooperative; an already-authorized bounded read
can finish after the browser disconnects.

## SSE lifecycle and evidence of real integration

Each job card first reads status and then streams the existing SSE endpoint. The
consumer parses actual server event IDs, ignores unsequenced heartbeats, deduplicates
replay, bounds its trail and prevents older replay from rolling back a newer snapshot.
Network failure reconnects with `Last-Event-ID`, with backoff capped at fifteen
seconds. A 410 or `history_expired` resets the expired trail and shows the retained
tail. Terminal events/204 finish cleanly; evicted jobs explain disconnected state.
Production security headers are plain ASGI middleware so they do not introduce a
separate request/response task group around streams. Repeated Windows validation
exposed a lingering-stream teardown hang with the first middleware implementation;
that failed attempt is retained in `.local/milestone18-frontend-attempt.log`. Native
ASGI projection and bounded graceful request shutdown replaced it. Tests now verify
that the actual worker and stream subscriptions are both closed after server exit.
Manual reconnect and component cleanup abort the old stream/reader. Disconnect does
not cancel a running job. Cancelling a queued job calls the actual cancellation route.

The integration tests use real Uvicorn HTTP and installed Chrome, without fulfilling
or mocking an HTTP response or fabricating progress. The happy-path event trail is
compared by sequence ID to the actual SSE response, including `browser_ready`, action
completion and `resources_closed`. A test-only ASGI wrapper truncates one actual
progress connection, then verifies replay headers and deduplication. Reducing the
real manager's event retention to two produces an actual HTTP 410 and validates tail
recovery. An event gate delays the real offline client's first decision so another
real queued task can be cancelled deterministically.

Controlled failure tests inject a busy research lock and a model exception; the
actual HTTP errors and failed job state must render safely. Public-reader tests stub
only upstream external reads, while running actual local ingestion/workflow and HTTP
routes. They establish consent/failure/isolation behavior, **not successful live public
transport in this milestone**. The existing public-reader regressions continue to run.

## Security, accessibility and responsive presentation

- Production binds only `127.0.0.1`, with one process, access logs off and forwarded
  header trust off. Existing loopback peer/Host and exact same-origin Origin checks,
  JSON validation and the 4096-byte body limit remain intact. No broad CORS rule exists.
- All external content is plain React text: no raw HTML/Markdown injection, automatic
  source navigation, dynamic scripts or iframes. A hostile source/title traverses the
  real workflow and HTTP response; its HTML appears literally, creates no hostile DOM
  nodes and executes no handler/script or outgoing request.
- CSP allows only local scripts/styles/connect/image/font resources, forbids frame
  embedding, objects and base URLs, and limits form submission to self. Responses also
  use nosniff, no-referrer and no-store. No API key or grants file is bundled.
- Labels, headings, skip navigation, visible focus, status/alert regions, disabled
  controls and reduced-motion styling are provided. Keyboard focus and overflow were
  checked at desktop and narrow sizes. This is not a formal accessibility audit.
- Layout tests cover 1440px desktop and 390px mobile, plus 320px, 768px and 1024px
  overflow checks. Screenshot content is actual synthetic fixture output.

## Screenshots

Desktop research result with an expanded actual citation:

![Desktop research workspace](milestone-18-desktop.png)

390px mobile research workspace:

![Mobile research workspace](milestone-18-mobile.png)

Actual completed local browser job and server progress:

![Real job progress](milestone-18-jobs.png)

Persistent, sanitized paginated history and action metadata. This screenshot uses
seven deliberately seeded synthetic records through the real repository and HTTP API;
the separate browser-job test verifies history from actual execution.

![Paginated task history](milestone-18-history.png)

## Actual validation results

Environment: Windows, CPython 3.12.4 in the existing `.venv`, Node 22.18.0, npm 10.9.3,
FastAPI 0.169.1 and the existing pinned Playwright/Chrome. React/React DOM 19.3.1,
TypeScript 7.1.2 and Vite 8.4.6 are exact frontend pins. Official API references are
linked in the implementation guide. npm initially encountered a certificate-chain
error; the existing ignored Windows public-CA bundle resolved it with verification
enabled. No TLS bypass was used.

| Check | Actual result |
| --- | --- |
| Reproducible dependency install | `npm ci --offline --ignore-scripts` succeeded from the resolved lock/cache; 24 packages installed, 25 audited, zero reported vulnerabilities. |
| Strict TypeScript and production build | `npm run build` passed, including `tsc --noEmit`. HTML 0.58 kB, CSS 14.26 kB, JS 240.43 kB; JS gzip 75.32 kB. These are build sizes, not a runtime performance benchmark. |
| Frontend/API integration launcher | `npm run test:integration`: **23 passed in 29.042 s**, zero skips/failures/errors. Includes all 13 new API tests and ten real HTTP/browser tests. |
| Complete ordinary backend and frontend regression | Final rerun: 367 tests in 138.538 s: **343 passed, 24 optional skips, zero failures/errors**. |
| Additional responsive check | One test passed in 6.552 s, covering 390px screenshot/keyboard flow plus 320/768/1024px overflow checks. |
| Opted-in database regression | 367 tests in 286.321 s: **343 passed, 23 errors, one optional semantic skip**. The 23 errors are PostgreSQL connection/setup failures; this run is not reported as passing. |
| Dependency integrity | Existing Python `pip check`: no broken requirements. |
| Diff/source checks | `git diff --check` passed; five new Python files parsed, exact lockfile pins matched, 19 new text files passed whitespace checks, 33 local documentation links resolved and four PNG dimensions/signatures were verified. |

The 24 ordinary skips are the existing 23 real-database opt-ins and unavailable
semantic-model case. All 23 new tests execute when the production build exists.
The complete suite includes all prior browser, API/job/SSE, retrieval, research,
answer-quality and security regressions. Existing SDK tests remain mocked; no paid
generation is invoked by either suite.

The explicit database run was attempted against the existing PostgreSQL 16.16 and
Redis 8.12.2 containers in WSL `Ubuntu-Recovery`. Both were initially stopped. They
started healthy with unchanged bindings `127.0.0.1:55432` and `127.0.0.1:56379`.
Windows could connect to Redis, but TCP connections to PostgreSQL consistently
returned connection-refused (10061), including outside the sandbox. WSL showed the
PostgreSQL loopback listener and healthy container. One PostgreSQL restart did not
restore Windows access. Consequently all 23 database-dependent setup paths errored
before their assertions; no successful real-PostgreSQL claim is made. No firewall,
port proxy, WSL networking, credential, schema or connection-policy change was made
to mask this environment problem. Both containers were stopped after validation,
retaining the existing volume and credentials. Restoring host loopback access and
rerunning `python -m database_learning.run_tests` remains necessary.

Ignored artifacts: `.local/milestone18-offline-tests.log`,
`.local/milestone18-frontend-tests.log`, `.local/milestone18-database-tests.log`,
`.local/milestone18-responsive.log` and package download cache. Build output and
`node_modules` remain ignored. The four requested screenshots are documentation
artifacts, not simulated UI designs.

## Startup and remaining limitations

From `Browsing-AI`, install existing base/research requirements if needed, run
`npm ci --ignore-scripts` and `npm run build` inside `frontend`, then run
`.\.venv\Scripts\python.exe -m api.web`. Open http://127.0.0.1:8000/.
The [guide](../frontend/README.md) also documents Vite development, trusted public
source opt-in and independent frontend/regression test commands.

The known extractive answer-quality limitations remain: lexical gates can abstain
despite useful evidence, sentence splitting can mishandle code/decimals, and valid
citations can still accompany a semantically wrong answer. No stronger semantic,
conflict-resolution, live-public transport or arbitrary-browser capability is claimed.
The web application is a loopback single-user workspace, without remote authentication,
multi-user authorization, research persistence, cross-process job recovery, deep links,
private-corpus upload or unrestricted source discovery. Requests retain cooperative
deadlines. History requires refresh for newly completed tasks. The optional semantic
experiment remains unavailable, and real database validation remains blocked by the
documented host connection failure. No Git push was performed.
