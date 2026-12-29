"""Offline permission regressions with mocked decisions and a real local page."""

from browser.runtime import browser_launch_options

import json
import unittest
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

from agent import AgentController
from agent.controller import DEFAULT_ALLOWED_URL
from browser import BrowserEngine
from llm import tool_call_to_action
from tools import ToolDispatcher
from tests.test_agent import _response, _tool_call


class PermissionDiagnosticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(**browser_launch_options())

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        environment = patch.dict(os.environ, {"AGENT_DB_PATH": str(Path(temporary.name) / "agent.db")})
        environment.start()
        self.addCleanup(environment.stop)
        self.context = self.browser.new_context()
        self.page = self.context.new_page()
        self.page.goto(DEFAULT_ALLOWED_URL)
        self.engine = BrowserEngine(self.page)
        self.dispatcher = ToolDispatcher(self.engine)

    def tearDown(self):
        self.context.close()

    def test_observation_contains_usable_controls_and_only_allowlisted_targets(self):
        client = Mock()
        captured = []
        def decide(**kwargs):
            captured.extend(deepcopy(kwargs["messages"]))
            return _response(content="Need a tool")
        client.chat.side_effect = decide
        controller = AgentController(client, self.dispatcher, max_iterations=1)
        controller.run("Search for query")
        observation = captured[-1]["content"]
        self.assertIn("PAGE_INTERACTIVE_ELEMENTS:", observation)
        self.assertIn('"accessible_name": "Search"', observation)
        self.assertIn('"placeholder": "Search the local demo"', observation)
        elements = self.engine.describe_interactive_elements()
        textbox = next(e for e in elements if e["role"] == "textbox")
        self.assertIn("placeholder=Search the local demo", textbox["selectors"])
        for element in elements:
            for selector in element["selectors"]:
                self.assertEqual(self.engine._locator(selector).count(), 1)
        targets = controller._permitted_targets(elements)
        self.assertEqual({(t["operation"], t["selector"]) for t in targets}, {
            ("fill", "#search-input"),
            ("fill", "placeholder=Search the local demo"),
            ("click", "#search-button"),
            ("click", 'role=button[name="Search"]'),
        })

    def test_invalid_selector_recovers_then_completes_multiple_steps(self):
        client = Mock()
        client.chat.side_effect = [
            _response((_tool_call("bad", "fill", '{"selector":"#query","text":"Milestone 07"}'),)),
            _response((_tool_call("fill", "fill", '{"selector":"placeholder=Search the local demo","text":"Milestone 07"}'),)),
            _response((_tool_call("click", "click", '{"selector":"role=button[name=\\"Search\\"]"}'),)),
        ]
        controller = AgentController(client, self.dispatcher, max_api_calls=3)
        with self.assertLogs("agent.controller", level="INFO") as logs:
            state = controller.run("Search for Milestone 07")
        self.assertEqual(state.task_status, "completed")
        self.assertEqual(state.api_calls, 3)
        self.assertEqual(len(state.action_history), 2)
        self.assertEqual(self.page.locator("#result").inner_text(), "Results for: Milestone 07")
        self.assertEqual(state.errors[0]["error_type"], "permission_denied")
        feedback = next(m["content"] for m in state.conversation_history
                        if str(m.get("content", "")).startswith("CORRECTIVE FEEDBACK"))
        self.assertIn("#search-input", feedback)
        self.assertIn("placeholder=Search the local demo", feedback)
        self.assertNotIn("#search-button", feedback)
        trace = "\n".join(logs.output)
        for required in ("iteration=1", "requested_tool=fill", "[REDACTED selector]", "permission_denied", "corrective_feedback=", "executed_tool=click"):
            self.assertIn(required, trace)
        self.assertNotIn("#query",trace)  # Even a simple model-controlled ID may contain a secret.

    def test_repeated_selector_denials_stop_after_three_calls_without_dispatch(self):
        client = Mock()
        client.chat.return_value = _response((_tool_call("bad", "click", '{"selector":"#query"}'),))
        dispatcher = Mock(wraps=self.dispatcher)
        state = AgentController(client, dispatcher).run("Search for query")
        self.assertEqual(state.task_status, "failed")
        self.assertEqual(state.api_calls, 3)
        self.assertEqual(len(state.errors), 3)
        self.assertEqual(state.action_history, [])
        self.assertTrue(all(c.args[0].action in {"read_page", "get_links"}
                            for c in dispatcher.dispatch.call_args_list))
        self.assertEqual(self.page.locator("#result").inner_text(), "")

    def test_disallowed_action_does_not_execute(self):
        client = Mock()
        client.chat.return_value = _response((_tool_call("denied", "fill", '{"selector":"#search-input","text":"query"}'),))
        state = AgentController(client, self.dispatcher, max_iterations=1,
                                permitted_operations={"read_page": None, "get_links": None}).run("Search for query")
        self.assertEqual(state.errors[0]["error_type"], "permission_denied")
        self.assertIn("not enabled", state.errors[0]["message"])
        self.assertEqual(self.page.locator("#search-input").input_value(), "")

    def test_exact_policy_accepts_aliases_and_rejects_equivalent_unlisted_selectors(self):
        controller = AgentController(Mock(), self.dispatcher)
        for name, arguments in [
            ("navigate", {"url": DEFAULT_ALLOWED_URL}),
            ("fill", {"selector": "#search-input", "text": "any query"}),
            ("fill", {"selector": "placeholder=Search the local demo", "text": "query"}),
            ("click", {"selector": "#search-button"}),
            ("click", {"selector": 'role=button[name="Search"]'}),
            ("read_page", {}), ("get_links", {}),
        ]:
            with self.subTest(name=name, arguments=arguments):
                self.assertTrue(controller._is_permitted(tool_call_to_action(
                    _tool_call("valid", name, json.dumps(arguments)))))
        for selector in ('input', 'role=textbox[name="Search"]', '#search-button'):
            self.assertFalse(controller._is_permitted(tool_call_to_action(
                _tool_call("invalid", "fill", json.dumps({"selector": selector, "text": "query"})))))

    def test_logs_redact_sensitive_and_malformed_arguments(self):
        controller = AgentController(Mock(), self.dispatcher)
        safe = controller._sanitize_log_arguments({
            "text": "private query", "url": "https://user:password@example.com/private?token=secret",
            "selector": 'input[value="private value"]', "extra": {"nested": "private nested"},
        })
        output = json.dumps(safe)
        for secret in ("private query", "password", "private value", "private nested", "token=secret"):
            self.assertNotIn(secret, output)
        self.assertEqual(controller._sanitize_log_arguments("malformed private data"), "<unavailable>")


if __name__ == "__main__":
    unittest.main()
