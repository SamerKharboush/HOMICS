"""Tests for ticket 08 — pseudobulk: exact sums, one patient per row, no cells."""
from __future__ import annotations

import anndata as ad
import numpy as np
import pandas as pd
import pytest
from omicsops.pseudobulk import aggregate as pb
from omicsops.pseudobulk.aggregate import GROUP_COLS


def _make_adata() -> ad.AnnData:
    # 2 patients; P1 has 2 samples (multi-region), P2 has 1.
    # 3 cell types. Small counts so sums are hand-computable.
    genes = ["G1", "G2"]
    rows = [
        # patient, sample, cell_type, [G1, G2]
        ("P1", "S1a", "T", [1, 0]),
        ("P1", "S1a", "T", [2, 0]),
        ("P1", "S1a", "B", [0, 3]),
        ("P1", "S1b", "T", [4, 0]),   # multi-region biopsy, same patient
        ("P2", "S2", "T", [0, 5]),
        ("P2", "S2", "Myeloid", [1, 1]),
    ]
    x = np.array([r[3] for r in rows], dtype=np.float32)
    obs = pd.DataFrame(
        {"patient_id": [r[0] for r in rows], "sample_id": [r[1] for r in rows],
         "cell_type": [r[2] for r in rows]},
        index=[f"c{i}" for i in range(len(rows))],
    )
    adata = ad.AnnData(X=x, obs=obs, var=pd.DataFrame(index=genes))
    adata.layers["counts"] = x.copy()
    return adata


def test_exact_hand_computed_sums():
    adata = _make_adata()
    df = pb.pseudobulk(adata, min_cells=1)
    # P1/S1a/T: 2 cells, G1=1+2=3, G2=0
    row = df[(df.patient_id == "P1") & (df.sample_id == "S1a") & (df.cell_type == "T")]
    assert row[row.gene == "G1"]["total_counts"].iloc[0] == 3.0
    assert row[row.gene == "G2"]["total_counts"].iloc[0] == 0.0
    assert row["n_cells"].iloc[0] == 2
    # P2/S2/Myeloid: G1=1, G2=1
    row2 = df[(df.patient_id == "P2") & (df.cell_type == "Myeloid")]
    assert row2[row2.gene == "G1"]["total_counts"].iloc[0] == 1.0


def test_every_row_one_patient():
    adata = _make_adata()
    df = pb.pseudobulk(adata, min_cells=1)
    assert df["patient_id"].notna().all()
    # each (sample, cell_type) group maps to exactly one patient
    assert (df.groupby(["sample_id", "cell_type"])["patient_id"].nunique() == 1).all()


def test_no_cell_level_rows():
    adata = _make_adata()
    df = pb.pseudobulk(adata, min_cells=1)
    # one row per (patient, sample, cell_type, gene); no per-cell index leaks
    assert "cell" not in df.columns
    assert len(df) == df.groupby(GROUP_COLS + ["gene"]).ngroups


def test_min_cells_drops_small_groups():
    adata = _make_adata()
    df = pb.pseudobulk(adata, min_cells=2)
    # P1/S1a/B has only 1 cell -> dropped
    assert ((df.sample_id == "S1a") & (df.cell_type == "B")).sum() == 0
    # P1/S1a/T has 2 cells -> kept
    assert ((df.sample_id == "S1a") & (df.cell_type == "T")).sum() == 2


def test_multi_region_same_patient():
    adata = _make_adata()
    df = pb.pseudobulk(adata, min_cells=1)
    p1_samples = set(df[df.patient_id == "P1"]["sample_id"])
    assert p1_samples == {"S1a", "S1b"}  # both biopsies under one patient


def test_missing_column_raises():
    adata = _make_adata()
    del adata.obs["patient_id"]
    with pytest.raises(ValueError, match="missing required column"):
        pb.pseudobulk(adata, min_cells=1)