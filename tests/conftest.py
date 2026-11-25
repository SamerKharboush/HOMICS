"""Shared fixtures: tiny synthetic AnnData / DataFrames for unit tests."""
from __future__ import annotations

import gzip
from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def tiny_anndata() -> ad.AnnData:
    """A minimal valid AnnData: 3 cells x 4 genes, raw counts."""
    x = np.array(
        [[1, 0, 2, 0], [0, 3, 0, 1], [2, 2, 0, 0]],
        dtype=np.float32,
    )
    adata = ad.AnnData(
        X=x,
        obs=pd.DataFrame(
            {"sample_id": ["S1", "S1", "S2"], "patient_id": ["P1", "P1", "P2"]},
            index=["c1", "c2", "c3"],
        ),
        var=pd.DataFrame(index=["GENE1", "GENE2", "GENE3", "GENE4"]),
    )
    return adata


@pytest.fixture
def synthetic_cohort() -> pd.DataFrame:
    """Synthetic cohort: HCC + iCCA + unknown across two datasets, paired samples."""
    return pd.DataFrame(
        [
            {"dataset": "GSE151530", "sample_id": "S001", "patient_id": "H08",
             "tissue": "tumour", "diagnosis": "HCC", "source_field": "cancer type"},
            {"dataset": "GSE151530", "sample_id": "S002", "patient_id": "H09",
             "tissue": "adjacent", "diagnosis": "HCC", "source_field": "cancer type"},
            {"dataset": "GSE151530", "sample_id": "S010", "patient_id": "H20",
             "tissue": "tumour", "diagnosis": "iCCA", "source_field": "cancer type"},
            {"dataset": "GSE151530", "sample_id": "S099", "patient_id": "H99",
             "tissue": "other", "diagnosis": "unknown", "source_field": "cancer type"},
        ]
    )


@pytest.fixture
def synthetic_series_matrix() -> str:
    """A tiny GEO series-matrix (targ=gsm) with HCC + iCCA samples."""
    return (
        "^SAMPLE = GSM1\n"
        "!Sample_title = S001\n"
        "!Sample_geo_accession = GSM1\n"
        "!Sample_characteristics_ch1 = cancer type: Hepatocellular carcinoma\n"
        "^SAMPLE = GSM2\n"
        "!Sample_title = S002\n"
        "!Sample_geo_accession = GSM2\n"
        "!Sample_characteristics_ch1 = cancer type: Intrahepatic cholangiocarcinoma\n"
    )


@pytest.fixture
def synthetic_info(tmp_path: Path) -> Path:
    """A tiny Info.txt.gz mapping S_ID -> Sample(patient)."""
    rows = [
        {"S_ID": "S001", "Sample": "H08", "Cell": "AAAC-1", "Type": "T cells"},
        {"S_ID": "S001", "Sample": "H08", "Cell": "AAAC-2", "Type": "TAMs"},
        {"S_ID": "S002", "Sample": "H20", "Cell": "AAAG-1", "Type": "Malignant cells"},
    ]
    df = pd.DataFrame(rows)
    path = tmp_path / "Info.txt.gz"
    with gzip.open(path, "wt", encoding="utf-8", newline="") as fh:
        df.to_csv(fh, sep="\t", index=False)
    return path