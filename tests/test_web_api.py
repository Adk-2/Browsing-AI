"""Research boundary, isolation and resource tests. No paid generation or public fetches."""

import asyncio
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.research import ResearchRequest, WebResearchService, finish_worker, load_public_policy
from api.service import OfflineModel, ServiceError
from api.web import DIST, create_web_app
from public_research.policy import PublicPolicy


class WebAPITests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(temporary) / "history.sqlite3"
        self.app = create_web_app(self.path)
        self.client = self.enterContext(TestClient(self.app, base_url="http://127.0.0.1",
                                                 client=("127.0.0.1", 50000)))
        self.llm = self.enterContext(patch("api.service.LLMClient", side_effect=AssertionError("No live model")))

    def test_collections_are_approved_and_metadata_only(self):
        data = self.client.get("/research/collections").json()
        self.assertFalse(data["generation_enabled"])
        self.assertEqual([c["id"] for c in data["collections"]], ["station-fixtures"])
        self.assertEqual(len(data["collections"][0]["sources"]), 14)
        self.assertEqual(self.client.get("/tasks").json()["items"], [])
        self.llm.assert_not_called()

    def test_actual_workflow_quote_citation_and_ephemeral_cleanup(self):
        directories = []
        original = tempfile.TemporaryDirectory

        def tracked(*args, **kwargs):
            temporary = original(*args, **kwargs)
            directories.append(Path(temporary.name))
            return temporary

        with patch("api.research.TemporaryDirectory", side_effect=tracked):
            response = self.client.post("/research/query", json={"question": "What is the battery backup?"})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        result = data["result"]
        self.assertTrue(data["ephemeral"])
        self.assertEqual(data["mode"], "offline_fixture")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["model_calls"], 0)
        self.assertEqual(result["answer"]["quotes"][0]["text"],
                         "Battery backup provides forty minutes of operation when mains electricity fails.")
        self.assertEqual(result["answer"]["quotes"][0]["citation_ids"], [result["references"][0]["citation_id"]])
        self.assertEqual(result["references"][0]["source_id"], "power")
        self.assertEqual(result["structural_validation"], "passed")
        self.assertTrue(directories)
        self.assertTrue(all(not path.exists() for path in directories))
        self.assertEqual(self.client.get("/tasks").json()["items"], [])
        self.llm.assert_not_called()

    def test_abstention_is_not_empty_success(self):
        response = self.client.post("/research/query", json={"question": "lunar launch code"})
        result = response.json()["result"]
        self.assertEqual(result["status"], "abstained")
        self.assertTrue(result["answer"]["abstained"])
        self.assertEqual(result["answer"]["quotes"], [])

    def test_request_schema_rejects_untrusted_configuration(self):
        for payload in ({}, {"question": " "}, {"question": 42}, {"question": "a" * 1001},
                        {"question": "a\nsecret"}, {"question": "a", "url": "https://secret.example"},
                        {"question": "a", "corpus_path": "private.sqlite3"},
                        {"question": "a", "generation_enabled": True},
                        {"question": "a", "collection_id": "private"},
                        {"question": "a", "allow_public_fetch": "true"}):
            with self.subTest(payload=payload):
                response = self.client.post("/research/query", json=payload)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn("secret", response.text)
                self.assertEqual(response.json()["error"]["code"], "invalid_request")

    def test_media_type_body_limits_and_same_origin(self):
        self.assertEqual(self.client.post("/research/query", content='{}').status_code, 415)
        self.assertEqual(self.client.post("/research/query", content='x' * 4097,
                                         headers={"Content-Type": "application/json"}).status_code, 413)
        self.assertEqual(self.client.post("/research/query", json={"question": "battery"},
                                         headers={"Origin": "https://attacker.example"}).status_code, 403)
        self.assertEqual(self.client.get("/research/collections", headers={"Host": "attacker.example"}).status_code, 403)

    def test_public_collection_disabled_and_consent_is_separate(self):
        self.assertEqual(self.client.post("/research/query", json={"question": "battery",
                         "collection_id": "approved-public", "allow_public_fetch": True}).status_code, 404)
        self.assertEqual(self.client.post("/research/query", json={"question": "battery",
                         "allow_public_fetch": True}).status_code, 422)
        policy = PublicPolicy({"docs": "https://www.python-httpx.org/advanced/timeouts/"}, restrictions_reviewed=True)
        self.app.state.web_research = WebResearchService(policy)
        self.assertEqual(len(self.client.get("/research/collections").json()["collections"]), 2)
        with patch("public_research.reader.PublicHTTPReader") as reader:
            response = self.client.post("/research/query", json={"question": "timeout", "collection_id": "approved-public"})
        self.assertEqual(response.status_code, 422)
        reader.assert_not_called()

    def test_busy_and_failure_are_sanitized_and_unlock(self):
        service = self.app.state.web_research
        service.busy.acquire()
        try:
            self.assertEqual(self.client.post("/research/query", json={"question": "battery"}).status_code, 429)
        finally:
            service.busy.release()
        with patch("api.research.ResearchWorkflow", side_effect=RuntimeError("SECRET_CREDENTIAL")):
            response = self.client.post("/research/query", json={"question": "battery"})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("SECRET", response.text)
        self.assertFalse(service.busy.locked())

    def test_web_forces_offline_even_with_live_environment(self):
        with patch.dict("os.environ", {"BROWSING_AI_MODEL_MODE": "live"}):
            app = create_web_app(self.path)
        self.assertEqual(app.state.task_service.model_mode, "offline")
        self.assertIsInstance(app.state.task_service._client("fixture"), OfflineModel)
        self.assertEqual(self.client.get("/health").json()["model_mode"], "offline")
        self.llm.assert_not_called()

    def test_static_routes_preserve_api_404s_and_security_headers(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200 if (DIST / "index.html").is_file() else 503)
        self.assertIn("script-src 'self'", response.headers["content-security-policy"])
        self.assertIn("frame-ancestors 'none'", response.headers["content-security-policy"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        for path in ("/jobs/not-an-id", "/tasks/not-an-id", "/research/unknown", "/unknown", "/assets/missing.js"):
            self.assertNotIn("<html", self.client.get(path).text.lower())


class WebGrantTests(unittest.TestCase):
    def test_trusted_file_validation_fails_closed(self):
        self.assertIsNone(load_public_policy(None))
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "grants.json"
            for data in ({}, {"sources": {"docs": "http://127.0.0.1/"}, "restrictions_reviewed": True},
                         {"sources": {"docs": "https://www.python-httpx.org/"}, "restrictions_reviewed": False},
                         {"sources": {}, "restrictions_reviewed": True},
                         {"sources": {}, "restrictions_reviewed": True, "private": "SECRET"}):
                path.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Invalid trusted web source-grants file"):
                    load_public_policy(path)
            path.write_text(json.dumps({"restrictions_reviewed": True,
                                       "sources": {"docs": "https://www.python-httpx.org/"}}), encoding="utf-8")
            self.assertEqual(load_public_policy(path).sources[0].source_id, "docs")


class WebCancellationTests(unittest.IsolatedAsyncioTestCase):
    async def test_worker_finishes_before_cancelled_request_releases_resources(self):
        entered, release, closed = threading.Event(), threading.Event(), threading.Event()

        def work():
            with tempfile.TemporaryDirectory(prefix="web-test-") as temporary:
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("Worker not released")
                self.assertTrue(Path(temporary).is_dir())
            closed.set()

        task = asyncio.create_task(finish_worker(work))
        await asyncio.to_thread(entered.wait, 3)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        self.assertFalse(task.done())
        release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(closed.is_set())

    async def test_public_failed_fetch_cleans_isolated_session(self):
        from public_research.models import FetchResult
        from public_research.reader import PublicHTTPReader
        from public_research.session import PublicResearchSession

        policy = PublicPolicy({"docs": "https://www.python-httpx.org/"}, restrictions_reviewed=True)
        service = WebResearchService(policy)
        paths = []
        original = PublicResearchSession.__enter__

        def enter(session):
            result = original(session)
            paths.append(session.store.path)
            return result

        async def failed(reader, urls):
            return [FetchResult(url=urls[0], success=False)]

        with patch.object(PublicHTTPReader, "read_batch", failed), patch.object(PublicResearchSession, "__enter__", enter):
            with self.assertRaisesRegex(ServiceError, "public_fetch_failed"):
                await service.run(ResearchRequest(question="timeout", collection_id="approved-public", allow_public_fetch=True))
        self.assertTrue(paths)
        self.assertTrue(all(not path.parent.exists() for path in paths))
        self.assertFalse(service.busy.locked())

    async def test_public_success_uses_real_ingestion_and_workflow(self):
        from public_research.models import FetchResult
        from public_research.reader import PublicHTTPReader

        policy = PublicPolicy({"docs": "https://www.python-httpx.org/"}, restrictions_reviewed=True)

        async def captured(reader, urls):
            return [FetchResult(url=urls[0], source_id="docs", success=True,
                                title="Public test document", content="Battery backup provides forty minutes of operation.")]

        # Only the upstream public read is a stub. Storage, graph, citations and cleanup are real.
        with patch.object(PublicHTTPReader, "read_batch", captured):
            result = await WebResearchService(policy).run(ResearchRequest(
                question="battery backup", collection_id="approved-public", allow_public_fetch=True))
        self.assertEqual(result.mode, "live_public")
        self.assertEqual(result.result.status, "completed")
        self.assertEqual(result.result.references[0].source_url, policy.sources[0].url)
        self.assertEqual(result.result.model_calls, 0)
