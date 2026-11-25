"""Tests for ticket 03 — patient/sample metadata table."""
from __future__ import annotations

import pandas as pd
import pytest
from omicsops.ingestion import metadata as md


def test_normalise_diagnosis():
    assert md.normalise_diagnosis("Hepatocellular carcinoma") == "HCC"
    assert md.normalise_diagnosis("Intrahepatic\u00a0cholangiocarcinoma") == "iCCA"
    assert md.normalise_diagnosis("something else") == "other"
    assert md.normalise_diagnosis(None) == "unknown"
    assert md.normalise_diagnosis("") == "unknown"


def test_parse_series_matrix(synthetic_series_matrix):
    df = md.parse_geo_series_matrix(synthetic_series_matrix, "GSE151530")
    assert len(df) == 2
    assert list(df.columns) == md.COHORT_COLUMNS
    assert df.loc[0, "diagnosis"] == "HCC"
    assert df.loc[1, "diagnosis"] == "iCCA"
    assert (df["source_field"] == "cancer type").all()


def test_attach_patient_ids(synthetic_series_matrix, synthetic_info):
    cohort = md.parse_geo_series_matrix(synthetic_series_matrix, "GSE151530")
    info = md.read_info_gz(synthetic_info)
    out = md.attach_patient_ids(cohort, info)
    by_sample = dict(zip(out["sample_id"], out["patient_id"], strict=False))
    assert by_sample["S001"] == "H08"
    assert by_sample["S002"] == "H20"


def test_build_manifest_with_info(synthetic_series_matrix, synthetic_info):
    info = md.read_info_gz(synthetic_info)
    cohort = md.build_cohort_manifest(
        "GSE151530", series_matrix_text=synthetic_series_matrix, info=info
    )
    assert len(cohort) == 2
    assert cohort["patient_id"].notna().all()


def test_one_sample_one_patient_enforced():
    # same sample_id mapped to two patients must raise
    bad = pd.DataFrame(
        [
            {"dataset": "D", "sample_id": "S1", "patient_id": "P1",
             "tissue": "x", "diagnosis": "HCC", "source_field": "f"},
            {"dataset": "D", "sample_id": "S1", "patient_id": "P2",
             "tissue": "x", "diagnosis": "HCC", "source_field": "f"},
        ]
    )
    with pytest.raises(ValueError, match="mapped to >1 patient"):
        md.validate_patient_mapping(bad)


def test_missing_patient_id_raises():
    bad = pd.DataFrame(
        [{"dataset": "D", "sample_id": "S1", "patient_id": None,
          "tissue": "x", "diagnosis": "HCC", "source_field": "f"}]
    )
    with pytest.raises(ValueError, match="no patient id"):
        md.validate_patient_mapping(bad)


def test_tumour_and_adjacent_share_patient():
    # paired samples from one patient keep the same patient_id
    df = pd.DataFrame(
        [
            {"dataset": "D", "sample_id": "T1", "patient_id": "P1",
             "tissue": "tumour", "diagnosis": "HCC", "source_field": "f"},
            {"dataset": "D", "sample_id": "N1", "patient_id": "P1",
             "tissue": "adjacent", "diagnosis": "HCC", "source_field": "f"},
        ]
    )
    md.validate_patient_mapping(df)  # must not raise
    assert df["patient_id"].nunique() == 1


def test_infer_tissue():
    assert md.infer_tissue("GSM1_T") == "tumour"
    assert md.infer_tissue("GSM1_N") == "adjacent"
    assert md.infer_tissue("weird") == "other"


def test_write_cohort_manifest(tmp_path, synthetic_cohort):
    out = md.write_cohort_manifest(synthetic_cohort, tmp_path / "cm.csv")
    df = pd.read_csv(out)
    assert list(df.columns) == md.COHORT_COLUMNS
    assert len(df) == 4

def test_multi_region_biopsies_share_one_patient():
    import pandas as pd
    from omicsops.ingestion.metadata import attach_patient_ids, patient_from_biopsy

    assert patient_from_biopsy("H34a") == "H34"
    assert patient_from_biopsy("H34") == "H34"
    assert patient_from_biopsy("C26b") == "C26"
    cohort = pd.DataFrame(
        {"dataset": "X", "sample_id": ["S1", "S2", "S3"], "patient_id": None,
         "biopsy_label": None, "tissue": "unknown", "diagnosis": "HCC", "source_field": "f"}
    )
    info = pd.DataFrame({"S_ID": ["S1", "S2", "S3"], "Sample": ["H34a", "H34b", "H08"]})
    out = attach_patient_ids(cohort, info)
    assert out["patient_id"].tolist() == ["H34", "H34", "H08"]
    assert out["biopsy_label"].tolist() == ["H34a", "H34b", "H08"]
