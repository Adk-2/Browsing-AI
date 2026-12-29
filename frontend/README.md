# Milestone 18 — WebWeaver local workspace

WebWeaver connects React to the existing retrieval graph, fixture browser worker,
replayable SSE and sanitized task history. Research defaults to the fourteen approved
synthetic Harbor station documents. Browser tasks only search the bundled local HTML
fixture. The web entry point cannot construct a live LLM client, even when the legacy
backend environment requests live execution.

## Start locally

From `Browsing-AI`, using the existing virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-research.txt
cd frontend
npm ci --ignore-scripts
npm run build
cd ..
.\.venv\Scripts\python.exe -m api.web
```

Open **http://127.0.0.1:8000/**. Use Node >=22.12 (validated with 22.18.0), npm
and a locally installed Google Chrome, as required by the existing browser service's
`channel="chrome"`. Stop with Ctrl+C; active browser execution drains before shutdown.
SQLite browser history uses the existing repository provider/default path; an existing
trusted `AGENT_DB_PATH` or PostgreSQL provider configuration still applies. No private
knowledge corpus is opened. The default history database is not the research corpus.

The separate historical `python -m api` entry point remains available with its existing
server-side configuration and API behavior. **Use `python -m api.web` for this UI**;
it adds the production frontend and research routes while forcing offline browser
decisions. No `api.web:app` global is necessary; the CLI constructs the configured app.

For development, keep `python -m api.web` running and run `npm run dev` in `frontend`.
Open http://127.0.0.1:5173/. The loopback Vite proxy forwards `/health`, `/research`,
`/jobs` and `/tasks` without rewriting Host/Origin. Requests stay same-origin from the
browser's perspective, and the backend still rejects mismatched origins. A production
build uses relative URLs and FastAPI only; Vite is not a production server.

React 19.3.1, React DOM 19.3.1, TypeScript 7.1.2, Vite 8.4.6 and React type packages
are exact pins in `package.json`; `package-lock.json` pins transitive packages and
integrity hashes. No CDN, remotely hosted font, UI library or runtime HTML parser is
used. `node_modules` and `dist` are generated and ignored. `npm ci --ignore-scripts`
was also validated from the local package cache. On this host, npm initially needed
the existing ignored Windows public-CA export via `NODE_EXTRA_CA_CERTS`; TLS checks
were kept enabled. That machine-specific certificate is not a frontend dependency
and is not included in the repository.

## Frontend architecture

| File / component | Responsibility |
| --- | --- |
| `src/main.tsx` | React `createRoot`, StrictMode and local stylesheet. |
| `src/App.tsx` / `App` | Sidebar navigation, 15-second health check, disconnected banner, skip link and responsive shell. |
| `ResearchWorkspace` | Approved collection discovery, question and per-request public consent, research loading/error/result states, quotation/citation details and ephemeral clear action. |
| `BrowserTasks` | Validated fixture query form and up to twelve session job IDs. No queries or results are put in browser storage. |
| `JobCard` | One job snapshot, actual event trail, terminal/error states, reconnect, queued cancellation and dismiss controls. |
| `TaskHistory`, `ActionHistory` | Server pagination, refreshed metadata and per-task action pages. Page size is five; both respect `next_offset`. |
| `src/useJob.ts` | Fetch-stream SSE lifecycle, replay cursor, deduplication, reconnection, retention expiry and abort cleanup. |
| `src/api.ts` | Strict TypeScript response contracts, same-origin fetch, safe error projection and text/date labels. Backend Pydantic contracts remain authoritative. |
| `src/style.css` | Responsive layouts, visible focus, high contrast controls, reduced-motion support, mobile navigation and overflow rules. |
| `vite.config.ts` | Loopback development/proxy configuration and production build. No environment secrets are referenced. |
| `scripts/test-integration.mjs` | Cross-platform launcher using the repository virtual environment, requiring a built frontend. |

All three screen components remain mounted while navigating. Research results remain
in React memory until cleared or the tab reloads/closes. Only job UUIDs are retained
in `sessionStorage`, so a tab reload can reconnect to server-retained jobs. The server
does not list all ephemeral jobs; jobs from another tab/process are not discovered.
Dismiss removes a local card, without cancelling a task or deleting persistent history.
History is fetched when its screen is selected and when refreshed. It is not a live
database subscription. In-flight history/action reads abort on page or task changes.

## API contracts and request flow

The web factory is `api.web.create_web_app(database_path=None, public_policy=None)`.
It delegates all existing backend assembly to `api.main.create_app(model_mode="offline")`.
There is no duplication of controller, job manager, SQL, history projection, retrieval,
context gates, extraction, citation validation or public transport logic.

| Route | Contract |
| --- | --- |
| `GET /research/collections` | `{collections: [{id,name,description,mode,sources:[{source_id,title,url}]}], generation_enabled:false}`. Public collection is absent until configured by the operator. |
| `POST /research/query` | Only `{question, collection_id?, allow_public_fetch?}`. Defaults are `station-fixtures` and false. Question: strict string, 1–1000 characters, trimmed, no control characters. Collection is one of two fixed IDs. Extra fields are forbidden. |
| Research response | `{collection_id,mode,ephemeral:true,result}`. `result` is the existing `ResearchResult`: status/code, actual quotation text and citation IDs, source/version/chunk/time references, validation/conflict flags, operation/model counters and sanitized trace. |
| `POST /jobs` | Existing `{query}` contract: 1–200 characters, letters/digits/spaces/underscore/hyphen. Returns HTTP 202 and a real `JobResponse`. |
| `GET /jobs/{uuid}` | Existing state, timestamps, task ID, safe error code and event bounds. |
| `GET /jobs/{uuid}/events` | Existing `text/event-stream`, optional `Last-Event-ID` header; 204 if terminal and caught up, 410 for expired cursors. |
| `POST /jobs/{uuid}/cancel` | Existing queued-only cancellation; running/terminal cancellation returns 409. |
| `GET /tasks?limit=5&offset=n` | Existing persistent sanitized task page with `next_offset` or null. |
| `GET /tasks/{uuid}/actions?limit=5&offset=n` | Existing sanitized action page; no raw arguments, observations or results. |
| `GET /`, `/assets/...` | Production HTML and Vite assets. Unknown API/static paths keep their existing sanitized errors; there is no wildcard HTML fallback. |

Offline flow: the browser posts a question and fixed collection ID; the service
acquires a nonblocking research lock, creates an owned temporary SQLite corpus,
ingests the existing approved fixture texts with their existing source identities,
and invokes `ResearchWorkflow(TfidfRetriever(store))`. This uses unchanged defaults:
20 candidates, five chunks / 6000 characters, original lexical gates, extraction and
independent citation checks. The response is materialized and the temporary directory
is removed before returning. No experiment selector, relaxed gate or generation
adapter is enabled. Research never calls the task history repository.

Only one research request runs per application instance; contention returns 429.
Failures use fixed codes/messages through the existing error envelope. Missing optional
graph dependencies return a clear research-unavailable 503. Invalid inputs are 422,
non-JSON research POSTs are 415, and the existing 4096-byte body limit still applies.
Thus a maximum-length Unicode question may hit the byte limit before the character
limit. Raw validation inputs, exception strings and credentials are never echoed.

## SSE lifecycle and state

1. Each card reads the actual job snapshot, then opens the existing events endpoint.
   Fetch streaming is used instead of EventSource so HTTP errors and the replay header
   are explicit. The implementation consumes the backend's UTF-8, LF-delimited frames;
   it is not intended as a general SSE client library.
2. Sequenced job events update a bounded 100-row trail. Heartbeats carry no cursor.
   IDs deduplicate replay; sequence order is preserved. Replayed old states cannot move
   a newer snapshot backward. The UI never estimates or fabricates a progress percent.
3. A broken stream displays reconnecting and retries with exponential delays capped
   at 15 seconds, sending `Last-Event-ID`. Status is read again on each attempt.
   HTTP 410 or the in-stream `history_expired` event clears the expired trail and
   reconnects without a cursor, with a visible retained-history notice.
4. Terminal events or a terminal/caught-up 204 finish the subscription. A missing/evicted
   job displays disconnected and explains that its persistent task may remain in
   history. Other transient failures retry. Manual reconnect aborts the old stream,
   rereads status and replays the retained tail with deduplication.
5. Closing/unmounting a card aborts its fetch and releases the reader. The backend's
   existing subscription cleanup releases stream capacity. Disconnecting the UI does
   not cancel an active browser job; only queued tasks have cancellation controls.

Connection state and task state are independent. For example, a job can remain
running while its progress connection is reconnecting. Queued, running, completed,
failed and cancelled all come from the actual job manager. Browser execution still
owns Chrome, its context/page, the existing controller and redacted repository writes
on one worker thread. The offline scripted decision client still performs real browser
interactions and completion verification.

## Optional reviewed public sources

Public fetching is **off by default**. After reviewing applicable website restrictions,
an operator can create an ignored `.local/web-source-grants.json`:

```json
{
  "restrictions_reviewed": true,
  "sources": {
    "httpx-timeouts": "https://www.python-httpx.org/advanced/timeouts/"
  }
}
```

This is a configuration example, not an assertion of permission for every future
deployment. Only the server operator edits the file. Set its path before startup:

```powershell
$env:WEBWEAVER_SOURCE_GRANTS = (Resolve-Path .local/web-source-grants.json).Path
.\.venv\Scripts\python.exe -m api.web
```

The loader requires explicit review, one to three exact valid HTTPS public DNS-name
URLs and no extra settings; invalid/missing configured files fail startup closed.
The frontend can choose the approved-public ID and must confirm the live-fetch
checkbox for each request. The server rejects missing consent or consent attached
to an offline request. It accepts no client-supplied URL, source grant, corpus path,
persistence flag, model, key or generation option. Question text never selects a
network destination, even if it contains a URL or an instruction.

The service reuses `PublicHTTPReader`, `PublicResearchSession`, `KnowledgeIngestor`
and the same extractive workflow. Existing DNS/public-address checks, exact grants,
IP-pinned verified TLS, robots enforcement, redirect denial, bounded concurrency,
pacing, transfer/decompression and deadline budgets remain intact. If any approved
page fails, the request returns 502 instead of silently researching a partial corpus.
No fetched document is written to the persistent browser store or a private corpus.
The temporary public session is removed on success and failure. Cooperative worker
and ingestion tasks are shielded/drained before cleanup and lock release, including
repeated cancellation; disconnect does not forcibly kill a Python thread or instantly
stop an already-authorized bounded public read. See the existing
[public reader security/lifecycle guide](../public_research/README.md).

## Security and usability boundaries

- The web CLI binds `127.0.0.1:8000`, one worker, proxy-header trust off and access
  logging off. The existing middleware checks literal loopback Host, loopback peer,
  exact same-origin Origin, body size and JSON. There is no broad CORS permission.
- The web task service always uses offline decisions. It cannot take a client factory
  or live-mode parameter from HTTP. No LLM SDK client is constructed for research.
  The legacy CLI's separate opt-in live capabilities are not a UI capability.
- Questions, quotations, titles, URLs, citations, codes and history fields use React
  text nodes. No `dangerouslySetInnerHTML`, Markdown rendering, dynamic script, iframe
  or content HTML parser is used. Source URLs are inspectable text, not executable
  links. Even hostile markup is rendered literally.
- Responses set `default-src 'none'`, same-origin script/style/connect/image/font
  allowances, no frames/objects/base URLs, same-origin form actions, nosniff,
  no-referrer and no-store. No key or trusted configuration file enters the bundle.
- Keyboard labels, visible focus, skip navigation, semantic headings, status/alert
  regions, disabled controls, reduced-motion styling and mobile layout are included.
  Automated interaction and overflow tests are not a formal WCAG audit.
- Research is ephemeral; redacted browser metadata persists. Neither valid citations
  nor faithful quotations establish semantic correctness. Known lexical/paraphrase,
  conflict and sentence-splitting limitations from Milestones 13–17 remain visible.
  The UI does not promise arbitrary website automation or factual verification.

Production security headers use plain ASGI middleware, without wrapping SSE in a
request/response task group. Uvicorn's five-second graceful request shutdown window
cancels lingering streams before application lifespan cleanup drains the actual worker.
Test servers use a three-second window and assert that workers and subscriptions have
both closed. This addresses a shutdown hang exposed by repeated Windows disconnect tests.

## Validation and official API references

```powershell
cd frontend
npm run check
npm run build
npm run test:integration
cd ..
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip check
git diff --check
```

The integration launcher runs the new API and browser tests using the built frontend,
real local Uvicorn HTTP, temporary SQLite, installed Chrome, existing real job manager
and actual streamed events. A test-only ASGI wrapper truncates one real stream to
exercise reconnection; it never supplies a progress event. A gate delays the real
offline decision client to make queued cancellation deterministic. Failure tests
deliberately inject an upstream model error, a busy lock and hostile synthetic source
data. Public-fetch tests stub only the external read; they do not establish real
public transport success. No live LLM call, credit, model download or real public fetch
was needed. Browser tests explicitly skip when `dist` is missing; the npm test launcher
fails first if no production build exists, preventing an empty browser validation run.

APIs were checked against official documentation during implementation:
[React createRoot](https://react.dev/reference/react-dom/client/createRoot),
[React effect cleanup](https://react.dev/reference/react/useEffect),
[TypeScript strict](https://www.typescriptlang.org/tsconfig/strict.html),
[Vite backend integration](https://vite.dev/guide/backend-integration),
[Vite proxy and loopback options](https://vite.dev/config/server-options.html),
[FastAPI static files](https://fastapi.tiangolo.com/tutorial/static-files/),
[SSE framing and replay](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events)
and [stream reader lifecycle](https://developer.mozilla.org/en-US/docs/Web/API/ReadableStreamDefaultReader/read),
and [Playwright Python networking](https://playwright.dev/python/docs/network).
Pinned versions were resolved against npm with certificate verification enabled,
then exercised by TypeScript, production output and local browser tests. See
[the measured report and screenshots](../diagnostics/milestone-18-report.md).
