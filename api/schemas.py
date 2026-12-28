"""Bounded HTTP inputs and explicit, metadata-only public responses."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from agent.state import TaskStatus


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TaskRequest(APIModel):
    """Only a local-fixture search query, never a goal, URL or command."""

    query: str = Field(
        strict=True, min_length=1, max_length=200,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9 _-]*$",
        description="1–200 characters: letters, digits, spaces, underscores and hyphens.",
    )

    @field_validator("query")
    @classmethod
    def trim_query(cls, value: str) -> str:
        return value.rstrip()


class TokenUsage(APIModel):
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class TaskResponse(APIModel):
    task_id: UUID
    goal: str  # Rechecked against fixed redacted labels in the service.
    status: TaskStatus
    started_at: datetime
    updated_at: datetime
    finished_at: datetime | None
    api_calls: int = Field(ge=0)
    token_usage: TokenUsage
    latency_ms: float = Field(ge=0, allow_inf_nan=False)


class TaskPage(APIModel):
    items: list[TaskResponse]
    limit: int
    offset: int
    next_offset: int | None


class ActionResponse(APIModel):
    """Action metadata deliberately omits arguments and raw results."""

    action_id: UUID
    task_id: UUID
    iteration: int = Field(ge=0)
    tool_name: Literal["navigate", "fill", "click", "read_page", "get_links", "unsupported"]
    execution_status: Literal["pending", "succeeded", "failed", "denied", "invalid", "interrupted"]
    error_category: Literal[
        "permission_denied", "invalid_tool_call", "missing_tool_call_id", "browser_error",
        "browser_timeout", "interrupted", "other_error",
    ] | None
    created_at: datetime
    finished_at: datetime | None


class ActionPage(APIModel):
    items: list[ActionResponse]
    limit: int
    offset: int
    next_offset: int | None


class HealthResponse(APIModel):
    status: Literal["ok"] = "ok"
    model_mode: Literal["offline", "live"]
    task_active: bool


class ErrorDetail(APIModel):
    code: str
    message: str
    task_id: UUID | None = None


class ErrorResponse(APIModel):
    error: ErrorDetail
