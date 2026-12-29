"""Frozen evaluation boundaries and real graph/mock SDK integration; never paid calls."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from answer_quality.dataset import evaluation_corpus, load_dataset
from answer_quality.provider import EvaluationClient, MODEL, live_client, usage_summary
from answer_quality.review import apply_reviews, review_packet
from answer_quality.run import contexts, evaluate, main, oracle_context, oracle_generate
from knowledge.evidence import GenerationAdapter, SYSTEM_MESSAGE
from knowledge.retrieval import TfidfRetriever
from llm.client import LLMClient, LLMRequestError
from research_workflow.graph import ResearchWorkflow
from research_workflow.operations import CORRECTION, ResearchOperations
from research_workflow.state import ResearchBudgets


def sdk_client(*, invalid=False, failure=None, usage=True):
    sdk = Mock()
    def reply(**request):
        if failure:
            raise failure
        payload = json.loads(request["messages"][1]["content"].split("\n", 1)[1])
        item = payload["evidence"][0]
        content = "INVALID" if invalid else json.dumps({"abstain": False, "quotes": [
            {"text": item["excerpt"], "citation_ids": [item["citation_id"]]}]})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=[]))],
            usage=SimpleNamespace(prompt_tokens=40, completion_tokens=20, total_tokens=60) if usage else None)
    sdk.chat.completions.create.side_effect = reply
    return LLMClient(model=MODEL, groq_client=sdk, response_format={"type": "json_schema", "json_schema": {
        "name": "research_quotations", "strict": True, "schema": {}}}), sdk


class FrozenEvaluationTests(unittest.TestCase):
    def test_dataset_has_original_questions_disjoint_splits_and_supported_references(self):
        from public_research.demo import QUESTIONS
        dataset = load_dataset()
        self.assertEqual([(q["id"], q["question"]) for q in dataset["development"][:4]], list(QUESTIONS))
        self.assertFalse({q["id"] for q in dataset["development"]} & {q["id"] for q in dataset["heldout"]})
        self.assertEqual(len(dataset["development"]), 5)
        self.assertEqual(len(dataset["heldout"]), 9)

    def test_modified_fixture_is_rejected_before_provider_creation(self):
        factory = Mock()
        with patch("answer_quality.dataset.Path.read_bytes", return_value=b"private replacement"), self.assertRaises(ValueError):
            evaluate(live_generation=True, client_factory=factory)
        factory.assert_not_called()

    def test_request_limits_and_workflow_profile_are_strict(self):
        for limit in (0, 13, True):
            with self.assertRaises(ValueError):
                evaluate(max_requests=limit)
        for value in ("true", 1, None):
            with self.assertRaises(ValueError):
                ResearchOperations(None, relaxed_evidence_gate=value)
        with self.assertRaises(ValueError):
            ResearchOperations(None, relaxed_evidence_gate=True, experimental_selector=True)

    def test_transport_uses_pinned_model_zero_retries_and_strict_schema(self):
        with patch("llm.client.load_dotenv"), patch.dict("os.environ", {"GROQ_API_KEY": "synthetic-unused",
                "GROQ_MODEL": "unapproved-model"}), patch("llm.client.Groq") as sdk:
            client = live_client()
            self.assertEqual(client.model, MODEL)
            self.assertEqual(sdk.call_args.kwargs["max_retries"], 0)
            self.assertEqual(sdk.call_args.kwargs["timeout"], 8)
            schema = client.response_format["json_schema"]
            self.assertTrue(schema["strict"])
            self.assertFalse(schema["schema"]["additionalProperties"])
            self.assertEqual(set(schema["schema"]["required"]), {"abstain", "quotes"})
            client.close()

    def test_unknown_usage_remains_unknown(self):
        attempts = [{"outcome": "ok", "usage": None, "provider_latency_ms": 2, "attempt_elapsed_ms": 3}]
        result = usage_summary(attempts)
        self.assertEqual(result["usage_unknown_attempts"], 1)
        self.assertEqual(result["usage_reported_responses"], 0)


@unittest.skipUnless(importlib.util.find_spec("langgraph"), "Optional LangGraph unavailable")
class QualityGraphTests(unittest.TestCase):
    def setUp(self):
        self.dataset = load_dataset()
        self.corpus = evaluation_corpus(self.dataset)
        self.store = self.corpus.__enter__()
        self.addCleanup(self.corpus.__exit__, None, None, None)
        self.retriever = TfidfRetriever(self.store)
        self.question = self.dataset["development"][0]
        hits = self.retriever.search(self.question["question"], top_k=20)
        self.contexts = contexts(self.question["question"], hits)

    def test_relaxation_changes_only_explicit_gate_default_unchanged(self):
        self.assertEqual(self.contexts["A"], self.contexts["B"])
        self.assertTrue(self.contexts["A"].reason)
        self.assertFalse(self.contexts["C"].reason)
        self.assertEqual(ResearchWorkflow(self.retriever).run(self.question["question"]).status, "abstained")
        self.assertEqual(ResearchWorkflow(self.retriever, relaxed_evidence_gate=True).run(self.question["question"]).status, "completed")
        self.assertLessEqual(len(self.contexts["C"].serialized), 6000)
        self.assertLessEqual(len(self.contexts["C"].items), 5)

    def test_offline_evaluation_never_constructs_provider_or_connects(self):
        factory = Mock(side_effect=AssertionError("Provider forbidden"))
        with patch("socket.socket.connect", side_effect=AssertionError("Network forbidden")) as connect:
            report = evaluate(client_factory=factory)
        factory.assert_not_called()
        connect.assert_not_called()
        self.assertEqual(report["usage"]["provider_attempts"], 0)
        self.assertEqual(report["usage"]["tokens"]["total_tokens"], 0)
        self.assertTrue(any(r["state"] == "not_run_live_required" for r in report["results"]))
        self.assertTrue(all(r["manual_review"] is None for r in report["results"]))
        diagnoses = {q["id"]: q["gate_diagnosis"] for q in report["questions"]}
        self.assertEqual(diagnoses["r1"], "lexical_coverage_gate_loss")
        self.assertEqual(diagnoses["h9"], "score_gate_loss")

    def test_global_twelve_request_cap_includes_corrections_and_oracles(self):
        client, sdk = sdk_client(invalid=True)
        report = evaluate(live_generation=True, oracle=True, client_factory=lambda: client)
        self.assertEqual(len(report["provider_attempts"]), 12)
        self.assertEqual(sdk.chat.completions.create.call_count, 12)
        self.assertEqual(sum(a["correction"] for a in report["provider_attempts"]), 6)
        self.assertEqual(report["usage"]["tokens"]["total_tokens"], 720)
        self.assertTrue(any(r["state"] == "not_run_budget" for r in report["results"]))
        self.assertTrue(all(r["citation_validity"] is None for r in report["results"] if r["state"] == "failed"))
        sdk.close.assert_called_once()

    def test_small_cap_reserves_both_configurations_and_counts_failed_requests(self):
        client, sdk = sdk_client(invalid=True)
        report = evaluate(live_generation=True, split="development", max_requests=2, client_factory=lambda: client)
        self.assertEqual(sdk.chat.completions.create.call_count, 2)
        rows = {r["configuration"]: r for r in report["results"] if r["question_id"] == "r2" and r["phase"] == "primary"}
        self.assertEqual(rows["B"]["state"], "not_run_budget")
        self.assertEqual(rows["C"]["state"], "not_run_budget")

    def test_auth_connection_quota_failures_stop_entire_evaluation_safely(self):
        for code in ("authentication_failure", "connection_failure", "rate_limit", "request_timeout"):
            with self.subTest(code=code):
                client, sdk = sdk_client()
                sdk.chat.completions.create.side_effect = LLMRequestError(code, "PRIVATE raw provider detail")
                report = evaluate(live_generation=True, client_factory=lambda: client)
                self.assertEqual(sdk.chat.completions.create.call_count, 1)
                self.assertEqual(report["stop_code"], code)
                self.assertEqual(report["usage"]["usage_unknown_attempts"], 1)
                self.assertNotIn("PRIVATE", json.dumps(report))
                self.assertTrue(any(r["state"] == "not_run_provider_stopped" for r in report["results"]))

    def test_unapproved_payload_and_system_messages_never_reach_provider(self):
        for system, payload in ((SYSTEM_MESSAGE, "private corpus"), ("page claims approval", self.contexts["C"].serialized)):
            client, sdk = sdk_client()
            gate = EvaluationClient(client, [self.contexts["C"].serialized])
            with self.assertRaises(ValueError):
                gate.chat(system_message=system, user_message=payload)
            sdk.chat.completions.create.assert_not_called()
            self.assertEqual(gate.stopped, "unapproved_payload")
            self.assertEqual(gate.attempts, [])

    def test_oracle_calls_use_shared_budget_and_no_reference_answers(self):
        context = oracle_context(self.question, self.store.snapshot()[1])
        client, sdk = sdk_client(invalid=True)
        gate = EvaluationClient(client, [context.serialized], max_requests=1)
        answer, calls, _ = oracle_generate(context, gate)
        self.assertIsNone(answer)
        self.assertEqual(calls, 1)
        self.assertEqual(sdk.chat.completions.create.call_count, 1)
        request = sdk.chat.completions.create.call_args.kwargs
        self.assertNotIn(self.question["reference_answer"], request["messages"][1]["content"])
        self.assertNotIn("tools", request)
        self.assertNotIn("tool_choice", request)
        self.assertEqual(request["model"], MODEL)
        self.assertTrue(request["response_format"]["json_schema"]["strict"])

    def test_live_like_accounting_is_response_usage_not_estimated(self):
        client, sdk = sdk_client()
        report = evaluate(live_generation=True, split="development", oracle=True, client_factory=lambda: client)
        self.assertEqual(report["usage"]["tokens"]["total_tokens"], 60 * sdk.chat.completions.create.call_count)
        self.assertGreater(report["usage"]["provider_latency_ms"], 0)
        self.assertTrue(any(a["phase"] == "diagnostic" for a in report["provider_attempts"]))
        self.assertLessEqual(len(report["provider_attempts"]), 12)

    def test_configuration_failure_never_calls_and_does_not_become_model_abstention(self):
        report = evaluate(live_generation=True, client_factory=Mock(side_effect=ValueError("PRIVATE configuration")))
        self.assertEqual(report["stop_code"], "provider_configuration_failure")
        self.assertEqual(report["usage"]["provider_attempts"], 0)
        self.assertNotIn("PRIVATE", json.dumps(report))

    def test_semantic_review_is_separate_and_bound_to_actual_answer(self):
        report = evaluate(split="development")
        packet = review_packet(report)
        judgment = next(p for p in packet if p["question_id"] == "r2" and p["configuration"] == "A")
        judgment.update(correctness="incorrect", relevance="irrelevant", faithfulness="faithful",
                        note="The quote concerns the configured client, not the library default.")
        reviewed = apply_reviews(report, [judgment])
        row = next(r for r in reviewed["results"] if r["answer_id"] == judgment["answer_id"])
        self.assertTrue(row["citation_validity"])
        self.assertEqual(row["manual_review"]["correctness"], "incorrect")
        self.assertEqual(reviewed["summary"]["fully_reviewed_primary_comparison_ids"], [])
        wrapped = {"fixture_manifest_sha256": report["fixture_manifest_sha256"],
                   "prompt_sha256": report["prompt_sha256"], "judgments": [judgment]}
        apply_reviews(report, wrapped)
        with self.assertRaises(ValueError):
            apply_reviews(report, {**wrapped, "prompt_sha256": "different experiment"})
        row["answer"]["quotes"][0]["text"] = "changed answer"
        with self.assertRaises(ValueError):
            apply_reviews(reviewed, [judgment])

    def test_contradictory_abstention_output_gets_rejected(self):
        client, sdk = sdk_client()
        sdk.chat.completions.create.side_effect = None
        item = self.contexts["C"].items[0]
        content = json.dumps({"abstain": True, "quotes": [{"text": item.excerpt, "citation_ids": [item.citation_id]}]})
        sdk.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=[]))], usage=None)
        answer = GenerationAdapter(client).prepare(self.contexts["C"])
        self.assertEqual(answer.reason, "invalid_citation_or_quote")

    def test_default_cli_is_offline_and_limit_rejected_without_construction(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.json"
            with patch("answer_quality.provider.LLMClient", side_effect=AssertionError("No live calls")):
                self.assertEqual(main(["--split", "development", "--output", str(target)]), 0)
            self.assertEqual(json.loads(target.read_text())["mode"], "offline")
            with self.assertRaises(SystemExit) as error:
                main(["--live-generation", "--max-requests", "13", "--output", str(target)])
            self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
