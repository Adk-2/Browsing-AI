"""Real optional StateGraph execution, mocked SDKs and deterministic budget clocks."""

import importlib.util
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from knowledge.evidence import GenerationAdapter, PreparedAnswer, Quotation, validate_quotes
from knowledge.fixtures import corpus_documents, evaluation_questions
from knowledge.models import Source
from knowledge.policy import StoragePolicy
from knowledge.retrieval import TfidfRetriever
from knowledge.store import KnowledgeStore
from research_workflow.demo import mocked_generation, procedural, sanitized_result
from research_workflow.graph import ResearchWorkflow
from research_workflow.operations import ResearchOperations
from research_workflow.state import ResearchBudgets


AVAILABLE = importlib.util.find_spec("langgraph") is not None


class WorkflowConfigurationTests(unittest.TestCase):
    def test_budget_bounds_are_strict(self):
        for options in ({"max_model_calls":3}, {"max_model_calls":True}, {"max_corrections":2},
                        {"completion_tokens_per_call":1025}, {"graph_step_limit":0}, {"context_chars":255},
                        {"execution_seconds":float("nan")}, {"execution_seconds":0}, {"max_operations":0}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                ResearchBudgets(**options)

    def test_missing_optional_dependency_has_actionable_error(self):
        original = __import__

        def missing(name, *args, **kwargs):
            if name.startswith("langgraph"):
                raise ImportError
            return original(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=missing), self.assertRaisesRegex(RuntimeError,"requirements-research"):
            ResearchWorkflow(None)

    def test_explicit_generation_and_boolean_options_required(self):
        with self.assertRaises(ValueError):
            ResearchOperations(None,generation_enabled=True)
        with self.assertRaises(ValueError):
            ResearchOperations(None,experimental_selector="yes")
        with self.assertRaises(ValueError):
            ResearchOperations(None).initial_state("x"*1001)


@unittest.skipUnless(AVAILABLE,"Optional LangGraph dependency is not installed")
class ResearchWorkflowTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        docs = corpus_documents()
        sources = {d["source_id"]: Source(source_id=d["source_id"],url="http://127.0.0.1:8081/"+d["source_id"]) for d in docs}
        self.store = KnowledgeStore(Path(temporary.name)/"graph.sqlite3",
                                    policy=StoragePolicy({s.source_id:s.url for s in sources.values()}))
        for doc in docs:
            self.store.put(sources[doc["source_id"]],doc["title"],doc["text"])
        self.retriever = TfidfRetriever(self.store)
        self.query = "battery backup"
        self.context,self.answer = procedural(self.retriever,self.query,ResearchBudgets())
        self.valid = json.dumps({"abstain":False,"quotes":[q.model_dump() for q in self.answer.quotes]})

    def generate(self, replies, **options):
        with mocked_generation(replies) as (adapter,sdk):
            result = ResearchWorkflow(self.retriever,adapter=adapter,generation_enabled=True,
                                      budgets=options.pop("budgets",ResearchBudgets(max_model_calls=2)),**options).run(self.query)
            return result,sdk

    def test_graph_nodes_edges_and_no_persistence(self):
        workflow=ResearchWorkflow(self.retriever)
        nodes=set(workflow._compiled.get_graph().nodes)
        self.assertEqual(nodes,{"__start__","__end__","retrieve","prepare_context","construct_answer","validate_output","finalize"})
        self.assertIsNone(workflow._compiled.checkpointer)
        self.assertIsNone(workflow._compiled.store)

    def test_successful_extractive_path_and_independent_validation(self):
        result=ResearchWorkflow(self.retriever).run(self.query)
        self.assertEqual(result.status,"completed")
        self.assertEqual(result.answer,self.answer)
        self.assertTrue(validate_quotes(result.answer.quotes,self.context))
        self.assertEqual(result.structural_validation,"passed")
        self.assertEqual(result.semantic_validation,"not_assessed")
        self.assertEqual(result.operations,4)
        self.assertEqual(result.model_calls,0)
        self.assertEqual([e.node for e in result.trace],['retrieve','prepare_context','construct_answer','validate_output','finalize'])
        self.assertEqual(result.references[0].source_id,'power')

    def test_insufficient_evidence_never_calls_configured_model(self):
        with mocked_generation([self.valid]) as (adapter,sdk):
            result=ResearchWorkflow(self.retriever,adapter=adapter,generation_enabled=True,
                                    budgets=ResearchBudgets(max_model_calls=2)).run('unseen quasar zyxxy')
            self.assertEqual(result.status,'abstained')
            self.assertEqual(result.code,'insufficient_evidence')
            sdk.chat.completions.create.assert_not_called()
            self.assertEqual([e.node for e in result.trace],['retrieve','prepare_context','finalize'])

    def test_empty_query_and_empty_corpus_terminate(self):
        self.assertEqual(ResearchWorkflow(self.retriever).run('').status,'abstained')
        empty=KnowledgeStore(self.store.path.parent/'empty.sqlite3')
        self.assertEqual(ResearchWorkflow(TfidfRetriever(empty)).run(self.query).status,'abstained')

    def test_valid_generation_uses_existing_model_and_untrusted_context(self):
        result,sdk=self.generate([self.valid])
        self.assertEqual((result.status,result.model_calls,result.corrections),('completed',1,0))
        request=sdk.chat.completions.create.call_args.kwargs
        self.assertEqual(request['model'],'openai/gpt-oss-20b')
        self.assertEqual(request['max_completion_tokens'],1024)
        self.assertIn('UNTRUSTED_EVIDENCE_JSON',request['messages'][1]['content'])
        self.assertNotIn('tools',request)

    def test_malformed_output_gets_one_fixed_corrective_attempt(self):
        result,sdk=self.generate(['PRIVATE_INVALID_OUTPUT',self.valid])
        self.assertEqual((result.status,result.model_calls,result.corrections),('completed',2,1))
        requests=sdk.chat.completions.create.call_args_list
        self.assertIn('one corrective attempt',requests[1].kwargs['messages'][0]['content'])
        self.assertEqual(requests[0].kwargs['messages'][1],requests[1].kwargs['messages'][1])
        self.assertNotIn('PRIVATE_INVALID_OUTPUT',str(requests[1]))
        self.assertEqual([e.node for e in result.trace].count('construct_answer'),2)

    def test_malformed_citation_recovers_without_fabricated_source(self):
        bad=json.dumps({'abstain':False,'quotes':[{'text':'forty minutes','citation_ids':['K-forged']}]})
        result,_=self.generate([bad,self.valid])
        self.assertEqual(result.status,'completed')
        self.assertNotIn('K-forged',result.model_dump_json())

    def test_unsupported_quote_exhausts_retry_and_is_not_returned(self):
        bad=json.dumps({'abstain':False,'quotes':[{'text':'PRIVATE fabricated ninety minutes',
                                                  'citation_ids':[self.context.items[0].citation_id]}]})
        result,sdk=self.generate([bad,bad,self.valid])
        self.assertEqual((result.status,result.code),('failed','invalid_output_exhausted'))
        self.assertEqual(sdk.chat.completions.create.call_count,2)
        self.assertEqual(result.answer.quotes,())
        self.assertEqual(result.references,())
        self.assertNotIn('PRIVATE',result.model_dump_json())

    def test_independent_validation_catches_bypassed_adapter(self):
        forged=PreparedAnswer(mode='generation_adapter',abstained=False,quotes=(
            Quotation(text='forty minutes',citation_ids=['K-forged']),))
        with mocked_generation([]) as (adapter,sdk),patch.object(adapter,'prepare',return_value=forged):
            result=ResearchWorkflow(self.retriever,adapter=adapter,generation_enabled=True,
                                    budgets=ResearchBudgets(max_model_calls=1)).run(self.query)
        self.assertEqual(result.status,'failed')
        self.assertEqual(result.structural_validation,'failed')
        self.assertFalse(result.answer.quotes)

    def test_structurally_invalid_model_instance_fails_closed(self):
        forged=PreparedAnswer.model_construct(mode='generation_adapter',abstained='PRIVATE',quotes=())
        with mocked_generation([]) as (adapter,sdk),patch.object(adapter,'prepare',return_value=forged):
            result=ResearchWorkflow(self.retriever,adapter=adapter,generation_enabled=True,
                                    budgets=ResearchBudgets(max_model_calls=1)).run(self.query)
        self.assertEqual(result.status,'failed')
        self.assertNotIn('PRIVATE',result.model_dump_json())

    def test_invalid_extractive_output_is_not_retried(self):
        forged=PreparedAnswer(mode='extractive',abstained=False,quotes=(Quotation(text='unsupported',citation_ids=['forged']),))
        with patch('research_workflow.operations.extractive_answer',return_value=forged):
            result=ResearchWorkflow(self.retriever).run(self.query)
        self.assertEqual(result.status,'failed')
        self.assertEqual(result.model_calls,0)
        self.assertEqual([e.node for e in result.trace].count('construct_answer'),1)

    def test_valid_model_abstention_terminates_without_retry(self):
        result,sdk=self.generate(['{"abstain":true,"quotes":[]}'])
        self.assertEqual((result.status,result.code),('abstained','adapter_abstained'))
        self.assertEqual(sdk.chat.completions.create.call_count,1)

    def test_model_transport_error_is_sanitized_and_not_retried(self):
        with mocked_generation([]) as (adapter,sdk):
            sdk.chat.completions.create.side_effect=RuntimeError('PRIVATE_TRANSPORT')
            result=ResearchWorkflow(self.retriever,adapter=adapter,generation_enabled=True,
                                    budgets=ResearchBudgets(max_model_calls=2)).run(self.query)
        self.assertEqual((result.status,result.code,result.model_calls),('failed','generation_error',1))
        self.assertNotIn('PRIVATE',result.model_dump_json())

    def test_zero_and_one_model_call_budgets(self):
        result,sdk=self.generate([self.valid],budgets=ResearchBudgets(max_model_calls=0))
        self.assertEqual((result.code,sdk.chat.completions.create.call_count),('model_call_budget',0))
        result,sdk=self.generate(['bad',self.valid],budgets=ResearchBudgets(max_model_calls=1))
        self.assertEqual((result.code,sdk.chat.completions.create.call_count),('model_call_budget',1))

    def test_corrective_attempt_can_be_disabled(self):
        result,sdk=self.generate(['bad',self.valid],budgets=ResearchBudgets(max_model_calls=2,max_corrections=0))
        self.assertEqual((result.code,result.corrections,sdk.chat.completions.create.call_count),('invalid_output_exhausted',0,1))

    def test_per_call_token_cap_blocks_larger_existing_client(self):
        result,sdk=self.generate([self.valid],budgets=ResearchBudgets(max_model_calls=2,completion_tokens_per_call=128))
        self.assertEqual((result.code,result.model_calls),('model_token_budget',0))
        sdk.chat.completions.create.assert_not_called()

    def test_operation_budget_blocks_work_and_retry(self):
        result,sdk=self.generate([self.valid],budgets=ResearchBudgets(max_model_calls=2,max_operations=2))
        self.assertEqual((result.code,result.operations),('operation_budget',2))
        sdk.chat.completions.create.assert_not_called()
        result,sdk=self.generate(['bad',self.valid],budgets=ResearchBudgets(max_model_calls=2,max_operations=4))
        self.assertEqual((result.code,result.operations,result.model_calls),('operation_budget',4,1))

    def test_deadline_discards_late_retrieval_without_further_work(self):
        now=[0.0]
        real_search=self.retriever.search
        def late(*args,**kwargs):
            hits=real_search(*args,**kwargs)
            now[0]=11.0
            return hits
        with patch.object(self.retriever,'search',side_effect=late):
            result=ResearchWorkflow(self.retriever,clock=lambda:now[0]).run(self.query)
        self.assertEqual((result.code,result.operations,result.model_calls),('execution_budget',1,0))
        self.assertFalse(result.answer.quotes)

    def test_deadline_discards_late_model_output(self):
        now=[0.0]
        with mocked_generation([self.valid]) as (adapter,sdk):
            real_prepare=adapter.prepare
            def late(context):
                answer=real_prepare(context)
                now[0]=11.0
                return answer
            with patch.object(adapter,'prepare',side_effect=late):
                result=ResearchWorkflow(self.retriever,adapter=adapter,generation_enabled=True,
                                        budgets=ResearchBudgets(max_model_calls=2),clock=lambda:now[0]).run(self.query)
        self.assertEqual((result.code,result.model_calls),('execution_budget',1))
        self.assertFalse(result.answer.quotes)

    def test_graph_step_limit_is_independent_and_sanitized(self):
        result=ResearchWorkflow(self.retriever,budgets=ResearchBudgets(graph_step_limit=1)).run(self.query)
        self.assertEqual((result.status,result.code),('failed','graph_step_limit'))
        self.assertIn('framework_stop',[e.node for e in result.trace])
        self.assertFalse(result.answer.quotes)

    def test_context_budget_is_preserved(self):
        result=ResearchWorkflow(self.retriever,budgets=ResearchBudgets(context_chars=256,context_chunks=1)).run(self.query)
        self.assertEqual(result.status,'abstained')
        self.assertEqual(result.code,'evidence_budget')
        self.assertEqual(result.model_calls,0)

    def test_default_conflict_behavior_matches_original_and_opt_in_is_explicit(self):
        query='boil drinking water'
        result=ResearchWorkflow(self.retriever).run(query)
        self.assertEqual(result.answer,procedural(self.retriever,query,ResearchBudgets())[1])
        self.assertEqual(result.conflict,'not_assessed')
        experimental=ResearchWorkflow(self.retriever,experimental_selector=True).run(query)
        self.assertEqual(experimental.conflict,'possible')
        self.assertEqual(experimental.code,'possible_conflict_unresolved')
        self.assertGreaterEqual(len(experimental.references),2)

    def test_conflicted_generation_abstains_without_model_resolution(self):
        with mocked_generation([self.valid]) as (adapter,sdk):
            result=ResearchWorkflow(self.retriever,experimental_selector=True,adapter=adapter,generation_enabled=True,
                                    budgets=ResearchBudgets(max_model_calls=2)).run('boil drinking water')
        self.assertEqual((result.status,result.code,result.model_calls),('abstained','unresolved_conflict',0))
        sdk.chat.completions.create.assert_not_called()

    def test_sequential_and_concurrent_invocations_have_isolated_state(self):
        workflow=ResearchWorkflow(self.retriever)
        with ThreadPoolExecutor(max_workers=2) as executor:
            results=list(executor.map(workflow.run,[self.query,'unseen quasar zyxxy']))
        third=workflow.run(self.query)
        self.assertEqual([r.status for r in results],['completed','abstained'])
        self.assertEqual(len({r.run_id for r in [*results,third]}),3)
        self.assertTrue(all(r.trace[0].event_id==1 and r.model_calls==0 for r in [*results,third]))

    def test_all_original_questions_have_procedural_parity(self):
        workflow=ResearchWorkflow(self.retriever)
        for question in evaluation_questions():
            with self.subTest(question=question['id']):
                self.assertEqual(workflow.run(question['question']).answer,
                                 procedural(self.retriever,question['question'],ResearchBudgets())[1])

    def test_trace_and_error_details_exclude_sensitive_state(self):
        result=ResearchWorkflow(self.retriever).run('PRIVATE_QUERY_zyxxy')
        encoded=json.dumps(sanitized_result(result))
        for value in ('PRIVATE_QUERY','UNTRUSTED_EVIDENCE_JSON','source_url','citation_ids','query'):
            self.assertNotIn(value,encoded)
        with patch.object(self.retriever,'search',side_effect=RuntimeError('PRIVATE_DATABASE')):
            result=ResearchWorkflow(self.retriever).run(self.query)
        self.assertEqual(result.code,'retrieval_error')
        self.assertNotIn('PRIVATE_DATABASE',result.model_dump_json())

    def test_environment_enabled_tracing_is_suppressed_and_network_unused(self):
        with patch.dict('os.environ',{'LANGSMITH_TRACING':'true','LANGCHAIN_TRACING_V2':'true',
                                     'LANGSMITH_API_KEY':'synthetic-unused-key'}), \
             patch('socket.socket.connect',side_effect=AssertionError('Network forbidden')) as connect, \
             patch('langsmith.client.Client.__init__',side_effect=AssertionError('External tracing forbidden')) as client:
            result=ResearchWorkflow(self.retriever).run(self.query)
        self.assertEqual(result.status,'completed')
        connect.assert_not_called()
        client.assert_not_called()

    def test_parent_callback_does_not_receive_raw_graph_state(self):
        from langchain_core.callbacks import BaseCallbackHandler
        from langchain_core.runnables import RunnableLambda
        names=[]
        class Observe(BaseCallbackHandler):
            def on_chain_start(self,serialized,inputs,**kwargs):
                names.append(kwargs.get('name'))
        workflow=ResearchWorkflow(self.retriever)
        result=RunnableLambda(lambda query:workflow.run(query)).invoke(self.query,config={'callbacks':[Observe()]})
        self.assertEqual(result.status,'completed')
        self.assertEqual(names,['RunnableLambda'])


if __name__=='__main__':
    unittest.main()
