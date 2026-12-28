"""Optional real PostgreSQL: migration, pool, failure and app lifecycle checks."""

import os
import socket
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient

from memory import Database, MemoryDatabaseError, MemoryRepository
from tests.test_repository_contract import RUN_DATABASES


@unittest.skipUnless(RUN_DATABASES, "Real local PostgreSQL integration is opt-in")
class PostgreSQLIntegrationTests(unittest.TestCase):
    def setUp(self):
        from database_learning.isolated import isolated_database
        from memory.postgres_repository import PostgresRepository
        self.database = self.enterContext(isolated_database("test"))
        self.repository = PostgresRepository(self.database)

    def test_versioned_initialization_and_query_pattern_indexes(self):
        task_id = self.repository.create_task("Search synthetic")
        self.database.initialize()
        with self.database.transaction() as connection:
            versions = [r["version"] for r in connection.execute("SELECT version FROM memory_schema_versions ORDER BY version")]
            indexes = {r["indexname"] for r in connection.execute(
                "SELECT indexname FROM pg_indexes WHERE schemaname = %s", (self.database.config.schema,))}
        self.assertEqual(versions, [1, 2])
        self.assertTrue({"tasks_pkey", "actions_pkey", "tasks_history", "actions_history"} <= indexes)
        self.assertIsNotNone(self.repository.get_task(task_id))

    def test_future_schema_is_rejected_without_deleting_data(self):
        task_id = self.repository.create_task("Search synthetic")
        with self.database.transaction() as connection:
            connection.execute("INSERT INTO memory_schema_versions(version) VALUES (999)")
        with self.assertRaises(MemoryDatabaseError):
            self.database.initialize()
        self.assertIsNotNone(self.repository.get_task(task_id))

    def test_sql_error_rolls_back_and_returns_connection(self):
        task_id = self.repository.create_task("Search synthetic")
        with self.assertRaises(MemoryDatabaseError):
            with self.database.transaction() as connection:
                connection.execute("UPDATE tasks SET status = 'failed' WHERE task_id = %s", (task_id,))
                connection.execute("SELECT nonexistent_column FROM tasks")
        self.assertEqual(self.repository.get_task(task_id)["status"], "running")
        self.assertEqual(self.database.pool.get_stats()["requests_waiting"], 0)

    def test_pool_exhaustion_times_out_and_recovers(self):
        from database_learning.isolated import isolated_database
        from memory.postgres_repository import PostgresRepository
        config = replace(self.database.config, min_size=1, max_size=1, acquire_timeout=0.1)
        with isolated_database("test", config=config) as database:
            repository = PostgresRepository(database)
            with database.transaction():
                started = perf_counter()
                with self.assertRaises(MemoryDatabaseError):
                    repository.list_tasks()
                elapsed = perf_counter() - started
            self.assertGreaterEqual(elapsed, 0.08)
            self.assertEqual(repository.list_tasks(), [])
            self.assertEqual(database.pool.get_stats()["pool_available"], 1)

    def test_unavailable_database_closes_pool_and_sanitizes_retry_logs(self):
        from psycopg.conninfo import make_conninfo, conninfo_to_dict
        from memory.postgres_database import PostgresDatabase
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            config = replace(self.database.config,
                             dsn=make_conninfo(self.database.config.dsn, port=unused.getsockname()[1]),
                             startup_timeout=0.2)
            database = PostgresDatabase(config)
            with self.assertLogs("psycopg.pool", level="WARNING") as output:
                with self.assertRaises(MemoryDatabaseError) as caught:
                    database.open()
            self.assertTrue(database.pool.closed)
            combined = str(caught.exception) + " ".join(output.output) + repr(config)
            password = conninfo_to_dict(config.dsn).get("password", "unused_secret")
            self.assertNotIn(password, combined)

    def test_threaded_transactions_use_separate_leases(self):
        barrier = threading.Barrier(2)

        def borrow():
            with self.database.transaction() as connection:
                pid = connection.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
                barrier.wait(timeout=5)
                return pid

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(borrow) for _ in range(2)]
            pids = [future.result(timeout=10) for future in futures]
        self.assertEqual(len(set(pids)), 2)
        self.assertEqual(self.database.pool.get_stats()["requests_waiting"], 0)

    def test_concurrent_migration_initialization_is_serialized(self):
        from database_learning.isolated import isolated_database
        with isolated_database("test", migrate=False) as database:
            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [executor.submit(database.initialize) for _ in range(2)]
                for future in futures:
                    future.result(timeout=10)
            with database.transaction() as connection:
                self.assertEqual(connection.execute("SELECT count(*) AS n FROM memory_schema_versions").fetchone()["n"], 2)

    def test_api_jobs_use_postgres_and_close_pool_without_touching_sqlite(self):
        from api.main import create_app
        from memory.provider import RepositoryProvider
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "existing.sqlite3"
            sqlite = MemoryRepository(Database(path))
            sqlite.create_task("Search existing synthetic data")
            before = path.read_bytes()
            provider = RepositoryProvider(postgres_config=self.database.config)
            app = create_app(model_mode="offline", repository_provider=provider)
            self.assertTrue(provider.database.pool.closed)
            with (patch("api.service.LLMClient", side_effect=AssertionError("No live calls")),
                  patch.dict(os.environ, {"AGENT_DB_PATH": str(path)})):
                with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50200)) as client:
                    job = client.post("/jobs", json={"query": "PostgreSQL synthetic"})
                    self.assertEqual(job.status_code, 202)
                    final = app.state.job_manager.wait_for_state(job.json()["job_id"], timeout=30)
                    self.assertEqual(final.state, "completed")
                    task = client.get(f"/tasks/{final.task_id}")
                    self.assertEqual(task.json()["status"], "completed")
                    self.assertEqual(len(client.get(f"/tasks/{final.task_id}/actions").json()["items"]), 2)
            self.assertTrue(provider.database.pool.closed)
            self.assertFalse(app.state.job_manager.worker_alive)
            self.assertEqual(path.read_bytes(), before)

    def test_startup_failure_never_starts_worker_and_closes_pool(self):
        from api.main import create_app
        from memory.provider import RepositoryProvider
        from psycopg.conninfo import make_conninfo
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            config = replace(self.database.config,
                             dsn=make_conninfo(self.database.config.dsn, port=unused.getsockname()[1]),
                             startup_timeout=0.2)
            provider = RepositoryProvider(postgres_config=config)
            app = create_app(model_mode="offline", repository_provider=provider)
            with self.assertRaises(MemoryDatabaseError):
                with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50201)):
                    pass
            self.assertFalse(app.state.job_manager.worker_alive)
            self.assertTrue(provider.database.pool.closed)
