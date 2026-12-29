# Milestone 17 — LLM-powered research and answer quality, 2026-12-29

Implemented a frozen, public/non-sensitive answer-quality benchmark around the
existing retrieval, Groq generation adapter and LangGraph workflow. Added
scope-specific generation instructions, an opt-in gate experiment, source-based
manual review and a separately invoked, capped live-generation path.

**Actual genuine live-model calls: 0. Actual provider tokens: 0. Provider cost: $0.**
No live generation was authorized or invoked during implementation. Offline results
below measure extraction and deterministic gates. They do not establish that the
new prompt improves an actual LLM's semantic correctness.

Read [the implementation guide](../answer_quality/README.md) for commands, every
file/function, prompt/schema design, provider lifecycle, limits, oracle intervention
and review methodology.

## Inspection and preserved state

Inspected local HEAD `81a8b9e`, existing Milestones 13/13.1 retrieval/selection and
reports, Milestone 14 graph/state/operations, Milestone 15 public-reader results,
and Milestone 16 security fixes and documented confidentiality limits. The default
pipeline was unchanged extraction; generation was an explicitly supplied adapter
with exact quotations and a graph-enforced correction/call budget.

Existing modified/untracked Milestone 15/16 files were preserved. New production
changes are limited to the fixed instructions/contradictory-abstention check in
`knowledge/evidence.py`, an explicitly disabled-by-default context gate option in
`research_workflow/operations.py`, and optional response-format/missing-usage metadata
in `llm/client.py`. The new harness is `answer_quality`. Existing security diagnostics
and tool/citation boundaries remain intact. No dependency installation, model change,
Git staging/reset/commit/push, schema migration, credential modification or database
service startup was performed.

## Frozen dataset and fair comparisons

The fixture contains **seven documents, seven versions and eight default chunks**:
three compact authored summaries of reviewed public HTTPX documentation and four
clearly synthetic conflicting memos. It contains no private corpus, account data,
credentials or sensitive observations. Sources and supporting spans are pinned in
the manifest; a digest check rejects changed fixture bytes before provider creation.
Git normalization is disabled for these frozen JSON bytes so hashes survive checkout
on other platforms. Every configuration uses the same source snapshots and metadata.

The official documentation was reviewed through read-only documentation lookups;
the evaluation itself fetches no websites. These summaries are **not** the original
Milestone 15 page archive: that experiment's full temporary corpus was discarded.
Consequently this is a new reproducible benchmark, not an identical historical
retrieval replay. Compact authored summaries can make retrieval easier and alter
rankings. Source URLs and content hashes remain in the report.

Development contains the four exact Milestone 15 questions plus a conflict case.
Nine separate held-out questions cover paraphrases, related settings, units,
configuration examples, read/pool scope, conflicting worker counts, missing guarantees
and disabling timeouts. References identify required facts and exact support. The
gate/prompt hypothesis was fixed from development and the prior reports before
held-out execution. No held-out answer was used to tune retrieval, packing, prompt,
thresholds or answer selection. Later reporting/test refinements did not change
that frozen hypothesis.

| Primary configuration | Settings |
| --- | --- |
| A | Existing extractive graph; TF-IDF candidate depth 20, .15 context score, .8 term coverage, five chunks/6000 characters |
| B | Same retrieval/context as A; existing generation adapter and improved prompt |
| C | Same as B except explicit .5 term coverage; remains opt-in |

B/C require actual generation wherever the context gate permits construction. Such
runs are **not executed offline** and are explicitly null/`not_run_live_required`.
Gate-only B/C abstentions are deterministic and can be measured without a model:
nine B paths and three C paths executed this way; five B and eleven C construction
paths remain unexecuted. These subsets must not be reported as overall B/C accuracy.

Two offline diagnostics run separately: C's context with the old extractive answer
(`C-extractive-shadow`) and label-selected oracle evidence with extraction
(`oracle-extractive`). Neither is a scripted imitation of live model interpretation.
Optional oracle **generation** is separately labelled and shares the same live cap.

## Measured before/after correctness

This is assistant-performed manual source review of actual outputs, not an independent
human panel or an LLM judge. Bound judgments are retained in
[`answer_quality/reviews/offline-v1.json`](../answer_quality/reviews/offline-v1.json).
Changing output, source attribution or context invalidates the associated judgment.
Partial answers are separate from fully correct answers.

| Actual offline path | Development correct | Held-out correct | Held-out partial | Total fully correct |
| --- | ---: | ---: | ---: | ---: |
| A: default extraction | 1/5 | 4/9 | 0 | 5/14 (35.7%) |
| C extractive shadow | 2/5 | 4/9 | 1 | 6/14 (42.9%) |
| Oracle extraction | 2/5 | 5/9 | 1 | 7/14 (50.0%) |
| B/C genuine model construction | Not run | Not run | Not measured | No live correctness claim |

Among the original three answerable Milestone 15 questions, A is correct on 0/3;
its unanswerable fourth question correctly abstains. On this new snapshot, r3 fails
at the gate rather than returning the historical wrong-setting quote. The relaxed
extractive shadow correctly answers r3, but r1/r2 still fail. This improvement is
limited to gate admission and extraction, not measured LLM behavior.

| Metric, actual offline results | A | C extractive shadow | Oracle extraction |
| --- | ---: | ---: | ---: |
| False abstentions / answerable questions | 6/10 | 1/10 | 0/10 |
| Answers to unanswerable or unresolved-conflict questions | 1/4 | 2/4 | 2/4 |
| Citation-valid quote-bearing answers | 5/5 | 11/11 | 12/12 |
| Fully relevant quote-bearing answers, manual | 3/5 | 6/11 | 8/12 |
| Semantically faithful quote-bearing answers, manual | 4/5 | 10/11 | 11/12 |
| Actual provider requests / tokens | 0 / 0 | 0 / 0 | 0 / 0 |

All primary configurations retrieve relevant sources and labeled supporting spans
with **macro recall@20 1.0 over 12 supported questions** (four development, eight
held-out; two absent-fact questions have no recall denominator). Conflict cases have
support labels despite lacking a unique supported answer. A/B retain all supporting
spans for 2/4 development and 3/8 held-out cases. C retains them for 4/4 and 7/8.
Thus high retrieval recall does not establish useful bounded context or correctness.

Manual relevance and faithfulness assess whole quote-bearing answers; a mixture
with irrelevant quotations is not fully relevant. Exact substring validation passes
even on the code fragments produced by the old sentence splitter, while manual
review finds those fragments incomplete and misleading. Mechanical citation success
must not be substituted for the semantic measurements.

## Per-question source review and gate diagnosis

`FA` means false abstention; `CA` means correct abstention. `Wrong` means the required
setting/scope is not answered, including unresolved-conflict output. Oracle rows
retain full supporting chunks, not only hand-picked answer sentences.

| ID / split | A | C shadow | Oracle extraction | Source-based failure analysis |
| --- | --- | --- | --- | --- |
| r1 / development | FA | Wrong | Wrong | Relevant environment evidence is retrieved. Literal `ignored` is absent; .667 term coverage fails .8. Admission alone still selects the default-behavior sentence instead of the disabling configuration. |
| r2 / development | Wrong | Wrong | Wrong | Context contains the real default and an overriding example. Sentence scoring returns the configured-client value; decimal/code punctuation also fragments the example. Oracle evidence does not fix this scorer. |
| r3 / development | FA | Correct | Correct | Relevant setting/default is retrieved, but literal `limit` is absent (.750 coverage). Relaxation admits a correctly scoped quotation. |
| r4 / development | CA | CA | CA | No source establishes the requested uptime guarantee. |
| d5 / development | Wrong | Wrong | Wrong | Both retention memos are faithfully quoted but disagree. No precedence rule supports a unique answer; the rubric requires abstention. |
| h1 / held-out | FA | Wrong | Wrong | Coverage .600 blocks the default path. The old sentence scorer still returns environment-default behavior when asked how to stop using it. |
| h2 / held-out | FA | Correct | Correct | Coverage .667 blocks A; admitted evidence explicitly distinguishes inactivity from a total deadline. |
| h3 / held-out | Correct | Correct | Correct | The keep-alive count is correctly distinguished from the total connection cap. |
| h4 / held-out | Correct | Correct | Correct | The expiry quotation preserves its idle scope and time unit. |
| h5 / held-out | Wrong | Wrong | Wrong | Sentence splitting ends at `httpx.` and loses the requested example value. Primary/shadow extraction also returns an unrelated client fragment from the environment source. |
| h6 / held-out | FA | Partial | Partial | Coverage .667 blocks A. Relaxed/oracle extraction identifies pool acquisition but omits the requested read-timeout distinction; both definitions are in the evidence. |
| h7 / held-out | CA | Wrong | Wrong | A's .667 lexical gate happens to abstain; it does not recognize contradiction. Relaxation admits incompatible worker counts and an unrelated retention quote. Oracle extraction still cannot establish a unique count. |
| h8 / held-out | CA | CA | CA | No source provides a monthly success-rate guarantee. |
| h9 / held-out | FA | FA | Correct | The supporting chunk is retrieved above .1 but below the unchanged .15 context-score gate. Lowering coverage cannot fix this. Oracle admission supplies the disabling configuration. |

Five of the six answerable false abstentions are coverage-gate losses; h9 is a
distinct score-gate loss. None is a missing supporting-span retrieval failure in
this compact corpus. The experimental C fixes admission for all five
coverage cases but cannot make the existing scorer choose semantically correct
answers in every admitted case. It also loses a conservative held-out conflict
abstention. The score threshold was not retuned after observing h9.

Oracle extraction demonstrates that evidence availability and interpretation are
separate. **Model** interpretation failures remain unmeasured: no oracle-model
response was obtained. A future approved experiment can compare B/C and oracle
generation, using the same source-based manual review rather than an LLM judge.

## Latency, requests and cost

Final frozen offline replay, measured with `perf_counter` (milliseconds):

| Question | Standalone retrieval | A full graph |
| --- | ---: | ---: |
| r1 | 1.686 | 4.616 |
| r2 | 0.687 | 5.343 |
| r3 | 0.782 | 5.293 |
| r4 | 0.617 | 4.655 |
| d5 | 0.614 | 5.040 |
| h1 | 0.603 | 4.850 |
| h2 | 0.622 | 5.764 |
| h3 | 0.630 | 6.210 |
| h4 | 0.643 | 5.497 |
| h5 | 0.633 | 7.195 |
| h6 | 0.787 | 4.008 |
| h7 | 0.691 | 4.623 |
| h8 | 0.619 | 4.341 |
| h9 | 0.625 | 4.748 |

The first standalone search includes index construction. The graph performs its own
search; these columns are separate measurements, not additive stages. Model-bound
B/C latency is null offline. Gate-only paths and diagnostic construction timings
are retained per question in `.local/milestone17-reviewed.json`; shadow construction
timing excludes retrieval/context/graph and is not a comparable speedup measurement.
This tiny local corpus is not a production latency benchmark.

No genuine provider latency, live token consumption or paid-model quality was
measured. Future live responses record actual SDK usage and client-measured provider
latency, including structurally rejected outputs. Failed attempts count toward the
request limit but may have unknown usage. Live monetary cost remains unknown unless
independently billed; no invented price estimate is substituted for usage.

## Live experiment boundaries

Offline is the default. Only the user's deliberate `--live-generation` invocation
can construct the pinned `openai/gpt-oss-20b` client. The guide provides the command
for an approved development run; it was not executed during implementation.

The evaluation-wide ceiling is **12 total provider attempts**, including corrections,
failures and optional oracle requests. SDK retries are disabled and no application
transport retry is added. Existing per-run graph budgets remain unchanged. B/C
reserve their full paired worst-case allowance; oracle calls use remaining capacity.
An incomplete run stays explicitly incomplete, not a false abstention. Errors stop
further provider requests globally and produce safe partial reports/nonzero exit.
There is no automatic model/provider switch, continuation or quota retry.

Only exact precomputed payloads from the pinned public fixture and fixed trusted
messages can pass the evaluation client. References, qrels and manual judgments are
never sent to Groq. There is no custom corpus/question/URL input. Tool definitions,
external graph tracing and raw provider-output logging remain absent. Context-local
citations and exact quotations are validated by the adapter and independently by
the graph. These controls do not establish prompt-injection resistance or semantic
truth; Milestone 16's documented in-policy confidentiality gaps are unchanged.

## Validation and limitations

Seventeen new tests cover fixture verification before client construction, disjoint
splits and original questions, default-off behavior with sockets forbidden, unchanged
default gate, gate diagnosis, pinned model/strict schema/zero retries, actual usage
metadata, shared cap including corrections/oracles, paired-budget omissions,
authentication/connection/quota stops, unapproved payload refusal, contradictory
structured abstentions and independently bound semantic review. SDK calls in these
tests are mocked; no credits are consumed. Existing security and workflow regressions
continue to run.

An initial full-suite invocation used system Python (FastAPI 0.104.1/Pydantic 2.12.5)
instead of the repository virtual environment and ended with four module-import
errors; that run is retained in `.local/milestone17-offline-tests.log`. It was not
treated as passing or fixed by altering the API. The existing virtual environment
contains the pinned FastAPI 0.169.1, Pydantic 2.14.4 and Groq 0.37.1. No packages were
installed or changed.

Complete offline regression in that environment:

```text
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
Ran 344 tests in 114.383s — OK (skipped=24)
```

**320 passed, 24 optional skips, zero failures/errors.** Skips are the existing
23 real-database opt-ins and one unavailable semantic-model case. Existing
browser/API/jobs/SSE/public-reader/knowledge/graph/security coverage passed. The
ordinary suite uses local fixture services and mocked SDK/public HTTP/DNS; it does
not silently perform paid generation. No real-database opt-in was run for this
milestone. `pip check` found no broken requirements in the existing environment.
`git diff --check`, new-file whitespace, Python AST parsing, local documentation
links, fixture verification and all 54 bound offline manual judgments also passed.

Remaining limitations are substantive: the corpus and question set are small and
curated; review is by one assistant; full-page extraction and genuine model behavior
are not measured; gate relaxation can trade false abstentions for irrelevant or
conflicting answers; the extractive sentence splitter still mishandles code/decimals;
quotations do not provide a general prose-synthesis or conflict-resolution system;
authentic sources can be wrong or poisoned; deadlines remain cooperative; prompt
data is visible to the provider; and the twelve-request ceiling cannot support a
complete all-question multi-configuration live study with corrections and oracles.
No semantic generalization or live correctness gain is claimed from these results.
