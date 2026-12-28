# Milestone 09: asynchronous browser research

`AsyncBatchReader` reads explicitly authorized HTTP(S) documents concurrently.
It is an independent browser component. `BrowserEngine`, `AgentController`, the
Groq model (`openai/gpt-oss-20b`), permissions, SQLite memory and agent execution
budgets retain their existing behavior. This milestone makes no model requests.

## Files and usage

| New file | Purpose |
| --- | --- |
| `browser/async_reader.py` | Result records, exact URL policy, async batch reader and lifecycle helpers |
| `tests/local_http_fixture.py` | Loopback HTTP fixture with controlled response delays, failure endpoints and request counters |
| `tests/test_async_reader.py` | Offline real-browser integration and deterministic lifecycle/error tests |
| `async_research_demo.py` | Measures sequential and concurrent reads of identical local documents |
| `browser/ASYNC_READER.md` | This explanation of every new component and asynchronous flow |
| `diagnostics/milestone-09-report.md` | Actual baseline, final test results, benchmark measurements and limitations |

Existing changes for this milestone are a README link and additional `.gitignore`
rules for generated test/browser artifacts. The pre-existing working-tree changes
from earlier milestones are preserved. There is no new dependency or framework.
The public import is explicit: `from browser.async_reader import AsyncBatchReader,
URLPolicy`; importing the existing synchronous `browser` API still works.

Run from `Browsing-AI` in PowerShell:

```powershell
.\.venv\Scripts\python.exe async_research_demo.py
.\.venv\Scripts\python.exe -m unittest tests.test_async_reader -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Use the provided fixture for a small controlled example:

```python
import asyncio
from dataclasses import asdict
from browser.async_reader import AsyncBatchReader, URLPolicy
from tests.local_http_fixture import local_http_fixture

async def read_local(fixture):
    urls = [fixture.url("/guide?delay=0.2"), fixture.url("/about?delay=0.1")]
    reader = AsyncBatchReader(
        URLPolicy(urls), concurrency=3,
        navigation_timeout_ms=10_000, operation_timeout_ms=15_000,
    )
    results = await reader.read_batch(urls)
    return [asdict(result) for result in results]

with local_http_fixture() as fixture:
    print(asyncio.run(read_local(fixture)))
```

Call `await reader.read_batch(urls)` directly if already inside an async program;
`asyncio.run` is only the synchronous program's entry point. No synchronous
Playwright object crosses a thread or enters this asynchronous flow.

## Result and policy types

- `ReadError` is a frozen dataclass with `code` and `message`. `ERRORS` supplies
  fixed messages for `unauthorized_url`, `redirect_rejected`, `timeout`,
  `browser_error` and `http_error`. Raw browser exception text, stack traces,
  credentials and filesystem paths never become error details.
- `ReadResult` is a frozen dataclass with the input `url`, extracted `title`,
  visible body `content`, `http_status` (integer or `None`), `duration_seconds`,
  Boolean `success`, and optional `error`. `dataclasses.asdict` converts it into
  JSON-compatible dictionaries. Duplicate inputs produce separate results.
  HTTP 400+ returns a failure while retaining any extracted title/body and status.
  A navigation rejected before a response has no HTTP status. Later extraction
  failure can retain previously read fields.
- `URLPolicy.__init__(allowed_urls=())` freezes an explicit exact allowlist; an
  empty policy denies everything. A bare string is rejected to avoid treating it
  as an iterable of characters. Invalid allowlist entries raise `ValueError`.
- `URLPolicy._valid(url)` checks syntax without network I/O. It rejects non-HTTP(S)
  schemes, missing hosts, invalid/zero ports, credentials, fragments, whitespace,
  control characters and backslashes.
- `URLPolicy.permits(url)` validates syntax and performs exact set membership.
  A URL prefix, another hostname, another port, a changed query, or a link found
  in page content grants no permission. Use canonical browser URL spellings,
  including a path (`/` for a host root). The reader checks inputs before starting
  a browser and checks the actual request URL again before sending it.
- `BatchReaderError` is a generic, sanitized exception for browser/driver startup
  or teardown failure. Such a failure affects the batch as a whole; ordinary
  per-page navigation failures instead become `ReadResult` values.

Only error details are sanitized. Authorized URLs, titles and body text are the
requested research data and can contain sensitive information. The reader never
logs or persists them. A caller must decide whether/how to store its results.

## Reader functions and execution flow

`AsyncBatchReader.__init__` stores the policy and validates configuration. The
default is three concurrent operations, a 10,000 ms navigation timeout, and a
15,000 ms operation timeout. Concurrency must be a positive integer; timeouts must
be finite positive numbers. Boolean values and zero (which can disable a
Playwright timeout) are rejected. These are the new reader's limits, separate from
the existing agent budgets.

`read_batch(urls)` is a coroutine: calling it produces an awaitable; awaiting it
runs the batch. It materializes the input iterable once and rejects non-string
items before browser startup. Empty input returns `[]`. If every input is denied,
it returns ordered rejection results without launching a browser. Otherwise:

1. Make a new `asyncio.Semaphore(concurrency)` for this batch.
2. Start asynchronous Playwright and launch one fresh headless Chrome browser.
3. Create one task running `_read_one` for each input, including immediate denial
   results. Tasks are scheduled on the same event loop; there is no thread pool.
4. Await `asyncio.gather(*tasks)`. It returns values in task/input order, even if a
   later input finishes first. An expected per-page error is already a result,
   so it does not cancel independent reads.
5. In `finally`, finish batch cleanup before returning or raising.

`_read_one(browser, semaphore, url, allowed)` is the per-input coroutine. A denied
URL returns immediately without acquiring a slot or creating a context. For an
authorized URL, `async with semaphore` waits for a free slot, then guarantees
release on success, failure or cancellation. The slot covers **context creation,
page creation, navigation, extraction and context/page cleanup**, so waiting tasks
cannot build an unbounded number of live pages. Each operation gets its own fresh
context and one page; cookies and storage are not shared between inputs.

Inside the slot, `asyncio.timeout(operation_timeout_ms / 1000)` bounds context/page
setup, navigation and extraction together. The context sets Playwright operation
and navigation timeouts too. The coroutine registers the request guard, opens its
page, navigates until `domcontentloaded`, reads the response status, then reads the
title and visible `body.inner_text()`. Each browser wait yields to the event loop
so another page can progress during network delays. HTTP/browser/timeout failures
become fixed error records. Unexpected programming errors propagate, and batch
cleanup cancels and drains other unfinished tasks.

`guard_request(route)` is a nested coroutine belonging to one operation. It allows
only that operation's exact authorized main-document request. Images, frames,
styles and other subresources are aborted; blocking them does not itself fail the
main-document read. A disallowed main-document navigation records a policy error.
JavaScript is disabled, service workers are blocked, and downloads are disabled.
For an authorized document it uses `route.fetch(max_redirects=0, max_retries=0)`.
Every 3xx response is rejected, including redirects to another allowlisted URL.
This prevents the browser/network layer from following a redirect before another
authorization decision. Other responses are fulfilled into the page and the
temporary API response buffer is disposed. Timeout/connection errors are recorded
and the route is aborted. Closing an already-disposed route or response during
teardown can raise Playwright errors; those specific teardown races are ignored
because context closure releases the enclosing resources. A route error must not
overwrite an already-established operation timeout.

Per-result duration uses `time.perf_counter()` starting **after** semaphore
acquisition and ending **after** page/context cleanup. It excludes queue wait and
shared browser startup/shutdown. Rejection without I/O has duration zero. The
benchmark separately measures the complete batch lifecycle, including queue time.

## Every await and asynchronous context

`await` suspends the current coroutine until an asynchronous operation completes;
it lets other ready tasks run on the event loop. It does not create a thread.

| Location / expression | What is being waited for |
| --- | --- |
| `read_batch`: `await async_playwright().start()` | Start the async Playwright driver |
| `read_batch`: `await playwright.chromium.launch(...)` | Launch the batch's fresh Chrome process |
| `read_batch`: `await asyncio.gather(*tasks)` | Collect workers in input order |
| `read_batch`: `await _finish_cleanup(_close_batch(...))` | Drain workers, close browser, stop driver |
| `_read_one`: `async with semaphore` | Acquire a concurrency slot and always release it on exit |
| `_read_one`: `async with asyncio.timeout(...)` | Install/remove the operation deadline; cancel overdue work |
| `_read_one`: `await browser.new_context(...)` | Allocate this operation's isolated browser session |
| `_read_one`: `await context.route(...)` | Install the network authorization handler before navigation |
| `_read_one`: `await context.new_page()` | Create this operation's page |
| `_read_one`: `await page.goto(...)` | Navigate with the context's navigation timeout |
| `_read_one`: `await page.title()` | Read the document title |
| `_read_one`: `await page.locator("body").inner_text()` | Wait for/read the visible body under operation timeout |
| `_read_one`: `await _finish_cleanup(_close_operation(...))` | Finish page/context closure before releasing the slot |
| `guard_request`: each `await route.abort()` | Stop an unauthorized, redirected or failed request |
| `guard_request`: `await route.fetch(...)` | Fetch one authorized response with no redirects or retries |
| `guard_request`: `await route.fulfill(...)` | Supply that checked response to the browser document |
| `guard_request`: `await response.dispose()` | Release the fetched response's buffer |
| `_finish_cleanup`: `await asyncio.shield(task)` | Wait for cleanup without forwarding caller cancellation into it |
| `_close_operation`: `await page.close()` | Explicitly close the owned page |
| `_close_operation`: `await context.close()` | Close the enclosing session, even if page closure raised |
| `_close_batch`: `await asyncio.gather(..., return_exceptions=True)` | Drain all cancelled/finished workers without one failure preventing teardown |
| `_close_batch`: `await browser.close()` | Close remaining contexts and the Chrome process |
| `_close_batch`: `await playwright.stop()` | Stop the driver, even if browser closure raised |
| `benchmark`: `await reader.read_batch(urls)` | Measure a complete fresh-browser batch for each concurrency setting |
| Example `read_local`: `await reader.read_batch(urls)` | Same public API used by a small local caller |

`context.set_default_timeout` and `set_default_navigation_timeout` are synchronous
configuration setters even in the async API, so they have no `await`.
`asyncio.create_task` schedules a coroutine; it also has no `await`. Its returned
task is later awaited directly or via `gather`/`shield`.

## Resource lifecycle and cancellation

`_close_operation(page, context)` closes a created page and, in `finally`, its
context. `None` means creation had not finished; enclosing browser closure is the
fallback for a resource allocated remotely before a cancelled creation returned.

`_close_batch(tasks, browser, playwright)` cancels every unfinished worker, waits
for all workers (including their page/context cleanup), closes the browser, and
always attempts driver shutdown. Nested `finally` blocks ensure a close failure
does not skip enclosing resource cleanup.

`_finish_cleanup(cleanup)` runs closure as a separate task and shields it from
caller cancellation. If the caller is cancelled again during closure, it keeps
waiting for that same cleanup task. It reads the task result to propagate cleanup
failure and re-raises cancellation after closure completes. Only teardown is
shielded: navigation and extraction remain cancellable. Thus normal cancellation
does not return while owned cleanup is still running. `CancelledError` is never
turned into a successful result or a normal per-page failure.

Queue wait, browser startup, and cleanup are outside the per-operation timeout.
Chrome launch retains Playwright's default launch timeout. Cleanup intentionally
runs to completion, so a stalled browser/driver teardown can delay cancellation;
there is no hard process-kill watchdog. Forced interpreter/process termination
cannot guarantee Python cleanup.

## Local fixture functions

`LocalFixture.__init__` creates lock-protected handler counters, request paths,
a request-start event and the server URL placeholder. `url(path)` joins a relative
fixture path to that server URL. `reset()` clears statistics between completed
runs and rejects resetting with active handlers.

`local_http_fixture()` is a synchronous context manager. It binds a
`ThreadingHTTPServer` to `127.0.0.1` on an OS-selected free port, starts its server
thread, yields the fixture, then shuts down the server and joins the server and
handler threads on exit. Only HTTP serving runs in these threads; they receive no
Playwright object. Loopback binding keeps the fixture local to this computer.

Its nested `Handler.log_message` suppresses request logging. `Handler.do_GET`
records the request under a lock, increments current/peak active counts, sleeps
for the query's controlled `delay` (clamped to 0–3 seconds), and serves a small
HTML page with a title and body. `/disconnect` closes the socket without a reply;
`/unavailable` returns HTTP 503; `/redirect` supplies a 302 response;
`/subresources` embeds a blocked image/frame. It suppresses expected broken-pipe
errors from disconnected clients and always decrements its active count.
The handler's `time.sleep` delays only its HTTP thread; it never blocks the async
browser event loop. These endpoints are fixtures, not a production web server.

## Benchmark functions and fairness

`benchmark(fixture)` constructs six URLs with a 0.6-second delay each and one exact
policy. It runs the **same** `read_batch` implementation with concurrency 1 and 3.
For each run it resets counters, starts `perf_counter` immediately before the
batch call, awaits the batch, and stops the clock after browser/driver cleanup.
Both runs create one browser per batch and one context/page per URL. The inputs,
wait conditions, extraction and error checks are identical. A failed or reordered
batch raises rather than reporting a misleading speedup. Its dictionary includes
elapsed seconds, successful-page count, observed peak HTTP handlers and
`sequential_seconds / concurrent_seconds` as the **measured** speedup.

`main()` starts the local fixture outside both timed intervals, calls
`asyncio.run(benchmark(fixture))`, prints JSON and exits the fixture context.
No theoretical speedup is reported. It runs sequential first, so system cache and
process warm-up effects can influence these single-run numbers. Browser overhead
is included; this is a reproducible demonstration, not a statistical performance
study or a production-site performance claim.

## Test functions and awaits

`URLPolicyTests` contains synchronous checks for exact matching/default denial,
unsafe URL entries, and invalid concurrency/timeouts. Each `test_*` name states
the policy behavior it verifies.

`AsyncReaderIntegrationTests.setUpClass` starts the shared loopback fixture;
`tearDownClass` shuts it down. `asyncSetUp` uses `await asyncio.sleep(0.01)` while
HTTP handlers from a previous timeout finish, then resets fixture counters.
`reader(urls, **kwargs)` constructs a policy/reader. Its nine `async test_*`
coroutines each await real `read_batch` calls to verify:

- Successful extraction, HTTP status, durations, preserved order and duplicates.
- Actual HTTP overlap at concurrency limits 1, 2 and 3.
- Navigation timeout with an independent healthy page.
- A shorter operation deadline than the navigation timeout.
- Connection and HTTP failures alongside a successful independent page.
- Denied input producing no HTTP request.
- Rejected redirect producing no target HTTP request, even for an allowed target.
- Subresources producing no HTTP request while the main document succeeds.
- Real cancellation with two distinct contexts/pages closed and browser disconnected.

The cancellation test's nested `observe_operation_close` and `observe_close`
coroutines capture real owned resources, then `await` the original cleanup
functions. The test schedules a batch with `create_task`, awaits short sleeps
until both requests have started, calls `task.cancel()`, then `await task` verifies
`CancelledError` is propagated only after cleanup. `asyncio.timeout(10)` bounds
its wait for fixture activity.

`fake_runtime()` builds small `AsyncMock` async-API doubles for deterministic
lifecycle failures; it never creates sync Playwright objects.
`AsyncReaderLifecycleTests.setUp` patches only async driver creation and stores
the fake resources. `assert_closed()` verifies each resource closer was awaited.
Its ten `async test_*` coroutines await `read_batch` to verify ordinary closure,
navigation failure, page-creation failure, launch failure, page-close failure,
browser-close failure, extraction timeout, repeated cancellation, empty/all-denied
input, and invalid input types. The nested `blocked_read` awaits an unset
`asyncio.Event` so the operation timeout is deterministic. The repeated-cancellation
test uses `blocked_goto` and `blocked_close`, which await events to pause navigation
and cleanup; `await asyncio.wait_for(event.wait(), 2)` bounds synchronization,
`await asyncio.sleep(0)` lets cancellation be delivered, and `await
asyncio.wait_for(task, 2)` verifies cancellation completes after releasing cleanup.
No test contacts Groq or a public website.

## Remaining limitations

This is static visible-body extraction with JavaScript, subresources and redirects
disabled. It does not summarize, crawl links, bypass authentication, render dynamic
applications, read PDFs or integrate research results into the agent/memory.
Authorization is an exact URL policy, not a network sandbox: administrators must
only allow trusted destinations. There is no DNS/IP pinning, proxy isolation or
defense against an explicitly authorized hostname resolving to a different IP.
Chrome itself may make browser-internal background requests outside page routing;
the tests and demo issue no authorized public-site navigation, and no model calls.
The concurrency limit is per batch, so simultaneous batches can each own a browser
and their own quota. Inputs and tasks are materialized in memory, and fetched
responses/body text have no byte-size cap. Very large batches/documents need
additional streaming/size controls. Chrome must already be installed, matching
the existing project's `channel="chrome"` convention.
