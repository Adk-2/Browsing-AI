"""Offline selection/configuration and explicitly mocked lifecycle checks."""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from api.main import create_app
from memory import Database, MemoryDatabaseError, MemoryRepository
from memory.provider import RepositoryProvider


HAS_POSTGRES = importlib.util.find_spec("psycopg") is not None


class ProviderTests(unittest.TestCase):
    def test_explicit_sqlite_path_wins_and_optional_modules_are_not_imported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "default.sqlite3"
            with (patch.dict(os.environ, {"BROWSING_AI_DB_BACKEND": "postgresql"}),
                  patch.dict("sys.modules", {"psycopg": None, "psycopg_pool": None})):
                provider = RepositoryProvider(path)
                self.assertEqual(provider.backend, "sqlite")
                self.assertFalse(path.exists())
                self.assertFalse(provider.open())
                self.assertIsInstance(provider.get(), MemoryRepository)
                provider.close()

    def test_unknown_backend_is_rejected_without_echoing_value(self):
        with patch.dict(os.environ, {"BROWSING_AI_DB_BACKEND": "SECRET"}):
            with self.assertRaises(ValueError) as caught:
                RepositoryProvider()
        self.assertNotIn("SECRET", str(caught.exception))

    def test_mocked_provider_closes_after_job_worker_stops(self):
        with tempfile.TemporaryDirectory() as directory:
            provider = Mock()
            provider.database = Database(Path(directory) / "mock.sqlite3")
            provider.get.side_effect = lambda: MemoryRepository(provider.database)
            provider.open.return_value = True
            app = create_app(model_mode="offline", repository_provider=provider)

            def close():
                self.assertFalse(app.state.job_manager.worker_alive)

            provider.close.side_effect = close
            with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50202)) as client:
                self.assertEqual(client.get("/health").status_code, 200)
            provider.open.assert_called_once()
            provider.close.assert_called_once()


@unittest.skipUnless(HAS_POSTGRES, "Optional Psycopg configuration tests require database extras")
class PostgresConfigurationTests(unittest.TestCase):
    def test_remote_or_ambiguous_hosts_are_rejected_and_repr_hides_secret(self):
        from memory.postgres_database import PostgresConfig
        for dsn in ("dbname=app", "host=remote.example dbname=app", "host=localhost hostaddr=203.0.113.1",
                    "host=localhost service=untrusted"):
            with self.subTest(dsn=dsn), self.assertRaises(ValueError):
                PostgresConfig(dsn)
        config = PostgresConfig("host=127.0.0.1 password=SECRET")
        self.assertNotIn("SECRET", repr(config))
        self.assertNotIn("password", repr(config))

    def test_pool_schema_and_timeout_bounds(self):
        from memory.postgres_database import PostgresConfig
        for options in ({"schema": "public"}, {"schema": "bad;DROP"}, {"max_size": 0},
                        {"min_size": 4, "max_size": 2}, {"acquire_timeout": 0},
                        {"startup_timeout": float("nan")}, {"max_waiting": 0}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                PostgresConfig("host=localhost", **options)

    def test_closed_pool_and_unstarted_provider_fail_safely(self):
        from memory.postgres_database import PostgresConfig, PostgresDatabase
        config = PostgresConfig("host=127.0.0.1 port=55432 dbname=synthetic")
        database = PostgresDatabase(config)
        self.assertTrue(database.pool.closed)
        with self.assertRaises(MemoryDatabaseError):
            with database.transaction():
                pass
        provider = RepositoryProvider(postgres_config=config)
        with self.assertRaises(MemoryDatabaseError):
            provider.get()
        provider.close()

    def test_mocked_unexpected_pool_startup_failure_still_closes_resources(self):
        from memory.postgres_database import PostgresConfig, PostgresDatabase
        database = PostgresDatabase(PostgresConfig("host=127.0.0.1"))
        with (patch.object(database.pool, "open", side_effect=RuntimeError("Synthetic failure")),
              patch.object(database.pool, "close") as close):
            with self.assertRaises(RuntimeError):
                database.open()
            close.assert_called_once()
