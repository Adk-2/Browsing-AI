"""Offline persistence demo. Run 'record', then 'history' in a new process."""

from browser.runtime import browser_launch_options

import argparse
import json
from types import SimpleNamespace
from unittest.mock import Mock

from playwright.sync_api import sync_playwright

from agent import AgentController
from agent.controller import DEFAULT_ALLOWED_URL
from browser import BrowserEngine
from llm import LLMResponse
from memory import Database, MemoryRepository, MemoryDatabaseError
from tools import ToolDispatcher


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["record", "history"])
    parser.add_argument("--db", help="SQLite file; defaults to AGENT_DB_PATH or agent.db")
    args = parser.parse_args()
    try:
        repository = MemoryRepository(Database(args.db))
        if args.command == "history":
            for task in repository.list_tasks():
                print(json.dumps({"task": task, "actions": repository.get_actions(task["task_id"])}))
            return
        # Deliberately mocked decisions: no LLMClient or external API is created.
        client = Mock()
        client.chat.side_effect = [
            LLMResponse(None, (SimpleNamespace(
                id=str(index), function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
            ),), {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}, 0.0)
            for index, (name, arguments) in enumerate([
                ("fill", {"selector": "#query", "text": "Milestone 08"}),
                ("fill", {"selector": "#search-input", "text": "Milestone 08"}),
                ("click", {"selector": "#search-button"}),
            ])
        ]
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(**browser_launch_options())
            try:
                with browser.new_context() as context:
                    page = context.new_page()
                    page.goto(DEFAULT_ALLOWED_URL)
                    state = AgentController(client, ToolDispatcher(BrowserEngine(page)),
                                            memory_repository=repository).run("Search for Milestone 08")
                    assert page.locator("#result").inner_text() == "Results for: Milestone 08"
                    print(json.dumps({"task_id": state.task_id, "status": state.task_status,
                                      "mock_api_calls": state.api_calls, "dom_verified": True}))
            finally:
                browser.close()
    except MemoryDatabaseError as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
