"""Scientific acceptance tests for P6 (SPEC §9.1) on a synthetic cohort.

These assert the SPEC §9.1 P6 rules directly, not just software behaviour:
no patient crosses train/test, no post-index inputs, whole sites held out,
calibration assessed at each horizon, and missing modalities handled explicitly.
The cohort is generated in-test with a fixed seed -- no real data. The only
numbers produced come from an MLflow run in a tmp dir (never committed).
"""
from __future__ import annotations

import numpy as np
from riskops.experiment import run_experiment
from riskops.models import add_missing_masks
from riskops.splits import (
    assert_no_leakage,
    assert_no_post_index_inputs,
    kfold_patient_indices,
    site_held_out_indices,
)


def test_p6_no_patient_crosses_train_test(hcc_synth):
    df = hcc_synth["features_df"]
    for train_pos, test_pos in kfold_patient_indices(df, k=5, seed=0):
        train, test = df.iloc[train_pos], df.iloc[test_pos]
        assert set(train["patient_id"]).isdisjoint(test["patient_id"])
        assert_no_leakage(train, test, check_site=False)  # raises on any patient leak


def test_p6_no_post_index_inputs(hcc_synth):
    # feature_date <= index_date for every synthetic row -> must not raise.
    assert_no_post_index_inputs(hcc_synth["features_df"])


def test_p6_whole_sites_held_out(hcc_synth):
    df = hcc_synth["features_df"]
    for train_pos, test_pos in site_held_out_indices(df):
        train, test = df.iloc[train_pos], df.iloc[test_pos]
        held = set(test["site_id"])
        assert held and held.isdisjoint(train["site_id"])
        assert_no_leakage(train, test)


def test_p6_missing_modalities_explicit():
    # A modality that is entirely absent for a patient is flagged, not silently
    # imputed (SPEC §5.7, §9.1).
    X = hcc_synth_missing_frame()
    masked = add_missing_masks(X, {"rna": ["rna_1", "rna_2"]})
    assert masked["rna__missing"].isin([0, 1]).all()
    # The patient with no RNA is marked missing.
    assert masked.loc[masked["patient_id"] == "P0", "rna__missing"].iloc[0] == 1


def hcc_synth_missing_frame():
    import pandas as pd

    return pd.DataFrame({
        "patient_id": ["P0", "P1"],
        "rna_1": [np.nan, 1.0],
        "rna_2": [np.nan, 2.0],
    })


def test_p6_calibration_at_each_horizon(hcc_synth, tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", str(tmp_path / "mlruns"))
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    config = {
        "manifest": str(hcc_synth["manifest"]),
        "features": str(hcc_synth["features"]),
        "cohort_id": "SYNTH",
        "split": {"by": "patient", "outer": 3, "inner": 2, "seed": 0},
        "eval": {"horizons": [12, 36, 60], "n_boot": 30},
        "model_card": str(tmp_path / "card.yaml"),
        "oof_output": str(tmp_path / "oof.csv"),
    }
    result = run_experiment(config)
    # Calibration assessed at *each* horizon (SPEC §5.7, §9.1).
    assert set(result["calibration"]) == {12.0, 36.0, 60.0}
    for cal in result["calibration"].values():
        assert cal["n"] > 0
        # slope/intercept may be None only if a horizon has no usable data.
        assert "slope" in cal and "intercept" in cal
    # IPCW Brier at each horizon too.
    assert set(result["ipcw_brier"]) == {12.0, 36.0, 60.0}


def test_p6_c_index_above_chance(hcc_synth, tmp_path, monkeypatch):
    # The synthetic data has real signal; the reference model must beat chance.
    monkeypatch.setenv("MLFLOW_TRACKING_URI", str(tmp_path / "mlruns"))
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    config = {
        "manifest": str(hcc_synth["manifest"]),
        "features": str(hcc_synth["features"]),
        "split": {"by": "patient", "outer": 3, "inner": 2, "seed": 0},
        "eval": {"n_boot": 20},
        "model_card": str(tmp_path / "card.yaml"),
        "oof_output": str(tmp_path / "oof.csv"),
    }
    result = run_experiment(config)
    assert result["c_index"] > 0.5
    # Every reported metric is tied to the logged run (no fabricated numbers).
    assert result["mlflow_run_id"]


def test_p6_site_held_out_headline(hcc_synth, tmp_path, monkeypatch):
    # Site-held-out is the headline protocol (ADR-0005, H4).
    monkeypatch.setenv("MLFLOW_TRACKING_URI", str(tmp_path / "mlruns"))
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    config = {
        "manifest": str(hcc_synth["manifest"]),
        "features": str(hcc_synth["features"]),
        "split": {"by": "site", "seed": 0},
        "eval": {"n_boot": 20, "min_subgroup_patients": 20, "min_subgroup_events": 5},
        "model_card": str(tmp_path / "card_site.yaml"),
        "oof_output": str(tmp_path / "oof_site.csv"),
    }
    result = run_experiment(config)
    assert result["audit"]["n_eligible"] > 0
    assert 0.0 <= result["c_index"] <= 1.0
    # Subgroups below the minimum report "insufficient", never a fabricated value.
    for row in result["subgroups"]:
        if row["n"] < 20 or row["events"] < 5:
            assert row["value"] is None