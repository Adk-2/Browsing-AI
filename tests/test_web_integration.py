"""Production React against real loopback HTTP, SQLite, job SSE and Chrome.

No HTTP responses or progress events are mocked. Explicit failure/data injections
and a gate around the real offline model are identified in their individual tests.
"""

from browser.runtime import browser_launch_options

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch

import httpx
from playwright.sync_api import expect, sync_playwright

from agent import AgentState
from api.service import OfflineModel
from api.web import DIST, create_web_app
from knowledge.fixtures import corpus_documents
from tests.web_server import DisconnectOnce, web_server


ROOT = Path(__file__).resolve().parent.parent
SCREENSHOTS = Path(os.getenv("WEBWEAVER_SCREENSHOT_DIR", str(ROOT / "diagnostics")))


@unittest.skipUnless((DIST / "index.html").is_file(), "Build frontend first: cd frontend; npm ci; npm run build")
class WebIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        SCREENSHOTS.mkdir(parents=True, exist_ok=True)
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(**browser_launch_options())

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.app = create_web_app(Path(temporary) / "history.sqlite3")
        self.network = DisconnectOnce(self.app)
        self.base = self.enterContext(web_server(self.network))
        self.http = self.enterContext(httpx.Client(base_url=self.base, trust_env=False, timeout=30))
        self.llm = self.enterContext(patch("api.service.LLMClient", side_effect=AssertionError("Live model forbidden")))
        self.context = self.browser.new_context(viewport={"width": 1440, "height": 1000}, reduced_motion="reduce")
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.page.set_default_timeout(15000)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.requests = []
        self.page.on("request", lambda request: self.requests.append((request.url, request.headers)))
        self.page.goto(self.base)
        expect(self.page.get_by_text("Local server connected", exact=True)).to_be_visible()

    def tearDown(self):
        self.llm.assert_not_called()
        self.assertEqual(self.errors, [])

    def research(self, question):
        self.page.get_by_label("Research question", exact=True).fill(question)
        with self.page.expect_response(lambda response: response.url.endswith("/research/query")) as response:
            self.page.get_by_role("button", name="Run research", exact=True).click()
        return response.value.json()

    def queue(self, query):
        self.page.get_by_label("Fixture search query").fill(query)
        with self.page.expect_response(lambda response: response.url.endswith("/jobs") and response.request.method == "POST") as response:
            self.page.get_by_role("button", name="Queue task", exact=True).click()
        self.assertEqual(response.value.status, 202)
        return response.value.json()["job_id"]

    def job(self, job_id):
        return self.page.get_by_role("article", name=f"Job {job_id}", exact=True)

    def no_overflow(self):
        self.assertTrue(self.page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))

    def screenshot(self, name):
        self.page.evaluate("window.scrollTo(0, 0)")
        self.page.screenshot(path=str(SCREENSHOTS / name), full_page=True, animations="disabled")

    def test_research_submission_actual_citations_abstention_and_desktop(self):
        response = self.research("What is the battery backup?")
        self.assertEqual(response["result"]["model_calls"], 0)
        expect(self.page.locator("blockquote")).to_have_text(response["result"]["answer"]["quotes"][0]["text"])
        self.page.get_by_text("Harbor station power handbook ↗ citation details", exact=True).click()
        expect(self.page.locator(".citation")).to_contain_text(response["result"]["references"][0]["citation_id"])
        expect(self.page.locator(".citation")).to_contain_text("http://127.0.0.1:8081/power")
        expect(self.page.get_by_text("Offline fixture-based research", exact=True)).to_be_visible()
        self.no_overflow()
        self.screenshot("milestone-18-desktop.png")
        self.assertEqual(self.http.get("/tasks").json()["items"], [])
        response = self.research("lunar launch code")
        self.assertEqual(response["result"]["status"], "abstained")
        expect(self.page.get_by_text("Not enough supported evidence", exact=True)).to_be_visible()
        self.assertEqual(self.page.locator("blockquote").count(), 0)
        self.page.get_by_role("button", name="Clear result", exact=True).click()
        expect(self.page.get_by_text("Good research starts with a source.", exact=True)).to_be_visible()

    def test_narrow_layout_keyboard_and_actual_research(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.keyboard.press("Tab")
        expect(self.page.get_by_role("link", name="Skip to workspace")).to_be_focused()
        self.page.keyboard.press("Enter")
        self.research("battery backup")
        expect(self.page.locator("blockquote")).to_contain_text("forty minutes")
        self.no_overflow()
        self.screenshot("milestone-18-mobile.png")
        for section in ("Browser tasks", "Task history", "Research workspace"):
            self.page.get_by_role("button", name=section, exact=True).click()
            self.no_overflow()
        for width in (320, 768, 1024):
            self.page.set_viewport_size({"width": width, "height": 844})
            self.no_overflow()

    def test_actual_job_sse_progress_terminal_history_and_session_recovery(self):
        self.page.get_by_role("button", name="Browser tasks", exact=True).click()
        job_id = self.queue("Browser integration")
        card = self.job(job_id)
        expect(card.get_by_text("completed", exact=True).first).to_be_visible(timeout=30000)
        expect(card.get_by_text("Progress: finished", exact=True)).to_be_visible()
        snapshot = self.http.get(f"/jobs/{job_id}").json()
        self.assertEqual(snapshot["state"], "completed")
        raw = self.http.get(f"/jobs/{job_id}/events").text
        frames = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith("data: ")]
        events = [event for event in frames if "event_id" in event]
        self.assertEqual([int(text) for text in card.locator(".event-number").all_text_contents()], [event["event_id"] for event in events])
        self.assertIn("browser_ready", [event["kind"] for event in events])
        self.assertIn("action_finished", [event["kind"] for event in events])
        self.assertIn("resources_closed", [event["kind"] for event in events])
        self.screenshot("milestone-18-jobs.png")
        self.page.reload()
        self.page.get_by_role("button", name="Browser tasks", exact=True).click()
        expect(self.job(job_id).get_by_text("Progress: finished", exact=True)).to_be_visible()
        self.page.get_by_role("button", name="Task history", exact=True).click()
        expect(self.page.locator(".history-list")).to_contain_text("Search [REDACTED]")
        self.assertNotIn("Browser integration", self.page.locator(".history-list").inner_text())
        self.page.get_by_role("button", name=f"View actions for {snapshot['task_id']}").click()
        expect(self.page.locator(".action-list")).to_contain_text("fill")
        expect(self.page.locator(".action-list")).to_contain_text("click")
        self.assertEqual(self.http.get(f"/tasks/{snapshot['task_id']}").json()["token_usage"]["total_tokens"], 0)

    def gate_real_model(self):
        entered, release = threading.Event(), threading.Event()
        original = OfflineModel.chat

        def gated(model, **kwargs):
            if model.calls == 0:
                entered.set()
                if not release.wait(30):
                    raise RuntimeError("Real offline execution gate timed out")
            return original(model, **kwargs)

        self.enterContext(patch.object(OfflineModel, "chat", gated))
        # Release before the HTTP server's shutdown cleanup joins the real worker.
        self.addCleanup(release.set)
        return entered, release

    def test_running_sse_disconnect_reconnect_with_last_event_id(self):
        entered, release = self.gate_real_model()
        self.network.drop_kind = "model_request"
        self.page.get_by_role("button", name="Browser tasks", exact=True).click()
        job_id = self.queue("Reconnect integration")
        self.assertTrue(entered.wait(15))
        card = self.job(job_id)
        expect(card.get_by_text("model request", exact=True)).to_be_visible()
        self.assertTrue(self.network.dropped.wait(3))
        self.context.set_offline(True)
        expect(card.get_by_text("Progress: reconnecting", exact=True)).to_be_visible()
        self.context.set_offline(False)
        expect(card.get_by_text("Progress: connected", exact=True)).to_be_visible()
        self.assertTrue(any(url.endswith(f"/jobs/{job_id}/events") and "last-event-id" in headers for url, headers in self.requests))
        release.set()
        expect(card.get_by_text("Progress: finished", exact=True)).to_be_visible(timeout=30000)
        numbers = card.locator(".event-number").all_text_contents()
        self.assertEqual(len(numbers), len(set(numbers)))
        self.assertEqual(self.http.get(f"/jobs/{job_id}").json()["state"], "completed")

    def test_expired_sse_replays_actual_retained_tail(self):
        entered, release = self.gate_real_model()
        manager = self.app.state.job_manager
        manager.config = replace(manager.config, event_history_size=2)
        self.network.drop_kind = "model_request"
        responses = []
        self.page.on("response", lambda response: responses.append((response.url, response.status)))
        self.page.get_by_role("button", name="Browser tasks", exact=True).click()
        job_id = self.queue("Expired actual progress")
        self.assertTrue(entered.wait(15))
        card = self.job(job_id)
        expect(card.get_by_text("model request", exact=True)).to_be_visible()
        self.context.set_offline(True)
        expect(card.get_by_text("Progress: reconnecting", exact=True)).to_be_visible()
        release.set()
        manager.wait_for_state(job_id, timeout=30)
        self.context.set_offline(False)
        expect(card.get_by_text("Progress: finished", exact=True)).to_be_visible(timeout=30000)
        expect(card.get_by_text("Older progress expired. Showing the retained event history.", exact=True)).to_be_visible()
        self.assertTrue(any(url.endswith(f"/jobs/{job_id}/events") and status == 410 for url, status in responses))
        self.assertEqual(card.locator(".event-number").count(), 2)
        self.assertEqual(manager.stream_count, 0)

    def test_real_queued_job_cancellation(self):
        entered, release = self.gate_real_model()
        self.page.get_by_role("button", name="Browser tasks", exact=True).click()
        running = self.queue("Hold actual browser")
        self.assertTrue(entered.wait(15))
        queued = self.queue("Cancel pending search")
        card = self.job(queued)
        expect(card.get_by_text("queued", exact=True).first).to_be_visible()
        card.get_by_role("button", name="Cancel queued task").click()
        expect(card.get_by_text("cancelled", exact=True).first).to_be_visible()
        self.assertEqual(self.http.get(f"/jobs/{queued}").json()["state"], "cancelled")
        self.assertIsNone(self.http.get(f"/jobs/{queued}").json()["task_id"])
        release.set()
        expect(self.job(running).get_by_text("Progress: finished", exact=True)).to_be_visible(timeout=30000)

    def test_history_pagination_actions_and_sanitized_metadata(self):
        repository = self.app.state.task_service.repository()
        ids = []
        for index in range(7):
            task_id = repository.create_task(f"Search for PRIVATE_HISTORY_{index}")
            ids.append(task_id)
            for step in range(7):
                action_id = repository.begin_action(task_id, step, "fill", {"text": "PRIVATE_ARGUMENT", "selector": "#search-input"})
                repository.finish_action(action_id, "succeeded")
            repository.finish_task(task_id, AgentState(goal="Search for PRIVATE_HISTORY", task_status="completed"))
        self.page.get_by_role("button", name="Task history", exact=True).click()
        expect(self.page.locator(".history-list > li")).to_have_count(5)
        first = self.http.get("/tasks?limit=5&offset=0").json()
        self.assertEqual(first["next_offset"], 5)
        self.page.get_by_role("button", name=f"View actions for {first['items'][0]['task_id']}").click()
        expect(self.page.locator(".action-list > li")).to_have_count(5)
        self.page.get_by_role("button", name="Next actions", exact=True).click()
        expect(self.page.locator(".action-list > li")).to_have_count(2)
        self.page.get_by_role("button", name="Previous actions", exact=True).click()
        expect(self.page.locator(".action-list > li")).to_have_count(5)
        self.screenshot("milestone-18-history.png")
        self.page.get_by_role("button", name="Next page", exact=True).click()
        expect(self.page.locator(".history-list > li")).to_have_count(2)
        expect(self.page.get_by_text("Page 2", exact=True)).to_be_visible()
        expect(self.page.get_by_role("button", name="Next page", exact=True)).to_be_disabled()
        second_ids = self.page.locator(".history-list code").all_text_contents()
        self.assertEqual(second_ids, [item["task_id"] for item in self.http.get("/tasks?limit=5&offset=5").json()["items"]])
        self.assertNotIn("PRIVATE_", self.page.locator(".history").inner_text())
        self.page.get_by_role("button", name="Previous page", exact=True).click()
        expect(self.page.locator(".history-list > li")).to_have_count(5)
        self.assertEqual(len(set(ids)), 7)

    def test_actual_http_errors_empty_states_and_failed_job(self):
        self.page.get_by_role("button", name="Task history", exact=True).click()
        expect(self.page.get_by_text("No browser tasks recorded", exact=True)).to_be_visible()
        self.page.get_by_role("button", name="Research workspace", exact=True).click()
        self.app.state.web_research.busy.acquire()
        try:
            result = self.research("battery backup")
            self.assertEqual(result["error"]["code"], "research_busy")
            expect(self.page.get_by_role("alert")).to_contain_text("Another research request is active")
        finally:
            self.app.state.web_research.busy.release()
        self.research("battery backup")
        expect(self.page.locator("blockquote")).to_be_visible()
        self.page.get_by_role("button", name="Browser tasks", exact=True).click()
        with patch.object(OfflineModel, "chat", side_effect=RuntimeError("SECRET_BACKEND_FAILURE")):
            job_id = self.queue("Failure integration")
            expect(self.job(job_id).get_by_text("Progress: finished", exact=True)).to_be_visible(timeout=30000)
        expect(self.job(job_id).get_by_role("alert")).to_contain_text("Task failed")
        self.assertEqual(self.http.get(f"/jobs/{job_id}").json()["state"], "failed")
        self.assertNotIn("SECRET_BACKEND_FAILURE", self.page.locator("body").inner_text())
        # Real network disconnection, without intercepting or fulfilling any API response.
        self.context.set_offline(True)
        self.page.get_by_role("button", name="Research workspace", exact=True).click()
        self.research_offline()
        self.context.set_offline(False)
        self.research("battery backup")
        expect(self.page.locator("blockquote")).to_be_visible()

    def research_offline(self):
        self.page.get_by_label("Research question", exact=True).fill("battery backup")
        self.page.get_by_role("button", name="Run research", exact=True).click()
        expect(self.page.get_by_role("alert")).to_contain_text("Connection unavailable")

    def test_hostile_content_is_plain_text_through_actual_workflow(self):
        hostile = 'Hostile evidence includes <img src=x onerror="window[\'pwned\']=1"> and <script>window["pwned"]=1</script> as inert text.'
        documents = corpus_documents() + [{"source_id": "hostile", "title": '<svg onload="window[\'pwned\']=1">Hostile title</svg>', "text": hostile}]
        with patch("api.research.corpus_documents", return_value=documents):
            result = self.research("hostile evidence")
        self.assertEqual(result["result"]["status"], "completed")
        expect(self.page.locator("blockquote")).to_have_text(hostile)
        self.assertEqual(self.page.locator(".results img, .results script, .results svg, .results iframe").count(), 0)
        self.assertIsNone(self.page.evaluate("window.pwned"))
        self.assertTrue(all(url.startswith(self.base) for url, headers in self.requests))
        expect(self.page.locator(".citation summary")).to_contain_text('<svg onload=')

    def test_public_collection_requires_visible_consent_and_handles_real_http_failure(self):
        from public_research.models import FetchResult
        from public_research.policy import PublicPolicy
        from public_research.reader import PublicHTTPReader

        self.app.state.web_research.public_policy = PublicPolicy(
            {"docs": "https://www.python-httpx.org/advanced/timeouts/"}, restrictions_reviewed=True)
        self.page.reload()
        self.page.get_by_label("Research question", exact=True).fill("default timeout")
        self.page.get_by_label("Source collection", exact=True).select_option("approved-public")
        expect(self.page.get_by_role("button", name="Run research", exact=True)).to_be_disabled()
        expect(self.page.get_by_text("Live public collection", exact=True)).to_be_visible()
        self.page.get_by_role("checkbox").check()

        async def upstream_failure(reader, urls):
            # The upstream public fetch is deliberately stubbed; local HTTP remains real.
            return [FetchResult(url=urls[0], success=False)]

        with patch.object(PublicHTTPReader, "read_batch", upstream_failure):
            result = self.research("default timeout")
        self.assertEqual(result["error"]["code"], "public_fetch_failed")
        expect(self.page.get_by_role("alert")).to_contain_text("could not be fetched completely")
        self.page.get_by_label("Source collection", exact=True).select_option("station-fixtures")
        self.research("battery backup")
        expect(self.page.get_by_text("Offline fixture-based research", exact=True)).to_be_visible()


if __name__ == "__main__":
    unittest.main()
