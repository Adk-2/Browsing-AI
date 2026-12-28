# Milestone 13.1 — RAG failure analysis and evaluation, 2026-12-29

Implemented a reproducible oracle/ablation/held-out evaluation and an **opt-in**
deterministic evidence selector. The original TF-IDF ranking and Milestone 13 answer
path remain the defaults. The experiment improves aggregate coverage on both datasets,
but has held-out regressions, including a wrong-fact answer with valid citations.
It is not promoted as a verified replacement. See
[the full algorithm and evaluation guide](../knowledge/FAILURE_ANALYSIS.md).

## Inspection, baseline and preserved work

Local HEAD remains `e64b31e` (Milestone 12). At entry, the complete Milestone 13
implementation, tests and reports were existing uncommitted work: modified README
and SSE test plus untracked knowledge package, fixtures, tests and semantic requirements.
Inspected those actual local files, per-question `.local/milestone13-evaluation.json`,
storage interfaces, Git status, dependencies and current test behavior. No GitHub
snapshot was substituted, and no existing work was staged, committed, reset or deleted.

Before new implementation, ordinary offline discovery collected **217 tests in
102.553 s: 193 passed, 24 skipped, zero failures/errors**. The 24 skips were the
23 opt-in real database tests and the unavailable semantic test. The original
development metrics reproduced exactly in the new harness: P@3 0.380952, R@3
0.952381, MRR 0.928571, seven returned answers, fourteen false abstentions and four
correct abstentions. The earlier statement that all seven answers were supported
is mechanically true, but does not mean all seven answered their questions completely.

No browser, controller, model (`openai/gpt-oss-20b`), generation budget, API/job/SSE
runtime, repository schema, connection infrastructure or history-redaction behavior
changed. The earlier heartbeat-tolerant SSE test edit is retained, not edited again.
No dependency installation, live LLM call, embedding call or model download occurred.

## Phase A: every original failure and oracle results

Independent sufficient-evidence annotations were added for the original 25
questions. The source documents and original question/source labels are byte-for-byte
unchanged, protected by the new manifest. Here, independent means authored separately
from serving/ranking code before the experiments; these are **assistant-authored
synthetic annotations, not externally human-validated evidence**.

Fourteen abstentions were unnecessary under those labels. Thirteen already had
the labelled source in the original top-20 candidates. `q14` had no candidate.
Some relevant candidates scored below the evidence layer's 0.15 cutoff even though
they passed retrieval's 0.1 cutoff. This is evidence filtering loss, not retrieval loss.

For each row below, the oracle selected actual persisted chunks overlapping the
labelled sufficient spans, assigned score 1, and ran the original pipeline. **All
14 false abstentions persisted through the original literal-coverage gate even with
oracle retrieval.** Disabling only that gate diagnostically made nine of them
reference-complete; the other five exposed answer-construction/lexical-interpretation
problems. No oracle label was used by the production selector.

| ID | Actual cause/category | Upstream/downstream | Oracle bypassing only gate: complete? |
| --- | --- | --- | --- |
| q01 | Relevant power score 0.414; coverage 0.750 because requested `duration` is absent. Evidence selection creates missing context. | downstream | yes |
| q04 | Water score 0.228; coverage 0.667 because the answer gives liters, not the word `capacity`. Selection/missing context. | downstream | yes |
| q06 | Air score 0.404; `often` and singular `record` lower coverage to 0.667 despite `records ... every five minutes`. Selection/inflection. | downstream | yes |
| q07 | Archive score 0.223; `log` versus `logs` gives 0.750 coverage. Selection/inflection. | downstream | yes |
| q09 | Bikes score 0.222; `inspected` versus `Inspect` gives 0.667. Selection/inflection. | downstream | yes |
| q10 | Garden is retrieved at 0.138 but removed by 0.15 evidence cutoff, leaving zero coverage; even oracle score 1 still fails `watered` versus `Water`. Selection plus missing context. | downstream | yes |
| q12 | Power score 0.248; `stored`, `keep`, `alive`, `long` yield only 0.500 coverage. Paraphrase interpretation; sufficient text exists but literal selection rejects it. | downstream | yes |
| q13 | Fire score 0.225; `people` missing gives 0.750 coverage. After bypass, the one-quote-per-source constructor chooses the alarm/exit sentence and omits the assembly location. Selection and answer construction; relationship interpretation. | downstream | no |
| q14 | No lexical candidate for `carbon dioxide meter adjusted` versus `CO2`/`calibrate`. Oracle still fails the gate; direct original construction finds no overlapping answer sentence. Retrieval plus downstream lexical interpretation. | upstream and downstream | no |
| q15 | Supplies score 0.228; `next`, `shipment`, `usually` give 0.400 coverage. Paraphrase/temporal ambiguity. Label supports the usual Thursday delivery, not an externally dated next shipment. | downstream | yes |
| q16 | Water 0.198, garden 0.138; coverage 0.400 (`much`, `runoff`, `kept` missing). After bypass, the constructor favors roof-water irrigation wording over the numeric storage fact. Selection plus answer construction. | downstream | no |
| q17 | Weather ranks first at 0.129, network second at 0.122; both removed by evidence cutoff. Oracle still fails `uplink/send/package` matching. Direct constructor ties on `upload` and selects the success indicator rather than fifteen-minute cadence. Ranking error, selection, interpretation and construction. | downstream of candidate retrieval; first-rank error upstream | no |
| q18 | Both sources retrieved (0.297/0.262); `time` and `duration` lower coverage to 0.667. Compound evidence selection/missing context. | downstream | yes |
| q21 | Archive 0.131 and network 0.130 both removed by evidence cutoff; zero retained coverage. Oracle bypass still picks the upload-success sentence instead of upload cadence. Multi-document selection and answer construction. | downstream | no |

There were also **two incomplete non-abstaining answers** missed by the old support
metrics:

| ID | Cause | Oracle result |
| --- | --- | --- |
| q19 | Water guide at 0.131 is filtered out while notice at 0.385 remains. The constructor returns the notice's sentence quoting the older guide's one-minute rule, omitting the notice's own three-minute rule. Conflicting evidence, missing context and construction. | Gate passes with oracle; original constructor remains incomplete. |
| q20 | Both sources/context are present and coverage is 1.000. The supply quotation says the sheet covers weekly delivery, but never says **Thursday**. Topic overlap is mistaken for the requested answer value. | Gate passes with oracle; original constructor remains incomplete. |

All sixteen failing cases pass a separate **labelled quotation validity** oracle:
the exact independent reference spans can be quoted with real persisted chunk IDs
and pass existing citation/substr checks. This proves support/attribution exists in
the controlled corpus, by construction; it is not an autonomous generated-answer
result. Missing context above is a pipeline consequence, not a missing source document.

The full generated trace contains candidate scores, coverage, missing terms,
context reasons, categories, oracle IDs and outcomes:
`.local/milestone131-comparison.json`, key `root_causes`.

## Phase B: experiments and engineering decisions

| Development configuration | Recall@3 | Returned answer coverage | Reference-complete answers |
| --- | ---: | ---: | ---: |
| Original retrieval and selection | 0.952381 | 7/21 | 5 |
| Normalized retrieval only | 0.904762 | 7/21 | 5 |
| Original retrieval + final selector | 0.952381 | 14/21 | 14 |
| Normalized retrieval + final selector (rejected) | 0.904762 | 14/21 | 14 |

Simple suffix/prefix normalization hurt retrieval, so **no ranking change was
adopted**. A tiny optional tokenizer injection supports the ablation; its default
is the original tokenizer. The selected changes are evidence selection and answer
construction, not a claimed retrieval improvement.

The opt-in selector interprets generic answer types, splits coordinated requests,
requires full normalized anchors in a sentence plus its source title, and requires
a new typed value for time questions. It ranks candidate sentences by anchor overlap,
deduplicates exact chunks only within a source/version, and allows distinct chunks
and quotations from one source. It preserves separate attributions and all existing
quote/citation checks. A single-request legacy fallback retains the original 80%
gate plus answer-type validation. Compound requests must support every part.

A looser document-wide anchor approach was rejected because an unrelated sentence
mentioning a warranty could lend that qualifier to a battery-duration sentence.
The final local rule rejects that counterexample, at the cost of abstaining on q20
because the weekly-delivery qualifier and Thursday fact are not locally connected
under its simple rules. Coverage was not increased by accepting that unsafe match.

Candidate inspection remains separate from final context packing. Selection reruns
after truncation, so excluded evidence cannot justify output. Numeric/shared-wording
conflicts or explicit conflict language trigger unresolved multiple-source quotations;
if packing hides an already discovered alternative, the answer abstains. This detects
the two annotated conflict cases but is not general contradiction detection or source
authority resolution. q19 now quotes both independent one- and three-minute statements
and flags the disagreement, rather than deciding which rule applies.

The development depth/context sweep produced these complete-answer counts:

| Candidate depth | Context 1 chunk | Context 3 chunks | Context 5 chunks |
| --- | ---: | ---: | ---: |
| 3 | 11 | 14 | 14 |
| 10 | 11 | 14 | 14 |
| 20 | 11 | 14 | 14 |

Candidate source recall stayed 0.952381 throughout. Larger candidate depth did not
repair the vocabulary miss; larger context helped compound/conflicting cases.
There is no evidence here that deep retrieval itself improves quality. Defaults
remain 20 inspected candidates and five final chunks/6000 characters to preserve
the prior comparison conditions. The sweep ran only on development data.

## Phase C: frozen held-out set and identical conditions

Before tuning, added 24 questions on eleven new documents: twelve exact-keyword,
three paraphrased, one conflicting, one multi-document, one multi-chunk and six
unanswerable cases. There are 18 answerable questions and twelve active chunks
(the rover document spans two). No source identity overlaps the development corpus.
The same author could see both sets; the synthetic holdout is predeclared, **not a
blinded human study**. Author familiarity with held-out vocabulary limits independence;
only development scores were used to select configurations, but these results do
not establish generalization to unseen real-world questions. Independent human
annotations are unavailable.

The final choice was frozen before the first held-out execution, with source hashes:

```text
selection.py  981ccbe51cb7c5fe828e3a692a7663362f13ccbe314543667395ad25b989b87c
retrieval.py  0833b19846298930cf87fbef5b182805030d49a80070128d6832d0d9fec8ebb0
```

Those hashes were verified unchanged after held-out scoring. No held-out failure
was used to revise the selector, normalizer, labels or thresholds. Manifest checks
also confirm all corpus/question/evidence files remain frozen.

Baseline and selected pipelines read the same temporary SQLite corpus and unchanged
80-word/20-overlap chunking, inspect 20 candidates and use the same final five-chunk,
6000-character serialization budget. There are no LLM/model calls. The strict
correctness proxy requires all labelled sufficient verbatim spans, correct sources,
quote support and explicit conflict status where annotated. It is not human semantic
correctness and may reject alternative sufficient evidence or valid paraphrases.

| Metric | Development baseline | Development selected | Held-out baseline | Held-out selected |
| --- | ---: | ---: | ---: | ---: |
| Answerable / total | 21/25 | 21/25 | 18/24 | 18/24 |
| Total answers returned (including unanswerable responses) | 7 | 14 | 7 | 12 |
| Answer coverage on answerable questions | 7/21 = 33.33% | 14/21 = 66.67% | 6/18 = 33.33% | 12/18 = 66.67% |
| Reference-complete answers | 5 | 14 | 5 | 11 |
| Correctness proxy on all returned answers | 71.43% | 100% | 71.43% | 91.67% |
| Reference-complete rate on answerable questions | 23.81% | 66.67% | 27.78% | 61.11% |
| Mechanical quotation faithfulness | 100% | 100% | 100% | 100% |
| Citation ID membership | 100% | 100% | 100% | 100% |
| Citation source-label correctness | 100% | 100% | 85.71% | 100% |
| Answer/abstain decision accuracy | 44% | 72% | 45.83% | 75% |
| Correct unanswerable abstentions | 4/4 | 4/4 | 5/6 | 6/6 |
| Precision@3 | 0.380952 | 0.380952 | 0.351852 | 0.351852 |
| Recall@3 / candidate source recall | 0.952381 | 0.952381 | 0.944444 | 0.944444 |
| MRR | 0.928571 | 0.928571 | 0.944444 | 0.944444 |

Abstention accuracy measures the **decision**, not the correctness of answer text;
an incorrect answer to an answerable question can still have a correct decision.
Faithfulness/citation checks are conditional on returned answers; abstentions do
not receive vacuous credit. Retrieval uses source labels and can hide missing chunks
within a source. Answer checks require all labelled spans, exposing compound omissions.

### Actual latency, both order-controlled passes

Each pass performs five repetitions of every question: 125 timed queries per
development configuration, 120 per held-out configuration. Pass 1 runs baseline then
selected; pass 2 runs selected then baseline. `perf_counter` measures search and
search-plus-selection separately. Data, code settings and process are identical;
the host is not dedicated, so both passes are reported without a speedup claim.

| Dataset/pass | Pipeline | Search mean / p95 ms | Search + answer mean / p95 ms | Cold rebuild ms |
| --- | --- | ---: | ---: | ---: |
| Development 1 | baseline | 4.292 / 6.599 | 4.738 / 7.285 | 4.848 |
| Development 1 | selected | 3.863 / 5.653 | 6.150 / 9.819 | 8.085 |
| Development 2 | baseline | 4.153 / 7.793 | 4.624 / 7.992 | 5.062 |
| Development 2 | selected | 3.792 / 5.466 | 5.840 / 8.773 | 4.867 |
| Held-out 1 | baseline | 3.607 / 5.336 | 4.023 / 6.022 | 8.304 |
| Held-out 1 | selected | 5.358 / 10.557 | 7.970 / 15.547 | 6.710 |
| Held-out 2 | baseline | 2.386 / 3.744 | 2.675 / 4.202 | 3.015 |
| Held-out 2 | selected | 2.244 / 3.207 | 3.505 / 5.431 | 8.390 |

The selected path adds processing cost. Search-only differences are host/runtime
variation with the same retrieval algorithm, not an optimized search result.
Cold rebuild means fresh in-memory vectors, not uncached physical disk reads.
The prior milestone's 1.254-ms mean was a different run and is not used as the
baseline for this comparison. Quality results were identical between both passes.

## Every remaining failure and regression

All seven remaining development failures are abstentions:

| ID | Remaining cause |
| --- | --- |
| q12 | Stored power/keeping equipment alive is not matched to the battery-operation statement by local lexical anchors. Relevant source retrieved; downstream interpretation. |
| q13 | People gathering after an alarm requires linking location and alarm sentences; strict local anchors and compound construction cannot establish that relationship. Relevant source retrieved. |
| q14 | Carbon dioxide/meter/adjusted still has no lexical candidate. Both retrieval and downstream interpretation remain unresolved. |
| q15 | Shipment/next/usually versus delivery needs paraphrase/temporal interpretation. Relevant source retrieved; no absolute next date is inferred. |
| q16 | Runoff/kept versus cistern storage remains unmatched; the selector refuses to substitute the irrigation statement. |
| q17 | Weather still ranks before network; uplink/package vocabulary is not connected to gateway/bundles. Relevant source is in the candidate set but local answer selection fails. |
| q20 | Local evidence cannot attach `weekly supply delivery` to the separate Thursday sentence. The former incomplete answer is now withheld. |

All seven remaining held-out failures:

| ID | Outcome and cause |
| --- | --- |
| h03 | **Wrong fact, regression:** asks specimen-chamber temperature but returns the ten-minute readings cadence. Prefix normalization conflates `specimen` with the removed request stem `specify`; the broad quantity type accepts a time number and lexical tie-breaking picks the wrong sentence. Citation/faithfulness checks still pass. |
| h05 | **False abstention, regression:** the location pattern requires a preposition; `assembly point is the west ramp` has no matching location preposition. Relevant source is retrieved. |
| h13 | False abstention; missing entry pass versus lost visitor badge is a vocabulary/relationship paraphrase with no retrieved candidate. Retrieval and downstream limitations. |
| h14 | False abstention; maximum parcel weight versus `may weigh at most` is not normalized into a common local expression. Ferry is retrieved. |
| h15 | False abstention; backups versus snapshots is an unsupported lexical paraphrase. Recorder is retrieved. |
| h17 | False abstention on the compound answer; `retention` versus `retained` diverges under the simple stem rule. Both sources are retrieved. |
| h18 | False abstention; multiple rover chunks are retrieved, but the first location facet hits the same pattern limitation as h05. Original baseline returned only the assembly quotation, omitting the return time; new path refuses a partial answer. |

Of the five reference-complete held-out baseline answers, h03 and h05 regress;
eight newly complete answers offset these in the aggregate. That net gain does not
erase the regressions. The original default path is retained. The held-out h20
baseline quotes `serial number is not documented` without setting abstention;
the improved path correctly abstains. This is an answer/abstain protocol failure,
not fabrication of an actual serial number. All four original unanswerable cases
remain correctly abstained, and all six held-out unanswerables now abstain.

Both labelled conflict questions (q19, h16) return distinct supported alternatives
with `possible_conflict_unresolved`. Mechanical checks pass; authority and factual
truth are not inferred. The selector remains unable to reliably detect non-numeric
or implicit contradictions. Prefix collisions, regex answer-type errors, simplistic
coordination and lexical relationship gaps require broader future evaluation,
not patches based on this now-exposed held-out set.

## Tests, dependencies and resource lifecycle

Final ordinary offline suite:

```text
python -m unittest discover -s tests -v
Ran 239 tests in 106.888s
OK (skipped=24)
```

**215 passed, 24 skipped**, zero failures/errors. The skips are the 23 opt-in
database integrations and the optional semantic experiment.

Final opted-in local integration suite:

```text
python -m database_learning.run_tests
Ran 239 tests in 102.945s
OK (skipped=1)
```

**238 passed, one skipped**, zero failures/errors. All 216 previously executable
Milestone 13 integration tests and 22 new tests passed. The 23 PostgreSQL/Redis
cases ran against the real existing loopback-only PostgreSQL 16.16 and Redis 8.12.2
containers, not database mocks. Existing browser/API/job tests exercised their
controlled real local fixtures and offline/mock model configurations. New selection,
metric, oracle, multi-chunk, conflict, budget, qualifier-leakage and malicious-data
tests are deterministic and make no model calls. Existing generation-adapter SDK
tests remain mocked; benchmark and oracle runs use no generation adapter.

The only skipped integration is the optional Sentence Transformers test; dependencies
and a trusted local model remain unavailable. No semantic/hybrid result is claimed.
Generated comparison/root-cause/timing/test artifacts are in ignored `.local/`.
No credential files, production data, persistent volume or default corpus are removed.
The existing database services are stopped after validation, retaining their volume.
`git diff --check` passed, `pip check` found no broken requirements, new Python
files parsed successfully and documentation links resolved. Frozen algorithm hashes
and generated-output ignore rules were verified. No new mandatory dependency or
credential file was introduced.

Review [the implementation guide](../knowledge/FAILURE_ANALYSIS.md) for every new
file/function, algorithmic choice and metric denominator. Human review of the
annotations and an untouched future test set remain necessary for stronger claims
about semantic correctness or generalization.
