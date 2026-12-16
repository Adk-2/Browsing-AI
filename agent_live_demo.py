"""Optional live Groq demonstration of the autonomous agent loop."""

from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from agent import AgentController
from browser import BrowserEngine
from llm import LLMClient, LLMConfigurationError
from tools import ToolDispatcher


TEST_PAGE = Path(__file__).parent / "tests" / "fixtures" / "interaction_demo.html"


def main() -> None:
    """Run one live agent task against the local controlled webpage."""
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
                controller = AgentController(llm_client, dispatcher)
                state = controller.run("Search for Milestone 07")

                print(f"Task status: {state.task_status}")
                print(f"Iterations: {state.iteration_count}")
                print(f"API calls: {state.api_calls}")
                print(f"Token usage: {state.token_usage}")
                print(f"API latency (ms): {state.api_latency_ms:.2f}")
                print(f"Errors: {state.errors}")

                if state.task_status == "completed":
                    expect(page.get_by_role("status")).to_have_text(
                        "Results for: Milestone 07"
                    )
                    print("Verified browser state: search result is visible.")
            finally:
                context.close()
        finally:
            browser.close()


if __name__ == "__main__":
    main()
