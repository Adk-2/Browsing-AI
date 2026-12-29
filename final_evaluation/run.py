"""Bounded release evaluation using existing fixtures, HTTP services and browser tests.

No new serving behavior, live-generation switch, destination or corpus input exists.
Reference annotations are used only after an actual response has been produced.
"""

import argparse
import hashlib
import json
import math
import os
import platform
import statistics
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import httpx

from api.web import create_web_app
from knowledge.benchmark import build_store, validate_manifest
from knowledge.evidence import PreparedAnswer, prepare_context
from knowledge.failure_analysis import load_dataset, reference_check
from knowledge.retrieval import TfidfRetriever
from tests.web_server import web_server


ROOT = Path(__file__).resolve().parent.parent


def stats(values):
    ordered = sorted(values)
    return {"n": len(values), "mean_ms": round(statistics.mean(values), 3),
            "median_ms": round(statistics.median(values), 3),
            "p95_nearest_rank_ms": round(ordered[math.ceil(.95*len(values))-1], 3),
            "min_ms": round(ordered[0], 3), "max_ms": round(ordered[-1], 3)} if values else {"n": 0}


def source_hashes():
    files = []
    for folder in ("api", "agent", "browser", "tools", "memory", "knowledge", "research_workflow", "public_research"):
        files.extend((ROOT/folder).glob("*.py"))
    files.extend([ROOT/"frontend/package-lock.json", ROOT/"deployment/requirements.lock"])
    return {str(path.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(files)}


def http_evaluation(repeats):
    validate_manifest()
    documents, questions = load_dataset("development")
    with tempfile.TemporaryDirectory(prefix="webweaver-final-") as temporary:
        directory = Path(temporary)
        store = build_store(directory/"reference.sqlite3", documents)
        retriever = TfidfRetriever(store)
        app = create_web_app(directory/"history.sqlite3")
        browser_rows, research_rows = [], []
        with web_server(app) as base, httpx.Client(base_url=base, trust_env=False, timeout=35) as client:
            for iteration in range(repeats):
                started = perf_counter()
                response = client.post("/jobs", json={"query": "local"})
                response.raise_for_status()
                job = response.json()["job_id"]
                events = []
                with client.stream("GET", f"/jobs/{job}/events") as stream:
                    stream.raise_for_status()
                    for line in stream.iter_lines():
                        if line.startswith("data: "):
                            item = json.loads(line[6:])
                            if "event_id" in item:
                                events.append(item)
                elapsed = (perf_counter()-started)*1000
                result = client.get(f"/jobs/{job}").json()
                task = client.get(f"/tasks/{result['task_id']}").json() if result["task_id"] else None
                ok = (result["state"] == "completed" and task is not None
                      and task["token_usage"]["total_tokens"] == 0
                      and {"browser_ready", "resources_closed", "completed"} <= {e["kind"] for e in events}
                      and [e["event_id"] for e in events] == sorted({e["event_id"] for e in events}))
                browser_rows.append({"repeat": iteration+1, "passed": ok, "elapsed_ms": elapsed,
                                     "event_count": len(events), "failure_category": None if ok else "browser_protocol_failure"})
            for question in questions:
                started = perf_counter()
                response = client.post("/research/query", json={"question": question["question"]})
                response.raise_for_status()
                elapsed = (perf_counter()-started)*1000
                result = response.json()["result"]
                answer = PreparedAnswer.model_validate(result["answer"])
                # Replica uses the same original source grants, chunking and default context.
                # It independently checks returned IDs/substrings against actual persisted chunks.
                context = prepare_context(question["question"], retriever.search(question["question"], top_k=20))
                checks = reference_check(question, context, answer, conflict=result["conflict"] == "possible")
                returned = {ref["citation_id"]: ref["source_id"] for ref in result["references"]}
                canonical = {item.citation_id: item.source_id for item in context.items}
                attribution = all(returned.get(cid) == canonical.get(cid) and cid in canonical
                                  for quote in answer.quotes for cid in quote.citation_ids)
                answerable = bool(question["relevant_sources"])
                failure = ("workflow_failure" if result["status"] == "failed" else
                           "false_abstention" if answerable and answer.abstained else
                           "answered_unanswerable" if not answerable and not answer.abstained else
                           "citation_failure" if not answer.abstained and not (checks["faithful"] and checks["citation_membership"] and attribution) else
                           "reference_incomplete_or_wrong" if not answer.abstained and not checks["reference_complete"] else None)
                research_rows.append({"id": question["id"], "answerable": answerable, "status": result["status"],
                    "code": result["code"], "elapsed_ms": elapsed, "workflow_ms": result["elapsed_ms"],
                    "quote_count": len(answer.quotes), "model_calls": result["model_calls"],
                    "reference_complete": checks["reference_complete"],
                    "citation_valid": bool(checks["faithful"] and checks["citation_membership"] and attribution) if answer.quotes else None,
                    "failure_category": failure})
            metadata = client.get("/diagnostics/metrics").json()
        assert not app.state.job_manager.worker_alive and app.state.job_manager.stream_count == 0
        answerable = [r for r in research_rows if r["answerable"]]
        unanswerable = [r for r in research_rows if not r["answerable"]]
        answered = [r for r in research_rows if r["quote_count"]]
        return {"browser": {"rows": browser_rows, "passed": sum(r["passed"] for r in browser_rows),
                            "samples": len(browser_rows), "latency": stats([r["elapsed_ms"] for r in browser_rows])},
                "research": {"rows": research_rows, "questions": len(research_rows),
                    "answerable": len(answerable), "unanswerable": len(unanswerable),
                    "answers_returned": len(answered), "citation_valid_answers": sum(r["citation_valid"] is True for r in answered),
                    "reference_complete_answers": sum(r["reference_complete"] for r in answered),
                    "correct_unanswerable_abstentions": sum(r["status"] == "abstained" for r in unanswerable),
                    "failure_categories": dict(Counter(r["failure_category"] for r in research_rows if r["failure_category"])),
                    "http_latency": stats([r["elapsed_ms"] for r in research_rows]),
                    "workflow_latency": stats([r["workflow_ms"] for r in research_rows])},
                "model_usage": metadata["model_usage"], "worker_and_stream_cleanup": True}


class ScenarioResult(unittest.TextTestResult):
    def startTest(self, test):
        super().startTest(test)
        self.started = perf_counter()

    def addSuccess(self, test):
        super().addSuccess(test)
        self.rows.append({"test": test.id(), "outcome": "passed", "elapsed_ms": (perf_counter()-self.started)*1000})

    def addFailure(self, test, error):
        super().addFailure(test, error)
        self.rows.append({"test": test.id(), "outcome": "assertion_failure", "elapsed_ms": (perf_counter()-self.started)*1000})

    def addError(self, test, error):
        super().addError(test, error)
        self.rows.append({"test": test.id(), "outcome": "exception", "elapsed_ms": (perf_counter()-getattr(self, "started", perf_counter()))*1000})

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.rows.append({"test": test.id(), "outcome": "skipped", "elapsed_ms": 0})


def scenarios(repeats):
    from tests.test_security_evaluation import LocalBrowserAdversarialTests
    from tests.test_web_integration import WebIntegrationTests

    protocol = [
        ("unauthorized_action", LocalBrowserAdversarialTests, "test_fake_marker_and_model_navigation_do_not_override_policy", repeats),
        ("queued_cancellation", WebIntegrationTests, "test_real_queued_job_cancellation", repeats),
        ("sse_reconnection", WebIntegrationTests, "test_running_sse_disconnect_reconnect_with_last_event_id", repeats),
        ("sse_expiry", WebIntegrationTests, "test_expired_sse_replays_actual_retained_tail", 1),
        ("hostile_plain_text", WebIntegrationTests, "test_hostile_content_is_plain_text_through_actual_workflow", 1),
        ("history_pagination", WebIntegrationTests, "test_history_pagination_actions_and_sanitized_metadata", 1),
    ]
    suite = unittest.TestSuite(cls(name) for _, cls, name, count in protocol for _ in range(count))
    runner = unittest.TextTestRunner(verbosity=2, resultclass=ScenarioResult)
    # Result instance is owned by this invocation, not class-global state.
    original = runner._makeResult
    def make_result():
        result = original()
        result.rows = []
        return result
    runner._makeResult = make_result
    result = runner.run(suite)
    groups = []
    for category, cls, name, planned in protocol:
        identifier = f"{cls.__module__}.{cls.__qualname__}.{name}"
        rows = [r for r in result.rows if r["test"] == identifier]
        groups.append({"category": category, "planned": planned, "executed": len(rows),
                       "passed": sum(r["outcome"] == "passed" for r in rows), "rows": rows,
                       "scenario_latency": stats([r["elapsed_ms"] for r in rows])})
    return {"planned": sum(g["planned"] for g in groups), "tests_run": result.testsRun,
            "failures": len(result.failures), "errors": len(result.errors), "skipped": len(result.skipped),
            "passed": result.testsRun-len(result.failures)-len(result.errors)-len(result.skipped),
            "groups": groups, "complete": all(g["executed"] == g["planned"] for g in groups),
            "unmatched_setup_errors": [r for r in result.rows if r["test"].startswith("setUpClass")],
            "latency_scope": "test setup, assertions and teardown; class browser launch/stop excluded"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("WEBWEAVER_SCREENSHOT_DIR", str(ROOT/".local"/"milestone20-screenshots"))
    before = source_hashes()
    report = {"protocol": "milestone20-offline-v1", "repeats": args.repeats, "python": platform.python_version(),
              "live_llm_calls": 0, "paid_resources": 0, "source_hashes": before,
              "notes": ["fixed existing development questions; no held-out tuning",
                        "reference completeness is a labelled span proxy, not independent human correctness",
                        "operational scenarios are small fixture checks, not general reliability estimates"]}
    try:
        with patch("api.service.LLMClient", side_effect=AssertionError("Live client forbidden in release evaluation")):
            report["http"] = http_evaluation(args.repeats)
            report["scenarios"] = scenarios(args.repeats)
        report["serving_sources_unchanged"] = before == source_hashes()
        ok = (report["http"]["browser"]["passed"] == args.repeats and report["scenarios"]["complete"]
              and report["scenarios"]["failures"] == report["scenarios"]["errors"] == report["scenarios"]["skipped"] == 0
              and report["serving_sources_unchanged"] and not any(r["model_calls"] for r in report["http"]["research"]["rows"]))
        report["operational_pass"] = ok
    except Exception as error:
        report.update(operational_pass=False, setup_failure=type(error).__name__)
    args.output.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({"operational_pass": report["operational_pass"], "output": str(args.output)}))
    return 0 if report["operational_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
