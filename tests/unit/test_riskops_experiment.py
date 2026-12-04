"""Unit tests for the MLflow-logged nested-CV experiment + model card."""
from __future__ import annotations

import yaml
from riskops.experiment import run_experiment
from riskops.ladder import LadderArm, load_ladder


def test_ladder_ids():
    arms = load_ladder()
    assert [a.id for a in arms] == ["I01", "I02", "I03", "I04", "I05"]
    assert all(isinstance(a, LadderArm) for a in arms)
    assert arms[4].feature_sets == ["clinical", "radiomics", "imaging_dl"]


def test_run_experiment_logs_and_writes_card(hcc_synth, tmp_path, monkeypatch):
    tracking = tmp_path / "mlruns"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", str(tracking))
    # The file-store opt-out is the caller's responsibility (not library code).
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    # Keep the run id deterministic-ish and avoid external calls.
    config = {
        "manifest": str(hcc_synth["manifest"]),
        "features": str(hcc_synth["features"]),
        "cohort_id": "SYNTH",
        "split": {"by": "patient", "outer": 3, "inner": 2, "seed": 0},
        "eval": {"horizons": [12, 24, 36], "n_boot": 50,
                 "min_subgroup_patients": 20, "min_subgroup_events": 5},
        "model": {"penaliser_candidates": [0.1, 1.0]},
        "model_card": str(tmp_path / "card.yaml"),
        "oof_output": str(tmp_path / "oof.csv"),
        "experiment_name": "p6-test",
    }
    result = run_experiment(config, tracking_uri=str(tracking))

    # A real MLflow run id was produced and logged under the tmp tracking URI.
    assert result["mlflow_run_id"]
    assert tracking.exists()
    assert 0.0 <= result["c_index"] <= 1.0
    assert result["n_scored"] > 0
    assert set(result["ipcw_brier"]) == {12.0, 24.0, 36.0}

    # Model card exists, is valid, and every metric carries the run id.
    card = yaml.safe_load((tmp_path / "card.yaml").read_text(encoding="utf-8"))
    assert card["engine"] == "P6"
    assert card["split_protocol"] == "patient"
    assert card["dataset_checksum"]
    for metric in card["metrics"]:
        assert metric["mlflow_run_id"] == result["mlflow_run_id"]
        assert metric.get("citation") is None
    assert card["research_only_disclaimer"].startswith("Research and decision support")


def test_run_experiment_default_tracking(tmp_path, hcc_synth, monkeypatch):
    # No env var -> defaults to ./mlruns relative to cwd; redirect cwd to tmp.
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    monkeypatch.chdir(tmp_path)
    config = {
        "manifest": str(hcc_synth["manifest"]),
        "features": str(hcc_synth["features"]),
        "split": {"by": "patient", "outer": 3, "inner": 2, "seed": 1},
        "eval": {"n_boot": 20},
        "model_card": str(tmp_path / "card2.yaml"),
        "oof_output": str(tmp_path / "oof2.csv"),
    }
    result = run_experiment(config)
    assert result["mlflow_run_id"]
    assert (tmp_path / "mlruns").exists()