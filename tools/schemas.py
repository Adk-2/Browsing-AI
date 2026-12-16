"""Strict Pydantic models for JSON browser instructions."""

from typing import Annotated, Literal, TypeAlias, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class _ActionModel(BaseModel):
    """Shared strict settings for every supported browser instruction."""

    model_config = ConfigDict(extra="forbid", strict=True)


class NavigateAction(_ActionModel):
    """Navigate the current page to the supplied URL."""

    action: Literal["navigate"]
    url: str


class ClickAction(_ActionModel):
    """Click the first element matched by a browser selector."""

    action: Literal["click"]
    selector: str


class FillAction(_ActionModel):
    """Fill the first element matched by a selector with text."""

    action: Literal["fill"]
    selector: str
    text: str


class ReadPageAction(_ActionModel):
    """Read visible text from the current page."""

    action: Literal["read_page"]


class GetLinksAction(_ActionModel):
    """Collect visible links from the current page."""

    action: Literal["get_links"]


ToolAction: TypeAlias = Annotated[
    Union[
        NavigateAction,
        ClickAction,
        FillAction,
        ReadPageAction,
        GetLinksAction,
    ],
    Field(discriminator="action"),
]
_ACTION_ADAPTER = TypeAdapter(ToolAction)


def validate_instruction(instruction_json: str) -> ToolAction:
    """Parse JSON and return a validated, discriminated browser action.

    Raises:
        ValidationError: If the JSON is malformed or does not match exactly one
            supported action schema.
    """
    return _ACTION_ADAPTER.validate_json(instruction_json)
