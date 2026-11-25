"""Load GSE151530 10x mtx into AnnData, backed + subsampled (real-data run).

Memory-conscious: reads the matrix in backed mode, subsets to HCC samples, then
subsamples to at most `max_cells` stratified by sample with a fixed seed. The
counts layer holds raw counts; obs carries sample_id/patient_id/cell_type(Type).
"""
from __future__ import annotations

import gc
import gzip
from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd
from scipy.io import mmread

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RAW = REPO_ROOT / "data" / "raw" / "GSE151530"


def _read_tsv_gz(path: Path) -> pd.DataFrame:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return pd.read_csv(fh, sep="\t", header=None)


def subsample_stratified(
    adata: ad.AnnData,
    max_cells: int,
    seed: int,
    fraction: float | None = None,
) -> tuple[ad.AnnData, dict]:
    """Stratified-by-sample cap; deterministic with seed. Returns (adata, log)."""
    n_before = adata.n_obs
    frac = fraction if fraction is not None else max_cells / max(n_before, 1)
    rng = np.random.default_rng(seed)
    if adata.n_obs > max_cells:
        chosen: list[int] = []
        for _, idx in adata.obs.groupby("sample_id", observed=True).indices.items():
            idx = np.asarray(idx)
            k = min(len(idx), max(1, int(round(len(idx) * frac))))
            chosen.extend(rng.choice(idx, size=k, replace=False).tolist())
        sel = np.asarray(chosen, dtype=int)
        if len(sel) > max_cells:
            drop = rng.choice(len(sel), size=len(sel) - max_cells, replace=False)
            keep = np.ones(len(sel), dtype=bool)
            keep[drop] = False
            sel = sel[keep]
        adata = adata[sel].copy()
        # Drop duplicated layer created by .copy(); X and counts are the same array.
        adata.layers["counts"] = adata.X
        del chosen, sel
        gc.collect()
    return adata, {
        "n_cells_kept": adata.n_obs,
        "subsample_fraction": adata.n_obs / max(n_before, 1),
        "seed": seed,
    }


def load_gse151530(
    raw_dir: Path | str = DEFAULT_RAW,
    hcc_samples: list[str] | None = None,
    max_cells: int = 60000,
    seed: int = 0,
    fraction: float | None = None,
) -> tuple[ad.AnnData, dict]:
    """Load, filter to HCC samples, subsample. Returns (adata, log)."""
    raw = Path(raw_dir)
    acc = raw.name
    barcodes = _read_tsv_gz(raw / f"{acc}_barcodes.tsv.gz")[0].tolist()
    genes = _read_tsv_gz(raw / f"{acc}_genes.tsv.gz")
    gene_symbols = genes[1].tolist()
    gene_ids = genes[0].tolist()
    with gzip.open(raw / f"{acc}_matrix.mtx.gz", "rb") as fh:
        coo = mmread(fh).tocoo()
    coo.data = coo.data.astype(np.float32, copy=False)  # cut peak memory before CSR
    mat = coo.tocsr().T.astype(np.float32, copy=False)  # cells x genes
    del coo
    gc.collect()
    var = pd.DataFrame({"gene_ids": gene_ids, "gene_symbols": gene_symbols},
                       index=pd.Index(gene_symbols, name="index"))
    var["mt"] = var["gene_symbols"].str.startswith("MT-")
    var["ribo"] = var["gene_symbols"].str.match(r"^RPS[0-9]+$|^RPL[0-9]+$")
    adata = ad.AnnData(X=mat,
                       obs=pd.DataFrame(index=pd.Index(barcodes, name="index")),
                       var=var)
    adata.var_names_make_unique()
    # One sparse array shared by X and counts; never duplicate the 95M-nnz matrix.
    adata.layers["counts"] = adata.X
    # 10x mtx obs names are barcodes; attach S_ID from Info.txt by Cell.
    info = _read_tsv_gz(raw / f"{acc}_Info.txt.gz")
    info.columns = ["S_ID", "Sample", "Cell", "Type"]
    cell_to = info.set_index("Cell")
    adata.obs["cell"] = adata.obs_names
    adata.obs["S_ID"] = cell_to["S_ID"].reindex(adata.obs_names).to_numpy()
    adata.obs["sample_id"] = adata.obs["S_ID"]
    adata.obs["biopsy_label"] = cell_to["Sample"].reindex(adata.obs_names).to_numpy()
    # patient id strips region letter (H34a -> H34)
    import re
    adata.obs["patient_id"] = adata.obs["biopsy_label"].map(
        lambda s: re.match(r"^([A-Za-z]+\d+)", str(s)).group(1) if pd.notna(s) else s
    )
    study_types = cell_to["Type"].reindex(adata.obs_names).to_numpy()
    adata.obs["Type"] = study_types  # original study labels (agreement check)
    adata.obs["cell_type"] = study_types  # pre-annotation default

    log: dict = {"n_cells_raw": adata.n_obs}
    if hcc_samples is not None:
        mask = adata.obs["sample_id"].isin(hcc_samples).to_numpy()
        adata = adata[mask].copy()
        log["n_cells_hcc"] = adata.n_obs

    adata, sub_log = subsample_stratified(adata, max_cells, seed, fraction)
    log.update(sub_log)
    log["n_samples"] = int(adata.obs["sample_id"].nunique())
    log["n_patients"] = int(adata.obs["patient_id"].nunique())
    return adata, log