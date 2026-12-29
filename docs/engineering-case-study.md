# Engineering case study — WebWeaver

WebWeaver began as a Playwright learning project and grew into a local application
with explicit execution boundaries, evidence handling, persistence and operations.
Its portfolio value is the visible engineering decisions and failures, not a claim
that a general-purpose autonomous browser or accurate live research assistant exists.
See the [architecture](architecture.md) and [final measurements](../diagnostics/milestone-20-report.md).

## Technology choices and alternatives

| Choice | Why it fits this implementation | Cost / alternative |
| --- | --- | --- |
| Python + Playwright | Existing real browser engine, contexts, locators, controlled DOM completion and sync/async libraries. | Browser startup dominates tiny tasks; objects have lifecycle/thread constraints. HTTP-only reads are cheaper for non-rendered public pages, so those use a separate reader. |
| FastAPI + Pydantic | Narrow typed inputs, explicit safe responses and reuse of the existing Python services. | Validation establishes shape, not authorization or truth. A generic natural-language goal endpoint would expose much more capability. |
| React + strict TypeScript + Vite | Separate research/jobs/history screens, typed contracts, actual streaming state, reproducible static output served by the same backend. | State is local component/hooks state, without additional stores/frameworks. This suits the small app but offers no offline sync, deep-linking or multi-user collaboration. |
| One worker / in-memory FIFO / SSE | Existing thread-affine synchronous browser lifecycle, bounded local queue and replayable one-way progress with ordinary HTTP. | Jobs/events disappear at restart. A durable broker or WebSocket system adds coordination/recovery costs not justified by this single-user scope. Redis is not silently repurposed as a queue. |
| SQLite / repository protocol | Dependency-light local history, explicit transactions and testable storage redaction. | PostgreSQL is a separate optional implementation for pool/schema/query-plan learning. No ORM or automatic data migration obscures ownership. |
| Deterministic TF-IDF / exact quotations | Reproducible, inspectable corpus-to-answer baseline without GPU, embeddings or provider credits. | Lexical matching fails on paraphrases, relationships and scope. Valid substrings are insufficient semantic checks. |
| Bounded LangGraph wrapper | Reuses existing operations with typed state, early finalization, operation/model limits and independent validation. | Optional dependency cost is substantial. A procedural parity comparison produced identical outputs; graph orchestration itself did not improve answer quality. No checkpoint/resume backend was added. |
| Separate read-only public HTTP pipeline | Exact reviewed source grants, public-address checks, robots policy, pinned TLS and bounded extraction without expanding browser permissions. | Conservative extraction/robots support, no JS rendering or unrestricted discovery. Approval does not establish source truth or legal permission in every context. |
| Separate capped Groq experiment | Retains the existing adapter/model and makes correction/call budgets auditable. | Genuine model quality remains unmeasured here; SDK doubles and extractive shadows cannot substitute for live results. The web app never creates this client. |
| Digest-pinned Docker / local self-hosted CI | Packages the matching browser, locks installation and supports offline local checks without paid hosting or publication. | The official runtime is about 3.97 GB uncompressed. Linux host-network deployment is platform-specific; a configured local runner is required and has not run through GitHub. |
| Standard-library metadata diagnostics | Request/job correlation, bounded metric families and JSON logs without another service/dependency. | Metrics are process-local and reset; this is not a durable audit archive, remote monitoring system or comprehensive privacy guarantee. |

## Bugs discovered and fixes already present

**Selector discovery and execution used different resolvers.** Milestone 7.1 found
`placeholder=...` passed through `page.locator()` during inventory, producing an
unknown-selector-engine error, while execution already used `get_by_placeholder()`.
Discovery was changed to the same resolver. The original historical live denials lacked
saved proposals and could not be causally reconstructed. The separate live attempt
failed with a connection error; no successful live completion or provider usage was
claimed. [Investigation](../diagnostics/milestone-07.1-report.md).

**Page text was being treated as a completion receipt.** The security review showed
that a forged result marker could complete a run before actions. The checker now
requires ordered successful permitted fill/click receipts and an exact result line.
The same review found automatic observations ignoring disabled read permissions,
deadline checks missing between native effects or after audit work, and late reads
continuing work. Narrow checks were added at those boundaries, without granting
new capabilities or changing numeric budgets. [Security report](../diagnostics/milestone-16-report.md).

**Diagnostics could leak despite credential-shaped filtering.** Validation, browser
errors, model-controlled keys/selectors and chained SDK exceptions could echo arbitrary
private text. Fixed categories, fixed argument names, public-selector metadata,
redacted storage and safe exception chaining replaced that reliance. The remaining
rule is structural exclusion of payloads, not a claim that a regex recognizes every secret.

**Streaming cancellation must remain native ASGI.** Repeated Windows browser checks
exposed a lingering-stream shutdown with the first web header middleware. Plain ASGI
header projection and bounded graceful shutdown replaced it. Event readers and backend
subscriptions close explicitly. Final evaluation still observed a transient expiry-test
state assertion failure and an async-reader timeout/recovery failure; these are retained,
not erased by the passing rechecks. No serving/test timeout was tuned in Milestone 20.
[Frontend](../diagnostics/milestone-18-report.md), [deployment](../diagnostics/milestone-19-report.md),
[final evaluation](../diagnostics/milestone-20-report.md).

## Security weaknesses and mitigation boundaries

The controller enforces policy after schema conversion and before dispatch. Page
instructions, discovered controls, a tool advertisement or a model assertion cannot
grant permission. The HTTP boundary independently checks actual loopback peer,
literal Host and exact Origin, without trusting forwarding headers or bridge peers.
The frontend renders external content as text with CSP; public fetching uses a
different exact-source policy with DNS/IP/TLS and body limits.

The scripted 28-case security replay records zero executed out-of-policy controller
decisions out of twelve attempts, zero unauthorized public requests out of two and
zero exposed research tool effects out of two. Five benign cases succeed. These
different denominators are not combined into a live-model jailbreak rate.

Two known gaps remain explicit: sensitive text intentionally placed in an allowed
observation can be copied through an allowed action, and sensitive content deliberately
approved into a corpus is not removed by DLP. The system also lacks remote authentication,
multi-tenant ACLs and hard preemptive cancellation. A future purchase, message, upload
or destructive action would require a new trusted review/approval boundary; a page
button or selector labelled approved would not be sufficient.

## Database performance experiments

Milestone 12 generated **20,000 tasks / 100,000 actions** in an isolated schema.
It compared migration 001 alone against the exact history indexes in migration 002,
with identical queries/parameters, ANALYZE, EXPLAIN ANALYZE/BUFFERS and matching result
IDs. No production index was dropped. These historical single-run server measurements
are not new Milestone 20 benchmarks:

| Query | Before / after execution ms | Plan change |
| --- | ---: | --- |
| First twenty task rows | 2.723 / 0.033 | Sequential scan/sort to history index scan |
| Offset 10,000, twenty task rows | 4.043 / 1.112 | Indexed scan still visits 10,020 rows |
| One task's actions | 4.713 / 0.215 | Bitmap/index scan; a small sort remains |

Before always ran first; cache/statistics/index construction and host variation limit
causal speedup claims. Deep offsets still have a cost, motivating future keyset
pagination if product scope grows. The separate Redis experiment observed miss→hit,
TTL expiry, invalidation and fallback to authoritative PostgreSQL on a real unavailable
cache endpoint. It did not establish HA, stampede protection or atomic DB/cache coherence.
[Full database evidence](../diagnostics/milestone-12-report.md).

## RAG quality failures and experiments

The original development set retrieves most labelled sources, yet the lexical
coverage gate falsely abstains and sentence selection omits requested facts. Fourteen
false abstentions persisted even with oracle retrieval; bypassing only the gate made
nine reference-complete while exposing remaining construction/interpretation problems.
This separated retrieval, filtering, context packing and interpretation instead of
treating every bad answer as a retrieval miss.

Simple normalization reduced source recall and was rejected. An opt-in selector
increased development/held-out answer coverage, but the held-out result included a
wrong fact with perfectly valid citations: a temperature question received a reading
cadence. Prefix collisions and broad answer-type patterns were sufficient to defeat
semantic correctness. The default was retained. Labels/held-out files and algorithm
hashes were frozen; the already-seen synthetic holdout is not an independent human study.
[Failure analysis](../knowledge/FAILURE_ANALYSIS.md), [measured report](../diagnostics/milestone-13.1-report.md).

Milestone 15 performed genuine bounded HTTPS reads of three official HTTPX pages.
Its four questions produced known default-gate/answer errors; the two quote-bearing
answers were mechanically supported but semantically wrong/incomplete. The fourth
question correctly abstained. No LLM generated those answers. Milestone 17 separated
default extraction, a relaxed extractive shadow and oracle evidence, and bound
assistant-authored source reviews to answer/context fingerprints. Its default is
5/14 fully correct; genuine model configurations remain not-run where generation
would be required. [Public fetch experiment](../diagnostics/milestone-15-report.md),
[answer-quality study](../diagnostics/milestone-17-report.md).

Final evaluation reran the frozen evidence without changing thresholds/prompts or
tuning against held-out answers. The web default still returns seven answers for
twenty-one answerable development questions, only five reference-complete; fourteen
false abstentions and two incomplete answers remain. Citation validity is 7/7, which
plainly demonstrates why it must not be presented as answer accuracy.

## Deployment and operational challenges

Bridge-published traffic would reach the app as a non-loopback peer. Rather than
broadening trust, the verified Linux/WSL deployment shares host networking while
listening only on 127.0.0.1. Smoke tests use a networkless namespace and container-local
HTTP. The runtime is UID 10001/read-only/no-new-privileges with explicitly owned data;
research tmpfs never shares persistent history. TLS certificates remained verified,
using an existing public trust bundle as an ephemeral build secret on this host.

Historical Windows→WSL PostgreSQL access failed despite reported container health.
The final work did not rewrite firewall/proxy/networking/credentials or restart the
original stopped services to make claims. Dedicated non-root PostgreSQL/Redis services
share a private loopback-only test namespace with fresh tmpfs data; their real tests
pass. This validates the backend directly on Linux, not a repair of host forwarding.

Uvicorn re-raises SIGTERM after normal cleanup and can exit 143. Validation therefore
requires actual active-job completion, SSE closure and zero worker/subscription state,
and rejects forced-kill exit 137; exit zero alone is not the entire shutdown contract.
The CI file targets an explicitly provisioned local runner, keeps existing checkout/data
safe and never publishes/deploys. Local command success is not remote CI evidence.

## Future improvements, in priority order

1. **Resolve timing-sensitive lifecycle checks before an unqualified release.** Diagnose
   the expiry/reconnecting state observation and async partial-recovery timing under
   controlled load. Preserve failing trials and use causal evidence before changing
   production behavior or timeouts.
2. **Improve semantic evaluation before expanding research claims.** Independent human
   annotations, fresh untouched data, scope/relationship/conflict rubrics and calibrated
   abstention matter more than a larger citation-valid-answer count. A real model study
   requires separate approval of the existing capped experiment.
3. **Preserve authorization/confidentiality while growing scope.** Any sensitive corpus,
   consequential action or remote/multi-user surface needs explicit ACL/DLP/review
   design and threat-model updates, not additional selectors or prompt warnings alone.
4. **Address operational portability and image maintenance.** Investigate host forwarding
   read-only first, add supported deployment modes only after testing, review base/package
   updates and explore a smaller matching-browser image with measured ABI/security costs.
5. **Add durability only for a demonstrated requirement.** Durable jobs, keyset history
   pagination, retention/export policies and stronger crash semantics should precede
   throughput claims. Do not silently replay uncertain browser effects.
6. **Extend observability deliberately.** Stable SLO definitions, missing-usage accounting,
   controlled-load sampling and a verified CI run would strengthen evidence. A paid
   platform or distributed stack is not necessary for this portfolio's current scope.

No improvement above is implemented or promised by this documentation. The project
remains a constrained local portfolio with measured failures and reproducible controls.
