"""TF-IDF arithmetic, corpus revisions, evaluation formulas and optional semantics."""

import math
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from knowledge.evaluation import evaluate
from knowledge.fixtures import corpus_documents, evaluation_questions
from knowledge.models import Chunking, Source
from knowledge.policy import StoragePolicy
from knowledge.retrieval import Retriever, TfidfRetriever, tokens
from knowledge.semantic import LocalSentenceRetriever, semantic_availability
from knowledge.store import KnowledgeStore


class KnowledgeRetrievalTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "retrieval.sqlite3"
        self.sources = {name: Source(source_id=name, url=f"http://127.0.0.1:8081/{name}")
                        for name in ("alpha", "beta", "gamma")}
        self.policy = StoragePolicy({name: source.url for name, source in self.sources.items()})
        self.store = KnowledgeStore(self.path, policy=self.policy)

    def put(self, source_id, content, title="Title"):
        return self.store.put(self.sources[source_id], title, content)

    def test_empty_corpus_empty_query_stop_words_and_unknown_vocabulary(self):
        retriever = TfidfRetriever(self.store)
        self.assertIsInstance(retriever, Retriever)
        self.assertEqual(retriever.search("research"), [])
        for query in ("", " \n", "what is the", "quasars zyxxy"):
            self.assertEqual(retriever.search(query), [])
        self.put("alpha", "apple pear")
        self.assertEqual(retriever.search("quasars zyxxy"), [])

    def test_tfidf_cosine_matches_independent_hand_calculation(self):
        self.put("alpha", "apple apple pear")
        self.put("beta", "pear carrot")
        self.put("gamma", "unrelated stone")
        hits = TfidfRetriever(self.store).search("apple")
        apple_weight = (1 + math.log(2)) * (1 + math.log(4 / 2))
        pear_weight = 1 + math.log(4 / 3)
        expected = apple_weight / math.sqrt(apple_weight ** 2 + pear_weight ** 2)
        self.assertEqual([hit.source_id for hit in hits], ["alpha"])
        self.assertAlmostEqual(hits[0].score, expected, places=12)
        self.assertEqual(hits[0].title, "Title")
        self.assertEqual(hits[0].document_hash, self.store.get_document("alpha").content_hash)

    def test_ranked_scores_thresholds_top_k_and_deterministic_ties(self):
        for name in self.sources:
            self.put(name, "apple pear")
        retriever = TfidfRetriever(self.store)
        hits = retriever.search("apple pear", top_k=2)
        self.assertEqual([hit.source_id for hit in hits], ["alpha", "beta"])
        self.assertTrue(all(0 <= hit.score <= 1 for hit in hits))
        self.assertGreaterEqual(hits[0].score, hits[1].score)
        self.assertEqual(TfidfRetriever(self.store, min_score=1).search("apple"), [])
        for options in ({"top_k": 0}, {"top_k": 21}, {"top_k": True}):
            with self.assertRaises(ValueError):
                retriever.search("apple", **options)
        for query in (None, "x" * 1001):
            with self.assertRaises(ValueError):
                retriever.search(query)
        with self.assertRaises(ValueError):
            TfidfRetriever(self.store, min_score=float("nan"))

    def test_unicode_casefold_and_numeric_tokens(self):
        self.assertEqual(tokens("The RÉSUMÉ channel 7"), ["résumé", "channel", "7"])
        self.put("alpha", "résumé channel 7")
        self.assertEqual(TfidfRetriever(self.store).search("RÉSUMÉ")[0].source_id, "alpha")

    def test_revision_refresh_removes_old_terms_and_dedup_avoids_rebuild(self):
        self.put("alpha", "orchard apples")
        retriever = TfidfRetriever(self.store)
        old = retriever.search("orchard")[0]
        self.assertEqual(retriever.rebuild_count, 1)
        self.put("alpha", "mercury sensor")
        self.assertEqual(retriever.search("orchard"), [])
        updated = retriever.search("mercury")[0]
        self.assertEqual(updated.chunk.version, 2)
        self.assertNotEqual(updated.chunk.chunk_id, old.chunk.chunk_id)
        self.assertEqual(retriever.rebuild_count, 2)
        self.put("alpha", "mercury sensor")
        retriever.search("mercury")
        self.assertEqual(retriever.rebuild_count, 2)

    def test_persistent_corpus_rebuild_preserves_results_and_citation_identity(self):
        self.put("alpha", "apple pear")
        original = TfidfRetriever(self.store).search("apple")
        rebuilt = TfidfRetriever(KnowledgeStore(self.path))
        self.assertEqual(rebuilt.search("apple"), original)
        self.assertEqual(rebuilt.index_revision, self.store.revision())

    def test_multi_chunk_update_only_indexes_one_complete_active_version(self):
        self.store.put(self.sources["alpha"], "Title", "apple pear peach plum", chunking=Chunking(2, 0))
        retriever = TfidfRetriever(self.store)
        self.assertEqual(retriever.search("plum")[0].chunk.position, 1)
        self.store.put(self.sources["alpha"], "Title", "winter sensor north observatory", chunking=Chunking(2, 0))
        self.assertEqual(retriever.search("plum"), [])
        self.assertEqual(retriever.search("observatory")[0].chunk.version, 2)
        self.assertEqual(len(self.store.snapshot()[1]), 2)
        self.assertEqual(self.store.stats()["retained_chunks"], 4)

    def test_metrics_have_known_precision_recall_and_reciprocal_rank(self):
        for name in self.sources:
            self.put(name, "apple pear")
        hits = TfidfRetriever(self.store).search("apple", top_k=3)
        ordered = [hits[1], hits[0]]  # Test double for metric arithmetic, not serving rankings.
        fake = SimpleNamespace(search=lambda query, top_k: ordered)
        questions = [{"id": "one", "category": "test", "question": "apple", "relevant_sources": ["alpha"]},
                     {"id": "two", "category": "test", "question": "apple", "relevant_sources": ["beta", "gamma"]}]
        result = evaluate(fake, questions, k=2)
        self.assertEqual(result["retrieval"]["precision_at_k"], 0.5)
        self.assertEqual(result["retrieval"]["recall_at_k"], 0.75)
        self.assertEqual(result["retrieval"]["mrr"], 0.75)
        self.assertGreaterEqual(result["retrieval"]["latency_mean_ms"], 0)

    def test_static_evaluation_labels_are_well_formed_and_separate_from_serving(self):
        documents, questions = corpus_documents(), evaluation_questions()
        source_ids = {document["source_id"] for document in documents}
        self.assertGreaterEqual(len(questions), 20)
        self.assertEqual(len({q["id"] for q in questions}), len(questions))
        self.assertTrue(all(set(q["relevant_sources"]) <= source_ids for q in questions))
        self.assertTrue({"exact", "paraphrase", "multi_document", "conflicting", "unanswerable"}
                        <= {q["category"] for q in questions})
        self.assertTrue(any(not q["relevant_sources"] for q in questions))
        serving_code = Path("knowledge/retrieval.py").read_text(encoding="utf-8")
        self.assertNotIn("questions.json", serving_code)
        self.assertNotIn("relevant_sources", serving_code)


class SemanticAvailabilityTests(unittest.TestCase):
    def test_unavailable_experiment_does_not_download_any_model(self):
        reason = semantic_availability("NONEXISTENT_LOCAL_MODEL_DIRECTORY")
        self.assertIsNotNone(reason)
        with self.assertRaises(RuntimeError):
            LocalSentenceRetriever(None, "NONEXISTENT_LOCAL_MODEL_DIRECTORY")

    @unittest.skipUnless(semantic_availability() is None,
                         "Sentence Transformers and an explicitly configured local model are unavailable")
    def test_optional_local_model_retrieval_is_verified_only_when_available(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Source(source_id="alpha", url="http://127.0.0.1:8081/alpha")
            store = KnowledgeStore(Path(directory) / "semantic.sqlite3",
                                   policy=StoragePolicy({source.source_id: source.url}))
            store.put(source, "Research", "A battery provides backup electricity during a power failure.")
            retriever = LocalSentenceRetriever(store, os.environ["BROWSING_AI_SENTENCE_MODEL_PATH"])
            hits = retriever.search("backup power")
            self.assertTrue(hits)
            self.assertEqual(hits[0].source_id, "alpha")
            self.assertTrue(0 <= hits[0].score <= 1)
