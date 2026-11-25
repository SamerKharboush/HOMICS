"""Tests for ticket 04 — HCC/iCCA filter + report + config-driven rules."""
from __future__ import annotations

import pandas as pd
from omicsops.qc import filter_cohort as fc


def test_icca_removed_and_hcc_kept(synthetic_cohort):
    filters = fc.load_filters()
    kept, report = fc.filter_cohort(synthetic_cohort, filters)
    assert set(kept["diagnosis"]) == {"HCC"}
    # iCCA sample removed
    icca = report[report["sample_id"] == "S010"].iloc[0]
    assert icca["removed"] is True or icca["removed"] == True  # noqa: E712
    assert "iCCA" in icca["reason"]


def test_unknown_flagged_not_silently_kept(synthetic_cohort):
    filters = fc.load_filters()
    kept, report = fc.filter_cohort(synthetic_cohort, filters)
    unk = report[report["sample_id"] == "S099"].iloc[0]
    assert bool(unk["removed"]) is True
    assert unk["reason"] == "unknown_diagnosis"
    assert "S099" not in set(kept["sample_id"])


def test_thresholds_come_from_config(synthetic_cohort):
    # custom config that keeps iCCA for GSE151530 -> iCCA now kept
    filters = {
        "default_keep_diagnoses": ["HCC"],
        "datasets": {"GSE151530": {"keep_diagnoses": ["HCC", "iCCA"]}},
    }
    kept, report = fc.filter_cohort(synthetic_cohort, filters)
    assert "S010" in set(kept["sample_id"])  # iCCA kept under custom rule


def test_report_columns(synthetic_cohort):
    filters = fc.load_filters()
    _, report = fc.filter_cohort(synthetic_cohort, filters)
    assert list(report.columns) == fc.REPORT_COLUMNS
    assert len(report) == len(synthetic_cohort)  # every sample audited


def test_write_filter_report(tmp_path, synthetic_cohort):
    filters = fc.load_filters()
    _, report = fc.filter_cohort(synthetic_cohort, filters)
    out = fc.write_filter_report(report, tmp_path / "fr.csv")
    df = pd.read_csv(out)
    assert list(df.columns) == fc.REPORT_COLUMNS