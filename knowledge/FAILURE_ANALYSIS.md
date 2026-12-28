# RAG failure analysis and evaluation (Milestone 13.1)

The original Milestone 13 retrieval/evidence functions and demo remain the default.
The new `EvidencePipeline` is an **opt-in deterministic experiment**. Its held-out
failures are documented; it is not a verified general-purpose answerer. No model,
database backend, browser permission, job state, API route or execution budget changes.

## Run and use

```powershell
python -m knowledge.benchmark --repeats 5 --output .local/milestone131-development.json
python -m knowledge.benchmark --include-heldout --repeats 5 --output .local/milestone131-comparison.json
python -m unittest discover -s tests -v
python -m database_learning.run_tests
```

The benchmark uses newly created temporary corpora and explicit synthetic source
grants. It writes no existing corpus or history. Both pipelines read the same
normalized documents, chunk settings (80/20), SQLite corpus, candidate depth (20),
context count (5) and final JSON budget (6000 characters). It excludes HTTP/browser
time so ingestion cannot confound retrieval timings. These are controlled synthetic
direct-ingestion evaluations, not new live-browser performance measurements.
The temporary stores close connections per operation and are removed on exit.
Only the requested JSON report persists; use ignored `.local/` for generated output.

To try the selector on an already approved corpus:

```python
from knowledge.retrieval import TfidfRetriever
from knowledge.selection import EvidencePipeline
from knowledge.store import KnowledgeStore

store = KnowledgeStore()  # Reads the independent existing corpus; default grants deny writes.
pipeline = EvidencePipeline(TfidfRetriever(store), depth=20, max_chunks=5, max_chars=6000)
context, answer, possible_conflict = pipeline.answer("Your research question")
```

`answer` contains exact quotations or an abstention, not free-form claims. If
`possible_conflict` is true, preserve the distinct source citations and unresolved
status; do not present one quotation as authoritative. A discovered conflict that
cannot fit the final context yields an abstention. General contradiction detection
and source authority inference remain unavailable.

## New files and changes

| File | Functions/data and purpose |
| --- | --- |
| `selection.py` | `normalized_tokens`, `Facet`, `facets`, `sentences`, `matches_type`, `pick`, `possible_conflict`, `EvidencePipeline.__init__/prepare/answer`. Experimental selector described below; imports no annotations or evaluation code. |
| `failure_analysis.py` | `load_dataset` joins/validates independent annotations; `reference_check` scores required evidence; `oracle_hits` selects persisted chunks only for diagnostics; `diagnose` traces baseline failures; `summarize` defines explicit denominators; `measure` collects quality and repeated timings. |
| `benchmark.py` | `CHOSEN` records the fixed configuration; `build_store` creates a temporary explicitly approved synthetic corpus; `validate_manifest` verifies frozen fixture hashes; `run` orchestrates development ablations, diagnostics, sweeps and optional held-out evaluation; `main` is the CLI. |
| `../tests/fixtures/knowledge/development_evidence.json` | Required verbatim evidence spans and conflict labels for the unchanged 25 development questions. No expected generated answer text is passed to serving code. |
| `../tests/fixtures/knowledge/heldout_corpus.json` | Eleven new synthetic documents with different source identities and facts, including two rover chunks and conflicting printer instructions. |
| `../tests/fixtures/knowledge/heldout_questions.json` | Twenty-four held-out questions: 18 answerable, six unanswerable, with independently specified source/span/conflict labels. |
| `../tests/fixtures/knowledge/evaluation_manifest.json` | SHA-256 integrity manifest for original and new evaluation inputs, plus annotation provenance. A mismatch stops benchmarking. |
| `../tests/test_knowledge_selection.py` | Thirteen generic, non-benchmark tests for selection, counterexamples, budgets, conflicts, deduplication, multiple chunks, malicious data and legacy compatibility. |
| `../tests/test_knowledge_analysis.py` | Nine tests for oracle provenance, reference completeness, frozen inputs and metric denominators. |
| `../diagnostics/milestone-13.1-report.md` | All baseline root causes, oracle outcomes, development/held-out metrics, remaining failures and actual validation results. |

`TfidfRetriever` gains one optional `tokenizer` callable used consistently for
document and query vectors. Its default remains the exact original `tokens` function,
so the existing hand-calculated cosine test and rankings remain valid. The optional
normalizer is used in a rejected retrieval ablation, not the chosen retrieval path.
No new mandatory/optional dependency or model download is introduced.

## Labels, separation and evaluation discipline

The original 25 questions are development data. They and their original corpus
were not edited. Before algorithm changes or candidate measurements, additional
development sufficient-evidence annotations and the separate held-out corpus,
questions and evidence labels were written and frozen in the manifest. The same
assistant authored these fixtures and implementation: labels are independent of
ranking/output code but **not externally human-validated**, and the author could
see the held-out text. This is a predeclared synthetic holdout, not a blinded human
study. No human correctness scores or model-judge scores are claimed.

Development ablations test original retrieval/selection, normalized retrieval only,
new selection only and their combination. A 3/10/20 candidate-depth by 1/3/5 context
count sweep changes those dimensions independently. Held-out data is not used for
these choices. The final selector/retriever source hashes were saved before the
first held-out run; they remain unchanged afterward. Remaining failures are reported,
not patched using the held-out labels.

Neither serving module imports `load_dataset`, `oracle_hits`, fixture paths,
`required_evidence`, `relevant_sources` or question IDs. Evaluation labels are only
used by diagnostic/scoring code. Oracle experiments must never become a production
retrieval fallback or be reported as ordinary retrieval performance.

## Root-cause and oracle experiments

For each answerable baseline failure, `diagnose` records actual candidate source,
position and score; the 0.15 evidence threshold's literal coverage and missing words;
selected-context sources/reason; upstream/downstream categories; and three oracle
checks. The independent evidence spans identify which actual persisted chunks
overlap sufficient source text. Oracle retrieval assigns those chunks score 1;
it does not create documents or pretend the original retriever found them.

1. **Same gate:** pass oracle chunks through the unchanged 80% literal coverage gate.
   This isolates whether ideal source retrieval alone would repair the failure.
2. **Bypass gate:** explicitly disable only that gate for a diagnostic run, keeping
   context budgets, original extractive construction and citation validation.
   This is not the deployed selector and is not an improvement claim.
3. **Labelled quotation validity:** quote the independently labelled sufficient
   spans with IDs of real persisted chunks, then validate them. This checks that
   support exists and attribution works, by construction; it is not a generated answer.

These distinguish retrieval loss, score/coverage filtering, missing bounded context,
ambiguous lexical interpretation, conflicting evidence and answer construction.
Paraphrase cases are marked for interpretation review, rather than asserting that
every paraphrase is intrinsically ambiguous. The report explains each case.

## Selected algorithm and supporting evidence

The baseline rejected correct sources because query intent words (capacity, duration,
period) need not occur in answers, and because exact inflections differ. It also
picked topic sentences that contained no requested value and restricted answers to
one quotation per source, losing compound facts. The replacement is a small lexical
selector, not semantic retrieval or an LLM substitute:

1. `normalized_tokens` applies the existing Unicode tokenizer, simple plural/`ed`/
   `ing` suffix stripping and a five-character prefix. This is used only in selector
   matching by default. It merges some inflections but also unrelated words; the
   held-out `specimen`/`specify` collision demonstrates that risk. There is no synonym
   table, pretrained model, source-specific rule or stored answer lookup.
2. `facets` splits coordinated requests at `and`. Generic request terms and answer
   attributes identify time, quantity, location, person or text requests; attributes
   such as duration are requirements on the answer type, not literal source words.
   Each part keeps its own lexical anchors. A second elliptical part inherits the
   preceding answer type. This simple parsing can fail on more complex coordination.
3. `pick` groups candidates by source/version, requires full normalized anchor
   availability, then requires all anchors in a candidate **sentence plus its source
   title**, with at least one anchor in the sentence itself. It never builds a fact
   by borrowing qualifiers from unrelated sentences. Typed matches use fixed general
   number/time/location patterns; the time value must add information beyond words
   already in the question. Person extraction conservatively abstains. These patterns
   have known blind spots and type confusion; a title is untrusted attribution, not
   proof that a sentence answers the question.
4. Candidate sentences rank by matching anchor count, then stable source/position/
   text tie-breaking. This is lightweight evidence reranking; original TF-IDF scores
   and returned retrieval rankings are unchanged. Exact duplicate text is removed
   only within the same source/version, retaining independent source provenance.
   Multiple chunks/quotations from one source may answer separate facets.
5. The best evidence and possible competing numeric facts are promoted for packing
   through the original JSON-budget serializer. The 20 candidate inspection slots
   are separate from the final five chunks/6000 characters. After packing/truncation,
   selection runs again on **only retained excerpts**. Every facet must still be
   supported; quotes must be exact substrings with valid citations. At most five
   quotations may be returned. Failure causes an abstention, including incomplete
   compound requests, not an invented missing answer.
6. `possible_conflict` flags different-source numeric disagreements with shared
   wording, or explicit conflict wording among competing candidates. It preserves
   both quotations and reports `possible_conflict_unresolved`; it cannot decide scope,
   truth or precedence. If a known competing quotation is cut by context bounds,
   return `conflicting_context_incomplete`. This is deliberately a limited possible-
   conflict heuristic, not general natural-language contradiction detection.
7. A single request the selector cannot interpret can use the original 80%-coverage
   extractive path, with the same budget and additional answer-type validation. This
   preserves supported legacy answers without lowering that gate. Compound requests
   cannot use that fallback to hide an unsupported part.

The final serializer is called with its old global word-coverage filter disabled
because the new selector checks local normalized anchors and requested values instead.
That is a different answerability heuristic, not evidence that grounding is solved.
Exact citation/quotation validation, untrusted-data handling and budgets are unchanged.
Counterexample tests reject unsupported warranty/voltage facts and purely restated
question words. The held-out wrong-fact answer shows that the replacement still has
answer-selection errors despite mechanical faithfulness.

## Metrics and timings

Retrieval still uses source-level Precision@3, Recall@3 and MRR over up to 20 chunks
deduplicated to ranked sources. Candidate recall is measured at the independently
configured depth. Missing hits divide precision by three. Empty relevance sets do
not enter P/R/MRR. Source recall can hide missing evidence within a multi-chunk source;
the separate reference-span and full-answer checks reveal such incomplete answers.

Answer coverage divides non-abstaining answerable cases by answerable cases. The
**correctness proxy** requires every labelled sufficient verbatim span in appropriately
cited quotations, no unlabelled cited source, valid quote support and explicit conflict
status when labelled. It is stricter than citation membership and can be stricter
than semantic sufficiency; alternative valid paraphrases/evidence may get no credit.
Correct-answer rate divides those complete answers by answerable cases. Correctness
on returned answers includes false responses to unanswerable questions in its denominator.

Faithfulness checks exact substring support in every cited excerpt. Citation
membership checks IDs; citation source correctness checks the independent source
labels. Abstentions get no vacuous citation credit. Abstention accuracy measures
the answer/abstain **decision** across all questions, independently of fact correctness;
a wrong answer to an answerable question can have a correct decision but wrong content.
Unanswerable abstention and every remaining failure ID are reported separately.
These deterministic checks are not human semantic scoring or external fact verification.

`perf_counter` measures forced cold in-memory rebuild separately, repeated full warm
search (including SQLite revision reads), and search plus selection. Both configurations
use the same data/process/settings, in baseline/improved then improved/baseline order,
five repetitions per question per pass. Selection cost is excluded from search-only
latency. The machine is not dedicated; variation and both passes are reported. Because
retrieval is unchanged, timing differences do not establish a retrieval speedup.

All results and remaining failures are in
[the validation report](../diagnostics/milestone-13.1-report.md). The optional semantic
experiment remains unavailable. All generation-adapter SDK behavior in the existing
tests is mocked; benchmark/oracle/selector runs use no model at all.
