"""Offline async browser integration and deterministic lifecycle failure tests."""

from browser.runtime import browser_launch_options

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from playwright.async_api import Error as PlaywrightError

from browser.async_reader import AsyncBatchReader, BatchReaderError, URLPolicy
from tests.local_http_fixture import local_http_fixture


class URLPolicyTests(unittest.TestCase):
    def test_policy_is_exact_and_defaults_to_deny(self):
        url = "http://127.0.0.1:8000/page"
        self.assertFalse(URLPolicy().permits(url))
        policy = URLPolicy([url])
        self.assertTrue(policy.permits(url))
        for other in (url + "?secret=value", url + "/child", url + "#fragment",
                      "http://localhost:8000/page", "file:///private", "javascript:alert(1)"):
            with self.subTest(url=other):
                self.assertFalse(policy.permits(other))

    def test_unsafe_allowlist_entries_are_rejected(self):
        for url in ("file:///private", "data:text/html,test", "http://user:secret@localhost/",
                    "http://localhost:bad/", "http://localhost:0/", "http://localhost/#x",
                    " http://localhost/", "http://localhost/\n", "http://localhost\\private"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                URLPolicy([url])
        with self.assertRaises(TypeError):
            URLPolicy("http://localhost/")

    def test_configuration_rejects_unbounded_or_invalid_values(self):
        for value in (0, -1, True, 1.5):
            with self.subTest(concurrency=value), self.assertRaises(ValueError):
                AsyncBatchReader(URLPolicy(), concurrency=value)
        for field in ("navigation_timeout_ms", "operation_timeout_ms"):
            for value in (0, -1, True, float("inf"), float("nan"), "100"):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    AsyncBatchReader(URLPolicy(), **{field: value})
        self.assertEqual(AsyncBatchReader(URLPolicy()).concurrency, 3)


class AsyncReaderIntegrationTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture_manager = local_http_fixture()
        cls.fixture = cls.fixture_manager.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.fixture_manager.__exit__(None, None, None)

    async def asyncSetUp(self):
        # Timed-out HTTP handlers can outlive their disconnected browser page.
        # Wait without blocking the event loop before resetting server counters.
        while self.fixture.active:
            await asyncio.sleep(0.01)
        self.fixture.reset()

    def reader(self, urls, **kwargs):
        return AsyncBatchReader(URLPolicy(urls), **kwargs)

    async def test_successful_batch_keeps_input_order_and_duplicates(self):
        urls = [self.fixture.url("/slow?delay=0.25"), self.fixture.url("/fast"),
                self.fixture.url("/middle?delay=0.1"), self.fixture.url("/fast")]
        results = await self.reader(urls).read_batch(urls)
        self.assertEqual([r.url for r in results], urls)
        self.assertTrue(all(r.success and r.error is None for r in results))
        self.assertTrue(all(r.http_status == 200 and r.duration_seconds > 0 for r in results))
        self.assertEqual(results[0].title, "Fixture slow")
        self.assertIn("Research slow", results[0].content)
        self.assertIn("Controlled local content.", results[1].content)
        self.assertEqual(len(self.fixture.requests), 4)

    async def test_semaphore_limits_actual_overlapping_http_requests(self):
        urls = [self.fixture.url(f"/limit-{index}?delay=0.25") for index in range(5)]
        for concurrency in (1, 2, 3):
            with self.subTest(concurrency=concurrency):
                self.fixture.reset()
                results = await self.reader(urls, concurrency=concurrency).read_batch(urls)
                self.assertTrue(all(r.success for r in results))
                self.assertEqual(self.fixture.peak_active, concurrency)

    async def test_navigation_timeout_and_partial_recovery(self):
        urls = [self.fixture.url("/slow?delay=0.8"), self.fixture.url("/healthy")]
        results = await self.reader(urls, navigation_timeout_ms=250).read_batch(urls)
        self.assertFalse(results[0].success)
        self.assertEqual(results[0].error.code, "timeout")
        self.assertTrue(results[1].success)

    async def test_operation_timeout_is_an_independent_bound(self):
        urls = [self.fixture.url("/slow?delay=0.8")]
        results = await self.reader(
            urls, navigation_timeout_ms=2_000, operation_timeout_ms=250
        ).read_batch(urls)
        self.assertEqual(results[0].error.code, "timeout")

    async def test_connection_and_http_errors_do_not_terminate_other_pages(self):
        urls = [self.fixture.url("/disconnect?token=private"),
                self.fixture.url("/unavailable"), self.fixture.url("/healthy")]
        results = await self.reader(urls).read_batch(urls)
        self.assertEqual(results[0].error.code, "browser_error")
        self.assertNotIn("private", results[0].error.message)
        self.assertEqual(results[1].http_status, 503)
        self.assertEqual(results[1].error.code, "http_error")
        self.assertIn("Research unavailable", results[1].content)
        self.assertTrue(results[2].success)

    async def test_denied_input_never_reaches_server(self):
        allowed = self.fixture.url("/allowed")
        denied = self.fixture.url("/denied?token=private")
        results = await self.reader([allowed]).read_batch([denied, allowed])
        self.assertEqual(results[0].error.code, "unauthorized_url")
        self.assertNotIn("private", results[0].error.message)
        self.assertTrue(results[1].success)
        self.assertEqual(self.fixture.requests, ["/allowed"])

    async def test_redirect_is_rejected_before_contacting_target(self):
        # Even an allowlisted target must not be followed implicitly.
        target = self.fixture.url("/target")
        redirect = self.fixture.url("/redirect?target=/target")
        results = await self.reader([redirect, target]).read_batch([redirect])
        self.assertEqual(results[0].error.code, "redirect_rejected")
        self.assertEqual(self.fixture.requests, ["/redirect?target=/target"])

    async def test_subresources_are_never_fetched(self):
        url = self.fixture.url("/subresources")
        results = await self.reader([url]).read_batch([url])
        self.assertTrue(results[0].success)
        self.assertEqual(self.fixture.requests, ["/subresources"])
        self.assertIn("Research subresources", results[0].content)

    async def test_cancellation_closes_real_browser_contexts_and_pages(self):
        from browser import async_reader

        real_close = async_reader._close_batch
        real_operation_close = async_reader._close_operation
        captured = {"contexts": [], "pages": []}

        async def observe_operation_close(page, context):
            if page is not None:
                captured["pages"].append(page)
            if context is not None:
                captured["contexts"].append(context)
            await real_operation_close(page, context)

        async def observe_close(tasks, browser, playwright):
            captured["browser"] = browser
            await real_close(tasks, browser, playwright)

        urls = [self.fixture.url(f"/cancel-{i}?delay=1") for i in range(4)]
        with (patch.object(async_reader, "_close_batch", side_effect=observe_close),
              patch.object(async_reader, "_close_operation", side_effect=observe_operation_close)):
            task = asyncio.create_task(self.reader(urls, concurrency=2).read_batch(urls))
            async with asyncio.timeout(10):
                while len(self.fixture.requests) < 2:
                    await asyncio.sleep(0.01)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertFalse(captured["browser"].is_connected())
        self.assertEqual(captured["browser"].contexts, [])
        self.assertEqual(len(captured["contexts"]), 2)
        self.assertEqual(len(captured["pages"]), 2)
        self.assertIsNot(captured["contexts"][0], captured["contexts"][1])
        self.assertTrue(all(context.pages == [] for context in captured["contexts"]))
        self.assertTrue(all(page.is_closed() for page in captured["pages"]))
        self.assertLessEqual(len(self.fixture.requests), 2)


def fake_runtime():
    """Small async API doubles for failures hard to trigger reliably in Chrome."""
    page = SimpleNamespace(
        main_frame=object(), close=AsyncMock(), goto=AsyncMock(return_value=SimpleNamespace(status=200)),
        title=AsyncMock(return_value="Test"),
        locator=Mock(return_value=SimpleNamespace(inner_text=AsyncMock(return_value="Body"))),
    )
    context = SimpleNamespace(
        new_page=AsyncMock(return_value=page), route=AsyncMock(), close=AsyncMock(),
        set_default_timeout=Mock(), set_default_navigation_timeout=Mock(),
    )
    browser = SimpleNamespace(new_context=AsyncMock(return_value=context), close=AsyncMock())
    playwright = SimpleNamespace(
        chromium=SimpleNamespace(launch=AsyncMock(return_value=browser)), stop=AsyncMock()
    )
    manager = SimpleNamespace(start=AsyncMock(return_value=playwright))
    return manager, playwright, browser, context, page


class AsyncReaderLifecycleTests(unittest.IsolatedAsyncioTestCase):
    url = "http://127.0.0.1:8000/page"

    def setUp(self):
        self.reader = AsyncBatchReader(URLPolicy([self.url]))
        self.manager, self.playwright, self.browser, self.context, self.page = fake_runtime()
        patcher = patch("browser.async_reader.async_playwright", return_value=self.manager)
        self.factory = patcher.start()
        self.addCleanup(patcher.stop)

    def assert_closed(self):
        self.page.close.assert_awaited_once()
        self.context.close.assert_awaited_once()
        self.browser.close.assert_awaited_once()
        self.playwright.stop.assert_awaited_once()

    async def test_success_closes_all_resources_and_launches_once(self):
        result = (await self.reader.read_batch([self.url]))[0]
        self.assertTrue(result.success)
        self.playwright.chromium.launch.assert_awaited_once_with(**browser_launch_options())
        self.assert_closed()

    async def test_navigation_failure_closes_all_resources(self):
        self.page.goto.side_effect = PlaywrightError("private credentials")
        result = (await self.reader.read_batch([self.url]))[0]
        self.assertEqual(result.error.code, "browser_error")
        self.assertNotIn("private", result.error.message)
        self.assert_closed()

    async def test_page_creation_failure_still_closes_context(self):
        self.context.new_page.side_effect = PlaywrightError("private")
        result = (await self.reader.read_batch([self.url]))[0]
        self.assertEqual(result.error.code, "browser_error")
        self.page.close.assert_not_awaited()
        self.context.close.assert_awaited_once()
        self.browser.close.assert_awaited_once()
        self.playwright.stop.assert_awaited_once()

    async def test_launch_failure_stops_driver_and_sanitizes_error(self):
        self.playwright.chromium.launch.side_effect = PlaywrightError("private local path")
        with self.assertRaises(BatchReaderError) as caught:
            await self.reader.read_batch([self.url])
        self.assertNotIn("private", str(caught.exception))
        self.playwright.stop.assert_awaited_once()

    async def test_page_close_failure_still_closes_enclosing_resources(self):
        self.page.close.side_effect = PlaywrightError("private")
        result = (await self.reader.read_batch([self.url]))[0]
        self.assertEqual(result.error.code, "browser_error")
        self.assert_closed()

    async def test_browser_close_failure_still_stops_driver(self):
        self.browser.close.side_effect = PlaywrightError("private")
        with self.assertRaises(BatchReaderError) as caught:
            await self.reader.read_batch([self.url])
        self.assertNotIn("private", str(caught.exception))
        self.assert_closed()

    async def test_operation_timeout_during_extraction_closes_all_resources(self):
        async def blocked_read():
            await asyncio.Event().wait()

        self.page.locator.return_value.inner_text.side_effect = blocked_read
        self.reader.operation_timeout_ms = 50
        result = (await self.reader.read_batch([self.url]))[0]
        self.assertEqual(result.error.code, "timeout")
        self.assertEqual(result.http_status, 200)
        self.assert_closed()

    async def test_repeated_cancellation_waits_for_cleanup(self):
        navigating = asyncio.Event()
        closing = asyncio.Event()
        release_close = asyncio.Event()

        async def blocked_goto(*args, **kwargs):
            navigating.set()
            await asyncio.Event().wait()

        async def blocked_close():
            closing.set()
            await release_close.wait()

        self.page.goto.side_effect = blocked_goto
        self.page.close.side_effect = blocked_close
        task = asyncio.create_task(self.reader.read_batch([self.url]))
        await asyncio.wait_for(navigating.wait(), 2)
        task.cancel()
        await asyncio.wait_for(closing.wait(), 2)
        task.cancel()
        await asyncio.sleep(0)
        self.assertFalse(task.done())
        release_close.set()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, 2)
        self.assert_closed()

    async def test_empty_and_all_denied_batches_do_not_start_browser(self):
        self.assertEqual(await self.reader.read_batch([]), [])
        results = await self.reader.read_batch(["file:///private"])
        self.assertEqual(results[0].error.code, "unauthorized_url")
        self.factory.assert_not_called()

    async def test_invalid_input_fails_before_browser_start(self):
        for value in (self.url, [None]):
            with self.assertRaises(TypeError):
                await self.reader.read_batch(value)
        self.factory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
