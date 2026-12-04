"""Survival metrics with IPCW and patient-level bootstrap (SPEC §5.5, addendum §8.4).

C-index (Harrell), Uno's C at a horizon, time-dependent AUC, IPCW Brier at
12/36/60 months, calibration slope/intercept at a horizon, patient-level
bootstrap 95% CIs, and a subgroup table that reports ``"insufficient"`` below the
DESIGN PARAMETER minimum group size / event count.

Conventions (addendum §8.4): ``risk`` is a hazard score -- **higher = higher
hazard / shorter survival**. C-index helpers negate it internally because
lifelines expects higher score = longer survival. IPCW uses the censoring
survival estimate ``G(t)`` (Graf et al. 1999). All thresholds live in
``configs/hcc_risk/eval.yaml``; nothing here is a result.
"""
from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
from lifelines import KaplanMeierFitter
from lifelines.utils import concordance_index
from sksurv.metrics import concordance_index_ipcw, cumulative_dynamic_auc
from sksurv.util import Surv

# DESIGN PARAMETERS (mirrored in configs/hcc_risk/eval.yaml) -- never results.
DEFAULT_HORIZONS_MONTHS = (12.0, 36.0, 60.0)
DEFAULT_N_BOOT = 1000
MIN_SUBGROUP_PATIENTS = 20
MIN_SUBGROUP_EVENTS = 5


def _check(time: np.ndarray, event: np.ndarray, risk: np.ndarray) -> None:
    if not (len(time) == len(event) == len(risk)):
        raise ValueError("time, event and risk must have equal length")
    if not np.all(np.isin(event, (0, 1))):
        raise ValueError("event must be 0/1")


def harrell_c_index(time: np.ndarray, event: np.ndarray, risk: np.ndarray) -> float:
    """Harrell's C-index. ``risk`` higher = higher hazard (negated for lifelines)."""
    time, event, risk = map(np.asarray, (time, event, risk))
    _check(time, event, risk)
    return float(concordance_index(time, -risk, event))


def uno_c_at(time: np.ndarray, event: np.ndarray, risk: np.ndarray,
             horizon: float) -> float:
    """Uno's time-dependent C at ``horizon`` (IPCW, censoring-adjusted)."""
    time, event, risk = map(np.asarray, (time, event, risk))
    _check(time, event, risk)
    y = Surv.from_arrays(event.astype(bool), time)
    result = concordance_index_ipcw(y, y, risk, tau=float(horizon))
    return float(result[0])


def time_dependent_auc(time: np.ndarray, event: np.ndarray, risk: np.ndarray,
                       horizons: tuple[float, ...] = DEFAULT_HORIZONS_MONTHS) -> dict:
    """Cumulative/dynamic time-dependent AUC at each horizon (sksurv)."""
    time, event, risk = map(np.asarray, (time, event, risk))
    _check(time, event, risk)
    y = Surv.from_arrays(event.astype(bool), time)
    times = np.asarray(horizons, dtype=float)
    auc, _ = cumulative_dynamic_auc(y, y, risk, times)
    return {float(h): float(a) for h, a in zip(times, auc, strict=True)}


def _censoring_survival(time: np.ndarray, event: np.ndarray) -> Callable[[np.ndarray], np.ndarray]:
    """KM estimate of the censoring survival ``G(t)`` (event = 1 - observed event)."""
    kmf = KaplanMeierFitter()
    kmf.fit(time, event_observed=(1 - event))
    return lambda t: np.clip(np.asarray(kmf.predict(t)).reshape(-1), 1e-6, 1.0)


def ipcw_brier(time: np.ndarray, event: np.ndarray, pred_survival: np.ndarray,
               horizon: float) -> float:
    """IPCW Brier score at ``horizon`` (Graf et al. 1999).

    ``pred_survival`` is the predicted P(T &gt; horizon) per patient (higher = lower
    risk). Censoring weights come from the KM censoring distribution ``G``.
    """
    time, event, pred_survival = map(np.asarray, (time, event, pred_survival))
    _check(time, event, np.zeros_like(time))
    g_t = _censoring_survival(time, event)
    g_at_horizon = float(g_t(np.array([horizon]))[0])

    event_by = (time <= horizon) & (event == 1)
    still_at_risk = time > horizon
    # IPCW weights: 1/G(t_i-) for events before horizon, 1/G(horizon) for survivors.
    weights = np.zeros_like(time, dtype=float)
    weights[event_by] = 1.0 / g_t(time[event_by])
    weights[still_at_risk] = 1.0 / g_at_horizon
    # Subjects censored before the horizon contribute nothing.
    squared = (1.0 - pred_survival) ** 2
    numerator = np.sum(weights * squared)
    denominator = np.sum(weights)
    return float(numerator / denominator) if denominator > 0 else float("nan")


def _offset_intercept(y: np.ndarray, offset: np.ndarray,
                      weights: np.ndarray | None = None) -> float:
    """Calibration-in-the-large intercept: ``logit(y) = offset + c`` (intercept only).

    Uses a statsmodels GLM with an offset when available (unweighted), else a small
    Newton solver (also used for IPCW-weighted fits).
    """
    if weights is None and offset.size:
        try:
            import statsmodels.api as sm

            design = np.ones((offset.size, 1))
            res = sm.GLM(y, design, family=sm.families.Binomial(),
                         offset=offset).fit()
            return float(res.params[0])
        except Exception:  # noqa: BLE001 - fall back to the Newton solver
            pass
    w = np.ones_like(y, dtype=float) if weights is None else np.asarray(weights, float)
    c = 0.0
    for _ in range(100):
        eta = offset + c
        mu = 1.0 / (1.0 + np.exp(-eta))
        grad = float(np.sum(w * (y - mu)))
        hess = float(np.sum(w * mu * (1.0 - mu)))
        if hess < 1e-12:
            break
        step = grad / hess
        c += step
        if abs(step) < 1e-10:
            break
    return float(c)


def calibration_at_horizon(
    time: np.ndarray,
    event: np.ndarray,
    pred_prob: np.ndarray,
    horizon: float,
    weights: np.ndarray | None = None,
) -> dict:
    """Calibration slope + intercept at ``horizon`` (logistic recalibration).

    ``pred_prob`` is the predicted **event probability** at the horizon,
    ``p = 1 - S(horizon|x)`` (clipped to ``[1e-6, 1-1e-6]``); the predictor is
    ``logit(p)``. The binary outcome is ``y = 1`` when the event occurred at or
    before the horizon. **Usable** subjects are those with an event by the horizon
    OR event-free follow-up beyond it; subjects censored *before* the horizon are
    excluded (their outcome is unknown).

    Reported:
      * ``slope`` -- coefficient of ``logit(y) ~ logit(p)`` (1 = calibrated spread);
      * ``intercept`` -- calibration-in-the-large from ``logit(y) ~ offset(logit p)``
        (0 = calibrated overall).

    Excluding censored-before-horizon subjects is a simplification versus an
    IPCW-weighted calibration. Pass ``weights`` (e.g. the same censoring KM weights
    as :func:`ipcw_brier`) for the IPCW-weighted variant; both fits then use them.
    """
    from sklearn.linear_model import LogisticRegression

    time, event, pred_prob = map(np.asarray, (time, event, pred_prob))
    _check(time, event, pred_prob)
    event_by = (event == 1) & (time <= horizon)
    usable = event_by | (time > horizon)  # exclude censored-before-horizon
    y = event_by.astype(int)
    p = np.clip(pred_prob, 1e-6, 1.0 - 1e-6)
    logit_p = np.log(p / (1.0 - p))
    if usable.sum() < 3 or len(np.unique(y[usable])) < 2:
        return {"slope": None, "intercept": None, "n": int(usable.sum())}

    w = None if weights is None else np.asarray(weights, dtype=float)[usable]
    lr = LogisticRegression(C=1e6, solver="lbfgs")
    lr.fit(logit_p[usable].reshape(-1, 1), y[usable], sample_weight=w)
    slope = float(lr.coef_[0, 0])
    intercept = _offset_intercept(y[usable], logit_p[usable], w)
    return {"slope": slope, "intercept": intercept, "n": int(usable.sum())}


def patient_bootstrap_ci(
    df: pd.DataFrame,
    metric_fn: Callable[[pd.DataFrame], float],
    n_boot: int = DEFAULT_N_BOOT,
    seed: int = 0,
    alpha: float = 0.05,
) -> dict:
    """Patient-level bootstrap 95% CI for ``metric_fn`` over a per-patient frame.

    Patients are resampled with replacement; every row of a drawn patient is kept
    together, so the bootstrap never splits a patient. Returns
    ``{"point", "low", "high", "n_boot"}``.
    """
    patients = df["patient_id"].dropna().unique()
    groups = {p: df[df["patient_id"] == p] for p in patients}
    rng = np.random.default_rng(seed)
    point = float(metric_fn(df))
    stats: list[float] = []
    for _ in range(n_boot):
        drawn = rng.choice(patients, size=len(patients), replace=True)
        sample = pd.concat([groups[p] for p in drawn], ignore_index=True)
        try:
            stats.append(float(metric_fn(sample)))
        except (ValueError, FloatingPointError):
            continue
    if not stats:
        return {"point": point, "low": None, "high": None, "n_boot": n_boot}
    low, high = np.percentile(stats, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    return {"point": point, "low": float(low), "high": float(high), "n_boot": n_boot}


def subgroup_table(
    df: pd.DataFrame,
    metric_fn: Callable[[pd.DataFrame], float],
    group_col: str = "site_id",
    min_patients: int = MIN_SUBGROUP_PATIENTS,
    min_events: int = MIN_SUBGROUP_EVENTS,
) -> list[dict]:
    """Per-subgroup metric with a minimum-size gate (addendum §8.4).

    A subgroup with fewer than ``min_patients`` patients **or** fewer than
    ``min_events`` events reports ``value=None, reason="insufficient"``.
    """
    rows: list[dict] = []
    for name, part in df.groupby(group_col, dropna=False):
        n = part["patient_id"].nunique()
        events = int(part["event"].sum())
        if n < min_patients or events < min_events:
            rows.append({"name": str(name), "n": int(n), "events": events,
                         "value": None, "reason": "insufficient"})
            continue
        rows.append({"name": str(name), "n": int(n), "events": events,
                     "value": float(metric_fn(part)), "reason": None})
    return rows