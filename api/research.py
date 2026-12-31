"""Web-only approved collections; ephemeral research through the existing workflow."""

import asyncio
import json
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from time import perf_counter

from fastapi import APIRouter, Request
from pydantic import Field, field_validator

from knowledge.fixtures import corpus_documents
from knowledge.models import Source
from knowledge.policy import StoragePolicy
from knowledge.retrieval import TfidfRetriever
from knowledge.store import KnowledgeStore
from research_workflow.graph import ResearchWorkflow
from research_workflow.state import ResearchResult

from .schemas import APIModel
from .service import ServiceError
from research.internet import ApprovalRequest, Discovery, InternetResult, SearchRequest


class ResearchRequest(APIModel):
    question: str = Field(strict=True, min_length=1, max_length=1000)
    collection_id: Literal["station-fixtures", "approved-public"] = "station-fixtures"
    allow_public_fetch: bool = Field(default=False, strict=True)

    @field_validator("question")
    @classmethod
    def question_text(cls, value):
        value = value.strip()
        if not value or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("A nonempty plain-text question is required")
        return value


class SourceSummary(APIModel):
    source_id: str
    title: str
    url: str


class Collection(APIModel):
    id: str
    name: str
    description: str
    mode: Literal["offline_fixture", "live_public"]
    sources: list[SourceSummary]


class CollectionsResponse(APIModel):
    collections: list[Collection]
    generation_enabled: Literal[False] = False


class ResearchResponse(APIModel):
    collection_id: str
    mode: Literal["offline_fixture", "live_public"]
    ephemeral: Literal[True] = True
    result: ResearchResult


def load_public_policy(path):
    """Trusted operator file only. Fail closed; never read a path from an HTTP request."""
    from public_research.policy import PublicPolicy

    if path is None:
        return None
    try:
        file = Path(path)
        if file.stat().st_size > 16_384:
            raise ValueError
        data = json.loads(file.read_text(encoding="utf-8"))
        if (set(data) != {"restrictions_reviewed", "sources"}
                or data["restrictions_reviewed"] is not True
                or not isinstance(data["sources"], dict) or not 1 <= len(data["sources"]) <= 3):
            raise ValueError
        return PublicPolicy(data["sources"], restrictions_reviewed=True)
    except Exception:
        raise ValueError("Invalid trusted web source-grants file") from None


async def finish_worker(function, *args):
    """Drain cooperative work before corpus cleanup, including repeated cancellation."""
    return await finish_task(asyncio.to_thread(function, *args))


async def finish_task(awaitable):
    task = asyncio.create_task(awaitable)
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    if cancelled:
        # Retrieve any exception without emitting raw exception text.
        try:
            task.result()
        finally:
            raise asyncio.CancelledError
    return task.result()


class WebResearchService:
    def __init__(self, public_policy=None, *, telemetry=None):
        self.public_policy = public_policy
        self.busy = threading.Lock()
        self.telemetry = telemetry

    def collections(self):
        items = [Collection(
            id="station-fixtures", name="Harbor station handbook",
            description="14 synthetic documents for offline research. Includes conflicting and adversarial text.",
            mode="offline_fixture", sources=[SourceSummary(
                source_id=d["source_id"], title=d["title"], url=self.fixture_url(d["source_id"]),
            ) for d in corpus_documents()],
        )]
        if self.public_policy is not None:
            items.append(Collection(
                id="approved-public", name="Approved public sources",
                description="Live HTTPS reads from reviewed server grants; no destination discovery.",
                mode="live_public", sources=[SourceSummary(
                    source_id=s.source_id, title=s.source_id, url=s.url,
                ) for s in self.public_policy.sources],
            ))
        return CollectionsResponse(collections=items)

    @staticmethod
    def fixture_url(source_id):
        # Metadata identity only; no HTTP server or browser is opened for ingestion.
        return "http://127.0.0.1:8081/" + source_id

    def offline(self, question):
        started = perf_counter()
        with TemporaryDirectory(prefix="webweaver-research-") as temporary:
            docs = corpus_documents()
            grants = {d["source_id"]: self.fixture_url(d["source_id"]) for d in docs}
            store = KnowledgeStore(Path(temporary) / "corpus.sqlite3", policy=StoragePolicy(grants))
            for doc in docs:
                store.put(Source(source_id=doc["source_id"], url=grants[doc["source_id"]]),
                          doc["title"], doc["text"])
            if self.telemetry:
                self.telemetry.research_stage("ingest", "ok", "ok", perf_counter()-started, None)
            return ResearchWorkflow(TfidfRetriever(store)).run(question)

    async def run(self, payload):
        live = payload.collection_id == "approved-public"
        if live and self.public_policy is None:
            raise ServiceError("collection_unavailable")
        if payload.allow_public_fetch != live:
            raise ServiceError("public_fetch_consent_required" if live else "invalid_request")
        if not self.busy.acquire(blocking=False):
            raise ServiceError("research_busy")
        started = perf_counter()
        try:
            if not live:
                result = await finish_worker(self.offline, payload.question)
            else:
                result = await finish_task(self.live(payload.question))
            if self.telemetry:
                previous = 0.
                for event in result.trace:
                    self.telemetry.research_stage(event.node, event.outcome, event.code,
                                                  max(0, event.elapsed_ms-previous)/1000, result.run_id)
                    previous = event.elapsed_ms
                self.telemetry.model_usage(mode="research_offline", calls=result.model_calls, tokens=0)
            return ResearchResponse(collection_id=payload.collection_id,
                                    mode="live_public" if live else "offline_fixture", result=result)
        except (ServiceError, asyncio.CancelledError):
            if self.telemetry:
                self.telemetry.research_stage("setup", "error", "research_unavailable", perf_counter()-started, None)
            raise
        except Exception:
            if self.telemetry:
                self.telemetry.research_stage("setup", "error", "research_unavailable", perf_counter()-started, None)
            raise ServiceError("research_unavailable") from None
        finally:
            self.busy.release()

    async def live(self, question):
        from public_research.reader import PublicHTTPReader
        from public_research.session import PublicResearchSession

        reader = PublicHTTPReader(self.public_policy)
        with PublicResearchSession(reader) as session:
            started = perf_counter()
            fetched, outcomes = await session.ingest()
            if self.telemetry:
                self.telemetry.research_stage("ingest", "ok" if all(f.success for f in fetched) else "error",
                    "ok" if all(f.success for f in fetched) else "public_fetch_failed", perf_counter()-started, None)
            # Refuse incomplete live collections rather than hide failed reads.
            if (not fetched or not all(f.success for f in fetched)
                    or not all(o.status in {"inserted", "updated", "unchanged"} for o in outcomes)):
                raise ServiceError("public_fetch_failed")
            return await finish_worker(session.workflow().run, question)


router = APIRouter(prefix="/research", tags=["research"])


@router.get("/collections", response_model=CollectionsResponse)
def collections(request: Request):
    return request.app.state.web_research.collections()


@router.post("/query", response_model=ResearchResponse)
async def research(payload: ResearchRequest, request: Request):
    return await request.app.state.web_research.run(payload)


@router.get("/internet/status")
def internet_status(request: Request):
    return request.app.state.internet_research.status()


@router.post("/internet/search", response_model=Discovery)
async def internet_search(payload: SearchRequest, request: Request):
    # Drain provider I/O before releasing the service's single active-run lock.
    return await finish_task(request.app.state.internet_research.discover(payload))


@router.post("/internet/answer", response_model=InternetResult)
async def internet_answer(payload: ApprovalRequest, request: Request):
    return await finish_task(request.app.state.internet_research.answer(payload))
