"""Separate SQLite research corpus: append-only versions, atomic active heads."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .chunking import digest, make_chunks, normalize
from .models import Chunk, Chunking, CorpusLimits, Document, IndexedChunk, IngestionResult, KnowledgeError, Source
from .policy import StoragePolicy


SCHEMA = (
    """CREATE TABLE IF NOT EXISTS knowledge_meta (
        id INTEGER PRIMARY KEY CHECK(id=1), component TEXT NOT NULL,
        schema_version INTEGER NOT NULL, revision INTEGER NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS knowledge_versions (
        document_id TEXT NOT NULL, version INTEGER NOT NULL, source_id TEXT NOT NULL,
        source_url TEXT NOT NULL, title TEXT NOT NULL, retrieved_at TEXT NOT NULL,
        content_hash TEXT NOT NULL, content TEXT NOT NULL,
        size_words INTEGER NOT NULL, overlap_words INTEGER NOT NULL, payload_bytes INTEGER NOT NULL,
        PRIMARY KEY(document_id,version), UNIQUE(source_id,version))""",
    """CREATE TABLE IF NOT EXISTS knowledge_heads (
        source_id TEXT PRIMARY KEY, document_id TEXT NOT NULL UNIQUE,
        active_version INTEGER NOT NULL, last_checked_at TEXT NOT NULL,
        FOREIGN KEY(document_id,active_version) REFERENCES knowledge_versions(document_id,version))""",
    """CREATE TABLE IF NOT EXISTS knowledge_chunks (
        chunk_id TEXT PRIMARY KEY, document_id TEXT NOT NULL, version INTEGER NOT NULL,
        position INTEGER NOT NULL, word_start INTEGER NOT NULL, word_end INTEGER NOT NULL,
        char_start INTEGER NOT NULL, char_end INTEGER NOT NULL, content_hash TEXT NOT NULL, text TEXT NOT NULL,
        UNIQUE(document_id,version,position),
        FOREIGN KEY(document_id,version) REFERENCES knowledge_versions(document_id,version))""",
    "CREATE INDEX IF NOT EXISTS knowledge_content ON knowledge_versions(document_id,content_hash)",
)
TABLES = {"knowledge_meta", "knowledge_versions", "knowledge_heads", "knowledge_chunks"}


def document_from_row(row):
    return Document(**{name: row[name] for name in Document.model_fields}) if row else None


def indexed_from_row(row):
    if row is None:
        return None
    return IndexedChunk(
        chunk=Chunk(**{name: row[name] for name in Chunk.model_fields}),
        **{name: row[name] for name in IndexedChunk.model_fields if name != "chunk"},
    )


class KnowledgeStore:
    def __init__(self, path=None, *, policy=None, limits=None):
        self.path = Path(path) if path is not None else Path(__file__).resolve().parent.parent / ".local" / "knowledge.sqlite3"
        self.policy = policy if policy is not None else StoragePolicy()
        self.limits = limits or CorpusLimits()
        with self.connection(write=True) as connection:
            existing = {row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if existing - TABLES or existing and "knowledge_meta" not in existing:
                raise KnowledgeError("not_a_knowledge_database")
            if existing:
                meta = connection.execute("SELECT * FROM knowledge_meta WHERE id=1").fetchone()
                if meta is None or meta["component"] != "browsing-ai-knowledge" or meta["schema_version"] != 1:
                    raise KnowledgeError("unsupported_knowledge_schema")
            for statement in SCHEMA:
                connection.execute(statement)
            connection.execute("""INSERT OR IGNORE INTO knowledge_meta
                VALUES (1,'browsing-ai-knowledge',1,0)""")

    @contextmanager
    def connection(self, *, write=False):
        connection = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.path, timeout=5)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
            connection.commit()
        except (sqlite3.Error, OSError):
            if connection is not None:
                connection.rollback()
            raise KnowledgeError("knowledge_storage_error") from None
        except BaseException:
            if connection is not None:
                connection.rollback()
            raise
        finally:
            if connection is not None:
                connection.close()

    def put(self, source: Source, title, content, *, retrieved_at=None, chunking=None):
        if not self.policy.permits(source):
            raise KnowledgeError("storage_not_approved")
        if not isinstance(title, str) or len(title) > 300 or not isinstance(content, str):
            raise KnowledgeError("invalid_document")
        content = normalize(content)
        if not content:
            raise KnowledgeError("empty_document")
        if len(content.encode("utf-8")) > self.limits.max_document_bytes:
            raise KnowledgeError("document_size_limit")
        timestamp = retrieved_at or datetime.now(timezone.utc)
        if timestamp.tzinfo is None:
            raise KnowledgeError("retrieval_timestamp_requires_timezone")
        timestamp = timestamp.astimezone(timezone.utc).isoformat()
        config = chunking or Chunking()
        document_id, content_hash = digest("source:" + source.source_id), digest(content)
        with self.connection(write=True) as connection:
            head = connection.execute("SELECT * FROM knowledge_heads WHERE source_id=?", (source.source_id,)).fetchone()
            previous = connection.execute("""SELECT * FROM knowledge_versions WHERE document_id=?
                AND content_hash=? AND title=? AND source_url=? AND size_words=? AND overlap_words=?""",
                (document_id, content_hash, title, source.url, config.size_words, config.overlap_words)).fetchone()
            if previous is not None and previous["content"] == content:
                version = previous["version"]
                changed = head is None or head["active_version"] != version
                self._set_head(connection, source.source_id, document_id, version, timestamp, changed)
                return IngestionResult(source_id=source.source_id, status="updated" if changed else "unchanged",
                                       document_id=document_id, version=version)
            total = connection.execute("SELECT count(*) FROM knowledge_heads").fetchone()[0]
            if head is None and total >= self.limits.max_documents:
                raise KnowledgeError("corpus_document_limit")
            version = connection.execute("SELECT coalesce(max(version),0)+1 FROM knowledge_versions WHERE document_id=?",
                                         (document_id,)).fetchone()[0]
            if version > self.limits.max_versions_per_source:
                raise KnowledgeError("document_version_limit")
            chunks = make_chunks(content, document_id, version, config, self.limits.max_chunks_per_document)
            payload = sum(len(value.encode("utf-8")) for value in
                          (content, title, source.source_id, source.url, *(chunk.text for chunk in chunks)))
            used_bytes = connection.execute("SELECT coalesce(sum(payload_bytes),0) FROM knowledge_versions").fetchone()[0]
            used_chunks = connection.execute("SELECT count(*) FROM knowledge_chunks").fetchone()[0]
            if used_bytes + payload > self.limits.max_corpus_bytes:
                raise KnowledgeError("corpus_size_limit")
            if used_chunks + len(chunks) > self.limits.max_total_chunks:
                raise KnowledgeError("corpus_chunk_limit")
            connection.execute("""INSERT INTO knowledge_versions VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                               (document_id, version, source.source_id, source.url, title, timestamp,
                                content_hash, content, config.size_words, config.overlap_words, payload))
            connection.executemany("INSERT INTO knowledge_chunks VALUES (?,?,?,?,?,?,?,?,?,?)", [
                (chunk.chunk_id, chunk.document_id, chunk.version, chunk.position, chunk.word_start,
                 chunk.word_end, chunk.char_start, chunk.char_end, chunk.content_hash, chunk.text)
                for chunk in chunks
            ])
            self._set_head(connection, source.source_id, document_id, version, timestamp, True)
            return IngestionResult(source_id=source.source_id, status="inserted" if head is None else "updated",
                                   document_id=document_id, version=version)

    @staticmethod
    def _set_head(connection, source_id, document_id, version, timestamp, changed):
        connection.execute("""INSERT INTO knowledge_heads VALUES (?,?,?,?) ON CONFLICT(source_id)
            DO UPDATE SET active_version=excluded.active_version, last_checked_at=excluded.last_checked_at""",
                           (source_id, document_id, version, timestamp))
        if changed:
            connection.execute("UPDATE knowledge_meta SET revision=revision+1 WHERE id=1")

    def get_document(self, source_id, version=None):
        with self.connection() as connection:
            if version is None:
                row = connection.execute("""SELECT v.* FROM knowledge_versions v JOIN knowledge_heads h
                    ON h.document_id=v.document_id AND h.active_version=v.version WHERE h.source_id=?""",
                                         (source_id,)).fetchone()
            else:
                row = connection.execute("SELECT * FROM knowledge_versions WHERE source_id=? AND version=?",
                                         (source_id, version)).fetchone()
            return document_from_row(row)

    def revision(self):
        with self.connection() as connection:
            return connection.execute("SELECT revision FROM knowledge_meta WHERE id=1").fetchone()[0]

    def get_chunk(self, chunk_id):
        """Resolve a current or historical chunk without reactivating its version."""
        with self.connection() as connection:
            row = connection.execute("""SELECT c.*,v.source_id,v.source_url,v.title,v.retrieved_at,
                v.content_hash AS document_hash FROM knowledge_chunks c JOIN knowledge_versions v
                ON c.document_id=v.document_id AND c.version=v.version WHERE c.chunk_id=?""", (chunk_id,)).fetchone()
            return indexed_from_row(row)

    def snapshot(self):
        with self.connection() as connection:
            revision = connection.execute("SELECT revision FROM knowledge_meta WHERE id=1").fetchone()[0]
            rows = connection.execute("""SELECT c.*,v.source_id,v.source_url,v.title,v.retrieved_at,
                v.content_hash AS document_hash FROM knowledge_heads h JOIN knowledge_versions v
                ON h.document_id=v.document_id AND h.active_version=v.version JOIN knowledge_chunks c
                ON c.document_id=v.document_id AND c.version=v.version ORDER BY v.source_id,c.position""").fetchall()
            chunks = tuple(indexed_from_row(row) for row in rows)
            return revision, chunks

    def stats(self):
        with self.connection() as connection:
            return {
                "documents": connection.execute("SELECT count(*) FROM knowledge_heads").fetchone()[0],
                "versions": connection.execute("SELECT count(*) FROM knowledge_versions").fetchone()[0],
                "retained_chunks": connection.execute("SELECT count(*) FROM knowledge_chunks").fetchone()[0],
                "payload_bytes": connection.execute("SELECT coalesce(sum(payload_bytes),0) FROM knowledge_versions").fetchone()[0],
            }
