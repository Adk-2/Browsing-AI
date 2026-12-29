"""Offline by default. Live generation requires a deliberate separate invocation."""

import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter

from knowledge.evidence import GenerationAdapter, SYSTEM_MESSAGE, extractive_answer, prepare_context, validate_quotes
from knowledge.models import SearchHit
from knowledge.retrieval import TfidfRetriever, tokens
from research_workflow.graph import ResearchWorkflow
from research_workflow.operations import CorrectiveClient, checked_answer
from research_workflow.state import ResearchBudgets

from .dataset import MANIFEST_SHA256, evaluation_corpus, fingerprint, load_dataset
from .provider import EvaluationClient, MODEL, live_client, usage_summary


def contexts(query, hits):
    return {"A": prepare_context(query, hits), "B": prepare_context(query, hits),
            "C": prepare_context(query, hits, min_coverage=0.5)}


def oracle_context(question, chunks):
    """Label-selected supporting chunks: diagnosis only, never production selection."""
    hits = [SearchHit(**chunk.model_dump(), score=1.0) for chunk in chunks if any(
        s["source_id"] == chunk.source_id and s["text"] in chunk.chunk.text for s in question["support"])]
    return prepare_context(question["question"], hits, min_score=0, min_coverage=0)


def coverage(question, items, *, chunk=False):
    supports = question["support"]
    if not supports:
        return None
    return sum(any(s["source_id"] == item.source_id and s["text"] in (
        item.chunk.text if chunk else item.excerpt) for item in items) for s in supports) / len(supports)


def measurements(question, hits, context, retrieval_ms):
    relevant_sources = {s["source_id"] for s in question["support"]}
    found = {hit.source_id for hit in hits}
    candidates = [hit for hit in hits[:20] if hit.score >= 0.15]
    terms = set(tokens(question["question"]))
    retained = set(tokens(" ".join(hit.chunk.text for hit in candidates)))
    return {"retrieval_ms": retrieval_ms,
            "retrieval_recall_at_20": len(relevant_sources & found) / len(relevant_sources) if relevant_sources else None,
            "support_span_recall_at_20": coverage(question, hits, chunk=True),
            "context_support_span_recall": coverage(question, context.items),
            "context_reason": context.reason, "context_chars": len(context.serialized),
            "context_chunks": len(context.items), "score_gate_candidates": len(candidates),
            "prepack_term_coverage": len(terms & retained) / max(1, len(terms))}


def answer_record(question, config, phase, answer, context, *, latency_ms, state, calls=0, corrections=0):
    valid = answer is not None and (answer.abstained and not answer.quotes or validate_quotes(answer.quotes, context))
    # Never export malformed, unsupported or raw provider output. Only approved exact quotations.
    output = answer.model_dump(mode="json") if valid else None
    row = {"question_id": question["id"], "configuration": config, "phase": phase, "state": state,
           "answer": output, "latency_ms": latency_ms, "graph_model_attempts": calls,
           "corrections": corrections, "citation_validity": bool(valid) if output and output["quotes"] else None,
           "false_abstention": bool(answer.abstained) if valid and state in {"completed", "abstained"} and question["answerable"] else None,
           "answered_unanswerable": not answer.abstained if valid and state in {"completed", "abstained"} and not question["answerable"] else None,
           "manual_review": None}
    cited = {cid for quote in answer.quotes for cid in quote.citation_ids} if valid else set()
    row["citations"] = [{"citation_id": item.citation_id, "source_id": item.source_id,
                         "version": item.version, "chunk_position": item.chunk_position}
                        for item in context.items if item.citation_id in cited]
    row["context_sha256"] = hashlib.sha256(context.serialized.encode()).hexdigest()
    row["answer_id"] = fingerprint({key: row[key] for key in (
        "question_id", "configuration", "phase", "state", "answer", "citations", "context_sha256")})
    return row


def oracle_generate(context, client):
    """Separate oracle intervention, same adapter/checks and existing per-run bounds."""
    budgets = ResearchBudgets(max_model_calls=2)
    started = perf_counter()
    answer, calls = None, 0
    for attempt in range(budgets.max_model_calls):
        if client.stopped or not client.remaining or perf_counter() - started >= budgets.execution_seconds:
            break
        calls += 1
        raw = GenerationAdapter(CorrectiveClient(client) if attempt else client).prepare(context)
        if perf_counter() - started >= budgets.execution_seconds:
            break
        answer = checked_answer(raw, context)
        if answer is not None:
            break
    return answer, calls, (perf_counter() - started) * 1000


def evaluate(*, live_generation=False, split="all", max_requests=12, oracle=False, client_factory=live_client):
    if type(live_generation) is not bool or type(oracle) is not bool or split not in {"development", "heldout", "all"}:
        raise ValueError("Invalid evaluation options")
    if type(max_requests) is not int or not 1 <= max_requests <= 12:
        raise ValueError("Evaluation request limit must be between one and twelve")
    dataset = load_dataset()  # Verify BEFORE creating any provider client or reading credentials.
    questions = [dict(q, split=part) for part in ("development", "heldout")
                 if split in (part, "all") for q in dataset[part]]
    report = {"version": 1, "mode": "live_generation" if live_generation else "offline",
              "model": MODEL, "snapshot_id": dataset["sources"]["snapshot_id"],
              "fixture_manifest_sha256": MANIFEST_SHA256,
              "prompt_sha256": hashlib.sha256(SYSTEM_MESSAGE.encode()).hexdigest(),
              "protocol": dataset["protocol"], "questions": questions, "results": [],
              "provider_attempts": [], "stop_code": None, "max_requests": max_requests,
              "semantic_judge": "manual source-based review required; no LLM judge",
              "cost": {"currency": "USD", "amount": 0 if not live_generation else None,
                       "note": "No provider requests offline. Live billed cost unavailable; actual usage reported separately."}}
    with evaluation_corpus(dataset) as store:
        retriever = TfidfRetriever(store)
        chunks = store.snapshot()[1]
        report["sources"] = [{"source_id": s["source_id"], "url": s["url"], "kind": s["kind"],
                              "content_sha256": hashlib.sha256(s["content"].encode()).hexdigest()}
                             for s in dataset["sources"]["sources"]]
        plans = []
        for question in questions:
            start = perf_counter()
            hits = retriever.search(question["question"], top_k=20)
            retrieval_ms = (perf_counter() - start) * 1000
            packed = contexts(question["question"], hits)
            oracle_evidence = oracle_context(question, chunks)
            plans.append((question, hits, packed, oracle_evidence, retrieval_ms))
        approved = {context.serialized for _, _, packed, evidence, _ in plans
                    for context in [*packed.values(), evidence] if not context.reason}
        owner, client = None, None
        if live_generation:
            try:
                owner = client_factory()
                client = EvaluationClient(owner, approved, max_requests=max_requests)
            except Exception:
                if owner is not None:
                    try:
                        owner.close()
                    except Exception:
                        pass
                owner = None
                report["stop_code"] = "provider_configuration_failure"
        try:
            for question, hits, packed, evidence, retrieval_ms in plans:
                for config in ("A", "B", "C"):
                    context = packed[config]
                    if config == "A":
                        result = ResearchWorkflow(retriever).run(question["question"])
                        row = answer_record(question, config, "primary", result.answer, context,
                                            latency_ms=result.elapsed_ms, state=result.status)
                    else:
                        # Reserve each eligible paired run's full two-attempt budget, so
                        # a cap cannot preferentially complete B and omit C for this question.
                        if config == "B":
                            needed = sum(2 for key in ("B", "C") if not packed[key].reason)
                            paired_allowed = client is not None and not client.stopped and client.remaining >= needed
                        if context.reason:
                            result = ResearchWorkflow(retriever, generation_enabled=True,
                                adapter=GenerationAdapter(client), relaxed_evidence_gate=config == "C",
                                budgets=ResearchBudgets(max_model_calls=2)).run(question["question"])
                            row = answer_record(question, config, "primary", result.answer, context,
                                                latency_ms=result.elapsed_ms, state=result.status)
                        elif live_generation and paired_allowed:
                            if not client.stopped:
                                client.label = (question["id"], config, "primary")
                                result = ResearchWorkflow(retriever, generation_enabled=True,
                                    adapter=GenerationAdapter(client), relaxed_evidence_gate=config == "C",
                                    budgets=ResearchBudgets(max_model_calls=2)).run(question["question"])
                                row = answer_record(question, config, "primary", result.answer, context,
                                    latency_ms=result.elapsed_ms, state=result.status, calls=result.model_calls,
                                    corrections=result.corrections)
                            else:
                                row = answer_record(question, config, "primary", None, context,
                                                    latency_ms=None, state="not_run_provider_stopped")
                        else:
                            state = ("not_run_live_required" if not live_generation else
                                     "not_run_provider_stopped" if client is None or client.stopped else "not_run_budget")
                            row = answer_record(question, config, "primary", None, context, latency_ms=None, state=state)
                    row.update(measurements(question, hits, context, retrieval_ms))
                    report["results"].append(row)
                # These deterministic shadows are NOT measurements of model interpretation.
                for config, context in (("C-extractive-shadow", packed["C"]), ("oracle-extractive", evidence)):
                    start = perf_counter()
                    answer = extractive_answer(context)
                    report["results"].append(answer_record(question, config, "diagnostic", answer, context,
                        latency_ms=(perf_counter() - start) * 1000, state="abstained" if answer.abstained else "completed"))
                base_coverage = coverage(question, hits, chunk=True)
                question["gate_diagnosis"] = ("not_answerable" if not question["answerable"] else
                    "retrieval_miss_or_incomplete" if base_coverage != 1 else
                    "score_gate_loss" if not any(hit.score >= 0.15 for hit in hits) else
                    "lexical_coverage_gate_loss" if packed["A"].reason == "insufficient_evidence" else
                    "bounded_packing_loss" if coverage(question, packed["A"].items) != 1 else
                    "support_retained_interpretation_requires_review")
            # Oracle MODEL experiments run last and share the SAME evaluation-wide cap.
            if oracle:
                for question, _, _, context, _ in plans:
                    if context.reason:
                        continue
                    answer, calls, elapsed = None, 0, None
                    state = "not_run_live_required"
                    if live_generation:
                        state = "not_run_provider_stopped" if client is None or client.stopped else "not_run_budget"
                        if client is not None and not client.stopped and client.remaining >= 2:
                            client.label = (question["id"], "oracle-generation", "diagnostic")
                            answer, calls, elapsed = oracle_generate(context, client)
                            state = "completed" if answer and not answer.abstained else "abstained" if answer else "failed"
                    report["results"].append(answer_record(question, "oracle-generation", "diagnostic", answer, context,
                        latency_ms=elapsed, state=state, calls=calls, corrections=max(0, calls - 1)))
        finally:
            if owner is not None:
                try:
                    owner.close()
                except Exception:
                    if client is not None:
                        client.stopped = client.stopped or "provider_close_failure"
        if client is not None:
            report["provider_attempts"] = client.attempts
            report["stop_code"] = client.stopped
    report["usage"] = usage_summary(report["provider_attempts"])
    for row in report["results"]:
        row["provider_usage"] = usage_summary([a for a in report["provider_attempts"] if
            (a["question_id"], a["configuration"], a["phase"]) == (row["question_id"], row["configuration"], row["phase"])])
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-generation", action="store_true",
        help="Explicitly authorize paid Groq generation using ONLY the pinned public fixture; never enabled by default")
    parser.add_argument("--split", choices=("development", "heldout", "all"), default="all")
    parser.add_argument("--oracle", action="store_true", help="Also request separate oracle-model diagnosis, sharing the 12-request cap")
    parser.add_argument("--max-requests", type=int, default=12)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    # Reject bad limits before client creation. No custom questions/corpora/prompts are accepted.
    if not 1 <= args.max_requests <= 12:
        parser.error("--max-requests must be between 1 and 12")
    try:
        report = evaluate(live_generation=args.live_generation, split=args.split,
                          max_requests=args.max_requests, oracle=args.oracle)
    except (ValueError, RuntimeError):
        parser.exit(2, "Evaluation failed: verify frozen fixtures and optional research dependencies.\n")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"mode": report["mode"], "questions": len(report["questions"]),
                      "usage": report["usage"], "stop_code": report["stop_code"]}))
    return 2 if report["stop_code"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
