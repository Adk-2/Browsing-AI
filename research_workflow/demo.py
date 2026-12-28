"""Offline graph paths, mocked generation and identical-input procedural comparison."""

import argparse
import json
import math
import statistics
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import Mock

from knowledge.evidence import GenerationAdapter, extractive_answer, prepare_context
from knowledge.fixtures import corpus_documents, evaluation_questions
from knowledge.models import Source
from knowledge.policy import StoragePolicy
from knowledge.retrieval import TfidfRetriever
from knowledge.store import KnowledgeStore
from llm import LLMClient

from .graph import ResearchWorkflow
from .state import ResearchBudgets


@contextmanager
def mocked_generation(responses):
    """Existing LLMClient/adapter, SDK fully mocked; no Groq client is constructed."""
    transport = Mock()
    transport.chat.completions.create.side_effect = [SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text, tool_calls=()))], usage=None,
    ) for text in responses]
    client = LLMClient(model="openai/gpt-oss-20b", groq_client=transport)
    try:
        yield GenerationAdapter(client), transport
    finally:
        client.close()


def procedural(retriever, query, budgets):
    hits = retriever.search(query, top_k=budgets.candidate_depth)
    context = prepare_context(query, hits, max_chunks=budgets.context_chunks, max_chars=budgets.context_chars)
    return context, extractive_answer(context)


def sanitized_result(result):
    """Intentionally exclude query, answer text, source URLs, raw context and model output."""
    return result.model_dump(mode="json", exclude={"answer", "references"})


def compare(retriever, *, repeats=5):
    budgets = ResearchBudgets()
    workflow = ResearchWorkflow(retriever, budgets=budgets)
    graph_ms, procedural_ms, mismatches = [], [], set()
    for iteration in range(repeats):
        for question in evaluation_questions():
            # Alternate ordering on successive iterations, using the same corpus/index/settings.
            results = {}
            for kind in (("graph", "procedural") if iteration % 2 == 0 else ("procedural", "graph")):
                started = perf_counter()
                if kind == "graph":
                    result = workflow.run(question["question"])
                    results[kind] = result.answer
                    if result.status == "failed":
                        mismatches.add(question["id"])
                    graph_ms.append((perf_counter()-started)*1000)
                else:
                    results[kind] = procedural(retriever, question["question"], budgets)[1]
                    procedural_ms.append((perf_counter()-started)*1000)
            if results["graph"] != results["procedural"]:
                mismatches.add(question["id"])
    stats = lambda values: {"mean_ms": statistics.mean(values), "median_ms": statistics.median(values),
                            "p95_ms": sorted(values)[math.ceil(len(values)*.95)-1]}
    return {"questions": len(evaluation_questions()), "repetitions": repeats,
            "timed_runs_per_pipeline": len(graph_ms), "mismatch_ids": sorted(mismatches),
            "graph": stats(graph_ms), "procedural": stats(procedural_ms),
            "semantic_accuracy_change": "not assessed; identical outputs do not repair known answer failures"}


def demonstrate(store):
    retriever = TfidfRetriever(store)
    query = "battery backup"
    context, original = procedural(retriever, query, ResearchBudgets())
    if original.abstained:
        raise ValueError("Demonstration requires the existing approved synthetic corpus")
    valid_json = json.dumps({"abstain": False, "quotes": [q.model_dump() for q in original.quotes]})
    cases = {
        "successful_retrieval": sanitized_result(ResearchWorkflow(retriever).run(query)),
        "insufficient_evidence": sanitized_result(ResearchWorkflow(retriever).run("Jupiter lunar exploration")),
        "conflict_opt_in": sanitized_result(ResearchWorkflow(retriever, experimental_selector=True).run("boil drinking water")),
    }
    for name, replies, calls in (
        ("invalid_output_recovery", ["not JSON", valid_json], 2),
        ("retry_exhausted", ["not JSON", "not JSON"], 2),
        ("model_budget_exhausted", ["not JSON", valid_json], 1),
    ):
        with mocked_generation(replies) as (adapter, sdk):
            result = ResearchWorkflow(retriever, generation_enabled=True, adapter=adapter,
                                      budgets=ResearchBudgets(max_model_calls=calls)).run(query)
            cases[name] = {**sanitized_result(result), "mock_sdk_calls": sdk.chat.completions.create.call_count}
    return {"cases": cases, "comparison": compare(retriever), "live_llm_calls": 0,
            "model_downloads": 0, "external_tracing": False, "raw_state_persisted": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, help="Existing approved synthetic corpus; read only, no re-ingestion")
    parser.add_argument("--output", type=Path, help="Explicit sanitized demonstration/trace report")
    args = parser.parse_args()
    if args.db is not None and not args.db.is_file():
        parser.error("--db must name an existing approved synthetic corpus")
    with TemporaryDirectory() as temporary:
        if args.db:
            store = KnowledgeStore(args.db)
        else:
            docs = corpus_documents()
            sources = {doc["source_id"]: Source(source_id=doc["source_id"],
                       url="http://127.0.0.1:8081/"+doc["source_id"]) for doc in docs}
            store = KnowledgeStore(Path(temporary)/"demo.sqlite3",
                                   policy=StoragePolicy({s.source_id:s.url for s in sources.values()}))
            for doc in docs:
                store.put(sources[doc["source_id"]], doc["title"], doc["text"])
        result = demonstrate(store)
        if args.output:
            args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
