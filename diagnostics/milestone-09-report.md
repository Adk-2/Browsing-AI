# Milestone 09 validation — 2026-12-28

Implemented independent async browser research in `browser/async_reader.py`.
The full explanation of files, functions, coroutines, awaits, the semaphore,
request authorization and resource ownership is in
[browser/ASYNC_READER.md](../browser/ASYNC_READER.md).

## Repository and baseline inspection

The actual project repository is `Browsing-AI/.git`, inside the parent WebWeaver
repository. Its starting commit was `37ed341` (`Baseline: Milestone 07.1 before
permission diagnostics`). The working tree already contained modifications to
`.gitignore`, `README.md`, `agent/controller.py`, `agent/state.py`,
`agent_live_demo.py`, `browser/engine.py`, and `tests/test_agent.py`, plus untracked
memory, diagnostics and permission-regression files from earlier milestones.
Those changes were retained. No commits, resets, staging or secret-file edits
were performed for this milestone.

Architecture inspected: synchronous `BrowserEngine` owns browser operations on a
caller-owned page; Pydantic tools validate/dispatch actions; `AgentController`
runs the bounded decision loop; Groq is isolated in `llm`; SQLite memory stores
sanitized history. The new reader is separate from these layers and creates only
async Playwright objects. No existing synchronous engine/controller implementation,
model, permission configuration, persistence behavior, dependency or execution
budget was changed by Milestone 09.

Baseline command, before implementation:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Actual result: **62 tests in 14.058 seconds — OK**.

## Implementation delivered

- One fresh headless Chrome instance per batch with at least one authorized URL;
  empty/all-denied batches do not launch a browser.
- Each active operation owns a distinct context and page. The per-batch semaphore
  defaults to 3 and accepts a configurable positive integer. Its scope includes
  context/page creation through cleanup.
- Exact, explicit HTTP(S) allowlist checked before navigation and again before
  the request is fetched. Every 3xx response is rejected with redirect following
  disabled. JavaScript, service workers, downloads and subresource requests are
  disabled/blocked for this static reader.
- Configurable navigation and overall operation deadlines, ordered immutable
  results, HTTP status/title/body/duration/success and fixed sanitized error details.
- Expected per-URL failures do not stop independent operations. Cancellation is
  propagated after shielded cleanup. Workers are drained before browser/driver
  closure; nested finalizers attempt enclosing cleanup even if a closer fails.
- Local HTTP fixture, reproducible benchmark, offline tests, README entry,
  detailed component guide and generated-artifact ignore rules.

## Complete offline test run

Final command:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Actual result: **84 tests in 54.889 seconds — OK**, exit code 0. No failures,
errors or skipped tests. This includes all 62 baseline tests and 22 new tests:

| New test group | Count | Verified behavior |
| --- | ---: | --- |
| URL policy/configuration | 3 | Exact allowlist, default denial, unsafe URL rejection, finite positive timeouts and concurrency |
| Real async Chrome with local HTTP fixture | 9 | Successful extraction, ordering/duplicates, overlap limits 1/2/3, navigation timeout, operation timeout, partial failure recovery, denied input, redirect rejection, blocked subresources and real cancellation cleanup |
| Deterministic async lifecycle doubles | 10 | Successful closure, navigation/page-creation/launch/page-close/browser-close failures, extraction deadline, repeated cancellation during cleanup, empty/all-denied batches and invalid input |

The real cancellation test starts two delayed requests, cancels the batch with
two more inputs waiting on the semaphore, and verifies both distinct contexts
have no pages, both pages are closed, and the browser is disconnected. The
repeated-cancellation test holds cleanup at an event, cancels again, verifies the
batch remains unfinished, releases cleanup, and checks every closer was awaited.
The redirect test authorizes both source and target but confirms the target
receives no request. The denied-input test confirms no denied request reaches
the server. All model communication in prior tests remains mocked.

## Actual local performance measurement

Command, run after the final complete test suite finished:

```powershell
.\.venv\Scripts\python.exe async_research_demo.py
```

The same six local HTTP URLs each delay their response by **0.6 seconds**.
Both runs use the same reader implementation, Chrome configuration, extraction
and lifecycle: one browser per batch and one context/page per input. The fixture
is started outside the timers. `time.perf_counter()` brackets the complete awaited
batch, including browser/driver startup and cleanup. Both runs verified all six
results succeeded and retained their input order.

| Mode | Concurrency | Measured elapsed seconds | Peak overlapping HTTP handlers | Successful pages |
| --- | ---: | ---: | ---: | ---: |
| Sequential | 1 | 6.9732783 | 1 | 6 |
| Concurrent | 3 | 4.3972851 | 3 | 6 |

**Measured speedup: 6.9732783 / 4.3972851 = 1.58581446×** (approximately **1.586×**).
These are actual elapsed measurements, not an estimate from the simulated delays.
An earlier exploratory run measured 6.9822680 s / 3.9062882 s = 1.78744313×;
the variation illustrates the cost of browser startup and current system load.
Neither run is a statistically controlled performance study; sequential runs
first and cache/warm-up effects are possible.

## Hygiene and remaining limitations

`git diff --check` passed. `git check-ignore` confirmed exclusions for `.env`,
virtual-environment outputs, Python bytecode, SQLite files/sidecars, test caches,
browser test results and traces. The new files contain no credentials, browser
profiles, databases or generated traces. This report is a curated validation
record; new raw test/benchmark output files were not added to the repository.
The pre-existing dirty working tree remains available for review.

All demonstrations and browser tests used controlled local fixtures. **Live LLM
calls: 0; LLM API credits consumed: 0.** Existing model and agent settings were
left intact.

Limitations: static visible-body HTML only; no JavaScript-driven page rendering,
redirect following, crawling, summarization or agent/memory integration. Installed
Chrome is required. The exact-URL policy is not a DNS/IP-pinned network sandbox,
and browser-internal background traffic is outside page-request routing. Concurrency
is per batch; simultaneous batches have independent browsers/quotas. The reader
materializes inputs/tasks and buffers responses without a byte-size cap. Queue
wait and batch startup are outside the per-operation deadline; cleanup waits to
finish and has no forced process-kill watchdog. A stalled driver or forcibly
terminated Python process cannot guarantee timely cleanup. Returned research
URLs/content are intentionally unredacted; only errors are sanitized, and the
reader does not automatically log or persist its results.
