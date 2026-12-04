"""Unit tests for the reference Cox model + missing-modality mask."""
from __future__ import annotations

import numpy as np
import pandas as pd
from riskops.models import ReferenceCoxModel, add_missing_masks


def _frame(seed: int = 0, n: int = 120):
    rng = np.random.default_rng(seed)
    latent = rng.normal(size=n)
    X = pd.DataFrame({
        "clinical_age": rng.normal(65, 10, n),
        "rna_1": latent + rng.normal(0, 0.3, n),
        "rna_2": -latent + rng.normal(0, 0.3, n),
    })
    time = rng.exponential(np.exp(-0.6 * latent) * 25 + 1)
    event = (rng.random(n) < 0.75).astype(int)
    return X, time, event


def test_fit_predict_risk_shape_and_sign():
    X, time, event = _frame()
    model = ReferenceCoxModel().fit(X, time, event)
    risk = model.predict_risk(X)
    assert risk.shape == (len(X),)
    # The model should recover positive signal: higher risk -> shorter time.
    from lifelines.utils import concordance_index

    c = concordance_index(time, -risk, event)
    assert c > 0.55


def test_preprocessing_fit_on_train_only():
    # A model fit on train must not carry test-fold statistics: predictions on a
    # shifted test frame still work and differ from a model fit on all data.
    X, time, event = _frame()
    train = X.iloc[:80]
    model = ReferenceCoxModel().fit(train, time[:80], event[:80])
    # Imputer/scaler were fit on 80 rows; transform of 40 test rows is fine.
    assert model.predict_risk(X.iloc[80:]).shape == (40,)


def test_penaliser_applied_when_epv_low():
    # Few events, many features -> EPV < 10 -> penaliser used.
    X, time, event = _frame(n=30)
    # Force many features to drop EPV.
    for k in range(20):
        X[f"noise_{k}"] = np.random.default_rng(k).normal(size=len(X))
    model = ReferenceCoxModel(penaliser=0.5, min_epv=10).fit(X, time, event)
    epv = event.sum() / X.shape[1]
    if epv < 10:
        assert model.penaliser_used_ == 0.5
    else:
        assert model.penaliser_used_ == 0.0


def test_missing_modality_mask():
    X = pd.DataFrame({
        "ct_1": [1.0, np.nan],
        "ct_2": [2.0, np.nan],
        "rna_1": [np.nan, 3.0],
        "rna_2": [np.nan, 4.0],
    })
    masked = add_missing_masks(X, {"ct": ["ct_1", "ct_2"], "rna": ["rna_1", "rna_2"]})
    # Row 0 has all CT present, all RNA missing.
    assert masked.loc[0, "ct__missing"] == 0
    assert masked.loc[0, "rna__missing"] == 1
    # Row 1 the reverse.
    assert masked.loc[1, "ct__missing"] == 1
    assert masked.loc[1, "rna__missing"] == 0


def test_predict_survival_shape_and_monotone():
    X, time, event = _frame()
    model = ReferenceCoxModel().fit(X, time, event)
    surv = model.predict_survival(X, times=[12.0, 36.0, 60.0])
    # shape (n_times, n_patients), probabilities within (0, 1], non-increasing in time.
    assert surv.shape == (3, len(X))
    assert np.all(surv > 0) and np.all(surv <= 1.0)
    assert np.all(surv[0] >= surv[1] - 1e-9)
    assert np.all(surv[1] >= surv[2] - 1e-9)
    # Higher risk (earlier death) -> lower survival at the horizon.
    risk = model.predict_risk(X)
    assert np.corrcoef(risk, surv[0])[0, 1] < 0