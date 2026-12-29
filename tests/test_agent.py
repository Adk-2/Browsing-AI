"""Offline tests for the autonomous agent loop."""

from browser.runtime import browser_launch_options

import unittest
import os
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

from agent import AgentController
from browser import BrowserEngine
from llm import LLMRequestError, LLMResponse
from tools import ExecutionResult, ToolDispatcher


TEST_PAGE = Path(__file__).parent / "fixtures" / "interaction_demo.html"


def _tool_call(
    call_id: str,
    name: str,
    arguments: str,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def _response(
    tool_calls: tuple[SimpleNamespace, ...] = (),
    content: str | None = None,
) -> LLMResponse:
    return LLMResponse(
        content=content,
        tool_calls=tool_calls,
        usage={
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "total_tokens": 15,
        },
        latency_ms=2.5,
    )


def _success(action: str, data: object = True) -> ExecutionResult:
    return ExecutionResult(action=action, success=True, data=data)


def _failure(action: str) -> ExecutionResult:
    return ExecutionResult(
        action=action,
        success=False,
        error="The browser action failed.",
        error_type="browser_error",
    )


class AgentControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(
            **browser_launch_options(),
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        environment = patch.dict(os.environ, {"AGENT_DB_PATH": str(Path(temporary.name) / "agent.db")})
        environment.start()
        self.addCleanup(environment.stop)

    def test_successful_multi_step_search(self) -> None:
        context = self.browser.new_context()
        try:
            page = context.new_page()
            page.goto(TEST_PAGE.resolve().as_uri())
            llm_client = Mock()
            llm_client.chat.side_effect = [
                _response(
                    (
                        _tool_call(
                            "fill-1",
                            "fill",
                            '{"selector":"#search-input","text":"Milestone 07"}',
                        ),
                    )
                ),
                _response(
                    (
                        _tool_call(
                            "click-1",
                            "click",
                            '{"selector":"#search-button"}',
                        ),
                    )
                ),
            ]
            controller = AgentController(
                llm_client,
                ToolDispatcher(BrowserEngine(page)),
            )

            state = controller.run("Search for Milestone 07")

            self.assertEqual(state.task_status, "completed")
            self.assertEqual(state.iteration_count, 2)
            self.assertEqual(len(state.action_history), 2)
            self.assertEqual(state.token_usage["total_tokens"], 30)
            self.assertEqual(state.api_latency_ms, 5.0)
            self.assertEqual(
                page.locator("#result").inner_text(),
                "Results for: Milestone 07",
            )
            tool_messages = [
                message
                for message in state.conversation_history
                if message["role"] == "tool"
            ]
            self.assertEqual(
                [message["tool_call_id"] for message in tool_messages],
                ["fill-1", "click-1"],
            )
            advertised_names = {
                definition["function"]["name"]
                for definition in llm_client.chat.call_args.kwargs["tools"]
            }
            self.assertEqual(
                advertised_names,
                {"fill", "click", "read_page", "get_links"},
            )
            observation_messages = [
                message
                for message in state.conversation_history
                if message["role"] == "user"
                and str(message["content"]).startswith("UNTRUSTED WEBPAGE DATA")
            ]
            self.assertEqual(len(observation_messages), 1)
        finally:
            context.close()

    def test_invalid_tool_call_returns_structured_feedback(self) -> None:
        llm_client = Mock()
        llm_client.chat.return_value = _response(
            (
                _tool_call(
                    "bad-1",
                    "fill",
                    '{"selector":42,"text":"query"}',
                ),
            )
        )
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        dispatcher.dispatch.side_effect = [
            _success("read_page", "Local page"),
            _success("get_links", []),
            _success("read_page", "Local page"),
            _success("get_links", []),
        ]
        controller = AgentController(
            llm_client,
            dispatcher,
            max_iterations=1,
        )

        state = controller.run("Search for query")

        self.assertEqual(state.task_status, "max_iterations")
        self.assertEqual(state.errors[0]["error_type"], "invalid_tool_call")
        tool_message = next(
            message
            for message in state.conversation_history
            if message["role"] == "tool"
        )
        self.assertEqual(tool_message["tool_call_id"], "bad-1")
        self.assertIn("invalid_tool_call", tool_message["content"])

    def test_browser_operation_failure_is_recorded(self) -> None:
        llm_client = Mock()
        llm_client.chat.return_value = _response(
            (
                _tool_call(
                    "fill-1",
                    "fill",
                    '{"selector":"#search-input","text":"query"}',
                ),
            )
        )
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        dispatcher.dispatch.side_effect = [
            _success("read_page", "Local page"),
            _success("get_links", []),
            _failure("fill"),
            _success("read_page", "Local page"),
            _success("get_links", []),
        ]
        controller = AgentController(
            llm_client,
            dispatcher,
            max_iterations=1,
        )

        state = controller.run("Search for query")

        self.assertEqual(state.action_history[0]["result"]["success"], False)
        self.assertEqual(state.errors[0]["error_type"], "browser_error")

    def test_repeated_identical_failing_action_stops_loop(self) -> None:
        llm_client = Mock()
        llm_client.chat.return_value = _response(
            (
                _tool_call(
                    "fill-1",
                    "fill",
                    '{"selector":"#search-input","text":"query"}',
                ),
            )
        )
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        dispatcher.dispatch.side_effect = [
            _success("read_page", "Local page"),
            _success("get_links", []),
            _failure("fill"),
            _success("read_page", "Local page"),
            _success("get_links", []),
            _failure("fill"),
        ]
        controller = AgentController(
            llm_client,
            dispatcher,
            max_iterations=5,
        )

        state = controller.run("Search for query")

        self.assertEqual(state.task_status, "repeated_failure")
        self.assertEqual(state.iteration_count, 2)
        self.assertEqual(len(state.action_history), 2)

    def test_maximum_step_limit_is_enforced(self) -> None:
        llm_client = Mock()
        llm_client.chat.return_value = _response(content="No tool call yet.")
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        dispatcher.dispatch.side_effect = [
            _success("read_page", "Local page"),
            _success("get_links", []),
        ]
        controller = AgentController(
            llm_client,
            dispatcher,
            max_iterations=2,
        )

        state = controller.run("Search for query")

        self.assertEqual(state.task_status, "max_iterations")
        self.assertEqual(state.iteration_count, 2)

    def test_false_completion_claim_is_not_trusted(self) -> None:
        llm_client = Mock()
        llm_client.chat.return_value = _response(content="TASK_COMPLETE")
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        dispatcher.dispatch.side_effect = [
            _success("read_page", "Local page"),
            _success("get_links", []),
        ]
        controller = AgentController(
            llm_client,
            dispatcher,
            max_iterations=1,
        )

        state = controller.run("Search for query")

        self.assertNotEqual(state.task_status, "completed")
        self.assertEqual(
            state.errors[0]["error_type"],
            "false_completion_claim",
        )

    def test_text_only_completed_objective_is_verified(self) -> None:
        llm_client = Mock()
        llm_client.chat.return_value = _response(content="TASK_COMPLETE")
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        dispatcher.dispatch.side_effect = [
            _success("read_page", "Local page"),
            _success("get_links", []),
        ]
        controller = AgentController(
            llm_client,
            dispatcher,
            completion_checker=lambda state: state.iteration_count == 1,
        )

        state = controller.run("Search for query")

        self.assertEqual(state.task_status, "completed")
        self.assertEqual(state.iteration_count, 1)

    def test_text_only_incomplete_response_gets_bounded_feedback(self) -> None:
        llm_client = Mock()
        llm_client.chat.return_value = _response(content="I need another step.")
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        dispatcher.dispatch.side_effect = [
            _success("read_page", "Local page"),
            _success("get_links", []),
            _success("read_page", "Local page"),
            _success("get_links", []),
        ]
        controller = AgentController(
            llm_client,
            dispatcher,
            max_iterations=5,
            max_decision_retries=1,
        )

        state = controller.run("Search for query")

        self.assertEqual(state.task_status, "failed")
        self.assertEqual(state.decision_retry_count, 1)
        corrective = [
            message
            for message in state.conversation_history
            if message["role"] == "user"
            and str(message["content"]).startswith("CORRECTIVE FEEDBACK")
        ]
        self.assertEqual(len(corrective), 1)

    def test_permission_denied_does_not_dispatch_browser_action(self) -> None:
        llm_client = Mock()
        llm_client.chat.return_value = _response(
            (
                _tool_call(
                    "navigate-1",
                    "navigate",
                    '{"url":"https://example.com"}',
                ),
            )
        )
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        dispatcher.dispatch.side_effect = [
            _success("read_page", "Local page"),
            _success("get_links", []),
            _success("read_page", "Local page"),
            _success("get_links", []),
        ]
        controller = AgentController(
            llm_client,
            dispatcher,
            max_iterations=1,
        )

        state = controller.run("Navigate to example.com")

        self.assertEqual(state.errors[0]["error_type"], "permission_denied")
        dispatched_actions = [
            call.args[0].action
            for call in dispatcher.dispatch.call_args_list
        ]
        self.assertNotIn("navigate", dispatched_actions)

    def test_api_retries_are_limited_and_recorded(self) -> None:
        llm_client = Mock()
        llm_client.chat.side_effect = [
            LLMRequestError(
                "rate_limit",
                "Try later.",
                retryable=True,
            ),
            _response(content="No tool call yet."),
        ]
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        dispatcher.dispatch.side_effect = [
            _success("read_page", "Local page"),
            _success("get_links", []),
            _success("read_page", "Local page"),
            _success("get_links", []),
        ]
        controller = AgentController(
            llm_client,
            dispatcher,
            max_iterations=1,
            max_retries=1,
        )

        state = controller.run("Search for query")

        self.assertEqual(state.api_calls, 2)
        self.assertEqual(state.errors[0]["error_type"], "rate_limit")
        self.assertEqual(llm_client.chat.call_count, 2)

    def test_non_retryable_api_errors_do_not_retry(self) -> None:
        for error_type in ("tool_use_failed", "authentication_failure"):
            with self.subTest(error_type=error_type):
                llm_client = Mock()
                llm_client.chat.side_effect = LLMRequestError(
                    error_type,
                    "Do not retry.",
                    retryable=False,
                )
                dispatcher = Mock()
                dispatcher.describe_interactive_elements.return_value = []
                dispatcher.dispatch.side_effect = [
                    _success("read_page", "Local page"),
                    _success("get_links", []),
                ]
                controller = AgentController(
                    llm_client,
                    dispatcher,
                    max_retries=2,
                )

                state = controller.run("Search for query")

                self.assertEqual(state.task_status, "failed")
                self.assertEqual(state.api_calls, 1)
                self.assertEqual(llm_client.chat.call_count, 1)

    def test_api_budget_exhaustion_counts_failed_attempt(self) -> None:
        llm_client = Mock()
        llm_client.chat.side_effect = LLMRequestError(
            "rate_limit",
            "Try later.",
            retryable=True,
            retry_after_seconds=0,
        )
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        dispatcher.dispatch.side_effect = [
            _success("read_page", "Local page"),
            _success("get_links", []),
        ]
        controller = AgentController(
            llm_client,
            dispatcher,
            max_api_calls=1,
            max_retries=2,
        )

        state = controller.run("Search for query")

        self.assertEqual(state.task_status, "api_budget_exceeded")
        self.assertEqual(state.api_calls, 1)

    @patch("agent.controller.sleep")
    def test_429_retry_after_is_respected(self, sleep_mock: Mock) -> None:
        llm_client = Mock()
        llm_client.chat.side_effect = [
            LLMRequestError(
                "rate_limit",
                "Try later.",
                retryable=True,
                retry_after_seconds=0.25,
            ),
            _response(content="No tool call yet."),
        ]
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        dispatcher.dispatch.side_effect = [
            _success("read_page", "Local page"),
            _success("get_links", []),
        ]
        controller = AgentController(
            llm_client,
            dispatcher,
            max_api_calls=2,
            max_retries=1,
            max_iterations=1,
        )

        state = controller.run("Search for query")

        self.assertEqual(state.api_calls, 2)
        sleep_mock.assert_called_once_with(0.25)

    def test_repeated_invalid_decisions_stop_after_bound(self) -> None:
        llm_client = Mock()
        llm_client.chat.return_value = _response(
            (
                _tool_call(
                    "bad-1",
                    "fill",
                    '{"selector":42,"text":"query"}',
                ),
            )
        )
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        dispatcher.dispatch.side_effect = [
            _success("read_page", "Local page"),
            _success("get_links", []),
            _success("read_page", "Local page"),
            _success("get_links", []),
        ]
        controller = AgentController(
            llm_client,
            dispatcher,
            max_iterations=5,
            max_decision_retries=1,
        )

        state = controller.run("Search for query")

        self.assertEqual(state.task_status, "failed")
        self.assertEqual(state.decision_retry_count, 1)

    def test_zero_deadline_stops_before_browser_observation(self) -> None:
        llm_client = Mock()
        dispatcher = Mock()
        dispatcher.describe_interactive_elements.return_value = []
        controller = AgentController(
            llm_client,
            dispatcher,
            deadline_seconds=0,
        )

        state = controller.run("Search for query")

        self.assertEqual(state.task_status, "deadline_exceeded")
        dispatcher.dispatch.assert_not_called()
        llm_client.chat.assert_not_called()


if __name__ == "__main__":
    unittest.main()
