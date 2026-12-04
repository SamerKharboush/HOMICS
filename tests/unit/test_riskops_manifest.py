"""Unit tests for the SPEC §2.1 cohort manifest + availability audit."""
from __future__ import annotations

import pandas as pd
import pytest
from riskops.manifest import MANIFEST_COLUMNS, audit_availability, load_manifest


def test_manifest_columns_exact():
    # Exactly the SPEC §2.1 columns, in order.
    assert MANIFEST_COLUMNS[0] == "patient_id"
    assert MANIFEST_COLUMNS[-1] == "sex"
    assert len(MANIFEST_COLUMNS) == 22


def test_load_manifest_roundtrip(hcc_synth):
    df = load_manifest(hcc_synth["manifest"])
    assert list(df.columns) == MANIFEST_COLUMNS
    assert len(df) == 90


def test_duplicate_patient_rejected(tmp_path, hcc_synth):
    df = hcc_synth["manifest_df"].copy()
    df = pd.concat([df, df.iloc[[0]]], ignore_index=True)
    path = tmp_path / "dup.csv"
    df.to_csv(path, index=False)
    with pytest.raises(ValueError, match="duplicate patient_id"):
        load_manifest(path)


def test_negative_survival_rejected(tmp_path, hcc_synth):
    df = hcc_synth["manifest_df"].copy()
    df.loc[0, "overall_survival_months"] = -1.0
    path = tmp_path / "neg.csv"
    df.to_csv(path, index=False)
    with pytest.raises(ValueError, match="invalid manifest row"):
        load_manifest(path)


def test_event_not_binary_rejected(tmp_path, hcc_synth):
    df = hcc_synth["manifest_df"].copy()
    df.loc[0, "overall_survival_event"] = 2
    path = tmp_path / "ev.csv"
    df.to_csv(path, index=False)
    with pytest.raises(ValueError):
        load_manifest(path)


def test_date_order_rejected(tmp_path, hcc_synth):
    df = hcc_synth["manifest_df"].copy()
    df.loc[0, "diagnosis_date"] = "2019-01-01"  # after index_date
    path = tmp_path / "dates.csv"
    df.to_csv(path, index=False)
    with pytest.raises(ValueError):
        load_manifest(path)


def test_missing_column_rejected(tmp_path, hcc_synth):
    df = hcc_synth["manifest_df"].drop(columns=["site_id"])
    path = tmp_path / "missing.csv"
    df.to_csv(path, index=False)
    with pytest.raises(ValueError, match="missing required columns"):
        load_manifest(path)


def test_availability_audit_computed(hcc_synth):
    audit = audit_availability(hcc_synth["manifest_df"])
    assert audit.n_rows == 90
    assert audit.n_unique_patients == 90
    assert audit.n_eligible == 90
    assert audit.modality_counts["ct_available"] == 90
    # mri_available is i%2==0 -> 45 of 90.
    assert audit.modality_counts["mri_available"] == 45
    # Combination counts sum to the row count.
    assert sum(audit.combination_counts.values()) == 90