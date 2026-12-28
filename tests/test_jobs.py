"""Condition/event-based job tests; no browser, LLM or arbitrary timing sleeps."""

import os
import queue
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

from agent.progress import ProgressNotice, notify
from api.jobs import JobConfig, JobError, JobManager
from api.main import create_app
from api.service import EXECUTION_LOCK, ServiceError


class ControlledService:
    def __init__(self):
        self.started = queue.Queue()
        self.release = threading.Event()
        self.calls = []
        self.failures = {}
        self.guard = threading.Lock()
        self.active = self.peak = 0

    def execute(self, query, *, observer):
        with self.guard:
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.calls.append((query, threading.get_ident()))
        task_id = str(uuid4())
        observer(ProgressNotice(kind="task_created", task_id=task_id))
        self.started.put(query)
        try:
            if query == "hold" and not self.release.wait(10):
                raise RuntimeError("Controlled service was not released")
            if query in self.failures:
                raise self.failures[query]
            observer(ProgressNotice(kind="action_finished", task_id=task_id,
                                    iteration=1, tool_name="fill", success=True))
            return SimpleNamespace(task_id=task_id)
        finally:
            with self.guard:
                self.active -= 1


class JobManagerTests(unittest.TestCase):
    def setUp(self):
        self.service = ControlledService()
        self.manager = JobManager(self.service, JobConfig(max_queue_size=2))
        self.manager.start()
        self.addCleanup(self.close_manager)

    def close_manager(self):
        self.service.release.set()
        self.manager.stop()

    def hold_worker(self):
        job = self.manager.submit("hold")
        self.assertEqual(self.service.started.get(timeout=3), "hold")
        self.assertEqual(self.manager.get(job.job_id).state, "running")
        return job

    def test_unique_ids_lifecycle_fifo_and_one_execution_thread(self):
        first = self.hold_worker()
        second = self.manager.submit("second")
        third = self.manager.submit("third")
        self.assertEqual(second.state, "queued")
        self.assertEqual(len({first.job_id, second.job_id, third.job_id}), 3)
        self.service.release.set()
        for job in (first, second, third):
            result = self.manager.wait_for_state(job.job_id)
            self.assertEqual(result.state, "completed")
            self.assertIsNotNone(result.task_id)
            self.assertLessEqual(result.created_at, result.started_at)
            self.assertLessEqual(result.started_at, result.finished_at)
        self.assertEqual([query for query, thread in self.service.calls], ["hold", "second", "third"])
        self.assertEqual(self.service.peak, 1)
        self.assertEqual({thread for query, thread in self.service.calls}, {self.manager._thread.ident})
        self.assertNotEqual(self.manager._thread.ident, threading.get_ident())

    def test_capacity_cancellation_frees_slot_and_drops_query(self):
        first = self.hold_worker()
        second = self.manager.submit("PRIVATE_QUERY")
        third = self.manager.submit("third")
        with self.assertRaises(JobError) as caught:
            self.manager.submit("excess")
        self.assertEqual(caught.exception.code, "queue_full")
        cancelled = self.manager.cancel(second.job_id)
        self.assertEqual(cancelled.state, "cancelled")
        self.assertIsNone(cancelled.task_id)
        self.assertIsNone(self.manager._jobs[str(second.job_id)].query)
        fourth = self.manager.submit("fourth")
        self.manager.cancel(third.job_id)
        self.service.release.set()
        self.manager.wait_for_state(fourth.job_id)
        self.assertEqual([q for q, t in self.service.calls], ["hold", "fourth"])
        self.assertIsNone(self.manager._jobs[str(first.job_id)].query)
        self.assertIsNone(self.manager._jobs[str(fourth.job_id)].query)

    def test_running_terminal_and_duplicate_cancel_conflict(self):
        first = self.hold_worker()
        for job_id in (first.job_id,):
            with self.assertRaises(JobError) as caught:
                self.manager.cancel(job_id)
            self.assertEqual(caught.exception.code, "job_not_queued")
        second = self.manager.submit("second")
        self.manager.cancel(second.job_id)
        with self.assertRaises(JobError):
            self.manager.cancel(second.job_id)
        self.service.release.set()
        self.manager.wait_for_state(first.job_id)
        with self.assertRaises(JobError):
            self.manager.cancel(first.job_id)

    def test_worker_recovers_from_service_errors_exceptions_and_system_exit(self):
        self.service.failures = {"denied": ServiceError("task_failed"),
                                 "broken": RuntimeError("SECRET_EXCEPTION"),
                                 "exit": SystemExit("SECRET_EXIT")}
        for query, error_code in (("denied", "task_failed"), ("broken", "internal_error"),
                                  ("exit", "internal_error")):
            with self.subTest(query=query):
                job = self.manager.submit(query)
                result = self.manager.wait_for_state(job.job_id)
                self.assertEqual(result.state, "failed")
                self.assertEqual(result.error_code, error_code)
                self.assertIsNotNone(result.task_id)  # Captured before the exception.
                self.assertNotIn("SECRET", result.model_dump_json())
                self.assertTrue(self.manager.worker_alive)
        job = self.manager.submit("recovered")
        self.assertEqual(self.manager.wait_for_state(job.job_id).state, "completed")

    def test_shutdown_cancels_waiting_and_joins_running_job(self):
        first = self.hold_worker()
        second = self.manager.submit("PRIVATE_PENDING")
        stopped = threading.Event()
        shutdown = threading.Thread(target=lambda: (self.manager.stop(), stopped.set()))
        shutdown.start()
        try:
            result = self.manager.wait_for_state(second.job_id, {"cancelled"})
            self.assertEqual(result.state, "cancelled")
            self.assertIsNone(self.manager._jobs[str(second.job_id)].query)
            self.assertFalse(stopped.is_set())
            with self.assertRaises(JobError) as caught:
                self.manager.submit("after shutdown")
            self.assertEqual(caught.exception.code, "worker_unavailable")
        finally:
            self.service.release.set()
            shutdown.join(timeout=5)
        self.assertTrue(stopped.is_set())
        self.assertFalse(self.manager.worker_alive)
        self.assertEqual(self.manager.get(first.job_id).state, "completed")

    def test_metadata_and_event_retention_are_bounded(self):
        self.close_manager()
        self.manager = JobManager(self.service, JobConfig(
            max_queue_size=1, max_retained_jobs=2, event_history_size=2,
        ))
        self.manager.start()
        ids = []
        for index in range(5):
            job = self.manager.submit(f"query{index}")
            self.manager.wait_for_state(job.job_id)
            ids.append(job.job_id)
        self.assertEqual(len(self.manager._jobs), 2)
        with self.assertRaises(JobError) as caught:
            self.manager.get(ids[0])
        self.assertEqual(caught.exception.code, "job_not_found")
        last = self.manager._jobs[str(ids[-1])]
        self.assertEqual(len(last.events), 2)
        self.assertEqual(last.events[-1].kind, "completed")
        self.assertGreater(last.events[0].event_id, 1)

    def test_cancel_and_worker_claim_are_mutually_exclusive(self):
        first = self.hold_worker()
        second = self.manager.submit("racing")
        barrier = threading.Barrier(2)
        result = []

        def cancel():
            barrier.wait(timeout=3)
            try:
                result.append(self.manager.cancel(second.job_id).state)
            except JobError as error:
                result.append(error.code)

        thread = threading.Thread(target=cancel)
        thread.start()
        barrier.wait(timeout=3)
        self.service.release.set()
        thread.join(timeout=3)
        final = self.manager.wait_for_state(second.job_id)
        self.manager.wait_for_state(first.job_id)
        count = sum(query == "racing" for query, tid in self.service.calls)
        self.assertIn(result[0], {"cancelled", "job_not_queued"})
        self.assertEqual(count, 0 if final.state == "cancelled" else 1)

    def test_start_is_owned_idempotently_and_never_resumes_stopped_manager(self):
        self.assertFalse(self.manager.start())
        self.close_manager()
        self.assertFalse(self.manager.worker_alive)
        with self.assertRaises(RuntimeError):
            self.manager.start()

    def test_limits_and_environment_are_validated(self):
        for options in ({"max_queue_size": 0}, {"max_queue_size": True},
                        {"event_history_size": 1}, {"max_retained_jobs": 2},
                        {"heartbeat_seconds": float("inf")}, {"max_streams": 0}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                JobConfig(**options)
        with patch.dict(os.environ, {"BROWSING_AI_QUEUE_SIZE": "2"}):
            self.assertEqual(JobConfig.from_environment().max_queue_size, 2)
        with patch.dict(os.environ, {"BROWSING_AI_QUEUE_SIZE": "SECRET"}):
            with self.assertRaises(ValueError) as caught:
                JobConfig.from_environment()
            self.assertNotIn("SECRET", str(caught.exception))

    def test_observer_failures_are_sanitized_and_isolated(self):
        observer = Mock(side_effect=RuntimeError("SECRET"))
        with self.assertLogs("agent.progress", level="WARNING") as output:
            notify(observer, ProgressNotice(kind="model_request", iteration=1))
        self.assertNotIn("SECRET", " ".join(output.output))
        with self.assertRaises(ValueError):
            ProgressNotice(kind="model_request", query="SECRET")


class JobHTTPTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "jobs.sqlite3"
        self.app = create_app(self.path, model_mode="offline", job_config=JobConfig(max_queue_size=1))
        self.service = ControlledService()
        self.manager = self.app.state.job_manager
        self.manager.service = self.service
        self.client = self.enterContext(TestClient(
            self.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50100),
        ))
        self.addCleanup(self.service.release.set)

    def submit(self, query="hold"):
        response = self.client.post("/jobs", json={"query": query})
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["state"], "queued")
        self.assertEqual(response.headers["location"], f"/jobs/{response.json()['job_id']}")
        return response.json()["job_id"]

    def test_submission_capacity_status_cancellation_and_conflicts(self):
        first = self.submit()
        self.assertEqual(self.service.started.get(timeout=3), "hold")
        second = self.submit("PRIVATE_PENDING")
        excess = self.client.post("/jobs", json={"query": "excess"})
        self.assertEqual(excess.status_code, 429)
        self.assertEqual(excess.headers["retry-after"], "1")
        self.assertEqual(self.client.get(f"/jobs/{first}").json()["state"], "running")
        self.assertEqual(self.client.post(f"/jobs/{first}/cancel").status_code, 409)
        cancelled = self.client.post(f"/jobs/{second}/cancel")
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.json()["state"], "cancelled")
        self.assertNotIn("PRIVATE", cancelled.text)
        self.assertEqual(self.client.post(f"/jobs/{second}/cancel").status_code, 409)
        third = self.submit("third")
        self.service.release.set()
        self.manager.wait_for_state(third)
        self.assertEqual(self.client.post(f"/jobs/{first}/cancel").status_code, 409)

    def test_validation_local_boundary_unknown_ids_and_worker_readiness(self):
        for payload in ({}, {"query": "https://SECRET.invalid"}, {"query": "ok", "goal": "SECRET"}):
            response = self.client.post("/jobs", json=payload)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("SECRET", response.text)
        self.assertEqual(self.client.post("/jobs", content="{}",
                                          headers={"Content-Type": "text/plain"}).status_code, 415)
        self.assertEqual(self.client.post("/jobs", json={"query": "ok"},
                                          headers={"Origin": "https://SECRET.invalid"}).status_code, 403)
        for path in (f"/jobs/{uuid4()}", f"/jobs/{uuid4()}/events"):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.post(f"/jobs/{uuid4()}/cancel").status_code, 404)
        self.assertEqual(self.client.get("/jobs/SECRET").status_code, 422)
        self.manager.stop()
        self.assertEqual(self.client.post("/jobs", json={"query": "ok"}).status_code, 503)

    def test_terminal_stream_order_reconnect_and_no_sensitive_data(self):
        job_id = self.submit("SECRET_QUERY")
        terminal = self.manager.wait_for_state(job_id)
        response = self.client.get(f"/jobs/{job_id}/events")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        ids = [int(line[4:]) for line in response.text.splitlines() if line.startswith("id: ")]
        self.assertEqual(ids, list(range(1, terminal.last_event_id + 1)))
        self.assertIn("event: completed", response.text)
        self.assertNotIn("SECRET", response.text)
        self.assertNotIn("arguments", response.text)
        replay = self.client.get(f"/jobs/{job_id}/events", headers={"Last-Event-ID": "2"})
        replay_ids = [int(line[4:]) for line in replay.text.splitlines() if line.startswith("id: ")]
        self.assertEqual(replay_ids, ids[2:])
        caught_up = self.client.get(f"/jobs/{job_id}/events",
                                    headers={"Last-Event-ID": str(terminal.last_event_id)})
        self.assertEqual(caught_up.status_code, 204)
        self.assertEqual(self.manager.stream_count, 0)

    def test_invalid_event_cursors_are_sanitized(self):
        job_id = self.submit("quick")
        self.manager.wait_for_state(job_id)
        for cursor, status in (("SECRET", 422), ("-1", 422), ("9" * 21, 422), ("999", 409)):
            response = self.client.get(f"/jobs/{job_id}/events", headers={"Last-Event-ID": cursor})
            self.assertEqual(response.status_code, status)
            self.assertNotIn("SECRET", response.text)

    def test_lifecycle_shutdown_and_restart_forgets_jobs_not_tasks(self):
        job_id = self.submit("quick")
        self.manager.wait_for_state(job_id)
        self.assertTrue(self.manager.worker_alive)
        # New app has a new empty manager, not a resumption of old in-memory work.
        new_app = create_app(self.path, model_mode="offline")
        self.assertFalse(new_app.state.job_manager.worker_alive)
        with TestClient(new_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50101)) as client:
            self.assertTrue(new_app.state.job_manager.worker_alive)
            self.assertEqual(client.get(f"/jobs/{job_id}").status_code, 404)
            self.assertEqual(client.get("/health").status_code, 200)
        self.assertFalse(new_app.state.job_manager.worker_alive)

    def test_real_offline_background_run_preserves_task_history_and_lock(self):
        from api import service as service_module

        real_playwright = service_module.sync_playwright
        resource_threads = []

        @contextmanager
        def tracked_playwright():
            resource_threads.append(threading.get_ident())
            with real_playwright() as playwright:
                yield playwright
            resource_threads.append(threading.get_ident())

        self.manager.service = self.app.state.task_service
        with (patch("api.service.LLMClient", side_effect=AssertionError("No live calls")),
              patch("api.service.sync_playwright", side_effect=tracked_playwright)):
            job_id = self.submit("PRIVATE_QUERY_11")
            result = self.manager.wait_for_state(job_id, timeout=20)
        self.assertEqual(result.state, "completed")
        self.assertEqual(resource_threads, [self.manager._thread.ident] * 2)
        task = self.client.get(f"/tasks/{result.task_id}")
        self.assertEqual(task.status_code, 200)
        self.assertEqual(task.json()["status"], "completed")
        actions = self.client.get(f"/tasks/{result.task_id}/actions")
        self.assertEqual([a["tool_name"] for a in actions.json()["items"]], ["fill", "click"])
        trace = self.client.get(f"/jobs/{job_id}/events").text
        for kind in ("browser_ready", "task_created", "model_request", "action_finished",
                     "observation_ready", "completion_verified", "task_finished", "resources_closed"):
            self.assertIn(f"event: {kind}\n", trace)
        for value in ("PRIVATE_QUERY_11", "Results for:", "arguments", "reasoning", "api_key"):
            self.assertNotIn(value, trace + task.text + actions.text)
        self.assertFalse(EXECUTION_LOCK.locked())
        new_app = create_app(self.path, model_mode="offline")
        with TestClient(new_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50102)) as restarted:
            self.assertEqual(restarted.get(f"/jobs/{job_id}").status_code, 404)
            self.assertEqual(restarted.get(f"/tasks/{result.task_id}").json()["status"], "completed")

    def test_expired_reconnect_returns_410_and_fresh_client_gets_retained_tail(self):
        self.manager.config = JobConfig(max_queue_size=1, event_history_size=2)
        job_id = self.submit("quick")
        result = self.manager.wait_for_state(job_id)
        expired = self.client.get(f"/jobs/{job_id}/events", headers={"Last-Event-ID": "0"})
        self.assertEqual(expired.status_code, 410)
        self.assertEqual(expired.json()["error"]["code"], "events_expired")
        fresh = self.client.get(f"/jobs/{job_id}/events")
        ids = [int(line[4:]) for line in fresh.text.splitlines() if line.startswith("id: ")]
        self.assertEqual(ids, [result.last_event_id - 1, result.last_event_id])
        self.assertEqual(self.manager.stream_count, 0)

    def test_background_failure_retains_persistent_task_id_and_worker_recovers(self):
        self.manager.service = self.app.state.task_service
        client = Mock()
        client.chat.side_effect = RuntimeError("SECRET_MODEL_DIAGNOSTIC")
        self.app.state.task_service.client_factory = lambda query: client
        job_id = self.submit("failure")
        result = self.manager.wait_for_state(job_id, timeout=20)
        self.assertEqual(result.state, "failed")
        self.assertEqual(result.error_code, "internal_error")
        self.assertIsNotNone(result.task_id)
        task = self.client.get(f"/tasks/{result.task_id}")
        self.assertEqual(task.json()["status"], "failed")
        stream = self.client.get(f"/jobs/{job_id}/events")
        self.assertNotIn("SECRET", stream.text + task.text)
        self.assertIn("event: failed", stream.text)
        self.app.state.task_service.client_factory = None
        second = self.submit("recovered")
        self.assertEqual(self.manager.wait_for_state(second, timeout=20).state, "completed")

    def test_legacy_task_route_and_background_worker_share_execution_lock(self):
        from api.service import OfflineModel

        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        self.manager.service = self.app.state.task_service

        class HeldModel(OfflineModel):
            def chat(self, **kwargs):
                started.set()
                if not release.wait(10):
                    raise RuntimeError("Model gate timed out")
                return super().chat(**kwargs)

        self.app.state.task_service.client_factory = HeldModel
        first = self.submit("running")
        try:
            self.assertTrue(started.wait(10))
            self.assertEqual(self.client.post("/tasks", json={"query": "legacy"}).status_code, 409)
            self.assertTrue(self.client.get("/health").json()["task_active"])
            queued = self.submit("queued")
            self.assertEqual(self.client.post(f"/jobs/{queued}/cancel").status_code, 200)
        finally:
            release.set()
        self.assertEqual(self.manager.wait_for_state(first, timeout=20).state, "completed")


if __name__ == "__main__":
    unittest.main()
