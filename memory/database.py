"""SQLite schema and short-lived transactions using only the standard library."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class MemoryDatabaseError(RuntimeError):
    """A database operation failed. Messages deliberately omit stored values."""


class Database:
    def __init__(self, path=None):
        self.path = Path(path or os.getenv("AGENT_DB_PATH") or
                         Path(__file__).resolve().parent.parent / "agent.db")

    @contextmanager
    def transaction(self):
        """Commit together, roll back on any exception, and always close."""
        connection = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.path, timeout=5)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("BEGIN")
            yield connection
            connection.commit()
        except (sqlite3.Error, OSError):
            if connection is not None:
                connection.rollback()
            raise MemoryDatabaseError("SQLite memory operation failed.") from None
        except BaseException:
            if connection is not None:
                connection.rollback()
            raise
        finally:
            if connection is not None:
                connection.close()

    def initialize(self):
        with self.transaction() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    goal TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    finished_at TEXT,
                    api_calls INTEGER NOT NULL DEFAULT 0,
                    token_usage TEXT NOT NULL DEFAULT '{}',
                    latency_ms REAL NOT NULL DEFAULT 0,
                    final_result TEXT
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS actions (
                    action_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL REFERENCES tasks(task_id),
                    iteration INTEGER NOT NULL,
                    tool_name TEXT NOT NULL,
                    arguments TEXT NOT NULL,
                    execution_status TEXT NOT NULL,
                    error_category TEXT,
                    created_at TEXT NOT NULL,
                    finished_at TEXT
                )
            """)
            connection.execute("CREATE INDEX IF NOT EXISTS actions_task ON actions(task_id)")
