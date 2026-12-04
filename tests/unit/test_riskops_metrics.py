"""Unit tests for survival metrics, IPCW Brier, bootstrap CI, subgroups."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from lifelines.utils import concordance_index
from riskops import metrics as mt


def _data(seed: int = 0, n: int = 120):
    rng = np.random.default_rng(seed)
    risk = rng.normal(size=n)
    time = rng.exponential(np.exp(-0.5 * risk) * 20 + 1)
    event = (rng.random(n) < 0.7).astype(int)
    return time, event, risk


def test_harrell_c_index_matches_lifelines():
    time, event, risk = _data()
    # risk higher = higher hazard; lifelines wants higher score = longer survival.
    expected = concordance_index(time, -risk, event)
    assert mt.harrell_c_index(time, event, risk) == pytest.approx(expected, rel=1e-9)


def test_uno_c_in_range():
    time, event, risk = _data()
    c = mt.uno_c_at(time, event, risk, horizon=12.0)
    assert 0.0 <= c <= 1.0


def test_time_dependent_auc_keys():
    time, event, risk = _data()
    auc = mt.time_dependent_auc(time, event, risk, (12.0, 36.0, 60.0))
    assert set(auc) == {12.0, 36.0, 60.0}
    assert all(0.0 <= v <= 1.0 for v in auc.values())


def test_ipcw_brier_in_range():
    time, event, risk = _data()
    prob = 1.0 / (1.0 + np.exp(risk - risk.mean()))
    b = mt.ipcw_brier(time, event, prob, horizon=12.0)
    assert 0.0 <= b <= 1.0


def test_calibration_at_horizon_returns_slope_intercept():
    time, event, risk = _data()
    # pred_prob is a probability; a monotone map of the risk score is fine here.
    prob = 1.0 / (1.0 + np.exp(-(risk - risk.mean())))
    cal = mt.calibration_at_horizon(time, event, prob, horizon=12.0)
    assert "slope" in cal and "intercept" in cal
    assert cal["n"] > 0


def test_calibration_perfectly_calibrated_recovers_slope1_intercept0():
    # Simulate event times from a known exponential model and pass the TRUE
    # event probabilities at the horizon; a large n must recover slope~1, int~0.
    rng = np.random.default_rng(42)
    n = 20000
    horizon = 12.0
    rate = rng.uniform(0.01, 0.2, size=n)          # per-subject hazard
    time = rng.exponential(1.0 / rate)             # true event times
    censor = rng.uniform(horizon + 1, horizon + 50, size=n)  # all beyond horizon
    time = np.minimum(time, censor)
    event = (time <= horizon).astype(int)          # event by horizon (no early censor)
    true_prob = 1.0 - np.exp(-rate * horizon)      # TRUE P(T <= horizon)
    cal = mt.calibration_at_horizon(time, event, true_prob, horizon=horizon)
    assert cal["slope"] == pytest.approx(1.0, abs=0.1)
    assert cal["intercept"] == pytest.approx(0.0, abs=0.1)


def test_calibration_excludes_censored_before_horizon():
    # A subject censored before the horizon has unknown outcome -> excluded.
    horizon = 12.0
    time = np.array([5.0, 24.0, 6.0])
    event = np.array([0, 0, 1])   # 0: censored pre-horizon, 1: event-free beyond, 2: event
    prob = np.array([0.3, 0.2, 0.7])
    cal = mt.calibration_at_horizon(time, event, prob, horizon=horizon)
    # Only the beyond-horizon (event-free) and the event-by-horizon subjects count.
    assert cal["n"] == 2


def test_calibration_includes_event_free_beyond_horizon():
    horizon = 12.0
    # Event-free subject followed beyond the horizon is usable (y=0).
    time = np.array([24.0, 36.0])
    event = np.array([0, 0])
    prob = np.array([0.2, 0.3])
    cal = mt.calibration_at_horizon(time, event, prob, horizon=horizon)
    assert cal["n"] == 2


def test_calibration_ipcw_weighted_variant_runs():
    time, event, risk = _data()
    prob = 1.0 / (1.0 + np.exp(-(risk - risk.mean())))
    w = np.ones_like(time)
    cal = mt.calibration_at_horizon(time, event, prob, horizon=12.0, weights=w)
    assert "slope" in cal and "intercept" in cal


def test_patient_bootstrap_ci_brackets_point():
    time, event, risk = _data()
    df = pd.DataFrame({"patient_id": [f"P{i}" for i in range(len(time))],
                       "time": time, "event": event, "risk": risk})
    ci = mt.patient_bootstrap_ci(
        df, lambda d: mt.harrell_c_index(d["time"], d["event"], d["risk"]),
        n_boot=200, seed=0)
    assert ci["low"] <= ci["point"] <= ci["high"]
    assert ci["n_boot"] == 200


def test_subgroup_table_insufficient_below_min():
    df = pd.DataFrame({
        "patient_id": ["P1", "P2", "P3"],
        "site_id": ["A", "A", "B"],
        "time": [5.0, 6.0, 7.0],
        "event": [1, 0, 1],
        "risk": [0.1, 0.2, 0.3],
    })
    table = mt.subgroup_table(
        df, lambda d: mt.harrell_c_index(d["time"], d["event"], d["risk"]),
        group_col="site_id", min_patients=20, min_events=5)
    assert all(row["reason"] == "insufficient" for row in table)
    assert all(row["value"] is None for row in table)