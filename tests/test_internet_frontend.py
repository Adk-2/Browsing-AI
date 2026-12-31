"""Real frontend/HTTP with explicit provider doubles: regression, not acceptance."""

import tempfile
import unittest
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from api.web import DIST, create_web_app
from browser.runtime import browser_launch_options
from research.internet import InternetResearchService
from tests.test_internet_research import CONFIG, ModelDouble, QUESTION, ReaderDouble, SearchDouble
from tests.web_server import web_server


@unittest.skipUnless((DIST / "index.html").is_file(), "Build frontend first")
class InternetFrontendTests(unittest.TestCase):
    def test_review_precedes_fetch_and_synthesis_and_partial_result_is_visible(self):
        with tempfile.TemporaryDirectory() as temporary, sync_playwright() as playwright:
            app = create_web_app(Path(temporary) / "history.sqlite3")
            search, model = SearchDouble(), ModelDouble()
            app.state.internet_research = InternetResearchService(CONFIG, search_factory=lambda key: search,
                reader_factory=ReaderDouble, client_factory=lambda **kwargs: model)
            with web_server(app) as base:
                browser = playwright.chromium.launch(**browser_launch_options())
                try:
                    page = browser.new_page(viewport={"width": 1100, "height": 900})
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(base)
                    page.get_by_label("Research mode", exact=True).select_option("internet")
                    page.get_by_label("Internet research question", exact=True).fill(QUESTION)
                    button = page.get_by_role("button", name="Search for sources", exact=True)
                    expect(button).to_be_disabled()
                    page.get_by_label("Activate live research.", exact=False).check()
                    with page.expect_response(lambda r: r.url.endswith("/research/internet/search")):
                        button.click()
                    expect(page.get_by_role("heading", name="Review candidate sources")).to_be_visible()
                    self.assertEqual(search.calls, 1)
                    self.assertEqual(model.calls, 0)
                    page.get_by_label("Source 1", exact=True).check()
                    page.get_by_label("Source 2", exact=True).check()
                    page.get_by_label("I reviewed these sources", exact=False).check()
                    with page.expect_response(lambda r: r.url.endswith("/research/internet/answer")):
                        page.get_by_role("button", name="Fetch approved sources and answer").click()
                    expect(page.get_by_role("heading", name="Synthesized answer")).to_be_visible()
                    expect(page.get_by_text("AI can assist with reasoning.", exact=True)).to_be_visible()
                    expect(page.get_by_role("alert")).to_contain_text("access restricted")
                    page.get_by_text("Supporting evidence for claim 1", exact=True).click()
                    expect(page.locator(".research-claim blockquote")).to_contain_text("Artificial intelligence")
                    expect(page.locator(".research-claim a")).to_have_attribute("href", "https://source1.example/article")
                    expect(page.get_by_role("button", name="Fetch approved sources and answer")).to_be_disabled()
                    self.assertEqual(model.calls, 1)
                    page.set_viewport_size({"width": 390, "height": 844})
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    self.assertEqual(errors, [])
                finally:
                    browser.close()


if __name__ == "__main__":
    unittest.main()
