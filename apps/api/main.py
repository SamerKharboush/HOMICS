"""FastAPI application factory (SPEC §8.1, addendum §8.5, §5.4).

``create_app(settings)`` wires the store, executor and handler registry, installs
the single structured-error handler, mounts every v1 router, and adds the
``X-Research-Use-Only: true`` response header on model/target outputs.
"""
from __future__ import annotations

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from apps.api import errors
from apps.api.auth import authenticate  # noqa: F401 - registers dependency
from apps.api.db import JobStore, make_engine
from apps.api.deps import AppState
from apps.api.routers import jobs as jobs_router
from apps.api.routers import p4, p5, p6, shared
from apps.api.settings import Settings
from apps.workers.executors import build_executor
from apps.workers.registry import build_default_registry

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    app = FastAPI(title="HepatoOmics Intelligence API", version="1.0")
    app.state.settings = settings

    store = JobStore(make_engine(settings.database_url))
    registry = build_default_registry()
    executor = build_executor(settings, store, registry)
    app.state.appstate = AppState(
        settings=settings, store=store, executor=executor, registry=registry
    )

    errors.install(app)
    # CORS: ALLOWED_ORIGINS env (comma-separated) or "*" for local dev.
    allow_origins = settings.allowed_origins or ["*"]
    app.add_middleware(CORSMiddleware, allow_origins=allow_origins,
                       allow_methods=["*"], allow_headers=["*"])

    # Research-use header on every model/target output response.
    @app.middleware("http")
    async def research_header(request: Request, call_next):
        response: Response = await call_next(request)
        if request.url.path.startswith(API_PREFIX):
            response.headers["X-Research-Use-Only"] = "true"
        return response

    # Health (no auth).
    app.include_router(shared.health_router)
    # Shared + engine routers.
    app.include_router(shared.router)
    app.include_router(jobs_router.router)
    app.include_router(p4.router)
    app.include_router(p5.router)
    app.include_router(p6.router)
    return app


app = create_app()