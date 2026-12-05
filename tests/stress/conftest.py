"""Stress-test fixtures: in-process TestClient over a FILE SQLite DB.

A custom registry carries controllable handlers (``stress.slow`` blocks on an
event; ``stress.instant`` returns immediately) so the cancel/resume races have a
real ``running`` window without spawning subprocesses. The synchronous executor
runs each handler on its own daemon thread, matching production threading.
"""
from __future__ import annotations

import threading
from pathlib import Path

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient

from apps.api import errors
from apps.api.db import JobStore, make_engine
from apps.api.deps import AppState
from apps.api.main import API_PREFIX
from apps.api.routers import jobs as jobs_router
from apps.api.routers import p4, p5, p6, shared
from apps.api.settings import Settings
from apps.workers.context import JobContext
from apps.workers.executors import SynchronousExecutor
from apps.workers.registry import HandlerRegistry, build_default_registry

ADMIN = "admin-token"
RESEARCHER = "researcher-token"
VIEWER = "viewer-token"
OUTSIDER = "outsider-token"  # project p2 only

TOKENS = {
    ADMIN: {"sub": "admin", "role": "admin", "projects": ["p1", "p2"]},
    RESEARCHER: {"sub": "res", "role": "researcher", "projects": ["p1"]},
    VIEWER: {"sub": "view", "role": "viewer", "projects": ["p1"]},
    OUTSIDER: {"sub": "out", "role": "researcher", "projects": ["p2"]},
}


class Stress:
    def __init__(self, client: TestClient, tmp: Path):
        self.client = client
        self.tmp = tmp
        self.slow_started = threading.Event()
        self.slow_release = threading.Event()

    def h(self, token: str) -> dict:
        return {"authorization": f"Bearer {token}"}


def _build_app(tmp: Path, stress: Stress) -> FastAPI:
    settings = Settings(
        database_url="sqlite:///" + (tmp / "stress.db").as_posix(),
        auth_tokens=TOKENS,
    )
    store = JobStore(make_engine(settings.database_url))
    registry: HandlerRegistry = build_default_registry()

    def slow(ctx: JobContext) -> None:
        stress.slow_started.set()
        ctx.report_progress(50, "running")
        # Block until the test releases (or cancel flips state).
        stress.slow_release.wait(timeout=30)
        if ctx.is_cancel_requested():
            return
        ctx.report_progress(100, "succeeded")

    def instant(ctx: JobContext) -> None:
        ctx.report_progress(100, "succeeded")

    registry.register("stress.slow", slow)
    registry.register("stress.instant", instant)

    executor = SynchronousExecutor(store, registry)
    app = FastAPI(title="stress", version="1.0")
    app.state.settings = settings
    app.state.appstate = AppState(settings=settings, store=store,
                                  executor=executor, registry=registry)
    errors.install(app)

    @app.middleware("http")
    async def research_header(request: Request, call_next):
        response: Response = await call_next(request)
        if request.url.path.startswith(API_PREFIX):
            response.headers["X-Research-Use-Only"] = "true"
        return response

    app.include_router(shared.health_router)
    app.include_router(shared.router)
    app.include_router(jobs_router.router)
    app.include_router(p4.router)
    app.include_router(p5.router)
    app.include_router(p6.router)
    return app


@pytest.fixture
def stress(tmp_path: Path):
    holder = Stress.__new__(Stress)
    holder.slow_started = threading.Event()
    holder.slow_release = threading.Event()
    app = _build_app(tmp_path, holder)
    holder.client = TestClient(app)
    holder.tmp = tmp_path
    yield holder
    # Release any blocked handler so daemon threads exit.
    holder.slow_release.set()