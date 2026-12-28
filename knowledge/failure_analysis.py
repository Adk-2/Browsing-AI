"""Offline reference-evidence diagnostics. Labels never enter serving algorithms."""

import json
import statistics
from pathlib import Path
from time import perf_counter

from .evidence import Quotation, extractive_answer, prepare_context, validate_quotes
from .retrieval import tokens


FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "knowledge"


def load_dataset(name):
    """Join frozen question/evidence labels; fail on broken or incomplete annotations."""
    read = lambda filename: json.loads((FIXTURES / filename).read_text(encoding="utf-8"))
    if name == "development":
        documents, questions = read("corpus.json"), read("questions.json")
        labels = {row["id"]: row for row in read("development_evidence.json")}
        questions = [{**q, **labels[q["id"]]} for q in questions]
    elif name == "heldout":
        documents, questions = read("heldout_corpus.json"), read("heldout_questions.json")
    else:
        raise ValueError("Unknown evaluation dataset")
    bodies = {doc["source_id"]: doc["text"] for doc in documents}
    if len({q["id"] for q in questions}) != len(questions):
        raise ValueError("Duplicate question IDs")
    for question in questions:
        refs = question["required_evidence"]
        if {ref["source_id"] for ref in refs} != set(question["relevant_sources"]):
            raise ValueError("Evidence and source labels disagree")
        if any(ref["text"] not in bodies[ref["source_id"]] for ref in refs):
            raise ValueError("Reference evidence does not exist")
    return documents, questions


def reference_check(question, context, answer, *, conflict=False):
    """Strict reference-span completeness proxy, not a human semantic judgement."""
    evidence = {item.citation_id: item for item in context.items}
    supported = validate_quotes(answer.quotes, context) if not answer.abstained else None
    membership = all(cid in evidence for quote in answer.quotes for cid in quote.citation_ids)
    refs = question["required_evidence"]
    covered = [any(ref["text"] in quote.text and
                   any(evidence[cid].source_id == ref["source_id"] for cid in quote.citation_ids if cid in evidence)
                   for quote in answer.quotes) for ref in refs]
    cited_sources = {evidence[cid].source_id for quote in answer.quotes
                     for cid in quote.citation_ids if cid in evidence}
    source_correct = bool(answer.quotes) and cited_sources <= set(question["relevant_sources"])
    complete = (not answer.abstained and bool(refs) and all(covered) and source_correct
                and bool(supported) and membership and (not question["conflict"] or conflict))
    return {"reference_complete": complete, "reference_spans_covered": covered,
            "faithful": supported, "citation_membership": membership if not answer.abstained else None,
            "citation_source_correct": source_correct if not answer.abstained else None}


def oracle_hits(store, question):
    """Only diagnostic use: labelled sufficient spans choose actual persisted chunks."""
    from .models import SearchHit
    _, chunks = store.snapshot()
    result = []
    for item in chunks:
        doc = store.get_document(item.source_id)
        selected = False
        for ref in question["required_evidence"]:
            if ref["source_id"] != item.source_id:
                continue
            start = doc.content.index(ref["text"])
            end = start + len(ref["text"])
            if item.chunk.char_start < end and start < item.chunk.char_end:
                selected = True
        if selected:
            result.append(SearchHit(**item.model_dump(), score=1.0))
    return result


def diagnose(store, retriever, questions):
    rows = []
    for question in questions:
        hits = retriever.search(question["question"], top_k=20)
        context = prepare_context(question["question"], hits)
        answer = extractive_answer(context)
        checked = reference_check(question, context, answer)
        if not question["required_evidence"] or checked["reference_complete"]:
            continue
        oracle = oracle_hits(store, question)
        gate = prepare_context(question["question"], oracle)
        direct = prepare_context(question["question"], oracle, min_score=0, min_coverage=0)
        direct_answer = extractive_answer(direct)
        labelled_quotes = []
        for ref in question["required_evidence"]:
            item = next((item for item in direct.items if item.source_id == ref["source_id"]
                         and ref["text"] in item.excerpt), None)
            if item is not None:
                labelled_quotes.append(Quotation(text=ref["text"], citation_ids=[item.citation_id]))
        retrieved = {hit.source_id for hit in hits}
        upstream = not set(question["relevant_sources"]) <= retrieved
        required_present = all(any(ref["text"] in item.excerpt and item.source_id == ref["source_id"]
                                   for item in context.items) for ref in question["required_evidence"])
        categories = []
        if upstream:
            categories.append("retrieval")
        if context.reason:
            categories.append("evidence_selection")
        if not required_present:
            categories.append("missing_context")
        if question["conflict"]:
            categories.append("conflicting_evidence")
        direct_checked = reference_check(question, direct, direct_answer)
        if (not direct_checked["reference_complete"] or
                not answer.abstained and not checked["reference_complete"]):
            categories.append("answer_construction")
        # A failed exact-span proxy can also indicate interpretation, not false content.
        if question["category"] == "paraphrase":
            categories.append("ambiguity")
        terms = set(tokens(question["question"]))
        body_terms = set(tokens(" ".join(hit.chunk.text for hit in hits if hit.score >= 0.15)))
        rows.append({"id": question["id"], "question": question["question"],
                     "was_abstention": answer.abstained, "categories": categories,
                     "location": "upstream_and_downstream" if upstream and gate.reason else
                                 "upstream" if upstream else "downstream",
                     "retrieved": [{"source_id": h.source_id, "position": h.chunk.position, "score": h.score} for h in hits],
                     "context_reason": context.reason, "context_sources": [i.source_id for i in context.items],
                     "coverage": len(terms & body_terms) / max(1, len(terms)), "missing_query_terms": sorted(terms-body_terms),
                     "oracle_chunk_ids": [hit.chunk.chunk_id for hit in oracle],
                     "oracle_same_gate_reason": gate.reason,
                     "oracle_bypass_gate": {"abstained": direct_answer.abstained, "reason": direct_answer.reason,
                                            **direct_checked},
                     "oracle_label_quotes_valid": (len(labelled_quotes) == len(question["required_evidence"])
                                                    and validate_quotes(labelled_quotes, direct)),
                     "baseline": checked})
    return rows


def summarize(rows):
    """Every denominator is explicit; abstentions have no vacuous citation credit."""
    answerable = [row for row in rows if row["answerable"]]
    unanswerable = [row for row in rows if not row["answerable"]]
    returned = [row for row in rows if not row["abstained"]]
    mean = lambda seq: statistics.mean(seq) if seq else None
    return {"questions": len(rows), "answerable": len(answerable), "returned": len(returned),
            "answer_coverage": mean([not row["abstained"] for row in answerable]),
            "reference_complete_count": sum(row["reference_complete"] for row in returned),
            "correctness_proxy_on_returned": mean([row["reference_complete"] for row in returned]),
            "correct_answer_rate": mean([row["reference_complete"] for row in answerable]),
            "faithfulness": mean([row["faithful"] for row in returned]),
            "citation_membership": mean([row["citation_membership"] for row in returned]),
            "citation_source_correctness": mean([row["citation_source_correct"] for row in returned]),
            "abstention_accuracy": mean([row["abstained"] != row["answerable"] for row in rows]),
            "unanswerable_abstention": mean([row["abstained"] for row in unanswerable]),
            "false_abstention_ids": [row["id"] for row in answerable if row["abstained"]],
            "incomplete_answer_ids": [row["id"] for row in returned if not row["reference_complete"]],
            "false_answer_ids": [row["id"] for row in unanswerable if not row["abstained"]],
            "precision_at_3": mean([row["precision_at_3"] for row in answerable]),
            "recall_at_3": mean([row["recall_at_3"] for row in answerable]),
            "candidate_recall": mean([row["candidate_recall"] for row in answerable]),
            "mrr": mean([row["rr"] for row in answerable])}


def measure(pipeline, questions, *, repeats=5):
    """Quality once, repeated warm timings; a caller alternates pipeline ordering."""
    rows, search_ms, end_ms = [], [], []
    started = perf_counter()
    pipeline.retriever.refresh(force=True)
    cold_ms = (perf_counter()-started)*1000
    for iteration in range(repeats):
        for question in questions:
            started = perf_counter()
            hits = pipeline.retriever.search(question["question"], top_k=pipeline.depth)
            search_ms.append((perf_counter()-started)*1000)
            context, answer, conflict = pipeline.prepare(question["question"], hits)
            end_ms.append((perf_counter()-started)*1000)
            if iteration:
                continue
            ranked = list(dict.fromkeys(hit.source_id for hit in hits))
            relevant = set(question["relevant_sources"])
            rows.append({"id": question["id"], "answerable": bool(relevant), "abstained": answer.abstained,
                         "reason": answer.reason, "conflict": conflict,
                         "precision_at_3": len(relevant & set(ranked[:3]))/3 if relevant else None,
                         "recall_at_3": len(relevant & set(ranked[:3]))/len(relevant) if relevant else None,
                         "candidate_recall": len(relevant & set(ranked))/len(relevant) if relevant else None,
                         "rr": next((1/i for i,s in enumerate(ranked,1) if s in relevant),0) if relevant else None,
                         "ranked_sources": ranked, "context_chars": len(context.serialized),
                         "context_chunks": len(context.items),
                         "quotes": [quote.model_dump() for quote in answer.quotes],
                         **reference_check(question, context, answer, conflict=conflict)})
    timing = lambda values: {"mean_ms": statistics.mean(values), "median_ms": statistics.median(values),
                             "p95_ms": sorted(values)[max(0, __import__('math').ceil(len(values)*.95)-1)]}
    return {"metrics": summarize(rows), "rows": rows, "cold_index_ms": cold_ms,
            "search_latency": timing(search_ms), "search_and_answer_latency": timing(end_ms),
            "timed_queries": len(search_ms), "depth": pipeline.depth, "max_chunks": pipeline.max_chunks}
