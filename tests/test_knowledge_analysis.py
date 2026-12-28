"""Independent metric arithmetic, oracle boundaries and frozen fixture integrity."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from knowledge.benchmark import build_store, validate_manifest
from knowledge.evidence import PreparedAnswer, Quotation, prepare_context
from knowledge.failure_analysis import diagnose, load_dataset, oracle_hits, reference_check, summarize
from knowledge.retrieval import TfidfRetriever


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = build_store(Path(temporary.name)/"analysis.sqlite3", [
            {"source_id":"synthetic", "title":"Test", "text":"The tank stores 85 liters. Its hatch is blue."}])
        self.question = {"id":"test", "question":"What is the tank capacity?", "category":"exact",
                         "relevant_sources":["synthetic"], "conflict":False,
                         "required_evidence":[{"source_id":"synthetic", "text":"The tank stores 85 liters."}]}

    def test_frozen_inputs_and_separate_heldout_sources(self):
        self.assertTrue(validate_manifest())
        dev, qs = load_dataset("development")
        held, hs = load_dataset("heldout")
        self.assertEqual(len(qs), 25)
        self.assertGreaterEqual(len(hs), 20)
        self.assertFalse({d['source_id'] for d in dev} & {d['source_id'] for d in held})

    def test_oracle_uses_only_real_persisted_chunks_and_labelled_sources(self):
        hits = oracle_hits(self.store, self.question)
        self.assertEqual(len(hits), 1)
        self.assertIsNotNone(self.store.get_chunk(hits[0].chunk.chunk_id))
        self.assertIn(self.question['required_evidence'][0]['text'], hits[0].chunk.text)
        self.assertEqual(hits[0].score, 1)

    def test_oracle_exposes_downstream_gate_failure(self):
        rows = diagnose(self.store, TfidfRetriever(self.store), [self.question])
        self.assertEqual(rows[0]['location'], 'downstream')
        self.assertEqual(rows[0]['oracle_same_gate_reason'], 'insufficient_evidence')
        self.assertTrue(rows[0]['oracle_bypass_gate']['reference_complete'])
        self.assertTrue(rows[0]['oracle_label_quotes_valid'])

    def test_faithful_but_irrelevant_quote_is_not_a_complete_answer(self):
        context = prepare_context('tank', oracle_hits(self.store,self.question), min_coverage=0)
        quote = Quotation(text="Its hatch is blue.", citation_ids=[context.items[0].citation_id])
        answer = PreparedAnswer(mode='extractive', abstained=False, quotes=(quote,))
        check = reference_check(self.question,context,answer)
        self.assertTrue(check['faithful'])
        self.assertTrue(check['citation_membership'])
        self.assertFalse(check['reference_complete'])

    def test_partial_compound_answer_does_not_receive_full_credit(self):
        question = {**self.question, 'required_evidence':self.question['required_evidence'] +
                    [{'source_id':'synthetic','text':'Its hatch is blue.'}]}
        context = prepare_context('tank',oracle_hits(self.store,question),min_coverage=0)
        quote = Quotation(text='The tank stores 85 liters.',citation_ids=[context.items[0].citation_id])
        check = reference_check(question,context,PreparedAnswer(mode='extractive',abstained=False,quotes=(quote,)))
        self.assertEqual(check['reference_spans_covered'],[True,False])
        self.assertFalse(check['reference_complete'])

    def test_conflicting_labels_require_explicit_unresolved_flag(self):
        question = {**self.question,'conflict':True}
        context = prepare_context('tank',oracle_hits(self.store,question),min_coverage=0)
        answer = PreparedAnswer(mode='extractive',abstained=False,quotes=(Quotation(
            text='The tank stores 85 liters.',citation_ids=[context.items[0].citation_id]),))
        self.assertFalse(reference_check(question,context,answer)['reference_complete'])
        self.assertTrue(reference_check(question,context,answer,conflict=True)['reference_complete'])

    def test_abstention_has_no_vacuous_citation_or_correctness_credit(self):
        context = prepare_context('unknown',[])
        check = reference_check(self.question,context,PreparedAnswer(mode='extractive',abstained=True))
        self.assertIsNone(check['faithful'])
        self.assertIsNone(check['citation_membership'])
        self.assertFalse(check['reference_complete'])

    def test_summary_denominators_distinguish_coverage_from_correctness(self):
        default = dict(reference_complete=False,faithful=None,citation_membership=None,
                       citation_source_correct=None,precision_at_3=1/3,recall_at_3=1,candidate_recall=1,rr=1)
        rows = [{**default,'id':'a','answerable':True,'abstained':False,'reference_complete':True,
                 'faithful':True,'citation_membership':True,'citation_source_correct':True},
                {**default,'id':'b','answerable':True,'abstained':True},
                {**default,'id':'c','answerable':False,'abstained':True}]
        result=summarize(rows)
        self.assertEqual(result['answer_coverage'],.5)
        self.assertEqual(result['correctness_proxy_on_returned'],1)
        self.assertEqual(result['correct_answer_rate'],.5)
        self.assertEqual(result['abstention_accuracy'],2/3)
        self.assertEqual(result['unanswerable_abstention'],1)

    def test_bad_dataset_name_is_rejected(self):
        with self.assertRaises(ValueError):
            load_dataset('unknown')


if __name__ == '__main__':
    unittest.main()
