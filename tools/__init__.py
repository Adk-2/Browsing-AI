"""Validated browser tool interfaces and dispatcher."""

from .dispatcher import ExecutionResult, ToolDispatcher
from .schemas import (
    ClickAction,
    FillAction,
    GetLinksAction,
    NavigateAction,
    ReadPageAction,
    ToolAction,
    validate_instruction,
)

__all__ = [
    "ClickAction",
    "ExecutionResult",
    "FillAction",
    "GetLinksAction",
    "NavigateAction",
    "ReadPageAction",
    "ToolAction",
    "ToolDispatcher",
    "validate_instruction",
]
