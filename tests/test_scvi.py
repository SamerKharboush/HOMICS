"""Tests for ticket 06 — scVI integration + metrics (CPU, 1-2 epochs)."""
from __future__ import annotations

import anndata as ad
import numpy as np
import pandas as pd
from omicsops.integration import scvi as sv


def _make_adata(n_cells: int = 300, n_genes: int = 40, seed: int = 0) -> ad.AnnData:
    rng = np.random.default_rng(seed)
    counts = rng.poisson(3, size=(n_cells, n_genes)).astype(np.float32)
    batch = np.array(["GSE151530" if i < 150 else "GSE189903" for i in range(n_cells)])
    ctype = np.array(["T" if i % 3 == 0 else ("Myeloid" if i % 3 == 1 else "B")
                      for i in range(n_cells)])
    adata = ad.AnnData(
        X=counts.copy(),
        obs=pd.DataFrame(
            {"dataset": batch, "sample_id": [f"S{i%4}" for i in range(n_cells)],
             "patient_id": [f"P{i%6}" for i in range(n_cells)], "cell_type": ctype},
            index=[f"c{i}" for i in range(n_cells)],
        ),
        var=pd.DataFrame(index=[f"G{i}" for i in range(n_genes)]),
    )
    adata.layers["counts"] = counts.copy()
    return adata


def _fast_config() -> dict:
    return {
        "name": "test", "version": "test", "batch_key": "dataset",
        "categorical_covariate_keys": ["sample_id"], "continuous_covariate_keys": [],
        "layer": "counts", "cell_type_key": "cell_type",
        "n_hvg": 20, "hvg_flavor": "seurat_v3",
        "model": {"n_latent": 10, "n_hidden": 32, "n_layers": 1, "dropout_rate": 0.1,
                  "gene_likelihood": "zinb", "max_epochs": 1, "early_stopping": False,
                  "batch_size": 64, "plan_kwargs": {}},
        "train": {"seed": 0, "float32": True},
        "mlflow": {"tracking_uri": "./mlruns", "experiment": "hcc-discovery-v0.1-test"},
    }


def test_metrics_keys_and_ranges():
    adata = _make_adata()
    rng = np.random.default_rng(0)
    adata.obsm["X_scVI"] = rng.normal(size=(adata.n_obs, 10))
    m = sv.integration_metrics(adata, "dataset", cell_type_key="cell_type")
    assert set(m) == {"silhouette_batch", "knn_batch_entropy", "silhouette_celltype"}
    assert 0.0 <= m["knn_batch_entropy"] <= 1.0
    assert -1.0 <= m["silhouette_batch"] <= 1.0
    assert -1.0 <= m["silhouette_celltype"] <= 1.0


def test_train_scvi_cpu(tmp_path):
    adata = _make_adata()
    cfg = _fast_config()
    cfg["mlflow"]["tracking_uri"] = str(tmp_path / "mlruns")
    out, metrics, run_id = sv.train_scvi(
        adata, cfg, model_dir=tmp_path / "model", atlas_out=tmp_path / "atlas.h5ad",
        log_mlflow=True,
    )
    assert "X_scVI" in out.obsm
    assert out.obsm["X_scVI"].shape[1] == 10
    assert out.n_vars == 20
    assert (tmp_path / "model").exists()
    assert (tmp_path / "atlas.h5ad").exists()
    assert run_id is not None
    assert "knn_batch_entropy" in metrics