# Milestone 15 — Authorized public web research, 2026-12-29

Implemented a separate bounded HTTPX reader, public-HTTPS source policy, robots
handling, static extraction and isolated knowledge/session integration. Live retrieval
and integration succeeded. **The unchanged default answer layer did not correctly
answer the three answerable research questions:** one abstention and two wrong-scope
quotations. The unanswerable question correctly abstained. This report separates
transport success, mechanical citation support and actual answer correctness.

See [the implementation guide](../public_research/README.md) for every new file,
function, limit, request/response lifecycle and network/storage boundary.

## Local inspection and scope

The actual local baseline is clean commit `81a8b9e` (`RAG and Lang graph added in
milestone 13 and 14`), including committed Milestones 13–14. Inspected the working
tree, dependencies, async browser reader, URL/storage policy, knowledge ingestion/
versioning, TF-IDF/evidence components and LangGraph runner before editing. No GitHub
snapshot was substituted. No staging, commits, push, reset or data cleanup occurred.

Before changes:

```text
python -m unittest discover -s tests -v
Ran 270 tests in 89.519s
OK (skipped=24)
```

That is 246 passed and 24 optional skips (23 real-database opt-ins plus one unavailable
semantic model), zero failures/errors. Existing HTTPX is 0.29.0, httpcore 1.0.9 and
Python 3.12.4. No dependency installation or model download was needed.

The only existing implementation change is one backward-compatible ingestion field:
use a reader's optional aware `retrieved_at`, falling back to the previous UTC-now
behavior for existing AsyncBatchReader results. All new networking/security/session
logic is in `public_research`. Existing browser allowlists/permissions, AgentController,
API, jobs/SSE, database defaults/infrastructure, model (`openai/gpt-oss-20b`) and
graph/agent execution budgets remain unchanged. Experimental selection remains off.

## Architecture and verified APIs

```text
Trusted exact Source grants + explicit restrictions review
  -> PublicHTTPReader (robots, pacing, bounded HTTP)
  -> PublicTransport (public DNS answers, numeric-IP pin, original Host/TLS SNI)
  -> static HTML -> normalized untrusted text + actual retrieval provenance
  -> existing KnowledgeIngestor -> isolated KnowledgeStore + versions/chunks
  -> existing TF-IDF -> existing ResearchWorkflow
  -> existing context gate, extractive answer, independent citation/support checks
```

Used official documentation for [async streaming](https://www.python-httpx.org/async/),
[custom transports](https://www.python-httpx.org/advanced/transports/),
[environment inheritance](https://www.python-httpx.org/environment_variables/),
[Host/SNI extensions](https://www.python-httpx.org/advanced/extensions/#sni_hostname)
and [robots protocol rules](https://www.rfc-editor.org/rfc/rfc9309.html). Also inspected
installed httpcore's TLS connect path to verify `sni_hostname` is passed as the TLS
server hostname. The HTTPX project is publicly documented/open source; its
[published license](https://github.com/encode/httpx/blob/master/LICENSE.md) was reviewed.
This is not a general automated legal/terms review.

The policy is a trusted operator configuration, not a tool by which the LLM can
authorize destinations. Only named public HTTPS URLs/443 are accepted, without
credentials, fragments, unsafe spelling or local/internal destinations. Private,
loopback, link-local, multicast, reserved, shared-address, mapped IPv6 and common
transition-address DNS answers fail before connection; a mixed public/private answer
set also fails. Each request resolves again and pins one vetted numeric address.
TLS/Host remain the original approved name. Keep-alive reuse is disabled to prevent
cross-authority TLS reuse when names share an IP. Certificate and hostname checks
remain enabled; no insecure TLS or proxy fallback is provided.

Automatic redirects and environment proxy inheritance are disabled. All redirects
are rejected, even to another approved page. No cookies/authentication headers are
replayed. The reader never executes JS, follows links, loads resources, submits forms,
solves CAPTCHA or retries rate-limited requests. 429 blocks further queued requests
to that origin; authentication/paywall/restriction signals reject the content.
Robots failures/redirects deny fetching; 404/410 absence allows only the already
approved source. Website review remains an operator responsibility.

Default bounds: three sources, concurrency two, one-second minimum origin gap,
five-second connect/DNS/pool timeout, ten-second read/write inactivity timeout,
thirty-second cooperative batch deadline, 1,000,000 encoded/decompressed page bytes,
128,000 robots bytes and 100,000 extracted UTF-8 bytes. Gzip expansion is explicitly
bounded before allocating beyond its output allowance; unsupported encodings fail.
Per-origin locks/cache and the global semaphore bound activity; partial failures
preserve successful independent results and input ordering. Cancellation closes
streams and transport after draining workers.

## Offline validation and corrections

New deterministic tests retain production URL/DNS checks but inject mocked public
DNS and a mocked lower HTTP transport; **they do not contact the public Internet**.
Tests verify numeric-IP targets, original Host/SNI, timeout settings, no proxy/cookie
inheritance, mixed/private DNS rejection and rechecking before the page after robots.
They exercise robots groups, longest/wildcard/end/query/percent rules, pacing/deadline,
denial/absence/malformed/oversized robots, all redirects, partial failures, HTTP/DNS/
connect/read failures, compressed/declared/actual limits, unsupported types/encoding,
rate-limit stopping, authentication/noarchive/paywall signals, malformed HTML,
cancellation/closure, bounded concurrency, batch isolation and input bounds.

Session tests cover temporary cleanup, explicit persistence, no overwrite, duplicate
ingestion, updated versions, isolated corpora, actual fetch timestamp/hash preservation,
malicious instructions as data, existing graph citation validation and abstention.
Concurrency tests use events rather than arbitrary timing assertions.

The first focused run's three errors were test-fixture assertions against HTTPX's
wrapped stream, not retrieval failures. The fixture now retains the underlying
streams and checks closure directly. A later edit briefly had a syntax error, caught
immediately by the focused run and corrected before final validation. No such failures
remain. The final focused run passed 35 tests in 3.312 s; the full runs below also
exercise the final conservative robots validation added afterward.

Source review found a genuine extraction bug: formatting newlines in ordinary HTML
paragraphs had been retained as sentence boundaries. The extractor now collapses
ordinary inline whitespace while preserving block and preformatted boundaries.
A regression test covers this. No retrieval normalization, scoring threshold,
context-selection default, answer rule or question was tuned to improve live results.

## Bounded live experiment: what actually ran

Trusted approved URLs, fixed before retrieval:

1. [HTTPX environment variables](https://www.python-httpx.org/environment_variables/)
2. [HTTPX timeouts](https://www.python-httpx.org/advanced/timeouts/)
3. [HTTPX resource limits](https://www.python-httpx.org/advanced/resource-limits/)

The CLI required `--live`. There were **three bounded batches over these same three
unique pages**, not unrestricted crawling:

- Initial end-to-end pass: all three pages succeeded, 5.267630 s including ingestion.
  It exposed one false abstention and two wrong-scope answers.
- A source-review replay: all three succeeded with the same pre-fix extracted text
  hashes. It exposed source-formatting line breaks in evidence windows.
- Final verification after the generic whitespace fix: all three succeeded,
  **3.697913 s** including ingestion, with the source evidence and outcomes below.

Each batch performed one robots GET plus the three approved page GETs: twelve module
HTTP GETs across the complete experiment, zero automatic retries or redirected
requests. Each used per-origin spacing, public-address validation/pinning and TLS
verification. Tool-based official API/license lookups are separate from these reader
batches. Network access was explicitly allowed for the requested demonstration.
No proxy/authentication workaround or permission expansion was needed.

The actual robots response was HTTP 404; `absent_404` is recorded for each source.
The page responses were HTTP 200 `text/html`. The final bodies totaled **87,811
consumed bytes**, uncompressed in this live pass. That excludes headers/TLS/unused
robots body bytes; gzip limits were exercised offline, not claimed as a live gzip test.
The final corpus contained **3 documents, 3 versions and 13 retained/active chunks**,
with 12,812 accounted payload bytes. Its temporary directory was removed on exit.

```powershell
python -m public_research.demo --live --output .local/milestone15-final-live.json
```

Full metadata reports are ignored local artifacts:
`.local/milestone15-live.json`, `.local/milestone15-manual-review.json` and
`.local/milestone15-final-live.json`. They omit full documents and raw graph state;
review snippets are bounded and explicitly distinguished from automatic answers.
No persistent corpus was authorized or retained. No actual LLM generation, remote
embedding request, model download or API-credit usage occurred. Offline tests use
mocked retrieval; these three batches used real HTTP retrieval. The graph used its
default offline extractive construction, not a mocked or live LLM answer.

## Final source provenance

Times below are actual UTC fetch completion times (the local report date is 29 December).
All document versions are 1 in the new isolated corpus. Stored and fetch text hashes
matched. The whitespace correction changes normalized text hashes; pre-fix hashes
are preserved in the earlier local report rather than silently replaced.

| Source ID | Title | UTC retrieval | Encoded / decoded bytes | Fetch duration including queues/robots |
| --- | --- | --- | ---: | ---: |
| httpx-environment | Environment Variables - HTTPX | 2026-12-28 21:00:51.634838 | 30998 / 30998 | 1.378797 s |
| httpx-timeouts | Timeouts - HTTPX | 2026-12-28 21:00:52.754464 | 31903 / 31903 | 2.478416 s |
| httpx-limits | Resource Limits - HTTPX | 2026-12-28 21:00:53.851152 | 24910 / 24910 | 3.575118 s |

```text
httpx-environment
cd5a3475bbe01de0313c955c1f25e71d3e509b30a70f7401bcc21daae1828095
httpx-timeouts
a75dc327ecc94ca0085a751264494d3aaf24a2f2be10357a260238853614a20a
httpx-limits
fb08564bc41c38d8d33aa5fba61aeb1d5eb7fe055fedc6d46fa92d74f6c49617
```

These are SHA-256 values of normalized extracted research text, not raw HTML or
certificates. Source/version/chunk metadata and actual retrieval timestamps flow
through the existing store. Ephemeral citations are meaningful within that snapshot;
after cleanup, their retained metadata does not recreate the deleted corpus.

## Manual evaluation: all three research questions plus an unanswerable

This is an **assistant-performed manual source review** using captured windows in
the actual retrieved text, not an external human-labelled benchmark or model judge.
The questions were fixed in the CLI before live results. Review markers only locate
source windows and never affect retrieval, context or ranking.

| ID / question | Independently reviewed source evidence | Automatic result and assessment |
| --- | --- | --- |
| r1: How can environment variables be ignored? | The [environment page](https://www.python-httpx.org/environment_variables/) specifies configuring `trust_env=False`. Captured normalized-text window begins at character 138 in the final source snapshot above. | `insufficient_evidence` abstention despite retrieving the correct source. **Unnecessary abstention**; literal ignored/ignore matching remains a known default-gate limitation. |
| r2: What is the default timeout? | The [timeouts page](https://www.python-httpx.org/advanced/timeouts/) describes a **five-second network-inactivity timeout**. Reviewed window begins at character 121. This is an inactivity timeout, not a five-second total request deadline. | Returned a code-example quotation configuring a ten-second default. **Wrong scope/incorrect answer to this question**, although the quote is present in the source. The example does not establish the library default. |
| r3: What is the default max_connections limit? | The [limits page](https://www.python-httpx.org/advanced/resource-limits/) identifies a **default of 100 connections** for `max_connections`. Reviewed field window begins at character 265. | Returned the definition of `keepalive_expiry`, a different setting. **Irrelevant/incomplete answer**, although faithfully quoted. |
| r4: What is the guaranteed HTTPX service-level uptime percentage? | None of the three approved pages establishes a contractual uptime percentage. This is unanswerable from this corpus, not a claim that no such statement exists anywhere. | `insufficient_evidence` and no citations/quotes. **Correct abstention**. |

All four graph runs made **zero model calls**. Both non-abstaining answers passed
the existing independent citation/substring-support checks. Their citation IDs were:

```text
r2 -> httpx-timeouts, document version 1
K-a21c624c780d158c181e84a41dc22c1402002ce558a7d351e7a2222618b4a8f0
r3 -> httpx-limits, document version 1
K-58817ba2df84570f2a51bb2b4a1b1ff5eb6f014c57e0197f7a6ce27921515f04
```

Those IDs validate quotation provenance, not correct answer selection. The r1/r4
runs used `retrieve -> prepare_context -> finalize`; r2/r3 also ran construction
and validation. All used unchanged graph budgets and default selection. Among these
three answerable questions, coverage was 2/3 but manually correct automatic answers
were **0/3**; the one unanswerable correctly abstained. This tiny hand-authored example
is a failure analysis, not a statistically generalizable accuracy benchmark.
No unsupported correct-answer or semantic-quality success is claimed.

## Measured retrieval/workflow latency

Measured with `perf_counter` on the final pass:

| Question | Standalone retrieval | Full graph call |
| --- | ---: | ---: |
| r1 | 3.7911 ms | 6.0973 ms |
| r2 | 1.4524 ms | 8.1374 ms |
| r3 | 1.2241 ms | 4.5087 ms |
| r4 | 1.9870 ms | 3.2049 ms |
| Mean | 2.11365 ms | 5.487075 ms |

The first standalone search includes rebuilding the in-memory index from the 13
persisted temporary chunks; later searches are warm. The graph performs its own
search after the standalone measurement, followed by existing preparation/validation.
These columns are separate calls, not additive pipeline segments or a graph speedup
claim. Four questions on three small pages do not establish throughput or general
performance. Live response durations include origin pacing and queue waits as shown.

## Regression validation and remaining boundaries

Final ordinary offline discovery after the security/extraction changes:

```text
python -m unittest discover -s tests -v
Ran 305 tests in 112.990s
OK (skipped=24)
```

**281 passed, 24 skipped**, zero failures/errors. All 35 new tests executed; optional
skips remain the 23 real-database opt-ins and one semantic-model case. No offline
test silently substitutes a live public request.

Final opted-in local integration suite:

```text
python -m database_learning.run_tests
Ran 305 tests in 127.601s
OK (skipped=1)
```

**304 passed, one skipped**, zero failures/errors: all 269 previously executable
integration tests and 35 new tests passed. The sole skip is the unavailable optional
semantic model, not public HTTP research or LangGraph. Existing PostgreSQL 16.16 and
Redis 8.12.2 integration fixtures ran against the actual local loopback-only servers,
not mocks. Existing browser/API/jobs/SSE/knowledge/graph regressions also passed.
The new public-transport tests are explicitly mocked DNS/HTTP; live fetching was
performed separately as described above, never hidden inside offline discovery.
No database schema/default or production data changed.

Security limitations are substantive:

- Pinning addresses and TLS hostname checks mitigate ordinary DNS check/connect
  rebinding but do not enforce OS routing, egress firewall policy, CA trust or host
  integrity. Public address classification is not safe-content/ownership proof.
- The deadline is cooperative for bounded synchronous work; OS DNS executor work
  and cleanup may outlive coroutine cancellation. It is not a hard CPU/memory sandbox.
- Robots support is conservative and bounded, not a conformance certificate. All
  redirects and large/unsupported policies fail closed, potentially rejecting useful
  sites. Applicable terms/AI restrictions and nonstandard policies need operator review.
- Authentication/CAPTCHA/paywall markers are incomplete and can false-positive.
  There is no bypass mechanism, but HTML parsing cannot prove every page is unrestricted.
- Pacing is per reader/process, not a distributed quota. Recreating readers must not
  be used to evade site limits. 429 causes no automatic retry.
- Static extraction misses JS-only content and cannot perfectly remove boilerplate.
  Citation support and structural graph validation do not establish semantic correctness,
  as the actual answers demonstrate. No RAG redesign was attempted in this milestone.
- Temporary files are removed on normal exit, not securely erased or guaranteed absent
  after a crash. Explicit persistent research remains separate from sanitized agent history.

No LLM credits were consumed. Future live generation would require a separately
authorized bounded experiment; it was not invoked. Reports and raw runtime artifacts
remain ignored, and no automatic commit or push was performed.
The local database services were stopped after validation with their persistent
volume retained. `git diff --check`, new-file whitespace, Python parsing and local
documentation-link checks passed; `pip check` found no broken requirements. Only
the intended source/tests/docs changes remain in Git status; generated research
reports and temporary databases are excluded.
