"""Native Groq tool schemas and conversion to validated browser actions."""

import json
from typing import Any

from pydantic import BaseModel, ValidationError

from tools.schemas import (
    ClickAction,
    FillAction,
    GetLinksAction,
    NavigateAction,
    ReadPageAction,
    ToolAction,
    validate_instruction,
)


class MalformedToolCallError(ValueError):
    """Raised when a model tool call cannot become a validated action."""


def _native_tool(
    name: str,
    model: type[BaseModel],
    description: str,
) -> dict[str, Any]:
    """Build one Groq function tool from a Pydantic action schema."""
    parameters = model.model_json_schema()
    parameters.pop("title", None)
    properties = parameters.get("properties", {})
    properties.pop("action", None)
    required = parameters.get("required", [])
    parameters["required"] = [field for field in required if field != "action"]

    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": parameters,
        },
    }


BROWSER_TOOL_DEFINITIONS = [
    _native_tool(
        "navigate",
        NavigateAction,
        "Navigate the current browser page to a URL.",
    ),
    _native_tool(
        "click",
        ClickAction,
        "Click the first element matched by a selector.",
    ),
    _native_tool(
        "fill",
        FillAction,
        "Fill the first element matched by a selector with text.",
    ),
    _native_tool(
        "read_page",
        ReadPageAction,
        "Read visible text from the current browser page.",
    ),
    _native_tool(
        "get_links",
        GetLinksAction,
        "Collect visible links from the current browser page.",
    ),
]

SUPPORTED_TOOL_NAMES = {
    "navigate",
    "click",
    "fill",
    "read_page",
    "get_links",
}


def _field(value: Any, name: str) -> Any:
    """Read a field from a dict or a Groq SDK object."""
    if isinstance(value, dict):
        return value[name]
    return getattr(value, name)


def tool_call_to_action(tool_call: Any) -> ToolAction:
    """Convert one model tool call to an existing validated action object."""
    try:
        function = _field(tool_call, "function")
        name = _field(function, "name")
        arguments = _field(function, "arguments")
    except (KeyError, AttributeError, TypeError) as error:
        raise MalformedToolCallError(
            "The tool call is missing a function name or arguments."
        ) from None

    if not isinstance(name,str) or name not in SUPPORTED_TOOL_NAMES:
        raise MalformedToolCallError("Unsupported browser tool.")

    try:
        argument_values = (
            json.loads(arguments) if isinstance(arguments, str) else arguments
        )
        if not isinstance(argument_values, dict):
            raise TypeError("Tool arguments must be a JSON object.")
        provided_action = argument_values.get("action")
        if provided_action is not None and provided_action != name:
            raise ValueError("Tool arguments action does not match the tool name.")
        argument_values["action"] = name
        return validate_instruction(json.dumps(argument_values))
    except (json.JSONDecodeError, TypeError, ValueError, ValidationError) as error:
        raise MalformedToolCallError(
            "The tool call arguments do not match a browser action."
        ) from None
