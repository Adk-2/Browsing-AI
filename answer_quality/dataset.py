"""Only the pinned, reviewed package fixture can enter this evaluation corpus."""

import hashlib
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from knowledge.models import Source
from knowledge.policy import StoragePolicy
from knowledge.store import KnowledgeStore


FIXTURES = Path(__file__).parent / "fixtures"
MANIFEST_SHA256 = "b1a14f408919036c7b249153c963cf74caf92b28fe145f3698f2fb6d042dd391"


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def load_dataset():
    try:
        manifest_bytes = (FIXTURES / "manifest.json").read_bytes()
        if hashlib.sha256(manifest_bytes).hexdigest() != MANIFEST_SHA256:
            raise ValueError
        manifest = json.loads(manifest_bytes)
        expected = {"sources.json", "development.json", "heldout.json", "protocol.json"}
        if set(manifest) != expected:
            raise ValueError
        loaded = {}
        for name in sorted(expected):
            payload = (FIXTURES / name).read_bytes()
            if hashlib.sha256(payload).hexdigest() != manifest[name]:
                raise ValueError
            loaded[name[:-5]] = json.loads(payload)
        sources = {s["source_id"]: s for s in loaded["sources"]["sources"]}
        questions = loaded["development"] + loaded["heldout"]
        if len({q["id"] for q in questions}) != len(questions):
            raise ValueError
        for question in questions:
            for support in question["support"]:
                if support["text"] not in sources[support["source_id"]]["content"]:
                    raise ValueError
        return loaded
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError("Frozen evaluation fixture failed verification") from None


@contextmanager
def evaluation_corpus(dataset):
    """Fresh isolated database; never opens .local, history, or a caller corpus."""
    sources = dataset["sources"]["sources"]
    with TemporaryDirectory(prefix="browsing-ai-m17-") as directory:
        store = KnowledgeStore(Path(directory) / "public-evaluation.sqlite3",
                               policy=StoragePolicy({s["source_id"]: s["url"] for s in sources}))
        for item in sources:
            store.put(Source(source_id=item["source_id"], url=item["url"]), item["title"], item["content"],
                      retrieved_at=datetime(2026, 12, 29, tzinfo=timezone.utc))
        yield store
