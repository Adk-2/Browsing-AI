"""Observe real Redis hit/miss, TTL, invalidation and unavailable-cache fallback."""

import json
import os
import socket
import threading
from time import perf_counter

from dotenv import load_dotenv

from .cache import SyntheticTaskStore, TaskMetadataCache, local_redis
from .isolated import isolated_database


def wait_for_expiry(client, key, timeout=5):
    started = perf_counter()
    deadline = started + timeout
    while client.exists(key):
        remaining = client.pttl(key)
        if perf_counter() >= deadline:
            raise TimeoutError("Synthetic cache key did not expire")
        threading.Event().wait(min(0.05, max(0.005, remaining / 1000)))
    return perf_counter() - started


def demonstrate(database, client):
    store = SyntheticTaskStore(database)
    item = store.create()
    cache = TaskMetadataCache(store, client, ttl_seconds=1)
    try:
        first = cache.get(item.task_id)
        second = cache.get(item.task_id)
        remaining_ms = client.pttl(cache.key(item.task_id))
        waited = wait_for_expiry(client, cache.key(item.task_id))
        expired = cache.get(item.task_id)
        updated = store.update(item.task_id, "completed")
        invalidated = cache.invalidate(item.task_id)
        refreshed = cache.get(item.task_id)
        # Reserve an unused local port: real connection refusal without stopping Redis.
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            with local_redis(f"redis://127.0.0.1:{unused.getsockname()[1]}/0") as unavailable:
                fallback = TaskMetadataCache(store, unavailable).get(item.task_id)
        result = {
            "redis_version": client.info("server")["redis_version"],
            "first_read": first.source, "second_read": second.source,
            "ttl_remaining_before_wait_ms": remaining_ms, "observed_expiry_wait_seconds": waited,
            "read_after_expiration": expired.source, "invalidation_succeeded": invalidated,
            "read_after_invalidation": refreshed.source, "revision_after_update": refreshed.item.revision,
            "redis_unavailable_read": fallback.source, "authoritative_reads": store.reads,
            "fallback_matches_postgres": fallback.item == updated,
        }
        if (first.source, second.source, expired.source, refreshed.source, fallback.source) != (
                "miss", "hit", "miss", "miss", "unavailable") or fallback.item != updated:
            raise RuntimeError("Real cache demonstration did not produce the expected lifecycle")
        return result
    finally:
        cache.invalidate(item.task_id)  # Delete only this experiment's exact key, never FLUSHDB.


def main():
    load_dotenv(".local/database.env", override=False)
    with isolated_database("cache") as database:
        with local_redis(os.environ["BROWSING_AI_REDIS_URL"]) as client:
            client.ping()
            print(json.dumps(demonstrate(database, client), indent=2))


if __name__ == "__main__":
    main()
