"""Select SQLite by default; own one optional PostgreSQL pool per application."""

import os
import threading

from .contract import Repository
from .database import Database, MemoryDatabaseError
from .repository import MemoryRepository


class RepositoryProvider:
    def __init__(self, database_path=None, *, postgres_config=None):
        # An explicit SQLite path preserves existing demos/tests regardless of env.
        self.backend = ("sqlite" if database_path is not None else
                        "postgresql" if postgres_config is not None else
                        os.getenv("BROWSING_AI_DB_BACKEND", "sqlite"))
        self._lock = threading.Lock()
        self._repository = None
        if self.backend == "sqlite":
            self.database = Database(database_path)
        elif self.backend == "postgresql":
            try:
                from .postgres_database import PostgresConfig, PostgresDatabase
            except ImportError:
                raise MemoryDatabaseError("Optional PostgreSQL dependencies are not installed.") from None
            self.database = PostgresDatabase(postgres_config or PostgresConfig.from_environment())
        else:
            raise ValueError("Database backend must be sqlite or postgresql")

    def open(self):
        if self.backend == "sqlite":
            return False
        from .postgres_repository import PostgresRepository
        with self._lock:
            owner = self.database.open()
            try:
                if self._repository is None:
                    self._repository = PostgresRepository(self.database)
            except BaseException:
                if owner:
                    self.database.close()
                raise
            return owner

    def get(self) -> Repository:
        if self.backend == "sqlite":
            return MemoryRepository(self.database)
        with self._lock:
            if self._repository is None:
                raise MemoryDatabaseError("PostgreSQL storage has not been started.")
            return self._repository

    def close(self):
        if self.backend == "postgresql":
            with self._lock:
                self.database.close()
                self._repository = None
