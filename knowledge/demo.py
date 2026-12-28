"""Local authorized HTML ingestion, persistent corpus rebuild and measured retrieval."""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from .evaluation import evaluate
from .evidence import extractive_answer, prepare_context
from .fixtures import corpus_server, evaluation_questions
from .ingestion import KnowledgeIngestor
from .retrieval import TfidfRetriever
from .semantic import LocalSentenceRetriever, semantic_availability
from .store import KnowledgeStore


def demonstrate(path, *, evaluate_only=False, semantic_model=None):
    ingestion = None
    if not evaluate_only:
        with corpus_server() as fixture:
            store = KnowledgeStore(path, policy=fixture.policy)
            ingestor = KnowledgeIngestor(store)
            started = perf_counter()
            first = asyncio.run(ingestor.ingest(fixture.sources))
            second = asyncio.run(ingestor.ingest(fixture.sources))
            if any(item.status not in {"inserted", "unchanged", "updated"} for item in first):
                raise RuntimeError("Controlled ingestion failed")
            if any(item.status != "unchanged" for item in second):
                raise RuntimeError("Duplicate ingestion changed the corpus")
            ingestion = {"sources": len(first), "unchanged_on_second_pass": len(second),
                         "elapsed_seconds_including_two_browser_batches": perf_counter() - started}
    # Fresh objects read persisted chunks; no in-memory index is serialized.
    store = KnowledgeStore(path)
    retriever = TfidfRetriever(store)
    questions = evaluation_questions()
    lexical = evaluate(retriever, questions)
    reason = semantic_availability(semantic_model)
    if reason:
        semantic = {"status": "skipped", "reason": reason, "model_downloads": 0}
    else:
        import os
        semantic_retriever = LocalSentenceRetriever(store, semantic_model or os.environ["BROWSING_AI_SENTENCE_MODEL_PATH"])
        semantic = {"status": "executed", "evaluation": evaluate(semantic_retriever, questions)}
    query = "battery backup"
    context = prepare_context(query, retriever.search(query))
    answer = extractive_answer(context)
    return {"corpus": store.stats(), "ingestion": ingestion, "lexical": lexical, "semantic": semantic,
            "extractive_demo": {"query": query, "answer": answer.model_dump(mode="json"),
                                "sources": [item.model_dump() for item in context.items]},
            "live_llm_calls": 0, "remote_embedding_calls": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, help="Explicit persistent knowledge corpus; default is a disposable demo")
    parser.add_argument("--evaluate-only", action="store_true", help="Read an existing corpus without HTML fetching")
    parser.add_argument("--output", type=Path, help="Full evaluation JSON, including per-question failures")
    parser.add_argument("--semantic-model", type=Path, help="Existing trusted local model directory; never download")
    args = parser.parse_args()
    if args.evaluate_only and (args.db is None or not args.db.is_file()):
        parser.error("--evaluate-only requires an existing --db")
    with TemporaryDirectory() as temporary:
        result = demonstrate(args.db or Path(temporary) / "knowledge.sqlite3",
                             evaluate_only=args.evaluate_only, semantic_model=args.semantic_model)
        if args.output:
            args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
        summary = {**result, "lexical": {key: value for key, value in result["lexical"].items() if key != "per_question"}}
        print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
