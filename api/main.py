"""Application assembly, local request boundary and sanitized exception handling."""

from ipaddress import ip_address
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException

from memory import MemoryDatabaseError

from .routes import router
from .schemas import ErrorDetail, ErrorResponse
from .service import ServiceError, TaskService
from .jobs import JobConfig, JobError, JobManager
from .job_routes import router as job_router
from .observability import ObservabilityMiddleware, Telemetry


ERRORS = {
    "collection_unavailable": (404, "This approved research collection is unavailable."),
    "public_fetch_consent_required": (422, "Confirm public fetching for this research request."),
    "public_fetch_failed": (502, "The approved public collection could not be fetched completely."),
    "research_busy": (429, "Another research request is active. Try again shortly."),
    "research_unavailable": (503, "Research is unavailable. Check server dependencies and try again."),
    "frontend_unavailable": (503, "Build the frontend first: npm ci and npm run build in frontend."),
    "invalid_request": (422, "Request validation failed."),
    "task_not_found": (404, "Task was not found."),
    "task_busy": (409, "Another task is active. Try again after it finishes."),
    "task_failed": (502, "Task did not complete successfully."),
    "storage_unavailable": (503, "Task storage is unavailable."),
    "model_not_configured": (503, "Live model execution is not configured."),
    "browser_failed": (503, "Browser execution is unavailable."),
    "internal_error": (500, "The request could not be completed."),
    "local_requests_only": (403, "Only local same-origin requests are permitted."),
    "request_too_large": (413, "Request body exceeds the allowed size."),
    "json_required": (415, "Task requests require application/json."),
    "not_found": (404, "Endpoint was not found."),
    "method_not_allowed": (405, "HTTP method is not permitted."),
    "job_not_found": (404, "Job is unknown or no longer retained."),
    "job_not_queued": (409, "Only queued jobs can be cancelled."),
    "queue_full": (429, "The job queue is full. Try again later."),
    "worker_unavailable": (503, "The background worker is not accepting jobs."),
    "job_retention_full": (503, "Job metadata capacity is temporarily unavailable."),
    "events_expired": (410, "Requested events have expired. Reconnect without Last-Event-ID."),
    "invalid_event_cursor": (409, "Event cursor is ahead of this job's history."),
    "stream_limit": (429, "The progress stream limit has been reached."),
}


def error_response(code: str, task_id: str | None = None, *, status_code=None) -> JSONResponse:
    status, message = ERRORS[code]
    body = ErrorResponse(error=ErrorDetail(code=code, message=message, task_id=task_id))
    headers = {"Retry-After": "1"} if code in {"task_busy", "queue_full", "stream_limit"} else None
    return JSONResponse(
        status_code=status_code or status, content=body.model_dump(mode="json"), headers=headers,
    )


class LocalRequestBoundary:
    """ASGI middleware checks local Host/Origin and bounds streamed request bodies."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        host = headers.get("host", "")
        peer = scope.get("client")
        try:
            local_peer = bool(peer) and ip_address(peer[0]).is_loopback
        except ValueError:
            local_peer = False
        # Accept only literal loopback names, with an optional numeric port.
        hostname, separator, port = host.partition(":")
        valid_host = hostname in {"127.0.0.1", "localhost"} and (
            not separator or len(port) <= 5 and port.isdigit() and 1 <= int(port) <= 65535
        )
        origin = headers.get("origin")
        if not local_peer or not valid_host or (
            origin is not None and origin != f"{scope['scheme']}://{host}"
        ):
            await error_response("local_requests_only")(scope, receive, send)
            return
        if scope["method"] == "POST" and scope["path"] in {
                "/tasks", "/jobs", "/research/query", "/research/internet/search", "/research/internet/answer"}:
            content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                await error_response("json_required")(scope, receive, send)
                return
        chunks = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > 4096:
                await error_response("request_too_large")(scope, receive, send)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        delivered = False

        async def replay_body():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}

        response_started = False

        async def tracked_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, replay_body, tracked_send)
        except Exception:
            # Catch before the server's error logger can print raw exception text.
            if not response_started:
                await error_response("internal_error")(scope, receive, send)


def create_app(database_path=None, *, model_mode=None, client_factory=None, job_config=None,
               repository_provider=None, telemetry=None) -> FastAPI:
    """Configure an app without starting Chrome, a server, or an LLM connection."""
    telemetry = telemetry or Telemetry()
    service = TaskService(
        database_path, model_mode=model_mode, client_factory=client_factory,
        repository_provider=repository_provider, telemetry=telemetry,
    )
    manager = JobManager(service, job_config or JobConfig.from_environment(), telemetry=telemetry)

    @asynccontextmanager
    async def lifespan(app):
        database_owner = await asyncio.to_thread(service.open)
        try:
            owner = manager.start()
            telemetry.lifecycle("startup", manager.worker_alive, manager.stream_count)
            try:
                yield
            finally:
                if owner:
                    await asyncio.to_thread(manager.stop)
        finally:
            if database_owner:
                await asyncio.to_thread(service.close)
            telemetry.lifecycle("shutdown", manager.worker_alive, manager.stream_count)

    app = FastAPI(title="Browsing AI — local backend", version="0.12.0", debug=False, lifespan=lifespan)
    app.state.task_service = service
    app.state.job_manager = manager
    app.state.telemetry = telemetry
    app.add_middleware(LocalRequestBoundary)
    app.add_middleware(ObservabilityMiddleware, telemetry=telemetry)
    app.include_router(router)
    app.include_router(job_router)

    @app.exception_handler(JobError)
    def job_error(request: Request, error: JobError):
        return error_response(error.code)

    @app.exception_handler(ServiceError)
    def service_error(request: Request, error: ServiceError):
        return error_response(error.code, error.task_id)

    @app.exception_handler(MemoryDatabaseError)
    def storage_error(request: Request, error: MemoryDatabaseError):
        return error_response("storage_unavailable")

    @app.exception_handler(RequestValidationError)
    def validation_error(request: Request, error: RequestValidationError):
        # Default FastAPI validation details can echo sensitive request values.
        return error_response("invalid_request")

    @app.exception_handler(HTTPException)
    def http_error(request: Request, error: HTTPException):
        # Do not echo unknown paths, method details or arbitrary exception strings.
        code = {404: "not_found", 405: "method_not_allowed"}.get(
            error.status_code, "invalid_request"
        )
        return error_response(code, status_code=error.status_code)

    @app.exception_handler(Exception)
    def unexpected_error(request: Request, error: Exception):
        return error_response("internal_error")

    return app


app = create_app()
