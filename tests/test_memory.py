"""SQLite tests use temporary files, mocked decisions and no external APIs."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from agent import AgentController, AgentState
from memory import Database, MemoryDatabaseError, MemoryRepository
from tests.test_agent import _response, _tool_call, _success


class MemoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "agent.db"
        self.database = Database(self.path)
        self.repository = MemoryRepository(self.database)

    def test_initialization_is_idempotent_and_connections_close(self):
        self.database.initialize()
        with self.database.transaction() as connection:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"tasks", "actions"} <= tables)
        with self.assertRaises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")

    def test_create_retrieve_update_and_reopen(self):
        task_id = self.repository.create_task("Search for private query")
        state = AgentState(goal="Search for private query", task_status="completed",
                           api_calls=2, iteration_count=2, api_latency_ms=12.5,
                           token_usage={"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30})
        self.repository.finish_task(task_id, state)
        reopened = MemoryRepository(Database(self.path))
        task = reopened.get_task(task_id)
        self.assertEqual(task["goal"], "Search [REDACTED]")
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["api_calls"], 2)
        self.assertEqual(task["latency_ms"], 12.5)
        self.assertEqual(json.loads(task["token_usage"])["total_tokens"], 30)
        self.assertIsNotNone(task["finished_at"])
        self.assertEqual(reopened.list_tasks()[0]["task_id"], task_id)
        self.assertIsNone(reopened.get_task("missing' OR 1=1 --"))

    def test_actions_belong_to_task(self):
        task_id = self.repository.create_task("Search for query")
        other = self.repository.create_task("Another task")
        action_id = self.repository.begin_action(task_id, 1, "fill", {"selector": "#search-input", "text": "private"})
        self.assertEqual(self.repository.get_actions(task_id)[0]["execution_status"], "pending")
        self.repository.finish_action(action_id, "denied", "permission_denied")
        action = self.repository.get_actions(task_id)[0]
        self.assertEqual(action["task_id"], task_id)
        self.assertEqual(action["iteration"], 1)
        self.assertEqual(action["execution_status"], "denied")
        self.assertEqual(action["error_category"], "permission_denied")
        self.assertIsNotNone(action["finished_at"])
        self.assertEqual(self.repository.get_actions(other), [])

    def test_foreign_keys_on_every_connection(self):
        for _ in range(2):
            with self.database.transaction() as connection:
                self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            with self.assertRaises(MemoryDatabaseError):
                self.repository.begin_action("missing", 1, "click", {})

    def test_related_writes_rollback_together(self):
        task_id = self.repository.create_task("Search query")
        with self.database.transaction() as connection:
            connection.execute("""CREATE TRIGGER reject_update BEFORE UPDATE ON tasks
                BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        with self.assertRaises(MemoryDatabaseError):
            self.repository.begin_action(task_id, 1, "fill", {})
        self.assertEqual(self.repository.get_actions(task_id), [])

    def test_non_sql_exception_rolls_back_and_closes(self):
        task_id = self.repository.create_task("Search query")
        with self.assertRaises(RuntimeError):
            with self.database.transaction() as connection:
                connection.execute("DELETE FROM tasks")
                raise RuntimeError("test")
        with self.assertRaises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")
        self.assertIsNotNone(self.repository.get_task(task_id))

    def test_sensitive_data_never_reaches_file(self):
        secret = "SECRET_FORM_VALUE_987"
        task_id = self.repository.create_task("Search " + secret)
        action_id = self.repository.begin_action(task_id, 1, "fill", {
            "text": secret, "selector": f'input[value="{secret}"]',
            "url": "https://user:password@host/?api_key=" + secret,
            secret: {"cookies": secret}, "api_key": secret,
        })
        self.repository.finish_action(action_id, "failed", secret)
        state = AgentState(goal=secret, observations=[secret], errors=[{"message": secret}])
        self.repository.finish_task(task_id, state)
        self.assertNotIn(secret.encode(), self.path.read_bytes())
        self.assertNotIn(b"password@host", self.path.read_bytes())

    def make_controller(self, calls):
        client = Mock()
        client.chat.side_effect = [_response((_tool_call(str(i), name, json.dumps(arguments)),))
                                   for i, (name, arguments) in enumerate(calls)]
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        dispatcher.dispatch.side_effect = lambda action: _success(action.action, "Local page" if action.action == "read_page" else [])
        controller = AgentController(client, dispatcher, memory_repository=self.repository,
                                     max_iterations=len(calls), max_api_calls=len(calls))
        return controller, dispatcher

    def test_integration_records_denied_invalid_and_successful_attempts(self):
        controller, dispatcher = self.make_controller([
            ("fill", {"selector": "#query", "text": "sensitive"}),
            ("fill", {"selector": 42, "text": "sensitive"}),
            ("fill", {"selector": "#search-input", "text": "sensitive"}),
        ])
        state = controller.run("Search sensitive")
        actions = self.repository.get_actions(state.task_id)
        self.assertEqual([a["execution_status"] for a in actions], ["denied", "invalid", "succeeded"])
        self.assertEqual(self.repository.get_task(state.task_id)["api_calls"], 3)
        self.assertEqual(sum(c.args[0].action == "fill" for c in dispatcher.dispatch.call_args_list), 1)

    def test_database_failure_before_task_stops_execution(self):
        controller, dispatcher = self.make_controller([("read_page", {})])
        with patch.object(self.repository, "create_task", side_effect=MemoryDatabaseError("unavailable")):
            with self.assertRaises(MemoryDatabaseError):
                controller.run("Search query")
        dispatcher.dispatch.assert_not_called()

    def test_database_failure_before_action_prevents_dispatch(self):
        controller, dispatcher = self.make_controller([("fill", {"selector": "#search-input", "text": "query"})])
        with patch.object(self.repository, "begin_action", side_effect=MemoryDatabaseError("unavailable")):
            with self.assertRaises(MemoryDatabaseError):
                controller.run("Search query")
        self.assertTrue(all(c.args[0].action != "fill" for c in dispatcher.dispatch.call_args_list))
        self.assertEqual(self.repository.list_tasks()[0]["status"], "failed")

    def test_unexpected_execution_error_is_persisted_without_exception_text(self):
        controller, dispatcher = self.make_controller([("fill", {"selector": "#search-input", "text": "query"})])
        original = dispatcher.dispatch.side_effect
        def execute(action):
            if action.action == "fill":
                raise RuntimeError("private exception message")
            return original(action)
        dispatcher.dispatch.side_effect = execute
        with self.assertRaises(RuntimeError):
            controller.run("Search query")
        task = self.repository.list_tasks()[0]
        self.assertEqual(task["status"], "failed")
        self.assertEqual(self.repository.get_actions(task["task_id"])[0]["execution_status"], "interrupted")
        self.assertNotIn(b"private exception", self.path.read_bytes())

    def test_database_open_failure_is_safe(self):
        with self.assertRaisesRegex(MemoryDatabaseError, "SQLite memory operation failed"):
            MemoryRepository(Database(self.path / "impossible"))

    def test_outcome_write_failure_never_retries_browser_action(self):
        controller, dispatcher = self.make_controller([("fill", {"selector": "#search-input", "text": "query"})])
        with patch.object(self.repository, "finish_action", side_effect=MemoryDatabaseError("unavailable")):
            with self.assertRaises(MemoryDatabaseError):
                controller.run("Search query")
        task = self.repository.list_tasks()[0]
        self.assertEqual(task["status"], "failed")
        self.assertEqual(self.repository.get_actions(task["task_id"])[0]["execution_status"], "pending")
        self.assertEqual(sum(c.args[0].action == "fill" for c in dispatcher.dispatch.call_args_list), 1)

    def test_final_write_failure_is_explicit(self):
        controller, _ = self.make_controller([("read_page", {})])
        with patch.object(self.repository, "finish_task", side_effect=MemoryDatabaseError("unavailable")):
            with self.assertRaises(MemoryDatabaseError):
                controller.run("Search query")

    def test_zero_deadline_still_persists_task_end(self):
        controller, dispatcher = self.make_controller([("read_page", {})])
        controller.deadline_seconds = 0
        state = controller.run("Search query")
        self.assertEqual(self.repository.get_task(state.task_id)["status"], "deadline_exceeded")
        dispatcher.dispatch.assert_not_called()

    def test_two_separate_program_executions(self):
        project = Path(__file__).resolve().parent.parent
        first = subprocess.run([sys.executable, "memory_demo.py", "record", "--db", str(self.path)],
                               cwd=project, capture_output=True, text=True, timeout=30, check=True)
        recorded = json.loads(first.stdout)
        second = subprocess.run([sys.executable, "memory_demo.py", "history", "--db", str(self.path)],
                                cwd=project, capture_output=True, text=True, timeout=30, check=True)
        history = json.loads(second.stdout)
        self.assertTrue(recorded["dom_verified"])
        self.assertEqual(history["task"]["task_id"], recorded["task_id"])
        self.assertEqual(history["task"]["status"], "completed")
        self.assertEqual([a["execution_status"] for a in history["actions"]], ["denied", "succeeded", "succeeded"])
