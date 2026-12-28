"""Background submission/status/cancellation and bounded SSE subscriptions."""

import asyncio
import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Request, Response
from fastapi.responses import StreamingResponse

from .job_schemas import JobResponse
from .jobs import JobError, TERMINAL, utc_now
from .schemas import ErrorResponse, TaskRequest


router = APIRouter(responses={
    code: {"model": ErrorResponse} for code in (403, 404, 409, 410, 413, 415, 422, 429, 500, 503)
})


def sse_frame(kind, data, event_id=None):
    """Only fixed event names and JSON-encoded structured metadata enter frames."""
    prefix = f"id: {event_id}\n" if event_id is not None else ""
    return f"{prefix}event: {kind}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


async def event_frames(manager, subscription, request):
    """Async generator: replay, await a coalesced wakeup, or send an idle heartbeat."""
    try:
        while not await request.is_disconnected():
            subscription.wakeup.clear()  # Clear before reading to avoid lost notifications.
            try:
                events, snapshot = manager.read_events(subscription)
            except JobError as error:
                if error.code == "events_expired":
                    yield sse_frame("history_expired", {
                        "job_id": subscription.job_id, "timestamp": utc_now().isoformat(),
                    })
                    return
                raise
            for event in events:
                subscription.cursor = event.event_id
                yield sse_frame(event.kind, event.model_dump(mode="json"), event.event_id)
            if snapshot.state in TERMINAL and subscription.cursor >= snapshot.last_event_id:
                return
            try:
                await asyncio.wait_for(subscription.wakeup.wait(), manager.config.heartbeat_seconds)
            except TimeoutError:
                yield sse_frame("heartbeat", {
                    "job_id": subscription.job_id, "timestamp": utc_now().isoformat(),
                })
    finally:
        manager.unsubscribe(subscription)


class JobEventResponse(StreamingResponse):
    """Also close a generator suspended at yield when the socket send fails."""

    def __init__(self, manager, subscription, request):
        self.manager = manager
        self.subscription = subscription
        super().__init__(event_frames(manager, subscription, request), media_type="text/event-stream",
                         headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            try:
                await self.body_iterator.aclose()
            finally:
                self.manager.unsubscribe(self.subscription)


@router.post("/jobs", response_model=JobResponse, status_code=202)
def submit_job(payload: TaskRequest, request: Request, response: Response):
    job = request.app.state.job_manager.submit(payload.query)
    response.headers["Location"] = f"/jobs/{job.job_id}"
    return job


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job(job_id: UUID, request: Request):
    return request.app.state.job_manager.get(str(job_id))


@router.post("/jobs/{job_id}/cancel", response_model=JobResponse)
def cancel_job(job_id: UUID, request: Request):
    return request.app.state.job_manager.cancel(str(job_id))


@router.get("/jobs/{job_id}/events", response_class=StreamingResponse,
            responses={200: {"content": {"text/event-stream": {}}}, 204: {"description": "Already caught up"}})
async def job_events(
    job_id: UUID, request: Request,
    last_event_id: Annotated[str | None, Header(max_length=20, pattern=r"^[0-9]+$")] = None,
):
    manager = request.app.state.job_manager
    cursor = int(last_event_id) if last_event_id is not None else None
    subscription = manager.subscribe(str(job_id), cursor)
    try:
        events, snapshot = manager.read_events(subscription)
    except Exception:
        manager.unsubscribe(subscription)
        raise
    if snapshot.state in TERMINAL and not events:
        manager.unsubscribe(subscription)
        return Response(status_code=204)
    return JobEventResponse(manager, subscription, request)
