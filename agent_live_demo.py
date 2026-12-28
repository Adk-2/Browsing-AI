"""Optional live Groq demonstration of the autonomous agent loop."""

import json
import logging
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from agent import AgentController
from browser import BrowserEngine
from llm import LLMClient, LLMConfigurationError
from tools import ToolDispatcher


TEST_PAGE = Path(__file__).parent / "tests" / "fixtures" / "interaction_demo.html"


class FixtureTraceClient:
    """Record observations sent to Groq for this fixed, non-sensitive fixture."""

    def __init__(self, client: LLMClient) -> None:
        self.client = client
        self.calls = 0

    def chat(self, *, messages, tools):
        self.calls += 1
        print(json.dumps({
            "event": "model_request", "api_call": self.calls,
            "model": self.client.model,
            "observation_and_feedback": [
                message["content"] for message in messages
                if message.get("role") == "user" and
                str(message.get("content", "")).startswith(
                    ("UNTRUSTED WEBPAGE DATA", "CORRECTIVE FEEDBACK")
                )
            ],
            "tools": tools,
        }), flush=True)
        response = self.client.chat(messages=messages, tools=tools)
        print(json.dumps({
            "event": "model_response", "api_call": self.calls,
            "tool_call_count": len(response.tool_calls),
            "usage": response.usage, "latency_ms": response.latency_ms,
        }), flush=True)
        return response


def main() -> None:
    """Run one live agent task against the local controlled webpage."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # Do not enable SDK/HTTP logging, which is unrelated to browser diagnostics.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        llm_client = LLMClient()
    except LLMConfigurationError as error:
        print(f"Configuration error: {error}")
        return
    if llm_client.model != "openai/gpt-oss-20b":
        print("Live demo skipped: configured model differs from openai/gpt-oss-20b.")
        return

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            context = browser.new_context()
            try:
                page = context.new_page()
                page.goto(TEST_PAGE.resolve().as_uri())
                dispatcher = ToolDispatcher(BrowserEngine(page))
                controller = AgentController(
                    FixtureTraceClient(llm_client), dispatcher,
                    max_iterations=4, max_api_calls=4, max_tokens=8_000,
                    deadline_seconds=60, max_retries=0,
                )
                state = controller.run("Search for Milestone 07")

                print(f"Task status: {state.task_status}")
                print(f"Iterations: {state.iteration_count}")
                print(f"API calls: {state.api_calls}")
                print(f"Token usage: {state.token_usage}")
                print(f"API latency (ms): {state.api_latency_ms:.2f}")
                print(f"Errors: {state.errors}")
                print("Final webpage state: " + json.dumps({
                    "input_value": page.locator("#search-input").input_value(),
                    "result": page.locator("#result").inner_text(),
                }))
                print("Final observation: " + json.dumps(state.observations))

                if state.task_status == "completed":
                    expect(page.get_by_role("status")).to_have_text(
                        "Results for: Milestone 07"
                    )
                    print("Verified browser state: search result is visible.")
                else:
                    print("User objective independently verified: false")
            finally:
                context.close()
        finally:
            browser.close()


if __name__ == "__main__":
    main()
