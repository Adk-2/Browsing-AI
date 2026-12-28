"""Optional local-files-only experiment, unverified when extras/model are absent."""

import importlib.util
import os
import threading
from pathlib import Path

from .models import SearchHit, validate_search


def semantic_availability(model_path=None):
    if importlib.util.find_spec("sentence_transformers") is None:
        return "sentence_transformers_not_installed"
    path = model_path or os.getenv("BROWSING_AI_SENTENCE_MODEL_PATH")
    if not path or not Path(path).is_dir():
        return "approved_local_model_directory_unavailable"
    if not (Path(path) / "modules.json").is_file():
        return "local_sentence_transformer_configuration_missing"
    return None


class LocalSentenceRetriever:
    def __init__(self, store, model_path, *, min_score=0.25):
        reason = semantic_availability(model_path)
        if reason:
            raise RuntimeError(reason)
        validate_search("", 3, min_score)
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer(
            str(Path(model_path).resolve()), device="cpu", local_files_only=True,
            trust_remote_code=False, token=False,
            model_kwargs={"local_files_only": True, "use_safetensors": True},
        )
        self.store, self.min_score = store, min_score
        self.index_revision = -1
        self._lock = threading.RLock()
        self._chunks, self._matrix = (), None

    def refresh(self, *, force=False):
        with self._lock:
            if not force and self.store.revision() == self.index_revision:
                return False
            revision, chunks = self.store.snapshot()
            matrix = self.model.encode([item.chunk.text for item in chunks], normalize_embeddings=True,
                                       show_progress_bar=False) if chunks else None
            self._chunks, self._matrix, self.index_revision = chunks, matrix, revision
            return True

    def search(self, query, *, top_k=3):
        validate_search(query, top_k, self.min_score)
        if not query.strip():
            return []
        with self._lock:
            self.refresh()
            if not self._chunks:
                return []
            vector = self.model.encode([query], normalize_embeddings=True, show_progress_bar=False)[0]
            scores = self._matrix @ vector
            ranked = sorted(((float(score), item) for score, item in zip(scores, self._chunks)
                             if score > 0 and score >= self.min_score),
                            key=lambda pair: (-pair[0], pair[1].source_id, pair[1].chunk.position))
            return [SearchHit(**item.model_dump(), score=min(1.0, score)) for score, item in ranked[:top_k]]
