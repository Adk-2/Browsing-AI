"""Thin Groq communication and browser tool-call helpers."""

from .client import (
    LLMClient,
    LLMConfigurationError,
    LLMRequestError,
    LLMResponse,
)
from .tool_definitions import (
    BROWSER_TOOL_DEFINITIONS,
    MalformedToolCallError,
    tool_call_to_action,
)

__all__ = [
    "BROWSER_TOOL_DEFINITIONS",
    "LLMClient",
    "LLMConfigurationError",
    "LLMRequestError",
    "LLMResponse",
    "MalformedToolCallError",
    "tool_call_to_action",
]
