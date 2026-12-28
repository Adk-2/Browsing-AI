"""Sparse TF-IDF/cosine baseline; no learned weights or evaluation labels."""

import math
import re
import threading
import unicodedata
from collections import Counter
from typing import Protocol, runtime_checkable

from .models import SearchHit, validate_search


STOP_WORDS = frozenset("""a an the and or of to in on at by for from with as is are was were be been
    being do does did can could would should will shall have has had i me my you your it its
    this that these those what which who when where why how please tell about after before
    into than then there here also any some all each their they them we our us s""".split())


def tokens(text):
    words = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold(), re.UNICODE)
    return [word for word in words if word not in STOP_WORDS and (len(word) > 1 or word.isdigit())]


def unit_vector(counts, idf):
    weights = {term: (1 + math.log(count)) * idf[term] for term, count in counts.items() if term in idf}
    length = math.sqrt(sum(weight * weight for weight in weights.values()))
    return {term: weight / length for term, weight in weights.items()} if length else {}


@runtime_checkable
class Retriever(Protocol):
    def search(self, query: str, *, top_k: int = 3) -> list[SearchHit]: ...


class TfidfRetriever:
    def __init__(self, store, *, min_score=0.1, tokenizer=tokens):
        validate_search("", 3, min_score)
        self.store = store
        self.min_score = min_score
        self.tokenizer = tokenizer
        self.index_revision = -1
        self.rebuild_count = 0
        self._lock = threading.RLock()
        self._chunks = ()
        self._vectors = []
        self._idf = {}

    def refresh(self, *, force=False):
        with self._lock:
            if not force and self.store.revision() == self.index_revision:
                return False
            revision, chunks = self.store.snapshot()
            counts = [Counter(self.tokenizer(item.chunk.text)) for item in chunks]
            frequencies = Counter()
            for count in counts:
                frequencies.update(count.keys())
            idf = {term: 1 + math.log((1 + len(chunks)) / (1 + frequency))
                   for term, frequency in frequencies.items()}
            vectors = [unit_vector(count, idf) for count in counts]
            self._chunks, self._vectors, self._idf = chunks, vectors, idf
            self.index_revision = revision
            self.rebuild_count += 1
            return True

    def search(self, query, *, top_k=3):
        validate_search(query, top_k, self.min_score)
        query_counts = Counter(self.tokenizer(query))
        if not query_counts:
            return []
        with self._lock:
            self.refresh()
            query_vector = unit_vector(query_counts, self._idf)
            if not query_vector:
                return []
            ranked = []
            for item, vector in zip(self._chunks, self._vectors):
                score = min(1.0, sum(weight * vector.get(term, 0.0) for term, weight in query_vector.items()))
                if score > 0 and score >= self.min_score:
                    ranked.append((score, item))
            ranked.sort(key=lambda pair: (-pair[0], pair[1].source_id, pair[1].chunk.position, pair[1].chunk.chunk_id))
            return [SearchHit(**item.model_dump(), score=score) for score, item in ranked[:top_k]]
