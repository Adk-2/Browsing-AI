"""Independent, allowlisted batch reads using only asynchronous Playwright."""

from browser.runtime import browser_launch_options

import asyncio
import math
from dataclasses import dataclass
from time import perf_counter
from typing import Awaitable, Iterable
from urllib.parse import urlsplit

from playwright.async_api import (
    Browser,
    BrowserContext,
    Error as PlaywrightError,
    Page,
    Playwright,
    Route,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)


@dataclass(frozen=True)
class ReadError:
    """Fixed public messages; never include raw browser exception text."""

    code: str
    message: str


ERRORS = {
    "unauthorized_url": ReadError("unauthorized_url", "URL is not authorized."),
    "redirect_rejected": ReadError("redirect_rejected", "Redirects are not permitted."),
    "timeout": ReadError("timeout", "Navigation or operation exceeded its timeout."),
    "browser_error": ReadError("browser_error", "Browser operation failed."),
    "http_error": ReadError("http_error", "Server returned an unsuccessful HTTP status."),
}


@dataclass(frozen=True)
class ReadResult:
    """One result per input, with seconds measured outside the semaphore queue."""

    url: str
    title: str = ""
    content: str = ""
    http_status: int | None = None
    duration_seconds: float = 0.0
    success: bool = False
    error: ReadError | None = None


class URLPolicy:
    """Deny by default; accept only exact, explicitly listed HTTP(S) URLs.

    Credentials, fragments, whitespace and malformed URLs are rejected even if
    listed. Use the browser's canonical spelling (including a path such as /).
    No hostname, prefix, wildcard or redirect permission is inferred.
    """

    def __init__(self, allowed_urls: Iterable[str] = ()) -> None:
        if isinstance(allowed_urls, str):
            raise TypeError("allowed_urls must be an iterable of URL strings")
        self.allowed_urls = frozenset(allowed_urls)
        if not all(self._valid(url) for url in self.allowed_urls):
            raise ValueError("Allowlist entries must be plain HTTP(S) URLs")

    @staticmethod
    def _valid(url: str) -> bool:
        if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url):
            return False
        try:
            parts = urlsplit(url)
            return bool(
                parts.scheme in {"http", "https"}
                and parts.hostname
                and parts.port != 0
                and parts.username is None
                and parts.password is None
                and not parts.fragment
                and "#" not in url
                and "\\" not in url
            )
        except ValueError:
            return False

    def permits(self, url: str) -> bool:
        """Validate before membership testing; this method performs no I/O."""
        return self._valid(url) and url in self.allowed_urls


class BatchReaderError(RuntimeError):
    """Safe batch-level startup/teardown error, distinct from per-URL failures."""


async def _finish_cleanup(cleanup: Awaitable[None]) -> None:
    """Finish resource closure even if the caller is cancelled again."""
    task = asyncio.create_task(cleanup)
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    task.result()
    if cancelled:
        raise asyncio.CancelledError


async def _close_operation(page: Page | None, context: BrowserContext | None) -> None:
    """Attempt context closure even when explicit page closure fails."""
    try:
        if page is not None:
            await page.close()
    finally:
        if context is not None:
            await context.close()


async def _close_batch(
    tasks: list[asyncio.Task], browser: Browser | None, playwright: Playwright | None
) -> None:
    """Drain workers before closing their browser, then stop the driver."""
    try:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        try:
            if browser is not None:
                await browser.close()
        finally:
            if playwright is not None:
                await playwright.stop()


class AsyncBatchReader:
    """Own one fresh headless Chrome browser per nonempty authorized batch.

    Each worker owns a context and page; only the asynchronous browser is shared.
    The policy applies solely to this reader, never to the synchronous agent.
    """

    def __init__(
        self,
        policy: URLPolicy,
        *,
        concurrency: int = 3,
        navigation_timeout_ms: float = 10_000,
        operation_timeout_ms: float = 15_000,
    ) -> None:
        if isinstance(concurrency, bool) or not isinstance(concurrency, int) or concurrency < 1:
            raise ValueError("concurrency must be a positive integer")
        for value in (navigation_timeout_ms, operation_timeout_ms):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("timeouts must be finite positive milliseconds")
            if not math.isfinite(value) or value <= 0:
                raise ValueError("timeouts must be finite positive milliseconds")
        self.policy = policy
        self.concurrency = concurrency
        self.navigation_timeout_ms = navigation_timeout_ms
        self.operation_timeout_ms = operation_timeout_ms

    async def read_batch(self, urls: Iterable[str]) -> list[ReadResult]:
        """Preserve input order; cancellation propagates after resource cleanup."""
        if isinstance(urls, str):
            raise TypeError("urls must be an iterable of URL strings")
        inputs = list(urls)
        if not all(isinstance(url, str) for url in inputs):
            raise TypeError("Every URL must be a string")
        permitted = [self.policy.permits(url) for url in inputs]
        if not any(permitted):
            return [ReadResult(url=url, error=ERRORS["unauthorized_url"]) for url in inputs]

        # This semaphore belongs to this batch/event loop, not to the reader instance.
        semaphore = asyncio.Semaphore(self.concurrency)
        playwright = None
        browser = None
        tasks = []
        try:
            playwright = await async_playwright().start()
            browser = await playwright.chromium.launch(**browser_launch_options())
            tasks = [
                asyncio.create_task(self._read_one(browser, semaphore, url, allowed))
                for url, allowed in zip(inputs, permitted)
            ]
            # gather returns in argument order, independent of completion order.
            return await asyncio.gather(*tasks)
        except PlaywrightError:
            raise BatchReaderError("Batch browser startup or shutdown failed.") from None
        finally:
            try:
                await _finish_cleanup(_close_batch(tasks, browser, playwright))
            except PlaywrightError:
                raise BatchReaderError("Batch browser cleanup failed.") from None

    async def _read_one(
        self, browser: Browser, semaphore: asyncio.Semaphore, url: str, allowed: bool
    ) -> ReadResult:
        """Hold a slot from context creation through page/context cleanup."""
        if not allowed:
            return ReadResult(url=url, error=ERRORS["unauthorized_url"])
        async with semaphore:
            started = perf_counter()
            page = None
            context = None
            title = content = ""
            status = None
            error = None
            request_errors: list[ReadError] = []

            async def guard_request(route: Route) -> None:
                """Only fetch this main document; block subresources and redirects."""
                request = route.request
                if not (
                    request.is_navigation_request()
                    and request.frame == page.main_frame
                    and request.url == url
                    and self.policy.permits(request.url)
                ):
                    if request.is_navigation_request() and request.frame == page.main_frame:
                        request_errors.append(ERRORS["unauthorized_url"])
                    try:
                        await route.abort()
                    except PlaywrightError:
                        pass  # Context closure can dispose an already-blocked route.
                    return
                response = None
                try:
                    # A normal route.continue_() can follow redirects without a
                    # second policy check. Fetch once with redirect following OFF.
                    response = await route.fetch(
                        max_redirects=0, max_retries=0, timeout=self.navigation_timeout_ms
                    )
                    if 300 <= response.status < 400:
                        request_errors.append(ERRORS["redirect_rejected"])
                        await route.abort()
                    else:
                        await route.fulfill(response=response)
                except PlaywrightError as exc:
                    code = "timeout" if isinstance(exc, PlaywrightTimeoutError) else "browser_error"
                    request_errors.append(ERRORS[code])
                    # A timed-out/closed page may already have disposed its route.
                    try:
                        await route.abort()
                    except PlaywrightError:
                        pass
                finally:
                    if response is not None:
                        try:
                            await response.dispose()
                        except PlaywrightError:
                            pass  # Closing the context also releases response buffers.

            try:
                try:
                    # Includes context/page setup, navigation and extraction;
                    # queue wait and cleanup deliberately have separate lifetimes.
                    async with asyncio.timeout(self.operation_timeout_ms / 1000):
                        context = await browser.new_context(
                            java_script_enabled=False,
                            service_workers="block",
                            accept_downloads=False,
                        )
                        context.set_default_timeout(self.operation_timeout_ms)
                        context.set_default_navigation_timeout(self.navigation_timeout_ms)
                        await context.route("**/*", guard_request)
                        page = await context.new_page()
                        response = await page.goto(url, wait_until="domcontentloaded")
                        status = response.status if response is not None else None
                        title = await page.title()
                        content = await page.locator("body").inner_text()
                        if status is None or status >= 400:
                            error = ERRORS["http_error"]
                finally:
                    await _finish_cleanup(_close_operation(page, context))
            except (TimeoutError, PlaywrightTimeoutError):
                error = ERRORS["timeout"]
            except PlaywrightError:
                error = ERRORS["browser_error"]
            if request_errors and (error is None or error.code == "browser_error"):
                error = request_errors[0]
            return ReadResult(
                url=url, title=title, content=content, http_status=status,
                duration_seconds=perf_counter() - started,
                success=error is None, error=error,
            )
