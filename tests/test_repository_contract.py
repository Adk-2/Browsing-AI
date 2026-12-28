"""The same behavior checks run against SQLite and opt-in real PostgreSQL."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from agent import AgentState
from memory import Database, MemoryDatabaseError, MemoryRepository, Repository


RUN_DATABASES = os.getenv("BROWSING_AI_RUN_DB_INTEGRATION") == "1"


class RepositoryContract:
    def execute(self, connection, statement, parameters=()):
        return connection.execute(statement.replace("?", "%s") if self.postgres else statement, parameters)

    def test_roundtrip_and_reopen_keep_persistent_metadata(self):
        self.assertIsInstance(self.repository, Repository)
        task_id = self.repository.create_task("Search synthetic")
        state = AgentState(goal="Search synthetic", task_status="completed", api_calls=2,
                           token_usage={"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
                           iteration_count=2, api_latency_ms=4.5)
        self.repository.finish_task(task_id, state)
        row = self.reopen().get_task(task_id)
        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["goal"], "Search [REDACTED]")
        self.assertEqual(json.loads(row["token_usage"])["total_tokens"], 5)
        self.assertEqual(json.loads(row["final_result"])["iterations"], 2)
        self.assertEqual(row["latency_ms"], 4.5)
        self.assertIsInstance(row["started_at"], str)
        self.assertIsNotNone(row["finished_at"])

    def test_action_lifecycle_and_parent_relationship(self):
        task_id = self.repository.create_task("Search synthetic")
        action_id = self.repository.begin_action(task_id, 1, "fill", {"selector": "#search-input", "text": "private"})
        self.assertEqual(self.repository.get_actions(task_id)[0]["execution_status"], "pending")
        self.repository.finish_action(action_id, "denied", "permission_denied")
        action = self.repository.get_actions(task_id)[0]
        self.assertEqual(action["task_id"], task_id)
        self.assertEqual(action["execution_status"], "denied")
        self.assertEqual(action["error_category"], "permission_denied")
        self.assertEqual(json.loads(action["arguments"])["text"], "[REDACTED]")

    def test_stable_tie_ordering_and_pagination(self):
        task_ids = [self.repository.create_task("Search synthetic") for _ in range(5)]
        timestamp = "2025-01-01T00:00:00+00:00"
        with self.database.transaction() as connection:
            for task_id in task_ids:
                self.execute(connection, "UPDATE tasks SET started_at = ? WHERE task_id = ?", (timestamp, task_id))
        found = self.repository.list_tasks(2, 0) + self.repository.list_tasks(3, 2)
        self.assertEqual([row["task_id"] for row in found], sorted(task_ids))
        self.assertEqual(self.repository.list_tasks(2, 20), [])
        action_ids = [self.repository.begin_action(task_ids[0], i, "read_page", {}) for i in range(5)]
        with self.database.transaction() as connection:
            self.execute(connection, "UPDATE actions SET created_at = ? WHERE task_id = ?", (timestamp, task_ids[0]))
        self.assertEqual([a["action_id"] for a in self.repository.get_actions(task_ids[0])], action_ids)
        self.assertEqual([a["action_id"] for a in self.repository.get_actions(task_ids[0], 2, 1)], action_ids[1:3])

    def test_redaction_covers_unknown_keys_goal_errors_and_results(self):
        secret = "PRIVATE_CONTRACT_VALUE_739"
        task_id = self.repository.create_task("Search " + secret)
        action_id = self.repository.begin_action(task_id, 1, "fill", {
            "selector": f'input[value="{secret}"]', "text": secret,
            "url": "https://user:password@host/" + secret, secret: {"data": secret},
        })
        self.repository.finish_action(action_id, "failed", secret)
        self.repository.finish_task(task_id, AgentState(
            goal=secret, observations=[secret], conversation_history=[{"content": secret}],
            action_history=[{"result": secret}], task_status="failed",
        ))
        output = json.dumps({"task": self.repository.get_task(task_id), "actions": self.repository.get_actions(task_id)})
        self.assertNotIn(secret, output)
        self.assertNotIn("password@host", output)
        self.assertEqual(self.repository.get_actions(task_id)[0]["error_category"], "other_error")

    def test_values_are_parameterized_and_unknown_ids_are_safe(self):
        bad = "missing' OR 1=1 --"
        task_id = self.repository.create_task("Search synthetic")
        self.assertIsNone(self.repository.get_task(bad))
        self.assertEqual(self.repository.get_actions(bad), [])
        self.assertIsNotNone(self.repository.get_task(task_id))

    def test_transaction_rollback_restores_previous_state(self):
        task_id = self.repository.create_task("Search synthetic")
        with self.assertRaises(RuntimeError):
            with self.database.transaction() as connection:
                self.execute(connection, "UPDATE tasks SET status = ? WHERE task_id = ?", ("failed", task_id))
                raise RuntimeError("Synthetic rollback")
        self.assertEqual(self.repository.get_task(task_id)["status"], "running")

    def test_foreign_keys_reject_orphans_and_parent_deletion(self):
        with self.assertRaises(MemoryDatabaseError):
            self.repository.begin_action(str(uuid4()), 1, "click", {})
        task_id = self.repository.create_task("Search synthetic")
        self.repository.begin_action(task_id, 1, "click", {})
        with self.assertRaises(MemoryDatabaseError):
            with self.database.transaction() as connection:
                self.execute(connection, "DELETE FROM tasks WHERE task_id = ?", (task_id,))
        self.assertIsNotNone(self.repository.get_task(task_id))
        self.assertEqual(len(self.repository.get_actions(task_id)), 1)

    def test_related_action_and_parent_writes_rollback_together(self):
        task_id = self.repository.create_task("Search synthetic")
        with self.database.transaction() as connection:
            if self.postgres:
                connection.execute("""CREATE FUNCTION reject_parent_update() RETURNS trigger AS $$
                    BEGIN RAISE EXCEPTION 'Synthetic update rejection'; END; $$ LANGUAGE plpgsql""")
                connection.execute("""CREATE TRIGGER reject_update BEFORE UPDATE ON tasks
                    FOR EACH ROW EXECUTE FUNCTION reject_parent_update()""")
            else:
                connection.execute("""CREATE TRIGGER reject_update BEFORE UPDATE ON tasks
                    BEGIN SELECT RAISE(ABORT, 'Synthetic update rejection'); END""")
        with self.assertRaises(MemoryDatabaseError):
            self.repository.begin_action(task_id, 1, "fill", {})
        self.assertEqual(self.repository.get_actions(task_id), [])

    def test_initialization_does_not_resume_or_modify_pending_history(self):
        task_id = self.repository.create_task("Search synthetic")
        self.repository.begin_action(task_id, 1, "read_page", {})
        reopened = self.reopen()
        self.assertEqual(reopened.get_task(task_id)["status"], "running")
        self.assertEqual(reopened.get_actions(task_id)[0]["execution_status"], "pending")


class SQLiteContractTests(RepositoryContract, unittest.TestCase):
    postgres = False

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "contract.sqlite3"
        self.database = Database(self.path)
        self.repository = MemoryRepository(self.database)

    def reopen(self):
        return MemoryRepository(Database(self.path))


@unittest.skipUnless(RUN_DATABASES, "Real local PostgreSQL integration is opt-in")
class PostgreSQLContractTests(RepositoryContract, unittest.TestCase):
    postgres = True

    def setUp(self):
        from database_learning.isolated import isolated_database
        from memory.postgres_repository import PostgresRepository
        self.database = self.enterContext(isolated_database("test"))
        self.repository = PostgresRepository(self.database)

    def reopen(self):
        from memory.postgres_database import PostgresDatabase
        from memory.postgres_repository import PostgresRepository
        database = PostgresDatabase(self.database.config)
        database.open()
        self.addCleanup(database.close)
        return PostgresRepository(database)
