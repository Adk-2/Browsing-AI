"""Offline-only web application entry point; existing API entry point stays intact."""

import os
import importlib.util
from pathlib import Path

import uvicorn
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders

from .main import create_app
from .research import WebResearchService, load_public_policy, router
from .observability import configure_logs
from research.internet import InternetResearchService


DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
       "connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'self'; "
       "frame-ancestors 'none'; object-src 'none'")


class WebSecurityHeaders:
    """Pure ASGI header projection: leave SSE/disconnect cancellation untouched."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = CSP
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, with_headers)


def create_web_app(database_path=None, *, public_policy=None):
    # Ignore BROWSING_AI_MODEL_MODE and never accept a client factory in the web app.
    app = create_app(database_path, model_mode="offline")
    app.title = "WebWeaver — local research workspace"
    app.state.web_research = WebResearchService(public_policy, telemetry=app.state.telemetry)
    app.state.internet_research = InternetResearchService()
    app.include_router(router)

    @app.get("/diagnostics/metrics", include_in_schema=False)
    def metrics():
        return app.state.telemetry.snapshot()

    @app.get("/diagnostics/ready", include_in_schema=False)
    def ready():
        checks = {"worker": app.state.job_manager.worker_alive, "frontend": (DIST / "index.html").is_file(),
                  "research": importlib.util.find_spec("langgraph") is not None,
                  "offline": app.state.task_service.model_mode == "offline"}
        try:
            app.state.task_service.health()
            checks["storage"] = True
        except Exception:
            checks["storage"] = False
        ok = all(checks.values())
        return JSONResponse({"ready": ok, "checks": checks}, status_code=200 if ok else 503)

    app.add_middleware(WebSecurityHeaders)

    # Only root and built assets; no wildcard SPA fallback can swallow API 404s.
    app.mount("/assets", StaticFiles(directory=DIST / "assets", check_dir=False), name="web-assets")

    @app.get("/", include_in_schema=False)
    def index():
        if not (DIST / "index.html").is_file():
            from .main import error_response
            return error_response("frontend_unavailable")
        return FileResponse(DIST / "index.html", media_type="text/html")

    return app


def main():
    if os.getenv("WEBWEAVER_LOGS") == "1":
        configure_logs()
    policy = load_public_policy(os.getenv("WEBWEAVER_SOURCE_GRANTS"))
    uvicorn.run(create_web_app(public_policy=policy), host="127.0.0.1", port=8000,
                workers=1, proxy_headers=False, access_log=False, timeout_graceful_shutdown=5)


if __name__ == "__main__":
    main()
