# Milestone 14 validation — 2026-12-29

Implemented an optional five-node LangGraph research workflow around existing
knowledge retrieval, evidence construction, answer preparation and quotation checks.
It adds bounded conditional execution and sanitized node traces without changing
the synchronous agent, browser permissions, jobs/SSE, databases or public API.
See [the complete workflow guide](../research_workflow/README.md) for every file,
state field, node, edge, budget and failure/resource path.

## Actual local baseline and dependency verification

Inspected local HEAD `e64b31e`, the existing uncommitted Milestones 13/13.1 code,
fixtures/reports/tests, knowledge interfaces, generation adapter, dependencies,
Git status and the latest measured failures. All existing modified/untracked work
was preserved. No Git staging, commits, resets or cleanup were performed.

Before implementation/installation:

```text
python -m unittest discover -s tests -v
Ran 239 tests in 95.002s
OK (skipped=24)
```

That is 215 passed and 24 skips (23 opt-in database integrations plus one unavailable
semantic-model test), zero failures/errors. The environment was CPython 3.12.4,
Pydantic 2.14.4 with no installed LangGraph. The original model remains
`openai/gpt-oss-20b`; no existing LLM/browser execution budget changed.

Verified the [LangGraph 1.3.6 release](https://pypi.org/project/langgraph/1.3.6/),
[StateGraph API](https://docs.langchain.com/oss/python/langgraph/graph-api) and
[tracing-disable API](https://docs.langchain.com/langsmith/trace-with-langchain#trace-selectively),
then resolved and installed `requirements-research.txt`. The three direct optional
pins are LangGraph 1.3.6, langchain-core 1.9.7 and langsmith 0.18.3. Installed
signatures for StateGraph compilation, tracing context and callback-context isolation
were inspected and exercised by real graph tests.

The initial sandbox network check was blocked; the elevated check reached PyPI but
its certificate chain was not in pip 24.0's bundled trust store. A local bundle of
the existing Windows trusted public CA certificates plus pip's CA bundle allowed
resolution with TLS verification enabled. No insecure trusted-host bypass or global
trust/environment mutation was used. Generated install plans/certificates/logs stay
ignored under `.local/`.

The install added **25 distributions and changed zero pre-existing package versions**:

| Distribution | Installed version |
| --- | --- |
| langgraph | 1.3.6 |
| langchain-core | 1.9.7 |
| langchain-protocol | 0.0.22 |
| langgraph-checkpoint | 4.4.2 |
| langgraph-prebuilt | 1.2.0 |
| langgraph-sdk | 0.4.17 |
| langsmith | 0.18.3 |
| httpcore2 / httpx2 | 2.18.4 / 2.18.4 |
| requests / requests-toolbelt | 2.34.2 / 1.0.0 |
| charset-normalizer / urllib3 | 3.5.3 / 2.8.1 |
| jsonpatch / jsonpointer | 1.49 / 3.13 |
| meteorjson / ormsgpack | 3.13.0 / 1.13.1 |
| packaging / PyYAML | 26.4 / 6.0.5 |
| tenacity / truststore | 9.2.1 / 0.10.5 |
| uuid-utils / websockets | 1.3.0 / 17.4 |
| xxhash / zstandard | 4.1.0 / 0.26.0 |

Base `requirements.txt` is unchanged. There is no full LangChain agent/model
integration, prebuilt agent, remote graph server, WebSocket endpoint or checkpoint
backend in use. Installed SDK/checkpoint/tracing packages are transitive dependencies,
not enabled services. A subprocess deliberately blocking all three optional module
families successfully imported base knowledge and workflow schemas; constructing
the graph produced its actionable optional-install error.

## Architecture and bounded behavior

The graph is fixed:

```text
START -> retrieve -> prepare_context -> construct_answer -> validate_output -> finalize -> END
                                                    ^              |
                                                    |-- one retry -|
```

Retrieval errors/budgets route directly to finalization. Context insufficiency,
experimental selector rejection or generation over an explicitly detected possible
conflict also skips generation. Validation success or a legitimate model abstention
terminates. Only invalid generated output may loop, with at most one corrective
attempt and all call/operation/time allowances still checked. Transport failures
do not consume an invalid-output correction; they terminate with a safe error.

Default behavior reuses `prepare_context`'s original 0.15 score/80% coverage gate and
`extractive_answer`, inspecting 20 candidates and packing five chunks into 6000
characters. Experimental selection remains explicitly configurable and reuses
`EvidencePipeline.prepare`, including its unresolved limitations. That combined
helper prepares context and selects an answer together; the context node caches
its answer and the construction node adopts it rather than duplicating the selector.

Each run has fresh typed state, UUID and counters. It has a default six-work-operation
budget, ten-second cooperative deadline and independent LangGraph step limit of ten.
The normal path uses four work operations; a correction path uses six. Administrative
finalization remains available after budget failure. Generation is disabled by default,
with a zero-call budget; explicit configuration can admit at most two calls, one
correction and 1024 configured completion tokens per call. A client configured above
the token cap is rejected, not silently changed. No model/client is constructed
by the graph, and no retry policy is delegated to LangGraph.

The existing `GenerationAdapter` is reused. Its corrective wrapper adds only a fixed
system instruction and the same bounded untrusted evidence; invalid raw output is
never echoed. The validation node separately revalidates schema, boolean abstention,
quotation bounds, citation membership and exact substring support in **every** cited
excerpt. Finalization checks again. Passing these checks is explicitly structural/
quotation support, not semantic answer correctness, relevance, truth or completeness.

No raw state, checkpointer, store, resume input or task persistence is configured.
The internal value stream is consumed only by the runner. Final results project
approved quotations and cited metadata for the caller; sanitized CLI reports omit
those content fields. Existing jobs, SSE streams and history redaction are untouched.

## Privacy failure found and corrected during testing

The first focused run had 30 passes and one failure: an enclosing Runnable's callback
received graph/node state despite passing `callbacks=[]`. The fix runs each invocation
inside a fresh `set_config_context` and disables LangSmith tracing, parent inheritance,
tags and metadata in that isolated context. It restores the caller's context on exit.
No global environment variables are changed. The corrected parent-callback test
observes only the enclosing Runnable, not the raw graph/node states.

Another test enables tracing environment flags with a synthetic API key and makes
socket connection and LangSmith client construction fail if attempted. It passes
with zero attempts. Invalid output/exception details are never included in traces;
tests use private marker strings to check redaction. This protects this runner's
intermediates; an application can still deliberately log its own question/final
research result outside the runner, so full results are not agent-history log records.

## Offline CLI demonstration and actual traces

```powershell
python -m research_workflow.demo --db .local/knowledge-demo.sqlite3 --output .local/milestone14-demo.json
```

This used the existing approved, persistent synthetic corpus without fetching pages
or changing its documents. Model cases instantiate the existing LLMClient with a
fully mocked SDK and explicit unchanged model name. No live SDK client/API call or
model download occurred. The mock transport is closed after each case. The report
contains UTC event IDs/timestamps, fixed node/outcome/error codes, elapsed times and
operation/call/correction counts; no question, body, URL, credential or model reasoning.

| Demonstration | Terminal status/code | Operations | Model calls | Corrections |
| --- | --- | ---: | ---: | ---: |
| Successful retrieval (`battery backup`) | completed / ok | 4 | 0 | 0 |
| Insufficient evidence | abstained / insufficient_evidence | 2 | 0 | 0 |
| Explicit experimental conflict | completed / possible_conflict_unresolved | 4 | 0 | 0 |
| Invalid JSON, then valid supported JSON | completed / ok | 6 | 2 | 1 |
| Two invalid responses | failed / invalid_output_exhausted | 6 | 2 | 1 |
| Invalid response with only one call allowed | failed / model_call_budget | 4 | 1 | 0 |

Observed sanitized node/code sequences:

```text
success:
retrieve[ok] -> prepare_context[ok] -> construct_answer[ok]
-> validate_output[ok] -> finalize[ok]

insufficient:
retrieve[ok] -> prepare_context[ok] -> finalize[insufficient_evidence]

conflict (explicit selector opt-in):
retrieve[ok] -> prepare_context[ok] -> construct_answer[ok]
-> validate_output[ok] -> finalize[possible_conflict_unresolved]

invalid-output recovery:
retrieve[ok] -> prepare_context[ok] -> construct_answer[ok]
-> validate_output[invalid_generated_output] -> construct_answer[ok]
-> validate_output[ok] -> finalize[ok]

retry exhausted:
retrieve[ok] -> prepare_context[ok] -> construct_answer[ok]
-> validate_output[invalid_generated_output] -> construct_answer[ok]
-> validate_output[invalid_generated_output] -> finalize[invalid_output_exhausted]

model-call budget exhausted:
retrieve[ok] -> prepare_context[ok] -> construct_answer[ok]
-> validate_output[invalid_generated_output] -> finalize[model_call_budget]
```

An `ok` construction event means that operation returned, not that its candidate
was valid; the separate validation event decides that. Failed terminal runs return
an empty abstaining answer and no references. The conflict case retains separate
supported source quotations and unresolved status; it does not decide which rule
is authoritative. Default mode reports conflict `not_assessed` to preserve original
behavior. Explicit conflict plus generation abstains with `unresolved_conflict` and
zero model calls, tested separately.

For comparison, an additional invocation of the original adapter with the **same
invalid-then-valid SDK script and same context** returned `invalid_citation_or_quote`
after one call. The graph accepted the second scripted supported response after one
correction. This measures a newly supplied retry policy, not improvement in model
intelligence: the mock deliberately supplies the second valid response. A procedural
implementation of the same policy could do the same thing.

## Identical-input comparison and benefit assessment

Both paths used the same existing corpus/retriever, 20 candidates, original context
defaults, five chunks, 6000 characters and original extractive answer construction.
The 25 development questions were each repeated five times, alternating execution
order between graph and procedural calls: **125 timed runs per pipeline**. Compilation
and corpus setup are outside timings; `perf_counter` measures the entire call,
including graph scheduling, validation, UUID and trace work. Warm index caching is
shared; these are local measurements on a non-dedicated machine.

| Measurement | Original procedural | Graph |
| --- | ---: | ---: |
| Mean elapsed | 1.163816 ms | 2.865678 ms |
| Median elapsed | 0.8927 ms | 2.7332 ms |
| p95 elapsed | 1.7833 ms | 4.7712 ms |
| Answer mismatches | — | 0 / 125 |

Mean graph cost was about **1.702 ms extra**, or **2.46 times** the procedural
elapsed time in this run. This is not a retrieval-only benchmark or a general
throughput claim. There was **no measured retrieval, coverage or answer-quality
improvement** from using the graph: all default answers were identical, including
the known Milestone 13 failures. The opted-in selector retains its known Milestone
13.1 regressions; the graph does not repair them. No new semantic/human correctness
evaluation or embedding experiment was performed.

The demonstrated functional additions are bounded invalid-output repair, independent
fail-closed validation/budget checks and a uniform node trace. None requires LangGraph
in principle; the framework primarily makes state transitions and their inspection
clearer. For five mostly deterministic operations, that organizational benefit comes
with substantial dependency and runtime overhead. It is not evidence that replacing
the existing agent or procedural pipeline would improve the product.

## Final tests and remaining limitations

Focused real graph/configuration tests after the callback fix:

```text
Ran 31 tests in 4.309s — OK
```

Full standard offline suite with optional LangGraph installed:

```text
python -m unittest discover -s tests -v
Ran 270 tests in 107.312s
OK (skipped=24)
```

**246 passed, 24 skipped**, zero failures/errors. Its skips are the 23 opt-in database
tests and the unavailable semantic test; every new graph test executed.

Full opted-in local integration suite:

```text
python -m database_learning.run_tests
Ran 270 tests in 102.165s
OK (skipped=1)
```

**269 passed, one skipped**, zero failures/errors. All 238 previously executable
tests and 31 new tests passed. The existing 23 database integration cases ran against
real local PostgreSQL 16.16 and Redis 8.12.2, preserving their loopback-only setup
and volume. Real local browser/API/job/reader cases also ran; generation SDKs were
mocked/offline. The sole integration skip is the optional unavailable local semantic
model, not LangGraph. No LLM API credits were consumed.

Tests cover actual node construction/routing, normal/insufficient/empty paths,
forged citations and unsupported text, independent validation even if adapter checks
are bypassed, invalid schema, valid abstention, transport failures, zero/one/two call
budgets, disabled corrections, token caps, operation limits, deterministic late-result
deadline checks, independent graph-step stop, context limits, opt-in conflicts,
sequential/concurrent state isolation, 25-question procedural parity, optional
dependency absence, sanitized errors and external/inherited tracing suppression.
Fake clocks/synchronization are used rather than arbitrary sleep assertions.

Important remaining limits:

- The deadline is cooperative. A synchronous call can block past it; late results
  are discarded and further calls denied, but this is not preemptive cancellation.
  Existing transport/database timeouts remain caller/component responsibilities.
- Model budgets cap logical calls and configured completion tokens, not measured
  live billing or untested custom transport retries. Normal existing LLMClient has
  retries disabled; no new automatic retry policy is enabled.
- A valid quotation may be the wrong fact. Structural/citation support is not
  semantic correctness; the known lexical, context, ambiguity and conflict limits
  remain. General contradiction/authority checking is not implemented.
- No checkpointing, restart recovery, browser actions, public endpoint or integration
  into the existing background queue was added. State is intentionally ephemeral.
- Optional dependency resolution may change unpinned transitives on a future install;
  the versions actually tested are recorded above. The base environment remains usable
  without the extra, as the blocked-import subprocess and missing-dependency tests show.

Generated reports, installation artifacts and local credentials remain ignored.
The existing database services are stopped after validation, retaining the persistent
volume. No production research/history data was migrated or deleted.
`pip check` found no broken requirements; `git diff --check`, new-file whitespace,
Python parsing and local documentation-link checks passed. Existing uncommitted
work remains intact, with no new mandatory requirements or commits.
