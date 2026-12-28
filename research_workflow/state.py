"""Typed ephemeral graph state, explicit budgets and content-free trace records."""

import math
from dataclasses import dataclass
from typing import Literal, TypedDict

from knowledge.evidence import EvidenceContext, PreparedAnswer
from knowledge.models import KnowledgeModel, SearchHit


@dataclass(frozen=True)
class ResearchBudgets:
    candidate_depth: int = 20
    context_chunks: int = 5
    context_chars: int = 6000
    max_operations: int = 6  # Finalization is a separate, always-available cleanup step.
    execution_seconds: float = 10.0
    graph_step_limit: int = 10
    max_model_calls: int = 0
    max_corrections: int = 1
    completion_tokens_per_call: int = 1024

    def __post_init__(self):
        bounds = {"candidate_depth": (1, 20), "context_chunks": (1, 20), "context_chars": (256, 64000),
                  "max_operations": (1, 12), "graph_step_limit": (1, 20), "max_model_calls": (0, 2),
                  "max_corrections": (0, 1), "completion_tokens_per_call": (1, 1024)}
        for name, (low, high) in bounds.items():
            value = getattr(self, name)
            if type(value) is not int or not low <= value <= high:
                raise ValueError("Invalid research budget: " + name)
        if (isinstance(self.execution_seconds, bool) or not isinstance(self.execution_seconds, (int, float))
                or not math.isfinite(self.execution_seconds) or not 0 < self.execution_seconds <= 120):
            raise ValueError("Execution budget must be positive and at most 120 seconds")


class TraceEvent(KnowledgeModel):
    event_id: int
    timestamp: str
    node: Literal["retrieve", "prepare_context", "construct_answer", "validate_output", "finalize", "framework_stop"]
    outcome: Literal["ok", "invalid", "blocked", "error", "finalized"]
    code: str  # Only fixed allowlisted codes are emitted by the runner.
    operations: int
    model_calls: int
    corrections: int
    elapsed_ms: float


class CitationReference(KnowledgeModel):
    citation_id: str
    source_id: str
    source_url: str
    title: str
    version: int
    retrieved_at: str
    chunk_position: int


class ResearchResult(KnowledgeModel):
    run_id: str
    status: Literal["completed", "abstained", "failed"]
    code: str
    answer: PreparedAnswer
    references: tuple[CitationReference, ...]
    conflict: Literal["not_assessed", "none_detected", "possible"]
    structural_validation: Literal["not_run", "passed", "failed"]
    semantic_validation: Literal["not_assessed"] = "not_assessed"
    operations: int
    model_calls: int
    corrections: int
    elapsed_ms: float
    trace: tuple[TraceEvent, ...]


class ResearchState(TypedDict):
    run_id: str
    query: str
    started_at: float
    hits: tuple[SearchHit, ...]
    context: EvidenceContext | None
    selected_answer: PreparedAnswer | None
    candidate: PreparedAnswer | None
    conflict: Literal["not_assessed", "none_detected", "possible"]
    operations: int
    attempts: int
    model_calls: int
    corrections: int
    validation: Literal["not_run", "passed", "failed"]
    validation_code: str
    error_code: str | None
    trace: tuple[TraceEvent, ...]
    result: ResearchResult | None
