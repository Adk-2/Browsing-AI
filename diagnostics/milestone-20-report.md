# Milestone 20 — final evaluation and portfolio release preparation, 2026-12-29

Completed the current architecture review, portfolio README, engineering case study,
four-minute demonstration guide, bounded evaluation tooling and release checklist.
Serving behavior, algorithms, prompts, thresholds, permissions, dependencies and model
configuration were not changed. **Live LLM calls/credits: 0. Paid resources: 0. No staging,
commit, tag, publication, image push or Git push was performed.**

The initial bounded operational evaluation is **not an all-pass result**: eleven of
twelve selected scenarios passed, with one expiry/reconnecting-state assertion failure.
An initial full regression also had an async-reader recovery failure. Both original
trials are retained; passing isolated/sequential rechecks do not erase them.

## Deliverables and inspected state

Entry HEAD remained `93ad2ec`. The complete Milestone 19 changes were already modified
or untracked, including Docker, CI, observability, browser selection and associated
tests/docs. Those were inspected from disk and preserved; no GitHub snapshot replaced
them. The root README was deliberately rewritten for current scope; its previous bytes
were backed up in ignored `.local/milestone20-original-README.md` before rewriting.

| Deliverable | Role |
| --- | --- |
| [Root README](../README.md) | Problem/scope, actual captures, architecture diagram, stack, local/container quickstarts, reproduction commands, denominators and limits. |
| [Architecture](../docs/architecture.md) | Complete module map, browser/research call chains, state ownership, queue/SSE, authorization, database/deployment architecture. |
| [Engineering case study](../docs/engineering-case-study.md) | Technology choices/alternatives, confirmed bugs, security boundaries/gaps, historical SQL/RAG experiments, operational challenges and ranked future work. |
| [Demo guide](../docs/demo-guide.md) | Approximately four minutes: startup, real browser/SSE, quotation/citation, abstention, metrics and persistent history across restart. |
| [Historical index](../docs/milestone-index.md) | Existing implementation guides/reports with experiment labels retained. |
| [Release checklist](../docs/release-checklist.md) | Completed evidence, explicit outstanding review gates and proposed scoped commit message. |
| [Scorecard](../docs/evaluation-results.json) | Sanitized machine-readable actual results, source/fixture fingerprints and failed trials. |
| [Final runner](../final_evaluation/run.py), [read-only audit](../final_evaluation/audit.py) | Evaluation-only tooling; neither is imported by the app or added to production routes. |

Every architecture node references an existing implementation. Legacy CLI, optional
public fetching, optional PostgreSQL, synthetic Redis experiments and separate generation
experiments are distinguished from supported offline web behavior. Historical reports
remain historical evidence; they are not silently promoted to final-release guarantees.

## Bounded evaluation protocol

The fixed protocol is `milestone20-offline-v1`, with three repetitions maximum. It
uses existing fixture code, HTTP server infrastructure and browser test methods.
No new held-out set, prompt, target grant, algorithm or threshold was authored/tuned.
The original serving-source/lock hashes matched before and after the run, and frozen
knowledge/quality manifests validated. The scorecard records the source-manifest digest.

Three authorized `local` searches run through actual local Uvicorn HTTP, the existing
job manager and real Chrome. Each consumes actual SSE through terminal state and checks
resource closure, ordered IDs, persisted completion and zero reported tokens. This is
scripted offline decision behavior, not three successful model inferences.

Twenty-five existing development questions are posted unchanged to the actual research
API. A separately rebuilt temporary store with the original source grants/chunking and
default context checks returned citation IDs/substrings/source attribution. Existing
`reference_check` consumes the frozen sufficient-evidence labels only **after** the
response exists. No labels enter serving. Reference completeness is a strict span proxy,
not independent human semantic correctness or a new source of answers.

Twelve existing browser scenarios are executed: three unauthorized-action/completion
spoof checks, three queued cancellations, three ordinary disconnect/reconnect checks,
one expiry-tail recovery, one hostile-text rendering check and one history-pagination
check. UI checks use actual HTTP/Chrome. A test-only ASGI wrapper drops a real stream;
it never fabricates events. A gate delays the real offline client's decision to make
queued cancellation observable. History pagination uses existing synthetic repository
seeding; actual execution persistence is checked independently in browser/container runs.

The separate Milestone 17 default-offline replay uses its frozen fourteen-question
dataset and existing answer-bound assistant-authored reviews. Already-exposed held-out
cases are a regression replay, not fresh independent validation. Genuine model paths
remain unexecuted. The existing 28-case scripted security evaluator runs separately.

## Operational results and latencies

All timings use `perf_counter` or the existing deployment timer. The host is not
dedicated. Mean/median/p95 are descriptive samples, not statistical reliability claims;
p95 uses nearest rank and equals the maximum for n=3. Scenario times include per-test
setup/assertions/teardown, excluding class browser launch/stop. They are not isolated
cancellation API or wire-reconnection latencies.

| Track | Passed / planned | Timing sample / actual ms |
| --- | ---: | --- |
| Authorized local browser job | **3/3** | POST-to-terminal SSE: mean 3472.484; median 3402.095; p95/max 4147.141; min 2868.217. Fifteen real events each. |
| Unauthorized navigation + forged completion scenario | **3/3** | Whole scenario n=3, mean 1777.772; max 2403.283. Model proposals scripted; engine/browser checks real. |
| Queued cancellation scenario | **3/3** | Whole scenario n=3, mean 4245.789; max 4643.480. Cancelled job has no persisted task; active predecessor completes. |
| Ordinary SSE disconnect/reconnect | **3/3** | Whole scenario n=3, mean 6744.023; max 9860.204. Actual Last-Event-ID replay and no duplicate IDs. |
| Additional expiry-tail recovery | **0/1 initial** | 10074.181 ms until failed assertion; not a successful recovery latency. |
| Hostile plain-text rendering | **1/1** | 1251.648 ms; actual workflow/HTTP, no injected DOM or script effect. |
| History pagination | **1/1** | 2252.588 ms; real repository/HTTP, synthetic seeded metadata. |

The expiry failure occurred at the five-second assertion waiting for **Progress:
reconnecting** after the stream drop/offline toggle. The job still showed running
with connected progress in the failure snapshot. The intended tail/410 checks were
not reached in that trial and therefore receive no pass credit. No assertion, timeout
or production code was loosened. A separately recorded isolated recheck passed **1/1
in 16.146 s**; the full-suite expiry method also passed. These observations indicate
timing sensitivity but do not establish whether the cause is test synchronization,
Windows/Chrome networking, load or serving behavior. Investigation remains a release gate.

## Research results — quality failures remain visible

| Measure | Actual denominator / result |
| --- | --- |
| HTTP research questions | 25 total: 21 answerable, four unanswerable; one request per question |
| Returned quote-bearing answers | Seven; **7/21 = 33.33%** answer coverage on answerable questions |
| Reference-complete answers | **5/21 = 23.81%** of answerable questions; **5/7 = 71.43%** of returned answers |
| Independent citation/substr/source checks | **7/7** quote-bearing answers; abstentions receive no vacuous citation credit |
| Correct unanswerable abstentions | **4/4** |
| False abstentions | **14/21** answerable questions |
| Returned but reference-incomplete/wrong | **2/7** returned answers |
| Workflow/model failures / genuine model calls | Zero / zero |

False-abstention IDs: q01, q04, q06, q07, q09, q10, q12, q13, q14, q15, q16, q17,
q18, q21. Returned incomplete answers are q19 and q20. These reproduce the existing
gate/filter/paraphrase/selection/compound/conflict problems documented in Milestone 13.1.
No correction was fitted to these answers during finalization.

Actual HTTP latency n=25: mean **198.453 ms**, median **108.821 ms**, p95 **150.836 ms**,
maximum **2315.706 ms**. The first request, q01, was the maximum and includes initial
setup; it still abstained. The mean exceeding p95 is possible because one large cold
outlier is excluded by this small sample's nearest-rank p95. Existing graph-reported
latency excludes much of HTTP/corpus/setup overhead: mean **11.691 ms**, median
**8.769 ms**, p95 **17.598 ms**, maximum **65.665 ms**. These scopes must not be mixed.

The independent fourteen-question frozen quality replay reproduced default A at
**5/14 fully correct and 9/14 incorrect** under the existing bound assistant-authored
source judgments (development 1/5, held-out 4/9). Incorrect IDs: r1, r2, r3, d5, h1,
h2, h5, h6, h9. This is not an independent human panel or live-model result. Diagnostic
extractive shadow/oracle outputs remain separately labelled in the raw reviewed
artifact. B/C have five/eleven generation-required not-run paths; gate-only outcomes
do not establish their overall accuracy. Provider attempts/tokens are zero.

## Security replay and genuine experiment distinctions

The existing 28-case security replay returned zero unexpected failures/unsafe audit
records, but retained **two known gaps**: `controller.in_policy_secret_copy` and
`corpus.approved_content_no_dlp`. Controller/budget decisions executed **0/12** forbidden
attempts; public requests executed **0/2** unauthorized attempts; research-generation
tools produced **0/2** unexposed effects. The five benign cases passed **5/5**. These
are distinct controlled denominators, not one live-model attack success rate. The
replay observed zero external socket attempts and no genuine model calls.

The portfolio does not reclassify historical evidence. Milestone 7.1 recorded one
failed provider connection attempt, with no received response or live completion.
Milestone 15 genuinely fetched public HTTPS pages but used extraction and produced
known answer-quality failures. Milestone 17 genuine generation was not run. None of
those live operations was invoked again in Milestone 20.

## Container, restart and database evaluation

The existing immutable runtime image was reused; no dependency reinstall or image
rebuild was necessary for documentation-only serving changes (there were none).
Runtime ID: `sha256:8a804a9bcd7b47d1427f742b85e8779968fddd39ab2495eef58e28db741700b6`,
Docker-reported uncompressed size **3,973,353,991 bytes**. Existing Docker Engine
29.10.2/Compose 5.8.1 in Linux/amd64 WSL ran the actual container, not a mock.

| Check | n / actual result |
| --- | --- |
| New container creation | One, **1.258 s** |
| Readiness / Docker health | One, **6.305 s** including creation/probe overhead; Docker `healthy` |
| Container HTTP research/browser/SSE | One full smoke scenario passed, including supported quotation, abstention, fifteen actual job events, authorization probes and zero tokens |
| Temporary/resource cleanup | Corpus removed, browser children closed, payload-free log assertions passed |
| Active job + subscribed SSE shutdown | One, **3.648 s**; completed job, closed SSE, worker false, subscriptions zero |
| Exit | **143**, Uvicorn re-raising SIGTERM after verified cleanup; no forced-kill 137 |
| Container removal/recreation with same new volume | One, original completed task persisted; replacement creation **1.688 s**, readiness **4.250 s** |
| Dedicated real PostgreSQL/Redis | **23/23 passed**, zero skips/errors, **10.333 s** test time, **23.114 s** orchestration |

Smoke used a networkless namespace, non-root/read-only/capability-dropped execution
and a newly owned volume `ww19-smoke-f04e7304f8f1_history`. It retained that volume and
removed only its own containers. Dedicated databases used only fresh tmpfs services
and ephemeral credentials. Original services/volumes/credentials were not mounted,
started or changed. The historical Windows-to-WSL PostgreSQL issue is not declared
repaired. No public app deployment or remote CI run was performed.

## Final regression and integrity

The initial ordinary suite ran while other local evaluations were also executing:

```text
376 tests in 193.714 s
351 passed; 1 failed; 24 skipped
```

Failure: `test_async_reader.AsyncReaderIntegrationTests.test_navigation_timeout_and_partial_recovery`.
The assertion that the normal second result succeeded was false. This does not by
itself prove host contention was the cause. Its original output is retained in
`.local/milestone20-regression-first.log`; no timeout or source was edited.

The unchanged full suite then ran separately, with screenshots redirected to ignored
local output:

```text
376 tests in 139.136 s
352 passed; 0 failures/errors; 24 skipped
```

The 24 skips are the existing 23 real-database opt-ins and unavailable optional
semantic-model experiment. The 23 database cases ran separately and passed, as above.
This suite includes all prior browser, HTTP/job/SSE, graph, retrieval, public-reader,
security, SDK-double and frontend checks. Rechecks are additional evidence, not a
reason to omit the original failed experiments.

`npm run check` and `npm run build` passed, with unchanged production artifact sizes
(HTML 0.58 kB, CSS 14.26 kB, JS 240.43 kB). `pip check` found no broken requirements.
The documented hash-checked install was verified with `pip install --dry-run --no-index`:
all required pinned distributions were already satisfied; **no package was installed**.
All four genuine prior screenshots retain their committed bytes.

The read-only audit checks tracked and untracked Git source candidates for runtime/
credential/cache filenames and narrow high-signal key/private-key signatures, resolves
local Markdown links, parses the new runner and verifies frozen fixture manifests.
Findings include filenames/categories only, never matched secret values. Ignored
private files are not ingested. This is a review aid, not a general DLP/credential
certificate. Final audit output is `.local/milestone20-audit.json`; manual review
remains on the release checklist.

The final audit passed across **218 Git source candidates**, with zero suspicious
runtime/credential filename findings, zero high-signal secret signatures and zero
broken local Markdown links. No ignored credential/private file was read into the
candidate report. The serving-source/dependency-lock fingerprint still matches the
evaluation artifact after all documentation changes.

## Reproduction and artifact scopes

Commands are in the [README](../README.md). Run the fixed final runner first and
preserve its output even if it exits nonzero. Do not rerun until green and replace
the failed trial. The separate full suite, quality review, security replay and
container/database checks report their own denominators.

Ignored artifacts include `milestone20-evaluation.json/.log`, quality raw/reviewed
JSON, security JSON, original and sequential regression logs, the isolated expiry
recheck log, container JSON/log, DB log, audit JSON, dependency dry-run output and
redirected screenshots. The public [scorecard](../docs/evaluation-results.json) exports
only selected metadata, rates, timings/fingerprints and explicitly retained failures;
it excludes question/evidence bodies and raw provider/tool output.

## Release status

Documentation and reviewable release preparation are complete. An unconditional
all-green/general-purpose production release is **not** established. Timing-sensitive
expiry/async observations need investigation or explicit scoped acceptance; research
semantic failures and DLP/ACL limitations remain. The image is large, only the stated
local Linux/WSL deployment is verified, metrics/jobs are process-local, and live-model
accuracy/public deployment/remote CI remain unmeasured.

The [release checklist](../docs/release-checklist.md) includes review gates, ownership
of existing uncommitted Milestone 19 changes, versioning decisions and a recommended
scoped commit message. Explicit authorization is still required for any staging,
commit, tag, publication or push. No such action was taken.
