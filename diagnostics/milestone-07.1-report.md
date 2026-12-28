# Milestone 07.1 investigation — 2026-12-16

The confirmed defect in this checkout is in interactive-element discovery:
`BrowserEngine._usable_selectors()` checked placeholder selectors with
`page.locator(candidate).count()`. Playwright raises `Unknown engine "placeholder"`
for `placeholder=Search the local demo`. The normal execution path already uses
`get_by_placeholder()` through `_locator()`. Discovery now uses that same resolver.
No policy changes were necessary.

The cause of the **original three live permission denials cannot be conclusively
established**: their requested calls and observations were not saved in the
repository. The current baseline already includes structured observations,
allowlist intersections, argument instructions, and selector-specific feedback.
It would therefore be inaccurate to claim that missing observations caused those
historical calls. The confirmed discovery bug prevents this checkout from reaching
the LLM at all before the fix; it does not explain three historical API responses.

## Investigation evidence

Inspected `agent/controller.py`, `browser/engine.py`, `llm/tool_definitions.py`,
`tools/schemas.py`, `tools/dispatcher.py`, `agent/state.py`, `llm/client.py`, the
live demonstration, tests, and `tests/fixtures/interaction_demo.html`.

The policy checker is `AgentController._is_permitted()`. It runs after Pydantic
validation and before dispatcher execution. Selectors must match the configured
allowlist exactly; DOM equivalence does not confer permission. The dispatcher
routes validated models explicitly and does not choose or rewrite selectors.

The local fixture has a labeled textbox (`#search-input`, accessible name
`Search`, placeholder `Search the local demo`), a button (`#search-button`, name
`Search`), a live result region (`#result`, role `status`), and two links. The button
copies the trimmed textbox value into `Results for: <query>`. No fixture change
was made.

## Exact default policy and tool arguments

| Tool | Required arguments | Permitted targets |
| --- | --- | --- |
| `navigate` | `url: str` | Exact resolved file URI for `tests/fixtures/interaction_demo.html` |
| `fill` | `selector: str`, `text: str` | `#search-input` or `placeholder=Search the local demo` |
| `click` | `selector: str` | `#search-button` or `role=button[name="Search"]` |
| `read_page` | None | Enabled |
| `get_links` | None | Enabled |

The exact fixture URI in this workspace is
`file:///D:/Data%20Sciece%20Mastery/WebWeaver/Browsing-AI/tests/fixtures/interaction_demo.html`.
Fill text is unrestricted by this policy; the selector is restricted. The native
function name supplies `action`; extra arguments are rejected. For the search
goal, the existing tool advertisement exposes fill, click, read_page and get_links;
navigate is not advertised. No model or tool schema was changed.

## Observation and information sufficiency

[Exact initial prompt and observation](milestone-07.1-observation.txt) records the
system instruction, goal and observation passed to the LLM client for the single
live attempt. [The complete live trace](milestone-07.1-live-trace.txt) also contains
the tool schemas. The connection failed, so receipt by Groq is not established.

The observation contains:

- Visible body text: `Local search demo`, two `Search` labels, and the two links.
- Absolute link destinations.
- Structured visible, enabled controls with role, accessible name, placeholder,
  preferred selector, and unique usable selector aliases.
- `PERMITTED_TARGETS`, computed by intersecting discovered selector strings with
  the configured operation-specific allowlist.

This now supplies enough information to choose permitted controls without guessing.
For example, `role=textbox[name="Search"]` is discoverable and usable by the
engine, but is not a permitted fill target. The separate permitted-target list
makes that distinction explicit. Links likewise do not become authorized click
targets merely because they were observed. The system instruction explains all
tool arguments and requires using the operation's permitted selectors.

## Exact rejected calls and recovery

These are **mocked reproductions**, not reconstructed historical live calls:

| Scenario | Exact rejected call | Outcome |
| --- | --- | --- |
| Invalid selector | `fill({"selector":"#query","text":"Milestone 07"})` | Denied before dispatch; precise fill selector feedback supplied |
| Repeated denial | `click({"selector":"#query"})`, three times | All denied; failed after three calls, zero executed model actions |
| Disabled action | `fill({"selector":"#search-input","text":"Milestone 07"})` with only read/link actions enabled | Denied because fill is disabled; textbox unchanged |

The original offline navigation-denial test also rejects
`navigate({"url":"https://example.com"})` before browser navigation.

Actual selector correction supplied to the mocked model:

> The fill action was denied because its selector does not exactly match the allowlist. Retry using one of these exact permitted selectors for fill: '#search-input', 'placeholder=Search the local demo'. Do not invent or alter selectors.

The recovery reproduction then fills `placeholder=Search the local demo` with
`Milestone 07` and clicks `role=button[name="Search"]`. These decisions exist only
in the mocked test harness. Production code contains no successful action sequence.
The real local webpage ends with input value `Milestone 07` and status text
`Results for: Milestone 07`, independently asserted from the DOM.

[Sanitized mocked execution trace](milestone-07.1-mocked-trace.txt) includes every
request, relevant permitted selectors, denial reason, supplied correction, browser
execution outcome and final state. No further corrective message is supplied on
the third denial because the decision retry budget is exhausted.

## Changes

- `browser/engine.py`: use the existing selector resolver during discovery.
- `agent/controller.py`: log rejection reasons and execution outcomes; sanitize
  corrections; redact entered text, arbitrary URLs, unfamiliar selectors and
  unsupported argument values. Rejection reasons no longer echo raw selectors.
  Keep full sanitized corrective feedback and record exhausted correction budgets.
- `agent_live_demo.py`: enable diagnostics, record fixed-fixture observations and
  tool schemas, report final DOM state, and bound the one demonstration to four
  iterations/four calls/8,000 tokens/60 seconds with no API retries. Refuse to run
  if configured for a different model rather than silently changing configuration.
- `tests/test_agent.py`: configure mock dispatchers' structured-description result
  as an empty list; previously the controller received an uniterable Mock.
- `tests/test_permission_diagnostics.py`: six regression tests covering observation
  selectors, valid permissions, invalid selectors, disabled actions, recovery,
  repeated denials, multi-step completion and sensitive argument redaction.
- `diagnostics/`: this report, exact initial observation, full live trace, mocked
  trace and final offline suite output.

No allowlist was expanded or bypassed. No arbitrary selectors were authorized.
The completion checker and execution-budget logic were preserved. No credentials,
`.env`, `.venv`, LLM model configuration or fixture contents were changed.

## Actual validation

The first attempted pytest invocation could not run because pytest is not installed.
The documented full suite is unittest, which was run before edits:
`python -m unittest discover -s tests -v`. It ran 40 tests with 15 error reports,
including the real placeholder-discovery error and incomplete dispatcher mocks.
Thus the reported prior 40/40 success was not reproducible in this checkout.

After fixing discovery and mocks, the original 40 tests passed. The six new
permission tests also passed. The final full suite ran **46 tests in 12.312s: OK**.
`git diff --check` passed. [Full final test output](milestone-07.1-offline-tests.txt).
All offline model decisions were mocked; the browser tests used local Chrome and
the controlled file fixture without external navigation.

## Single live demonstration

Executed once with configured model `openai/gpt-oss-20b`; no retry or second demo.

| Measurement | Actual result |
| --- | --- |
| Task status | failed |
| Iterations / client API attempts | 1 / 1 |
| Error | `connection_failure`: `Connection error.` |
| Model response / requested tool calls | None / none |
| Permission rejections | None in this attempt |
| Reported token usage | 0; no provider usage response was received |
| Recorded successful API latency | 0 ms; failed-call elapsed time is not tracked by the existing client |
| Final textbox value | Empty string |
| Final result text | Empty string |
| User objective independently verified | No for live execution; yes for mocked browser recovery |

Quota availability could not be established because the connection failed. The
failure does not prove quota exhaustion or provider outage. The project environment
restricts networking, but no underlying transport diagnostic was exposed, so the
precise connection cause is not asserted. The full sanitized live trace preserves
everything observed during this attempt; no live success is claimed.
