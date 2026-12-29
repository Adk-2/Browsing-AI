"""Unit tests for the Groq client and native browser tool conversion."""

from browser.runtime import browser_launch_options

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from groq import (
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    RateLimitError,
)
from playwright.sync_api import expect, sync_playwright

from browser import BrowserEngine
from llm import (
    BROWSER_TOOL_DEFINITIONS,
    LLMClient,
    LLMRequestError,
    LLMResponse,
    MalformedToolCallError,
    tool_call_to_action,
)
from live_llm_demo import run_llm_fill
from tools import ExecutionResult, FillAction, ToolDispatcher


TEST_PAGE = Path(__file__).parent / "fixtures" / "interaction_demo.html"


def _tool_call(
    name: str = "fill",
    arguments: str = (
        '{"selector":"#search-input","text":"Milestone 06"}'
    ),
) -> SimpleNamespace:
    return SimpleNamespace(
        function=SimpleNamespace(name=name, arguments=arguments)
    )


def _response(tool_calls: list[SimpleNamespace]) -> SimpleNamespace:
    usage = SimpleNamespace(
        prompt_tokens=12,
        completion_tokens=7,
        total_tokens=19,
    )
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=None, tool_calls=tool_calls)
            )
        ],
        usage=usage,
    )


class LLMClientTests(unittest.TestCase):
    def test_chat_records_usage_latency_and_tool_calls(self) -> None:
        groq_client = Mock()
        groq_client.chat.completions.create.return_value = _response(
            [_tool_call()]
        )
        client = LLMClient(model="test-model", groq_client=groq_client)

        response = client.chat(
            "System",
            "User",
            tools=BROWSER_TOOL_DEFINITIONS,
        )

        self.assertEqual(
            response.usage,
            {
                "prompt_tokens": 12,
                "completion_tokens": 7,
                "total_tokens": 19,
            },
        )
        self.assertGreaterEqual(response.latency_ms, 0)
        self.assertEqual(len(response.tool_calls), 1)
        request = groq_client.chat.completions.create.call_args.kwargs
        self.assertEqual(request["model"], "test-model")
        self.assertEqual(
            request["messages"],
            [
                {"role": "system", "content": "System"},
                {"role": "user", "content": "User"},
            ],
        )
        self.assertEqual(request["tools"], BROWSER_TOOL_DEFINITIONS)
        self.assertEqual(request["tool_choice"], "auto")
        self.assertEqual(request["reasoning_effort"], "low")
        self.assertEqual(request["max_completion_tokens"], 1024)

    def test_chat_accepts_full_conversation_history(self) -> None:
        groq_client = Mock()
        groq_client.chat.completions.create.return_value = _response([])
        client = LLMClient(model="test-model", groq_client=groq_client)
        conversation = [
            {"role": "system", "content": "System"},
            {"role": "assistant", "content": None, "tool_calls": []},
            {
                "role": "tool",
                "tool_call_id": "call-1",
                "content": '{"success":true}',
            },
        ]

        client.chat(messages=conversation)

        request = groq_client.chat.completions.create.call_args.kwargs
        self.assertEqual(request["messages"], conversation)

    @patch("llm.client.Groq")
    def test_constructor_disables_automatic_retries(self, groq_class: Mock) -> None:
        LLMClient(api_key="test-key", model="test-model")

        groq_class.assert_called_once_with(
            api_key="test-key",
            timeout=30.0,
            max_retries=0,
        )

    def test_authentication_failure_returns_categorized_error(self) -> None:
        groq_client = Mock()
        response = httpx.Response(
            401,
            request=httpx.Request("POST", "https://api.groq.com"),
        )
        groq_client.chat.completions.create.side_effect = AuthenticationError(
            "bad key",
            response=response,
            body=None,
        )
        client = LLMClient(model="test-model", groq_client=groq_client)

        with self.assertRaises(LLMRequestError) as context:
            client.chat("System", "User")

        self.assertEqual(context.exception.error_type, "authentication_failure")
        self.assertEqual(context.exception.status_code, 401)
        self.assertFalse(context.exception.retryable)

    def test_tool_use_failed_preserves_status_and_code(self) -> None:
        groq_client = Mock()
        response = httpx.Response(
            400,
            request=httpx.Request("POST", "https://api.groq.com"),
        )
        groq_client.chat.completions.create.side_effect = BadRequestError(
            "tool use failed",
            response=response,
            body={
                "error": {
                    "code": "tool_use_failed",
                    "message": "Tool choice is required, but model did not call a tool",
                }
            },
        )
        client = LLMClient(model="test-model", groq_client=groq_client)

        with self.assertRaises(LLMRequestError) as context:
            client.chat("System", "User")

        self.assertEqual(context.exception.error_type, "tool_use_failed")
        self.assertEqual(context.exception.status_code, 400)
        self.assertEqual(context.exception.code, "tool_use_failed")
        self.assertFalse(context.exception.retryable)
        self.assertIn("did not call a tool", context.exception.diagnostic)

    def test_rate_limit_returns_categorized_error(self) -> None:
        groq_client = Mock()
        response = httpx.Response(
            429,
            request=httpx.Request("POST", "https://api.groq.com"),
            headers={"retry-after": "2"},
        )
        groq_client.chat.completions.create.side_effect = RateLimitError(
            "too many requests",
            response=response,
            body=None,
        )
        client = LLMClient(model="test-model", groq_client=groq_client)

        with self.assertRaises(LLMRequestError) as context:
            client.chat("System", "User")

        self.assertEqual(context.exception.error_type, "rate_limit")
        self.assertEqual(context.exception.status_code, 429)
        self.assertTrue(context.exception.retryable)
        self.assertEqual(context.exception.retry_after_seconds, 2.0)

    def test_request_timeout_returns_categorized_error(self) -> None:
        groq_client = Mock()
        groq_client.chat.completions.create.side_effect = APITimeoutError(
            httpx.Request("POST", "https://api.groq.com")
        )
        client = LLMClient(model="test-model", groq_client=groq_client)

        with self.assertRaises(LLMRequestError) as context:
            client.chat("System", "User")

        self.assertEqual(context.exception.error_type, "request_timeout")
        self.assertTrue(context.exception.retryable)

    def test_server_error_is_distinguished_and_retryable(self) -> None:
        groq_client = Mock()
        response = httpx.Response(
            500,
            request=httpx.Request("POST", "https://api.groq.com"),
        )
        groq_client.chat.completions.create.side_effect = InternalServerError(
            "server error",
            response=response,
            body={"error": {"code": "server_error", "message": "Server failed"}},
        )
        client = LLMClient(model="test-model", groq_client=groq_client)

        with self.assertRaises(LLMRequestError) as context:
            client.chat("System", "User")

        self.assertEqual(context.exception.error_type, "server_error")
        self.assertEqual(context.exception.status_code, 500)
        self.assertTrue(context.exception.retryable)


class ToolDefinitionTests(unittest.TestCase):
    def test_native_definitions_cover_all_browser_actions(self) -> None:
        names = [
            definition["function"]["name"]
            for definition in BROWSER_TOOL_DEFINITIONS
        ]

        self.assertEqual(
            names,
            ["navigate", "click", "fill", "read_page", "get_links"],
        )
        for definition in BROWSER_TOOL_DEFINITIONS:
            parameters = definition["function"]["parameters"]
            self.assertNotIn("action", parameters["properties"])
            self.assertNotIn("action", parameters.get("required", []))

    def test_tool_call_converts_to_existing_pydantic_action(self) -> None:
        action = tool_call_to_action(_tool_call())

        self.assertIsInstance(action, FillAction)
        self.assertEqual(action.selector, "#search-input")
        self.assertEqual(action.text, "Milestone 06")

    def test_malformed_tool_calls_raise_specific_error(self) -> None:
        malformed_calls = [
            _tool_call(arguments="{"),
            _tool_call(arguments='{"selector":42,"text":"query"}'),
            _tool_call(name="unknown"),
        ]

        for tool_call in malformed_calls:
            with self.subTest(tool_call=tool_call):
                with self.assertRaises(MalformedToolCallError):
                    tool_call_to_action(tool_call)


class LLMFillPipelineTests(unittest.TestCase):
    def test_mocked_llm_fill_is_converted_and_dispatched(self) -> None:
        llm_client = Mock()
        llm_client.chat.return_value = LLMResponse(
            content=None,
            tool_calls=(_tool_call(),),
            usage={
                "prompt_tokens": 12,
                "completion_tokens": 7,
                "total_tokens": 19,
            },
            latency_ms=4.5,
        )
        dispatcher = Mock()
        dispatcher.dispatch.return_value = ExecutionResult(
            action="fill",
            success=True,
            data=True,
        )

        response, result = run_llm_fill(llm_client, dispatcher)

        self.assertEqual(response.latency_ms, 4.5)
        self.assertTrue(result.success)
        dispatched_action = dispatcher.dispatch.call_args.args[0]
        self.assertEqual(
            dispatched_action,
            FillAction(
                action="fill",
                selector="#search-input",
                text="Milestone 06",
            ),
        )

    def test_non_permitted_fill_never_reaches_dispatcher(self) -> None:
        llm_client = Mock()
        llm_client.chat.return_value = LLMResponse(
            content=None,
            tool_calls=(
                _tool_call(arguments='{"selector":"#other","text":"query"}'),
            ),
            usage={},
            latency_ms=1,
        )
        dispatcher = Mock()

        with self.assertRaises(MalformedToolCallError):
            run_llm_fill(llm_client, dispatcher)

        dispatcher.dispatch.assert_not_called()


class MockedLLMBrowserStateTests(unittest.TestCase):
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

    def test_mocked_llm_fill_reaches_expected_local_page_state(self) -> None:
        context = self.browser.new_context()
        try:
            page = context.new_page()
            page.goto(TEST_PAGE.resolve().as_uri())
            llm_client = Mock()
            llm_client.chat.return_value = LLMResponse(
                content=None,
                tool_calls=(_tool_call(),),
                usage={},
                latency_ms=1,
            )
            dispatcher = ToolDispatcher(BrowserEngine(page))

            _, result = run_llm_fill(llm_client, dispatcher)

            self.assertTrue(result.success)
            expect(page.locator("#search-input")).to_have_value("Milestone 06")
        finally:
            context.close()


if __name__ == "__main__":
    unittest.main()
