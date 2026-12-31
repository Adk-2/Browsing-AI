"""Offline boundary checks. Provider doubles here are never live acceptance evidence."""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from api.web import create_web_app
from llm.client import LLMRequestError, LLMResponse
from public_research.models import FetchResult, failure
from research.internet import (ApprovalRequest, InternetConfig, InternetResearchService,
                               SearchRequest, validate_answer)
from research.search import Candidate, ProviderFailure, TavilySearch, discovery_query


QUESTION = "Explain artificial intelligence and applications using sources."
CONFIG = InternetConfig(True, "test-tavily", "test-groq", "test-model")


class SearchDouble:
    calls = 0

    async def search(self, question, *, domains=()):
        self.calls += 1
        return [Candidate(id=f"S{i}", title=f"Source {i}", url=f"https://source{i}.example/article",
                          snippet="UNVERIFIED_SNIPPET_CANARY") for i in range(1, 5)], 1


class ReaderDouble:
    def __init__(self, policy):
        self.policy = policy

    async def read_batch(self, urls):
        results = []
        for source in self.policy.sources:
            if source.source_id == "S2":
                results.append(FetchResult(source_id=source.source_id, url=source.url, error=failure("access_restricted")))
            else:
                results.append(FetchResult(source_id=source.source_id, url=source.url, title="Fetched source",
                    success=True, content="Artificial intelligence helps computers perform reasoning and recognize patterns. "
                    "Applications include medical image analysis and fraud detection.", retrieved_at=datetime.now(timezone.utc)))
        return results


class ModelDouble:
    def __init__(self, *, invalid=False, quota=False):
        self.calls = 0
        self.closed = False
        self.invalid, self.quota = invalid, quota

    def chat(self, *, system_message, user_message):
        self.calls += 1
        if self.quota:
            raise LLMRequestError("rate_limit", "Safe rate limit", retryable=True)
        if "UNVERIFIED_SNIPPET_CANARY" in user_message:
            raise AssertionError("Discovery leaked into evidence")
        item = json.loads(user_message.split("\n", 1)[1])["evidence"][0]
        data = {"abstained": False, "claims": [{"text": "AI can assist with reasoning.",
            "evidence_ids": ["FABRICATED" if self.invalid else item["citation_id"]]}],
            "unanswered": [], "limitations": []}
        return LLMResponse(content=json.dumps(data), tool_calls=(), usage={"prompt_tokens": 100,
            "completion_tokens": 30, "total_tokens": 130}, latency_ms=1)

    def close(self):
        self.closed = True


class ResearchFlowTests(unittest.IsolatedAsyncioTestCase):
    def service(self, model=None, config=CONFIG):
        model = model or ModelDouble()
        search = SearchDouble()
        return InternetResearchService(config, search_factory=lambda key: search,
            reader_factory=ReaderDouble, client_factory=lambda **kwargs: model), search, model

    async def discovery(self, service):
        return await service.discover(SearchRequest(question=QUESTION, activate_live=True, public_data_only=True))

    async def test_discovery_never_fetches_or_synthesizes_and_requires_activation(self):
        service, search, model = self.service()
        result = await service.discover(SearchRequest(question=QUESTION))
        self.assertEqual(result.status, "failed")
        self.assertEqual(search.calls, 0)
        discovered = await self.discovery(service)
        self.assertEqual(discovered.status, "awaiting_approval")
        self.assertEqual(search.calls, 1)
        self.assertEqual(model.calls, 0)
        self.assertEqual(discovered.usage.search_requests, 1)

    async def test_partial_success_real_ingestion_retrieval_validation_and_no_replay(self):
        service, search, model = self.service()
        discovered = await self.discovery(service)
        payload = ApprovalRequest(run_id=discovered.run_id, candidate_ids=["S1", "S2", "S3"],
                                  approve_sources=True, public_data_only=True)
        result = await service.answer(payload)
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.usage.pages_fetched, 2)
        self.assertEqual(result.usage.pages_attempted, 3)
        self.assertEqual(result.failures[0].code, "access_restricted")
        self.assertEqual(result.failures[0].source_id, "S2")
        self.assertEqual(result.quotation_validation, "passed")
        self.assertEqual(result.usage.total_tokens, 130)
        self.assertEqual(result.usage.synthesis_requests, 1)
        # Materialization does not make the final checker trust altered quotations.
        from knowledge.evidence import EvidenceContext, EvidenceItem
        item = result.references[0]
        context = EvidenceContext(query=QUESTION, items=(EvidenceItem(**item.model_dump(),
            version=1, chunk_position=0, excerpt="Actual supporting passage.", truncated=False),), serialized="", reason=None)
        tampered = result.answer.model_dump()
        tampered["claims"][0]["evidence"][0]["text"] = "Fabricated quotation."
        with self.assertRaises(ValueError):
            validate_answer(json.dumps(tampered), context)
        self.assertTrue(model.closed)
        replay = await service.answer(payload)
        self.assertEqual(replay.failures[0].code, "run_expired_or_consumed")
        self.assertEqual(model.calls, 1)
        self.assertEqual(search.calls, 1)

    async def test_no_approval_or_invalid_ids_cannot_authorize_a_destination(self):
        service, _, model = self.service()
        discovered = await self.discovery(service)
        for ids, consent, expected in [(["S1"], False, "source_approval_required"),
                                       (["https://private.example/"], True, "invalid_source_selection"),
                                       (["S1", "S1"], True, "invalid_source_selection")]:
            result = await service.answer(ApprovalRequest(run_id=discovered.run_id,
                candidate_ids=ids, approve_sources=consent, public_data_only=True))
            self.assertEqual(result.failures[0].code, expected)
        self.assertEqual(model.calls, 0)

    async def test_invalid_quotes_allow_only_one_correction(self):
        service, _, model = self.service(ModelDouble(invalid=True))
        discovered = await self.discovery(service)
        result = await service.answer(ApprovalRequest(run_id=discovered.run_id, candidate_ids=["S1"],
            approve_sources=True, public_data_only=True))
        self.assertEqual(result.status, "failed")
        self.assertIsNone(result.answer)
        self.assertEqual(model.calls, 2)
        self.assertEqual(result.usage.synthesis_requests, 1)
        self.assertEqual(result.usage.correction_requests, 1)
        self.assertEqual(result.usage.total_tokens, 260)

    async def test_quota_failure_never_retries_and_usage_remains_unknown(self):
        service, _, model = self.service(ModelDouble(quota=True))
        discovered = await self.discovery(service)
        result = await service.answer(ApprovalRequest(run_id=discovered.run_id, candidate_ids=["S1"],
            approve_sources=True, public_data_only=True))
        self.assertEqual(model.calls, 1)
        self.assertEqual(result.usage.correction_requests, 0)
        self.assertEqual(result.usage.usage_unknown_requests, 1)
        self.assertEqual(result.failures[0].code, "rate_limit")

    async def test_all_failed_pages_never_create_model_client(self):
        service, _, model = self.service()
        discovered = await self.discovery(service)
        result = await service.answer(ApprovalRequest(run_id=discovered.run_id, candidate_ids=["S2"],
            approve_sources=True, public_data_only=True))
        self.assertEqual(result.status, "abstained")
        self.assertEqual(model.calls, 0)
        self.assertEqual(result.usage.pages_fetched, 0)

    async def test_expiry_and_configuration_fail_closed(self):
        service, _, _ = self.service()
        discovered = await self.discovery(service)
        service.pending[str(discovered.run_id)].created -= 901
        result = await service.answer(ApprovalRequest(run_id=discovered.run_id, candidate_ids=["S1"],
            approve_sources=True, public_data_only=True))
        self.assertEqual(result.failures[0].code, "run_expired_or_consumed")
        service, search, _ = self.service(config=InternetConfig(False))
        result = await self.discovery(service)
        self.assertEqual(result.usage.search_requests, 0)
        self.assertEqual(search.calls, 0)
        self.assertIn("tavily_not_configured", [f.code for f in result.failures])

    async def test_live_client_receives_verified_transport_and_json_mode(self):
        service, _, model = self.service()
        options = []
        def factory(**kwargs):
            options.append(kwargs)
            return model
        service.client_factory = factory
        discovered = await self.discovery(service)
        await service.answer(ApprovalRequest(run_id=discovered.run_id, candidate_ids=["S1"],
            approve_sources=True, public_data_only=True))
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]["response_format"], {"type": "json_object"})
        self.assertEqual(options[0]["max_completion_tokens"], 2600)
        self.assertFalse(options[0]["http_client"].trust_env)
        self.assertTrue(options[0]["http_client"].is_closed)


class TavilyTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_bounded_deduplicated_https_discovery_and_explicit_request_parameters(self):
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(200, json={"results": [
                {"url": "https://source.example/article", "content": "x" * 2000},
                {"url": "https://source.example/article"}, {"url": "http://127.0.0.1/private"},
                *[{"url": f"https://source{i}.example/"} for i in range(8)]], "usage": {"credits": 1}})

        with patch("research.search.httpx.AsyncHTTPTransport", return_value=httpx.MockTransport(handler)):
            candidates, credits = await TavilySearch("test-key").search(QUESTION)
        self.assertEqual(len(requests), 1)
        self.assertEqual(len(candidates), 6)
        self.assertEqual(len(candidates[0].snippet), 800)
        self.assertEqual(credits, 1)
        body = json.loads(requests[0].content)
        self.assertFalse(body["auto_parameters"])
        self.assertFalse(body["include_answer"])
        self.assertFalse(body["include_raw_content"])
        self.assertEqual(body["max_results"], 10)
        self.assertNotIn("test-key", requests[0].url.query.decode())

    async def test_query_removes_output_format_instructions_without_a_model_request(self):
        self.assertEqual(discovery_query("Explain artificial intelligence and three major applications, using at least two reliable sources."),
                         "artificial intelligence and applications")
        self.assertEqual(discovery_query("What happened to Apollo 11?"), "What happened to Apollo 11")

    async def test_domain_filter_does_not_accept_urls_or_private_names(self):
        for domain in ("localhost", "127.0.0.1", "private.internal", "example.com/path", "example.com:443"):
            with self.assertRaises(ValueError):
                SearchRequest(question=QUESTION, source_domains=[domain])

    async def test_quota_response_is_safe_and_never_retried(self):
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(432, text="SECRET_PROVIDER_BODY")

        with patch("research.search.httpx.AsyncHTTPTransport", return_value=httpx.MockTransport(handler)):
            with self.assertRaisesRegex(ProviderFailure, "search_quota_or_rate_limit"):
                await TavilySearch("test-key").search(QUESTION)
        self.assertEqual(len(requests), 1)


class InternetAPITests(unittest.TestCase):
    def test_boundary_and_arbitrary_url_configuration_rejection(self):
        with tempfile.TemporaryDirectory() as temp:
            app = create_web_app(Path(temp) / "history.sqlite3")
            app.state.internet_research = InternetResearchService(InternetConfig(False))
            with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 1234)) as client:
                self.assertFalse(client.get("/research/internet/status").json()["available"])
                path = "/research/internet/search"
                self.assertEqual(client.post(path, content="{}").status_code, 415)
                self.assertEqual(client.post(path, json={"question": QUESTION}, headers={"Origin": "https://evil.example"}).status_code, 403)
                for extra in ({"url": "https://evil.example"}, {"api_key": "SECRET"}, {"activate_live": "true"}):
                    self.assertEqual(client.post(path, json={"question": QUESTION, **extra}).status_code, 422)
                result = client.post(path, json={"question": QUESTION, "activate_live": True, "public_data_only": True}).json()
                self.assertEqual(result["usage"]["search_requests"], 0)
                self.assertNotIn("SECRET", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
