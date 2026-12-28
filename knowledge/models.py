"""Immutable document/chunk metadata and bounded configuration."""

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Source(KnowledgeModel):
    source_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")
    url: str = Field(min_length=1, max_length=2048)


@dataclass(frozen=True)
class Chunking:
    size_words: int = 80
    overlap_words: int = 20

    def __post_init__(self):
        if (type(self.size_words) is not int or not 1 <= self.size_words <= 1000
                or type(self.overlap_words) is not int or not 0 <= self.overlap_words < self.size_words):
            raise ValueError("Chunk size must be 1–1000 words with a smaller nonnegative overlap")


@dataclass(frozen=True)
class CorpusLimits:
    max_document_bytes: int = 100_000
    max_documents: int = 100
    max_corpus_bytes: int = 4_000_000
    max_chunks_per_document: int = 1000
    max_total_chunks: int = 10_000
    max_versions_per_source: int = 20
    max_batch_sources: int = 32

    def __post_init__(self):
        for value in vars(self).values():
            if type(value) is not int or not 1 <= value <= 100_000_000:
                raise ValueError("Corpus limits must be bounded positive integers")


class Document(KnowledgeModel):
    document_id: str
    source_id: str
    source_url: str
    title: str
    retrieved_at: datetime
    content_hash: str
    version: int = Field(ge=1)
    content: str
    size_words: int
    overlap_words: int


class Chunk(KnowledgeModel):
    chunk_id: str
    document_id: str
    version: int
    position: int
    word_start: int
    word_end: int
    char_start: int
    char_end: int
    content_hash: str
    text: str


class IndexedChunk(KnowledgeModel):
    chunk: Chunk
    source_id: str
    source_url: str
    title: str
    retrieved_at: datetime
    document_hash: str


class SearchHit(IndexedChunk):
    score: float = Field(ge=0, le=1, allow_inf_nan=False)


class IngestionResult(KnowledgeModel):
    source_id: str
    status: Literal["inserted", "updated", "unchanged", "rejected", "read_failed"]
    document_id: str | None = None
    version: int | None = None
    error_code: str | None = None


class KnowledgeError(RuntimeError):
    """Fixed application code; never carry research text in errors."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def validate_search(query, top_k, min_score):
    if not isinstance(query, str) or len(query) > 1000:
        raise ValueError("Query must be a string of at most 1000 characters")
    if type(top_k) is not int or not 1 <= top_k <= 20:
        raise ValueError("top_k must be between one and twenty")
    if (isinstance(min_score, bool) or not isinstance(min_score, (int, float))
            or not math.isfinite(min_score) or not 0 <= min_score <= 1):
        raise ValueError("Minimum similarity must be between zero and one")
