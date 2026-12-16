"""Unit tests for browser instruction validation and dispatch."""

import unittest
from unittest.mock import Mock

from playwright.sync_api import Error as PlaywrightError
from pydantic import ValidationError

from tools.dispatcher import ToolDispatcher
from tools.schemas import (
    ClickAction,
    FillAction,
    GetLinksAction,
    NavigateAction,
    ReadPageAction,
    validate_instruction,
)


class InstructionValidationTests(unittest.TestCase):
    def test_valid_json_instructions_build_each_action_model(self) -> None:
        cases = [
            ('{"action":"navigate","url":"file:///local.html"}', NavigateAction),
            ('{"action":"click","selector":"#search-button"}', ClickAction),
            (
                '{"action":"fill","selector":"#search-input","text":"query"}',
                FillAction,
            ),
            ('{"action":"read_page"}', ReadPageAction),
            ('{"action":"get_links"}', GetLinksAction),
        ]

        for instruction, expected_model in cases:
            with self.subTest(instruction=instruction):
                self.assertIsInstance(validate_instruction(instruction), expected_model)

    def test_invalid_json_raises_validation_error(self) -> None:
        with self.assertRaises(ValidationError):
            validate_instruction('{"action":')


class DispatcherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.browser = Mock()
        self.dispatcher = ToolDispatcher(self.browser)

    def test_dispatcher_routes_each_action_to_browser_engine(self) -> None:
        self.browser.navigate.return_value = {
            "final_url": "file:///local.html",
            "title": "Local",
            "status_code": None,
            "timed_out": False,
        }
        self.browser.click.return_value = True
        self.browser.fill.return_value = True
        self.browser.read_page.return_value = "Local page"
        self.browser.get_links.return_value = [{"text": "Guide", "url": "file:///guide"}]
        instructions = [
            '{"action":"navigate","url":"file:///local.html"}',
            '{"action":"click","selector":"#search-button"}',
            '{"action":"fill","selector":"#search-input","text":"query"}',
            '{"action":"read_page"}',
            '{"action":"get_links"}',
        ]

        results = [self.dispatcher.execute_json(item) for item in instructions]

        self.assertTrue(all(result.success for result in results))
        self.browser.navigate.assert_called_once_with("file:///local.html")
        self.browser.click.assert_called_once_with("#search-button")
        self.browser.fill.assert_called_once_with("#search-input", "query")
        self.browser.read_page.assert_called_once_with()
        self.browser.get_links.assert_called_once_with()
        self.assertEqual(results[-1].data, [{"text": "Guide", "url": "file:///guide"}])

    def test_invalid_instructions_never_call_browser_methods(self) -> None:
        instructions = [
            '{"action":',
            '{"action":"unknown"}',
            '{"action":"navigate"}',
            '{"action":"click","selector":42}',
            '{"action":"read_page","extra":true}',
        ]

        for instruction in instructions:
            with self.subTest(instruction=instruction):
                result = self.dispatcher.execute_json(instruction)
                self.assertFalse(result.success)
                self.assertEqual(result.error_type, "invalid_instruction")

        self.browser.navigate.assert_not_called()
        self.browser.click.assert_not_called()
        self.browser.fill.assert_not_called()
        self.browser.read_page.assert_not_called()
        self.browser.get_links.assert_not_called()

    def test_expected_playwright_errors_return_structured_failure(self) -> None:
        self.browser.click.side_effect = PlaywrightError("page was closed")

        result = self.dispatcher.execute_json(
            '{"action":"click","selector":"#search-button"}'
        )

        self.assertFalse(result.success)
        self.assertEqual(result.action, "click")
        self.assertEqual(result.error_type, "browser_error")
        self.assertIn("page was closed", result.error or "")

    def test_engine_timeouts_return_structured_failure(self) -> None:
        self.browser.fill.return_value = False

        result = self.dispatcher.execute_json(
            '{"action":"fill","selector":"#missing","text":"query"}'
        )

        self.assertFalse(result.success)
        self.assertEqual(result.error_type, "browser_timeout")
        self.assertEqual(result.data, False)


if __name__ == "__main__":
    unittest.main()
