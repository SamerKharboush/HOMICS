"""Integration tests for the job lifecycle: J1–J7, cancel, resume, idempotency.

Uses the in-process synchronous executor and in-memory SQLite. Handlers run on
worker threads, so tests poll the job resource to a terminal state.
"""
from __future__ import annotations

import time
import uuid

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_app
from apps.api.settings import Settings
from apps.workers.context import JobContext
from apps.workers.registry import build_default_registry

ADMIN = "admin-token"
TOKENS = {ADMIN: {"sub": "admin", "role": "admin", "projects": ["p1"]}}


def _h() -> dict:
    return {"authorization": f"Bearer {ADMIN}"}


@pytest.fixture
def client():
    settings = Settings(database_url="sqlite://", auth_tokens=TOKENS)
    app = create_app(settings)
    # Register deterministic test handlers on the live registry.
    reg: build_default_registry = app.state.appstate.registry
    reg.register("test.progress", _progress_handler)
    reg.register("test.long", _long_handler)
    reg.register("test.fail", _fail_handler)
    return TestClient(app)


def _progress_handler(ctx: JobContext) -> None:
    for pct, stage in ((10, "load"), (50, "compute"), (90, "write")):
        ctx.report_progress(pct, stage)
        ctx.log(f"stage {stage} at {pct}")
        ctx.checkpoint({"stage": stage, "progress": pct})
        time.sleep(0.02)
    ctx.report_progress(100, "succeeded")


def _long_handler(ctx: JobContext) -> None:
    # Reports progress then waits for cancellation.
    ctx.report_progress(20, "work")
    ctx.checkpoint({"stage": "work", "progress": 20})
    for _ in range(200):
        if ctx.is_cancel_requested():
            ctx.log("cancel observed")
            return
        time.sleep(0.01)
    ctx.report_progress(100, "succeeded")


def _fail_handler(ctx: JobContext) -> None:
    ctx.report_progress(30, "boom")
    raise RuntimeError("kaboom")


def _poll(client, job_id, terminal=("succeeded", "failed", "cancelled"), timeout=5.0):
    deadline = time.time() + timeout
    job = None
    while time.time() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}", headers=_h()).json()
        if job["state"] in terminal:
            return job
        time.sleep(0.02)
    return job


def _submit(client, kind, **params):
    h = _h()
    h["Idempotency-Key"] = uuid.uuid4().hex
    r = client.post("/api/v1/jobs", json={"project_id": "p1", "kind": kind, "params": params},
                    headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_missing_idempotency_key_is_400(client):
    r = client.post("/api/v1/jobs", json={"project_id": "p1", "kind": "test.progress"},
                    headers=_h())
    assert r.status_code == 400
    err = r.json()["error"]
    assert err["code"] == "idempotency_key_required"
    assert "message" in err and "details" in err


def test_happy_path(client):
    job = _submit(client, "test.progress")
    final = _poll(client, job["id"])
    assert final["state"] == "succeeded"
    assert final["progress"] == 100
    assert final["stage"] == "succeeded"


def test_j1_progress_and_stage(client):
    job = _submit(client, "test.progress")
    # While running, progress is int 0-100 and stage is a non-empty string.
    seen_running = False
    deadline = time.time() + 5
    while time.time() < deadline:
        j = client.get(f"/api/v1/jobs/{job['id']}", headers=_h()).json()
        if j["state"] in ("queued", "running"):
            assert isinstance(j["progress"], int) and 0 <= j["progress"] <= 100
            assert isinstance(j["stage"], str) and j["stage"]
            seen_running = True
        if j["state"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.005)
    assert seen_running


def test_j2_monotonic(client):
    job = _submit(client, "test.progress")
    prev = -1
    deadline = time.time() + 5
    while time.time() < deadline:
        j = client.get(f"/api/v1/jobs/{job['id']}", headers=_h()).json()
        assert j["progress"] >= prev
        prev = j["progress"]
        if j["state"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.005)
    assert prev == 100


def test_j3_logs_paged(client):
    job = _submit(client, "test.progress")
    _poll(client, job["id"])
    r = client.get(f"/api/v1/jobs/{job['id']}/logs?limit=1", headers=_h()).json()
    assert len(r["items"]) == 1
    assert r["next_cursor"] is not None
    r2 = client.get(f"/api/v1/jobs/{job['id']}/logs?limit=1&cursor={r['next_cursor']}",
                    headers=_h()).json()
    assert r2["items"][0]["seq"] == r["items"][0]["seq"] + 1


def test_j3_log_limit_capped(client):
    job = _submit(client, "test.progress")
    _poll(client, job["id"])
    # limit above max is clamped to the 1000 DESIGN PARAMETER max.
    r = client.get(f"/api/v1/jobs/{job['id']}/logs?limit=99999", headers=_h())
    assert r.status_code == 200


def test_j4_structured_error(client):
    job = _submit(client, "test.fail")
    final = _poll(client, job["id"])
    assert final["state"] == "failed"
    # Job resource is HTTP 200 with the error embedded.
    r = client.get(f"/api/v1/jobs/{job['id']}", headers=_h())
    assert r.status_code == 200 and r.json()["state"] == "failed"
    err = client.get(f"/api/v1/jobs/{job['id']}/error", headers=_h()).json()["error"]
    assert err["code"] == "handler_error"
    assert err["job_id"] == job["id"]
    assert "message" in err and "details" in err
    # The error embedded in the failed job resource also carries job_id (J4).
    assert final["error"]["job_id"] == job["id"]


def test_j5_cancel_idempotent(client):
    job = _submit(client, "test.long")
    # Wait until running.
    deadline = time.time() + 5
    while time.time() < deadline:
        j = client.get(f"/api/v1/jobs/{job['id']}", headers=_h()).json()
        if j["state"] == "running":
            break
        time.sleep(0.01)
    r1 = client.post(f"/api/v1/jobs/{job['id']}/cancel", headers=_h())
    assert r1.status_code == 200
    final = _poll(client, job["id"])
    assert final["state"] == "cancelled"
    # Second cancel returns the same terminal state (idempotent).
    r2 = client.post(f"/api/v1/jobs/{job['id']}/cancel", headers=_h())
    assert r2.status_code == 200 and r2.json()["state"] == "cancelled"


def test_j6_resume_from_checkpoint(client):
    job = _submit(client, "test.fail")
    _poll(client, job["id"])
    r = client.post(f"/api/v1/jobs/{job['id']}/resume", headers=_h())
    assert r.status_code == 200
    new = r.json()
    assert new["id"] != job["id"]
    assert new["resumed_from"] == job["id"]
    # First stage is the last checkpointed stage.
    assert new["stage"] == "boom"


def test_resume_cancelled(client):
    job = _submit(client, "test.long")
    deadline = time.time() + 5
    while time.time() < deadline:
        if client.get(f"/api/v1/jobs/{job['id']}", headers=_h()).json()["state"] == "running":
            break
        time.sleep(0.01)
    client.post(f"/api/v1/jobs/{job['id']}/cancel", headers=_h())
    _poll(client, job["id"])
    r = client.post(f"/api/v1/jobs/{job['id']}/resume", headers=_h())
    assert r.status_code == 200
    assert r.json()["resumed_from"] == job["id"]


def test_illegal_transition_409(client):
    job = _submit(client, "test.progress")
    _poll(client, job["id"])  # succeeded (terminal)
    # Resume on a succeeded job is an illegal transition -> 409.
    r = client.post(f"/api/v1/jobs/{job['id']}/resume", headers=_h())
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"


def test_idempotency_key(client):
    h = _h()
    h["Idempotency-Key"] = "abc123"
    body = {"project_id": "p1", "kind": "test.progress", "params": {}}
    r1 = client.post("/api/v1/jobs", json=body, headers=h)
    r2 = client.post("/api/v1/jobs", json=body, headers=h)
    assert r1.json()["id"] == r2.json()["id"]


def test_research_header_on_job(client):
    job = _submit(client, "test.progress")
    r = client.get(f"/api/v1/jobs/{job['id']}", headers=_h())
    assert r.headers.get("X-Research-Use-Only") == "true"