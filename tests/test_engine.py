from browser.runtime import browser_launch_options

import unittest
from pathlib import Path
from urllib.parse import urljoin
from unittest.mock import Mock

from playwright.sync_api import (
    Error,
    TimeoutError as PlaywrightTimeoutError,
    expect,
    sync_playwright,
)

from browser import BrowserEngine


TEST_PAGE = Path(__file__).parent / "fixtures" / "interaction_demo.html"


class BrowserEngineInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(**browser_launch_options())

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self) -> None:
        self.context = self.browser.new_context()
        self.page = self.context.new_page()
        self.engine = BrowserEngine(self.page)
        self.page.goto(TEST_PAGE.resolve().as_uri())

    def tearDown(self) -> None:
        self.context.close()

    def test_fill_and_click_reach_expected_state(self) -> None:
        self.assertTrue(self.engine.fill("#search-input", "CSS selector"))
        self.assertTrue(self.engine.click("#search-button"))

        expect(self.page.get_by_role("status")).to_have_text(
            "Results for: CSS selector"
        )

    def test_semantic_and_placeholder_selectors_work(self) -> None:
        self.assertTrue(
            self.engine.fill("placeholder=Search the local demo", "Playwright")
        )
        self.assertTrue(self.engine.click('role=button[name="Search"]'))

        expect(self.page.get_by_role("status")).to_have_text("Results for: Playwright")

    def test_get_links_returns_text_and_absolute_urls(self) -> None:
        links = self.engine.get_links()

        self.assertEqual(
            links,
            [
                {
                    "text": "Guide",
                    "url": urljoin(TEST_PAGE.resolve().as_uri(), "guide.html"),
                },
                {
                    "text": "About this demo",
                    "url": urljoin(TEST_PAGE.resolve().as_uri(), "about.html"),
                },
            ],
        )

    def test_action_timeouts_return_false(self) -> None:
        page = Mock()
        page.locator.return_value.click.side_effect = PlaywrightTimeoutError("click")
        page.locator.return_value.fill.side_effect = PlaywrightTimeoutError("fill")
        engine = BrowserEngine(page)

        self.assertFalse(engine.click("#missing"))
        self.assertFalse(engine.fill("#missing", "text"))

    def test_invalid_selector_raises_playwright_error(self) -> None:
        with self.assertRaises(Error):
            self.engine.click("css=[")


if __name__ == "__main__":
    unittest.main()
