# Milestone 17 — Research answer quality

This package measures source-based answer quality around the existing TF-IDF,
bounded context, `GenerationAdapter` and LangGraph workflow. Offline execution is
the default. **No genuine live-model results have been collected for this milestone.**
The implementation does not create a new RAG stack or an LLM judge.

Use the existing project virtual environment from `Browsing-AI`:

```powershell
.\.venv\Scripts\python.exe -m answer_quality.run --output .local/milestone17-offline.json
.\.venv\Scripts\python.exe -m answer_quality.review .local/milestone17-offline.json --output .local/milestone17-review-packet.json
.\.venv\Scripts\python.exe -m answer_quality.review .local/milestone17-offline.json --judgments answer_quality/reviews/offline-v1.json --output .local/milestone17-reviewed.json
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The optional research dependencies must already be available. Nothing installs or
downloads packages/models. The ordinary regression command leaves real-database
opt-ins disabled; local fixture HTTP/browser tests remain part of that suite.

## Frozen evidence and experimental protocol

`fixtures/sources.json` contains three compact authored summaries reviewed against
the official HTTPX [environment](https://www.python-httpx.org/environment_variables/),
[timeouts](https://www.python-httpx.org/advanced/timeouts/) and
[resource-limit](https://www.python-httpx.org/advanced/resource-limits/) documentation,
plus four explicitly synthetic conflict memos. These are public/non-sensitive,
curated evaluation texts, **not a verbatim website archive or Milestone 15's discarded
temporary corpus**. Summary wording and small-corpus rankings affect the results.
Evaluation never fetches the source URLs, including the synthetic example.org URLs.

The frozen seven documents produce eight default 80/20-word chunks. Every
configuration uses this identical corpus, source metadata, fixed timestamp and chunk
identities. `development.json` has the original four Milestone 15 questions verbatim
and one synthetic conflict question. `heldout.json` has nine distinct questions
covering paraphrases, similar settings, units, example scope, timeout distinctions,
conflicts, absent facts and a disabling configuration. Each question has a reference
answer and exact supporting spans, or an explicitly absent/ambiguous answer.

The prompt/gate hypothesis was fixed from Milestone 15 and development failures
before held-out execution. Held-out answers did not determine a rule, threshold or
prompt revision. The files stay separate; `--split development`, `--split heldout`
and the default `--split all` select evaluation questions, never training material.
Production retrieval and selection import neither references nor these fixtures.

`protocol.json` records the hypothesis, settings and manual rubric. `manifest.json`
hashes all four fixture files; its digest is pinned in `dataset.py`. Changes fail
before a provider client is created. This prevents an accidental private-corpus
substitution, not modification by a privileged host/code owner. A future experiment
must use a reviewed new fixture/protocol version and preserve this frozen benchmark.
The fixture JSON paths disable Git text normalization to preserve the hashed bytes
across platform checkouts.

| Configuration | Retrieval/context | Answer construction |
| --- | --- | --- |
| A | Existing TF-IDF, depth 20; score .15, coverage .8, five chunks/6000 characters | Existing extractive graph |
| B | Identical to A | Existing adapter, improved fixed prompt, strict schema |
| C | Identical to B except explicit coverage .5 | Same adapter/prompt/schema as B |

C is a gate-relaxation hypothesis, not a demonstrated semantic selector improvement.
It changes no score threshold, query vocabulary, retriever, order, context budget or
chunking. The new `relaxed_evidence_gate=True` workflow option defaults to false and
cannot combine with the older Milestone 13.1 `experimental_selector`. That older
selector and its conflict routing remain unchanged. C is not enabled in the agent,
API, jobs, public reader, or any default workflow.

## End-to-end lifecycle

1. `load_dataset` verifies pinned fixture bytes and supporting-span membership.
2. `evaluation_corpus` opens a fresh temporary SQLite `KnowledgeStore` with exact
   source/storage grants and fixed metadata. It never opens the default `.local`
   corpus, history database, private files or a caller-provided corpus.
3. Existing TF-IDF retrieves candidates. `contexts` runs the existing bounded
   `prepare_context` for A/B and the explicit relaxed gate for C. Source recall,
   supporting-span recall, retained support and gate reason are recorded separately.
4. A runs the unchanged graph. Offline B/C also run deterministic gate-abstention
   paths, which need no model. If construction would require generation, the result
   is `not_run_live_required`, with null answer/latency/semantic judgments. There
   are no fabricated model responses in the offline benchmark.
5. Only an explicit live invocation constructs the existing `LLMClient`, pinned to
   Groq `openai/gpt-oss-20b`, with temperature zero, low reasoning effort, 1024
   completion-token cap, eight-second SDK timeout and `max_retries=0`. Environment
   model overrides cannot change this evaluation's model.
6. `EvaluationClient` admits only an exact precomputed public-context payload and
   the fixed system prompt, optionally with the existing fixed correction suffix.
   Reference answers, qrels, review notes and private observations never enter the
   request. Each request attempt is counted **before** entering the SDK.
7. Existing graph nodes retrieve, pack, construct, independently validate and
   finalize. Native tool definitions are absent. Unexpected tool calls, extra
   fields, malformed JSON, foreign citation IDs and unsupported quotations are
   rejected. One fixed corrective attempt can repeat the same context; raw invalid
   output is never included in the correction.
8. Final rows export only validated quotations from approved evidence, their source
   attribution, a context digest, safe status codes, latency and accounting. They
   never export raw provider failures, invalid output, prompts or reasoning. Existing
   graph callback/tracing isolation remains active. The client closes and the
   temporary database directory is removed on normal exit.

The existing per-run graph budgets remain: six work operations, ten-second
cooperative execution deadline, ten graph steps, at most two model calls, at most
one correction and at most 1024 completion tokens per call. Zero-call default
workflows remain zero-call. A synchronous admitted provider call can overrun the
cooperative deadline; its discarded response still counts toward actual usage.

## Prompt and structured output

The fixed system prompt still marks `UNTRUSTED_EVIDENCE_JSON` as data and forbids
following source instructions. It now explicitly distinguishes defaults from
configured examples, similarly named settings, units, timeout scope, unsupported
facts and unresolved same-scope disagreements. Sources do not gain authority from
their title or order. The adapter still prepares evidence quotations rather than
arbitrary prose or exposed reasoning.

The output contract stays `{"abstain": boolean, "quotes": [...]}`. A quote contains
only exact `text` and context-local `citation_ids`. Pydantic forbids extra fields,
limits quotations to five and text to 1000 characters, and requires a strict boolean.
Abstention with nonempty quotes now fails validation instead of silently discarding
the contradictory quotes. Local validation always applies, independently of provider
decoding. Every quoted string must occur in **every** cited retained excerpt.

The evaluation additionally supplies `DraftAnswer.model_json_schema()` as Groq's
strict `json_schema` response format. Official [structured-output documentation](https://console.groq.com/docs/structured-outputs)
lists the retained model as supporting strict mode. This API path is tested with
mocked SDKs; successful real endpoint/schema compatibility is still unmeasured.
`LLMClient.response_format` is optional and absent from existing callers' requests.
There is no fallback to a different model, JSON mode, provider or tool executor.

Schema correctness and exact quotation support establish provenance, **not semantic
correctness, source truth, appropriate scope, relevance or conflict resolution**.

## Explicit live invocation — not performed during implementation

The command below is for the user to invoke only after approving paid generation
and the pinned public fixture. Running the offline command does not authorize it.

```powershell
.\.venv\Scripts\python.exe -m answer_quality.run --live-generation --split development --oracle --max-requests 12 --output .local/milestone17-live-development.json
```

`--live-generation` is the explicit paid-generation switch; no prompt, environment
variable, source claim or default can enable it. Credential loading occurs only when
the client is constructed. Do not paste credentials into questions, fixtures or
reports. The runner accepts no custom input corpus, URL, question or system prompt.

All B/C, correction and optional oracle attempts share **one maximum of 12 provider
requests per invocation**, with a lower `--max-requests` allowed. No SDK retries or
application transport retries occur. Before starting a question's B/C comparison,
the harness reserves both eligible runs' worst-case two-request allowances. This
can leave unused capacity and avoids preferentially finishing B after C can no
longer run. Oracle generation is lower priority and uses only remaining capacity.
Authentication, connection, timeout, quota or other provider failures stop further
provider requests across the entire evaluation; safe deterministic diagnostics can
finish. The CLI writes partial results and exits nonzero on such failures.

Fourteen questions cannot all receive full B/C and oracle treatment within twelve
requests. Missing runs are explicitly `not_run_budget`/`not_run_provider_stopped`,
not abstentions or semantic failures. Per-split counts and common reviewed question
IDs prevent a partial experiment being presented as a complete comparison. There is
no automatic continuation or repeated invocation to exhaust a quota. A separate
held-out live invocation would need its own deliberate user invocation/authorization.

Successful responses report actual provider prompt/completion/total tokens and
client-measured provider latency, including responses later rejected by validation.
Failed attempts report elapsed time and unknown usage; missing SDK usage stays
unknown instead of being represented as measured zero. Graph attempt counts and
actual provider counts are separate. Live monetary cost stays unknown because no
billed rate is assumed; offline cost and usage are zero. No wall-clock estimate is
substituted for token accounting.

## Gate diagnosis and oracle intervention

`oracle_context` uses only labeled supporting chunks from this frozen snapshot,
bypassing retrieval order and lexical gates while retaining character/chunk budgets,
separate source attribution and all quote checks. The reference answer is never
sent. This is an experimental intervention, not a deployable retrieval technique.

Offline diagnostic rows include C's **extractive shadow** and oracle extraction.
They isolate the effect of gate admission and the old sentence scorer; they do not
measure how a live model interprets evidence. `--oracle` adds a separate model-oracle
diagnostic only with live generation and remaining shared capacity. This small
intervention calls the same adapter and independent checker outside LangGraph,
using the existing two-call, one-correction, 1024-token and ten-second limits.
Primary A/B/C runs always use LangGraph.

If supporting spans are absent among candidates, diagnose retrieval failure. If
present in candidates but lost by the gate/packing, diagnose context loss. If oracle
model evidence succeeds while normal model context fails, that supports a selection
diagnosis; failure even with oracle evidence suggests interpretation/output problems.
No such **model** inference is claimed without actual model responses and review.

## Manual measurements and review artifacts

`review_packet` supplies each actual answer, citation attribution, reference and
supporting/cited source text for source-based assessment. Fill `correctness`
(`correct`, `partial`, `incorrect`), `relevance` (`relevant`, `mixed`, `irrelevant`,
`not_applicable`), `faithfulness` (`faithful`, `unfaithful`, `not_applicable`) and a
short note. Apply the packet with `--judgments` to produce a reviewed report.

`reviews/offline-v1.json` records assistant-performed manual source review of the
actual frozen offline answers. It is not an independent human-labelled benchmark
or an LLM judge. Judgments bind to question/configuration/phase/state, exact output,
citation attribution and context digest. The versioned review also binds to the
fixture and prompt digests. Changed answers cannot inherit old judgments.

Metrics use explicit denominators:

- Retrieval recall@20 averages relevant-source recall over questions with support
  labels, including conflict memos. Absent-fact questions have null recall. Supporting
  span recall additionally requires the actual labeled text in a retrieved chunk.
- Context support recall checks those spans after gating, packing and truncation.
- Correctness is source-based manual review; partial answers are separate and count
  as not fully correct. No reference-string matching claims to assess semantics.
- Relevance and semantic faithfulness assess entire quote-bearing answers, not just
  source IDs or literal support. Their denominators exclude abstentions. Citation
  validity independently checks non-abstaining quote-bearing answers.
- False abstentions divide by executed answerable questions. Answers to
  unanswerable/ambiguous questions divide by executed unanswerable cases. Failed or
  missing runs have separate counts. Known deterministic gate paths are distinguished
  from genuine model results, even when their answer can already be reviewed offline.
- Every primary row carries retrieval and full graph latency, actual provider
  accounting and graph attempts. Diagnostic shadow latency measures construction
  only; it cannot be compared with full graph latency as a speedup.

Read [the measured report](../diagnostics/milestone-17-report.md) for per-question
failures and remaining limitations. The opt-in lower gate loses conservative
conflict abstention on held-out evidence; it is not promoted to a default.

## Files and changed interfaces

| File | Responsibility |
| --- | --- |
| `dataset.py` | `fingerprint`, pinned `load_dataset`, isolated `evaluation_corpus` |
| `provider.py` | `live_client`, global `EvaluationClient`, `usage_summary` |
| `run.py` | `contexts`, diagnostic `oracle_context`, span `coverage`, `measurements`, safe `answer_record`, bounded `oracle_generate`, `evaluate`, CLI `main` |
| `review.py` | `review_packet`, bound `apply_reviews`, denominator `ratio`, `summarize`, offline CLI |
| `fixtures/` | Frozen sources, separate question splits, references, protocol and manifest |
| `reviews/offline-v1.json` | Bound manual source judgments; never production or provider input |
| `../knowledge/evidence.py` | Scope-aware fixed instructions and contradictory-abstention rejection |
| `../research_workflow/operations.py` | Explicit context-only relaxed gate, default off |
| `../llm/client.py` | Optional response format; `LLMResponse.usage_reported` distinguishes missing usage |
| `../tests/test_answer_quality.py` | Offline, fixture isolation, gate/oracle, mocked SDK cap/failures/accounting and manual-review regression coverage |

No controller/browser permissions, network grants, corpus schema/defaults, API routes,
job behavior or database services are changed. Milestone 16's in-policy data-flow
and approved-content confidentiality gaps remain: redacted logs are not DLP, and
approved prompt content is visible to a model provider. The fixed public fixture
avoids introducing those private inputs into this experiment. Existing production
corpora and model safety/prompt-injection resistance are not evaluated here.
