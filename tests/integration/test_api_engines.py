"""Integration tests for engine endpoints: 501 envelope, evidence, audit trail.

P5/P6 engines do not exist, so their read endpoints and job handlers return the
structured ``engine_not_available`` body. The evidence endpoints run over a small
seeded graph. Every write appends an audit record (admin-only read).
"""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_app
from apps.api.settings import Settings

ADMIN = "admin-token"
TOKENS = {ADMIN: {"sub": "admin", "role": "admin", "projects": ["p1"]}}


def _h() -> dict:
    return {"authorization": f"Bearer {ADMIN}"}


@pytest.fixture
def client(tmp_path):
    # Seed a tiny evidence graph in a file-backed sqlite DB so the EvidenceGraph
    # store (separate engine) sees the same rows.
    db = tmp_path / "evidence.db"
    url = f"sqlite:///{db.as_posix()}"
    from evidencegraph.schema import Edge, EdgeType, Entity, EntityType, Provenance
    from evidencegraph.store import EvidenceGraph

    graph = EvidenceGraph(url)
    a = Entity(id="HGNC:11998", type=EntityType.GENE, name="TP53")
    b = Entity(id="MONDO:0004992", type=EntityType.DISEASE, name="carcinoma")
    prov = Provenance(
        source_id="PMID:1",
        source_type="publication",
        source_url="http://example.org",
        evidence_type="literature",
        created_at="2026-01-01T00:00:00Z",
    )
    graph.upsert_entity(a)
    graph.upsert_entity(b)
    graph.add_edge(
        Edge(source_id=a.id, type=EdgeType.ASSOCIATED_WITH, target_id=b.id, provenance=prov)
    )

    settings = Settings(database_url=url, auth_tokens=TOKENS)
    return TestClient(create_app(settings))


def _poll(client, job_id, terminal=("succeeded", "failed", "cancelled"), timeout=5.0):
    deadline = time.time() + timeout
    job = None
    while time.time() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}", headers=_h()).json()
        if job["state"] in terminal:
            return job
        time.sleep(0.02)
    return job


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/pgx/alleles",
        "/api/v1/pgx/phenotypes",
        "/api/v1/pgx/adverse-events",
        "/api/v1/pgx/drug-evidence/RXNORM:1",
        "/api/v1/hcc/validation/v1",
        "/api/v1/hcc/models/m1",
        "/api/v1/scrna/cell-types",
        "/api/v1/targets/T1",
    ],
)
def test_engine_not_available_envelope(client, path):
    r = client.get(path, headers=_h())
    assert r.status_code == 501, r.text
    err = r.json()["error"]
    assert err["code"] == "engine_not_available"
    assert "message" in err and "details" in err
    assert r.headers.get("X-Research-Use-Only") == "true"


def test_p5_job_handler_engine_not_available(client):
    r = client.post("/api/v1/pgx/jobs", json={"project_id": "p1"},
                    headers={**_h(), "Idempotency-Key": "pgx-1"})
    assert r.status_code == 201
    final = _poll(client, r.json()["id"])
    assert final["state"] == "failed"
    err = client.get(f"/api/v1/jobs/{final['id']}/error", headers=_h()).json()["error"]
    assert err["code"] == "engine_not_available"
    assert err["job_id"] == final["id"]
    assert final["error"]["job_id"] == final["id"]


def test_pgx_job_lookup(client):
    # Addendum §1.1 GET /pgx/jobs/{id} reuses the generic job with ownership.
    created = client.post("/api/v1/pgx/jobs", json={"project_id": "p1"},
                          headers={**_h(), "Idempotency-Key": "pgx-get-1"}).json()
    r = client.get(f"/api/v1/pgx/jobs/{created['id']}", headers=_h())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == created["id"]
    assert body["kind"] == created["kind"]
    assert r.headers.get("X-Research-Use-Only") == "true"


def test_evidence_list_and_get(client):
    r = client.get("/api/v1/evidence", headers=_h()).json()
    assert r["items"], "seeded graph should list entities"
    assert r["next_cursor"] is None
    node_id = r["items"][0]["id"]
    detail = client.get(f"/api/v1/evidence/{node_id}", headers=_h()).json()
    assert detail["node"]["id"] == node_id


def test_evidence_namespace_filter(client):
    r = client.get("/api/v1/evidence?namespace=HGNC", headers=_h()).json()
    assert all(n["id"].upper().startswith("HGNC:") for n in r["items"])
    assert r["items"]


def test_audit_trail_written(client):
    # A job submit is a write -> must append an audit record.
    client.post("/api/v1/jobs", json={"project_id": "p1", "kind": "p4.rank.run"},
                headers={**_h(), "Idempotency-Key": "audit-1"})
    r = client.get("/api/v1/audits", headers=_h()).json()
    actions = [a["action"] for a in r["items"]]
    assert "submit" in actions
    assert all(a["actor"] == "admin" for a in r["items"])