"""Stress test (Part D): P6 ``run_experiment`` end-to-end on a synthetic n=600
cohort (3 sites, ~40% events) with MLflow to a tmp dir.

Records wall time + peak memory (tracemalloc), asserts no patient leakage, finite
metrics, and a valid model card. Marked ``stress`` (excluded by default).
"""
from __future__ import annotations

import time
import tracemalloc

import numpy as np
import pandas as pd
import pytest
import yaml
from riskops.experiment import run_experiment
from riskops.splits import assert_no_leakage, kfold_patient_indices

pytestmark = pytest.mark.stress


def _make_cohort(n: int = 600, seed: int = 11) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Synthetic HCC cohort: 3 sites, ~40% events, real survival signal."""
    rng = np.random.default_rng(seed)
    sites = ["SITE_A", "SITE_B", "SITE_C"]
    patient_ids = [f"P{i:04d}" for i in range(n)]
    site_of = {p: sites[i % 3] for i, p in enumerate(patient_ids)}

    latent = rng.normal(size=n)
    age = rng.normal(65, 10, size=n).clip(30, 90)
    rna1 = latent + rng.normal(0, 0.5, size=n)
    rna2 = -latent + rng.normal(0, 0.5, size=n)
    scale = np.exp(-0.6 * latent)
    time = rng.exponential(scale * 30.0) + 1.0
    event = (rng.random(n) < 0.4).astype(int)  # ~40% events

    manifest_rows, feature_rows = [], []
    for i, p in enumerate(patient_ids):
        manifest_rows.append({
            "patient_id": p, "cohort_id": "SYNTH600", "site_id": site_of[p],
            "case_id": f"{p}_case", "image_available": True, "ct_available": True,
            "mri_available": i % 2 == 0, "segmentation_available": i % 3 == 0,
            "clinical_available": True, "transcriptomics_available": i % 4 != 0,
            "diagnosis_date": "2018-01-01", "baseline_image_date": "2018-02-01",
            "index_date": "2018-03-01", "overall_survival_months": round(float(time[i]), 3),
            "overall_survival_event": int(event[i]), "progression_time": None,
            "progression_event": None, "etiology": "HBV", "stage": "B",
            "grade": "G2", "age": round(float(age[i]), 1),
            "sex": "M" if i % 2 == 0 else "F",
        })
        feature_rows.append({
            "patient_id": p, "site_id": site_of[p], "feature_date": "2018-02-15",
            "index_date": "2018-03-01", "overall_survival_months": round(float(time[i]), 3),
            "overall_survival_event": int(event[i]), "age": round(float(age[i]), 1),
            "rna_signature_1": round(float(rna1[i]), 4),
            "rna_signature_2": round(float(rna2[i]), 4),
        })
    return pd.DataFrame(manifest_rows), pd.DataFrame(feature_rows)


def test_p6_n600_end_to_end(tmp_path, monkeypatch):
    manifest, features = _make_cohort(n=600)
    # Sanity: 3 sites, ~40% events.
    assert features["site_id"].nunique() == 3
    assert 0.35 <= features["overall_survival_event"].mean() <= 0.45

    manifest_path = tmp_path / "cohort_manifest.csv"
    features_path = tmp_path / "features.csv"
    manifest.to_csv(manifest_path, index=False)
    features.to_csv(features_path, index=False)

    mlruns = tmp_path / "mlruns"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", str(mlruns))
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")

    config = {
        "manifest": str(manifest_path),
        "features": str(features_path),
        "cohort_id": "SYNTH600",
        "split": {"by": "patient", "outer": 5, "inner": 3, "seed": 0},
        "eval": {"horizons": [12, 36, 60], "n_boot": 50},
        "model_card": str(tmp_path / "card.yaml"),
        "oof_output": str(tmp_path / "oof.csv"),
    }

    tracemalloc.start()
    start = time.time()
    result = run_experiment(config)
    wall = time.time() - start
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # No patient crosses train/test in any fold.
    df = features
    for train_pos, test_pos in kfold_patient_indices(df, k=5, seed=0):
        train, test = df.iloc[train_pos], df.iloc[test_pos]
        assert set(train["patient_id"]).isdisjoint(test["patient_id"])
        assert_no_leakage(train, test, check_site=False)

    # Finite metrics.
    assert np.isfinite(result["c_index"])
    assert result["mlflow_run_id"]
    for h, v in result["ipcw_brier"].items():
        assert np.isfinite(v), (h, v)
    for _h, cal in result["calibration"].items():
        assert cal["n"] > 0

    # Valid model card: parses, carries the run id, research-only disclaimer.
    card = yaml.safe_load((tmp_path / "card.yaml").read_text(encoding="utf-8"))
    assert card["engine"] == "P6"
    assert card["research_only_disclaimer"]
    assert all(m["mlflow_run_id"] == result["mlflow_run_id"] for m in card["metrics"])

    print(f"P6 n=600: wall={wall:.1f}s peak_traced={peak / 1e6:.1f}MB "
          f"c_index={result['c_index']:.3f} n_scored={result['n_scored']}")