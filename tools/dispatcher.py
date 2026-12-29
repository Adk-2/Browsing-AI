"""Validate and route browser instructions to an existing BrowserEngine."""

from typing import Any

from playwright.sync_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, ValidationError

from browser import BrowserEngine
from tools.schemas import (
    ClickAction,
    FillAction,
    GetLinksAction,
    NavigateAction,
    ReadPageAction,
    ToolAction,
    validate_instruction,
)


class ExecutionResult(BaseModel):
    """Structured outcome of validating and executing one browser instruction."""

    model_config = ConfigDict(extra="forbid")

    action: str | None
    success: bool
    data: Any = None
    error: str | None = None
    error_type: str | None = None


class ToolDispatcher:
    """Route validated actions to methods on a caller-owned BrowserEngine."""

    def __init__(self, browser: BrowserEngine) -> None:
        """Store the existing engine; this class does not create a browser."""
        self.browser = browser

    def execute_json(self, instruction_json: str) -> ExecutionResult:
        """Validate one JSON instruction, then execute it if validation succeeds.

        Invalid JSON or action fields produce an ``invalid_instruction`` result
        without calling any BrowserEngine method.
        """
        try:
            action = validate_instruction(instruction_json)
        except ValidationError:
            return ExecutionResult(
                action=None,
                success=False,
                error="Invalid browser instruction.",
                error_type="invalid_instruction",
            )
        return self.dispatch(action)

    def dispatch(self, action: ToolAction) -> ExecutionResult:
        """Execute a previously validated action through explicit routing."""
        try:
            if isinstance(action, NavigateAction):
                data = self.browser.navigate(action.url)
                timed_out = data["timed_out"] is True
                return ExecutionResult(
                    action=action.action,
                    success=not timed_out,
                    data=data,
                    error="Navigation timed out." if timed_out else None,
                    error_type="browser_timeout" if timed_out else None,
                )

            if isinstance(action, ClickAction):
                data = self.browser.click(action.selector)
                timed_out = not data
                return ExecutionResult(
                    action=action.action,
                    success=data,
                    data=data,
                    error="Click timed out." if timed_out else None,
                    error_type="browser_timeout" if timed_out else None,
                )

            if isinstance(action, FillAction):
                data = self.browser.fill(action.selector, action.text)
                timed_out = not data
                return ExecutionResult(
                    action=action.action,
                    success=data,
                    data=data,
                    error="Fill timed out." if timed_out else None,
                    error_type="browser_timeout" if timed_out else None,
                )

            if isinstance(action, ReadPageAction):
                return ExecutionResult(
                    action=action.action,
                    success=True,
                    data=self.browser.read_page(),
                )

            if isinstance(action, GetLinksAction):
                return ExecutionResult(
                    action=action.action,
                    success=True,
                    data=self.browser.get_links(),
                )
        except PlaywrightError as error:
            return ExecutionResult(
                action=action.action,
                success=False,
                error=("Browser page was closed." if str(error).strip().lower() in {
                    "page was closed", "target page, context or browser has been closed"
                } else "Browser operation failed."),
                error_type="browser_error",
            )

        raise TypeError("action must be a validated ToolAction")

    def describe_interactive_elements(self) -> list[dict[str, object]]:
        """Return structured descriptions of usable controls on the current page."""
        return self.browser.describe_interactive_elements()
