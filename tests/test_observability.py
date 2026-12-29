"""Actual HTTP/job diagnostics and pure-ASGI streaming/privacy regression checks."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from fastapi.testclient import TestClient

from api.observability import ObservabilityMiddleware, Telemetry
from api.web import create_web_app
from browser.runtime import browser_launch_options


class ObservabilityTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.app = create_web_app(Path(temporary) / "history.sqlite3")
        self.client = self.enterContext(TestClient(self.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)))
        self.telemetry = self.app.state.telemetry
        self.enterContext(patch("api.service.LLMClient", side_effect=AssertionError("Live generation forbidden")))

    def test_generated_correlation_does_not_echo_untrusted_headers_or_paths(self):
        response = self.client.get("/PRIVATE_PATH?token=PRIVATE_QUERY", headers={"X-Request-ID": "PRIVATE_HEADER"})
        self.assertEqual(response.status_code, 404)
        correlation = response.headers["x-request-id"]
        self.assertEqual(str(UUID(correlation)), correlation)
        records = json.dumps(list(self.telemetry.records))
        self.assertNotIn("PRIVATE_", records)
        record = self.telemetry.records[-1]
        self.assertEqual(record["route"], "unknown")
        self.assertEqual(record["status"], 404)
        self.assertEqual(record["request_id"], correlation)
        self.assertGreaterEqual(record["duration_seconds"], record["first_byte_seconds"])

    def test_fixed_cardinality_and_bounded_log_retention(self):
        for index in range(300):
            self.client.get(f"/PRIVATE_{index}")
        metrics = self.telemetry.snapshot()
        self.assertEqual(len(metrics["requests"]), 1)
        self.assertEqual(metrics["retained_log_records"], 256)
        self.assertEqual(metrics["requests"][0]["count"], 300)
        self.assertEqual(sum(metrics["requests"][0]["buckets"]), 300)
        self.assertNotIn("request_id", json.dumps(metrics))
        self.assertNotIn("PRIVATE", json.dumps(metrics))

    def test_research_stages_reuse_trace_without_recording_evidence_or_question(self):
        response = self.client.post("/research/query", json={"question": "battery backup"})
        self.assertEqual(response.json()["result"]["status"], "completed")
        metrics = self.client.get("/diagnostics/metrics").json()
        self.assertTrue({"ingest", "retrieve", "prepare_context", "construct_answer", "validate_output", "finalize"}
                        <= {row["node"] for row in metrics["research"]})
        records = json.dumps(list(self.telemetry.records))
        for private in ("battery backup", "forty minutes", "power handbook", "127.0.0.1:8081"):
            self.assertNotIn(private, records)
        stages = [row for row in self.telemetry.records if row["event"] == "research_stage"]
        self.assertTrue(all(row["request_id"] == response.headers["x-request-id"] for row in stages))
        self.assertEqual(metrics["model_usage"]["research_offline"], {"requests": 0, "tokens": 0})

    def test_research_failure_records_only_fixed_codes(self):
        with patch("api.research.ResearchWorkflow", side_effect=RuntimeError("PRIVATE_FAILURE")):
            response = self.client.post("/research/query", json={"question": "PRIVATE_QUESTION"})
        self.assertEqual(response.status_code, 503)
        self.assertTrue(any(row.get("outcome") == "error" for row in self.telemetry.records))
        self.assertNotIn("PRIVATE", json.dumps(list(self.telemetry.records)))

    def test_actual_browser_job_correlation_duration_and_zero_tokens(self):
        response = self.client.post("/jobs", json={"query": "PRIVATE_JOB_QUERY"})
        job = response.json()["job_id"]
        result = self.app.state.job_manager.wait_for_state(job, timeout=20)
        self.assertEqual(result.state, "completed")
        streamed = self.client.get(f"/jobs/{job}/events")
        self.assertIn("event: resources_closed", streamed.text)
        records = list(self.telemetry.records)
        queued = next(row for row in records if row["event"] == "job_queued")
        finished = next(row for row in records if row["event"] == "job_finished")
        self.assertEqual(queued["request_id"], response.headers["x-request-id"])
        self.assertEqual(finished["request_id"], queued["request_id"])
        self.assertEqual(finished["job_id"], job)
        self.assertEqual(finished["task_id"], str(result.task_id))
        self.assertGreater(finished["duration_seconds"], 0)
        self.assertGreaterEqual(finished["duration_seconds"], finished["running_seconds"])
        self.assertEqual(self.telemetry.snapshot()["model_usage"]["offline"], {"requests": 2, "tokens": 0})
        self.assertNotIn("PRIVATE", json.dumps(records))

    def test_readiness_is_lightweight_and_enforces_local_boundary(self):
        with patch("api.service.sync_playwright") as browser:
            response = self.client.get("/diagnostics/ready")
        self.assertEqual(response.status_code, 200)
        browser.assert_not_called()
        self.assertTrue(response.json()["ready"])
        self.assertEqual(self.client.get("/diagnostics/metrics", headers={"Origin": "https://attacker.invalid"}).status_code, 403)
        self.assertEqual(self.client.get("/diagnostics/ready", headers={"Host": "bridge.invalid", "X-Forwarded-Host": "localhost"}).status_code, 403)

    def test_non_loopback_peer_is_denied_even_with_forwarded_loopback(self):
        with TestClient(self.app, base_url="http://127.0.0.1", client=("172.18.0.2", 50001)) as remote:
            self.assertEqual(remote.get("/health", headers={"X-Forwarded-For": "127.0.0.1"}).status_code, 403)

    def test_browser_selection_is_trusted_and_fail_closed(self):
        with patch.dict("os.environ", {"WEBWEAVER_BROWSER": "chromium"}):
            self.assertEqual(browser_launch_options(), {"headless": True})
        with patch.dict("os.environ", {"WEBWEAVER_BROWSER": "chrome"}):
            self.assertEqual(browser_launch_options(), {"channel": "chrome", "headless": True})
        with patch.dict("os.environ", {"WEBWEAVER_BROWSER": "PRIVATE_EXECUTABLE"}):
            with self.assertRaises(ValueError) as error:
                browser_launch_options()
        self.assertNotIn("PRIVATE", str(error.exception))


class StreamingObservabilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_asgi_forwards_first_frame_before_stream_finishes(self):
        first, release = asyncio.Event(), asyncio.Event()
        telemetry = Telemetry()
        messages = []

        async def application(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"event: heartbeat\ndata: {}\n\n", "more_body": True})
            await release.wait()
            await send({"type": "http.response.body", "body": b"", "more_body": False})

        async def send(message):
            messages.append(message)
            if message["type"] == "http.response.body":
                first.set()

        task = asyncio.create_task(ObservabilityMiddleware(application, telemetry)(
            {"type": "http", "method": "GET", "path": "/jobs/00000000-0000-0000-0000-000000000000/events"}, None, send))
        await asyncio.wait_for(first.wait(), 2)
        self.assertFalse(task.done())
        self.assertEqual(telemetry.snapshot()["requests"], [])
        self.assertEqual(messages[1]["body"], b"event: heartbeat\ndata: {}\n\n")
        release.set()
        await task
        self.assertEqual(telemetry.snapshot()["requests"][0]["count"], 1)
        self.assertTrue(telemetry.records[-1]["complete"])
