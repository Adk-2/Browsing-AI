import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from browser import BrowserEngine
from tools.dispatcher import ToolDispatcher


def main() -> None:
    """Run hardcoded, LLM-style JSON instructions against the local fixture."""
    test_page = (
        Path(__file__).parent / "tests" / "fixtures" / "interaction_demo.html"
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            context = browser.new_context()
            try:
                page = context.new_page()
                dispatcher = ToolDispatcher(BrowserEngine(page))
                instructions = [
                    json.dumps(
                        {
                            "action": "navigate",
                            "url": test_page.resolve().as_uri(),
                        }
                    ),
                    '{"action":"fill","selector":"placeholder=Search the local demo","text":"Pydantic tools"}',
                    '{"action":"click","selector":"role=button[name=\\"Search\\"]"}',
                    '{"action":"read_page"}',
                    '{"action":"get_links"}',
                ]

                for instruction in instructions:
                    result = dispatcher.execute_json(instruction)
                    print(f"Instruction: {instruction}")
                    print(f"Execution result: {result.model_dump()}")
                    if not result.success:
                        print(f"Instruction failed: {result.error}")
                        return
                    if result.action == "read_page":
                        expect(page.get_by_role("status")).to_have_text(
                            "Results for: Pydantic tools"
                        )
                        print("Search result: Results for: Pydantic tools")
            finally:
                context.close()
        finally:
            browser.close()


if __name__ == "__main__":
    main()
