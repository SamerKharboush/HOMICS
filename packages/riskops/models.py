"""Reference Cox PH model for P6 (addendum §8.4).

The reference is **Cox proportional hazards on clinical + RNA signatures**; the
fusion head is a challenger, not the reference. Preprocessing (median impute +
standard scale) is fit on the **training fold only** inside the model, so nothing
from the test fold leaks. When events-per-variable &lt; 10 (DESIGN PARAMETER) the
Cox fit is **penalised** (ridge) to control variance.

Missing-modality mask convention
--------------------------------
For each declared modality group, a binary ``&lt;group&gt;__missing`` column is added:
``1`` when *every* raw feature in that group is missing for the patient, else ``0``.
The mask makes missingness explicit to the model (SPEC §5.7, §9.1 "missing
modalities explicitly handled") instead of silently imputing it away. Imputation
still runs for the raw values; the mask carries the "was it absent" signal.

``risk`` from :meth:`ReferenceCoxModel.predict_risk` is the linear predictor
(log hazard ratio): **higher = higher hazard / shorter survival**.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from lifelines import CoxPHFitter
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

# DESIGN PARAMETER (configs/hcc_risk/eval.yaml): events-per-variable threshold.
MIN_EVENTS_PER_VARIABLE = 10
# Ridge penaliser applied when EPV < threshold (DESIGN PARAMETER).
DEFAULT_PENALISER = 0.1


def add_missing_masks(
    X: pd.DataFrame,
    modality_groups: dict[str, list[str]],
) -> pd.DataFrame:
    """Append a ``<group>__missing`` indicator per modality group (see module doc)."""
    X = X.copy()
    for group, columns in modality_groups.items():
        present = [c for c in columns if c in X.columns]
        if not present:
            continue
        X[f"{group}__missing"] = X[present].isna().all(axis=1).astype(int)
    return X


class ReferenceCoxModel:
    """Penalised-when-needed Cox PH with train-only preprocessing."""

    def __init__(self, penaliser: float = DEFAULT_PENALISER,
                 min_epv: int = MIN_EVENTS_PER_VARIABLE) -> None:
        self.penaliser = penaliser
        self.min_epv = min_epv
        self.preprocess_: Pipeline | None = None
        self.cox_: CoxPHFitter | None = None
        self.feature_names_: list[str] = []
        self.penaliser_used_: float = 0.0

    def fit(self, X: pd.DataFrame, time: np.ndarray, event: np.ndarray) -> ReferenceCoxModel:
        X = pd.DataFrame(X)
        self.feature_names_ = list(X.columns)
        self.preprocess_ = Pipeline([
            ("impute", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
        ])
        Xt = self.preprocess_.fit_transform(X)
        Xt = pd.DataFrame(Xt, columns=self.feature_names_)

        n_events = int(np.sum(event))
        epv = n_events / max(len(self.feature_names_), 1)
        self.penaliser_used_ = self.penaliser if epv < self.min_epv else 0.0

        data = Xt.copy()
        data["__time"] = np.asarray(time, dtype=float)
        data["__event"] = np.asarray(event, dtype=int)
        self.cox_ = CoxPHFitter(penalizer=self.penaliser_used_)
        self.cox_.fit(data, duration_col="__time", event_col="__event")
        return self

    def predict_risk(self, X: pd.DataFrame) -> np.ndarray:
        """Linear predictor (log hazard ratio) per patient; higher = higher risk."""
        if self.cox_ is None or self.preprocess_ is None:
            raise RuntimeError("model is not fitted")
        Xt = self.preprocess_.transform(pd.DataFrame(X))
        Xt = pd.DataFrame(Xt, columns=self.feature_names_)
        return self.cox_.predict_log_partial_hazard(Xt).to_numpy().reshape(-1)

    def predict_survival(self, X: pd.DataFrame, times) -> np.ndarray:
        """Survival probability ``S(t|x) = S0(t)^exp(lp)`` per patient and time.

        ``times`` is a scalar or 1-D sequence of horizons. Returns an array of
        shape ``(len(times), n_patients)``: entry ``[i, j]`` is ``S(times[i] | x_j)``.
        The baseline survival ``S0`` and the preprocessing are fit on the training
        fold only, so this never sees test-fold statistics.
        """
        if self.cox_ is None or self.preprocess_ is None:
            raise RuntimeError("model is not fitted")
        Xt = self.preprocess_.transform(pd.DataFrame(X))
        Xt = pd.DataFrame(Xt, columns=self.feature_names_)
        times = np.atleast_1d(np.asarray(times, dtype=float))
        surv = self.cox_.predict_survival_function(Xt, times=times)
        return surv.to_numpy().reshape(len(times), -1)