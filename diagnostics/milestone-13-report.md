# Milestone 13 validation — 2026-12-28

Implemented an independent approved-content corpus, persistent immutable versions,
overlapping chunks, TF-IDF/cosine retrieval and bounded citation-backed quotation
preparation. Read [the knowledge guide](../knowledge/README.md) for every new file,
schema, SQL operation, transaction, chunk calculation and resource/index lifecycle.

## Inspected local baseline

Work began on clean local commit `e64b31e`, containing Milestone 12. Inspected the
actual local repository contracts, SQLite/PostgreSQL implementations, optional
pool/provider lifecycle, Redis experiment, browser reader/URL policy, API/job/SSE
interfaces, dependencies, Git status and tests. The GitHub snapshot was not used as
the baseline. No existing database or credential file was migrated or overwritten.
No Git staging, commit, reset or cleanup of user changes was performed.

The first ordinary baseline discovery collected 177 tests in 78.752 seconds,
with one failure and 23 database integration skips. The failure was the existing
`test_expiry_before_and_during_stream_is_explicit`: a legal heartbeat could appear
before its expected history-expired frame. It also failed in isolation (0.062 s).
The only pre-existing file changed is that test: it now accepts intervening
heartbeats inside a bounded `asyncio.timeout(2)`, retaining the exact expiry frame,
no-ID, stream termination and subscriber-cleanup assertions. The isolated check
then passed in 0.067 s. No SSE or job runtime code was changed. Revalidation of all
177 baseline tests with real local database integrations passed in 86.718 s,
without skips, before the 40 new knowledge tests were added.

## Final regression and integration validation

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m database_learning.run_tests
```

The opted-in full suite collected **217 tests in 120.806 seconds: 216 passed,
one skipped, zero failures/errors**. The sole skip is the real optional semantic
retrieval test because Sentence Transformers and an explicitly supplied local
model are unavailable. All 177 baseline tests and 39 executable new tests passed.
The 40 new tests also passed as a focused run in 14.939 s with that same one skip.

The 23 existing real database tests executed successfully: nine PostgreSQL
repository-contract cases, nine PostgreSQL integration cases and five Redis
integration cases. They exercised real local PostgreSQL 16.16 and Redis 8.12.2 via
the existing loopback-only Compose setup in WSL, including pool exhaustion,
rollback, failure recovery, persistence, API/jobs integration and cache behavior.
These were not mocked database results. The ordinary offline discovery separately
collected **217 tests in 110.837 seconds: 193 passed, 24 skipped, zero failures/errors**.
Its skips are the 23 opt-in database tests and the one semantic test. Detailed
generated test logs are in ignored `.local/milestone13-*-tests.log`. After validation,
both local Compose services were stopped; their persistent volume and credentials
were retained.

New tests verify exact whitespace windows/offsets/hashes, invalid settings,
default-deny storage, independent read/storage permissions, UTF-8 and retained
corpus limits, deduplication, historical reactivation, persisted timestamps,
version/chunk replacement, old citation resolution, simultaneous duplicate writers,
atomic reader snapshots, forced SQL rollback, closed connections, safe errors and
foreign/future database rejection without file modification. Real loopback HTML
tests exercise ingestion, duplicate ingestion, document updates/index refresh and
independent navigation failures. Retrieval tests independently calculate expected
TF-IDF/cosine values, deterministic ranks, bounds and rebuild behavior. Evidence
tests cover truncation including JSON/metadata overhead, false IDs, fabricated and
misattributed quotations, conflicting sources and malicious embedded instructions.

The optional generation adapter uses the existing `LLMClient` with an injected
mock SDK. Tests inspect the unchanged `openai/gpt-oss-20b` request model, system/data
separation, absence of tools, strict JSON/citation rejection and failure abstention.
No live generation or prompt-injection resistance claim is made from those mocks.
The real browser fixtures are the existing installed Playwright Chromium, not a
mocked reader in the ingestion integration tests.

## Controlled ingestion and measured retrieval

```powershell
.\.venv\Scripts\python.exe -m knowledge.demo --db .local/knowledge-demo.sqlite3 --output .local/milestone13-evaluation.json
```

The server bound only to `127.0.0.1` on an ephemeral port. Fourteen synthetic HTML
sources were explicitly approved by source ID and exact URL. Two separate browser
batches read the same sources; all 14 second-pass results were `unchanged`. Actual
elapsed time for these two batches and writes was **11.454398 seconds**. The corpus
contained 14 documents, 14 retained versions, 14 retained/active chunks and 14,583
accounted payload bytes. Each document fits the default 80-word chunk; other tests
exercise multi-window documents. Browsers, pages, contexts and the fixture HTTP
thread/server closed; the explicit corpus path remains available for reopening.

The 25 questions comprise 11 exact-keyword, six paraphrased, three multi-document,
one conflicting-source and four unanswerable cases. Labels were authored separately
from retrieval code and before the first evaluation. No question-specific ranking,
answer hardcoding, post-measurement parameter tuning or relevance feedback was used.

Metrics are **source-level**, using up to 20 ranked chunks deduplicated into source
order. P@3 and R@3 are macro-averaged over the 21 answerable questions; missing hits
still divide precision by three. MRR considers the first relevant source anywhere
in that candidate set. The four empty relevance sets have separate diagnostics.
These numbers must not be described as chunk-level metrics or semantic accuracy.

| Measurement | Actual result |
| --- | ---: |
| Precision@3 | 0.380952 |
| Recall@3 | 0.952381 |
| MRR | 0.928571 |
| Answerable questions with all labelled sources in top 3 | 20 / 21 |
| Unanswerable questions with no retrieval hits | 1 / 4 |
| Cold in-memory index rebuild | 6.1532 ms |
| Mean warm retrieval latency (25 queries) | 1.254112 ms |
| Median warm retrieval latency | 1.0934 ms |
| Nearest-rank p95 warm retrieval latency | 2.5958 ms |

All timings use `time.perf_counter()`. Warm timings include SQLite revision checks,
tokenization, cosine scoring, sorting and result construction; they exclude evidence
preparation and answering. Cold means a fresh in-memory index, not an uncached disk
or operating-system cache. This is one tiny local-corpus measurement, not a throughput
benchmark or a comparison against an unavailable semantic implementation. P@3 is
also affected by mostly single-source labels and returning fewer than three hits.

## Separate answer-grounding measurements and failed cases

The offline quotation layer returned answers for **7/21 answerable questions**,
with eight quotations total. All returned citation IDs were among their retrieved
evidence, all quotations were exact excerpt substrings, and all eight quotations'
source IDs matched relevance labels. These are mechanical citation/support and
source-label checks, not a claim of complete or factually correct answers.

It abstained on **all four unanswerable questions**, but also on **14/21 answerable
questions** (66.67% false abstention). The conservative 80% term-coverage gate and
0.15 evidence threshold remain fixed; they exclude even some exact-category
questions with different lexical forms. The default retrieval threshold is 0.1.

| ID | Category | Labelled sources | Retrieved sources, top 3 | Recall@3 | RR | Extractive result |
| --- | --- | --- | --- | ---: | ---: | --- |
| q01 | exact | power | power | 1.000 | 1.000 | abstain |
| q02 | exact | radio | radio | 1.000 | 1.000 | 1 quote |
| q03 | exact | radio | radio | 1.000 | 1.000 | 1 quote |
| q04 | exact | water | water | 1.000 | 1.000 | abstain |
| q05 | exact | fire | fire | 1.000 | 1.000 | 1 quote |
| q06 | exact | air | air | 1.000 | 1.000 | abstain |
| q07 | exact | archive | archive, weather, air | 1.000 | 1.000 | abstain |
| q08 | exact | supplies | supplies | 1.000 | 1.000 | 1 quote |
| q09 | exact | bikes | bikes | 1.000 | 1.000 | abstain |
| q10 | exact | garden | garden | 1.000 | 1.000 | abstain |
| q11 | exact | weather | weather | 1.000 | 1.000 | 1 quote |
| q12 | paraphrase | power | power, air | 1.000 | 1.000 | abstain |
| q13 | paraphrase | fire | fire, air | 1.000 | 1.000 | abstain |
| q14 | paraphrase | air | none | 0.000 | 0.000 | abstain |
| q15 | paraphrase | supplies | supplies | 1.000 | 1.000 | abstain |
| q16 | paraphrase | water | water, garden | 1.000 | 1.000 | abstain |
| q17 | paraphrase | network | weather, network | 1.000 | 0.500 | abstain |
| q18 | multi_document | power, radio | power, radio | 1.000 | 1.000 | abstain |
| q19 | conflicting | water, water-notice | water-notice, water | 1.000 | 1.000 | 1 quote |
| q20 | multi_document | fire, supplies | supplies, fire | 1.000 | 1.000 | 2 quotes |
| q21 | multi_document | archive, network | archive, network | 1.000 | 1.000 | abstain |
| q22 | unanswerable | none | power | — | — | abstain |
| q23 | unanswerable | none | radio | — | — | abstain |
| q24 | unanswerable | none | none | — | — | abstain |
| q25 | unanswerable | none | archive | — | — | abstain |

`q14` asks “How frequently is the carbon dioxide meter adjusted?”; the labelled
air document uses “CO2”/“calibrated.” Without synonym or morphological expansion,
it retrieves nothing. `q17` ranks an irrelevant weather document ahead of network.
Three unanswerable queries retrieve superficial shared-keyword matches, but the
answer layer abstains. `q19` retrieves both conflicting water sources but returns
only one quotation after evidence filtering; this is incomplete conflict coverage,
not conflict resolution. A separate controlled conflict test confirms both sources
can be quoted independently when both meet the evidence threshold. No test or
report treats one source as authoritative without evidence.

The separate demonstration query `battery backup` returns the exact stored sentence
“Battery backup provides forty minutes of operation when mains electricity fails.”
with a stable chunk-derived citation and source/version/timestamp metadata. A fresh
store/retriever in the demo reads persisted chunks before measuring; no serialized
in-memory index is required. Fixture URLs stop serving when the demo ends; the
corpus retains their snapshots and historical citation resolution.

A second fresh-process `--evaluate-only` run reopened that same corpus without
HTTP fetching. Corpus counts, every question's retrieved-source order and the
example answer/citation IDs were identical. Its separately measured cold rebuild
was **3.1253 ms** and warm mean/median/p95 were **1.0929 / 1.0725 / 1.3228 ms**.
These are a second run's measurements, not a replacement for the first run above.

## Unavailable optional experiment and remaining limits

Sentence Transformers, PyTorch, scikit-learn and NumPy are absent. A configured
trusted local MiniLM directory is also unavailable. The optional local-only loader
and requirements file are supplied, but no package/model download or actual
semantic/hybrid retrieval verification occurred. The real optional semantic test
is skipped; there are no invented semantic metrics. No remote embedding API,
live Groq call, API credit usage or public web crawling occurred.

Knowledge is intentionally separate local SQLite storage; no PostgreSQL knowledge
backend or production queue/cache integration was introduced. Retained versions
are bounded and never automatically purged; reaching a limit rejects an update
while preserving the active document. Full-vector rebuilds and linear scoring suit
small corpora. Post-extraction byte limits do not cap the unchanged browser reader's
network buffering. Caller cancellation can leave an already-started threaded SQLite
transaction completing normally. Source approval does not automatically classify
sensitive content. Citation integrity and role separation do not establish truth,
full answer completeness or model-level resistance to every malicious document.

The existing model, history redaction, browser permissions, execution budgets,
async reader, synchronous agent/controller and job runtime remain unchanged.
Generated corpus/test/evaluation artifacts and existing local credentials remain
ignored; synthetic fixture source and documentation are the reviewable additions.
`git diff --check` passed and `pip check` reported no broken requirements. No new
mandatory dependency was installed.
