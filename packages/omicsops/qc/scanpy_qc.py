"""Scanpy quality control (ticket 05).

Pure functions operate on an AnnData so they are unit-testable on synthetic data.
Per-dataset thresholds come from configs/scrna/qc.yaml; cells breaching a threshold
are flagged (qc_pass=False), never silently dropped. Doublet scores use scanpy's
scrublet, run per sample. Emits a self-contained qc_report.html with embedded PNGs.
"""
from __future__ import annotations

import base64
import io
from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd
import scanpy as sc
import yaml
from scipy import sparse

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = REPO_ROOT / "configs" / "scrna" / "qc.yaml"
DEFAULT_REPORT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "qc_report.html"
DEFAULT_CELLS_OUT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "qc_cells.parquet"
DEFAULT_SAMPLE_OUT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "qc_sample_summary.csv"
DEFAULT_PATIENT_OUT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "qc_patient_summary.csv"

# Columns scrublet / scanpy QC must find in obs or var.
REQUIRED_OBS = ["sample_id", "patient_id"]


def load_qc_config(path: Path | str = DEFAULT_CONFIG) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _validate_anndata(adata: ad.AnnData) -> None:
    """Reject invalid AnnData with a clear error (SPEC §9.1 P4 input validation)."""
    if not isinstance(adata, ad.AnnData):
        raise ValueError(f"expected AnnData, got {type(adata).__name__}")
    if adata.layers.get("counts") is None:
        raise ValueError("AnnData has no 'counts' layer (raw counts required for QC)")
    missing = [c for c in REQUIRED_OBS if c not in adata.obs.columns]
    if missing:
        raise ValueError(f"AnnData.obs missing required columns: {missing}")
    counts = adata.layers["counts"]
    data = counts.data if sparse.issparse(counts) else np.array(counts)
    if np.any(data < 0):
        raise ValueError("AnnData 'counts' layer has negative values")


def _shallow_copy(adata: ad.AnnData) -> ad.AnnData:
    """Copy obs/var but share the count array; avoids duplicating a 95M-nnz matrix."""
    layers = dict(adata.layers)
    return ad.AnnData(
        X=adata.X,
        obs=adata.obs.copy(),
        var=adata.var.copy(),
        layers=layers,
        obsm=dict(adata.obsm),
        uns=dict(adata.uns),
    )


def compute_qc_metrics(adata: ad.AnnData, dataset: str, config: dict | None = None) -> ad.AnnData:
    """Compute n_genes, total_counts, pct_mt, pct_ribo and scrublet scores.

    Returns a copy of adata with the metrics in obs and var['mt'] / var['ribo']
    flags set. The input adata is not modified.
    """
    _validate_anndata(adata)
    cfg = (config or load_qc_config())
    ds_cfg = {**cfg.get("default", {}), **cfg.get("datasets", {}).get(dataset, {})}

    out = _shallow_copy(adata)
    # scanpy QC expects log1p-free counts; work on the counts layer directly.
    sc.pp.calculate_qc_metrics(
        out,
        qc_vars=["mt", "ribo"],
        percent_top=None,
        layer="counts",
        inplace=True,
    )
    # calculate_qc_metrics writes total_counts/n_genes_by_counts etc.; expose the
    # canonical names the ticket asks for.
    out.obs["n_genes"] = out.obs["n_genes_by_counts"]
    out.obs["total_counts"] = out.obs["total_counts"]
    out.obs["pct_mt"] = out.obs["pct_counts_mt"]
    out.obs["pct_ribo"] = out.obs["pct_counts_ribo"]

    # Doublet scores per sample (scrublet is per-sample).
    out.obs["doublet_score"] = np.nan
    out.obs["predicted_doublet"] = False
    for sample in out.obs["sample_id"].unique():
        mask = (out.obs["sample_id"] == sample).to_numpy()
        sub = out[mask].copy()
        if sub.n_obs < 10:
            # too few cells for scrublet's kNN; flag as not-doublet with NaN score.
            continue
        try:
            sc.pp.scrublet(sub, random_state=0, verbose=False)
            out.obs.loc[mask, "doublet_score"] = sub.obs["doublet_score"].to_numpy()
            out.obs.loc[mask, "predicted_doublet"] = sub.obs["predicted_doublet"].to_numpy()
        except Exception:  # noqa: BLE001 - scrublet can fail on degenerate samples
            continue

    out.obs["qc_pass"] = _apply_thresholds(out.obs, ds_cfg)
    return out


def _apply_thresholds(obs: pd.DataFrame, cfg: dict) -> pd.Series:
    """Return a boolean Series: True when the cell passes every threshold."""
    pass_ = pd.Series(True, index=obs.index)
    if "min_genes" in cfg:
        pass_ &= obs["n_genes"] >= cfg["min_genes"]
    if "max_genes" in cfg:
        pass_ &= obs["n_genes"] <= cfg["max_genes"]
    if "min_counts" in cfg:
        pass_ &= obs["total_counts"] >= cfg["min_counts"]
    if "max_counts" in cfg:
        pass_ &= obs["total_counts"] <= cfg["max_counts"]
    if "max_pct_mt" in cfg:
        pass_ &= obs["pct_mt"] <= cfg["max_pct_mt"]
    if "max_pct_ribo" in cfg:
        pass_ &= obs["pct_ribo"] <= cfg["max_pct_ribo"]
    if "max_doublet_score" in cfg:
        # NaN doublet scores (too-few-cells samples) are not failed on this rule.
        ds = obs["doublet_score"]
        pass_ &= ~(ds > cfg["max_doublet_score"]).fillna(False)
    return pass_


def summarize_by_sample(adata: ad.AnnData) -> pd.DataFrame:
    """Per-sample QC summary: n_cells, n_pass, pct_pass, median genes/UMI."""
    rows = []
    for sample, grp in adata.obs.groupby("sample_id", observed=True):
        rows.append(
            {
                "sample_id": sample,
                "patient_id": grp["patient_id"].iloc[0],
                "n_cells": len(grp),
                "n_pass": int(grp["qc_pass"].sum()),
                "pct_pass": float(grp["qc_pass"].mean()),
                "median_genes": float(grp["n_genes"].median()),
                "median_counts": float(grp["total_counts"].median()),
                "median_pct_mt": float(grp["pct_mt"].median()),
                "pct_doublet": float(grp["predicted_doublet"].mean()),
            }
        )
    return pd.DataFrame(rows)


def summarize_by_patient(adata: ad.AnnData) -> pd.DataFrame:
    """Per-patient QC summary (the statistical unit)."""
    rows = []
    for patient, grp in adata.obs.groupby("patient_id", observed=True):
        rows.append(
            {
                "patient_id": patient,
                "n_samples": grp["sample_id"].nunique(),
                "n_cells": len(grp),
                "n_pass": int(grp["qc_pass"].sum()),
                "pct_pass": float(grp["qc_pass"].mean()),
                "median_genes": float(grp["n_genes"].median()),
                "median_counts": float(grp["total_counts"].median()),
                "median_pct_mt": float(grp["pct_mt"].median()),
            }
        )
    return pd.DataFrame(rows)


def _fig_to_base64_png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=90)
    buf.seek(0)
    return base64.b64encode(buf.read()).decode("ascii")


def _hist_svg(obs: pd.DataFrame, col: str, title: str) -> str:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(4, 3))
    ax.hist(obs[col].dropna(), bins=50, color="#3b6")
    ax.set_title(title)
    ax.set_xlabel(col)
    b64 = _fig_to_base64_png(fig)
    plt.close(fig)
    return f'<img src="data:image/png;base64,{b64}" alt="{title}"/>'


def write_qc_report(
    adata: ad.AnnData,
    sample_summary: pd.DataFrame,
    patient_summary: pd.DataFrame,
    config: dict,
    dataset: str,
    out_path: Path | str = DEFAULT_REPORT,
) -> Path:
    """Write a self-contained HTML QC report with embedded matplotlib PNGs."""
    ds_cfg = {**config.get("default", {}), **config.get("datasets", {}).get(dataset, {})}
    n_cells = adata.n_obs
    n_pass = int(adata.obs["qc_pass"].sum())
    parts = [
        "<html><head><meta charset='utf-8'><title>QC report — HCC Single-Cell v0.1</title>",
        "<style>body{font-family:sans-serif;margin:2em}h2{margin-top:1.5em}"
        "table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:2px 6px}"
        "img{max-width:48%;display:inline-block;margin:4px}</style></head><body>",
        f"<h1>QC report — {dataset}</h1>",
        f"<p>Cells: {n_cells}; pass: {n_pass} ({n_pass / max(n_cells, 1):.1%})</p>",
        f"<h2>Thresholds</h2><pre>{ds_cfg}</pre>",
        "<h2>Distributions</h2>",
        _hist_svg(adata.obs, "n_genes", "Genes per cell"),
        _hist_svg(adata.obs, "total_counts", "UMI per cell"),
        _hist_svg(adata.obs, "pct_mt", "Mito %"),
        _hist_svg(adata.obs, "doublet_score", "Doublet score"),
        "<h2>Per-sample summary</h2>",
        sample_summary.to_html(index=False, border=0),
        "<h2>Per-patient summary</h2>",
        patient_summary.to_html(index=False, border=0),
        "</body></html>",
    ]
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(parts), encoding="utf-8")
    return out


def run_qc(
    adata: ad.AnnData,
    dataset: str,
    config: dict | None = None,
    cells_out: Path | str | None = DEFAULT_CELLS_OUT,
    sample_out: Path | str | None = DEFAULT_SAMPLE_OUT,
    patient_out: Path | str | None = DEFAULT_PATIENT_OUT,
    report_out: Path | str | None = DEFAULT_REPORT,
) -> ad.AnnData:
    """End-to-end QC: metrics + summaries + report. Returns the annotated AnnData."""
    cfg = config or load_qc_config()
    qc = compute_qc_metrics(adata, dataset, cfg)
    sample_summary = summarize_by_sample(qc)
    patient_summary = summarize_by_patient(qc)
    if cells_out is not None:
        Path(cells_out).parent.mkdir(parents=True, exist_ok=True)
        qc.obs.to_parquet(cells_out)
    if sample_out is not None:
        Path(sample_out).parent.mkdir(parents=True, exist_ok=True)
        sample_summary.to_csv(sample_out, index=False)
    if patient_out is not None:
        Path(patient_out).parent.mkdir(parents=True, exist_ok=True)
        patient_summary.to_csv(patient_out, index=False)
    if report_out is not None:
        write_qc_report(qc, sample_summary, patient_summary, cfg, dataset, report_out)
    return qc