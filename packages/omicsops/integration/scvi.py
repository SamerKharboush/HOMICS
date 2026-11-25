"""scVI integration (ticket 06).

Train scVI on raw counts with batch_key + sample-level covariates, store the latent
in obsm['X_scVI'], save the model, and log params/metrics/artifacts to a local
MLflow file store. Batch-mixing and bio-conservation metrics are implemented here
(silhouette by batch and by cell type, kNN batch-entropy) — no scIB dependency.
"""
from __future__ import annotations

import gc
from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = REPO_ROOT / "configs" / "scrna" / "scvi.yaml"
DEFAULT_MODEL_DIR = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "scvi_model"
DEFAULT_ATLAS_OUT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "integrated_atlas.h5ad"


def load_scvi_config(path: Path | str = DEFAULT_CONFIG) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _silhouette(x: np.ndarray, labels: np.ndarray) -> float:
    """Mean silhouette of `x` coloured by `labels`. NaN if <2 labels or too few pts."""
    from sklearn.metrics import silhouette_score

    labels = np.asarray(labels)
    keep = ~pd.isna(labels)
    x, labels = x[keep], labels[keep]
    if len(set(labels.tolist())) < 2 or len(x) < 3:
        return float("nan")
    try:
        return float(silhouette_score(x, labels))
    except ValueError:
        return float("nan")


def _knn_batch_entropy(
    x: np.ndarray, batch: np.ndarray, k: int = 15, n_samples: int = 3000, seed: int = 0
) -> float:
    """Mean kNN batch-mixing entropy (0 = pure clusters, 1 = perfectly mixed)."""
    from sklearn.neighbors import NearestNeighbors

    rng = np.random.default_rng(seed)
    n = len(x)
    if n > n_samples:
        idx = rng.choice(n, size=n_samples, replace=False)
        x, batch = x[idx], batch[idx]
        n = len(x)
    k = min(k, n - 1)
    if k < 1:
        return float("nan")
    nn = NearestNeighbors(n_neighbors=k + 1).fit(x)
    _, idx = nn.kneighbors(x)
    idx = idx[:, 1:]  # drop self
    batch = np.asarray(batch)
    cats = np.unique(batch)
    ent = np.zeros(n)
    for i in range(n):
        neigh = batch[idx[i]]
        counts = np.array([(neigh == c).sum() for c in cats], dtype=float)
        p = counts / counts.sum()
        p = p[p > 0]
        ent[i] = -np.sum(p * np.log(p)) / np.log(len(cats))
    return float(ent.mean())


def integration_metrics(
    adata: ad.AnnData,
    batch_key: str,
    cell_type_key: str | None = None,
    use_rep: str = "X_scVI",
    seed: int = 0,
) -> dict:
    """Batch-mixing + bio-conservation metrics on the scVI latent.

    - silhouette_batch: lower (closer to 0) = less batch-driven structure (better mixing).
    - silhouette_celltype: higher = cell types remain separable (bio conserved).
    - knn_batch_entropy: higher = better mixing.
    """
    x = np.asarray(adata.obsm[use_rep])
    batch = adata.obs[batch_key].to_numpy()
    out = {
        "silhouette_batch": _silhouette(x, batch),
        "knn_batch_entropy": _knn_batch_entropy(x, batch, seed=seed),
    }
    if cell_type_key is not None and cell_type_key in adata.obs.columns:
        out["silhouette_celltype"] = _silhouette(x, adata.obs[cell_type_key].to_numpy())
    return out


def train_scvi(
    adata: ad.AnnData,
    config: dict | None = None,
    model_dir: Path | str = DEFAULT_MODEL_DIR,
    atlas_out: Path | str | None = DEFAULT_ATLAS_OUT,
    log_mlflow: bool = True,
) -> tuple[ad.AnnData, dict, str | None]:
    """Train scVI, store X_scVI, save model, log to MLflow.

    Returns (adata_with_X_scVI, metrics, mlflow_run_id).
    """
    import os

    import mlflow
    import scvi
    import torch

    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")

    cfg = config or load_scvi_config()
    mcfg = cfg["model"]
    tcfg = cfg.get("train", {})

    scvi.settings.seed = tcfg.get("seed", 0)
    accelerator = "gpu" if torch.cuda.is_available() else "cpu"

    # Shallow AnnData: share the sparse count array, never duplicate it.
    adata = ad.AnnData(
        X=adata.X,
        obs=adata.obs.copy(),
        var=adata.var.copy(),
        layers=dict(adata.layers),
        obsm=dict(adata.obsm),
        uns=dict(adata.uns),
    )
    counts_key = cfg.get("layer") if cfg.get("layer") in adata.layers else None
    if counts_key is not None:
        adata.X = adata.layers[counts_key]  # same object, no copy
    if tcfg.get("float32", True) and adata.X.dtype != np.float32:
        adata.X = adata.X.astype(np.float32)
        if counts_key is not None:
            adata.layers[counts_key] = adata.X

    n_hvg = cfg.get("n_hvg")
    if n_hvg and n_hvg < adata.n_vars:
        import scanpy as sc

        sc.pp.highly_variable_genes(
            adata,
            layer=counts_key,
            flavor=cfg.get("hvg_flavor", "seurat_v3"),
            n_top_genes=n_hvg,
        )
        adata = adata[:, adata.var["highly_variable"]].copy()
        if counts_key is not None:
            adata.layers[counts_key] = adata.X  # drop the extra copied layer
        gc.collect()

    batch_key = cfg["batch_key"]
    cat_keys = cfg.get("categorical_covariate_keys", [])
    cont_keys = cfg.get("continuous_covariate_keys", [])
    for k in [batch_key, *cat_keys]:
        if k not in adata.obs.columns:
            raise ValueError(f"scVI covariate '{k}' missing from adata.obs")
        adata.obs[k] = adata.obs[k].astype("category")

    scvi.model.SCVI.setup_anndata(
        adata,
        layer=cfg.get("layer") if cfg.get("layer") in adata.layers else None,
        batch_key=batch_key,
        categorical_covariate_keys=cat_keys or None,
        continuous_covariate_keys=cont_keys or None,
    )
    arch_keys = ("n_latent", "n_hidden", "n_layers", "dropout_rate", "gene_likelihood")
    model = scvi.model.SCVI(adata, **{k: mcfg[k] for k in arch_keys if k in mcfg})
    model.train(
        max_epochs=min(int(mcfg.get("max_epochs", 100)), 100),
        batch_size=min(int(mcfg.get("batch_size", 256)), 256),
        early_stopping=mcfg.get("early_stopping", True),
        early_stopping_patience=mcfg.get("early_stopping_patience", 10),
        plan_kwargs=mcfg.get("plan_kwargs", {}),
        accelerator=accelerator,
    )
    adata.obsm["X_scVI"] = model.get_latent_representation()
    Path(model_dir).mkdir(parents=True, exist_ok=True)
    model.save(str(model_dir), overwrite=True)
    if atlas_out is not None:
        Path(atlas_out).parent.mkdir(parents=True, exist_ok=True)
        adata.write_h5ad(atlas_out)

    metrics = integration_metrics(
        adata,
        batch_key,
        cell_type_key=cfg.get("cell_type_key", "cell_type")
        if cfg.get("cell_type_key", "cell_type") in adata.obs.columns
        else None,
        seed=tcfg.get("seed", 0),
    )

    run_id = None
    if log_mlflow:
        mlflow.set_tracking_uri(cfg.get("mlflow", {}).get("tracking_uri", "./mlruns"))
        mlflow.set_experiment(cfg.get("mlflow", {}).get("experiment", "hcc-discovery-v0.1"))
        with mlflow.start_run(run_name=f"scvi-{cfg.get('version', 'v1')}") as run:
            run_id = run.info.run_id
            mlflow.log_params(
                {
                    "config_version": cfg.get("version"),
                    "batch_key": batch_key,
                    "n_latent": mcfg.get("n_latent"),
                    "max_epochs": min(int(mcfg.get("max_epochs", 100)), 100),
                    "batch_size": min(int(mcfg.get("batch_size", 256)), 256),
                    "accelerator": accelerator,
                    "n_hvg": n_hvg,
                    "subsample_fraction": tcfg.get("subsample_fraction"),
                    "seed": tcfg.get("seed", 0),
                    "n_cells": adata.n_obs,
                    "n_genes": adata.n_vars,
                }
            )
            mlflow.log_metrics(metrics)
            if atlas_out is not None:
                mlflow.log_artifact(str(atlas_out))
            mlflow.log_artifact(str(model_dir))
    gc.collect()
    return adata, metrics, run_id