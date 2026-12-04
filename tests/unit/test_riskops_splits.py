"""Unit tests for patient-/site-level splits and leakage guards."""
from __future__ import annotations

import pandas as pd
import pytest
from riskops.splits import (
    assert_no_leakage,
    assert_no_post_index_inputs,
    kfold_patient_indices,
    nested_cv_indices,
    site_held_out_indices,
)


def test_kfold_keeps_patients_together(hcc_synth):
    df = hcc_synth["features_df"]
    splits = kfold_patient_indices(df, k=5, seed=1)
    assert len(splits) == 5
    covered = 0
    for train_pos, test_pos in splits:
        train = df.iloc[train_pos]
        test = df.iloc[test_pos]
        assert set(train["patient_id"]).isdisjoint(test["patient_id"])
        assert_no_leakage(train, test, check_site=False)
        covered += len(test_pos)
    assert covered == len(df)


def test_kfold_deterministic(hcc_synth):
    df = hcc_synth["features_df"]
    a = kfold_patient_indices(df, k=4, seed=3)
    b = kfold_patient_indices(df, k=4, seed=3)
    for (ta, ea), (tb, eb) in zip(a, b, strict=True):
        assert list(ta) == list(tb)
        assert list(ea) == list(eb)


def test_site_held_out_excludes_whole_site(hcc_synth):
    df = hcc_synth["features_df"]
    splits = site_held_out_indices(df)
    sites = sorted(df["site_id"].unique())
    assert len(splits) == len(sites)
    for (train_pos, test_pos), site in zip(splits, sites, strict=True):
        test = df.iloc[test_pos]
        train = df.iloc[train_pos]
        assert set(test["site_id"]) == {site}
        assert site not in set(train["site_id"])
        assert_no_leakage(train, test)


def test_nested_cv_inner_within_outer_train(hcc_synth):
    df = hcc_synth["features_df"]
    folds = nested_cv_indices(df, outer=3, inner=2, seed=0, by="patient")
    assert len(folds) == 3
    for fold in folds:
        assert len(fold["inner"]) == 2
        outer_test_patients = set(df.iloc[fold["test"]]["patient_id"])
        outer_train_patients = set(df.iloc[fold["train"]]["patient_id"])
        assert outer_test_patients.isdisjoint(outer_train_patients)
        # Inner splits index only into the outer-train frame.
        for tr, te in fold["inner"]:
            assert len(tr) + len(te) == len(fold["outer_train_frame"])


def test_assert_no_leakage_raises_on_overlap():
    train = pd.DataFrame({"patient_id": ["P1", "P2"], "site_id": ["A", "A"]})
    test = pd.DataFrame({"patient_id": ["P2", "P3"], "site_id": ["A", "B"]})
    with pytest.raises(ValueError, match="leakage"):
        assert_no_leakage(train, test)


def test_assert_no_post_index_inputs():
    features = pd.DataFrame({
        "patient_id": ["P1", "P1"],
        "feature_date": ["2018-02-01", "2018-04-01"],  # second is post-index
        "index_date": ["2018-03-01", "2018-03-01"],
    })
    with pytest.raises(ValueError, match="post-index inputs"):
        assert_no_post_index_inputs(features)


def test_assert_no_post_index_inputs_clean(hcc_synth):
    # Synthetic features are all pre-index -> no raise.
    assert_no_post_index_inputs(hcc_synth["features_df"])