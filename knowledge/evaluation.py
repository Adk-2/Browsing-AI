"""Evaluation labels are consumed here only, never by chunking or retrieval."""

import math
import statistics
from time import perf_counter

from .evidence import extractive_answer, prepare_context, validate_quotes


def evaluate(retriever, questions, *, k=3):
    if type(k) is not int or not 1 <= k <= 20:
        raise ValueError("Evaluation k must be between one and twenty")
    rows = []
    refresh = getattr(retriever, "refresh", None)
    started = perf_counter()
    if callable(refresh):
        refresh(force=True)
    cold_ms = (perf_counter() - started) * 1000
    for question in questions:
        started = perf_counter()
        hits = retriever.search(question["question"], top_k=20)
        latency_ms = (perf_counter() - started) * 1000
        distinct = list(dict.fromkeys(hit.source_id for hit in hits))
        relevant = set(question["relevant_sources"])
        top = distinct[:k]
        found = relevant & set(top)
        context = prepare_context(question["question"], hits)
        answer = extractive_answer(context)
        evidence = {item.citation_id: item for item in context.items}
        citations_valid = all(citation in evidence for quote in answer.quotes for citation in quote.citation_ids)
        quote_sources = [evidence[quote.citation_ids[0]].source_id for quote in answer.quotes] if citations_valid else []
        rows.append({
            "id": question["id"], "category": question["category"], "question": question["question"],
            "relevant_sources": sorted(relevant), "retrieved_sources": top,
            "precision_at_k": len(found) / k if relevant else None,
            "recall_at_k": len(found) / len(relevant) if relevant else None,
            "reciprocal_rank": next((1 / rank for rank, source in enumerate(distinct, 1) if source in relevant), 0.0)
                               if relevant else None,
            "latency_ms": latency_ms, "answer_abstained": answer.abstained, "answer_reason": answer.reason,
            "citation_ids_valid": citations_valid,
            "verbatim_quotes_supported": validate_quotes(answer.quotes, context) if not answer.abstained else None,
            "quoted_sources": quote_sources, "quote_count": len(answer.quotes),
            "relevant_quote_count": sum(source in relevant for source in quote_sources),
        })
    answerable = [row for row in rows if row["relevant_sources"]]
    unanswerable = [row for row in rows if not row["relevant_sources"]]
    answered = [row for row in rows if not row["answer_abstained"]]
    latencies = sorted(row["latency_ms"] for row in rows)
    mean = lambda values: statistics.mean(values) if values else 0.0
    quote_count = sum(row["quote_count"] for row in rows)
    return {
        "k": k, "question_count": len(rows), "answerable_questions": len(answerable),
        "unanswerable_questions": len(unanswerable),
        "metric_unit": "source-level; top 20 chunks deduplicated to ranked sources; P/R at K; MRR within candidate set",
        "retrieval": {
            "precision_at_k": mean([row["precision_at_k"] for row in answerable]),
            "recall_at_k": mean([row["recall_at_k"] for row in answerable]),
            "mrr": mean([row["reciprocal_rank"] for row in answerable]),
            "unanswerable_empty_retrieval_rate": mean([not row["retrieved_sources"] for row in unanswerable]),
            "cold_index_build_ms": cold_ms,
            "latency_mean_ms": mean(latencies), "latency_median_ms": statistics.median(latencies) if latencies else 0.0,
            "latency_p95_ms": latencies[max(0, math.ceil(len(latencies) * 0.95) - 1)] if latencies else 0.0,
        },
        "grounding": {
            "mode": "offline extractive quotations; no claim of semantic answer correctness",
            "answers_returned": len(answered),
            "citation_validity_rate": mean([row["citation_ids_valid"] for row in answered]),
            "verbatim_support_rate": mean([row["verbatim_quotes_supported"] for row in answered]),
            "quote_source_precision": sum(row["relevant_quote_count"] for row in rows) / quote_count if quote_count else 0.0,
            "answerable_abstention_rate": mean([row["answer_abstained"] for row in answerable]),
            "unanswerable_abstention_rate": mean([row["answer_abstained"] for row in unanswerable]),
        },
        "failed_retrieval_ids": [row["id"] for row in answerable if row["recall_at_k"] < 1],
        "answerable_abstention_ids": [row["id"] for row in answerable if row["answer_abstained"]],
        "unanswerable_nonabstention_ids": [row["id"] for row in unanswerable if not row["answer_abstained"]],
        "per_question": rows,
    }
