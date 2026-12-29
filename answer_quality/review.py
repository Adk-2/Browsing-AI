"""Manual source-based judgments bound to actual answers; never calls an LLM."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

from .dataset import fingerprint, load_dataset


def review_packet(report):
    dataset = load_dataset()
    sources = {s["source_id"]: s for s in dataset["sources"]["sources"]}
    questions = {q["id"]: q for q in dataset["development"] + dataset["heldout"]}
    return [{"answer_id": row["answer_id"], "question_id": row["question_id"],
             "configuration": row["configuration"], "phase": row["phase"],
             "question": questions[row["question_id"]], "actual_answer": row["answer"],
             "citation_attribution": row["citations"],
             "source_evidence": [sources[sid] for sid in dict.fromkeys(
                 [s["source_id"] for s in questions[row["question_id"]]["support"]]
                 + [s["source_id"] for s in row["citations"]])],
             "correctness": None, "relevance": None, "faithfulness": None, "note": ""}
            for row in report["results"] if row["answer"] is not None and row["state"] in {"completed", "abstained"}]


def apply_reviews(report, judgments):
    if isinstance(judgments, dict):
        if (judgments.get("fixture_manifest_sha256") != report["fixture_manifest_sha256"]
                or judgments.get("prompt_sha256") != report["prompt_sha256"]):
            raise ValueError("Manual review belongs to a different frozen experiment")
        judgments = judgments["judgments"]
    rows = {r["answer_id"]: r for r in report["results"]}
    if len({j["answer_id"] for j in judgments}) != len(judgments):
        raise ValueError("Duplicate manual judgment")
    for item in judgments:
        row = rows.get(item["answer_id"])
        if row is None or row["answer"] is None or row["state"] not in {"completed", "abstained"}:
            raise ValueError("Judgment does not identify an evaluated answer")
        identity = {key: row[key] for key in (
            "question_id", "configuration", "phase", "state", "answer", "citations", "context_sha256")}
        if fingerprint(identity) != row["answer_id"]:
            raise ValueError("Answer changed since manual review")
        if (item["correctness"] not in {"correct", "partial", "incorrect"}
                or item["relevance"] not in {"relevant", "mixed", "irrelevant", "not_applicable"}
                or item["faithfulness"] not in {"faithful", "unfaithful", "not_applicable"}
                or not isinstance(item["note"], str) or len(item["note"]) > 1000):
            raise ValueError("Invalid manual judgment")
        empty = not row["answer"]["quotes"]
        if empty != (item["relevance"] == "not_applicable") or empty != (item["faithfulness"] == "not_applicable"):
            raise ValueError("Quotation judgments must match answer coverage")
        row["manual_review"] = {key: item[key] for key in ("correctness", "relevance", "faithfulness", "note")}
    report["summary"] = summarize(report)
    return report


def ratio(rows, field):
    values = [r[field] for r in rows if r.get(field) is not None]
    return {"numerator": sum(values), "denominator": len(values), "value": mean(values) if values else None}


def summarize(report):
    splits = {q["id"]: q["split"] for q in report["questions"]}
    groups = defaultdict(list)
    for row in report["results"]:
        groups[(splits[row["question_id"]], row["configuration"], row["phase"])].append(row)
    output = []
    for (split, config, phase), rows in groups.items():
        assessed = [r for r in rows if r["manual_review"] is not None]
        relevant = [r["manual_review"]["relevance"] == "relevant" for r in assessed if r["answer"]["quotes"]]
        faithful = [r["manual_review"]["faithfulness"] == "faithful" for r in assessed if r["answer"]["quotes"]]
        output.append({"split": split, "configuration": config, "phase": phase, "questions": len(rows),
            "completed_or_abstained": sum(r["state"] in {"completed", "abstained"} for r in rows),
            "not_run": sum(r["state"].startswith("not_run") for r in rows),
            "failures": sum(r["state"] == "failed" for r in rows),
            "manual_correct": sum(r["manual_review"]["correctness"] == "correct" for r in assessed),
            "manual_partial": sum(r["manual_review"]["correctness"] == "partial" for r in assessed),
            "manual_reviewed": len(assessed), "manual_correctness": mean(
                r["manual_review"]["correctness"] == "correct" for r in assessed) if assessed else None,
            "evidence_relevance": {"numerator": sum(relevant), "denominator": len(relevant)},
            "semantic_faithfulness": {"numerator": sum(faithful), "denominator": len(faithful)},
            **{field: ratio(rows, field) for field in ("retrieval_recall_at_20", "support_span_recall_at_20",
                "context_support_span_recall", "citation_validity", "false_abstention", "answered_unanswerable")},
            "mean_latency_ms": mean(r["latency_ms"] for r in rows if r["latency_ms"] is not None)
                if any(r["latency_ms"] is not None for r in rows) else None,
            "provider_attempts": sum(r["provider_usage"]["provider_attempts"] for r in rows),
            "total_tokens_reported": sum(r["provider_usage"]["tokens"]["total_tokens"] for r in rows)})
    # Missing/failed runs never silently become incorrect model answers or abstentions.
    primary = {(r["question_id"], r["configuration"]): r for r in report["results"] if r["phase"] == "primary"}
    paired = [qid for qid in splits if all(primary[qid, key]["manual_review"] is not None for key in ("A", "B", "C"))]
    return {"groups": output, "fully_reviewed_primary_comparison_ids": paired,
            "paired_correct": {key: sum(primary[qid, key]["manual_review"]["correctness"] == "correct" for qid in paired)
                               for key in ("A", "B", "C")},
            "note": "Only fully reviewed A/B/C question triples are comparable. Diagnostic shadows are not model results."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--judgments", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    report = json.loads(args.report.read_text(encoding="utf-8"))
    try:
        value = apply_reviews(report, json.loads(args.judgments.read_text(encoding="utf-8"))) if args.judgments else review_packet(report)
    except (ValueError, KeyError, TypeError):
        parser.exit(2, "Manual review failed verification.\n")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
