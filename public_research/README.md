# Authorized public HTTPS research (Milestone 15)

This package adds a read-only HTTPX path independent of browser automation. Source
identities and exact URLs come from trusted operator configuration, never an LLM.
Existing browser permissions, API endpoints, jobs, database defaults, model and graph
execution budgets remain unchanged. No dependency was added.

## Run

```powershell
python -m public_research.demo --live --output .local/milestone15-live.json
python -m unittest discover -s tests -v
python -m database_learning.run_tests
```

The CLI requires `--live` and permits only its three fixed official HTTPX pages.
It checks robots before page requests, never discovers/follows links, uses no browser
and makes zero LLM calls. The optional LangGraph requirements from Milestone 14 are
needed for its question workflow. Retrieval alone has no LangGraph dependency.
`--ca-file PATH` can explicitly supply a trusted CA bundle; certificate/hostname
verification cannot be disabled. No proxy option, login, credential or custom
authorization header is exposed.

The corpus is a temporary SQLite file by default, isolated per context and removed
on exit. To retain approved research, both arguments must be explicit:

```powershell
python -m public_research.demo --live --persist .local/my-new-public-corpus.sqlite3 --approve-persistence --output .local/my-review.json
```

An existing corpus path is always rejected using exclusive file creation; no data
is migrated, overwritten or deleted. A persistent corpus remains after session exit.
Default temporary cleanup is not secure erasure and does not prevent OS backups,
swap, crash remnants or a caller deliberately retaining in-memory results. Research
text is not sanitized agent history. Reports contain provenance, query/result metadata,
bounded review snippets and safe graph traces, not full documents or raw graph state.
An explicit `--output` writes the requested report; keep generated files in ignored
`.local/`. The CLI has no live-generation option. Any future generation experiment
must be separately authorized/configured with the existing adapter and bounded
model-call budgets; it is not implied by `--live`.

For custom trusted Python configuration:

```python
import asyncio
from public_research.policy import PublicPolicy
from public_research.reader import PublicHTTPReader
from public_research.session import PublicResearchSession

policy = PublicPolicy(
    {"approved-manual": "https://approved.example.com/manual/"},
    restrictions_reviewed=True,
)
reader = PublicHTTPReader(policy)
with PublicResearchSession(reader) as session:
    fetched, outcomes = asyncio.run(session.ingest())
    result = session.workflow().run("Your research question")
```

The placeholder domain must be replaced by an actually authorized public source.
The review flag is an operator assertion that applicable terms/access restrictions
were checked; it is not a legal review, a sensitivity classifier or automatic
permission discovery. A custom user agent must not be used to evade known AI/crawler
restrictions. Do not grant restricted sources merely because a rule targets another
bot name. Session ingestion uses the policy's configured sources, not model output.

## Files and functions

| File | Purpose and functions |
| --- | --- |
| `__init__.py` | Side-effect-free package marker. |
| `models.py` | `HTTPBudgets` validates finite bounded settings. `FetchError`/`FetchResult` carry fixed failures and provenance. `ResearchFailure` is internal control flow; `failure` converts only allowlisted codes into safe public errors. |
| `policy.py` | `valid_https` rejects unsafe/ambiguous URLs; `public_address` excludes non-public and common transition ranges; `PublicPolicy` holds exact approved sources and narrowly derived robots URLs; `origin` unifies default port 443; `resolve_public` performs OS A/AAAA resolution asynchronously. |
| `transport.py` | `PublicTransport` validates each request/destination, selects a vetted numeric IP, preserves Host/TLS SNI, and closes its HTTP transport. |
| `robots.py` | `path_octets` normalizes rule/path octets; `RobotsRules.permits` applies wildcard/terminal/longest rules; `parse_robots` merges matching groups and extracts conservative pacing. |
| `html.py` | `StaticHTML` tracks tags, skipped/hidden/main regions and restriction signals. Its start/end/data callbacks parse without execution; `_append` collects text. `extract_html` produces normalized bounded main text and title. |
| `reader.py` | `finish_close` shields cleanup; `decode_document` restricts character encodings; `PublicHTTPReader.read_batch` owns the bounded client/tasks; `_pace` enforces origin spacing; `_request` streams/checks a response; `_rules` fetches/caches robots per batch; `_read` creates one ordered independent outcome. |
| `session.py` | `CapturedReader.read_batch` records the same reader results used by existing ingestion. `PublicResearchSession.__enter__/__exit__` manages isolated storage; `ingest` reuses KnowledgeIngestor; `workflow` reuses ResearchWorkflow with generation disabled and selection defaults preserved. |
| `demo.py` | Trusted official grants/questions; `manual_review_excerpt` selects operator-specified short source windows for human review only; `demonstrate` ingests/evaluates/projections; `main` enforces explicit network/persistence flags. Review windows do not affect ranking, context selection or answers. |
| `../tests/test_public_research.py` | 35 deterministic policy/parser/HTTP/session/graph tests with public-looking approved names, mocked DNS and mocked lower transport. Production private-address checks remain enabled. |
| `../diagnostics/milestone-15-report.md` | Actual tests, live passes, manual evidence, automatic answer failures, timings and limitations. |

The only existing ingestion code change uses an optional reader-provided
`retrieved_at`, falling back to its original UTC timestamp for the unchanged browser
reader. This preserves actual public-fetch time in the existing document schema.
No repository interface, migration, graph node, browser permission or API changes.

## End-to-end chain and provenance

```mermaid
flowchart TD
    P[Trusted exact source grants] --> R[PublicHTTPReader]
    R --> DNS[Resolve and validate every address]
    DNS --> TLS[Pinned numeric connection with original Host and TLS SNI]
    TLS --> ROB[Robots and origin pacing]
    ROB --> H[Bounded static HTML response]
    H --> X[Untrusted normalized text and provenance]
    X --> I[Existing KnowledgeIngestor]
    I --> S[Isolated KnowledgeStore]
    S --> T[Existing TF-IDF retriever]
    T --> G[Existing ResearchWorkflow]
    G --> V[Existing citation and quotation validation]
```

Each authorized result records stable source ID, exact approved URL, title, aware
UTC retrieval time, SHA-256 of normalized extracted text, HTTP status, elapsed time,
wire/decompressed body counts and robots outcome. Errors retain no document content.
Unapproved input URLs are not echoed at all, preventing credentials/query leakage.
`FetchResult.content_hash` is a text hash, not a hash of raw HTML/TLS bytes.

The captured reader hands these exact results to `KnowledgeIngestor`, which delegates
SQLite work to its existing `asyncio.to_thread` path; no HTTP/Playwright object is
shared with that storage thread. Store grants are derived only from the already
approved source mapping. The existing store calculates the same normalized hash,
deduplicates, retains timestamps/immutable versions and atomically replaces active
chunks. Fetch timestamps are preserved for new versions; unchanged versions retain
their original retrieval time and update the existing last-checked metadata.
`IngestionResult` supplies document ID/version/inserted-updated-unchanged status.

Each new corpus starts independently at document version 1. Version numbers are
corpus versions, not documentation software-release numbers. Same-session refresh
can deduplicate or create a new version; there is no automatic refresh, restart
resumption or existing-corpus reopening API. Citation IDs retain the existing
chunk/version/hash identity and source metadata. In a default temporary session,
those snapshots disappear on exit; reports preserve provenance but do not pretend
the citations remain resolvable in a deleted corpus. Explicitly retained corpora
preserve normal knowledge citation resolution.

## URL, DNS and TLS boundaries

Sources must be exact lower-case ASCII DNS-name HTTPS URLs, with no credentials,
fragment, control/whitespace/backslash, malformed percent escape or unexpected port.
Public IP literals are also rejected; only named approved sources are supported.
Explicit `:443` is accepted, but alternative/empty port spellings are rejected.
Local/internal/onion names, numeric host tricks and malformed labels fail before I/O.
Input matching is exact; the transport recognizes HTTPX's canonical spelling of
those same grants plus each source origin's `/robots.txt`, not arbitrary origin paths.

For every robots/page request, OS A/AAAA resolution runs under a timeout. All returned
addresses (at most 64) must be globally routable and non-special. Private, loopback,
link-local, multicast, reserved, shared-address, IPv4-mapped IPv6 and common NAT64/
6to4/Teredo translation ranges are rejected. One vetted address is selected (IPv4
preferred when present); there is no alternate-address retry. The lower HTTPX request
connects to that numeric IP, while Host and the documented
[`sni_hostname` extension](https://www.python-httpx.org/advanced/extensions/#sni_hostname)
retain the original hostname for TLS verification. A DNS change between validation
and connect therefore cannot substitute a second hostname lookup in the normal
HTTPX/httpcore path. Robots and page requests are independently revalidated.

TLS requires `CERT_REQUIRED` and hostname verification. Connection reuse is disabled
so two authorized names sharing an IP cannot accidentally reuse a TLS connection
verified for a different name. Both client and transport use `trust_env=False`,
no configured proxy and no automatic retries. Cookies/authentication headers are
never replayed. No arbitrary transport, resolver, CA trust or header settings come
from an LLM/client API; injected resolver/transport/context seams are trusted code
configuration used for offline tests.

This is stronger than a DNS preflight followed by an unpinned hostname request, but
not a network firewall or a claim to solve every rebinding/routing problem. OS DNS
can outlive coroutine cancellation; a compromised resolver can choose a different
public address, subject to TLS hostname checks. Global-address classification does
not establish ownership or safe content. Unusual NAT/routing, transparent proxies,
trusted interception certificates, a compromised host/CA, future transport changes
or new IP transition mechanisms remain network-level concerns. Use controlled egress
infrastructure for stronger isolation. Tests prove the application's checks/pinning
with mocks; the live test verifies the chosen installed path, not adversarial network
penetration testing. System TLS trust remains a trusted deployment decision.

## Robots, restrictions and pacing

The public user agent identifies `BrowsingAIResearch/0.1`. One bounded robots request
per origin is made before any page, with a cache scoped to that batch. A successful
UTF-8 text/plain file is parsed conservatively. Matching user-agent groups merge,
the most specific product match wins over `*`, and path rules support `*`, terminal
`$`, percent octets, queries and longest-match specificity; Allow wins equal ties.
Unsupported/malformed/over-limit rules fail closed. This is a small implementation
of the needed REP behavior, not a complete conformance certification. Rules/groups/
pattern/body lengths are bounded. See [RFC 9309](https://www.rfc-editor.org/rfc/rfc9309.html).

404/410 means no robots file and is allowed under the configured site approval.
401/403, rate limiting, server/network errors, invalid content, oversized robots or
redirects fail closed. All redirects, including to another approved page, are rejected
without following Location. This is intentionally stricter than REP redirect
recommendations; it may reject legitimate sites. No sitemap or additional policy link
is followed automatically.

Origins serialize requests under an async lock. Default minimum gap is one second
after the preceding request; Crawl-delay can increase it. Request-rate uses a full
window gap per request, conservatively slower than N/window. Gaps persist across
sequential batches on the same reader. Excessive required delay expires the overall
budget instead of bypassing the rule. A 429 stops queued work for that origin in
the batch; no Retry-After retry, CAPTCHA solving, authentication, cookie acquisition,
paywall workaround or impersonation exists. Other independent origins can continue.

HTTP 401/402/403, noarchive/noindex/nosnippet headers/meta, password forms and common
CAPTCHA/paywall markers are rejected. These markers are incomplete and can also
produce false positives; static parsing cannot discover all paywalls, terms or access
policies. Explicit operator restrictions review is still necessary. Rate coordination
is per reader/process, not global across readers, restarts or distributed clients.
Do not use new reader instances to evade site restrictions or pacing.

## HTTP lifecycle, limits and cleanup

`read_batch` consumes at most the configured batch size plus one item before I/O.
It rejects overlapping batches on one instance using a non-blocking standard-library
lock. Each batch owns one async client/transport, an asyncio semaphore and per-origin
async locks/cache/blocked flags. `asyncio.gather` preserves input ordering. Independent
navigation/HTTP failures become per-source results; an expired batch budget prevents
queued work without discarding already successful operations.

Defaults: three sources (hard maximum eight), concurrency two (1–8), connect/DNS/pool
timeout five seconds, read/write inactivity timeout ten seconds, overall cooperative
deadline thirty seconds. The deadline covers client setup, semaphore/origin queues,
pacing, DNS, response streaming and extraction, with cleanup allowed afterward.
Async I/O waits are cancelled at the deadline; bounded synchronous parsing cannot be
preempted, so its late result is rejected. It is not a hard process CPU deadline.

Requests are GET only. Headers prefer identity encoding; no JS, CSS, images, iframes,
form submissions or subresource requests are made. Non-200 pages, redirects,
unsupported content types and restrictions fail before body extraction. Only
`text/html` pages are supported; robots requires text/plain. Successful body limits
default to 1,000,000 encoded bytes, 1,000,000 decompressed bytes, 128,000 robots bytes
and 100,000 extracted UTF-8 bytes. Content-Length is checked but never trusted as the
only bound. Actual streamed counts enforce both wire and expanded limits.

HTTPX `aiter_raw` supplies 16-KiB chunks. Identity and gzip are supported; gzip uses
bounded `zlib.decompress(..., max_length=remaining+1)`, preventing a compressed chunk
from expanding into an unbounded allocation before checking the cap. Invalid,
truncated, concatenated/trailing gzip and other encodings fail closed. Header/TLS/OS
buffers and lower transport chunk allocations are outside the body accounting.
This is not a total-process memory limit. UTF-8/ASCII/Latin-1/Windows-1252 declarations
are supported; unknown or invalid encodings are rejected rather than guessed.

The HTML parser prefers main/article content, removes script/style/template/navigation/
form/hidden/irrelevant markup, preserves text/code without execution, collapses ordinary
HTML source whitespace and retains block/preformatted boundaries. It bounds nesting
and final text size. It does not render JS/CSS, sanitize content into trusted instructions
or guarantee perfect boilerplate removal. Malicious text remains untrusted research
data; existing context and quotation/citation validators still apply. Their mechanical
success is not semantic answer correctness.

Every response closes in `finally`. Batch cleanup cancels/drains outstanding workers
and closes the client/transport; shielded cleanup also handles repeated cancellation.
The busy lock releases afterward. OS resolver executor work may finish after cancellation,
but it cannot cause a later HTTP request from a cancelled worker. Session exit removes
only its owned temporary directory. No existing corpus/history or database volume is
deleted. No public API endpoint, job behavior or model execution is introduced.

Official API references used: [async clients/streaming](https://www.python-httpx.org/async/),
[custom transports](https://www.python-httpx.org/advanced/transports/),
[environment inheritance](https://www.python-httpx.org/environment_variables/) and
[request extensions](https://www.python-httpx.org/advanced/extensions/).
The implementation was exercised with existing HTTPX 0.29.0/httpcore 1.0.9. No optional
HTTPX2 or new networking framework is used. Existing graph budgets are unchanged.

Read [the measured report](../diagnostics/milestone-15-report.md): live fetching and
integration succeeded, but the default answer layer produced known semantic failures.
The report separates live transport, mocked tests, manual source review and zero
actual LLM generation rather than describing valid citations as correct answers.
