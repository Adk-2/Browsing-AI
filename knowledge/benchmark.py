"""Reproducible offline development/oracle/held-out comparison. Never call a model."""

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .failure_analysis import FIXTURES, diagnose, load_dataset, measure
from .models import Source
from .policy import StoragePolicy
from .retrieval import TfidfRetriever
from .selection import EvidencePipeline, normalized_tokens
from .store import KnowledgeStore


# Fixed after development trials, before the first held-out execution. Not fitted
# at runtime; held-out labels are consumed only by diagnostic scoring.
CHOSEN = {"candidate_depth": 20, "max_chunks": 5, "max_chars": 6000,
          "retrieval": "original_tfidf", "selection": "typed_facets_with_legacy_single_request_fallback"}


def build_store(path, documents):
    """Synthetic direct ingestion with explicit source grants; no HTTP timing mixed in."""
    sources = {d["source_id"]: Source(source_id=d["source_id"], url="http://127.0.0.1:8081/"+d["source_id"])
               for d in documents}
    store = KnowledgeStore(path, policy=StoragePolicy({s.source_id: s.url for s in sources.values()}))
    for document in documents:
        store.put(sources[document["source_id"]], document["title"], document["text"])
    return store


def validate_manifest():
    manifest = json.loads((FIXTURES / "evaluation_manifest.json").read_text(encoding="utf-8"))
    for name, expected in manifest["files"].items():
        if hashlib.sha256((FIXTURES/name).read_bytes()).hexdigest() != expected:
            raise ValueError("Frozen evaluation fixture changed: "+name)
    return manifest


def run(*, include_heldout=False, repeats=5):
    if type(repeats) is not int or not 1 <= repeats <= 20:
        raise ValueError("Timing repetitions must be 1–20")
    result = {"manifest": validate_manifest(), "chosen_configuration": CHOSEN,
              "live_llm_calls": 0, "model_downloads": 0, "semantic": "unavailable/not executed",
              "correctness_definition": "strict labelled sufficient-span completeness and correct source; not human semantic scoring",
              "labels": "assistant-authored before tuning; no external human annotations or model judge"}
    with TemporaryDirectory() as temporary:
        documents, questions = load_dataset("development")
        store = build_store(Path(temporary)/"development.sqlite3", documents)
        result["root_causes"] = diagnose(store, TfidfRetriever(store), questions)
        result["development"] = {}
        for name, normalize, improved in [("baseline", False, False), ("normalization_only", True, False),
                                           ("selection_only", False, True), ("combined_rejected", True, True)]:
            options = {"tokenizer": normalized_tokens} if normalize else {}
            pipeline = EvidencePipeline(TfidfRetriever(store, **options), improved=improved)
            result["development"][name] = measure(pipeline, questions, repeats=repeats)
        result["depth_context_sweep"] = []
        for depth in (3, 10, 20):
            for chunks in (1, 3, 5):
                pipeline = EvidencePipeline(TfidfRetriever(store), depth=depth, max_chunks=chunks)
                result["depth_context_sweep"].append(measure(pipeline, questions, repeats=1))
        # Final timings alternate order across two passes to expose timing variation.
        result["paired_comparison"] = {}
        datasets = [("development", store, questions)]
        if include_heldout:
            documents, questions = load_dataset("heldout")
            datasets.append(("heldout", build_store(Path(temporary)/"heldout.sqlite3", documents), questions))
        for name, corpus, questions in datasets:
            paired = []
            for ordering in ((False, True), (True, False)):
                pair = {}
                for improved in ordering:
                    label = "improved" if improved else "baseline"
                    pair[label] = measure(EvidencePipeline(TfidfRetriever(corpus), improved=improved),
                                          questions, repeats=repeats)
                paired.append(pair)
            result["paired_comparison"][name] = {"corpus": corpus.stats(), "passes": paired}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-heldout", action="store_true", help="Score frozen configuration on held-out data")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(include_heldout=args.include_heldout, repeats=args.repeats)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({"chosen": CHOSEN, "output": str(args.output),
                      "comparisons": {name: {kind: report["metrics"] for kind,report in data["passes"][0].items()}
                                      for name,data in result["paired_comparison"].items()}}, indent=2))


if __name__ == "__main__":
    main()
