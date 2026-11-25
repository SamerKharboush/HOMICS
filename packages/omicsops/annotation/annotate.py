"""Cell-type annotation (ticket 07).

Three lines of evidence, combined into one label per cell:
1. Marker-score annotation from a versioned marker table (configs/scrna/markers.yaml).
2. CellTypist as a second opinion when a model is available (graceful skip offline).
3. Malignancy via infercnvpy, using T/NK/myeloid cells as the reference.

Agreement between marker labels, CellTypist and the original study labels is
reported. Output: cell_annotations.parquet (one row per cell).
"""
from __future__ import annotations

from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MARKERS = REPO_ROOT / "configs" / "scrna" / "markers.yaml"
DEFAULT_OUT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "cell_annotations.parquet"
DEFAULT_GENE_POSITIONS = REPO_ROOT / "configs" / "scrna" / "gene_positions_grch38.tsv"

# Reference populations for infercnvpy (non-malignant immune cells).
CNV_REFERENCE_TYPES = [
    "cd8_t", "cd4_t", "treg", "nk", "myeloid", "macrophage", "monocyte",
    "dc", "b", "plasma",
]


def load_markers(path: Path | str = DEFAULT_MARKERS) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _log1p_normalise(adata: ad.AnnData) -> np.ndarray:
    x = adata.X
    x = x.toarray() if hasattr(x, "toarray") else np.asarray(x)
    return np.log1p(x)


def marker_score_annotation(adata: ad.AnnData, markers: dict) -> pd.Series:
    """Assign each cell the population with the highest mean marker expression.

    Returns a Series of labels (one per cell); cells with no expressed marker get
    'unknown'.
    """
    x = _log1p_normalise(adata)
    genes = list(adata.var_names)
    gene_idx = {g: i for i, g in enumerate(genes)}
    scores: dict[str, np.ndarray] = {}
    for pop, glist in markers.get("markers", {}).items():
        idx = [gene_idx[g] for g in glist if g in gene_idx]
        if not idx:
            continue
        scores[pop] = x[:, idx].mean(axis=1)
    if not scores:
        return pd.Series(["unknown"] * adata.n_obs, index=adata.obs_names)
    score_mat = np.vstack([scores[p] for p in scores]).T  # cells x pops
    pops = list(scores)
    best = score_mat.argmax(axis=1)
    labels = [pops[b] if score_mat[i, b] > 0 else "unknown" for i, b in enumerate(best)]
    return pd.Series(labels, index=adata.obs_names)


def celltypist_annotation(adata: ad.AnnData, model: str = "Immune_All_Low.pkl") -> pd.Series | None:
    """CellTypist second opinion. Returns None (graceful skip) if offline/unavailable."""
    try:
        import celltypist
        from celltypist import models

        if not models.exists(model):
            models.download(model=model)
        pred = celltypist.annotate(adata, model=model, majority_voting=True)
        return pred.predicted_labels
    except Exception:  # noqa: BLE001 - offline / model missing -> skip
        return None


def load_gene_positions(path: Path | str = DEFAULT_GENE_POSITIONS) -> pd.DataFrame:
    """GRCh38 positions keyed by Ensembl id (see scripts/fetch_gene_positions.py)."""
    return pd.read_csv(path, sep="\t", comment="#", dtype={"chromosome": str})


def infer_malignancy(
    adata: ad.AnnData,
    cell_type_key: str = "cell_type",
    gene_positions: pd.DataFrame | None = None,
    gene_id_key: str = "gene_ids",
    ref_quantile: float = 0.99,
    window_size: int = 100,
    n_jobs: int = 2,
) -> tuple[pd.DataFrame, str]:
    """infercnvpy CNV score -> malignant / non_malignant call per cell.

    Reference = non-malignant immune populations (CNV_REFERENCE_TYPES). A cell is
    called malignant when its CNV score (mean |X_cnv|) exceeds the ``ref_quantile``
    quantile of the reference cells' scores, so about 1% of reference cells are called
    malignant by construction (reported as the reference false-positive rate).

    Returns (DataFrame[malignancy_call, cnv_score], note). When CNV cannot run, every
    call is "unknown" and ``note`` says why; nothing is silently swallowed.
    """
    unknown = pd.DataFrame(
        {"malignancy_call": "unknown", "cnv_score": np.nan}, index=adata.obs_names
    )
    try:
        import infercnvpy as cnv
        import scanpy as sc
    except ImportError as exc:
        return unknown, f"skipped: infercnvpy unavailable ({exc})"

    labels = adata.obs[cell_type_key].astype(str)
    ref_cats = sorted(c for c in CNV_REFERENCE_TYPES if c in set(labels))
    ref_mask = labels.isin(ref_cats).to_numpy()
    if ref_mask.sum() == 0 or (~ref_mask).sum() == 0:
        return unknown, "skipped: no reference or no query cells"

    pos = gene_positions if gene_positions is not None else load_gene_positions()
    pos = pos.drop_duplicates("ensembl_gene_id").set_index("ensembl_gene_id")
    ids = pd.Index(adata.var[gene_id_key] if gene_id_key in adata.var else adata.var_names)
    keep = ids.isin(pos.index)
    if keep.sum() < 500:
        return unknown, f"skipped: only {int(keep.sum())} genes have genomic positions"

    counts = adata.layers["counts"] if "counts" in adata.layers else adata.X
    work = ad.AnnData(
        X=counts[:, keep].astype(np.float32),
        obs=pd.DataFrame({cell_type_key: labels.to_numpy()}, index=adata.obs_names),
        var=pd.DataFrame(index=adata.var_names[keep]),
    )
    p = pos.loc[ids[keep]]
    work.var["chromosome"] = ("chr" + p["chromosome"].astype(str)).to_numpy()
    work.var["start"] = p["start"].to_numpy()
    work.var["end"] = p["end"].to_numpy()
    # infercnvpy 0.6.x fails on pandas>=3 Arrow-backed string indexes/columns
    # ("ArrowInvalid: only handle 1-dimensional arrays"); hand it plain object strings.
    work.var.index = pd.Index(np.asarray(work.var_names, dtype=object), dtype=object)
    work.var["chromosome"] = pd.Series(
        np.asarray(work.var["chromosome"], dtype=object), index=work.var.index, dtype=object
    )
    work.obs[cell_type_key] = pd.Series(
        np.asarray(work.obs[cell_type_key], dtype=object), index=work.obs.index, dtype=object
    )
    sc.pp.normalize_total(work, target_sum=1e4)
    sc.pp.log1p(work)
    cnv.tl.infercnv(
        work, reference_key=cell_type_key, reference_cat=ref_cats, window_size=window_size,
        n_jobs=n_jobs,
    )
    xc = work.obsm["X_cnv"]
    score = np.asarray(abs(xc).mean(axis=1)).ravel()
    thresh = float(np.quantile(score[ref_mask], ref_quantile))
    calls = np.where(score > thresh, "malignant", "non_malignant")
    note = (
        f"infercnvpy window={window_size}; genes={int(keep.sum())}; reference={ref_cats}; "
        f"threshold=q{ref_quantile} of reference cnv_score ({thresh:.4g})"
    )
    del work, xc
    return (
        pd.DataFrame({"malignancy_call": calls, "cnv_score": score}, index=adata.obs_names),
        note,
    )


# Canonical populations for agreement checking across naming conventions.
_CANONICAL = {
    "malignant": "malignant", "hepatocyte": "malignant", "malignant cells": "malignant",
    "cholangiocyte": "cholangiocyte",
    "cd8_t": "t", "cd4_t": "t", "treg": "t", "t cells": "t",
    "nk": "nk",
    "b": "b", "b cells": "b", "plasma": "b",
    "myeloid": "myeloid", "macrophage": "myeloid", "monocyte": "myeloid",
    "dc": "myeloid", "tams": "myeloid",
    "fibroblast": "fibroblast", "caf": "fibroblast", "cafs": "fibroblast",
    "endothelial": "endothelial", "tecs": "endothelial",
}
_INVALID = {"unknown", "unavailable", "unclassified"}


def canonical_label(value: object) -> str:
    """Map a marker/CellTypist/study label to one canonical population."""
    key = str(value).strip().lower()
    return _CANONICAL.get(key, key if key in _INVALID else "other")


def _agreement(a: pd.Series, b: pd.Series) -> float:
    both = a.notna() & b.notna()
    aa = a[both].map(canonical_label)
    bb = b[both].map(canonical_label)
    valid = ~aa.isin(_INVALID) & ~bb.isin(_INVALID)
    if valid.sum() == 0:
        return float("nan")
    return float((aa[valid] == bb[valid]).mean())


def annotate(
    adata: ad.AnnData,
    markers: dict | None = None,
    study_label_key: str | None = "Type",
    out_path: Path | str | None = DEFAULT_OUT,
) -> tuple[ad.AnnData, dict]:
    """Run marker + CellTypist + CNV annotation. Returns (adata, agreement_report)."""
    markers = markers or load_markers()
    # Preserve original study labels before overwriting cell_type with our final label.
    if (
        study_label_key
        and study_label_key not in adata.obs.columns
        and "cell_type" in adata.obs.columns
    ):
        adata.obs[study_label_key] = adata.obs["cell_type"]
    # Shallow AnnData: annotation only writes obs; keep the sparse matrix shared.
    adata = ad.AnnData(
        X=adata.X,
        obs=adata.obs.copy(),
        var=adata.var.copy(),
        layers=dict(adata.layers),
        obsm=dict(adata.obsm),
        uns=dict(adata.uns),
    )

    adata.obs["marker_label"] = marker_score_annotation(adata, markers)
    ct = celltypist_annotation(adata)
    adata.obs["celltypist_label"] = ct if ct is not None else "unavailable"
    cnv_df, cnv_note = infer_malignancy(adata, cell_type_key="marker_label")
    adata.obs["malignancy_call"] = cnv_df["malignancy_call"]
    adata.obs["cnv_score"] = cnv_df["cnv_score"]

    # Final label: hepatocyte-like / malignant-marker cells become "malignant" only when
    # CNV inference supports it; otherwise they stay "hepatocyte" (never assumed malignant).
    final = adata.obs["marker_label"].astype(str).copy()
    mal = adata.obs["malignancy_call"] == "malignant"
    epithelial = final.isin(["hepatocyte", "malignant"])
    final[epithelial & mal] = "malignant"
    final[epithelial & ~mal] = "hepatocyte"
    adata.obs["cell_type"] = final

    report = {
        "marker_vs_celltypist": _agreement(
            adata.obs["marker_label"], adata.obs["celltypist_label"]
        ),
        "n_cells": adata.n_obs,
        "celltypist_available": ct is not None,
        "cnv": cnv_note,
        "final_label_counts": adata.obs["cell_type"].value_counts().to_dict(),
    }
    ref = adata.obs["marker_label"].isin(CNV_REFERENCE_TYPES)
    if (adata.obs["malignancy_call"] != "unknown").any() and ref.any():
        report["reference_false_positive_rate"] = float(
            (adata.obs.loc[ref, "malignancy_call"] == "malignant").mean()
        )
    if study_label_key and study_label_key in adata.obs.columns:
        report["marker_vs_study"] = _agreement(
            adata.obs["marker_label"], adata.obs[study_label_key]
        )
        report["celltypist_vs_study"] = _agreement(
            adata.obs["celltypist_label"], adata.obs[study_label_key]
        )

    if out_path is not None:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        adata.obs.reset_index().to_parquet(out_path)
    return adata, report