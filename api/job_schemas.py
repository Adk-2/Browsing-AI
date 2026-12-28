"""Job metadata and replayable progress; no queries or arbitrary payload fields."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field

from agent.progress import ProgressKind, ToolName
from agent.state import TaskStatus

from .schemas import APIModel


JobState = Literal["queued", "running", "completed", "failed", "cancelled"]
JobErrorCode = Literal[
    "task_busy", "task_failed", "storage_unavailable", "model_not_configured",
    "browser_failed", "internal_error",
]
EventKind = Literal["queued", "running", "completed", "failed", "cancelled"] | ProgressKind


class JobResponse(APIModel):
    job_id: UUID
    state: JobState
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    task_id: UUID | None
    error_code: JobErrorCode | None
    oldest_event_id: int
    last_event_id: int


class JobEvent(APIModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: int = Field(ge=1)
    timestamp: datetime
    job_id: UUID
    kind: EventKind
    state: JobState
    task_id: UUID | None = None
    iteration: int | None = Field(default=None, ge=0)
    tool_name: ToolName | None = None
    success: bool | None = None
    task_status: TaskStatus | None = None
    error_code: JobErrorCode | None = None
