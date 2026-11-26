"""Load GSE326201 10x h5 matrices for independent validation (ticket 12).

Memory-conscious: each library is read, subsampled to a per-library cap, and
appended. The whole atlas is never held at full cell count. Patient and tissue
labels come from the GEO series-matrix, never inferred from file names.
"""
from __future__ import annotations

import gc
import re
import tarfile
from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd
import scanpy as sc

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RAW = REPO_ROOT / "data" / "raw" / "GSE326201"
SERIES_URL = (
    "https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi"
    "?acc=GSE326201&targ=gsm&form=text&view=quick"
)


def parse_validation_metadata(series_text: str) -> pd.DataFrame:
    """Parse GSM -> patient_id/tissue/diagnosis from GEO series-matrix text."""
    rows: list[dict] = []
    for block in series_text.split("^SAMPLE = ")[1:]:
        gsm = ""
        title = ""
        tissue = "unknown"
        diagnosis = "unknown"
        for line in block.splitlines():
            if line.startswith("!Sample_geo_accession = "):
                gsm = line.split(" = ", 1)[1].strip()
            elif line.startswith("!Sample_title = "):
                title = line.split(" = ", 1)[1].strip()
            elif line.startswith("!Sample_characteristics_ch1 = tissue:"):
                tissue = line.split(":", 1)[1].strip().lower()
            elif line.startswith("!Sample_characteristics_ch1 = cancer type:"):
                diagnosis = line.split(":", 1)[1].strip()
        match = re.search(r"patient\s+(\d+)", title, flags=re.I)
        patient = f"P{int(match.group(1)):03d}" if match else gsm
        tissue_norm = "tumour" if tissue.startswith("tum") else (
            "adjacent" if tissue.startswith("non") or tissue.startswith("adj") else "unknown"
        )
        rows.append({"sample_id": gsm, "patient_id": patient, "tissue": tissue_norm,
                     "diagnosis": diagnosis, "title": title})
    out = pd.DataFrame(rows)
    if out.empty:
        raise ValueError("GSE326201 series matrix contained no samples")
    if (out["tissue"] == "unknown").any():
        raise ValueError("GSE326201 tissue labels are incomplete; no labels invented")
    return out


def _unique_names(values) -> list[str]:
    """Match scanpy's var_names_make_unique suffix scheme without loading counts."""
    seen: dict[str, int] = {}
    out: list[str] = []
    for raw in values:
        name = raw.decode() if isinstance(raw, bytes) else str(raw)
        if name in seen:
            seen[name] += 1
            out.append(f"{name}-{seen[name]}")
        else:
            seen[name] = 0
            out.append(name)
    return out


def load_gse326201(
    raw_dir: Path | str = DEFAULT_RAW,
    max_cells: int = 30000,
    seed: int = 0,
    metadata: pd.DataFrame | None = None,
) -> tuple[ad.AnnData, dict]:
    """Read tarred 10x h5 libraries, cap cells, attach patient/tissue metadata."""
    import requests

    raw = Path(raw_dir)
    tar_path = raw / "GSE326201_RAW.tar"
    if not tar_path.exists():
        raise FileNotFoundError(f"run `hepato data download --accession GSE326201`: {tar_path}")
    if metadata is None:
        meta = parse_validation_metadata(requests.get(SERIES_URL, timeout=120).text)
    else:
        meta = metadata
    import h5py

    rng = np.random.default_rng(seed)
    extracted = raw / "extracted"
    extracted.mkdir(parents=True, exist_ok=True)

    with tarfile.open(tar_path) as tar:
        members = [m for m in tar.getmembers() if m.name.endswith(".h5")]
        paths = []
        for member in members:
            path = extracted / Path(member.name).name
            if not path.exists():
                tar.extract(member, extracted)
            paths.append((Path(member.name).name.split("_")[0], path))

    # Libraries have different feature sets; intersect gene names before reading
    # matrices. No label or gene is invented to force a merge.
    gene_sets: list[set[str]] = []
    ordered: list[str] = []
    for _, path in paths:
        with h5py.File(path) as handle:
            names = _unique_names(handle["matrix/features/name"][:])
        if not gene_sets:
            ordered = names
        gene_sets.append(set(names))
    common = [name for name in ordered if all(name in genes for genes in gene_sets)]
    if len(common) < 500:
        raise ValueError(f"only {len(common)} common genes across GSE326201 libraries")

    per_library = max(1, int(max_cells / max(len(paths), 1)))
    adatas: list[ad.AnnData] = []
    var: pd.DataFrame | None = None
    for gsm, path in paths:
        info = meta[meta["sample_id"] == gsm]
        if info.empty:
            raise ValueError(f"no GEO metadata for {gsm}")
        row = info.iloc[0]
        cur = sc.read_10x_h5(path, gex_only=True)
        cur.var_names_make_unique()
        cur = cur[:, common].copy()
        if var is None:
            index = pd.Index(common, dtype=str)
            var = pd.DataFrame(index=index)
            var["gene_ids"] = np.asarray(cur.var.get("gene_ids", index), dtype=object)
            var["mt"] = index.str.startswith("MT-")
            var["ribo"] = index.str.match(r"^RPS[0-9]+$|^RPL[0-9]+$")
        cur.var = var.copy()
        if cur.n_obs > per_library:
            chosen = rng.choice(cur.n_obs, size=per_library, replace=False)
            cur = cur[np.sort(chosen)].copy()
        cur.X = cur.X.astype(np.float32, copy=False)
        cur.layers["counts"] = cur.X
        cur.obs["sample_id"] = gsm
        cur.obs["patient_id"] = str(row.patient_id)
        cur.obs["tissue"] = str(row.tissue)
        cur.obs["diagnosis"] = str(row.diagnosis)
        cur.obs["Type"] = "unknown"
        cur.obs_names = pd.Index([f"{gsm}_{b}" for b in cur.obs_names], dtype=str)
        adatas.append(cur)
        del cur
        gc.collect()

    merged = ad.concat(adatas, join="inner", merge="same", label=None, index_unique=None)
    merged.var_names_make_unique()
    merged.layers["counts"] = merged.X
    del adatas
    gc.collect()
    log = {
        "n_cells": int(merged.n_obs), "n_genes": int(merged.n_vars),
        "n_samples": int(merged.obs["sample_id"].nunique()),
        "n_patients": int(merged.obs["patient_id"].nunique()),
        "per_library_cap": per_library, "seed": seed,
        "tissues": merged.obs["tissue"].value_counts().to_dict(),
    }
    return merged, log
