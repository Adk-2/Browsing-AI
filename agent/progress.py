"""Metadata-only observer interface, independent of HTTP and job storage."""

import logging
from typing import Callable, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .state import TaskStatus


ToolName = Literal["navigate", "fill", "click", "read_page", "get_links", "unsupported"]
ProgressKind = Literal[
    "browser_ready", "task_created", "observation_ready", "model_request",
    "action_finished", "completion_verified", "task_finished", "resources_closed",
]


class ProgressNotice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: ProgressKind
    task_id: UUID | None = None
    iteration: int | None = Field(default=None, ge=0)
    tool_name: ToolName | None = None
    success: bool | None = None
    task_status: TaskStatus | None = None


ProgressObserver = Callable[[ProgressNotice], None]


def notify(observer: ProgressObserver | None, notice: ProgressNotice) -> None:
    """Diagnostic failure must never change a browser decision or persistence."""
    if observer is not None:
        try:
            observer(notice)
        except Exception:
            logging.getLogger(__name__).warning("Progress observer failed; execution continues.")
