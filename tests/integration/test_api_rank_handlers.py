"""Integration tests for the real P4 rank/validate job handlers.

Artifacts are built from tiny synthetic DataFrames under ``tmp_path`` (never the
real ``outputs/``). ``rk.load_networks`` and external evidence are disabled the
way ``tests/test_rank.py`` does, and tier-config outputs point at ``tmp_path``.
"""
from __future__ import annotations

import time

import pandas as pd
import pytest
import yaml
from fastapi.testclient import TestClient

from apps.api.main import create_app
from apps.api.settings import Settings

ADMIN = "admin-token"
TOKENS = {ADMIN: {"sub": "admin", "role": "admin", "projects": ["p1"]}}


def _h() -> dict:
    return {"authorization": f"Bearer {ADMIN}"}


def _de() -> pd.DataFrame:
    return pd.DataFrame([
        {"cell_type": "myeloid", "contrast": "malignant_vs_myeloid", "gene": g,
         "log2FC": 2.0, "lfcSE": 0.1, "CI low": 1.8, "CI high": 2.2,
         "pvalue": 0.0001, "padj": 0.001, "n_patients": 4,
         "design": "~ patient_id + condition", "replicate_in": "", "run_id": "test-de"}
        for g in ["A", "B", "C"]
    ])


def _pb() -> pd.DataFrame:
    rows = []
    for i in range(4):
        patient = f"P{i + 1}"
        for cell_type in ("malignant", "myeloid"):
            counts = {"A": 100 if cell_type == "malignant" else 5,
                      "B": 100 if i % 2 == 0 else 5, "C": 5}
            for gene, count in counts.items():
                rows.append({"patient_id": patient, "sample_id": f"{patient}_{cell_type}",
                             "cell_type": cell_type, "gene": gene, "n_cells": 30,
                             "total_counts": count})
    return pd.DataFrame(rows)


def _pathway() -> pd.DataFrame:
    return pd.DataFrame([
        {"cell_type": "myeloid", "contrast": "malignant_vs_myeloid",
         "source_type": "progeny", "source": "Path", "score": 3.0, "pvalue": 0.001,
         "padj": 0.01, "resource_version": "inline", "run_id": "test-pw"}
    ])


def _cohort() -> pd.DataFrame:
    return pd.DataFrame([
        {"patient_id": f"P{i + 1}", "sample_id": f"P{i + 1}_malignant",
         "diagnosis": "HCC"} for i in range(4)
    ])


def _write_inputs(tmp_path) -> dict:
    de_path = tmp_path / "de.csv"
    pb_path = tmp_path / "pb.parquet"
    pw_path = tmp_path / "pw.csv"
    cohort_path = tmp_path / "cohort.csv"
    _de().to_csv(de_path, index=False)
    _pb().to_parquet(pb_path, index=False)
    _pathway().to_csv(pw_path, index=False)
    _cohort().to_csv(cohort_path, index=False)
    return {"de": str(de_path), "pb": str(pb_path), "pw": str(pw_path),
            "cohort": str(cohort_path)}


def _write_tiers_config(tmp_path) -> str:
    from targetops.ranking import rank as rk

    cfg = rk.load_tier_config()
    cfg["top_per_cell_type"] = 3
    cfg["liana"] = {"enabled": False}
    cfg["open_targets"] = {"enabled": False}
    cfg["normal_tissue"] = {"enabled": False}
    cfg["literature"] = {"enabled": False}
    cfg["candidates_output"] = str(tmp_path / "target_candidates.csv")
    cfg["graph_output"] = str(tmp_path / "evidence_graph.json")
    cfg["validation_output"] = str(tmp_path / "validation_results.csv")
    path = tmp_path / "tiers.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return str(path)


@pytest.fixture
def client(monkeypatch):
    # No network / resource files: inline networks, as tests/test_rank.py does.
    monkeypatch.setattr(
        "targetops.ranking.rank.load_networks",
        lambda cfg: {"progeny": pd.DataFrame(
            {"source": ["Path"], "target": ["A"], "weight": [1.0]})},
    )
    settings = Settings(database_url="sqlite://", auth_tokens=TOKENS)
    return TestClient(create_app(settings))


def _poll(client, job_id, terminal=("succeeded", "failed", "cancelled"), timeout=10.0):
    deadline = time.time() + timeout
    job = None
    while time.time() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}", headers=_h()).json()
        if job["state"] in terminal:
            return job
        time.sleep(0.02)
    return job


def test_rank_handler_succeeds(client, tmp_path):
    inputs = _write_inputs(tmp_path)
    config = _write_tiers_config(tmp_path)
    r = client.post(
        "/api/v1/jobs",
        json={"project_id": "p1", "kind": "p4.rank.run",
              "params": {"config": config, **inputs}},
        headers={**_h(), "Idempotency-Key": "rank-ok"},
    )
    assert r.status_code == 201, r.text
    job = _poll(client, r.json()["id"])
    assert job["state"] == "succeeded", job
    assert (tmp_path / "target_candidates.csv").exists()
    assert (tmp_path / "evidence_graph.json").exists()
    cp = job["checkpoint"]
    assert cp["stage"] == "rank"
    assert cp["candidates"] == 3
    assert cp["output"] == str(tmp_path / "target_candidates.csv")
    # Item 4: the API-run job logs to MLflow and records the run id.
    assert cp["mlflow_run_id"]
    assert (tmp_path / "mlruns").exists()


def test_rank_handler_missing_artifact(client, tmp_path):
    inputs = _write_inputs(tmp_path)
    config = _write_tiers_config(tmp_path)
    inputs["de"] = str(tmp_path / "does_not_exist.csv")
    r = client.post(
        "/api/v1/jobs",
        json={"project_id": "p1", "kind": "p4.rank.run",
              "params": {"config": config, **inputs}},
        headers={**_h(), "Idempotency-Key": "rank-missing"},
    )
    job = _poll(client, r.json()["id"])
    assert job["state"] == "failed"
    err = client.get(f"/api/v1/jobs/{job['id']}/error", headers=_h()).json()["error"]
    assert err["code"] == "missing_input_artifact"
    assert err["job_id"] == job["id"]
    assert job["error"]["job_id"] == job["id"]
    assert inputs["de"] in err["details"]["missing"]
    assert not (tmp_path / "target_candidates.csv").exists()


def _seed_candidates(tmp_path) -> str:
    """Produce a real candidates CSV via rank_candidates, written under tmp_path."""
    from targetops.ranking import rank as rk

    inputs = _write_inputs(tmp_path)
    config = _write_tiers_config(tmp_path)
    cfg = rk.load_tier_config(config)
    networks = {"progeny": pd.DataFrame(
        {"source": ["Path"], "target": ["A"], "weight": [1.0]})}
    cand, graph = rk.rank_candidates(
        pd.read_csv(inputs["de"]), pd.read_parquet(inputs["pb"]),
        pd.read_csv(inputs["pw"]), cfg, "seed", networks=networks,
        cohort=pd.read_csv(inputs["cohort"]),
    )
    out, _ = rk.write_candidates(cand, graph, cfg)
    return str(out)


def test_validate_handler_succeeds(client, tmp_path):
    candidates = _seed_candidates(tmp_path)
    config = _write_tiers_config(tmp_path)
    val_de = tmp_path / "val_de.csv"
    pd.DataFrame([
        {"gene": "A", "cell_type": "myeloid", "log2FC": 1.5, "padj": 0.01,
         "CI low": 1.0, "CI high": 2.0, "contrast": "malignant_vs_myeloid"},
        {"gene": "A", "cell_type": "lineage_matched", "log2FC": 1.2, "padj": 0.02,
         "CI low": 0.5, "CI high": 2.0, "contrast": "lineage"},
    ]).to_csv(val_de, index=False)
    discovery = tmp_path / "discovery_de.csv"
    pd.DataFrame([
        {"gene": "A", "cell_type": "myeloid", "replicate_in": ""},
    ]).to_csv(discovery, index=False)

    r = client.post(
        "/api/v1/jobs",
        json={"project_id": "p1", "kind": "p4.validate.run",
              "params": {"tiers_config": config, "candidates": candidates,
                         "validation_de": str(val_de), "discovery_de": str(discovery)}},
        headers={**_h(), "Idempotency-Key": "val-ok"},
    )
    assert r.status_code == 201, r.text
    job = _poll(client, r.json()["id"])
    assert job["state"] == "succeeded", job
    assert (tmp_path / "validation_results.csv").exists()
    cp = job["checkpoint"]
    assert cp["stage"] == "validate"
    assert cp["stats"]["tested"] >= 1
    assert cp["mlflow_run_id"]


def test_validate_handler_missing_artifact(client, tmp_path):
    config = _write_tiers_config(tmp_path)
    r = client.post(
        "/api/v1/jobs",
        json={"project_id": "p1", "kind": "p4.validate.run",
              "params": {"tiers_config": config,
                         "candidates": str(tmp_path / "nope.csv"),
                         "validation_de": str(tmp_path / "nope2.csv"),
                         "discovery_de": str(tmp_path / "nope3.csv")}},
        headers={**_h(), "Idempotency-Key": "val-missing"},
    )
    job = _poll(client, r.json()["id"])
    assert job["state"] == "failed"
    err = client.get(f"/api/v1/jobs/{job['id']}/error", headers=_h()).json()["error"]
    assert err["code"] == "missing_input_artifact"
    assert err["job_id"] == job["id"]
    assert job["error"]["job_id"] == job["id"]
    assert str(tmp_path / "nope.csv") in err["details"]["missing"]


def test_resume_skips_when_checkpoint_matches(client, tmp_path, monkeypatch):
    # J6 skip branch: a resumed run whose checkpoint fingerprint matches the
    # inputs on disk and whose outputs still exist must NOT recompute.
    from targetops.ranking import rank as rk

    inputs = _write_inputs(tmp_path)
    config = _write_tiers_config(tmp_path)
    params = {"config": config, **inputs}
    r = client.post("/api/v1/jobs",
                    json={"project_id": "p1", "kind": "p4.rank.run", "params": params},
                    headers={**_h(), "Idempotency-Key": "j6-skip-1"})
    first = _poll(client, r.json()["id"])
    assert first["state"] == "succeeded", first

    # Any recompute raises -> the job would fail; success proves the skip.
    monkeypatch.setattr(rk, "rank_candidates",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("recomputed")))

    state = client.app.state.appstate
    resumed = state.store.create_job("p1", "p4.rank.run", params,
                                     resumed_from=first["id"], checkpoint=first["checkpoint"])
    state.executor.submit(resumed["id"])
    job = _poll(client, resumed["id"])
    assert job["state"] == "succeeded", job
    assert job["resumed_from"] == first["id"]


def test_resume_recomputes_when_fingerprint_differs(client, tmp_path, monkeypatch):
    # J6 recompute branch: a checkpoint whose input fingerprint does not match
    # the inputs on disk must recompute (rank_candidates called exactly once).
    from targetops.ranking import rank as rk

    inputs = _write_inputs(tmp_path)
    config = _write_tiers_config(tmp_path)
    params = {"config": config, **inputs}
    r = client.post("/api/v1/jobs",
                    json={"project_id": "p1", "kind": "p4.rank.run", "params": params},
                    headers={**_h(), "Idempotency-Key": "j6-recompute-1"})
    first = _poll(client, r.json()["id"])
    assert first["state"] == "succeeded", first

    calls = {"n": 0}
    real = rk.rank_candidates

    def _counting(*a, **k):
        calls["n"] += 1
        return real(*a, **k)

    monkeypatch.setattr(rk, "rank_candidates", _counting)

    stale = dict(first["checkpoint"])
    stale["input_fingerprint"] = "stale-fingerprint"
    state = client.app.state.appstate
    resumed = state.store.create_job("p1", "p4.rank.run", params,
                                     resumed_from=first["id"], checkpoint=stale)
    state.executor.submit(resumed["id"])
    job = _poll(client, resumed["id"])
    assert job["state"] == "succeeded", job
    assert calls["n"] == 1