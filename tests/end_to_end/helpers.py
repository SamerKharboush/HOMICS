"""Helpers for the real-process end-to-end tests (subprocess API + Celery worker)."""
from __future__ import annotations

import socket
import time
import uuid
from pathlib import Path

import pandas as pd
import requests
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_OUT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1"


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def write_tiers_config(tmp: Path, **overrides) -> str:
    """A tiers config with external evidence disabled and every output under tmp."""
    from targetops.ranking import rank as rk

    cfg = rk.load_tier_config()
    cfg["liana"] = {"enabled": False}
    cfg["open_targets"] = {"enabled": False}
    cfg["normal_tissue"] = {"enabled": False}
    cfg["literature"] = {"enabled": False}
    cfg["candidates_output"] = str(tmp / "target_candidates.csv")
    cfg["graph_output"] = str(tmp / "evidence_graph.json")
    cfg["validation_output"] = str(tmp / "validation_results.csv")
    cfg.update(overrides)
    path = tmp / "tiers.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return str(path)


def write_rank_inputs(tmp: Path, nct: int = 1, per: int = 3) -> dict:
    """Write synthetic DE / pseudobulk / pathway / cohort under tmp.

    ``nct`` cell types x ``per`` genes. A large ``nct`` makes ``p4.rank.run`` run
    for several seconds (many candidates), which gives the cancel test a real
    ``running`` window without needing real data.
    """
    genes = [f"G{i}" for i in range(per)]
    de_cts = ["myeloid"] if nct == 1 else [f"ct{c}" for c in range(nct)]
    de_rows = []
    for ct in de_cts:
        for g in genes:
            de_rows.append({
                "cell_type": ct, "contrast": "malignant_vs_x", "gene": g,
                "log2FC": 2.0, "lfcSE": 0.1, "CI low": 1.8, "CI high": 2.2,
                "pvalue": 1e-4, "padj": 0.001, "n_patients": 4,
                "design": "~ patient_id + condition", "replicate_in": "", "run_id": "e2e",
            })
    pb_rows = []
    for i in range(4):
        for ct in ["malignant", *de_cts]:
            for g in genes:
                count = 100 if ct == "malignant" or i % 2 == 0 else 5
                pb_rows.append({
                    "patient_id": f"P{i}", "sample_id": f"P{i}_{ct}", "cell_type": ct,
                    "gene": g, "n_cells": 30, "total_counts": count,
                })
    pw_rows = [{
        "cell_type": de_cts[0], "contrast": "malignant_vs_x", "source_type": "progeny",
        "source": "Path", "score": 3.0, "pvalue": 0.001, "padj": 0.01,
        "resource_version": "inline", "run_id": "e2e",
    }]
    cohort_rows = [{"patient_id": f"P{i}", "sample_id": f"P{i}_malignant",
                    "diagnosis": "HCC"} for i in range(4)]

    de_path = tmp / "de.csv"
    pb_path = tmp / "pb.parquet"
    pw_path = tmp / "pw.csv"
    cohort_path = tmp / "cohort.csv"
    pd.DataFrame(de_rows).to_csv(de_path, index=False)
    pd.DataFrame(pb_rows).to_parquet(pb_path, index=False)
    pd.DataFrame(pw_rows).to_csv(pw_path, index=False)
    pd.DataFrame(cohort_rows).to_csv(cohort_path, index=False)
    return {"de": str(de_path), "pb": str(pb_path), "pw": str(pw_path),
            "cohort": str(cohort_path)}


def api(base: str, method: str, path: str, token: str, **kwargs):
    headers = {"authorization": f"Bearer {token}"}
    headers.update(kwargs.pop("headers", {}))
    return requests.request(method, base + path, headers=headers, timeout=30, **kwargs)


def submit(base: str, token: str, kind: str, params: dict, key: str | None = None,
           project: str = "p1") -> requests.Response:
    key = key or uuid.uuid4().hex
    return api(base, "POST", "/api/v1/jobs", token,
               json={"project_id": project, "kind": kind, "params": params},
               headers={"Idempotency-Key": key})


def poll(base: str, token: str, job_id: str, terminal=("succeeded", "failed", "cancelled"),
         timeout: float = 60.0, interval: float = 0.2) -> dict:
    deadline = time.time() + timeout
    job = {}
    while time.time() < deadline:
        job = api(base, "GET", f"/api/v1/jobs/{job_id}", token).json()
        if job.get("state") in terminal:
            return job
        time.sleep(interval)
    return job


def assert_structured_error(response) -> dict:
    """Assert a structured ``{"error": {...}}`` envelope and return the error body."""
    assert response.headers["content-type"].startswith("application/json"), response.text
    body = response.json()
    assert "error" in body, body
    err = body["error"]
    assert {"code", "message", "details"} <= set(err), err
    return err