"""Shared fixtures: tiny synthetic AnnData / DataFrames for unit tests."""
from __future__ import annotations

import gzip
from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


_PROTECTED_DIRS = ("outputs", "data", "mlruns")


def _snapshot_protected() -> dict[str, tuple[int, int]]:
    """(size, mtime_ns) of every file under the real-data and tracking dirs."""
    snap: dict[str, tuple[int, int]] = {}
    for name in _PROTECTED_DIRS:
        root = REPO_ROOT / name
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.is_file():
                st = path.stat()
                snap[str(path.relative_to(REPO_ROOT))] = (st.st_size, st.st_mtime_ns)
    return snap


@pytest.fixture(autouse=True, scope="session")
def _guard_protected_dirs():
    """Fail the session if any test created, changed or deleted a file under
    outputs/, data/ or mlruns/ — tests must only read real artifacts."""
    before = _snapshot_protected()
    yield
    after = _snapshot_protected()
    changed = sorted(
        k for k in before.keys() | after.keys() if before.get(k) != after.get(k)
    )
    if changed:
        pytest.fail(
            "tests modified protected real-data paths: " + ", ".join(changed[:20]),
            pytrace=False,
        )


@pytest.fixture(autouse=True)
def _isolate_mlflow(tmp_path, monkeypatch):
    """Keep MLflow runs and the run manifest out of the repo during tests.

    Handlers log to MLflow (item 4); without this, tests would write ``./mlruns``
    and ``outputs/.../run_manifest.json``. Subprocess (e2e) tests inherit these
    via ``dict(os.environ)``.
    """
    monkeypatch.setenv("MLFLOW_TRACKING_URI", str(tmp_path / "mlruns"))
    monkeypatch.setenv("HEPATO_RUN_MANIFEST", str(tmp_path / "run_manifest.json"))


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


def make_hcc_cohort(n: int = 90, seed: int = 7) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Synthetic HCC cohort: a SPEC §2.1 manifest + a matching feature table.

    Fixed seed, no real data. Survival time is exponential with a hazard that
    depends on a latent risk score, so a correctly-fit Cox model has signal.
    ``feature_date`` is always <= ``index_date`` (no post-index inputs).
    """
    rng = np.random.default_rng(seed)
    sites = ["SITE_A", "SITE_B", "SITE_C"]
    patient_ids = [f"P{i:03d}" for i in range(n)]
    site_of = {p: sites[i % 3] for i, p in enumerate(patient_ids)}

    latent = rng.normal(size=n)
    age = rng.normal(65, 10, size=n).clip(30, 90)
    rna1 = latent + rng.normal(0, 0.5, size=n)
    rna2 = -latent + rng.normal(0, 0.5, size=n)
    # Higher latent -> higher hazard -> shorter survival.
    scale = np.exp(-0.6 * latent)
    time = rng.exponential(scale * 30.0) + 1.0
    event = (rng.random(n) < 0.7).astype(int)

    manifest_rows = []
    feature_rows = []
    for i, p in enumerate(patient_ids):
        diag = "2018-01-01"
        baseline = "2018-02-01"
        index = "2018-03-01"
        fdate = "2018-02-15"  # between baseline and index -> not post-index
        manifest_rows.append({
            "patient_id": p, "cohort_id": "SYNTH", "site_id": site_of[p],
            "case_id": f"{p}_case", "image_available": True, "ct_available": True,
            "mri_available": i % 2 == 0, "segmentation_available": i % 3 == 0,
            "clinical_available": True, "transcriptomics_available": i % 4 != 0,
            "diagnosis_date": diag, "baseline_image_date": baseline,
            "index_date": index, "overall_survival_months": round(float(time[i]), 3),
            "overall_survival_event": int(event[i]), "progression_time": None,
            "progression_event": None, "etiology": "HBV", "stage": "B",
            "grade": "G2", "age": round(float(age[i]), 1),
            "sex": "M" if i % 2 == 0 else "F",
        })
        feature_rows.append({
            "patient_id": p, "site_id": site_of[p], "feature_date": fdate,
            "index_date": index, "overall_survival_months": round(float(time[i]), 3),
            "overall_survival_event": int(event[i]),
            "age": round(float(age[i]), 1), "rna_signature_1": round(float(rna1[i]), 4),
            "rna_signature_2": round(float(rna2[i]), 4),
        })
    return pd.DataFrame(manifest_rows), pd.DataFrame(feature_rows)


@pytest.fixture
def hcc_synth(tmp_path: Path) -> dict:
    """Paths to a synthetic manifest + feature table written under tmp_path."""
    manifest, features = make_hcc_cohort()
    manifest_path = tmp_path / "cohort_manifest.csv"
    features_path = tmp_path / "features.csv"
    manifest.to_csv(manifest_path, index=False)
    features.to_csv(features_path, index=False)
    return {"manifest": manifest_path, "features": features_path,
            "manifest_df": manifest, "features_df": features}