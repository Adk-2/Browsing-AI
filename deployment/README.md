# Milestone 19 — local containers, CI and observability

WebWeaver can run as a non-root Linux container with compiled frontend assets, an
owned SQLite history volume, offline browser decisions and the existing approved
research fixtures. No registry, cloud service, Kubernetes cluster, metrics server,
LLM credential or automatic deployment is needed. See the
[measured implementation report](../diagnostics/milestone-19-report.md).

## Verified environment and networking

The tested environment is **Linux/amd64 Docker Engine 29.10.2 and Compose 5.8.1
inside WSL `Ubuntu-Recovery`**. The application image uses Ubuntu Noble, Python 3.12.3,
Playwright 1.65.3 and its Chromium/headless-shell revision 1255 (159.0.8154.6).
This guide documents Linux/that verified WSL environment. Other Docker Desktop,
macOS, architectures and native Windows-container configurations are unverified.

The server still binds **127.0.0.1:8000**, runs one worker, ignores forwarded headers,
and requires loopback peers, literal loopback Host names and exact same-origin Origin.
No Docker bridge address, proxy header or extra origin was trusted to make containers
work. Publishing a bridge port would make the application see a non-loopback peer;
that is intentionally unsupported rather than fixed by broadening the boundary.

Two configurations serve different purposes:

| Configuration | Network / access | Data |
| --- | --- | --- |
| `compose.smoke.yml` | `network_mode: none`; HTTP only inside its isolated namespace via `docker exec`. No published ports or external networking. | A newly owned named history volume. |
| `compose.local.yml` | Linux host networking; the process remains bound only to host loopback. No `ports` mapping. | Separate `webweaver-local_history` named volume. |
| `compose.database-tests.yml` | Dedicated PostgreSQL namespace has no network; Redis and checks share that private namespace. Servers bind loopback, without published ports. | Disposable tmpfs only, no existing/named database volume. |

Host networking shares the Docker host's network namespace; it does not confine
outbound traffic. Existing browser request grants and public research opt-in remain
the application boundaries. Use the network-isolated smoke configuration when no
host access is needed. Do not bind the app to `0.0.0.0` or add proxy/bridge trust.
The host verification script checks the WSL `eth0` interface is unreachable on port
8000 and that mismatched Host/Origin remain rejected. Windows loopback HTTP was also
verified while the WSL host-network instance was active; that observation does not
guarantee all Windows-to-WSL forwarded ports work.

## Build reproducibly

Run these commands from the repository root (`Browsing-AI`) in the verified Linux/WSL
Docker environment. The build scripts require host Python 3 and Docker/Compose CLI;
all application Python/Node dependencies live inside build stages.

```bash
python3 -m deployment.build --target runtime
python3 -m deployment.build --target tests
```

The scripts build local `webweaver:milestone19` and `webweaver-tests:milestone19`
tags, report elapsed time/image bytes, disable Git provenance and never publish.
Optional `--output .local/build.json` records measurements when `.local` exists.
On this machine the existing public Windows trust export was passed as
`--ca-file .local/milestone14-system-trust.pem`. That optional file is a BuildKit
secret mounted only during npm/pip downloads; it never enters a layer. Do not disable
TLS verification or copy local trust/config/credential directories into an image.
Normal installations using standard public trust need no certificate option.

The Dockerfile has four named stages:

1. `frontend`: Node 22.18.0 at an immutable digest, npm lockfile install with lifecycle
   scripts disabled, strict TypeScript checks and Vite production compilation.
2. `wheels`: the matching immutable Playwright Python image downloads **wheel-only,
   hash-checked** dependencies from `deployment/requirements.lock`.
3. `runtime`: the same browser image installs those wheels without a network/index,
   copies explicit runtime modules/public fixtures and compiled frontend only, creates
   UID/GID **10001:10001**, and transfers `/data` ownership before dropping root.
4. `tests`: a separate target adds regression code, public synthetic evaluation files
   and the existing subprocess demos. It is not the production target.

Both base images are pinned by SHA-256 digest. The Python lock pins 53 reviewed
installed packages and wheel hashes, including the existing optional database drivers
and research graph dependencies. Services remain optional. Existing broad development
requirements are unchanged. The reviewed pins were derived from the actual existing
environment, not silently upgraded. `deployment/lock_dependencies.py` is an explicit
maintainer regeneration tool requiring that reviewed environment; CI/builds never
run it or resolve floating versions. npm uses the existing exact lockfile.

The official Playwright base includes unused browser families and system libraries;
the measured runtime is approximately **3.97 GB uncompressed**. The frontend builder,
node_modules, downloaded wheel cache and host caches do not enter the final image.
This favors a verified immutable browser/OS combination over a smaller custom ABI
assembly. Pinning does not make builds byte-for-byte identical or provide automatic
security updates; review/rebuild base digests and package pins deliberately.

`.dockerignore` is a build-context allowlist. It excludes `.git`, `.env`, `.local`,
virtual environments, private corpora, databases, browser profiles, diagnostics,
frontend caches/build output and arbitrary development files. Production copies
only the two runtime fixture files under `tests/fixtures`; these are required public
synthetic application inputs. The separate test target includes additional approved
synthetic fixtures, not local history or private documents.

## Start and stop the local application

```bash
docker compose -f compose.local.yml up -d --no-build --wait
docker compose -f compose.local.yml ps
```

Open **http://127.0.0.1:8000/** on the verified host/Windows-to-WSL setup. The image's
health check polls `/diagnostics/ready` every five seconds. Readiness checks storage,
worker, frontend, offline mode and graph-library availability without launching a
browser or making a model request. Actual browser viability is checked separately
by smoke/regression tests. Existing `/health` output remains unchanged.

```bash
docker compose -f compose.local.yml stop
docker compose -f compose.local.yml down
```

`stop` retains the container and volume; `down` removes this project's container but
retains history. **Do not add `--volumes`, use volume prune, or delete existing data.**
The empty named volume copies up `/data` ownership from the image, so only UID 10001
writes history. Existing arbitrary/bind-mounted directories are not automatically
chowned. No startup root helper recursively changes a user's directory. Research
corpora remain temporary under `/tmp` and never share the SQLite history database.

Compose runs read-only root filesystems, drops all capabilities, enables
no-new-privileges and an init reaper, provides 256 MB private shared memory and a
bounded writable `/tmp`, and caps local Docker log rotation at 10 MB × three files.
There is no privileged mode, host IPC or Docker socket mount. The packaged runtime
uses `WEBWEAVER_BROWSER=chromium`; the trusted browser selector permits only `chrome`
and `chromium`. Existing local Python commands still default to installed Chrome.
No executable path, browser argument or destination can be supplied over HTTP.
Playwright's existing default sandbox settings are unchanged; this fixture-only
browser is not a supported arbitrary untrusted-site scraping service.

Uvicorn has a five-second request/stream shutdown grace period. Application lifespan
then drains the existing worker and closes its repository. Compose gives the container
45 seconds before forced termination. Running jobs are not forcibly cancelled; queued
ones cancel through the existing manager. Validation accepts exit 0 or Uvicorn's
post-cleanup SIGTERM exit **143** only with closed SSE, completed active work and a
shutdown record showing no worker/subscriptions. SIGKILL/137 fails validation.
Kernel stalls or work beyond the stop budget remain outside a graceful guarantee.

## Isolated smoke and database checks

```bash
python3 -m deployment.verify_container
python3 -m deployment.database_checks
python3 -m deployment.verify_host
```

`verify_container` creates a fresh uniquely named project, starts it without network,
measures creation/readiness and image size, checks actual research/abstention,
citations, browser jobs/SSE, boundary rejection, metrics, child-process closure and
temporary-corpus cleanup. It stops with an active browser job and subscribed stream,
checks sanitized logs/cleanup, recreates the container and verifies original history
from the same owned volume. Only that run's containers are removed; its explicitly
owned history volume is retained and named in the JSON report. No existing volume is
deleted, and no prune command is used. `--output .local/report.json` saves results.

`database_checks` creates dedicated services with a fresh random password passed
through process environment, never printed or written to the image. It runs all 23
existing real PostgreSQL/Redis integration cases, including a real browser job using
PostgreSQL. All communication uses loopback inside the isolated shared namespace.
There is no host port or external network. PostgreSQL runs as its vendor UID 70 and
Redis as UID 999/GID 1000, with explicitly owned tmpfs mounts. The application/checks
process remains UID 10001. Cleanup removes only this freshly created tmpfs project;
existing containers, credentials, schemas and database volumes are not touched.

The original Windows-to-WSL PostgreSQL issue was investigated using container-state,
port-binding and connection diagnostics only. Those existing services were stopped
at entry and left stopped, so historical active-service refusal was not recreated
or declared repaired. The dedicated tests bypass host forwarding and establish real
driver/repository/cache behavior directly on Linux. No firewall, port proxy, WSL
networking, original credential or original volume setting was changed.

`verify_host` refuses to start if loopback port 8000 already has an owner. It verifies
the Linux/WSL host-network configuration and removes only its own fresh project,
retaining its history volume. It assumes the verified WSL `eth0` interface for its
non-loopback probe. It is a local environment check, not a portable CI requirement.

## CI/CD without publishing or paid infrastructure

`.github/workflows/ci.yml` uses an explicitly provisioned **local self-hosted Linux
x64 runner with label `webweaver-local`**, trusted pushes to main/master and manual
dispatch. No runner was registered or GitHub Actions job triggered during this work.
Without such a runner, the workflow queues rather than creating a paid hosted VM.
Untrusted PRs do not run on this Docker-capable host. The workflow has read-only
repository permissions, immutable checkout action code and no persisted credentials.
Each run uses a fresh run/attempt checkout path with `clean:false`; it does not wipe
an existing workspace's data. Runs serialize to avoid collisions in the local tags.

CI builds the frontend, runtime and test targets; runs the complete Python/actual
HTTP/Playwright suite with no network; then runs isolated container and database
checks. It requires no model key/public website fetch. Registry/package downloads
occur only during builds. No login, image push, deployment, remote exporter or cloud
infrastructure step exists. Docker is invoked on the runner host, never via a socket
mounted into application/test containers. A local administrator must separately
choose/provision a trusted runner; no account or machine registration is automated.

The equivalent checks were executed locally in the actual Docker environment. That
is **not an actual GitHub Actions run**; workflow syntax/action references were checked,
but GitHub scheduling and runner integration remain unexecuted until a future trusted
user-triggered push/dispatch. Local CI retains images and newly owned test history
volumes; manage their lifecycle deliberately instead of automatic broad cleanup.

## Observability contracts

`api/observability.py` adds pure ASGI measurement without reading response bodies,
buffering SSE or starting another task group. Every HTTP response gets a newly
generated `X-Request-ID`; caller-supplied values are ignored. Job submission stores
that correlation UUID in bounded job metadata, and the worker installs/restores its
request/job context. Structured `job_queued`, `job_finished`, `model_usage`, request,
research-stage and lifecycle records join by those generated IDs.

`GET /diagnostics/metrics` returns process-local JSON under the same local Host/Origin
boundary. It never returns logs or correlation identifiers. Metrics reset when the
process restarts; SQLite history is independent. JSON is deliberately sufficient for
local inspection; no Prometheus/Grafana/OTel collector is deployed.

| Record / metric | Meaning and bounds |
| --- | --- |
| Request | Fixed route family, GET/POST/OTHER, response status, completion flag, header latency and full lifetime. SSE full latency is stream lifetime; it is not ordinary answer latency. Raw paths, URLs, query strings, headers and bodies are excluded. |
| Job | Completed/failed/cancelled totals and duration including queue wait; separate running duration in logs. Request/job/task UUIDs are log fields, never metric labels. Fixed safe error codes only. |
| Research | Existing sanitized trace intervals by fixed node/outcome; actual ingestion wall time; pre-result failures use elapsed time before failure. Graph intervals include framework/routing overhead and are not CPU profilers. No query, reference, quotation, title, URL, prompt or output is logged. |
| Model usage | Reported persisted request/token counts, separated into offline decisions, legacy live mode and research-offline mode. Offline scripted decisions are requests but not paid provider calls. Web research has no generation adapter and reports zero model calls/tokens. Failed storage can leave usage unreported; no estimated provider usage is invented. |
| Lifecycle | Startup/shutdown worker-alive and subscription count, without raw application state. |

There are at most fifteen route families, three method labels, six status classes,
three job outcomes, eight research nodes/five outcomes and three usage modes. Fixed
eight-bin noncumulative histograms store count and summed seconds; counters saturate
at 2^53. A 256-record diagnostic deque bounds in-process log retention. Public metric
responses contain no per-question, per-job or arbitrary source dimensions.

`WEBWEAVER_LOGS=1` enables JSON application records through the dedicated metadata
logger (stderr, collected by Docker). The container enables it by default; ordinary
factory callers still retain bounded metrics/records without configuring a global
log sink. Uvicorn's separate operational messages are not application payload logs.
No private questions/evidence, API keys, original configuration, raw tool arguments,
SDK replies or arbitrary exception text enters these records. Logging is local,
not durable history or a privacy-proof guarantee for unrelated third-party logs.

## Official API references

Implementation was checked against official documentation and then exercised locally:
[Playwright containers](https://playwright.dev/python/docs/docker),
[browser/version installation](https://playwright.dev/python/docs/browsers),
[Docker multi-stage builds](https://docs.docker.com/build/building/multi-stage/),
[Linux host networking](https://docs.docker.com/engine/network/drivers/host/),
[Compose services](https://docs.docker.com/reference/compose-file/services/),
[pip hash checking](https://pip.pypa.io/en/stable/topics/secure-installs/),
[Starlette pure ASGI middleware](https://www.starlette.io/middleware/),
[GitHub workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax)
and [checkout action](https://github.com/actions/checkout).
The checkout v4.2.2 commit was verified with the official repository's tag reference.
TLS verification stayed enabled for metadata, image and package downloads.
