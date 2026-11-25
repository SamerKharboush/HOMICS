"""Patient-aware pseudobulk aggregation (ticket 08).

Sum raw counts by patient x sample x cell_type. This is the unit for differential
expression so cells are not treated as independent biological replicates.

Output format — pseudobulk_counts.parquet, LONG format, one row per
(patient_id, sample_id, cell_type, gene):
    patient_id, sample_id, cell_type, gene, n_cells, total_counts
`n_cells` is the number of cells aggregated into that group (>= min_cells from
config); `total_counts` is the summed raw count for that gene in the group.
Groups with fewer than min_cells are dropped (recorded in the log).
"""
from __future__ import annotations

from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = REPO_ROOT / "configs" / "scrna" / "pseudobulk.yaml"
DEFAULT_OUT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "pseudobulk_counts.parquet"

GROUP_COLS = ["patient_id", "sample_id", "cell_type"]


def load_pseudobulk_config(path: Path | str = DEFAULT_CONFIG) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _counts_matrix(adata: ad.AnnData):
    # Keep sparse matrices sparse; densifying a 95M-nnz atlas would exhaust RAM.
    return adata.layers["counts"] if "counts" in adata.layers else adata.X


def pseudobulk(
    adata: ad.AnnData,
    min_cells: int = 10,
    cell_type_key: str = "cell_type",
) -> pd.DataFrame:
    """Aggregate counts to patient x sample x cell_type (long format).

    Every row maps to exactly one patient; no cell-level rows survive. Groups with
    fewer than `min_cells` cells are dropped.
    """
    for col in ("patient_id", "sample_id", cell_type_key):
        if col not in adata.obs.columns:
            raise ValueError(f"adata.obs missing required column: {col}")

    counts = _counts_matrix(adata)
    genes = list(adata.var_names)
    obs = adata.obs.reset_index(drop=True)
    groups = obs.groupby(GROUP_COLS, observed=True).indices  # group -> positional idx

    rows: list[dict] = []
    for (patient, sample, ctype), idx in groups.items():
        if len(idx) < min_cells:
            continue
        summed = np.asarray(counts[idx].sum(axis=0)).ravel()  # length = n_genes
        for g, total in zip(genes, summed, strict=True):
            rows.append(
                {
                    "patient_id": patient,
                    "sample_id": sample,
                    "cell_type": ctype,
                    "gene": g,
                    "n_cells": len(idx),
                    "total_counts": float(total),
                }
            )
    df = pd.DataFrame(rows, columns=["patient_id", "sample_id", "cell_type",
                                     "gene", "n_cells", "total_counts"])
    return df


def write_pseudobulk(df: pd.DataFrame, out_path: Path | str = DEFAULT_OUT) -> Path:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    return out


def run_pseudobulk(
    adata: ad.AnnData,
    config: dict | None = None,
    out_path: Path | str | None = DEFAULT_OUT,
) -> pd.DataFrame:
    cfg = config or load_pseudobulk_config()
    df = pseudobulk(adata, min_cells=cfg.get("min_cells", 10))
    if out_path is not None:
        write_pseudobulk(df, out_path)
    return df