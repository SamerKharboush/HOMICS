"""Tests for ticket 05 — Scanpy QC: metrics, thresholds, scrublet, report."""
from __future__ import annotations

import anndata as ad
import numpy as np
import pandas as pd
import pytest
from omicsops.qc import scanpy_qc as sq


def _make_adata(n_cells: int = 60, n_genes: int = 20, seed: int = 0) -> ad.AnnData:
    rng = np.random.default_rng(seed)
    counts = rng.poisson(2, size=(n_cells, n_genes)).astype(np.float32)
    # spike some high-mito cells
    counts[:5, :2] += 50
    samples = np.array([f"S{i % 3}" for i in range(n_cells)])
    patients = np.array([f"P{i % 2}" for i in range(n_cells)])
    adata = ad.AnnData(
        X=counts.copy(),
        obs=pd.DataFrame({"sample_id": samples, "patient_id": patients},
                         index=[f"c{i}" for i in range(n_cells)]),
        var=pd.DataFrame(index=[f"G{i}" for i in range(n_genes)]),
    )
    adata.layers["counts"] = counts.copy()
    adata.var["mt"] = [i < 2 for i in range(n_genes)]
    adata.var["ribo"] = [i in (2, 3) for i in range(n_genes)]
    return adata


def test_missing_counts_layer_raises(tiny_anndata):
    with pytest.raises(ValueError, match="no 'counts' layer"):
        sq.compute_qc_metrics(tiny_anndata, "GSE151530")


def test_negative_counts_raises():
    adata = _make_adata()
    adata.layers["counts"][0, 0] = -1
    with pytest.raises(ValueError, match="negative values"):
        sq.compute_qc_metrics(adata, "GSE151530")


def test_missing_obs_column_raises():
    adata = _make_adata()
    del adata.obs["patient_id"]
    with pytest.raises(ValueError, match="missing required columns"):
        sq.compute_qc_metrics(adata, "GSE151530")


def test_metrics_populated():
    adata = _make_adata()
    out = sq.compute_qc_metrics(adata, "GSE151530")
    for col in ("n_genes", "total_counts", "pct_mt", "pct_ribo", "doublet_score", "qc_pass"):
        assert col in out.obs.columns
    assert out.obs["n_genes"].gt(0).all()
    assert out.obs["total_counts"].gt(0).all()


def test_qc_pass_flags_not_drops():
    adata = _make_adata()
    out = sq.compute_qc_metrics(adata, "GSE151530")
    # no cells dropped
    assert out.n_obs == adata.n_obs
    assert out.obs["qc_pass"].dtype == bool


def test_thresholds_from_config_change_outcome():
    adata = _make_adata()
    cfg = {
        "default": {"min_genes": 0, "max_genes": 100000, "min_counts": 0,
                    "max_counts": 100000, "max_pct_mt": 100.0, "max_pct_ribo": 100.0,
                    "max_doublet_score": 1.0},
        "datasets": {"GSE151530": {"min_genes": 10000}},  # impossible -> all fail
    }
    out = sq.compute_qc_metrics(adata, "GSE151530", cfg)
    assert not out.obs["qc_pass"].any()


def test_summaries():
    adata = _make_adata()
    out = sq.compute_qc_metrics(adata, "GSE151530")
    s = sq.summarize_by_sample(out)
    p = sq.summarize_by_patient(out)
    assert set(s["sample_id"]) == {"S0", "S1", "S2"}
    assert set(p["patient_id"]) == {"P0", "P1"}
    assert (s["n_cells"].sum() == out.n_obs)


def test_write_report(tmp_path):
    adata = _make_adata()
    cfg = sq.load_qc_config()
    out = sq.compute_qc_metrics(adata, "GSE151530", cfg)
    ss = sq.summarize_by_sample(out)
    ps = sq.summarize_by_patient(out)
    path = sq.write_qc_report(out, ss, ps, cfg, "GSE151530", tmp_path / "qc.html")
    html = path.read_text(encoding="utf-8")
    assert "data:image/png;base64," in html
    assert "Per-sample summary" in html
    assert "Per-patient summary" in html