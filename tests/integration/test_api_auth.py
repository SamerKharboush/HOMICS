"""Integration tests for the FastAPI app: health, auth, RBAC, project isolation."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_app
from apps.api.settings import Settings

ADMIN = "admin-token"
RESEARCHER = "researcher-token"
VIEWER = "viewer-token"
OUTSIDER = "outsider-token"

TOKENS = {
    ADMIN: {"sub": "admin", "role": "admin", "projects": ["p1", "p2"]},
    RESEARCHER: {"sub": "res", "role": "researcher", "projects": ["p1"]},
    VIEWER: {"sub": "view", "role": "viewer", "projects": ["p1"]},
    OUTSIDER: {"sub": "out", "role": "researcher", "projects": ["p2"]},
}


@pytest.fixture
def client():
    settings = Settings(database_url="sqlite://", auth_tokens=TOKENS)
    return TestClient(create_app(settings))


def _h(token: str) -> dict:
    return {"authorization": f"Bearer {token}"}


def test_live_and_ready(client):
    assert client.get("/health/live").json() == {"status": "live"}
    r = client.get("/health/ready")
    assert r.status_code == 200 and r.json()["status"] == "ready"


def test_missing_token_is_401(client):
    r = client.get("/api/v1/projects")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_invalid_token_is_401(client):
    r = client.get("/api/v1/projects", headers=_h("nope"))
    assert r.status_code == 401


def test_viewer_post_forbidden(client):
    r = client.post("/api/v1/jobs", json={"project_id": "p1", "kind": "p4.rank.run"},
                    headers=_h(VIEWER))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "forbidden"


def test_researcher_can_create_job_in_own_project(client):
    r = client.post("/api/v1/jobs", json={"project_id": "p1", "kind": "p4.rank.run"},
                    headers={**_h(RESEARCHER), "Idempotency-Key": "r1"})
    assert r.status_code == 201


def test_cross_project_job_is_404(client):
    # Researcher (p1) submits a job in p1, outsider (p2) must get 404 (J7).
    created = client.post("/api/v1/jobs", json={"project_id": "p1", "kind": "p4.rank.run"},
                          headers={**_h(RESEARCHER), "Idempotency-Key": "r2"}).json()
    r = client.get(f"/api/v1/jobs/{created['id']}", headers=_h(OUTSIDER))
    assert r.status_code == 404


def test_cross_project_create_is_404(client):
    r = client.post("/api/v1/jobs", json={"project_id": "p2", "kind": "p4.rank.run"},
                    headers=_h(RESEARCHER))
    assert r.status_code == 404


def test_research_header_on_model_output(client):
    r = client.get("/api/v1/model-cards", headers=_h(VIEWER))
    assert r.headers.get("X-Research-Use-Only") == "true"


def test_audits_admin_only(client):
    assert client.get("/api/v1/audits", headers=_h(RESEARCHER)).status_code == 403
    assert client.get("/api/v1/audits", headers=_h(ADMIN)).status_code == 200


def test_validation_error_envelope(client):
    # Missing body fields -> 422 in the structured envelope.
    r = client.post("/api/v1/jobs", json={}, headers=_h(RESEARCHER))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


def test_cors_allows_configured_origin():
    # ALLOWED_ORIGINS -> Settings.allowed_origins -> CORS middleware.
    settings = Settings(
        database_url="sqlite://", auth_tokens=TOKENS,
        allowed_origins=["http://localhost:3000"],
    )
    client = TestClient(create_app(settings))
    r = client.get("/health/live", headers={"origin": "http://localhost:3000"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_cors_fails_closed_when_unset():
    # ALLOWED_ORIGINS unset -> no CORS middleware -> no cross-origin access.
    settings = Settings(database_url="sqlite://", auth_tokens=TOKENS)
    client = TestClient(create_app(settings))
    r = client.get("/health/live", headers={"origin": "http://anything.example"})
    assert r.headers.get("access-control-allow-origin") is None


def test_cors_wildcard_only_when_literal_star():
    settings = Settings(
        database_url="sqlite://", auth_tokens=TOKENS, allowed_origins=["*"]
    )
    client = TestClient(create_app(settings))
    r = client.get("/health/live", headers={"origin": "http://anything.example"})
    assert r.headers.get("access-control-allow-origin") == "*"


def test_production_refuses_without_auth_tokens():
    settings = Settings(
        hepato_env="production",
        database_url="postgresql://u:p@localhost/db",
        auth_tokens={},
        allowed_origins=["http://localhost:3000"],
    )
    with pytest.raises(RuntimeError, match="AUTH_TOKENS"):
        create_app(settings)


def test_production_refuses_wildcard_cors():
    settings = Settings(
        hepato_env="production",
        database_url="postgresql://u:p@localhost/db",
        auth_tokens=TOKENS,
        allowed_origins=["*"],
    )
    with pytest.raises(RuntimeError, match="ALLOWED_ORIGINS"):
        create_app(settings)


def test_production_refuses_sqlite_database():
    settings = Settings(
        hepato_env="production",
        database_url="sqlite://",
        auth_tokens=TOKENS,
        allowed_origins=["http://localhost:3000"],
    )
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        create_app(settings)