"""Synthetic-only cache-aside experiment. Production agent/job code never imports it."""

import json
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import redis
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from redis.backoff import NoBackoff
from redis.retry import Retry


class SyntheticMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    task_id: UUID
    status: Literal["queued", "completed", "failed"]
    revision: int = Field(ge=0, strict=True)


class SyntheticTaskStore:
    def __init__(self, database):
        if not database.config.schema.startswith(("bai_cache_", "bai_test_")):
            raise ValueError("Cache experiments require an isolated synthetic schema")
        self.database = database
        self.reads = 0
        with database.transaction() as connection:
            connection.execute("""CREATE TABLE IF NOT EXISTS synthetic_cache_tasks (
                task_id TEXT PRIMARY KEY, status TEXT NOT NULL
                CHECK(status IN ('queued','completed','failed')), revision INTEGER NOT NULL CHECK(revision >= 0))""")

    def create(self):
        item = SyntheticMetadata(task_id=uuid4(), status="queued", revision=0)
        with self.database.transaction() as connection:
            connection.execute("INSERT INTO synthetic_cache_tasks VALUES (%s, %s, %s)",
                               (str(item.task_id), item.status, item.revision))
        return item

    def get(self, task_id):
        self.reads += 1
        with self.database.transaction() as connection:
            row = connection.execute("SELECT * FROM synthetic_cache_tasks WHERE task_id = %s",
                                     (str(UUID(str(task_id))),)).fetchone()
        return SyntheticMetadata(**row) if row else None

    def update(self, task_id, status):
        # Validate before SQL; no arbitrary field/update expression is accepted.
        SyntheticMetadata(task_id=task_id, status=status, revision=0)
        with self.database.transaction() as connection:
            row = connection.execute("""UPDATE synthetic_cache_tasks SET status = %s,
                revision = revision + 1 WHERE task_id = %s RETURNING *""", (status, str(task_id))).fetchone()
        return SyntheticMetadata(**row) if row else None


@contextmanager
def local_redis(url):
    try:
        parts = urlsplit(url)
        if (parts.scheme not in {"redis", "rediss"}
                or parts.hostname not in {"localhost", "127.0.0.1", "::1"}
                or parts.query or parts.fragment):
            raise ValueError
        port = parts.port
        if port is not None and not 1 <= port <= 65535:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("Redis must use a valid loopback URL") from None
    pool = redis.ConnectionPool.from_url(
        url, max_connections=3, socket_connect_timeout=0.2, socket_timeout=0.2,
        retry=Retry(NoBackoff(), 0), decode_responses=True,
    )
    client = None
    try:
        client = redis.Redis(connection_pool=pool)
        yield client
    finally:
        try:
            if client is not None:
                client.close()
        finally:
            pool.disconnect()


@dataclass(frozen=True)
class CacheRead:
    item: SyntheticMetadata | None
    source: Literal["hit", "miss", "unavailable", "disabled"]


class TaskMetadataCache:
    def __init__(self, store, client=None, *, ttl_seconds=2):
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 60:
            raise ValueError("Synthetic cache TTL must be between 1 and 60 seconds")
        self.store = store
        self.client = client
        self.ttl_seconds = ttl_seconds
        self.prefix = f"bai:learning:{uuid4().hex}:"

    def key(self, task_id):
        return self.prefix + str(UUID(str(task_id)))

    def get(self, task_id):
        key = self.key(task_id)
        source = "disabled" if self.client is None else "miss"
        if self.client is not None:
            try:
                cached = self.client.get(key)
                if cached is not None:
                    item = SyntheticMetadata.model_validate_json(cached)
                    if str(item.task_id) == str(UUID(str(task_id))):
                        return CacheRead(item, "hit")
            except (ValidationError, ValueError):
                pass  # Malformed cache data is not authoritative; overwrite from SQL.
            except redis.RedisError:
                source = "unavailable"
        item = self.store.get(task_id)  # Database failures propagate; never fabricate an answer.
        if item is not None and self.client is not None:
            try:
                self.client.setex(key, self.ttl_seconds, item.model_dump_json())
            except redis.RedisError:
                source = "unavailable"
        return CacheRead(item, source)

    def invalidate(self, task_id):
        if self.client is None:
            return False
        try:
            self.client.delete(self.key(task_id))
            return True
        except redis.RedisError:
            return False
