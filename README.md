# Browsing AI — Milestones 03–05: Browser Engine and Structured Tools

The project keeps one visible Google Chrome instance open for an interactive browsing session. It reuses one isolated browser context and page to visit multiple websites, reports navigation details, and supports page interactions and link extraction. Its structured tool layer validates JSON instructions with Pydantic v2 before routing them to the browser engine. There is no real LLM, database, or web framework.

## Files and components

- `main.py` contains the interactive `main()` function. It starts Playwright, launches Chrome once, creates one isolated browser context and page, and repeatedly asks for URLs until the user enters `quit`, `exit`, or `q`. It closes the context and browser in `finally` blocks, including when interrupted with Ctrl+C.
- `browser/` is the browser engine package.
  - `browser/__init__.py` exports `BrowserEngine` so callers can import it with `from browser import BrowserEngine`.
  - `browser/engine.py` defines `BrowserEngine`, which receives an existing Playwright `Page` and does not own its lifecycle. `navigate(url)` uses a 10-second timeout and returns `final_url`, `title`, `status_code`, and `timed_out`. `read_page()` returns visible body text.
  - `click(selector)` clicks the first matching element and `fill(selector, text)` fills the first matching input or editable element. Both accept CSS selectors and Playwright selector syntax, including semantic selectors such as `role=button[name="Search"]` and `placeholder=Search the local demo`. Each action has a 5-second timeout and returns `True` on success or `False` on timeout. Invalid selectors and other Playwright errors are raised to the caller.
  - Internally, `_locator(selector)` routes `placeholder=...` through Playwright's `get_by_placeholder()` method and passes CSS and role selectors to `page.locator()`.
  - `get_links()` takes no arguments and returns a list of dictionaries, each with a link's trimmed visible `text` and absolute `url`. It skips anchors without an `href` and resolves relative hrefs against the current page URL. Playwright errors during link reads (for example, a closed page or a locator timeout) are allowed to propagate.
- `browser.py` remains the Milestone 02 single-URL script and preserves its existing behavior. `visit_website(url)` starts Playwright, launches Chrome and creates a context/page for that one visit, then returns title, final URL, status code, and visible body text. Its `main()` asks for one URL and prints the returned dictionary. Use `main.py` for the reusable Milestone 03 session.
- `demo.py` runs the local Milestone 04 interaction example in headless Chrome and a fresh browser context. It fills the fixture's search field with a placeholder locator, clicks its button with a semantic role locator, verifies and reads the JavaScript-generated result, then prints extracted links.
- `tools/` defines the Milestone 05 instruction format and safe action routing.
  - `tools/__init__.py` exposes the action models, `validate_instruction`, `ExecutionResult`, and `ToolDispatcher` as the package API.
  - `tools/schemas.py` depends on Pydantic v2. `_ActionModel` is the shared Pydantic base configured to reject extra fields and disable type coercion. The individual models define the accepted input JSON: `NavigateAction` has `action="navigate"` and `url: str`; `ClickAction` has `action="click"` and `selector: str`; `FillAction` has `action="fill"`, `selector: str`, and `text: str`; `ReadPageAction` accepts only `action="read_page"`; `GetLinksAction` accepts only `action="get_links"`. Their `action` fields are `Literal` discriminators. `ToolAction` is an `Annotated` union selecting one model by the `action` JSON field. `validate_instruction(instruction_json: str) -> ToolAction` takes a JSON string and returns the matching action model, or raises Pydantic's `ValidationError` for malformed JSON, unknown actions, missing or wrongly typed fields, or unexpected fields.
  - `tools/dispatcher.py` depends on Pydantic v2, Playwright, `BrowserEngine`, and the schemas above. `ExecutionResult` is the output model with `action`, `success`, `data`, `error`, and `error_type` fields. `ToolDispatcher.__init__(browser)` stores an existing `BrowserEngine` without taking ownership of its page or lifecycle. `execute_json(instruction_json: str) -> ExecutionResult` validates first, returns an `invalid_instruction` result if validation fails, and dispatches only after successful validation. `dispatch(action: ToolAction) -> ExecutionResult` explicitly checks each model and calls `navigate(url)`, `click(selector)`, `fill(selector, text)`, `read_page()`, or `get_links()` accordingly. It returns browser data on success, reports engine timeouts as `browser_timeout`, and translates Playwright `Error` exceptions into `browser_error` results; other programming errors are not hidden.
- `tests/test_dispatcher.py` verifies all five valid instruction models, invalid JSON, unknown actions, missing/incorrect/unexpected fields, explicit routing, timeout/error results, and that invalid input never invokes a browser method. Dispatcher tests use mock browser objects and do not open a browser.
- `tests/fixtures/interaction_demo.html` is a local-only page with a search input, button, result region, and two relative links. `tests/test_engine.py` tests CSS selectors, semantic and placeholder selectors, resulting page state, link extraction, timeouts, and invalid selectors. Every browser test uses a fresh context.
- `BrowserEngine.__init__(page)` stores the caller-provided page; it does not start or own the browser lifecycle. `BrowserEngine._navigation_info(...)` builds the common navigation-result dictionary used for both completed and timed-out navigations.
- `requirements.txt` declares Playwright and Pydantic v2. `sync_playwright`, `Page`, and Playwright's timeout exception are imported from Playwright; validation models and JSON parsing use Pydantic.
- `.gitignore` excludes the virtual environment, `.env`, and Python cache files from Git.

## Run on Windows PowerShell

Open PowerShell in this project directory, then run:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

Google Chrome must be installed locally. Playwright launches it with `channel="chrome"`; a separate Playwright Chromium download is not required.

## Execution flow

1. `main.py` enters the synchronous Playwright context and launches Chrome once.
2. It creates a fresh browser context (isolating the session from the user's regular Chrome data), opens one page, and gives that page to `BrowserEngine`.
3. For each URL entered, `BrowserEngine.navigate()` navigates the existing page and returns the structured navigation details. If it times out after 10 seconds, the engine reports `timed_out: True` and `main()` prompts for another URL.
4. After successful navigation, `main()` calls `BrowserEngine.read_page()` to print visible body text.
5. Entering `quit`, `exit`, or `q` ends the loop. The context and browser are closed, and Playwright is stopped. Ctrl+C also closes resources before exiting.

## Run the local structured-tool demo and tests

From the project directory in PowerShell:

```powershell
python -m pip install -r requirements.txt
python demo.py
python -m unittest discover -s tests -v
```

The demo creates an existing `BrowserEngine` and supplies it to `ToolDispatcher`, then runs hardcoded JSON examples for `navigate`, `fill`, `click`, `read_page`, and `get_links`. The local fixture is the only destination; no real LLM is connected and no external forms are submitted. For example, `{"action":"fill","selector":"#search-input","text":"query"}` is accepted, while unknown actions, missing fields, wrong types, malformed JSON, and extra fields fail validation before any browser method is called. A click/fill timeout returns `success: false` with `error_type: "browser_timeout"`; other Playwright errors return `error_type: "browser_error"`.

The existing engine behavior remains intact: `click(selector)` and `fill(selector, text)` resolve a locator, wait for the requested action, and return `True` when it completes; a 5-second action timeout returns `False`. `_locator(selector)` returns a `Locator` for placeholder syntax using `get_by_placeholder()` or for other accepted selectors using `page.locator()`. `get_links()` queries `a[href]` elements, reads each visible text and href, and resolves relative hrefs against the current page URL.

## Milestone 06 — Groq LLM integration and native tool calling

Milestone 06 adds one model request and native tool-call conversion. It does not add a continuous agent loop, LangChain, LangGraph, or arbitrary model-generated code execution.

### New files and components

- `.env.example` documents the two required environment variables:
  - `GROQ_API_KEY` is the Groq API key.
  - `GROQ_MODEL` is the model name, for example `openai/gpt-oss-20b`.
  Copy it to `.env` locally. `.gitignore` ignores `.env` and other `.env.*` files, while allowing `.env.example`, so placeholders can be committed without a real key.
- `llm/__init__.py` exports the Milestone 06 public API: `LLMClient`, `LLMResponse`, `LLMConfigurationError`, `LLMRequestError`, `BROWSER_TOOL_DEFINITIONS`, `MalformedToolCallError`, and `tool_call_to_action`.
- `llm/client.py` contains only model communication and response metadata.
  - `LLMConfigurationError` is a `ValueError` raised when `GROQ_MODEL` or `GROQ_API_KEY` is missing.
  - `LLMRequestError` has an `error_type` and safe message. Its categories are `authentication_failure`, `rate_limit`, `request_timeout`, `connection_failure`, and `api_failure`.
  - `LLMResponse` is a frozen dataclass with `content`, `tool_calls`, `usage`, and `latency_ms`. `content` is the optional text response. `tool_calls` is a tuple of raw Groq tool-call objects. `usage` contains `prompt_tokens`, `completion_tokens`, and `total_tokens`. `latency_ms` is measured with `time.perf_counter()`.
  - `LLMClient.__init__(api_key=None, model=None, timeout_seconds=30.0, groq_client=None)` loads `.env`, resolves `GROQ_API_KEY` and `GROQ_MODEL`, and creates `Groq(api_key=..., timeout=..., max_retries=0)`. `groq_client` is an optional injected client for tests. `max_retries=0` disables automatic SDK retries initially.
  - `LLMClient.chat(system_message, user_message, tools=None)` takes two strings and an optional list of native tool schemas. It sends one system message and one user message to Groq, extracts raw tool calls from the first choice, records token usage and latency, and returns `LLMResponse`. The live demo passes `BROWSER_TOOL_DEFINITIONS` and requests `tool_choice="required"`.
- `llm/tool_definitions.py` defines native Groq schemas and converts model output.
  - `_native_tool(name, model, description)` takes a tool name, Pydantic action model, and description. It copies the Pydantic JSON schema, removes the `action` property because the function name supplies it, and returns one Groq `{"type":"function","function":...}` definition.
  - `BROWSER_TOOL_DEFINITIONS` contains native definitions for `navigate`, `click`, `fill`, `read_page`, and `get_links`. These definitions reuse `NavigateAction`, `ClickAction`, `FillAction`, `ReadPageAction`, and `GetLinksAction`.
  - `SUPPORTED_TOOL_NAMES` is the explicit set of names accepted by conversion.
  - `MalformedToolCallError` is raised for missing fields, unsupported names, malformed JSON, mismatched action names, or arguments that fail Pydantic validation.
  - `tool_call_to_action(tool_call)` takes either a Groq SDK tool-call object or a dictionary. It reads `function.name` and `function.arguments`, inserts the function name as the Pydantic `action`, and calls `validate_instruction(...)`. It returns one existing `ToolAction` object. No Python code is executed.
- `live_llm_demo.py` is the separate optional live API demonstration. It imports `LLMClient`, uses the local fixture, and makes at most one model request.
  - `ALLOWED_FILL` is the exact permitted `FillAction`: `selector="#search-input"` and `text="Milestone 06"`.
  - `run_llm_fill(llm_client, dispatcher)` takes a communication client and existing `ToolDispatcher`. It asks the model for exactly one fill tool call, converts it, rejects any action that does not equal `ALLOWED_FILL`, and then calls `dispatcher.dispatch(action)`. It returns `(LLMResponse, ExecutionResult)`.
  - `main()` creates `LLMClient`, opens the local fixture in headless Chrome, calls `run_llm_fill`, prints usage and latency, and verifies `#search-input` contains `Milestone 06` with Playwright's `expect`.
- `tests/test_llm.py` uses mocked Groq responses and a mock Groq client. It verifies system/user messages, native tool schemas, usage/latency extraction, retry disabling, authentication/rate-limit/timeout categories, Pydantic conversion, malformed calls, allowlist rejection, dispatcher routing, and an actual local-page state check. The browser-state test uses a mocked model response, not a live API call.

### How a model response becomes a browser operation

1. `LLMClient.chat(...)` sends the system prompt, user prompt, and `BROWSER_TOOL_DEFINITIONS` to Groq.
2. Groq returns a native function tool call. `LLMClient` extracts the raw call and records usage and latency in `LLMResponse`.
3. `tool_call_to_action(...)` reads the function name and JSON arguments, inserts the name as `action`, and validates the complete JSON with the existing Pydantic `validate_instruction(...)`.
4. `run_llm_fill(...)` compares the resulting `FillAction` with the exact `ALLOWED_FILL`. Any other selector, text, action, or extra tool call is rejected before dispatch.
5. The permitted action is sent to `ToolDispatcher.dispatch(...)`, which routes it through the existing `BrowserEngine.fill(...)`.
6. The live demo verifies the browser state by checking the input's value. It never calls `eval`, `exec`, or any arbitrary model-generated code.

### Run the optional live demonstration

Copy `.env.example` to `.env`, set a real key and model, then run:

```powershell
python live_llm_demo.py
```

This command makes one real Groq API request. The offline unit suite does not make any real API calls.

### Run all offline tests

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The tests use mocked LLM responses and existing local fixtures. They do not require a Groq key or external website access.

## Milestone 07 — Autonomous agent loop

`agent/state.py` defines `AgentState`, a Pydantic model for the goal,
observations, action history, errors, conversation history, task status,
API call count, token usage, and API latency. `agent/controller.py` defines
`AgentController`, which runs a bounded observe-decide-validate-execute loop.

The execution flow is:

1. Observe the local page by reading visible text and links. Page text is
   labeled as untrusted data in the conversation.
2. Send the goal and observations to Groq with the existing native browser
   tools. The client sends the complete conversation, including assistant
   tool calls and tool result messages.
3. Convert each model tool call to an existing Pydantic action and verify it
   against the local-page allowlist.
4. Execute tool calls sequentially through `ToolDispatcher`.
5. Add each structured result to conversation history with the exact
   `tool_call_id`. Invalid calls, denied operations, and browser failures
   become structured tool feedback for the next model request.
6. Observe the browser again and independently verify completion from page
   state. A model's `TASK_COMPLETE` text alone cannot complete the task.

The controller defaults to 10 iterations and also supports configurable
`max_api_calls`, `max_tokens`, `deadline_seconds`, and `max_retries`.
Repeated identical failing actions stop the loop. Only the controlled local
fixture URL, permitted selectors, and read/link operations are accepted.

Run the offline agent tests:

```powershell
python -m unittest tests.test_agent -v
```

The optional live demonstration uses the environment configuration and makes
real Groq calls:

```powershell
python agent_live_demo.py
```

## Milestone 08 — Persistent SQLite memory

Agent runs now persist sanitized task and action history to agent.db. Configure AGENT_DB_PATH or inject a MemoryRepository. See [memory/README.md](memory/README.md) for every new file, schema, queries, transaction boundaries, privacy choices, failure behavior, offline demo, and actual test results.

## Milestone 09 — Asynchronous browser research

`browser/async_reader.py` adds an independent asyncio/async Playwright batch reader
with an explicit exact-URL policy, configurable concurrency (default three),
ordered structured results, timeouts and cancellation-safe resource cleanup.
Run `python async_research_demo.py` for a measured sequential/concurrent comparison
using only delayed local HTTP fixtures. See [the complete async reader guide](browser/ASYNC_READER.md)
for every file, function, coroutine, await, semaphore and lifecycle, and
[the validation report](diagnostics/milestone-09-report.md) for actual results.

## Milestone 10 — Local FastAPI backend

Run `python -m api` to start the backend on `127.0.0.1:8000`, using scripted offline
model responses by default. It provides health, task execution, paginated task
history, task details and action history through five endpoints. One autonomous
task runs at a time per process, with all synchronous Playwright work kept in one
request worker thread. Run `python api_demo.py` for a temporary local HTTP demo.
See [the API guide](api/README.md) for every file, route, schema, dependency and
request lifecycle, and [the Milestone 10 report](diagnostics/milestone-10-report.md)
for actual validation and remaining limitations.

## Milestone 11 — Background jobs and real-time progress

`POST /jobs` returns 202 and enqueues a bounded, in-memory request for one dedicated
worker. Job status, queued-only cancellation and SSE progress are available under
`/jobs/{job_id}`. Existing task routes and SQLite history remain available. Jobs
are ephemeral and never resume automatically after restart. Run `python jobs_demo.py`
for actual local HTTP streaming, heartbeat, disconnect and reconnect checks without
live model calls. See [the background job guide](api/JOBS.md) for every new file,
thread, queue, generator, state transition and request lifecycle, and
[the Milestone 11 report](diagnostics/milestone-11-report.md) for measured validation.

## Milestone 12 — Advanced database engineering

SQLite stays the default. A shared repository contract and optional Psycopg 3
PostgreSQL adapter add bounded pooling, transactional versioned initialization and
history indexes. Existing SQLite data is never migrated. `compose.databases.yml`
starts databases on loopback-only ports with a persistent PostgreSQL volume.
Redis remains a separate synthetic cache-aside experiment. See
[the database engineering guide](memory/ADVANCED_DATABASES.md) for every file,
connection, SQL query, transaction, index, pool operation and cache lifecycle, and
[the Milestone 12 report](diagnostics/milestone-12-report.md) for actual tests/plans.

## Milestone 13 — Knowledge ingestion and retrieval

An independent, explicitly approved research corpus now supports persistent document
versions, overlapping chunks, atomic active-index replacement and a standard-library
TF-IDF/cosine retriever. Bounded untrusted evidence contexts carry stable citations;
the offline answer demonstration returns verified quotations or abstains. Run
`python -m knowledge.demo` for controlled loopback HTML ingestion and measured
evaluation without LLM calls or downloads. The optional semantic experiment is
unavailable and skipped in this environment. See [the knowledge guide](knowledge/README.md)
for every file, schema, calculation and lifecycle, and
[the Milestone 13 report](diagnostics/milestone-13-report.md) for actual tests,
retrieval/grounding results, failed cases and limitations.

## Milestone 13.1 — RAG failure analysis and evaluation

The original 25 questions now have sufficient-evidence annotations and oracle
diagnostics; a separate frozen 24-question dataset checks generalization. An opt-in
lexical evidence selector separates compound requests, validates requested value
types and reports possible conflicts without changing default retrieval or agent
execution. Run `python -m knowledge.benchmark --include-heldout --repeats 5 --output .local/milestone131-comparison.json`
for an offline comparison. Read [the algorithm/evaluation guide](knowledge/FAILURE_ANALYSIS.md)
and [the actual results and remaining failures](diagnostics/milestone-13.1-report.md).
Held-out regressions remain visible; this experiment does not replace the default
Milestone 13 answer path.

## Milestone 14 — Optional LangGraph research workflow

`requirements-research.txt` enables a five-node typed research graph that reuses
existing retrieval, context and answer components. It adds explicit budgets,
independent output checks, one optional corrective generation attempt and sanitized
node traces without changing agent execution, jobs, databases or public endpoints.
Generation is disabled by default; the CLI uses mocked SDK responses. Run
`python -m research_workflow.demo --output .local/milestone14-demo.json` for offline
paths and a procedural comparison. Read [the complete workflow guide](research_workflow/README.md)
and [the validation/benefit report](diagnostics/milestone-14-report.md). Experimental
selection remains opt-in; passing citation checks does not establish semantic correctness.

## Milestone 15 — Authorized public HTTPS research

`public_research` adds a separate read-only HTTPX reader with exact operator grants,
public DNS validation and numeric-IP TLS pinning, robots checks, origin pacing,
bounded streaming/decompression and isolated temporary knowledge corpora. It reuses
existing ingestion, retrieval and the optional research graph without expanding
browser permissions or enabling model calls. Run `python -m public_research.demo --live --output .local/milestone15-live.json`
for the fixed three-page official documentation experiment. Persistence requires
separate explicit flags. See [the implementation/security guide](public_research/README.md)
and [the actual results and manual evidence review](diagnostics/milestone-15-report.md).

## Milestone 16 — Agent security and adversarial evaluation

An offline synthetic suite now checks controller authorization, read permissions,
completion receipts, deadlines, tool-free research generation, citations, corpus
isolation and sanitized audit records. Confirmed gaps in observations, completion,
deadline checks and diagnostic redaction were patched without adding permissions,
tools, dependencies or endpoints. Run `python -m security_evaluation.run --output .local/milestone16-adversarial.json`.
Read [the threat model/security guide](security_evaluation/README.md) and
[the actual evaluation report](diagnostics/milestone-16-report.md). Known in-policy
disclosure limits remain explicit; scripted tests do not prove LLM injection immunity.

## Milestone 17 — Research answer quality evaluation

A frozen public/non-sensitive benchmark separates five development questions from
nine held-out cases and compares default extraction, the existing Groq adapter and
an opt-in relaxed evidence gate. Source-based manual judgments distinguish semantic
correctness from citation validity; oracle and extractive shadows diagnose gate and
interpretation failures. Run `python -m answer_quality.run --output .local/milestone17-offline.json`
inside the project virtual environment. Offline mode never constructs a provider
client. Paid generation requires the separate explicit `--live-generation` invocation,
retains `openai/gpt-oss-20b`, disables SDK retries and shares a twelve-request maximum
across all configurations, corrections and oracle experiments. No live model call
was made during implementation. Read [the implementation guide](answer_quality/README.md)
and [the measured results and limitations](diagnostics/milestone-17-report.md).

## Milestone 18 — WebWeaver frontend and backend integration

The React/strict TypeScript/Vite workspace now connects approved ephemeral research,
actual local-fixture jobs and replayable SSE, plus persistent sanitized browser history.
Build with `cd frontend; npm ci --ignore-scripts; npm run build`, return to this directory,
and run `.\.venv\Scripts\python.exe -m api.web`. Open http://127.0.0.1:8000/.
The web entry point forces offline model decisions; live LLM generation stays disabled.
Public HTTPS reads require reviewed server grants and per-request consent. No arbitrary
URL, private corpus or website automation input is exposed. Read
[the implementation/startup guide](frontend/README.md) and
[the validation report and screenshots](diagnostics/milestone-18-report.md).
