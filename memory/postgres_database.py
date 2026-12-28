"""Optional Psycopg 3 pool, explicit transactions and additive schema versions."""

import math
import os
import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolClosed, PoolTimeout, TooManyRequests

from .database import MemoryDatabaseError


MIGRATIONS = ((1, "001_tables.sql"), (2, "002_history_indexes.sql"))


@dataclass(frozen=True)
class PostgresConfig:
    dsn: str = field(repr=False)
    schema: str = "browsing_ai"
    min_size: int = 1
    max_size: int = 3
    acquire_timeout: float = 2.0
    startup_timeout: float = 5.0
    connect_timeout: int = 2
    max_waiting: int = 8

    def __post_init__(self):
        try:
            info = conninfo_to_dict(self.dsn)
        except (psycopg.Error, TypeError):
            raise ValueError("Invalid PostgreSQL configuration") from None
        local = {"127.0.0.1", "localhost", "::1"}
        if (info.get("host") not in local or "service" in info
                or ("hostaddr" in info and info["hostaddr"] not in local)):
            raise ValueError("PostgreSQL must use an explicit loopback host")
        if (not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", self.schema)
                or self.schema in {"public", "information_schema"} or self.schema.startswith("pg_")):
            raise ValueError("Use a dedicated lowercase PostgreSQL schema")
        if not (type(self.min_size) is int and type(self.max_size) is int
                and 1 <= self.min_size <= self.max_size <= 10):
            raise ValueError("Pool size must be between one and ten")
        if (type(self.connect_timeout) is not int or not 1 <= self.connect_timeout <= 10
                or type(self.max_waiting) is not int or not 1 <= self.max_waiting <= 100):
            raise ValueError("Invalid pool connection or waiter limit")
        for value in (self.acquire_timeout, self.startup_timeout):
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or not 0.05 <= value <= 30):
                raise ValueError("Pool timeouts must be between 0.05 and 30 seconds")

    @classmethod
    def from_environment(cls):
        try:
            return cls(
                dsn=os.environ["BROWSING_AI_POSTGRES_DSN"],
                schema=os.getenv("BROWSING_AI_POSTGRES_SCHEMA", "browsing_ai"),
                min_size=int(os.getenv("BROWSING_AI_PG_POOL_MIN", "1")),
                max_size=int(os.getenv("BROWSING_AI_PG_POOL_MAX", "3")),
                acquire_timeout=float(os.getenv("BROWSING_AI_PG_ACQUIRE_TIMEOUT", "2")),
                startup_timeout=float(os.getenv("BROWSING_AI_PG_STARTUP_TIMEOUT", "5")),
            )
        except (ValueError, KeyError):
            raise ValueError("Invalid or missing PostgreSQL environment configuration") from None


class _SafeConnection(psycopg.Connection):
    @classmethod
    def connect(cls, *args, **kwargs):
        try:
            return super().connect(*args, **kwargs)
        except psycopg.Error:
            # Pool background retries log connect exceptions; never give them a DSN.
            raise psycopg.OperationalError("Local PostgreSQL connection failed.") from None


class PostgresDatabase:
    def __init__(self, config: PostgresConfig):
        self.config = config
        self._lifecycle_lock = threading.Lock()
        self._started = False
        self.pool = ConnectionPool(
            conninfo=config.dsn, connection_class=_SafeConnection,
            kwargs={"autocommit": True, "row_factory": dict_row,
                    "connect_timeout": config.connect_timeout,
                    "options": "-c timezone=UTC -c statement_timeout=5000 -c lock_timeout=2000 "
                               "-c idle_in_transaction_session_timeout=10000"},
            min_size=config.min_size, max_size=config.max_size, open=False,
            timeout=config.acquire_timeout, max_waiting=config.max_waiting,
            num_workers=1, reconnect_timeout=config.startup_timeout,
            check=ConnectionPool.check_connection, name="browsing-ai-postgres",
        )

    def open(self):
        with self._lifecycle_lock:
            if self._started:
                if self.pool.closed:
                    raise MemoryDatabaseError("PostgreSQL pool is closed.")
                return False
            self._started = True
            try:
                self.pool.open(wait=True, timeout=self.config.startup_timeout)
                return True
            except (psycopg.Error, PoolTimeout, PoolClosed, TooManyRequests):
                self.pool.close()
                raise MemoryDatabaseError("PostgreSQL pool startup failed.") from None
            except BaseException:
                self.pool.close()
                raise

    def close(self):
        with self._lifecycle_lock:
            self.pool.close(timeout=5.0)

    @contextmanager
    def transaction(self):
        try:
            with self.pool.connection(timeout=self.config.acquire_timeout) as connection:
                with connection.transaction():
                    connection.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(
                        sql.Identifier(self.config.schema)))
                    yield connection
        except (psycopg.Error, PoolTimeout, PoolClosed, TooManyRequests):
            raise MemoryDatabaseError("PostgreSQL memory operation failed.") from None

    def initialize(self):
        with self.transaction() as connection:
            # Transaction-scoped migration lock serializes initialization of this schema.
            connection.execute("SELECT pg_advisory_xact_lock(72612026, hashtext(%s))", (self.config.schema,))
            connection.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(
                sql.Identifier(self.config.schema)))
            connection.execute("""CREATE TABLE IF NOT EXISTS memory_schema_versions (
                version INTEGER PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())""")
            versions = {row["version"] for row in connection.execute("SELECT version FROM memory_schema_versions")}
            if sorted(versions) != list(range(1, len(versions) + 1)) or versions - {1, 2}:
                raise MemoryDatabaseError("PostgreSQL schema version is unsupported.")
            for version, filename in MIGRATIONS:
                if version not in versions:
                    source = Path(__file__).parent / "migrations" / filename
                    connection.execute(source.read_text(encoding="utf-8"), prepare=False)
                    connection.execute("INSERT INTO memory_schema_versions(version) VALUES (%s)", (version,))

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *args):
        self.close()
