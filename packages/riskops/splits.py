"""Patient- and site-level splits with leakage guards (SPEC §5.6, ADR-0005).

All splitting is **patient-level or site-level**; cells/slices from one patient
never cross train/test, and site-held-out validation excludes whole sites from
fitting. Splits are deterministic given ``seed``. ``assert_no_leakage`` raises on
any shared patient or site; ``assert_no_post_index_inputs`` raises when a feature
table carries a ``feature_date`` after the patient's ``index_date`` (addendum
§8.4: time origin = ``index_date``, no post-index inputs).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

Index = np.ndarray


def _patient_array(df: pd.DataFrame) -> np.ndarray:
    return df["patient_id"].to_numpy()


def kfold_patient_indices(df: pd.DataFrame, k: int, seed: int = 0) -> list[tuple[Index, Index]]:
    """Patient-level K-fold. Returns ``(train_pos, test_pos)`` positional arrays.

    Every patient's rows stay together in one fold (whole-patient holdout).
    """
    patients = np.sort(df["patient_id"].unique())
    if k < 2 or k > len(patients):
        raise ValueError(f"k must be in [2, {len(patients)}] for {len(patients)} patients")
    rng = np.random.default_rng(seed)
    shuffled = patients.copy()
    rng.shuffle(shuffled)
    folds = np.array_split(shuffled, k)

    patient_to_pos = {p: np.flatnonzero(_patient_array(df) == p) for p in patients}
    splits: list[tuple[Index, Index]] = []
    for held in folds:
        held_set = set(held.tolist())
        if len(held):
            test_pos = np.concatenate([patient_to_pos[p] for p in held])
        else:
            test_pos = np.array([], int)
        train_mask = ~df["patient_id"].isin(held_set).to_numpy()
        train_pos = np.flatnonzero(train_mask)
        splits.append((train_pos, test_pos))
    return splits


def site_held_out_indices(df: pd.DataFrame) -> list[tuple[Index, Index]]:
    """Leave-one-site-out. Whole sites are excluded from fitting (ADR-0005)."""
    if "site_id" not in df.columns:
        raise ValueError("site-held-out split requires a site_id column")
    sites = np.sort(df["site_id"].dropna().unique())
    splits: list[tuple[Index, Index]] = []
    for site in sites:
        test_mask = (df["site_id"] == site).to_numpy()
        splits.append((np.flatnonzero(~test_mask), np.flatnonzero(test_mask)))
    return splits


def nested_cv_indices(
    df: pd.DataFrame,
    outer: int = 5,
    inner: int = 3,
    seed: int = 0,
    by: str = "patient",
) -> list[dict]:
    """Nested CV: outer patient/site holdout, inner splits for tuning.

    Returns one dict per outer fold:
    ``{"train", "test", "inner": [(train_pos, test_pos), ...]}``. Inner splits are
    drawn **within the outer train only**, so no test patient/site leaks into
    tuning. ``by="site"`` uses leave-one-site-out as the outer loop.
    """
    if by == "patient":
        outer_splits = kfold_patient_indices(df, outer, seed=seed)
    elif by == "site":
        outer_splits = site_held_out_indices(df)
    else:
        raise ValueError("by must be 'patient' or 'site'")

    result: list[dict] = []
    for fold_no, (train_pos, test_pos) in enumerate(outer_splits):
        outer_train = df.iloc[train_pos].reset_index(drop=True)
        inner_splits = kfold_patient_indices(outer_train, inner, seed=seed + fold_no + 1)
        # Map inner positions back to the outer-train frame's positional space.
        inner_mapped = [(tr, te) for tr, te in inner_splits]
        result.append({"train": train_pos, "test": test_pos, "inner": inner_mapped,
                       "outer_train_frame": outer_train})
    return result


def assert_no_leakage(train: pd.DataFrame, test: pd.DataFrame,
                      check_site: bool = True) -> None:
    """Raise if any patient (and, by default, site) appears in both train and test.

    Patient-level splits legitimately share sites across folds, so pass
    ``check_site=False`` there; site-held-out validation keeps the default
    ``check_site=True`` so whole sites are excluded from fitting (ADR-0005).
    """
    columns = ["patient_id", "site_id"] if check_site else ["patient_id"]
    for column in columns:
        if column not in train.columns or column not in test.columns:
            continue
        overlap = set(train[column].dropna()) & set(test[column].dropna())
        if overlap:
            raise ValueError(
                f"leakage: {column} values in both train and test: {sorted(overlap)[:5]}"
            )


def assert_no_post_index_inputs(
    features: pd.DataFrame,
    index_dates: pd.DataFrame | None = None,
    feature_date_col: str = "feature_date",
    index_date_col: str = "index_date",
) -> None:
    """Raise if any ``feature_date`` is after the patient's ``index_date``.

    ``features`` must carry ``patient_id`` and ``feature_date``. ``index_dates``
    (with ``patient_id`` + ``index_date``) is merged in when the index date is not
    already a column of ``features``.
    """
    if feature_date_col not in features.columns:
        return  # no timing column -> nothing to check
    df = features
    if index_date_col not in df.columns:
        if index_dates is None:
            raise ValueError("index_dates required when features lack an index_date column")
        df = features.merge(index_dates[["patient_id", index_date_col]],
                            on="patient_id", how="left")
    feature_date = pd.to_datetime(df[feature_date_col], errors="coerce")
    index_date = pd.to_datetime(df[index_date_col], errors="coerce")
    late = df.loc[feature_date > index_date, "patient_id"]
    if len(late):
        raise ValueError(
            f"post-index inputs for patients: {sorted(late.unique())[:5]}"
        )