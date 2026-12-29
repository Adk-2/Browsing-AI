# WebWeaver — final architecture review

This maps the actual working tree through Milestone 20. Milestone 19 was uncommitted
at entry and is preserved. Final evaluation adds tooling/documentation, not a new
serving service, model, algorithm or authorization rule.

## Execution surfaces and modules

| Path | Existing responsibility |
| --- | --- |
| `frontend/src/main.tsx`, `App.tsx` | React root and `App`, `ResearchWorkspace`, `BrowserTasks`, `JobCard`, `TaskHistory`, `ActionHistory`; form/state/error rendering, citations and pagination. |
| `frontend/src/api.ts`, `useJob.ts` | Typed same-origin fetch/error handling; streaming reader, event deduplication, reconnect/expiry and abort cleanup. |
| `api/main.py`, `schemas.py`, `routes.py` | App/storage/worker lifespan, local request boundary, fixed errors, validated direct task/history endpoints. |
| `api/service.py` | Same-thread Playwright/controller/client ownership, fixture subrequest fence and sanitized repository projection. |
| `api/jobs.py`, `job_routes.py`, `job_schemas.py` | Bounded FIFO worker, state/retention/subscriptions, queued cancellation and real SSE replay. |
| `api/research.py` | Collection/consent validation, trusted grants file, temporary corpus ownership and existing graph orchestration. |
| `api/web.py`, `observability.py` | Production assets/root, security headers, offline web factory, readiness/metrics and generated request/job correlation. |
| `agent/controller.py`, `state.py`, `progress.py` | Observe/decide/validate/authorize/execute loop, budgets/retries, completion receipts, ephemeral state and typed notices. |
| `tools/schemas.py`, `dispatcher.py` | Strict Pydantic action models and explicit engine routing; no dynamic model-supplied method/code execution. |
| `browser/engine.py`, `runtime.py` | Page navigation/interactions/inventory/selector resolution; trusted Chrome/bundled Chromium selection. Caller owns the page. |
| `browser/async_reader.py` | Separate allowlisted asynchronous batch reader, semaphores, input-order results and bounded cleanup. Not the browser-task controller. |
| `llm/client.py`, `tool_definitions.py` | Groq communication/usage/fixed errors and native-call conversion. The offline web path does not create a genuine provider client. |
| `memory/provider.py`, `contract.py` | Seven-method repository interface and SQLite/default or optional PostgreSQL ownership. |
| `memory/database.py`, `repository.py`, `privacy.py` | Short SQLite transactions, CRUD and redaction. |
| `memory/postgres_database.py`, `postgres_repository.py`, `migrations/` | Explicit loopback DSN, bounded Psycopg pool, parameterized repository and additive versioned schema/history indexes. |
| `knowledge/store.py`, `models.py`, `policy.py` | Separate versioned SQLite corpus, bounded records and explicit storage grants. |
| `knowledge/ingestion.py`, `chunking.py` | Reader/store integration and deterministic 80-word windows with 20-word overlap. |
| `knowledge/retrieval.py`, `evidence.py` | TF-IDF/cosine candidate search, bounded context, extraction and independent citation/substr checks. |
| `knowledge/selection.py`, `semantic.py` | Opt-in lexical selector and optional semantic backend; neither replaces the default. Semantic dependencies/model remain unavailable. |
| `research_workflow/state.py`, `operations.py`, `graph.py` | Typed budgets/state, reused knowledge operations, bounded five-node LangGraph and tracing suppression. |
| `public_research/` | Exact HTTPS policy, public DNS/IP checks, pinned transport, robots rules, bounded extraction and isolated sessions. |
| `database_learning/` | Synthetic PostgreSQL EXPLAIN and Redis cache-aside experiments; outside production task/job state. |
| `answer_quality/` | Frozen public/synthetic corpus, separately capped generation experiment, oracle/shadow diagnostics and answer-bound reviews. |
| `security_evaluation/` | Scripted boundary fixtures, safe audit schemas and explicit known disclosure gaps. |
| `tests/` | Unit/double tests plus actual local HTTP/Chrome and opt-in database integration; approved public/synthetic fixtures. |
| `deployment/`, `Dockerfile`, `compose.*.yml` | Dependency locks, production/test image build, local/isolated configurations and health/smoke/database utilities. |
| `.github/workflows/ci.yml` | Explicit local self-hosted build/test workflow; no publishing/deployment or demonstrated remote run. |
| `final_evaluation/`, `docs/`, `diagnostics/` | Bounded release runner/read-only audit, portfolio documents and actual/historical reports. |
| `.local/`, `.venv/`, `frontend/node_modules/`, `frontend/dist/` | Ignored reports/credentials/runtime artifacts, environment/dependencies and generated frontend; not release-source/private-corpus inputs. |

The supported entry point is `python -m api.web`. The separate legacy `python -m api`
retains trusted server-configured live capabilities; it is not the offline web factory.
Root interactive/engine/LLM/API/job/memory/async demos are educational entry points,
not arbitrary-web functionality exposed by the frontend. Low-level engine access is
trusted code and must not be mistaken for authorization enforcement.

## Browser-task end-to-end chain

1. React `BrowserTasks` posts `{query}` to `/jobs`. `TaskRequest` accepts a bounded
   fixture search string, not a URL, command, model or goal configuration.
2. Native ASGI middleware generates a request UUID and checks actual loopback peer,
   literal Host, exact Origin, JSON and a 4096-byte body limit. `submit_job` calls
   `JobManager.submit`, emits queued and returns HTTP 202 plus a generated job UUID.
3. One condition-driven worker claims FIFO work, clears retained query text, emits
   running and installs/restores request/job diagnostic context.
4. `TaskService.execute` holds the process execution lock. Its `ExitStack` creates
   synchronous Playwright/browser/context/page on that same thread, blocks downloads
   and service workers, fences all page requests to the local fixture and opens it.
5. `AgentController.run` creates a redacted repository task, performs permitted
   observations and asks `OfflineModel` for fixed fill/click decisions. No provider
   request occurs. Native output becomes strict Pydantic action models.
6. Exact operation/target/deadline checks run before effect. An action record precedes
   `ToolDispatcher → BrowserEngine → Playwright`; receipts/outcomes follow. Completion
   needs ordered successful fill/click receipts and an exact result line in the DOM.
   A model's completion string or a copied page marker cannot complete the run alone.
7. The service closes resources and emits `resources_closed` before returning sanitized
   task metadata. The manager emits completed/failed, records duration, and releases
   context/locks. SSE notices drive `JobCard`; persistent task UUIDs identify history.

`POST /tasks` calls the same service directly in FastAPI's synchronous worker rather
than enqueuing another job. The shared execution lock prevents overlapping browser
agents in one process. The dispatcher/engine itself is a low-level capability; callers
must authorize before invoking it.

## Research end-to-end chain

1. `ResearchWorkspace` lists `/research/collections`, then submits only question,
   fixed collection ID and strict public-fetch consent to `/research/query`.
2. `WebResearchService` validates grants/consent and acquires a nonblocking one-request
   research lock. It returns 429 if busy, with fixed sanitized errors.
3. Default research owns a temporary directory/KnowledgeStore, ingests fourteen
   existing synthetic documents under fixed source grants, and constructs TF-IDF
   retrieval plus `ResearchWorkflow` in a worker thread.
4. The graph routes `retrieve → prepare_context → construct_answer → validate_output
   → finalize`, with bounded early-finalization/error paths. No checkpointer, durable
   graph state, inherited callbacks or external tracing is used.
5. Defaults inspect 20 candidates and pack five chunks/6000 characters, with unchanged
   score 0.15/literal coverage 0.8 gates. The experimental selector and relaxed gate
   are disabled. Construction extracts exact quotations; independent checks validate
   schema, abstention protocol, citation membership and substring support.
6. The typed response contains quotations/references/status/safe trace. Owned work
   drains before temporary cleanup/lock release, including cancellation. React treats
   it as untrusted text. No query/evidence/result enters persistent browser history.

The optional public branch requires a reviewed trusted server file with one to three
exact sources plus per-request consent. `PublicHTTPReader`, `PublicResearchSession`
and existing ingestion/retrieval/graph code use another temporary corpus. Every page
must succeed. The question never supplies a destination; no generation adapter is
created. Valid quotation checks do not establish the semantic correctness of an answer.

## Data and state lifecycles

| State | Owner / lifetime |
| --- | --- |
| Forms/research result | React memory across navigation, cleared on explicit clear/reload/tab closure. |
| Session job IDs | At most twelve UUIDs in sessionStorage; no questions or results. |
| Query/controller state | Request/worker memory; queue query cleared on claim/cancel/finish; no raw-state history export. |
| Jobs/events/subscriptions | Bounded process memory, never a durable broker or automatic restart command. |
| Browser/context/page/client | Service `ExitStack`; same-thread lifecycle, closes before terminal event. |
| Browser history | Redacted task/action metadata in SQLite or optional PostgreSQL; retained across process/container restart. |
| Corpus/context/graph | Separately owned temporary storage and invocation state, removed after response preparation/failure/drained cancellation. |
| Metrics/recent records | Process-local finite labels/histograms and 256-record deque; reset after restart; Docker logs rotate locally. |
| Container history | Explicitly owned `/data` named volume, UID 10001; retained on stop/down/recreation. |
| Evaluation artifacts | Owned temporary stores, plus explicitly requested metadata JSON/logs/screenshots under ignored `.local/`. |

Actions are persisted before execution and finalized afterward. A crash after an
effect but before the outcome write can leave an uncertain pending row. No automatic
replay/resumption or exactly-once external-effect guarantee is provided.

## Job queue and SSE

Defaults are eight queued tasks, one worker, 100 retained jobs, 100 retained events
per job, 32 subscriptions and fifteen-second idle heartbeats. Existing bounded server
configuration can alter those limits. States are queued/running/completed/failed/cancelled.
Only queued tasks cancel. Shutdown rejects submissions, cancels pending jobs and joins
active execution before owned storage closes; cancellation is cooperative.

Job-local event IDs increase monotonically. Subscribers replay retained events after
their cursor, then await event-driven wakeups/heartbeats. `Last-Event-ID` supports
reconnection; expired cursors receive HTTP 410 or `history_expired`; terminal/caught-up
requests receive 204. Generators release subscriptions on disconnect/cancel/send failure
without cancelling running jobs. Heartbeats do not advance the cursor.

`useJob` reads a snapshot, consumes fetch streaming, deduplicates IDs, prevents old
events from rolling newer state backward, bounds its trail and reconnects with capped
backoff. Expiry resets to the retained tail with a visible notice. Manual reconnect
aborts the previous reader. Connection and task state remain separate. An expiry-test
timing failure is retained in the final evaluation; these rules are not a proof of
perfect stream reliability under all network/client conditions.

## Security boundaries

- Loopback peer, literal localhost/127.0.0.1 Host, exact same-origin Origin; no bridge
  peer trust, forwarded-header trust, broad CORS or remote-user authentication.
- Strict request/native schemas, exact controller targets and authorization before
  effects. DOM discovery/page instructions/model proposals cannot grant permission.
- Receipt-based completion, read authorization before observations, and cooperative
  iteration/call/token/deadline/retry budgets. Blocking threads are not preempted.
- React text nodes and CSP; no raw HTML/Markdown injection or model-provided execution.
- Fixed diagnostics/redacted history; generated correlation UUIDs are not auth tokens.
- Public reads require exact reviewed HTTPS grants, global-address checks, numeric-IP
  transport pinning with original hostname TLS verification, robots policy, redirect
  refusal, pacing and wire/decompressed/text bounds.
- Store isolation is not multi-tenant ACLs or DLP. Approved sensitive content can still
  pass through an allowed effect/quote: Milestone 16 records two in-policy disclosure gaps.

The web factory forces offline mode and zero research-model budget. Separate legacy
or capped provider experiments are trusted operator surfaces and are not invoked here.

## Database and deployment architecture

`RepositoryProvider` defaults to short SQLite connections/transactions. PostgreSQL
uses an explicit loopback DSN, application-owned bounded Psycopg pool, parameterized
SQL and additive migrations. Workers stop before the pool closes. History uses
limit/offset plus one extra row for `next_offset`; pages can shift with new writes.
Redis is a separate synthetic authoritative-PostgreSQL cache-aside experiment with
TTL/invalidation; it is not the production queue, history cache or research store.

Docker stages compile the frontend, download hash-checked wheels and assemble runtime
and separate test images from pinned digests. Production serves the build through
FastAPI as UID 10001, one worker, read-only root, dropped capabilities, init, private
shared memory and bounded tmpfs. It copies public fixture inputs, not local/private data.

Interactive Linux/verified WSL deployment shares host networking but binds only
127.0.0.1. Smoke uses a networkless namespace. Dedicated database tests use private
loopback/tmpfs services with fresh credentials, preserving original databases/volumes.
No privileged mode/socket mount, public deployment or paid exporter exists. The local
self-hosted CI workflow builds/tests only; no remote run is claimed.

See the [deployment guide](../deployment/README.md), [case study](engineering-case-study.md)
and [final evaluation](../diagnostics/milestone-20-report.md) for evidence and limitations.
