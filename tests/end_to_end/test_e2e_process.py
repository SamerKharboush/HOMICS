"""End-to-end tests over real HTTP against a live API + real Celery worker.

The ``e2e`` fixture starts ``uvicorn`` and a ``celery ... worker --pool=solo``
subprocess sharing a file SQLite DB and a filesystem broker. No in-process
TestClient is used here.
"""
from __future__ import annotations

import time

import pytest

from tests.end_to_end.helpers import (
    api,
    assert_structured_error,
    poll,
    submit,
    write_rank_inputs,
    write_tiers_config,
)

pytestmark = pytest.mark.e2e


def test_health_and_auth(e2e):
    live = api(e2e.base, "GET", "/health/live", e2e.token)
    assert live.status_code == 200 and live.json() == {"status": "live"}
    ready = api(e2e.base, "GET", "/health/ready", e2e.token)
    assert ready.status_code == 200 and ready.json()["status"] == "ready"
    # Missing / bad token -> structured 401.
    assert_structured_error(api(e2e.base, "GET", "/api/v1/projects", ""))
    bad = api(e2e.base, "GET", "/api/v1/projects", "not-a-token")
    assert bad.status_code == 401
    assert_structured_error(bad)


def test_job_lifecycle_idempotency_and_logs(e2e):
    tmp = e2e.subdir("lifecycle")
    inputs = write_rank_inputs(tmp)
    config = write_tiers_config(tmp)
    params = {"config": config, **inputs}

    r1 = submit(e2e.base, e2e.token, "p4.rank.run", params, key="life-key")
    assert r1.status_code == 201, r1.text
    job_id = r1.json()["id"]
    # Same Idempotency-Key returns the original job id.
    r2 = submit(e2e.base, e2e.token, "p4.rank.run", params, key="life-key")
    assert r2.status_code == 201 and r2.json()["id"] == job_id

    # J2: progress is monotonic across polls to a terminal state.
    prev = -1
    deadline = time.time() + 60
    while time.time() < deadline:
        j = api(e2e.base, "GET", f"/api/v1/jobs/{job_id}", e2e.token).json()
        assert j["progress"] >= prev
        prev = j["progress"]
        if j["state"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.1)
    assert j["state"] == "succeeded", j
    assert j["progress"] == 100

    # J3: logs are paged with an opaque next_cursor.
    page = api(e2e.base, "GET", f"/api/v1/jobs/{job_id}/logs?limit=1", e2e.token).json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    page2 = api(e2e.base, "GET",
                f"/api/v1/jobs/{job_id}/logs?limit=1&cursor={page['next_cursor']}",
                e2e.token).json()
    assert page2["items"][0]["seq"] == page["items"][0]["seq"] + 1


def test_cancel_running_job(e2e):
    # A many-cell-type rank job runs long enough to observe ``running`` and cancel.
    tmp = e2e.subdir("cancel")
    inputs = write_rank_inputs(tmp, nct=1000, per=30)
    config = write_tiers_config(tmp, top_per_cell_type=30)
    r = submit(e2e.base, e2e.token, "p4.rank.run", {"config": config, **inputs},
               key="cancel-key")
    assert r.status_code == 201, r.text
    job_id = r.json()["id"]

    deadline = time.time() + 60
    while time.time() < deadline:
        j = api(e2e.base, "GET", f"/api/v1/jobs/{job_id}", e2e.token).json()
        if j["state"] == "running":
            break
        time.sleep(0.05)
    assert j["state"] == "running", j

    c1 = api(e2e.base, "POST", f"/api/v1/jobs/{job_id}/cancel", e2e.token)
    assert c1.status_code == 200, c1.text
    final = poll(e2e.base, e2e.token, job_id, timeout=60)
    assert final["state"] == "cancelled", final
    # J5: a second cancel is idempotent (same terminal state).
    c2 = api(e2e.base, "POST", f"/api/v1/jobs/{job_id}/cancel", e2e.token)
    assert c2.status_code == 200 and c2.json()["state"] == "cancelled"


def test_resume_failed_job(e2e):
    # p4.cohort.build has no in-process handler -> fails; resume creates a new job.
    r = submit(e2e.base, e2e.token, "p4.cohort.build", {}, key="resume-key")
    assert r.status_code == 201, r.text
    old_id = r.json()["id"]
    old = poll(e2e.base, e2e.token, old_id, timeout=60)
    assert old["state"] == "failed", old

    rr = api(e2e.base, "POST", f"/api/v1/jobs/{old_id}/resume", e2e.token)
    assert rr.status_code == 200, rr.text
    new = rr.json()
    assert new["id"] != old_id
    assert new["resumed_from"] == old_id  # J6
    final = poll(e2e.base, e2e.token, new["id"], timeout=60)
    assert final["state"] in ("succeeded", "failed", "cancelled"), final