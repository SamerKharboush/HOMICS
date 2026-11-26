"""Tests for ticket 12 — validation outcomes, replicate_in and report generation."""
from __future__ import annotations

import pandas as pd
from omicsops.ingestion import load_gse326201 as lv
from targetops.ranking import validate as va


def _candidates() -> pd.DataFrame:
    return pd.DataFrame([
        {"gene": "UP", "cell_type": "malignant", "tier": "T2", "composite_score": 0.9,
         "log2FC": 1.5, "padj": 0.001},
        {"gene": "OPPOSITE", "cell_type": "malignant", "tier": "T2", "composite_score": 0.8,
         "log2FC": 1.2, "padj": 0.002},
        {"gene": "WEAK", "cell_type": "myeloid", "tier": "T3", "composite_score": 0.5,
         "log2FC": 0.8, "padj": 0.01},
        {"gene": "MISSING", "cell_type": "nk", "tier": "T3", "composite_score": 0.4,
         "log2FC": 0.7, "padj": 0.01},
    ])


def _validation_de() -> pd.DataFrame:
    return pd.DataFrame([
        {"cell_type": "malignant", "gene": "UP", "log2FC": 1.1, "padj": 0.01,
         "CI low": 0.5, "CI high": 1.7},
        {"cell_type": "malignant", "gene": "OPPOSITE", "log2FC": -1.3, "padj": 0.01,
         "CI low": -1.9, "CI high": -0.7},
        {"cell_type": "myeloid", "gene": "WEAK", "log2FC": 0.6, "padj": 0.4,
         "CI low": -0.1, "CI high": 1.3},
    ])


def test_validation_outcomes_and_replicate_column():
    results, stats = va.validate_targets(_candidates(), _validation_de(), {}, "test-val")
    outcomes = dict(zip(results["gene"], results["outcome"], strict=True))
    assert outcomes == {
        "UP": "replicated", "OPPOSITE": "contradictory",
        "WEAK": "non_replicating", "MISSING": "not_testable",
    }
    assert stats == {"tested": 4, "replicated": 1, "contradictory": 1,
                     "non_replicating": 1, "not_testable": 1,
                     "lineage_tumour_up": 0, "lineage_tumour_down": 0,
                     "lineage_not_significant": 0, "lineage_not_testable": 4}
    de = pd.DataFrame([
        {"gene": "UP", "cell_type": "malignant", "replicate_in": ""},
        {"gene": "OPPOSITE", "cell_type": "malignant", "replicate_in": ""},
    ])
    filled = va.fill_replicate_in(de, results)
    assert filled.loc[0, "replicate_in"] == "GSE326201:malignant"
    assert filled.loc[1, "replicate_in"] == ""


def test_validation_metadata_uses_geo_tissue_labels():
    text = """^SAMPLE = GSM1
!Sample_geo_accession = GSM1
!Sample_title = HCC patient 007, HBV, non-tumour tissue
!Sample_characteristics_ch1 = tissue: Non-tumour
^SAMPLE = GSM2
!Sample_geo_accession = GSM2
!Sample_title = HCC patient 007, HBV, tumour tissue
!Sample_characteristics_ch1 = tissue: Tumour
"""
    meta = lv.parse_validation_metadata(text)
    assert dict(zip(meta["sample_id"], meta["tissue"], strict=True)) == {
        "GSM1": "adjacent", "GSM2": "tumour"
    }
    assert meta["patient_id"].eq("P007").all()


def test_report_requires_no_real_data(tmp_path):
    path = va.write_research_report(tmp_path)
    text = path.read_text("utf-8")
    assert va.NON_CLAIMS in text
    assert "## Differential expression" in text
    assert "## Independent validation (GSE326201)" in text
    assert "Reproduction" in text


def test_lineage_matched_outcome_is_reported():
    cands = _candidates().iloc[:1]
    val = pd.concat([_validation_de(), pd.DataFrame([
        {"cell_type": "lineage_matched", "gene": "UP", "log2FC": -0.2, "padj": 0.6,
         "CI low": -0.9, "CI high": 0.5, "contrast": "tumour_epithelial_vs_adjacent_hepatocyte"},
    ])], ignore_index=True)
    results, stats = va.validate_targets(cands, val, {}, "test-val")
    row = results.iloc[0]
    assert row["outcome"] == "replicated"
    assert row["lineage_outcome"] == "non_replicating"
    assert stats["lineage_not_significant"] == 1


def test_replicate_in_survives_csv_nan_column():
    results, _ = va.validate_targets(_candidates(), _validation_de(), {}, "test-val")
    de = pd.DataFrame({"gene": ["UP"], "cell_type": ["malignant"], "replicate_in": [float("nan")]})
    filled = va.fill_replicate_in(de, results)
    assert filled.loc[0, "replicate_in"] == "GSE326201:malignant"
