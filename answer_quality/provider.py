"""Evaluation-wide request cap, exact public payload grants and safe accounting."""

from time import perf_counter

from knowledge.evidence import DraftAnswer, SYSTEM_MESSAGE
from llm.client import LLMClient, LLMRequestError
from research_workflow.operations import CORRECTION


MODEL = "openai/gpt-oss-20b"
FAILURES = frozenset({"authentication_failure", "connection_failure", "request_timeout", "rate_limit",
                      "server_error", "api_failure", "tool_use_failed"})


def live_client():
    # Fixed provider/model; existing client sets max_retries=0. No automatic fallback.
    # Timeout fits the existing ten-second graph deadline; the deadline is cooperative.
    return LLMClient(model=MODEL, timeout_seconds=8, max_completion_tokens=1024,
                     response_format={"type": "json_schema", "json_schema": {
                         "name": "research_quotations", "strict": True,
                         "schema": DraftAnswer.model_json_schema()}})


class EvaluationClient:
    """All primary, corrective and oracle attempts share this one admission gate."""

    max_completion_tokens = 1024

    def __init__(self, client, approved_payloads, *, max_requests=12):
        if type(max_requests) is not int or not 1 <= max_requests <= 12:
            raise ValueError("Evaluation request limit must be between one and twelve")
        if client.model != MODEL or client.max_completion_tokens != 1024:
            raise ValueError("Evaluation model or token configuration is invalid")
        self.client = client
        self.approved_payloads = frozenset(approved_payloads)
        self.max_requests = max_requests
        self.attempts = []
        self.stopped = None
        self.label = ("", "", "")

    @property
    def remaining(self):
        return self.max_requests - len(self.attempts)

    def chat(self, *, system_message, user_message):
        if (system_message not in (SYSTEM_MESSAGE, SYSTEM_MESSAGE + CORRECTION)
                or user_message not in self.approved_payloads):
            self.stopped = "unapproved_payload"
            raise ValueError("Unapproved evaluation payload")
        if self.stopped or not self.remaining:
            raise ValueError("Evaluation stopped or request budget exhausted")
        question_id, configuration, phase = self.label
        record = {"attempt": len(self.attempts) + 1, "question_id": question_id,
                  "configuration": configuration, "phase": phase,
                  "correction": system_message.endswith(CORRECTION), "outcome": "started",
                  "usage": None, "provider_latency_ms": None}
        # Count BEFORE entering the SDK, including failed requests. There are no retries here.
        self.attempts.append(record)
        started = perf_counter()
        try:
            response = self.client.chat(system_message=system_message, user_message=user_message)
            record.update(outcome="ok", provider_latency_ms=response.latency_ms,
                          usage=response.usage if getattr(response, "usage_reported", False) else None)
            return response
        except Exception as error:
            code = error.error_type if isinstance(error, LLMRequestError) and error.error_type in FAILURES else "provider_failure"
            self.stopped = code  # Stop the entire evaluation, not merely this graph run.
            record.update(outcome=code)
            raise ValueError("Evaluation provider request failed") from None
        finally:
            record["attempt_elapsed_ms"] = (perf_counter() - started) * 1000


def usage_summary(attempts):
    reported = [r["usage"] for r in attempts if r["usage"] is not None]
    return {"provider_attempts": len(attempts), "successful_responses": sum(r["outcome"] == "ok" for r in attempts),
            "usage_reported_responses": len(reported), "usage_unknown_attempts": len(attempts) - len(reported),
            "tokens": {key: sum(r.get(key, 0) or 0 for r in reported)
                       for key in ("prompt_tokens", "completion_tokens", "total_tokens")},
            "provider_latency_ms": sum(r["provider_latency_ms"] or 0 for r in attempts),
            "attempt_elapsed_ms": sum(r["attempt_elapsed_ms"] for r in attempts)}
