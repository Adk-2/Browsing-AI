"""Real Redis/PostgreSQL integration plus clearly isolated mocked cache failures."""

import importlib.util
import json
import os
import socket
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from memory import MemoryDatabaseError
from tests.test_repository_contract import RUN_DATABASES


HAS_REDIS = importlib.util.find_spec("redis") is not None


@unittest.skipUnless(RUN_DATABASES, "Real local Redis/PostgreSQL integration is opt-in")
class RedisIntegrationTests(unittest.TestCase):
    def setUp(self):
        from database_learning.cache import SyntheticTaskStore, TaskMetadataCache, local_redis
        from database_learning.isolated import isolated_database
        self.database = self.enterContext(isolated_database("cache"))
        self.client = self.enterContext(local_redis(os.environ["BROWSING_AI_REDIS_URL"]))
        self.client.ping()  # With opt-in, unavailable servers fail instead of silently skipping.
        self.store = SyntheticTaskStore(self.database)
        self.item = self.store.create()
        self.cache = TaskMetadataCache(self.store, self.client, ttl_seconds=1)
        self.addCleanup(self.cache.invalidate, self.item.task_id)

    def test_real_miss_then_hit_avoids_authoritative_read(self):
        first = self.cache.get(self.item.task_id)
        self.assertEqual(first.source, "miss")
        self.assertEqual(self.cache.get(self.item.task_id).source, "hit")
        self.assertEqual(self.store.reads, 1)
        payload = json.loads(self.client.get(self.cache.key(self.item.task_id)))
        self.assertEqual(set(payload), {"task_id", "status", "revision"})

    def test_real_ttl_expiration_returns_to_postgres(self):
        from database_learning.cache_demo import wait_for_expiry
        self.cache.get(self.item.task_id)
        self.assertGreater(self.client.pttl(self.cache.key(self.item.task_id)), 0)
        wait_for_expiry(self.client, self.cache.key(self.item.task_id))
        self.assertEqual(self.cache.get(self.item.task_id).source, "miss")
        self.assertEqual(self.store.reads, 2)

    def test_update_then_invalidation_removes_stale_cached_revision(self):
        self.cache.get(self.item.task_id)
        updated = self.store.update(self.item.task_id, "completed")
        self.assertEqual(self.cache.get(self.item.task_id).item.status, "queued")
        self.assertTrue(self.cache.invalidate(self.item.task_id))
        refreshed = self.cache.get(self.item.task_id)
        self.assertEqual(refreshed.source, "miss")
        self.assertEqual(refreshed.item, updated)

    def test_real_unavailable_cache_endpoint_falls_back_to_real_postgres(self):
        from database_learning.cache import TaskMetadataCache, local_redis
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            with local_redis(f"redis://127.0.0.1:{unused.getsockname()[1]}/0") as client:
                result = TaskMetadataCache(self.store, client).get(self.item.task_id)
        self.assertEqual(result.source, "unavailable")
        self.assertEqual(result.item, self.item)

    def test_malformed_cached_data_is_replaced_with_safe_authoritative_metadata(self):
        self.client.setex(self.cache.key(self.item.task_id), 10, '{"SECRET":"PRIVATE"}')
        result = self.cache.get(self.item.task_id)
        self.assertEqual(result.source, "miss")
        self.assertEqual(result.item, self.item)
        self.assertNotIn("SECRET", self.client.get(self.cache.key(self.item.task_id)))


@unittest.skipUnless(HAS_REDIS, "Optional Redis unit tests require database extras")
class MockedCacheTests(unittest.TestCase):
    def setUp(self):
        from database_learning.cache import SyntheticMetadata
        self.item = SyntheticMetadata(task_id=uuid4(), status="queued", revision=0)
        self.store = Mock()
        self.store.get.return_value = self.item

    def test_disabled_cache_uses_source_without_redis(self):
        from database_learning.cache import TaskMetadataCache
        result = TaskMetadataCache(self.store).get(self.item.task_id)
        self.assertEqual(result.source, "disabled")
        self.assertEqual(result.item, self.item)

    def test_mocked_write_failure_does_not_hide_authoritative_result(self):
        import redis
        from database_learning.cache import TaskMetadataCache
        client = Mock()
        client.get.return_value = None
        client.setex.side_effect = redis.ConnectionError("SECRET")
        result = TaskMetadataCache(self.store, client).get(self.item.task_id)
        self.assertEqual(result.source, "unavailable")
        self.assertEqual(result.item, self.item)

    def test_mocked_database_failure_propagates_even_if_cache_is_unavailable(self):
        import redis
        from database_learning.cache import TaskMetadataCache
        self.store.get.side_effect = MemoryDatabaseError("Synthetic database unavailable")
        client = Mock()
        client.get.side_effect = redis.ConnectionError("SECRET")
        with self.assertRaises(MemoryDatabaseError):
            TaskMetadataCache(self.store, client).get(self.item.task_id)

    def test_mocked_client_and_pool_are_closed_on_exception(self):
        from database_learning.cache import local_redis
        client, pool = Mock(), Mock()
        with (patch("database_learning.cache.redis.ConnectionPool.from_url", return_value=pool),
              patch("database_learning.cache.redis.Redis", return_value=client)):
            with self.assertRaises(RuntimeError):
                with local_redis("redis://127.0.0.1:56379/0"):
                    raise RuntimeError("Synthetic failure")
        client.close.assert_called_once()
        pool.disconnect.assert_called_once()

    def test_cache_configuration_rejects_public_urls_and_unbounded_ttl(self):
        from database_learning.cache import TaskMetadataCache, local_redis
        for value in (0, -1, True, 61):
            with self.assertRaises(ValueError):
                TaskMetadataCache(self.store, ttl_seconds=value)
        with self.assertRaises(ValueError):
            with local_redis("redis://remote.example/0"):
                pass
