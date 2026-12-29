# Milestone 19 — containerization, CI and observability, 2026-12-29

Implemented a reproducible multi-stage application image, non-root local deployment,
isolated smoke/database checks, a local self-hosted GitHub Actions workflow and
bounded sanitized observability. The packaged application passed real research,
browser/SSE, history-recreation and shutdown validation. Read the
[deployment/architecture guide](../deployment/README.md) for commands and contracts.

**Live LLM calls/tokens/credits: 0. Paid cloud resources: 0. Images/Git pushed: none.**
No actual GitHub Actions run or runner registration occurred. CI-equivalent commands
ran locally; GitHub service integration is not claimed as tested.

## Inspected and preserved state

Entry HEAD was `93ad2ec` with a clean working tree. Inspected actual Python/frontend
requirements, lockfile, browser launch sites, graph/reader lifecycle, ASGI boundary,
jobs/history and Milestone 18's PostgreSQL report. Existing milestone behavior,
permissions, schemas, datasets, budgets and extractive defaults are preserved.
Milestone 18 screenshots generated during local regressions were restored to their
original committed bytes. No existing data, private corpus, credential or volume was
deleted or modified. No staging, commit, Git reset or push was performed.

New production/runtime files are `Dockerfile`, `.dockerignore`, `browser/runtime.py`,
`api/observability.py`, three Compose configurations and the deployment utilities.
Existing API assembly/jobs/research/service/web modules now connect bounded metadata
diagnostics. Browser launch sites in the two runtime services and relevant tests/demo
use the trusted two-value runtime selector. Default local Chrome behavior remains;
the container uses the exact bundled Chromium revision. The regression image includes
the existing memory/demo modules required by subprocess tests. Frontend production
source, existing development requirement ranges and security/data defaults were not
changed. No new Python runtime library was introduced for observability.

## Actual Docker environment and packaging

Verified Docker Engine **29.10.2**, Compose **5.8.1**, Linux/amd64 in WSL
`Ubuntu-Recovery`. The immutable official Playwright Python base supplies Ubuntu Noble,
Python **3.12.3**, Chromium and headless shell **159.0.8154.6, revision 1255**, matching
the installed **Playwright 1.65.3** package. The frontend builder uses Node **22.18.0**.
The host Windows Python environment remains **3.12.4**. Official dependency APIs,
image digests, PyPI wheel hashes and the official checkout action reference were
verified with TLS enabled; the guide links those sources.

The four stages are frontend compilation, hash-checked binary wheel download,
production runtime and a separate test target. Existing frontend pins/npm lock are
used, along with a new 53-package Python wheel lock derived from reviewed installed
versions. The lock includes existing graph/database extras; PostgreSQL/Redis services
are still optional. The build uses an allowlisted context, explicit source copies and
an optional ephemeral CA secret, without host credentials/caches/data. It installs
Python wheels from the built wheel directory without an index in the final stage.

Base digests:

```text
Playwright Python v1.65.3-noble
sha256:480ed4660a817474a498c4d4f8cd58871a6d4354e57aa048d8ed53c3f2cc17f6
Node 22.18.0-bookworm-slim
sha256:752ea8a2f758c34002a0461bd9f1cee4f9a3c36d48494586f60ffce1fc708e0e
```

Production runs UID/GID 10001:10001, one offline application worker, read-only root,
capabilities dropped, no-new-privileges, init process, private shared memory and a
bounded tmpfs. SQLite uses an explicitly owned `/data` volume; corpora use `/tmp`.
No privileged container, host IPC, Docker socket mount, public port binding, Kubernetes
or external observability service is introduced. The official base is large and
contains unused browser families; image size is a documented cost rather than a
claimed optimization. Immutable pins are not a claim of byte-identical image builds.

## Networking and security validation

The isolated smoke service has `network_mode: none`, no published ports and no
external network. Actual HTTP is exercised from inside the namespace. The optional
Linux/WSL local deployment uses host networking while the application continues to
listen only on **127.0.0.1:8000**. It does not bind all interfaces or trust bridge peers.
The existing Host, exact Origin, loopback peer, body-size, JSON and forwarded-header
restrictions are retained. New regression tests explicitly deny non-loopback peers
even with forged forwarding headers.

The host verification reached the app from WSL loopback and refused its `eth0`
non-loopback address. Mismatched Host and Origin were rejected. A controlled Windows
request during the active WSL deployment returned HTTP **200**, `model_mode: offline`.
This verifies that specific application port/path, not universal Windows/WSL forwarding.
Other platforms and Docker bridge publishing remain unverified/unsupported.

Runtime inspection checked the non-root UID, data-directory ownership, absent private
and development directories, matching installed browser executable, built assets,
read-only root, lack of privileged/socket mounts and no published ports. Research
remains fixture-default, generation-disabled, temporally isolated and cleaned up.
Public source granting is unchanged and was not enabled or fetched in validation.

## CI/CD implementation and execution distinction

The workflow checks out the verified immutable `actions/checkout` v4.2.2 commit with
read-only permissions and no persisted credentials. It uses a fresh run/attempt
checkout path with `clean:false`, avoiding removal of a local runner's existing data.
Runs serialize. A self-hosted Linux x64 runner carrying `webweaver-local` must be
explicitly provisioned; no paid hosted runner or automatic registration is created.
Only trusted main/master pushes and manual dispatch trigger it; untrusted PRs do not
execute on a Docker-capable local host.

Steps compile/type-check the frontend, install hash-checked Python dependencies,
package the matching browser, run the complete suite/actual HTTP browser tests with
no network, validate the container and run dedicated database integration tests.
There is no registry login, image publication, cloud deployment or paid model step.
Docker runs on the runner host, never through a container socket mount.

Those build/test/smoke/database operations were performed locally on real Docker.
Workflow YAML parsed and the checkout SHA was verified using `git ls-remote` against
the official repository. **GitHub Actions scheduling/execution was not invoked.**
No hosted-runner success, remote deployment or published artifact is claimed.

## Observability and privacy

Native ASGI measurement forwards each frame immediately, adds a generated
`X-Request-ID`, and records header latency, full request/stream lifetime and actual
response status/completion. The client's correlation header is ignored. Route names
are finite families; raw paths/queries are discarded. Stored job submission UUIDs
propagate into the worker context and join queued/completed/outcome/duration records
without changing event payloads, cancellation or SSE replay behavior.

Research uses existing sanitized node traces for stage intervals, records ingestion
wall time and fixed failure codes, and includes no question/answer/source data.
Trace intervals include graph-routing overhead; they are not exact CPU timings.
Usage counters derive from existing persisted reported model requests/tokens. Offline
script requests are explicitly separated from paid provider requests; web research
has no generation adapter and zero provider usage. Storage failures can leave usage
unreported rather than generating an estimate.

`/diagnostics/metrics` is a loopback/same-origin-only, process-local JSON snapshot.
It has fixed method/status/route/node/outcome dimensions, eight-bin noncumulative
histograms, counter saturation and a 256-record in-memory diagnostic limit. UUIDs
appear in logs, never metric labels or the public metric snapshot. Docker logs rotate
at 10 MB × three files. `WEBWEAVER_LOGS=1` enables the dedicated JSON metadata logger;
no external exporter, tracing service or new mandatory dependency is used.

Tests cover hostile header/path/query exclusion, bounded cardinality/retention,
research privacy/failures, actual browser job correlation/duration/zero tokens,
lightweight readiness, forged forwarding headers and immediate SSE first-frame
delivery. Container log review confirmed synthetic questions, quotations and rejected
destination text were absent. Worker/subscription lifecycle records were verified at
shutdown. These are scoped application-log checks, not a universal guarantee about
unrelated runtime/third-party logs.

## Actual measurements and validation

| Check | Measured result |
| --- | --- |
| Runtime build | Passed; measured cached-base build **12.920 s**. Initial image download/build log spans approximately 651 s; the warm measurement is not a cold-download claim. |
| Runtime size | **3,973,353,991 bytes**, about 3.97 GB / 3.70 GiB uncompressed Docker-reported size. |
| Runtime image ID | `sha256:8a804a9bcd7b47d1427f742b85e8779968fddd39ab2495eef58e28db741700b6`. |
| Separate test image | Final build **18.817 s**, **3,975,446,046 bytes**, digest `sha256:8e61d751f4b12f515af70234f5077b41ed6abf828ece06f9ff067727e1dcefe5`. Adds test code/public fixtures and required existing subprocess demos. |
| Container creation / readiness | **1.909 s / 3.676 s** from the smoke runner's start; readiness includes creation and probe overhead. |
| Docker health check | `healthy`, with actual `/diagnostics/ready` checks. Browser viability validated separately. |
| Research | Actual HTTP completed quote/citation result, unanswerable abstention, zero model calls/tokens, temporary corpus removed. |
| Browser job / SSE | Actual packaged Chromium execution, completed task, **15 sequenced events**, real actions/history; browser children closed. No progress was fabricated. |
| Boundary probes | Arbitrary research fields rejected; mismatched Origin/Host and forged forwarding headers rejected. |
| Graceful shutdown | **1.340 s**, with an active browser task and subscribed SSE stream. Stream closed, task completed, worker false/subscriptions zero. Exit **143**, Uvicorn re-raising SIGTERM after cleanup; no forced kill. |
| History after recreation | Original persisted task returned completed after the container was removed/recreated using the same newly owned volume. Replacement readiness **2.001 s**. |
| Linux/WSL host deployment | Host loopback HTTP succeeded; non-loopback refused; Host/Origin checks retained. Docker healthy including health interval in **8.017 s**. Windows loopback also returned 200/offline while active. |
| Frontend | Strict TypeScript and Vite production build passed locally and inside Docker, using the existing npm lock. |
| Windows full offline suite | **376 tests, 182.439 s: 352 passed, 24 optional skips, zero failures/errors.** |
| Windows final targeted checks | **25 passed in 23.772 s**, including the memory subprocess demo after browser-profile integration and all nine new observability tests. |
| Linux image full offline suite | Final image: **376 tests, 58.659 s: 352 passed, 24 optional skips, zero failures/errors.** |
| Dedicated real databases | **23 tests, 5.162 s: all passed, zero skips/errors**, orchestration 12.385 s. Existing PostgreSQL/Redis cases, not database doubles. |
| Python environment | Existing `pip check` found no broken requirements; no host Python dependency change was made. |
| Final source/artifact checks | Eleven new Python files parsed, four YAML documents parsed, 28 local documentation links resolved, `git diff --check` passed, and all four prior milestone screenshots matched their original committed bytes. |

The ordinary skips are the unchanged 23 opt-in database tests and one unavailable
semantic-model experiment. Dedicated database execution covers those 23 separately.
All nine new observability tests and existing ten frontend/actual HTTP browser tests
ran in both platform suites. Docker tests used no external network and actual
packaged browser fixtures. Existing generation SDK tests remain mocked; model
requests/credits are not inferred from scripted offline decisions.

Validation found and corrected a Compose flow-list tmpfs quoting mistake and a
missing memory-demo file in the first test image. The shutdown validator initially
assumed exit zero and read only stdout; it now correctly checks Uvicorn's post-cleanup
SIGTERM behavior and both Docker log streams, with actual cleanup assertions retained.
Those were validation/packaging fixes, not loosened peer/Origin permissions. Failed
attempts are not counted as passing tests.

## Database investigation and retained resources

Read-only checks showed the original `browsing-ai-databases` PostgreSQL and Redis
containers **stopped at entry and still stopped at completion**, with unchanged
loopback bindings 55432/56379. Their PostgreSQL volume retains its original creation
time `2026-12-28T14:29:43Z`. They were not started, restarted, reconfigured or mounted.
Windows connections while stopped were unavailable as expected. The earlier report's
healthy-container/Windows-refusal scenario was not reproduced by changing its state.

Instead, dedicated immutable PostgreSQL 16.16 and Redis 8.12.2 services ran inside an
isolated shared namespace with loopback-only listeners, fresh ephemeral passwords,
non-root vendor users and tmpfs data. All 23 real integration cases passed, showing
the existing drivers/repositories/cache/browser integration work directly on Linux.
This does **not** establish the root cause or repair of the historical forwarding issue.
No firewall, port proxy, WSL networking, original credential or original volume was
changed. Dedicated tmpfs services were removed after tests; original services remain.

Smoke/local validation removed only each run's newly created containers and retained
its explicitly owned named history volume, including
`ww19-smoke-7530d841b89e_history`. No volume-removal/prune command was used. Images and
build caches remain local. Generated results/logs are under ignored `.local/`, including
`milestone19-runtime-build.json`, `milestone19-test-build.json`,
`milestone19-container-smoke.json`, host/Windows HTTP measurements and platform/database
test logs. No private input, credential file or generated database was added to Git.

## Startup and remaining limitations

In the verified Linux/WSL repository directory, run:

```bash
python3 -m deployment.build --target runtime
docker compose -f compose.local.yml up -d --no-build --wait
```

Open http://127.0.0.1:8000/. Stop with `docker compose -f compose.local.yml stop`;
`down` removes the container while retaining history. See the
[guide](../deployment/README.md) for optional CA handling, test targets, isolated checks,
database isolation, metrics and CI runner requirements.

Remaining limits: Linux/amd64/this WSL environment only is validated; the large official
browser base is not optimized; pins require deliberate security maintenance; arbitrary
bridge publishing/untrusted websites remain unsupported; runtime metrics/log retention
is process-local; browser/history corruption and host kernel stalls are outside simple
readiness; running work still uses cooperative deadlines; host-network mode permits
outbound access subject to existing source grants; the original Windows PostgreSQL
forwarding cause remains unresolved; the semantic-model experiment is unavailable;
and no actual GitHub Actions execution or remote deployment has occurred. Existing
extractive research semantic limitations remain unchanged. No push was performed.
