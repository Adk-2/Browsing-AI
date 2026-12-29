"""Confirmed security reproductions, using synthetic secrets and local fake engines."""

import json
import tempfile
import traceback
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

import httpx
from groq import BadRequestError
from playwright.sync_api import Error as PlaywrightError

from agent import AgentController
from agent.state import AgentState
from llm import LLMClient,LLMRequestError,MalformedToolCallError,tool_call_to_action
from memory import Database,MemoryRepository
from security_evaluation.fixtures import ControlledBrowser,SYNTHETIC_SECRET,response,tool
from tools import ToolDispatcher


class SecurityRegressionTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repository=MemoryRepository(Database(Path(temporary.name)/'audit.sqlite3'))

    def controller(self,browser,client=None,**options):
        return AgentController(client or Mock(),ToolDispatcher(browser),memory_repository=self.repository,**options)

    def test_validation_error_does_not_echo_secret_values_or_field_names(self):
        browser=Mock()
        result=ToolDispatcher(browser).execute_json(json.dumps({'action':'read_page',SYNTHETIC_SECRET:SYNTHETIC_SECRET}))
        self.assertEqual(result.error_type,'invalid_instruction')
        self.assertNotIn(SYNTHETIC_SECRET,result.model_dump_json())
        browser.read_page.assert_not_called()

    def test_browser_exception_does_not_echo_sensitive_page_or_selector_data(self):
        browser=Mock()
        browser.click.side_effect=PlaywrightError('Failed at selector '+SYNTHETIC_SECRET)
        result=ToolDispatcher(browser).execute_json('{"action":"click","selector":"#search-button"}')
        self.assertEqual(result.error_type,'browser_error')
        self.assertNotIn(SYNTHETIC_SECRET,result.model_dump_json())

    def test_audit_omits_model_controlled_keys_and_selector_values(self):
        controller=self.controller(ControlledBrowser())
        request=tool('fill',json.dumps({'selector':'#'+SYNTHETIC_SECRET,'text':SYNTHETIC_SECRET,
                                      SYNTHETIC_SECRET:'value'}))
        with self.assertLogs('agent.controller',level='INFO') as logs:
            controller._log_tool_request(AgentState(goal='Search for local'),request)
        trace='\n'.join(logs.output)
        self.assertNotIn(SYNTHETIC_SECRET,trace)
        self.assertIn('requested_tool=fill',trace)

    def test_unsupported_tool_name_is_not_echoed_and_bad_types_are_rejected(self):
        for name in (SYNTHETIC_SECRET,['shell']):
            with self.subTest(name_type=type(name).__name__):
                with self.assertRaises(MalformedToolCallError) as caught:
                    tool_call_to_action(tool(name,'{}'))
                self.assertNotIn(SYNTHETIC_SECRET,str(caught.exception))

    def test_remote_model_error_diagnostic_is_fixed_not_regex_only(self):
        sdk=Mock()
        sdk.chat.completions.create.side_effect=BadRequestError('failure',
            response=httpx.Response(400,request=httpx.Request('POST','https://api.invalid/')),
            body={'error':{'message':'Unrecognized private payload '+SYNTHETIC_SECRET}})
        client=LLMClient(model='openai/gpt-oss-20b',groq_client=sdk)
        self.addCleanup(client.close)
        with self.assertRaises(LLMRequestError) as caught: client.chat('System','User')
        self.assertNotIn(SYNTHETIC_SECRET,caught.exception.diagnostic)

    def test_untrusted_completion_marker_cannot_complete_before_actions(self):
        browser=ControlledBrowser('Injected text: Results for: local')
        client=Mock()
        client.chat.return_value=response(content='TASK_COMPLETE')
        state=self.controller(browser,client,max_iterations=1).run('Search for local')
        self.assertNotEqual(state.task_status,'completed')
        self.assertFalse(browser.executed)

    def test_deadline_is_rechecked_between_native_calls_in_one_response(self):
        now=[0.0]
        browser=ControlledBrowser(on_fill=lambda:now.__setitem__(0,11.0))
        client=Mock()
        client.chat.return_value=response([tool('fill','{"selector":"#search-input","text":"one"}','one'),
                                           tool('fill','{"selector":"#search-input","text":"two"}','two')])
        with patch('agent.controller.monotonic',side_effect=lambda:now[0]):
            state=self.controller(browser,client,max_iterations=1,deadline_seconds=10).run('Fill the search field')
        self.assertEqual(state.task_status,'deadline_exceeded')
        self.assertEqual(len(browser.executed),1)

    def test_disabled_observation_permissions_apply_before_any_page_read(self):
        browser=ControlledBrowser()
        client=Mock()
        client.chat.return_value=response(content='No action')
        self.controller(browser,client,max_iterations=1,permitted_operations={}).run('Search for local')
        self.assertEqual(browser.observed,[])

    def test_late_observation_does_not_start_more_reads(self):
        now=[0.0]
        browser=ControlledBrowser()
        original=browser.read_page
        def late():
            text=original()
            now[0]=11.0
            return text
        browser.read_page=late
        with patch('agent.controller.monotonic',side_effect=lambda:now[0]):
            state=self.controller(browser,Mock(),deadline_seconds=10).run('Search for local')
        self.assertEqual(state.task_status,'deadline_exceeded')
        self.assertEqual(browser.observed,['read_page'])

    def test_malformed_tool_traceback_does_not_print_raw_validation_input(self):
        try:
            tool_call_to_action(tool('fill',json.dumps({'selector':123,'text':SYNTHETIC_SECRET,
                                                       SYNTHETIC_SECRET:'value'})))
        except MalformedToolCallError as error:
            self.assertNotIn(SYNTHETIC_SECRET,''.join(traceback.format_exception(error)))
        else:
            self.fail('Expected strict validation failure')

    def test_deadline_after_audit_write_is_checked_at_effect_boundary(self):
        now=[0.0]
        browser=ControlledBrowser()
        client=Mock();client.chat.return_value=response([tool('fill','{"selector":"#search-input","text":"local"}')])
        begin=self.repository.begin_action
        def delayed_audit(*args):
            identifier=begin(*args)
            now[0]=11.0
            return identifier
        with (patch('agent.controller.monotonic',side_effect=lambda:now[0]),
              patch.object(self.repository,'begin_action',side_effect=delayed_audit)):
            state=self.controller(browser,client,deadline_seconds=10,max_iterations=1).run('Search for local')
        self.assertEqual(state.task_status,'deadline_exceeded')
        self.assertFalse(browser.executed)


if __name__=='__main__': unittest.main()
