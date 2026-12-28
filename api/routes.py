"""Thin synchronous HTTP routes; no browser lifecycle or SQL lives here."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from .schemas import ActionPage, ErrorResponse, HealthResponse, TaskPage, TaskRequest, TaskResponse
from .service import TaskService


router = APIRouter(responses={
    code: {"model": ErrorResponse} for code in (400, 403, 404, 409, 413, 415, 422, 500, 502, 503)
})


def get_service(request: Request) -> TaskService:
    """Only return an orchestrator; never allocate thread-affine resources here."""
    return request.app.state.task_service


Service = Annotated[TaskService, Depends(get_service)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100_000)]


@router.get("/health", response_model=HealthResponse)
def health(service: Service) -> HealthResponse:
    return service.health()


@router.post("/tasks", response_model=TaskResponse, status_code=201)
def create_task(payload: TaskRequest, response: Response, service: Service) -> TaskResponse:
    result = service.execute(payload.query)
    response.headers["Location"] = f"/tasks/{result.task_id}"
    return result


@router.get("/tasks", response_model=TaskPage)
def list_tasks(service: Service, limit: Limit = 20, offset: Offset = 0) -> TaskPage:
    return service.list_tasks(limit, offset)


@router.get("/tasks/{task_id}", response_model=TaskResponse)
def get_task(task_id: UUID, service: Service) -> TaskResponse:
    return service.get_task(str(task_id))


@router.get("/tasks/{task_id}/actions", response_model=ActionPage)
def get_actions(
    task_id: UUID, service: Service, limit: Limit = 20, offset: Offset = 0,
) -> ActionPage:
    return service.get_actions(str(task_id), limit, offset)
