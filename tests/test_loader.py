"""Tests for the memory-limited real-data loader helpers (no real data needed)."""
from __future__ import annotations

import anndata as ad
import numpy as np
import pandas as pd
from omicsops.ingestion import load_gse151530 as ld
from omicsops.integration import scvi as sv
from omicsops.qc import scanpy_qc as sq


def _adata() -> ad.AnnData:
    x = np.arange(12, dtype=np.float32).reshape(4, 3)
    obs = pd.DataFrame(
        {"sample_id": ["S1", "S1", "S2", "S2"], "patient_id": ["P1"] * 4},
        index=["c0", "c1", "c2", "c3"],
    )
    a = ad.AnnData(X=x, obs=obs, var=pd.DataFrame(index=["G1", "G2", "G3"]))
    a.layers["counts"] = a.X
    return a


def test_subsample_cap_stratified_and_deterministic():
    out, log = ld.subsample_stratified(_adata(), max_cells=2, seed=0)
    assert out.n_obs == 2
    assert set(out.obs["sample_id"]) == {"S1", "S2"}
    assert log["seed"] == 0
    assert np.isclose(log["subsample_fraction"], 0.5)
    out2, _ = ld.subsample_stratified(_adata(), max_cells=2, seed=0)
    assert list(out.obs_names) == list(out2.obs_names)
    # no duplicated counts layer
    assert out.layers["counts"] is out.X


def test_memory_config_records_seed_and_fraction():
    qc = sq.load_qc_config()["subsample"]
    train = sv.load_scvi_config()["train"]
    assert qc["seed"] == 0
    assert qc["max_cells"] == 30000
    assert qc["fraction"] == train["subsample_fraction"]
    assert sv.load_scvi_config()["n_hvg"] == 3000
    assert sv.load_scvi_config()["model"]["batch_size"] <= 256
    assert sv.load_scvi_config()["model"]["max_epochs"] <= 100