# Optional LangGraph research workflow (Milestone 14)

This package organizes the existing synchronous knowledge pipeline into a small
StateGraph. It does not replace AgentController, expose an API, control a browser,
enqueue jobs, change a database or persist/resume raw research state. Original
TF-IDF and evidence-selection defaults remain unchanged. Experimental selection
still requires `experimental_selector=True`.

## Install, run and remove the optional environment

With the repository's virtual environment activated:

```powershell
python -m pip install -r requirements.txt
python -m pip install -r requirements-research.txt
python -m research_workflow.demo --db .local/knowledge-demo.sqlite3 --output .local/milestone14-demo.json
python -m unittest discover -s tests -v
python -m database_learning.run_tests
```

Without `--db`, the demo creates a temporary corpus from the same fourteen approved
synthetic documents and explicit loopback source grants; it performs no web requests.
With `--db`, it requires the existing approved synthetic corpus and never re-ingests
or changes its documents. The store performs its existing schema-marker check and
idempotent initialization; no corpus migration or automatic production-history write
is added. Generated output contains sanitized traces and comparison measurements,
not raw state, queries, source URLs, quotations or SDK responses. Writing a report
requires the explicit `--output` option. Use ignored `.local/` paths.

Base requirements remain unchanged. LangGraph 1.3.6, langchain-core 1.9.7 and
langsmith 0.18.3 were resolved, installed and tested together on CPython 3.12.4,
Pydantic 2.14.4 and the existing environment. The verified graph API is `StateGraph`,
`add_node`, `add_edge`, `add_conditional_edges`, `compile` and `stream`; see the
[official graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) and
[pinned release metadata](https://pypi.org/project/langgraph/1.3.6/). These are explicit
optional pins, not an assertion that this is the only compatible version.

The optional install added 25 distributions without changing any pre-existing
package version. Transitives include checkpoint/prebuilt/SDK support, LangSmith,
HTTP/serialization/compression libraries and WebSocket transport support. No prebuilt
agent, checkpoint backend, WebSocket server, remote SDK service or LangChain model
integration is used. See the report for the resolved package list. This is a
substantial dependency cost for a five-node workflow.

Importing base knowledge, workflow state or the wrapper module does not require
LangGraph. Constructing a graph without it raises an actionable optional-install
error. Its 28 graph execution tests skip without the optional library; three
configuration/missing-dependency tests can still run. The semantic-model skip is
independent. To return to a base-only setup, create a separate virtual environment
from `requirements.txt` plus any desired existing database extras. Do not blindly
uninstall shared transitive packages or remove persistent volumes.

The validation machine required its Windows trusted CA certificates for PyPI;
TLS verification remained enabled. The exported public CA bundle is ignored local
setup output, not a committed certificate/credential or a change to system trust.

## Files and entry points

| File | Responsibility |
| --- | --- |
| `__init__.py` | Side-effect-free package marker. |
| `state.py` | Frozen `ResearchBudgets`, typed `ResearchState` and frozen `TraceEvent`, `CitationReference` and `ResearchResult` schemas. |
| `operations.py` | Reused knowledge operations and five node bodies, bounded routing, fixed error codes, independent answer checks, finalization and a fixed corrective client wrapper. |
| `graph.py` | Lazy optional imports, StateGraph construction, fresh invocation context, disabled tracing, internal stream consumption and sanitized framework-stop handling. |
| `demo.py` | Synthetic corpus setup, mocked existing LLM adapter, six execution examples, sanitized report and identical-input procedural comparison. |
| `../requirements-research.txt` | Optional verified graph/core/tracing API versions; no change to base requirements. |
| `../tests/test_research_workflow.py` | 31 tests of real graph execution, mocked SDKs, budgets, isolation, tracing suppression, procedural parity and missing-dependency behavior. |
| `../diagnostics/milestone-14-report.md` | Actual tests, traces, timing, package versions, limitations and benefit assessment. |

`operations.safe_code` permits only fixed codes. `CorrectiveClient.chat` adds a fixed
system-message correction and delegates to the caller's existing client; it never
echoes invalid output, credentials or internal model reasoning. `checked_answer`
revalidates the answer schema, boolean abstention, quotation bounds, citation IDs
and exact support independently of the existing generation adapter.

`ResearchOperations.__init__` holds trusted dependencies and options, not per-run
data. `initial_state` validates the query and creates a fresh UUID/counters/tuples.
`expired` and `event` read the monotonic clock and construct safe metadata. `execute`
is the common before/after deadline and operation-budget guard for the four work
nodes. `retrieve`, `prepare`, `construct` and `validate` call that guard; `_prepare`
and `_construct` hold their work. Four `after_*` methods return only fixed next-node
names. `finalize` independently checks/sanitizes the terminal answer and projects
only its cited metadata. `framework_failure` performs fail-closed administrative
finalization when the framework could not run its final node.

`ResearchWorkflow.__init__` compiles the fixed graph without a checkpointer/store.
`run` accepts only a query, initializes state and isolates inherited configuration;
`_run_isolated` disables tracing, consumes the private value stream and returns only
the final result. Caller-supplied arbitrary RunnableConfig, callbacks, state, thread
IDs, checkpoint IDs, resume commands and dynamic node names are not accepted.

Demo helpers: `mocked_generation` owns/closes an existing `LLMClient` backed by a
mock SDK; `procedural` calls the original pipeline; `sanitized_result` omits content;
`compare` alternates timing order; `demonstrate` exercises all paths; `main` bounds
CLI setup and temporary-file lifetime. None fetches external content or instantiates
a live Groq SDK client.

## State and output fields

State is ephemeral and sequentially updated with new values; there is no message
reducer, shared per-run list, persisted checkpoint or durable task queue.

| State field | Meaning/lifetime |
| --- | --- |
| `run_id` | Fresh ephemeral UUID for this invocation, unrelated to persisted agent task/job IDs. |
| `query` | Validated question, at most 1000 characters; private in-memory state, excluded from trace. |
| `started_at` | Monotonic start for deadlines; never a wall-clock scheduling/resume instruction. |
| `hits` | Ordered tuple of existing `SearchHit` models, capped by candidate depth. |
| `context` | Existing bounded `EvidenceContext` or None; research remains untrusted data. |
| `selected_answer` | Cached experimental pipeline answer, only when explicitly enabled. Its combined helper prepares context and selects quotes together; the construct node adopts this result rather than duplicating that logic. |
| `candidate` | Existing `PreparedAnswer` awaiting independent validation, or None. Invalid raw model responses are never stored here. |
| `conflict` | `not_assessed` by default; experimental mode reports `none_detected` or `possible`, never proof of agreement/truth. |
| `operations` | Number of admitted work-node operations; excludes administrative finalization. |
| `attempts` | Generation construction attempts reserved before calling the adapter; 0 offline, at most 2. |
| `model_calls` | Reserved logical adapter calls; bounded independently, at most 2. Existing LLMClient disables SDK retries by default. |
| `corrections` | Corrective attempts consumed; at most 1. |
| `validation` | `not_run`, `passed` or `failed` for the independent validation stage. |
| `validation_code` | Fixed validation outcome used for routing/trace. |
| `error_code` | Fixed terminal error/budget code or None; no exception details. |
| `trace` | New tuple of content-free `TraceEvent` records after each node/stop. |
| `result` | Final frozen `ResearchResult`, otherwise None. |

`ResearchResult` contains run ID, completed/abstained/failed status, safe code,
validated `PreparedAnswer`, cited `CitationReference` metadata, conflict status,
structural-validation status, semantic-validation status (always `not_assessed`),
operation/model/correction counts, elapsed milliseconds and trace. Answer quotations
and reference titles/URLs are intentionally research output for the caller; **they
are excluded from the sanitized demo report/trace**. Do not treat the full result
as a safe agent-history log. Citation metadata includes ID, source ID/URL/title,
version, retrieval time and chunk position, projected only from retained evidence.

`TraceEvent` contains sequential event ID, UTC timestamp, node name, fixed outcome
and code, counts and elapsed milliseconds. It contains no question, source/body,
arguments, credentials, candidate output, system prompt or model reasoning.

## Nodes and conditional edges

```mermaid
flowchart TD
    S([START]) --> R[retrieve]
    R -->|ok| C[prepare_context]
    R -->|failure or budget| F[finalize]
    C -->|sufficient evidence| A[construct_answer]
    C -->|insufficient, rejected or conflicted generation| F
    A -->|candidate| V[validate_output]
    A -->|budget or failure| F
    V -->|valid answer or valid abstention| F
    V -->|invalid generated output and one retry available| A
    V -->|invalid without retry allowance| F
    F --> E([END])
```

1. **retrieve:** calls the existing retriever once with configured depth. A read
   error becomes `retrieval_error`; no browser or ingestion runs.
2. **prepare_context:** default calls the original `prepare_context` with its same
   0.15 evidence score and 80% word-coverage defaults, final chunk/character bounds.
   Experimental mode explicitly reuses `EvidencePipeline.prepare`, preserving its
   limits and known failure behavior. Insufficient context or an experimental
   abstention routes directly to finalization, with zero model calls.
3. **construct_answer:** offline calls original `extractive_answer` or adopts the
   cached experimental result. Generation requires both `generation_enabled=True`
   and a caller-supplied `GenerationAdapter`, and checks call/token/correction
   allowance before invoking it. Default generation is disabled, even if credentials
   already exist in the environment. Experimental conflict plus enabled generation
   abstains before a model call, rather than asking a model to choose authority.
4. **validate_output:** separately revalidates schema and exact support using
   existing `validate_quotes`. Empty abstention with a recognized invalid-output
   code from GenerationAdapter is a validation failure eligible for correction;
   a legitimate model abstention is terminal. Unknown IDs, duplicates, invented text,
   malformed schema or quotations accompanying an abstention fail validation.
5. **finalize:** independently checks again, strips unknown reasons, returns only
   cited references and emits the terminal trace. Failed runs contain an empty
   abstaining answer and no references. Insufficient evidence/valid abstention has
   status `abstained`; operational/invalid-output failures have status `failed`.
   Supported quotations have status `completed`, which means structural/support
   checks passed, **not that semantic correctness was established**.

The only loop is validation back to construction: enabled generation, invalid
output, fewer than two attempts, remaining correction/call/operation/time budgets.
The one corrective call reuses the same bounded evidence and original adapter
validation, adding only fixed corrective instructions to the system message. No
untrusted invalid answer is copied into its prompt. A second invalid answer ends
with `invalid_output_exhausted`. Transport/client errors end immediately without
this correction, because they are not invalid-output repair cases.

## Independent budgets and stop paths

| Budget/default | Enforcement |
| --- | --- |
| Candidate depth 20 | Integer 1–20; passed to original retriever. |
| Context 5 chunks, 6000 characters | Integers 1–20 / 256–64000; original serializer includes query and metadata overhead. |
| Six work operations | Integer 1–12; checked before retrieval/context/construction/validation, including retried construction/validation. Normal path consumes 4; one-correction path consumes 6. Finalization always remains available. |
| Ten execution seconds | Positive finite value at most 120; checked before and after work and at finalization. Late output is discarded and no later work/model call is admitted. |
| Graph step limit 10 | Integer 1–20 passed as LangGraph `recursion_limit`, independently of work/call counters. |
| Zero model calls | Integer 0–2; generation requires explicit opt-in and a positive allowance. |
| One correction | Integer 0–1, plus a hard two-attempt condition; can disable corrections. |
| 1024 completion tokens per call | Integer 1–1024; existing client's configured `max_completion_tokens` must be positive and within the cap. The workflow does not silently enlarge or change it. At most two configured completions, hence at most 2048 configured completion tokens. |

The execution deadline is **cooperative**, not a hard preemptive timeout: an already
blocking synchronous database/client call can finish after the deadline, at which
point its output is rejected. No unsafe thread termination/background action is
introduced. Owners must configure appropriate transport/database timeouts; this
wrapper does not change existing SDK/browser execution budgets. Model allowance
counts logical client calls; no new SDK or LangGraph automatic retry policy is used.
Real token usage/pricing and transport-timeout behavior were not live-tested.

Operation/call/token/deadline limits fail closed with a fixed budget code. Framework
`GraphRecursionError` becomes `graph_step_limit`; an unexpected framework failure
becomes `workflow_error`. The wrapper records `framework_stop` and runs administrative
finalization outside the stopped graph. That trace is explicitly distinguishable
from a normal final graph node. Invalid public query/configuration or missing optional
dependencies raise a static ValueError/RuntimeError before execution.

## Privacy, isolation and resource lifecycle

Graph compilation specifies no checkpointer or store; no thread/checkpoint IDs,
resume commands, file checkpointers or persistence APIs are used. Raw state remains
inside the internal `stream(..., stream_mode='values')` loop and is dropped after
result projection. This is not the existing jobs/SSE stream and exposes no new endpoint.

Each `run` allocates fresh state and trace; dependencies/index cache may be reused,
but counters/candidates/results are never kept on the workflow instance. Existing
retriever locking and per-operation SQLite connections remain unchanged. No new
application worker or agent is created. LangGraph may schedule synchronous nodes
on its internal executor threads; the package passes no Playwright objects to them.
The existing browser/agent thread lifecycles remain entirely outside this workflow.
Caller-owned model clients remain caller-owned; the demo closes its mocked client's
transport in `finally`. The graph creates no model client by itself.

External tracing is explicitly disabled using the documented
[`tracing_context(enabled=False)`](https://docs.langchain.com/langsmith/trace-with-langchain#trace-selectively),
with no parent/tag/metadata inheritance. A fresh `set_config_context` prevents an
enclosing Runnable's callbacks from receiving raw intermediate state; an empty
per-call callback list alone was insufficient and was caught by a real test.
Context restoration preserves the caller's settings instead of mutating environment
variables globally. Tests enable tracing environment flags, forbid socket/client
creation, and verify zero external tracing attempts. Another test wraps the workflow
in a callback-enabled parent and confirms that only the parent itself is observed.
The workflow cannot prevent a caller from explicitly logging its own inputs/final
research result outside this boundary; it exposes no raw-state stream or callback option.

Retrieved content remains `UNTRUSTED_EVIDENCE_JSON`; no content-driven tool, command,
route, authority decision or system instruction is enabled. Default conflict status
is `not_assessed`: preserving original selection does not silently enable the
experimental detector. Opt-in extractive conflict output retains scoped quotes and
`possible_conflict_unresolved`; this limited heuristic is not a general contradiction
detector. The known Milestone 13/13.1 semantic errors remain possible.

## Functional benefit and evidence

The CLI compares complete answers against the original procedural path on the same
25 development questions, corpus, candidate/context budgets and warmed retriever,
five repetitions with alternating order. Compilation/setup is excluded from per-run
timings. It measures the full synchronous call including validation/trace/UUID cost,
not just retrieval. The report gives actual timings, mismatches and all six sanitized
execution traces. The graph's invalid-output recovery is a scripted SDK experiment,
not proof of better real model behavior. There is no human semantic evaluation here.

For this small deterministic workflow, LangGraph primarily makes typed transitions,
bounded retry and per-node observability explicit. Equivalent policies could be
written procedurally; the framework adds dependencies and overhead, not improved
retrieval or semantic accuracy. See
[the measured report](../diagnostics/milestone-14-report.md) for actual results and
remaining limitations.
