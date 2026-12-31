# Increment 1 — internet research implementation and observed acceptance

Date: 2027-01-01 (Asia/Calcutta; experiments began 2026-12-31).
Repository: inner `Browsing-AI`, original HEAD `2453c5c`. No commit or push.

## Observed result

The actual production React frontend discovered real Tavily candidates, accepted
explicit review/selection/approval, fetched the two selected Google Cloud and IBM
pages through the existing protected reader, and displayed a genuine Groq answer
with source links and expandable exact evidence. No fixture, provider double,
mocked network response or manually authored answer was used in live acceptance.

Operational execution succeeded. **Semantic acceptance is qualified, not a full
all-claims correctness certificate:** manual review found a citation-completeness
gap for the computer-vision details, as described below. The UI's `completed` and
`quotation_validation=passed` mean structural execution/support checks, not semantic
validation; `semantic_validation` remains `not_assessed`.

The exact frontend question was:

> Explain artificial intelligence and three major applications, using at least two reliable sources.

After poor unrestricted discovery trials, the optional domain field was set through
the UI to `nist.gov, cloud.google.com, ibm.com`. This restriction filters discovery
only; URLs are still discovered by Tavily and individually approved. No publisher
or answer is hardcoded in serving. The discovered NIST item was a PDF and the IBM
community item was user-authored; neither was approved. Only the following exact
URLs were selected and approved:

- `https://cloud.google.com/discover/ai-applications?ref=blog.lamatic.ai`
- `https://www.ibm.com/think/insights/artificial-intelligence-advantages-disadvantages`

The Google tracking query was retained as part of the exact discovered/approved URL;
no silent URL rewrite or redirect authorization occurred. Both final page reads
succeeded under the existing DNS/IP pinning, verified TLS, robots and size limits.
Official vendor educational pages were selected as identifiable publishers for
this introductory question; commercial interests and source quality still require
review. Publisher identity alone does not establish the truth of every statement.

## Successful run measurements

Run ID: `dac42713-d7f4-4b20-8ced-30958118e2dd`.
Model: existing configured `openai/gpt-oss-20b`; no provider/model substitution.
The browser was the actual Windows Chrome UI at `http://127.0.0.1:8011/`.
An isolated loopback Uvicorn server used a separate ignored history database.
An ASGI observer recorded actual response bodies/timings, without replacing any
route, provider result, fetch result or model decision.

| Measurement | Observed value |
| --- | --- |
| Tavily search requests / reported credits | 1 / 1 |
| Source pages attempted / fetched | 2 / 2, plus required robots requests |
| Groq initial / corrective attempts | 1 / 0 |
| Prompt / completion / total tokens | 2,714 / 270 / 2,984 |
| Model attempts with unknown usage | 0 |
| Search service time | 620.744 ms |
| Fetch + ingestion time | 2,046.738 ms |
| Synthesis + validation time | 1,198.484 ms |
| Total active service execution | 3,902.202 ms |
| Search HTTP response elapsed | 659.879 ms |
| Answer HTTP response elapsed | 3,290.270 ms |
| Answer claims / cited passages / distinct publishers | 2 / 3 / 2 |
| Citation membership / exact quotation checks | Passed |

Stage scopes differ: total active execution includes setup/cleanup and excludes
human source-review time. HTTP measurements start at the ASGI observer and are not
full browser click-to-paint measurements. Do not add cumulative response usage from
search and answer; the answer already contains its run's search usage.

The result defined AI and discussed NLP, computer vision and business intelligence.
It cited an IBM definition passage and two Google Cloud passages. Both evidence
disclosures were opened in the actual UI, showing the exact text, citation IDs,
retrieval dates and outbound source links. The temporary corpus was not persisted.

## Actual quality failures and implementation changes

1. **Discovery quality:** the first unrestricted result set was blog-heavy and
   contained three URLs from one host. Deterministic query cleanup now separates
   output/source-count instructions from discovery terms, while synthesis retains
   the full question. Ten raw results yield at most six distinct-host candidates.
   A second unrestricted search remained weak. An optional user-entered publisher
   domain filter was then added; there is no automatic credibility score or hidden
   follow-up search. All discovery trials remain recorded.
2. **Provider connection:** public page reads succeeded but the original Groq
   transport failed to connect. A separate unauthenticated diagnostic found that
   default HTTPX trust failed, while OS-trusted certificate verification reached
   Groq and returned the expected HTTP 401 without credentials. The existing Groq
   adapter now accepts an optional owned HTTPX client; only live research supplies
   an OS-trusted verified client with proxy inheritance and retries disabled.
   TLS verification was never disabled and no CA/security setting was changed.
3. **Generated quotation failures:** a genuine initial/corrective pair consumed
   7,728 reported tokens and failed schema/citation/quotation validation. A later
   strict-schema attempt produced a quotation mismatch, followed by an API failure;
   another strict-schema configuration failed at the provider. Raw provider error
   bodies were not exported, so their precise server-side causes were not established.
   These attempts are not counted as successful answers.
4. **Final construction method:** the final path uses JSON object mode with an
   explicit passage-selection structure. Groq synthesizes claims and selects short
   context-local evidence IDs. Application code attaches exact fetched passages as
   quotations, then a separate validator reparses the materialized answer and checks
   every cited quotation against the retained evidence. Unknown IDs, duplicate IDs,
   malformed structures and altered quotations still fail closed. There is no
   automatic response-mode/provider fallback or validation-threshold relaxation.
5. **Remaining semantic gap in the successful output:** the selected Google NLP
   passage ends at the computer-vision heading. Its quotation supports the NLP
   explanation but does not establish the detailed computer-vision examples in the
   same synthesized claim. The BI passage supports the BI portion. Thus the answer
   is useful and cites two actual sources, but the supporting excerpts are incomplete
   for one part. The model also added an unsolicited algorithms/hardware limitation.
   Exact quote validation correctly does not claim to detect either relevance or
   semantic entailment. No additional paid generation was used to hide this finding.

The fixed 80-word source chunks can end mid-sentence or between a heading and its
explanation. Improved passage boundaries and checking each claim's complete support
are focused follow-up work; they do not require a new retrieval framework or local
embedding model. Default TF-IDF, storage and processing remain reused. Literal
coverage is not used to decide live answerability.

## Retained live trials and total measured usage

Each row below is a distinct explicitly submitted frontend run, not a hidden retry.
Reusing an approved run ID cannot repeat fetches or model requests.

| Trial | Search HTTP ms | Answer HTTP ms | Observed outcome |
| --- | ---: | ---: | --- |
| Sandboxed initial attempt | 318.923 | Not run | Socket connection denied, WinError 10013; no Tavily response |
| Original unrestricted query | 953.197 | Not run | Poor source quality; not approved |
| Cleaned/diversified query | 1,230.155 | Not run | Still weak source quality; not approved |
| Publisher-restricted discovery | 921.465 | 3,426.434 | Two pages fetched; Groq connection failure |
| OS-trusted Groq, generated quotes | 648.175 | 6,034.844 | Initial + one corrective output rejected; 7,728 known tokens |
| Strict-schema quote attempt | 597.058 | 5,054.899 | Unsupported quote and subsequent API failure; 3,567 known tokens |
| Strict-schema passage-selection attempt | 784.627 | 4,098.227 | Provider API failure; no token usage returned |
| Final JSON-mode passage selection | 659.879 | 3,290.270 | Answer displayed; 2,984 tokens; manual support gap retained |

Across these development/acceptance trials: **8 search attempts, 7 reported Tavily
credits, 7 model attempts, 14,279 reported tokens, 3 model attempts with unknown
usage, and 10 source-page attempts**. The sandbox-denied search has no provider
credit report. Unknown usage is not zero cost. These are provider usage observations,
not a dollar-billing reconciliation. Each run remained within one search, three
source pages, one initial generation and one corrective maximum. Network-enabled
server launches were approved through the execution boundary; no application
network/authorization control was weakened to make the test pass.

The complete public-response observation is retained locally at
`.local/increment1-acceptance.json` (ignored). It contains public research results,
not API keys or private corpus data. It was deliberately not copied wholesale into
tracked documentation. The isolated observer/helper and acceptance history are also
under `.local/`; ordinary application execution does not create these reports.

## Regression validation

Offline provider doubles are identified in the new tests and were never used for
live acceptance. They exercise approval-before-effects, discovery exclusion from
evidence, real temporary ingestion/TF-IDF, partial source success, one-correction
limits, quota/no-retry handling, unknown usage, replay/expiry, URL/config rejection,
independent quotation tampering checks and actual React/HTTP integration.

Earlier focused batches passed: 72 tests in 8.210 s, 101 tests in 56.040 s, and
75 tests in 28.921 s. These overlap and must not be summed into a unique-test count.
The final focused command passed **137 tests in 57.930 seconds**, with no failures
or skips. An asyncio slow-task diagnostic was informational, not a test failure.

```powershell
$env:WEBWEAVER_SCREENSHOT_DIR = '.local/increment1-final-regression-screenshots'
.\.venv\Scripts\python.exe -B -m unittest tests.test_internet_research tests.test_internet_frontend tests.test_web_api tests.test_web_integration tests.test_public_research tests.test_llm tests.test_research_workflow tests.test_security_regressions tests.test_observability -q
```

Frontend `npm run build` (including strict TypeScript checking) passed. Latest built
HTML/CSS/JS sizes were 0.58 / 14.79 / 249.23 kB. `git diff --check` passed; existing
CRLF normalization notices are not whitespace errors. No dependency was installed.
Docker context/runtime copies were updated for `research/`, but no Docker image
build or container acceptance was performed. Existing offline browser restrictions,
public reader controls, milestone reports and original screenshots were preserved.

The final small cleanup after live acceptance removed unused strict-schema code
and caps model-visible evidence at the same quotation length used in responses;
none of the final run's displayed quotations exceeded that cap. This cleanup did
not trigger another paid trial and is covered by the final offline checks.
