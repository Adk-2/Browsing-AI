# WebWeaver

Internet research Increment 1 is implemented as an explicit opt-in alongside the
existing offline demo. See [setup, limits and observed validation](docs/internet-research.md).
The historical portfolio description and milestone measurements below describe the
previous offline application; they do not establish live research acceptance.

**A local-first research and browser automation engineering portfolio.**

WebWeaver connects a React workspace to a constrained Python browser agent,
quote-based research, actual streamed progress and redacted persistent history.
The engineering problem is making execution inspectable and reproducible while
keeping authorization, evidence validation and resource ownership outside model output.

The supported web app uses **scripted offline decisions and synthetic fixtures**.
The browser really fills/clicks a local search form; research retrieves persisted
chunks and validates quotations. These are not demonstrations of arbitrary website
automation or live-model accuracy. No key or paid service is required.

[Architecture](docs/architecture.md) · [Engineering case study](docs/engineering-case-study.md) ·
[Four-minute demo](docs/demo-guide.md) · [Final evaluation](diagnostics/milestone-20-report.md) ·
[Release checklist](docs/release-checklist.md)

## Supported functionality

- **Research:** approved collections, exact quotations, citations/source metadata,
  abstentions and errors. Results and corpora are ephemeral.
- **Browser tasks:** bounded local-fixture searches, real SSE progress/replay,
  reconnect controls and queued-only cancellation.
- **History:** paginated, persistent redacted browser-task/action metadata.
- **Operations:** non-root containers, owned SQLite history, readiness checks,
  bounded JSON metrics and sanitized request/job correlation logs.
- **Separate opt-ins:** reviewed server-granted public HTTPS reads and an optional
  PostgreSQL repository. Redis is a synthetic cache experiment, not the job queue.

Arbitrary URLs, private-corpus uploads, remote multi-user access and live LLM
creation are unavailable through the frontend. The existing capped Milestone 17
experiment requires separate explicit authorization and invocation.

## Actual frontend

Real captures with synthetic fixture output, recorded in Milestone 18. The serving
and frontend behavior was not changed for final evaluation.

![Research workspace and expanded actual citation](diagnostics/milestone-18-desktop.png)

<details>
<summary>Browser progress, persistent history and mobile layout</summary>

![Real browser job progress](diagnostics/milestone-18-jobs.png)

![Sanitized task and action history](diagnostics/milestone-18-history.png)

![390-pixel research workspace](diagnostics/milestone-18-mobile.png)

</details>

## System architecture

```mermaid
flowchart LR
    UI[React workspace] --> API[FastAPI web / loopback boundary]
    API --> Jobs[Bounded FIFO job manager]
    Jobs --> Service[TaskService / one worker]
    Service --> Agent[AgentController / authorization and budgets]
    Agent --> Tools[Validated ToolDispatcher]
    Tools --> Browser[Playwright / local fixture]
    Service --> History[RepositoryProvider / redacted history]
    History --> SQLite[SQLite default / owned volume]
    History -. optional .-> PG[PostgreSQL]
    Jobs --> SSE[Sequenced SSE / bounded replay]
    SSE --> UI
    API --> Research[WebResearchService / temporary corpus]
    Research --> Retrieval[KnowledgeStore / TF-IDF]
    Retrieval --> Graph[Bounded LangGraph workflow]
    Graph --> Answer[Extraction / citation checks]
    Answer --> UI
    Research -. reviewed opt-in .-> Public[PublicHTTPReader / exact HTTPS grants]
    API --> Metrics[Local metadata logs and metrics]
```

The [architecture review](docs/architecture.md) maps every node to code, documents
both complete call chains and separates persistent browser history from temporary
jobs, research state and process-local metrics.

## Stack

| Layer | Actual implementation |
| --- | --- |
| Frontend | React 19.3.1, strict TypeScript 7.1.2, Vite 8.4.6, responsive CSS; exact npm pins/lockfile |
| Backend | Python 3.12, FastAPI 0.169.1, Uvicorn 0.58.0, Playwright 1.65.3, Pydantic v2 |
| Research | 80-word/20-overlap chunks, TF-IDF/cosine retrieval, bounded evidence, LangGraph 1.3.6 |
| State | SQLite default; optional Psycopg PostgreSQL; bounded in-memory jobs/SSE |
| Deployment | Digest-pinned Docker stages, hash-checked wheels, matching bundled Chromium, UID 10001 |
| Validation | unittest, real local HTTP/Playwright fixtures, isolated Docker/DB checks, local self-hosted CI workflow |

The Groq adapter is a separate experimental capability. No provider, embedding
model download or paid service is needed by the supported offline path.

## Local installation and startup

From `Browsing-AI`, using PowerShell, Python 3.12, Node >=22.12 and installed Chrome.
These setup commands are for a fresh checkout; reuse an existing environment.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --only-binary=:all: -r deployment/requirements.lock
cd frontend
npm ci --ignore-scripts
npm run build
cd ..
.\.venv\Scripts\python.exe -m api.web
```

Open **http://127.0.0.1:8000/**. The web entry point forces offline decisions even if
legacy configuration requests live mode. No `.env`/API key is needed. Browser history
defaults to `agent.db`; trusted `AGENT_DB_PATH` selects a separate local file. Research
uses separately owned temporary databases. Ctrl+C drains active execution. Do not
stop another process already using port 8000. See the [frontend guide](frontend/README.md)
for development and [deployment guide](deployment/README.md) for platform/certificate details.

## Docker startup — verified Linux/WSL option

On the verified Linux/amd64 WSL Docker host, from this repository:

```bash
python3 -m deployment.build --target runtime
docker compose -f compose.local.yml up -d --no-build --wait
```

Open **http://127.0.0.1:8000/**. Host networking retains a loopback-only listener;
bridge peers and forwarded headers are not trusted. Stop without deleting history:

```bash
docker compose -f compose.local.yml stop
docker compose -f compose.local.yml down
```

The named history volume remains. Do not add volume-removal flags or prune existing
data. Other Docker Desktop/macOS/architectures are unverified. CI requires an explicitly
provisioned local runner; no remote run, image push or deployment has occurred.

## Reproduce final evaluation

Build the frontend first. These commands make no live LLM call or public research
fetch. Setup/build package downloads are separate from the offline evaluation.

```powershell
.\.venv\Scripts\python.exe -m final_evaluation.run --output .local/milestone20-evaluation.json
$env:WEBWEAVER_SCREENSHOT_DIR = ".local/final-regression-screenshots"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m answer_quality.run --output .local/milestone20-quality-raw.json
.\.venv\Scripts\python.exe -m answer_quality.review .local/milestone20-quality-raw.json --judgments answer_quality/reviews/offline-v1.json --output .local/milestone20-quality-reviewed.json
.\.venv\Scripts\python.exe -m security_evaluation.run --output .local/milestone20-security.json
.\.venv\Scripts\python.exe -m final_evaluation.audit --output .local/milestone20-audit.json
```

The final runner permits at most three repetitions. It uses existing fixed development
questions, actual HTTP services and existing browser tests. Failed/skipped scenarios
remain in the report; operational failures return nonzero. No algorithm, gate, prompt
or threshold was tuned against reference answers. The already-exposed held-out quality
replay is a regression check, not a new independent generalization study.

On the Linux/WSL host, using the existing images or building the test image if absent:

```bash
python3 -m deployment.verify_container --output .local/milestone20-container.json
python3 -m deployment.build --target tests
python3 -m deployment.database_checks
```

Container checks retain their newly owned history volume; database checks use new
tmpfs services. Existing databases, credentials and volumes are not mounted or removed.

## Actual measured results

See the [final report](diagnostics/milestone-20-report.md) and
[machine-readable scorecard](docs/evaluation-results.json) for denominators, latencies,
failures and environments. Small fixture samples are not production reliability estimates.

| Track | Observation |
| --- | --- |
| Authorized browser search | **3/3 completed**, 15 actual events per run; mean POST-to-SSE-terminal **3,472 ms**, n=3 |
| Unauthorized scenarios / queued cancellation | **3/3 / 3/3 passed**; scripted proposals and a gated real offline decision client |
| Ordinary SSE disconnect/reconnect | **3/3 passed**, real stream truncation and Last-Event-ID replay |
| Additional expiry recovery | Initial **0/1**; isolated recheck **1/1**. Failed timing-sensitive assertion remains recorded |
| Default research, 25 questions | **7/21** answerable questions returned answers; **5/21** reference-complete; **14/21** false abstentions |
| Citation / unanswerable behavior | **7/7** quote-bearing answers passed citation/substr checks; **4/4** unanswerables abstained |
| Separate frozen quality replay | Default A **5/14 fully correct** under existing answer-bound assistant review; nine incorrect, not independent human validation |
| Container lifecycle | **1/1** startup/history-recreation/active-shutdown scenario passed; readiness **6.305 s**, shutdown **3.648 s** |
| Dedicated databases | **23/23 passed** on isolated PostgreSQL/Redis; historical Windows forwarding issue is not declared repaired |
| Final sequential regression | **352 passed, 24 optional skips**, 376 collected; prior failed trial remains in the report |

The initial final-regression run had one async-reader recovery assertion failure
(351 passed, one failed, 24 optional skips). Its log and a separate sequential rerun
are retained in the report. The sequential rerun passed in 139.136 seconds without
source or timeout changes. Passing selected checks is not an unqualified release
certificate. Live-model semantic accuracy, public deployment and remote CI remain
**unmeasured**. This milestone consumed zero LLM credits or paid cloud resources.

## Security and limitations

Strict schemas, exact target grants, authorization before effects, completion receipts
and cooperative budgets constrain execution. Loopback peer/Host/exact Origin checks,
body limits and plain-text React rendering protect the web boundary. Public reads also
require reviewed server grants, per-request consent, public DNS/IP checks, pinned
verified TLS, redirect refusal and bounded reads. Logs/history omit private questions,
evidence, raw tool arguments and arbitrary errors.

These controls do not supply remote authentication, multi-tenant ACLs, DLP for approved
sensitive content, arbitrary-web safety, prompt-injection immunity, preemptive thread
termination or semantic truth. Citations can be valid while answers are incomplete or
wrong. Only redacted browser history persists; jobs and metrics reset after restart.
The large image, timing-sensitive checks and RAG failures are explicit limitations.

[Architecture/security](docs/architecture.md) · [Case study and future work](docs/engineering-case-study.md) ·
[Historical evidence index](docs/milestone-index.md) · [Release review](docs/release-checklist.md).
No staging, commit, tag, publication or push is authorized by these documents.
