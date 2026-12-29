"""Synchronous orchestration; HTTP and SQL stay in their respective layers."""

from browser.runtime import browser_launch_options

import json
import os
import threading
from contextlib import ExitStack
from types import SimpleNamespace
from typing import Callable

from playwright.sync_api import Error as PlaywrightError, Route, sync_playwright

from agent import AgentController
from agent.controller import DEFAULT_ALLOWED_URL
from agent.progress import ProgressNotice, ProgressObserver, notify
from browser import BrowserEngine
from llm import LLMClient, LLMConfigurationError, LLMResponse
from memory import MemoryDatabaseError, Repository
from memory.provider import RepositoryProvider
from tools import ToolDispatcher

from .schemas import (
    ActionPage, ActionResponse, HealthResponse, TaskPage, TaskResponse, TokenUsage,
)


# Shared across all app/service instances in this Python process, not just one route.
EXECUTION_LOCK = threading.Lock()
MODEL = "openai/gpt-oss-20b"
SAFE_GOALS = {f"{verb} [REDACTED]" for verb in
              ("Search", "Fill", "Click", "Navigate", "Read", "Open", "Visit")}


class ServiceError(Exception):
    """Only a fixed error code and optional persisted ID cross the HTTP boundary."""

    def __init__(self, code: str, task_id: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.task_id = task_id


class OfflineModel:
    """Scripted model responses; real browser state must still verify completion."""

    def __init__(self, query: str) -> None:
        self.steps = iter([
            ("fill", {"selector": "#search-input", "text": query}),
            ("click", {"selector": "#search-button"}),
        ])
        self.calls = 0

    def chat(self, *, messages, tools) -> LLMResponse:
        self.calls += 1
        step = next(self.steps, None)
        tool_calls = ()
        if step is not None:
            name, arguments = step
            tool_calls = (SimpleNamespace(
                id=f"offline-{self.calls}",
                function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
            ),)
        return LLMResponse(
            content=None if step else "TASK_COMPLETE", tool_calls=tool_calls,
            usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            latency_ms=0.0,
        )


def authorize_fixture_request(route: Route) -> None:
    """Defense around the unchanged controller policy: deny other page requests."""
    if route.request.url == DEFAULT_ALLOWED_URL:
        route.continue_()
    else:
        route.abort()


def public_task(row: dict) -> TaskResponse:
    """Project stored metadata, never raw state, observations or exception text."""
    data = {name: row[name] for name in TaskResponse.model_fields}
    data["goal"] = row["goal"] if row["goal"] in SAFE_GOALS else "[REDACTED goal]"
    usage = json.loads(row["token_usage"])
    data["token_usage"] = TokenUsage(**{
        name: usage.get(name, 0) for name in TokenUsage.model_fields
    })
    return TaskResponse(**data)


class TaskService:
    def __init__(
        self, database_path=None, *, model_mode: str | None = None,
        client_factory: Callable[[str], object] | None = None,
        repository_provider=None,
        telemetry=None,
    ) -> None:
        self.repository_provider = repository_provider or RepositoryProvider(database_path)
        self.database = self.repository_provider.database
        self.model_mode = model_mode if model_mode is not None else os.getenv(
            "BROWSING_AI_MODEL_MODE", "offline"
        )
        if self.model_mode not in {"offline", "live"}:
            raise ValueError("BROWSING_AI_MODEL_MODE must be offline or live")
        self.client_factory = client_factory
        self.telemetry = telemetry

    def open(self):
        return self.repository_provider.open()

    def close(self):
        self.repository_provider.close()

    def repository(self) -> Repository:
        """Operations own a short SQLite connection or a PostgreSQL pool lease."""
        return self.repository_provider.get()

    def health(self) -> HealthResponse:
        self.repository()  # Check that SQLite can be opened and initialized.
        return HealthResponse(model_mode=self.model_mode, task_active=EXECUTION_LOCK.locked())

    def _client(self, query: str):
        if self.client_factory is not None:
            return self.client_factory(query)  # Injection is Python-only, never HTTP input.
        if self.model_mode == "offline":
            return OfflineModel(query)
        # This branch is reachable only after explicit server-side live configuration.
        return LLMClient(model=MODEL)

    def execute(self, query: str, *, observer: ProgressObserver | None = None) -> TaskResponse:
        """Run the whole sync browser lifecycle directly in the route's worker."""
        if not EXECUTION_LOCK.acquire(blocking=False):
            raise ServiceError("task_busy")
        task_id = None
        result = None

        def progress(notice: ProgressNotice) -> None:
            nonlocal task_id
            if notice.task_id is not None:
                task_id = str(notice.task_id)
            notify(observer, notice)

        try:
            repository = self.repository()
            # ExitStack invokes every closer in reverse order, even if one raises.
            # Nothing browser-related is created in a dependency or another thread.
            with ExitStack() as resources:
                playwright = resources.enter_context(sync_playwright())
                browser = playwright.chromium.launch(**browser_launch_options())
                resources.callback(browser.close)
                context = resources.enter_context(browser.new_context(
                    service_workers="block", accept_downloads=False,
                ))
                context.route("**/*", authorize_fixture_request)
                page = context.new_page()
                resources.callback(page.close)
                page.goto(DEFAULT_ALLOWED_URL, timeout=10_000)
                progress(ProgressNotice(kind="browser_ready"))
                client = self._client(query)
                close_client = getattr(client, "close", None)
                if callable(close_client):
                    resources.callback(close_client)
                options = {"memory_repository": repository}
                if observer is not None:
                    options["observer"] = progress
                controller = AgentController(
                    client, ToolDispatcher(BrowserEngine(page)), **options,
                )  # Keep every existing permission, budget and completion-check default.
                state = controller.run(f"Search for {query}")
                task_id = state.task_id
            progress(ProgressNotice(kind="resources_closed", task_id=task_id))
            if state.task_status != "completed":
                raise ServiceError("task_failed", task_id)
            result = self.get_task(task_id)
            return result
        except ServiceError:
            raise
        except MemoryDatabaseError:
            raise ServiceError("storage_unavailable", task_id) from None
        except LLMConfigurationError:
            raise ServiceError("model_not_configured", task_id) from None
        except PlaywrightError:
            raise ServiceError("browser_failed", task_id) from None
        except Exception:
            raise ServiceError("internal_error", task_id) from None
        finally:
            if self.telemetry is not None and task_id is not None:
                try:
                    recorded = result or self.get_task(task_id)
                    self.telemetry.model_usage(mode=self.model_mode, calls=recorded.api_calls,
                                               tokens=recorded.token_usage.total_tokens, task=task_id)
                except Exception:
                    pass
            EXECUTION_LOCK.release()

    def list_tasks(self, limit: int, offset: int) -> TaskPage:
        rows = self.repository().list_tasks(limit=limit + 1, offset=offset)
        return TaskPage(
            items=[public_task(row) for row in rows[:limit]], limit=limit, offset=offset,
            next_offset=offset + limit if len(rows) > limit else None,
        )

    def get_task(self, task_id: str) -> TaskResponse:
        row = self.repository().get_task(task_id)
        if row is None:
            raise ServiceError("task_not_found")
        return public_task(row)

    def get_actions(self, task_id: str, limit: int, offset: int) -> ActionPage:
        repository = self.repository()
        if repository.get_task(task_id) is None:
            raise ServiceError("task_not_found")
        rows = repository.get_actions(task_id, limit=limit + 1, offset=offset)
        return ActionPage(
            items=[ActionResponse(**{name: row[name] for name in ActionResponse.model_fields})
                   for row in rows[:limit]],
            limit=limit, offset=offset,
            next_offset=offset + limit if len(rows) > limit else None,
        )
