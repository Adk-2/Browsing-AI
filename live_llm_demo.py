"""Optional live Groq demonstration against the local test page."""

from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from browser import BrowserEngine
from llm import (
    BROWSER_TOOL_DEFINITIONS,
    LLMClient,
    LLMConfigurationError,
    LLMRequestError,
    LLMResponse,
    MalformedToolCallError,
    tool_call_to_action,
)
from tools import ExecutionResult, FillAction, ToolDispatcher


TEST_PAGE = Path(__file__).parent / "tests" / "fixtures" / "interaction_demo.html"
ALLOWED_FILL = FillAction(
    action="fill",
    selector="#search-input",
    text="Milestone 06",
)
SYSTEM_PROMPT = (
    "You call browser tools. Use only the supplied native tools. "
    "Do not return prose or Python code."
)
USER_PROMPT = (
    "Use the fill tool to fill #search-input with exactly 'Milestone 06'."
)


def run_llm_fill(
    llm_client: LLMClient,
    dispatcher: ToolDispatcher,
) -> tuple[LLMResponse, ExecutionResult]:
    """Request one fill, enforce the exact allowlist, then dispatch it."""
    response = llm_client.chat(
        SYSTEM_PROMPT,
        USER_PROMPT,
        tools=BROWSER_TOOL_DEFINITIONS,
    )
    if len(response.tool_calls) != 1:
        raise MalformedToolCallError(
            "Expected exactly one model-generated tool call."
        )

    action = tool_call_to_action(response.tool_calls[0])
    if action != ALLOWED_FILL:
        raise MalformedToolCallError(
            "The model requested a fill outside the test-page allowlist."
        )
    return response, dispatcher.dispatch(action)


def main() -> None:
    """Run one optional live model call and verify the local page state."""
    try:
        llm_client = LLMClient()
    except LLMConfigurationError as error:
        print(f"Configuration error: {error}")
        return

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            context = browser.new_context()
            try:
                page = context.new_page()
                page.goto(TEST_PAGE.resolve().as_uri())
                dispatcher = ToolDispatcher(BrowserEngine(page))
                try:
                    response, result = run_llm_fill(llm_client, dispatcher)
                except (LLMRequestError, MalformedToolCallError) as error:
                    print(f"LLM demo failed: {error}")
                    return

                print(f"Token usage: {response.usage}")
                print(f"API latency (ms): {response.latency_ms:.2f}")
                print(f"Execution result: {result.model_dump()}")
                if not result.success:
                    print(f"Browser action failed: {result.error}")
                    return

                expect(page.locator("#search-input")).to_have_value(
                    ALLOWED_FILL.text
                )
                print("Verified browser state: #search-input contains Milestone 06")
            finally:
                context.close()
        finally:
            browser.close()


if __name__ == "__main__":
    main()
