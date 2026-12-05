"""Cross-project isolation: a project-B token never sees project-A items.

Covers the list/read routes audited for project scoping (addendum §5.4, J7).
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_app
from apps.api.settings import Settings

ADMIN = "admin-token"
RESEARCHER_A = "researcher-a-token"  # project p1
OUTSIDER_B = "outsider-b-token"  # project p2

TOKENS = {
    ADMIN: {"sub": "admin", "role": "admin", "projects": ["p1", "p2"]},
    RESEARCHER_A: {"sub": "a", "role": "researcher", "projects": ["p1"]},
    OUTSIDER_B: {"sub": "b", "role": "researcher", "projects": ["p2"]},
}

LIST_ROUTES = [
    "/api/v1/jobs",
    "/api/v1/datasets",
    "/api/v1/evidence",
    "/api/v1/model-cards",
    "/api/v1/projects",
]


def _h(token: str) -> dict:
    return {"authorization": f"Bearer {token}"}


@pytest.fixture
def client():
    return TestClient(create_app(Settings(database_url="sqlite://", auth_tokens=TOKENS)))


def _make_job(client, token, project):
    r = client.post("/api/v1/jobs", json={"project_id": project, "kind": "p4.cohort.build"},
                    headers={**_h(token), "Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_outsider_list_routes_never_see_project_a(client):
    job_a = _make_job(client, RESEARCHER_A, "p1")
    _make_job(client, OUTSIDER_B, "p2")

    for route in LIST_ROUTES:
        body = client.get(route, headers=_h(OUTSIDER_B)).text
        assert job_a not in body, f"project-A job leaked via {route}"


def test_jobs_list_without_project_scoped_to_own_projects(client):
    job_a = _make_job(client, RESEARCHER_A, "p1")
    job_b = _make_job(client, OUTSIDER_B, "p2")

    items = client.get("/api/v1/jobs", headers=_h(OUTSIDER_B)).json()["items"]
    ids = {j["id"] for j in items}
    assert job_b in ids
    assert job_a not in ids

    # Researcher A sees only p1.
    items_a = client.get("/api/v1/jobs", headers=_h(RESEARCHER_A)).json()["items"]
    ids_a = {j["id"] for j in items_a}
    assert job_a in ids_a
    assert job_b not in ids_a


def test_admin_sees_all_projects(client):
    job_a = _make_job(client, RESEARCHER_A, "p1")
    job_b = _make_job(client, OUTSIDER_B, "p2")
    ids = {j["id"] for j in client.get("/api/v1/jobs", headers=_h(ADMIN)).json()["items"]}
    assert {job_a, job_b} <= ids


def test_outsider_cannot_filter_into_project_a(client):
    r = client.get("/api/v1/jobs?project_id=p1", headers=_h(OUTSIDER_B))
    assert r.status_code == 404


def test_outsider_job_detail_is_404(client):
    job_a = _make_job(client, RESEARCHER_A, "p1")
    assert client.get(f"/api/v1/jobs/{job_a}", headers=_h(OUTSIDER_B)).status_code == 404