"""Persistent research versions/limits and real authorized HTML ingestion."""

import asyncio
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from browser.async_reader import AsyncBatchReader, URLPolicy
from knowledge.chunking import digest, make_chunks, normalize
from knowledge.fixtures import corpus_server
from knowledge.ingestion import KnowledgeIngestor
from knowledge.models import Chunking, CorpusLimits, KnowledgeError, Source
from knowledge.policy import StoragePolicy
from knowledge.retrieval import TfidfRetriever
from knowledge.store import KnowledgeStore
from memory import Database, MemoryRepository


class KnowledgeStoreTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "knowledge.sqlite3"
        self.alpha = Source(source_id="alpha", url="http://127.0.0.1:8081/a")
        self.beta = Source(source_id="beta", url="http://127.0.0.1:8081/b")
        self.policy = StoragePolicy({self.alpha.source_id: self.alpha.url, self.beta.source_id: self.beta.url})
        self.store = KnowledgeStore(self.path, policy=self.policy)

    def test_word_windows_overlap_positions_hashes_and_normalization(self):
        content = normalize("  one two\r\nthree four five six seven  ")
        chunks = make_chunks(content, "document", 1, Chunking(4, 1))
        self.assertEqual([(c.word_start, c.word_end) for c in chunks], [(0, 4), (3, 7)])
        self.assertEqual([c.position for c in chunks], [0, 1])
        for chunk in chunks:
            self.assertEqual(chunk.text, content[chunk.char_start:chunk.char_end])
            self.assertEqual(chunk.content_hash, digest(chunk.text))
        self.assertEqual(make_chunks(content, "document", 1, Chunking(4, 1)), chunks)

    def test_invalid_chunk_configuration_and_empty_document(self):
        for config in ((0, 0), (3, 3), (3, -1), (True, 0), (1001, 0)):
            with self.subTest(config=config), self.assertRaises(ValueError):
                Chunking(*config)
        with self.assertRaises(KnowledgeError):
            self.store.put(self.alpha, "Title", " \n ")
        with self.assertRaises(ValueError):
            CorpusLimits(max_documents=0)

    def test_explicit_storage_approval_is_required(self):
        denied = KnowledgeStore(self.path)
        with self.assertRaises(KnowledgeError) as caught:
            denied.put(self.alpha, "Title", "Research content")
        self.assertEqual(caught.exception.code, "storage_not_approved")
        wrong_url = self.alpha.model_copy(update={"url": self.beta.url})
        with self.assertRaises(KnowledgeError):
            self.store.put(wrong_url, "Title", "Research content")
        self.assertEqual(self.store.stats()["documents"], 0)

    def test_deduplication_persistence_and_retrieval_timestamp(self):
        retrieved_at = datetime(2025, 1, 1, tzinfo=timezone.utc)
        first = self.store.put(self.alpha, "Title", "alpha beta gamma", retrieved_at=retrieved_at)
        duplicate = self.store.put(self.alpha, "Title", "alpha beta gamma")
        self.assertEqual((first.status, duplicate.status), ("inserted", "unchanged"))
        self.assertEqual(first.document_id, duplicate.document_id)
        self.assertEqual(self.store.stats()["versions"], 1)
        reopened = KnowledgeStore(self.path)
        document = reopened.get_document("alpha")
        self.assertEqual(document.content_hash, digest(document.content))
        self.assertEqual(document.retrieved_at, retrieved_at)
        self.assertEqual(reopened.snapshot(), self.store.snapshot())
        with self.assertRaises(KnowledgeError):
            self.store.put(self.alpha, "Title", "text", retrieved_at=datetime(2025, 1, 1))

    def test_same_content_in_different_sources_keeps_attribution(self):
        first = self.store.put(self.alpha, "Title", "same content")
        second = self.store.put(self.beta, "Title", "same content")
        self.assertNotEqual(first.document_id, second.document_id)
        self.assertEqual(self.store.get_document("alpha").content_hash, self.store.get_document("beta").content_hash)
        self.assertEqual(self.store.stats()["documents"], 2)

    def test_update_activates_new_chunks_and_keeps_old_versions(self):
        self.store.put(self.alpha, "Title", "old word content", chunking=Chunking(2, 0))
        old_revision, old_chunks = self.store.snapshot()
        result = self.store.put(self.alpha, "New title", "updated research words here", chunking=Chunking(2, 0))
        revision, chunks = self.store.snapshot()
        self.assertEqual((result.status, result.version), ("updated", 2))
        self.assertEqual(revision, old_revision + 1)
        self.assertTrue(all(item.chunk.version == 2 and item.title == "New title" for item in chunks))
        self.assertFalse({c.chunk.chunk_id for c in old_chunks} & {c.chunk.chunk_id for c in chunks})
        self.assertEqual(self.store.get_document("alpha", 1).content, "old word content")
        self.assertEqual(self.store.get_chunk(old_chunks[0].chunk.chunk_id), old_chunks[0])
        self.assertIsNone(self.store.get_chunk("missing' OR 1=1 --"))

    def test_reactivation_reuses_old_content_and_rechunking_versions_metadata(self):
        self.store.put(self.alpha, "Title", "alpha beta gamma")
        self.store.put(self.alpha, "Title", "delta epsilon zeta")
        before = self.store.stats()
        result = self.store.put(self.alpha, "Title", "alpha beta gamma")
        self.assertEqual((result.status, result.version), ("updated", 1))
        self.assertEqual(self.store.stats(), before)
        changed = self.store.put(self.alpha, "Title", "alpha beta gamma", chunking=Chunking(2, 0))
        self.assertEqual(changed.version, 3)
        self.assertEqual(len(self.store.snapshot()[1]), 2)

    def test_document_utf8_size_title_and_chunk_limits(self):
        small = KnowledgeStore(self.path, policy=self.policy, limits=replace(CorpusLimits(), max_document_bytes=5))
        with self.assertRaises(KnowledgeError) as caught:
            small.put(self.alpha, "T", "ééé")
        self.assertEqual(caught.exception.code, "document_size_limit")
        with self.assertRaises(KnowledgeError):
            self.store.put(self.alpha, "T" * 301, "text")
        limited = KnowledgeStore(self.path, policy=self.policy, limits=replace(CorpusLimits(), max_chunks_per_document=2))
        with self.assertRaises(KnowledgeError) as caught:
            limited.put(self.alpha, "T", "one two three four five", chunking=Chunking(2, 1))
        self.assertEqual(caught.exception.code, "document_chunk_limit")
        self.assertEqual(self.store.stats()["documents"], 0)

    def test_corpus_document_version_payload_and_chunk_limits_rollback(self):
        self.store.put(self.alpha, "T", "alpha beta")
        before = self.store.stats()
        cases = [
            (replace(CorpusLimits(), max_documents=1), self.beta, "alpha beta", Chunking(), "corpus_document_limit"),
            (replace(CorpusLimits(), max_versions_per_source=1), self.alpha, "updated", Chunking(), "document_version_limit"),
            (replace(CorpusLimits(), max_corpus_bytes=before["payload_bytes"]), self.alpha, "updated", Chunking(), "corpus_size_limit"),
            (replace(CorpusLimits(), max_total_chunks=1), self.alpha, "updated words", Chunking(1, 0), "corpus_chunk_limit"),
        ]
        for limits, source, content, chunking, error in cases:
            with self.subTest(error=error):
                limited = KnowledgeStore(self.path, policy=self.policy, limits=limits)
                with self.assertRaises(KnowledgeError) as caught:
                    limited.put(source, "T", content, chunking=chunking)
                self.assertEqual(caught.exception.code, error)
                self.assertEqual(self.store.stats(), before)
                self.assertEqual(self.store.get_document("alpha").content, "alpha beta")

    def test_failed_head_activation_rolls_back_versions_chunks_and_revision(self):
        self.store.put(self.alpha, "T", "old content")
        before, snapshot = self.store.stats(), self.store.snapshot()
        with self.store.connection(write=True) as connection:
            connection.execute("""CREATE TRIGGER reject_head BEFORE UPDATE ON knowledge_heads
                BEGIN SELECT RAISE(ABORT,'Synthetic rollback'); END""")
        with self.assertRaises(KnowledgeError) as caught:
            self.store.put(self.alpha, "T", "new content")
        self.assertEqual(caught.exception.code, "knowledge_storage_error")
        self.assertEqual(self.store.stats(), before)
        self.assertEqual(self.store.snapshot(), snapshot)

    def test_concurrent_duplicate_writers_create_one_version(self):
        barrier = threading.Barrier(2)

        def write():
            barrier.wait(timeout=3)
            return self.store.put(self.alpha, "T", "same content").status

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(write) for _ in range(2)]
            outcomes = sorted(future.result(timeout=5) for future in futures)
        self.assertEqual(outcomes, ["inserted", "unchanged"])
        self.assertEqual(self.store.stats()["versions"], 1)

    def test_readers_see_old_or_new_complete_index_snapshot(self):
        self.store.put(self.alpha, "T", "old words", chunking=Chunking(1, 0))
        entered, release = threading.Event(), threading.Event()
        real_connect = sqlite3.connect

        def connect(*args, **kwargs):
            connection = real_connect(*args, **kwargs)

            def hold():
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("Activation gate timed out")
                return 1

            connection.create_function("hold_activation", 0, hold)
            return connection

        with self.store.connection(write=True) as connection:
            connection.execute("""CREATE TRIGGER hold_head BEFORE UPDATE ON knowledge_heads
                BEGIN SELECT hold_activation(); END""")
        with patch("knowledge.store.sqlite3.connect", side_effect=connect):
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(self.store.put, self.alpha, "T", "new complete research words", chunking=Chunking(1, 0))
                try:
                    self.assertTrue(entered.wait(3))
                    self.assertEqual({item.chunk.version for item in self.store.snapshot()[1]}, {1})
                finally:
                    release.set()
                future.result(timeout=5)
        self.assertEqual({item.chunk.version for item in self.store.snapshot()[1]}, {2})

    def test_agent_history_database_is_rejected_without_modification(self):
        history = self.path.parent / "agent.sqlite3"
        MemoryRepository(Database(history)).create_task("Search synthetic")
        before = history.read_bytes()
        with self.assertRaises(KnowledgeError) as caught:
            KnowledgeStore(history, policy=self.policy)
        self.assertEqual(caught.exception.code, "not_a_knowledge_database")
        self.assertEqual(history.read_bytes(), before)

    def test_connections_close_and_errors_omit_source_content(self):
        with self.store.connection() as connection:
            connection.execute("SELECT 1")
        with self.assertRaises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")
        with self.assertRaises(KnowledgeError) as caught:
            KnowledgeStore(self.path / "PRIVATE_BAD_PATH")
        self.assertNotIn("PRIVATE", str(caught.exception))

    def test_future_knowledge_schema_is_rejected_without_rewriting_content(self):
        self.store.put(self.alpha, "T", "approved research")
        with self.store.connection(write=True) as connection:
            connection.execute("UPDATE knowledge_meta SET schema_version=999 WHERE id=1")
        before = self.path.read_bytes()
        with self.assertRaises(KnowledgeError) as caught:
            KnowledgeStore(self.path, policy=self.policy)
        self.assertEqual(caught.exception.code, "unsupported_knowledge_schema")
        self.assertEqual(self.path.read_bytes(), before)


class KnowledgeIngestionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "ingest.sqlite3"

    async def test_real_authorized_html_ingestion_dedup_and_source_order(self):
        documents = [{"source_id": "alpha", "title": "Alpha", "text": "Alpha research uses battery backup."},
                     {"source_id": "beta", "title": "Beta", "text": "Beta research records weather observations."}]
        with corpus_server(documents) as fixture:
            store = KnowledgeStore(self.path, policy=fixture.policy)
            ingestor = KnowledgeIngestor(store)
            first = await ingestor.ingest(fixture.sources)
            second = await ingestor.ingest(fixture.sources)
            retriever = TfidfRetriever(store)
            self.assertEqual(retriever.search("backup")[0].source_id, "alpha")
            fixture.pages["/alpha"]["text"] = "Alpha research measures glacier velocity."
            updated = await ingestor.ingest([fixture.sources[0]])
            self.assertEqual(updated[0].status, "updated")
            self.assertEqual(retriever.search("backup"), [])
            self.assertEqual(retriever.search("glacier")[0].chunk.version, 2)
        self.assertEqual([item.source_id for item in first], ["alpha", "beta"])
        self.assertTrue(all(item.status == "inserted" for item in first))
        self.assertTrue(all(item.status == "unchanged" for item in second))
        self.assertEqual(store.stats()["documents"], 2)
        self.assertEqual(store.get_document("alpha").title, "Alpha")

    async def test_read_authorization_does_not_imply_storage_approval(self):
        source = Source(source_id="denied", url="http://127.0.0.1:8081/denied")
        reader = AsyncMock()
        store = KnowledgeStore(self.path)
        result = await KnowledgeIngestor(store, reader=reader).ingest([source])
        self.assertEqual(result[0].error_code, "storage_not_approved")
        reader.read_batch.assert_not_awaited()
        self.assertEqual(store.stats()["documents"], 0)

    async def test_reader_navigation_failure_does_not_lose_independent_success(self):
        with corpus_server([{"source_id": "ok", "title": "T", "text": "Approved research."}]) as fixture:
            missing = Source(source_id="missing", url=fixture.sources[0].url.replace("/ok", "/missing"))
            policy = StoragePolicy({fixture.sources[0].source_id: fixture.sources[0].url, missing.source_id: missing.url})
            store = KnowledgeStore(self.path, policy=policy)
            result = await KnowledgeIngestor(store).ingest([missing, fixture.sources[0]])
        self.assertEqual([item.status for item in result], ["read_failed", "inserted"])
        self.assertEqual(store.stats()["documents"], 1)

    async def test_batch_limit_is_checked_before_reading_and_empty_input_is_safe(self):
        reader = AsyncMock()
        store = KnowledgeStore(self.path, limits=replace(CorpusLimits(), max_batch_sources=1))
        ingestor = KnowledgeIngestor(store, reader=reader)
        self.assertEqual(await ingestor.ingest([]), [])
        source = Source(source_id="alpha", url="http://127.0.0.1:8081/a")
        with self.assertRaises(KnowledgeError):
            await ingestor.ingest(iter([source, source]))
        reader.read_batch.assert_not_awaited()

    async def test_read_policy_can_be_stricter_than_storage_grant(self):
        source = Source(source_id="alpha", url="http://127.0.0.1:8081/a")
        store = KnowledgeStore(self.path, policy=StoragePolicy({source.source_id: source.url}))
        result = await KnowledgeIngestor(store, reader=AsyncBatchReader(URLPolicy())).ingest([source])
        self.assertEqual(result[0].status, "read_failed")
        self.assertEqual(result[0].error_code, "unauthorized_url")


if __name__ == "__main__":
    unittest.main()
