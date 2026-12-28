"""Local API tests: temporary SQLite, scripted model output, no paid calls."""

import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from playwright.sync_api import Error as PlaywrightError

from agent import AgentState
from api.main import create_app
from api.service import EXECUTION_LOCK, OfflineModel, TaskService, authorize_fixture_request
from agent.controller import DEFAULT_ALLOWED_URL
from llm import LLMClient, LLMConfigurationError, LLMResponse
from memory import Database, MemoryDatabaseError, MemoryRepository


class APITestCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "api.sqlite3"
        self.repository = MemoryRepository(Database(self.path))
        self.app = create_app(self.path, model_mode="offline")
        self.client = self.enterContext(TestClient(
            self.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000),
        ))
        # Any accidental live-client creation fails the test before a network call.
        self.live_client = self.enterContext(patch(
            "api.service.LLMClient", side_effect=AssertionError("Live model must not be created")
        ))

    def seed_task(self, goal="Search for private query", status="completed"):
        task_id = self.repository.create_task(goal)
        self.repository.finish_task(task_id, AgentState(goal=goal, task_status=status))
        return task_id


class APIEndpointTests(APITestCase):
    def test_health_does_not_create_browser_or_live_client(self):
        with patch("api.service.sync_playwright") as browser:
            response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "model_mode": "offline", "task_active": False})
        browser.assert_not_called()
        self.live_client.assert_not_called()
        self.assertEqual(self.repository.list_tasks(), [])

    def test_valid_task_runs_real_browser_and_retrieves_metadata(self):
        secret = "PRIVATE_QUERY_731"
        response = self.client.post("/tasks", json={"query": secret})
        self.assertEqual(response.status_code, 201, response.text)
        task = response.json()
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["goal"], "Search [REDACTED]")
        self.assertEqual(task["api_calls"], 2)
        self.assertEqual(task["token_usage"]["total_tokens"], 0)
        self.assertIsNotNone(task["finished_at"])
        task_id = task["task_id"]
        self.assertEqual(response.headers["location"], f"/tasks/{task_id}")
        self.assertEqual(self.client.get(response.headers["location"]).json(), task)
        actions = self.client.get(f"/tasks/{task_id}/actions")
        self.assertEqual(actions.status_code, 200)
        self.assertEqual([a["tool_name"] for a in actions.json()["items"]], ["fill", "click"])
        self.assertTrue(all(a["execution_status"] == "succeeded" for a in actions.json()["items"]))
        for output in (response.text, actions.text, self.client.get("/tasks").text):
            self.assertNotIn(secret, output)
            self.assertNotIn("Results for:", output)
            self.assertNotIn("arguments", output)
            self.assertNotIn("observations", output)
        self.assertNotIn(secret.encode(), self.path.read_bytes())
        self.live_client.assert_not_called()

    def test_invalid_request_values_and_extra_fields_are_sanitized(self):
        payloads = [{}, {"query": ""}, {"query": " "}, {"query": None}, {"query": 42},
                    {"query": True}, {"query": "x" * 201}, {"query": "https://secret.example/"},
                    {"query": "query\nsecret"}, {"query": "command; private"},
                    {"query": "good", "goal": "private"}, {"query": "good", "url": "private"},
                    {"query": "good", "max_api_calls": 900}, {"query": "good", "model": "private"}]
        with patch("api.service.sync_playwright") as browser:
            for payload in payloads:
                with self.subTest(payload=payload):
                    response = self.client.post("/tasks", json=payload)
                    self.assertEqual(response.status_code, 422, response.text)
                    self.assertEqual(response.json()["error"]["code"], "invalid_request")
                    self.assertNotIn("private", response.text)
            browser.assert_not_called()
        self.assertEqual(self.repository.list_tasks(), [])

    def test_malformed_json_and_non_json_content(self):
        response = self.client.post("/tasks", content='{"query": "private',
                                    headers={"Content-Type": "application/json"})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("private", response.text)
        response = self.client.post("/tasks", content='{"query": "private"}',
                                    headers={"Content-Type": "text/plain"})
        self.assertEqual(response.status_code, 415)
        self.assertEqual(self.repository.list_tasks(), [])

    def test_request_body_limit_also_applies_to_chunked_input(self):
        def chunks():
            yield b'{"query":"'
            yield b"x" * 4100
            yield b'"}'

        with patch.object(self.app.state.task_service, "execute") as execute:
            response = self.client.post("/tasks", content=chunks(),
                                        headers={"Content-Type": "application/json"})
        self.assertEqual(response.status_code, 413)
        execute.assert_not_called()

    def test_task_history_pagination_and_empty_page(self):
        ids = [self.seed_task() for _ in range(5)]
        expected = [row["task_id"] for row in self.repository.list_tasks()]
        found = []
        for offset, next_offset in ((0, 2), (2, 4), (4, None)):
            response = self.client.get("/tasks", params={"limit": 2, "offset": offset})
            self.assertEqual(response.status_code, 200)
            page = response.json()
            self.assertEqual(page["limit"], 2)
            self.assertEqual(page["offset"], offset)
            self.assertEqual(page["next_offset"], next_offset)
            found.extend(item["task_id"] for item in page["items"])
        self.assertEqual(found, expected)
        self.assertEqual(set(found), set(ids))
        self.assertEqual(self.client.get("/tasks?offset=20").json()["items"], [])
        self.assertEqual(self.client.get("/tasks?offset=20").json()["next_offset"], None)

    def test_action_history_is_paginated_and_omits_arguments(self):
        task_id = self.seed_task()
        for index in range(3):
            action_id = self.repository.begin_action(task_id, index + 1, "fill", {"text": "private"})
            self.repository.finish_action(action_id, "succeeded")
        first = self.client.get(f"/tasks/{task_id}/actions?limit=2").json()
        second = self.client.get(f"/tasks/{task_id}/actions?limit=2&offset=2").json()
        self.assertEqual([a["iteration"] for a in first["items"]], [1, 2])
        self.assertEqual(first["next_offset"], 2)
        self.assertEqual([a["iteration"] for a in second["items"]], [3])
        self.assertIsNone(second["next_offset"])
        self.assertTrue(all("arguments" not in a for a in first["items"] + second["items"]))
        empty_task = self.seed_task()
        self.assertEqual(self.client.get(f"/tasks/{empty_task}/actions").json()["items"], [])

    def test_unknown_uuid_is_404_and_malformed_id_is_422(self):
        for suffix in ("", "/actions"):
            self.assertEqual(self.client.get(f"/tasks/{uuid4()}{suffix}").status_code, 404)
            invalid = self.client.get(f"/tasks/private-invalid{suffix}")
            self.assertEqual(invalid.status_code, 422)
            self.assertNotIn("private-invalid", invalid.text)

    def test_pagination_bounds(self):
        task_id = self.seed_task()
        for path in ("/tasks", f"/tasks/{task_id}/actions"):
            for query in ("limit=0", "limit=101", "limit=-1", "offset=-1",
                          "offset=100001", "offset=private"):
                with self.subTest(path=path, query=query):
                    response = self.client.get(f"{path}?{query}")
                    self.assertEqual(response.status_code, 422)
                    self.assertNotIn("private", response.text)

    def test_public_projection_rechecks_stored_data_and_never_returns_results(self):
        secret = "SECRET_RECORD_VALUE_917"
        task_id = self.seed_task("Search for " + secret)
        action_id = self.repository.begin_action(task_id, 1, "fill", {"text": secret})
        self.repository.finish_action(action_id, "failed", secret)
        # Simulate an older/untrusted database with raw fields. Public projection
        # must still omit arguments/results and recheck the goal label.
        with self.repository.database.transaction() as connection:
            connection.execute("UPDATE tasks SET goal = ?, final_result = ?, token_usage = ? WHERE task_id = ?",
                               (secret, secret, json.dumps({secret: secret}), task_id))
            connection.execute("UPDATE actions SET arguments = ? WHERE action_id = ?", (secret, action_id))
        for path in ("/tasks", f"/tasks/{task_id}", f"/tasks/{task_id}/actions"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertNotIn(secret, response.text)
            self.assertNotIn("final_result", response.text)
            self.assertNotIn("arguments", response.text)

    def test_agent_false_completion_returns_failure_and_persists_history(self):
        client = Mock()
        client.chat.return_value = LLMResponse("TASK_COMPLETE private", (), {}, 0)
        self.app.state.task_service.client_factory = lambda query: client
        response = self.client.post("/tasks", json={"query": "Milestone 10"})
        self.assertEqual(response.status_code, 502, response.text)
        error = response.json()["error"]
        self.assertEqual(error["code"], "task_failed")
        self.assertIsNotNone(error["task_id"])
        history = self.client.get(f"/tasks/{error['task_id']}").json()
        self.assertEqual(history["status"], "failed")
        self.assertNotIn("private", response.text)
        client.close.assert_called_once()
        self.assertFalse(EXECUTION_LOCK.locked())

    def test_storage_failure_is_503_and_does_not_echo_error(self):
        with patch.object(self.app.state.task_service, "repository",
                          side_effect=MemoryDatabaseError("private path and credential")):
            for method, path in (("get", "/health"), ("get", "/tasks"),
                                 ("get", f"/tasks/{uuid4()}"),
                                 ("get", f"/tasks/{uuid4()}/actions"), ("post", "/tasks")):
                response = (self.client.post(path, json={"query": "safe"}) if method == "post"
                            else self.client.get(path))
                self.assertEqual(response.status_code, 503)
                self.assertNotIn("private", response.text)
        self.assertFalse(EXECUTION_LOCK.locked())

    def test_host_origin_and_method_rejection_are_sanitized(self):
        for headers in ({"Host": "private.example"}, {"Origin": "https://private.example"},
                        {"Host": "127.0.0.1.private.example"}, {"Origin": "null"}):
            response = self.client.get("/health", headers=headers)
            self.assertEqual(response.status_code, 403)
            self.assertNotIn("private", response.text)
        self.assertEqual(self.client.get("/health", headers={"Origin": "http://127.0.0.1"}).status_code, 200)
        self.assertEqual(self.client.get("/health", headers={"Host": "localhost:8000"}).status_code, 200)
        self.assertEqual(self.client.get("/private-unknown").status_code, 404)
        response = self.client.delete("/tasks")
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.json()["error"]["code"], "method_not_allowed")

    def test_unexpected_read_error_is_sanitized(self):
        with patch.object(self.app.state.task_service, "list_tasks", side_effect=RuntimeError("private")):
            response = self.client.get("/tasks")
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("private", response.text)

    def test_nonlocal_peer_is_rejected_even_with_a_local_host_header(self):
        with TestClient(self.app, base_url="http://127.0.0.1", client=("198.51.100.1", 50000)) as remote:
            response = remote.post("/tasks", json={"query": "Milestone 10"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.repository.list_tasks(), [])


class APIConcurrencyTests(APITestCase):
    def test_process_lock_rejects_overlap_while_history_remains_available(self):
        started = threading.Event()
        release = threading.Event()

        class BlockingModel(OfflineModel):
            def chat(self, **kwargs):
                started.set()
                if not release.wait(15):
                    raise RuntimeError("test model wait timed out")
                return super().chat(**kwargs)

        self.app.state.task_service.client_factory = BlockingModel
        with ThreadPoolExecutor(max_workers=1) as executor:
            first = executor.submit(self.client.post, "/tasks", json={"query": "Milestone 10"})
            try:
                self.assertTrue(started.wait(15))
                rejected = self.client.post("/tasks", json={"query": "second"})
                self.assertEqual(rejected.status_code, 409)
                self.assertEqual(rejected.headers["retry-after"], "1")
                self.assertTrue(self.client.get("/health").json()["task_active"])
                history = self.client.get("/tasks").json()["items"]
                self.assertEqual(len(history), 1)
                self.assertEqual(history[0]["status"], "running")
                # A second app/service in the same process shares the same gate.
                other_app = create_app(self.path, model_mode="offline")
                with TestClient(other_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50001)) as other:
                    self.assertEqual(other.post("/tasks", json={"query": "third"}).status_code, 409)
            finally:
                release.set()
            self.assertEqual(first.result(timeout=20).status_code, 201)
        self.assertFalse(self.client.get("/health").json()["task_active"])


class RecordingRuntime:
    """Log thread identity and injected failures without any real browser objects."""

    def __init__(self, repository, failure=None):
        self.repository = repository
        self.failure = failure
        self.events = []
        self.page = SimpleNamespace(goto=lambda *a, **kw: self.record("goto"),
                                    close=lambda: self.record("page.close"))
        self.browser = SimpleNamespace(new_context=self.new_context,
                                       close=lambda: self.record("browser.close"))
        self.client = SimpleNamespace(close=lambda: self.record("client.close"))

    def record(self, name):
        self.events.append((name, threading.get_ident()))
        if name == self.failure:
            if name == "run":
                raise RuntimeError("private execution details")
            raise PlaywrightError("private browser path")

    def launch(self, **kwargs):
        self.record("launch")
        return self.browser

    @contextmanager
    def playwright(self):
        self.record("start")
        try:
            yield SimpleNamespace(chromium=SimpleNamespace(launch=self.launch))
        finally:
            self.record("stop")

    @contextmanager
    def new_context(self, **kwargs):
        self.record("context.create")
        try:
            yield SimpleNamespace(new_page=self.new_page,
                                  route=lambda *args: self.record("route"))
        finally:
            self.record("context.close")

    def new_page(self):
        self.record("page.create")
        return self.page

    def controller(self, client, dispatcher, **kwargs):
        self.record("controller.create")
        # The service must retain all controller defaults, including permissions.
        if set(kwargs) != {"memory_repository"}:
            raise AssertionError("Controller safety defaults were overridden")

        def run(goal):
            self.record("run")
            task_id = self.repository.create_task(goal)
            state = AgentState(goal=goal, task_id=task_id, task_status="completed")
            self.repository.finish_task(task_id, state)
            return state

        return SimpleNamespace(run=run)


class APIResourceTests(APITestCase):
    def invoke(self, runtime):
        self.app.state.task_service.client_factory = lambda query: runtime.client
        with (patch("api.service.sync_playwright", side_effect=runtime.playwright),
              patch("api.service.AgentController", side_effect=runtime.controller)):
            return self.client.post("/tasks", json={"query": "Milestone 10"})

    def test_entire_browser_lifecycle_stays_in_one_worker_thread(self):
        runtime = RecordingRuntime(self.repository)
        response = self.invoke(runtime)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(len({thread for name, thread in runtime.events}), 1)
        self.assertNotEqual(runtime.events[0][1], threading.get_ident())
        names = [name for name, thread in runtime.events]
        self.assertEqual(names[-5:], ["client.close", "page.close", "context.close", "browser.close", "stop"])

    def test_failures_close_owned_resources_and_always_release_lock(self):
        for failure in ("launch", "context.create", "page.create", "goto", "run",
                        "client.close", "page.close", "context.close", "browser.close"):
            with self.subTest(failure=failure):
                runtime = RecordingRuntime(self.repository, failure)
                response = self.invoke(runtime)
                self.assertEqual(response.status_code, 500 if failure == "run" else 503, response.text)
                self.assertNotIn("private", response.text)
                names = [name for name, thread in runtime.events]
                self.assertIn("stop", names)
                if failure != "launch":
                    self.assertIn("browser.close", names)
                if failure not in {"launch", "context.create"}:
                    self.assertIn("context.close", names)
                if failure not in {"launch", "context.create", "page.create"}:
                    self.assertIn("page.close", names)
                self.assertEqual(len({thread for name, thread in runtime.events}), 1)
                self.assertFalse(EXECUTION_LOCK.locked())

    def test_request_guard_allows_only_the_existing_fixture(self):
        for url in (DEFAULT_ALLOWED_URL, "https://private.example/", "file:///private"):
            route = Mock()
            route.request.url = url
            authorize_fixture_request(route)
            if url == DEFAULT_ALLOWED_URL:
                route.continue_.assert_called_once()
                route.abort.assert_not_called()
            else:
                route.abort.assert_called_once()
                route.continue_.assert_not_called()

    def test_offline_default_is_independent_of_existing_groq_credentials(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "private", "GROQ_MODEL": "openai/gpt-oss-20b"}):
            with patch.dict(os.environ, {}, clear=False):
                values = dict(os.environ)
                values.pop("BROWSING_AI_MODEL_MODE", None)
                with patch.dict(os.environ, values, clear=True):
                    service = TaskService(self.path)
                    self.assertIsInstance(service._client("safe"), OfflineModel)
        self.live_client.assert_not_called()

    def test_live_mode_requires_explicit_setting_and_closes_http_transport(self):
        with patch("api.service.LLMClient") as factory:
            service = TaskService(self.path, model_mode="live")
            service._client("safe")
            factory.assert_called_once_with(model="openai/gpt-oss-20b")
        with self.assertRaises(ValueError):
            TaskService(self.path, model_mode="invalid")
        transport = Mock()
        client = LLMClient(model="openai/gpt-oss-20b", groq_client=transport)
        client.close()
        transport.close.assert_called_once()

    def test_missing_live_configuration_is_sanitized_and_closes_browser(self):
        runtime = RecordingRuntime(self.repository)
        with (patch("api.service.sync_playwright", side_effect=runtime.playwright),
              patch.object(self.app.state.task_service, "_client",
                           side_effect=LLMConfigurationError("private missing key details"))):
            response = self.client.post("/tasks", json={"query": "Milestone 10"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "model_not_configured")
        self.assertNotIn("private", response.text)
        self.assertEqual([name for name, thread in runtime.events][-4:],
                         ["page.close", "context.close", "browser.close", "stop"])
        self.assertFalse(EXECUTION_LOCK.locked())


if __name__ == "__main__":
    unittest.main()
