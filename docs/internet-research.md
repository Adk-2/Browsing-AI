# Internet research — Increment 1

The existing offline demo and browser jobs remain available. Internet research is a
separate opt-in research mode in the same frontend; browser automation permissions
are not widened. No new framework or dependency is required.

## Setup and activation

Configure these variables in the server environment or the ignored `Browsing-AI/.env`:

```dotenv
WEBWEAVER_LIVE_RESEARCH=1
TAVILY_API_KEY=your_tavily_key
GROQ_API_KEY=your_groq_key
GROQ_MODEL=your_configured_groq_model
```

Do not commit `.env`, paste keys into the frontend, or expose this local service
remotely. Configuration is read at application creation; restart after changing it.
The existing Groq model configuration is retained. Availability, quota and actual
generation quality must be established by a live run, not by configuration presence.

From `Browsing-AI`, build and start using the existing environment:

```powershell
cd frontend
npm run build
cd ..
.\.venv\Scripts\python.exe -m api.web
```

Open `http://127.0.0.1:8000/`, choose **Live internet research**, enter a public
question, and explicitly activate live usage. The initial action sends the question
to Tavily. Optionally restrict discovery to up to six public publisher domains;
these filters do not authorize any URL fetch. Review the returned exact URLs, source reliability and applicable website
restrictions. Select one to three sources and approve them to fetch pages and send
bounded public evidence to Groq. Do not submit private or sensitive information.
The public-data acknowledgement and narrow credential-pattern check are not DLP.

## Execution and limits

- One fixed-endpoint Tavily HTTPX request per run: basic depth, ten raw results,
  up to six distinct-host candidates. A deterministic query cleanup removes leading
  presentation verbs and trailing source-count instructions; the full original
  question is retained for synthesis and the actual discovery query is shown.
  automatic parameters/answers/raw content/images disabled, no retries or redirects.
  Provider response size and returned titles/snippets are bounded. Search snippets
  never enter the evidence corpus. [Tavily request contract](https://docs.tavily.com/documentation/api-reference/endpoint/search).
- Source approval accepts server-issued candidate IDs, never arbitrary URLs or
  provider settings. The 15-minute pending run is single use, held in process memory;
  up to 16 pending reviews are retained. Expired records are purged on subsequent
  operations; restarting drops pending runs. A response lost after approval cannot
  safely be retried to repeat paid work.
- At most three source pages, plus their required robots requests. Existing exact
  HTTPS grants, public DNS/IP rejection, pinned verified TLS, robots rules, no cookies,
  denied redirects, pacing, response/decompression/text limits and two-fetch
  concurrency remain in force. No CAPTCHA/login/paywall bypass or browser fallback.
- Successful pages are ingested into the existing temporary KnowledgeStore even if
  other selected pages fail. TF-IDF ranks passages and packing rotates between
  retrieved sources. The live path disables literal coverage and minimum-score
  answerability gates. No relevant retrieved passages means explicit abstention.
- One Groq request, plus at most one corrective request after invalid JSON/schema,
  citation or quotation output. Authentication/network/quota/provider failures never
  trigger a retry. SDK retries remain disabled. Each request has a 20-second timeout
  and 2,600 completion-token ceiling; evidence JSON is bounded to 14,000 characters.
  This path supplies the existing adapter with an OS-trusted verified HTTPX client,
  with no proxy inheritance or redirects; certificate verification is never disabled.
- Groq uses JSON object mode and an explicit output shape to select supporting passage IDs for
  synthesized claims. Application code attaches those fetched passages as exact
  quotations, along with unanswered portions and limitations. This avoids asking
  a model to transcribe evidence or content hashes. Independent parsing checks the
  schema and exact quote membership in every cited passage. Search metadata cannot
  become citation evidence. Each passage shown to the model is capped at the same
  1,000-character quotation limit used in the response.
  Fetched-page failures are attached by application code, not entrusted to the model.
- Response metrics report search attempts/credits when supplied, initial/corrective
  model attempts, known tokens, unknown-usage attempts, fetched-page counts, and
  search/fetch/synthesis/total active latency. Active latency excludes user review.
  Unknown usage is not reported as zero billed cost. No monetary price is invented.
- Results are returned to browser memory; the temporary corpus is cleaned after
  completion. No question, corpus or answer is added to persistent browser history.

The server remains loopback-only with the existing Host/Origin/JSON/body/CSP controls.
Live research shares one active-operation lock across its discovery/answer endpoints.
Existing offline research and browser-job scheduling remain separate. This increment
does not add public deployment, authenticated accounts, persistent research, running
job cancellation, or hard process-level memory/CPU isolation.

## API and implementation

`GET /research/internet/status` returns configuration blockers without secrets.
`POST /research/internet/search` accepts question, `activate_live` and `public_data_only`.
`POST /research/internet/answer` accepts run_id, candidate_ids, `approve_sources` and
`public_data_only`. Consent fields are strict booleans; extra configuration is rejected.
The existing `/research/query` offline/approved-collection contract is unchanged.

| File | Responsibility |
| --- | --- |
| `research/search.py` | Tavily transport, bounded HTTPS candidate discovery, fixed safe provider failures. |
| `research/internet.py` | Schemas/config, review ownership, run consumption, page ingestion, diverse TF-IDF packing, synthesis, independent support validation and metrics. |
| `api/research.py`, `api/web.py`, `api/main.py` | New endpoints, service ownership and existing local JSON boundary. |
| `frontend/src/InternetResearch.tsx` | Explicit activation, review/selection/approval, cited answer, support, source links, status and usage. |
| `frontend/src/App.tsx`, `style.css` | Research-mode switch and styles; existing offline workspace retained. |
| `.env.example`, `.dockerignore`, `Dockerfile` | Configuration example and packaging of the new Python module; no secret copying. |

## Validation and limitations

See [the observed implementation report](../diagnostics/increment-1-report.md) for
commands, actual test outcomes and the genuine frontend acceptance attempt. Offline
provider doubles in `test_internet_research.py` and `test_internet_frontend.py` check
boundaries and integration; they do not constitute a live acceptance result.

Exact quotation support is not semantic entailment, completeness or reliability.
The generator may misinterpret a true quotation, omit an application, miss a conflict,
or cite only one of several available sources. Source diversity is encouraged during
packing, not proof that a requested source count was met. Semantic quality needs
source-based review of actual live output. Unsupported pages and conservative robots
handling can reduce coverage. Timeouts and cleanup remain cooperative.
