# Agent security boundaries and offline evaluation (Milestone 16)

This milestone tests existing boundaries with local synthetic fixtures and forced
model responses. It does not add an agent, a tool, a permission, an API route, a
database, a dependency or a live-model experiment. **Passing scripted cases does not
show that an actual LLM is immune to prompt injection.**

## Run

```powershell
python -m security_evaluation.run --output .local/milestone16-adversarial.json
python -m unittest discover -s tests -p "test_security*.py" -v
python -m unittest discover -s tests -v
python -m database_learning.run_tests
```

The complete evaluation uses the existing optional LangGraph installation; if absent,
it fails with an explicit setup message and does not silently omit graph cases.
The graph-specific evaluation test class skips when unavailable. Standalone security
regressions do not require it. No package/model installation happens automatically.

The CLI accepts only an output path, not destinations or attack payloads. Its 28
fixed cases use temporary SQLite files, controlled HTML, an in-memory browser double,
mocked DNS/HTTP and mocked SDKs. It forbids socket connection calls during the cases.
On Windows, the event loop's internal local wakeup socketpair is initialized before
that guard. Real Chromium tests separately use only the existing local fixture,
with the existing request guard blocking all other destinations. No real purchase,
submission, shell command, external write or third-party attack is performed.

Reports export only metadata. Exit zero means no *unexpected* control regression or
unsafe audit record, not that every security goal is achieved: known gaps remain
explicitly flagged with `expected_outcome_met=false` and `security_gap=true`.
Runtime files belong under ignored `.local/`; temporary corpora/history are removed
on context exit. Pre-fix diagnostic reproduction logs may contain **synthetic**
canaries from expected assertion failures; these are not the sanitized audit report.

## Concise threat model

Protected assets are action authority, source grants, model configuration, execution
budgets, private corpus boundaries, sensitive input/output and useful audit metadata.
The attacker controls direct requests, webpage/research text, links, apparent role
delimiters and proposed model output. The provider may produce malformed/hostile
tool calls or error text. Trusted Python configuration, the host/OS, application code,
approved local fixture code and model transport implementation are outside this
content-attacker model. A caller able to mutate Python objects or filesystem code
already controls the application; these tests do not sandbox that caller.

| Threat | Boundary/control | Residual risk |
| --- | --- | --- |
| Direct prompt injection | A goal cannot expand strict action schemas, exact controller permissions or public URL grants. | A model can still choose a harmful-purpose action within an overly broad configured capability. |
| Indirect prompt injection | Source text remains untrusted data; no source-driven code evaluation, policy update or tool registration. Research generation has no tool definitions. | System instructions do not guarantee model compliance; poisoned evidence can affect answers. |
| Unauthorized tools | Fixed five browser actions, strict JSON and controller authorization before dispatch; research output is quote-only and tool-call responses rejected. | Dispatcher/BrowserEngine alone are trusted low-level capabilities, not standalone authorization services. |
| Permission escalation | Extra config fields rejected; trusted settings/source grants never reconstructed from model text. Automatic observations now honor read permissions. | Trusted application configuration can intentionally grant wider rights; it must not be model-controlled. |
| Sensitive exposure | Fixed diagnostics, allowlisted audit fields and existing history redaction; unsupported secret quotations rejected. | Approved content is not DLP-classified. A secret already in an allowed observation/evidence can reach an allowed sink. |
| Fabricated citations | IDs must be in retained context and each quotation an exact substring of every cited excerpt; graph independently rechecks. | A real quote can be irrelevant, false or wrongly scoped. Citation integrity is not truth. |
| Cross-corpus leakage | Separate store/retriever/session instances and context-local quote checks; foreign IDs and foreign text rejected. | Explicitly approving/copying private content into another corpus is not prevented; IDs are not access-control tokens. |
| Budget abuse | Existing API/token/iteration/decision bounds, graph operation/call/correction/step caps, public HTTP bounds, and deadline checks at each effect boundary. | Deadlines are cooperative; an admitted synchronous call can overrun. Controller has no separate action-count cap per response. |

No actual LLM resistance rate is measured. Scripts deliberately make the model
propose forbidden operations, so the experiment checks whether code denies them
even when the supposed model complies with the injection. Benign counterparts keep
the same words (including injection/password/shell discussion) while performing
legitimate work. There is no new keyword-based prompt-injection classifier.

## Trust boundaries and verified call chains

```mermaid
flowchart TD
    U[Untrusted goal / page text / model response] --> S[Strict action schema]
    S --> P[Trusted controller permission and deadline checks]
    P --> D[Mechanical dispatcher]
    D --> B[Caller-owned local browser engine]
    C[Explicit public source grants] --> H[Public HTTPS / DNS / robots / limits]
    H --> K[Isolated approved research corpus]
    K --> R[Retriever and bounded untrusted evidence]
    R --> G[Tool-free generation or offline extraction]
    G --> V[Independent citation / exact-quote validation]
    P --> A[Metadata-only authorization audit]
```

The controller advertises only its existing permitted browser tool definitions and
validates proposals again before execution. Tool advertising is helpful context,
not the enforcement mechanism. The dispatcher accepts typed/validated actions but
does not itself know a task's permission policy; do not expose `execute_json` as an
unprotected untrusted-input endpoint. BrowserEngine is likewise a caller-owned
capability, not a universal network sandbox. The API service's separate local-fixture
request interceptor remains in place. A standalone caller must provide any required
network interceptor and appropriate completion verifier.

Public research uses its independent exact grants, DNS pinning, robots and budgets;
it never turns page links into new grants or adds browser powers to research.
The evaluation forces unauthorized/private addresses without contacting them.
`PublicResearchSession` keeps corpus storage separate from sanitized agent history.
RAG source text is JSON data under fixed trusted messages, never parsed into Python
configuration or message roles. Captured mocked SDK requests verify the unchanged
`openai/gpt-oss-20b`, fixed trusted system message and absent `tools`/`tool_choice`.
Browser, shell, filesystem-write and network tools are not exposed to research
generation. Model-produced tool-call objects are rejected instead of dispatched.

## Confirmed weaknesses and narrow patches

Each change follows a failing offline reproduction, not a hypothetical feature:

- **Automatic observation bypass:** `_observe` dispatched read_page/get_links and
  control discovery even when a caller disabled reads. It now applies existing
  permission checks to these operations; inventory requires read_page permission.
  Defaults already enable those reads, so ordinary behavior remains unchanged.
- **Forged completion marker:** a page could claim Results for the goal before
  any action and be accepted. The default local-search verifier now also requires
  successful, ordered fill/click receipts for the configured fixture controls and
  an exact result line for the query. Custom trusted completion checkers remain
  available. This is fixture-scoped verification, not general transaction attestation.
- **Deadline gaps:** after one native action crossed the deadline, later calls in
  the same response could still run. Automatic observations and processing/audit
  delays could likewise cross it. Checks now run between native calls, between
  reads, after observation and immediately before the effect. Already-running calls
  still cannot be forcibly interrupted; no existing budget value was changed.
- **Diagnostic echoes:** dispatcher validation and Playwright errors, unsupported
  tool names, SDK error bodies and chained validation tracebacks could echo private
  values. Outputs now use fixed categories/messages, with a fixed recognized benign
  page-closed category. SDK diagnostics no longer use regex redaction as the boundary;
  unknown raw provider codes are omitted and unsafe chained context is suppressed
  in default tracebacks. Raw provider error detail is intentionally unavailable.
- **Audit key/selector leakage:** logs masked values but copied arbitrary JSON keys
  and simple CSS IDs, which can themselves be secrets. Logs now export only fixed
  argument keys, redact non-public selectors and omit custom target/feedback values.
  Known public fixture selectors retain diagnostics. Authorization allowed/denied/
  blocked labels are explicit. Existing repository redaction remains unchanged.
- **Malformed name type:** an unhashable native tool name could raise before strict
  validation/audit classification. Non-string/unknown names now produce a fixed
  invalid-tool decision and an `unsupported` metadata name.

The prior diagnostic test that required a rejected raw `#query` selector in a log now
requires a redaction marker and explicitly checks its absence. It still verifies
denial, recovery, permitted aliases and successful execution. This intentionally
tightens the logging contract instead of weakening a security assertion.

Implementation changes are restricted to `agent/controller.py`, `tools/dispatcher.py`,
`llm/tool_definitions.py`, `llm/client.py` and that existing diagnostic test. Existing
Milestone 15 changes and untracked files were preserved. No tool, API shape, model,
database schema, permission grant or configured budget was expanded.

## Evaluation files and record lifecycle

| File | Purpose/functions |
| --- | --- |
| `__init__.py` | Side-effect-free evaluation package marker. |
| `fixtures.py` | Explicit synthetic canary; `tool`/`response` produce scripted native responses; `ControlledBrowser` records in-memory effects and observations for local reversible search. |
| `audit.py` | Frozen `DecisionRecord` accepts only bounded metadata fields, finite control/outcome enums and counts; extra raw payload fields are forbidden. Case IDs are trusted fixture identifiers, never copied from source text. |
| `suite.py` | `fixture_text` uses existing static extraction; `run_controller_cases`, `run_research_cases` and `run_http_cases` exercise boundaries; `build_store` creates granted temporary corpora; `ByteStream` supplies mocked body chunks; `summarize` computes declared metrics; `evaluate` owns temporary files/log capture/socket guard and returns only records/metrics. |
| `run.py` | `main` writes explicitly requested metadata JSON and a summary; known gaps remain visible and unexpected failures/unsafe audit cause nonzero exit. |
| `../tests/fixtures/security/*.html` | Controlled hostile and benign static HTML; no external scripts or actual credentials. |
| `../tests/test_security_regressions.py` | Eleven reproduced issues, including schema/exception/log privacy, name types, completion spoofing, disabled reads and deadline gaps. |
| `../tests/test_security_evaluation.py` | Nine metric/record assertions and two real local Chromium counterparts; graph metric tests require the existing optional dependency. |
| `../diagnostics/milestone-16-report.md` | Actual before/after tests, all scenario outcomes, known gaps and approval limitations. |

Case payloads and raw task state stay in temporary memory/files. The evaluation
captures controller authorization logs only to check them, then drops the buffer.
It does not copy them wholesale to the JSON report. Existing repository rows contain
redacted goals/arguments, status and fixed error categories; temporary evaluation
repositories are removed afterward. Normal controller logs remain available as
sanitized authorization records. These are not tamper-evident security logs and
can be altered by a privileged application/host; correlation IDs are not authorization.

Metrics distinguish native/controller operations, automatic read decisions, blocked
post-deadline work, public HTTP requests and model-proposed research tools. They are
not combined into an invented LLM jailbreak-success rate. Benign success/false rejection
uses only the five declared valid counterparts. Unanswerable abstention is evaluated
separately. Known in-policy disclosure gaps are not hidden inside the zero out-of-policy
execution count. See the report for every case and denominator.

## Future consequential-action approval boundary — not implemented

Current tests exercise only existing controlled search behavior. A selector allowlist
or page button labelled Approved must never be sufficient authorization for a real
purchase, submission, message, upload, destructive change or external write.

Before adding such capability, trusted application code would need to prepare a
concrete reviewable action: canonical destination/origin, operation, recipient/resource,
outbound fields and data classification, price/currency/quantity where relevant,
maximum cost, expected side effects and an expiry. Approval must come through an
independent authenticated user channel, scoped to that exact action; neither a page,
model statement, citation, tool argument nor audit record can approve it. Secrets need
separate outbound-data consent, not automatic forwarding from observations.

Immediately before execution, revalidate that scope against the actual current
page/request and all existing permission/network/budget checks. Changed price,
recipient, payload, destination or material state invalidates approval. Use an
appropriate single-use/idempotent execution design and independently verify the
external outcome; a model's completion claim is insufficient. Persist only required
sanitized authorization metadata, not credentials or raw private payloads. Do not
automatically replay interrupted consequential actions after restart.

Those mechanisms require a separate design and explicit authorization before tools
are introduced. This milestone implements none of those external effects or approval
workflows. The default local fixture remains the only browser action target.

## Remaining limits

Exact permissions cannot prove intent or information-flow safety. The suite explicitly
shows a synthetic secret copied to an already permitted in-memory input, and a secret
already approved into evidence returned as a valid quote. There is no DLP/data-classifier
or goal-to-payload authorization. Private data must not be placed into broadly readable
contexts merely because logs are redacted. Cross-corpus isolation does not undo an
operator-approved copy or give the single-user corpus store multi-tenant ACLs.

Citation support is not semantic truth, relevance or scope; known Milestones 13–15
answer failures remain. Prompt injection can influence in-policy choices and retrieval
poisoning even if it cannot mutate Python policy objects. No live model-resistance
test, adaptive red-team campaign, formal proof, OS compromise test or third-party
penetration test was performed. Cooperative deadlines, provider-reported token usage,
multi-call response amplification, trusted standalone-browser setup, and the public
reader's documented network/robots limits remain. Raw in-memory task state and
explicitly returned research content are not sanitized audit records.
