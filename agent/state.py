"""State kept by the autonomous browsing agent."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


TaskStatus = Literal[
    "running",
    "completed",
    "failed",
    "max_iterations",
    "api_budget_exceeded",
    "token_budget_exceeded",
    "deadline_exceeded",
    "repeated_failure",
]


class AgentState(BaseModel):
    """All data needed to inspect or resume one agent task."""

    model_config = ConfigDict(extra="forbid")

    task_id: str | None = None
    goal: str
    observations: list[str] = Field(default_factory=list)
    action_history: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)
    task_status: TaskStatus = "running"
    conversation_history: list[dict[str, Any]] = Field(default_factory=list)
    api_calls: int = 0
    token_usage: dict[str, int] = Field(
        default_factory=lambda: {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
        }
    )
    api_latency_ms: float = 0.0
    iteration_count: int = 0
    decision_retry_count: int = 0
