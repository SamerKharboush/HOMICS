"""Tests for ticket 11 — evidence tiers, provenance and unknown dimensions."""
from __future__ import annotations

import pandas as pd
from targetops.ranking import rank as rk


def _de() -> pd.DataFrame:
    return pd.DataFrame([
        {"cell_type": "myeloid", "contrast": "malignant_vs_myeloid", "gene": g,
         "log2FC": 2.0, "lfcSE": 0.1, "CI low": 1.8, "CI high": 2.2,
         "pvalue": 0.0001, "padj": 0.001, "n_patients": 4, "design": "~ patient_id + condition",
         "replicate_in": "", "run_id": "test-de"}
        for g in ["A", "B", "C"]
    ])


def _pb() -> pd.DataFrame:
    rows = []
    for i in range(4):
        patient = f"P{i + 1}"
        for cell_type in ("malignant", "myeloid"):
            counts = {"A": 100 if cell_type == "malignant" else 5,
                      "B": 100 if i % 2 == 0 else 5,
                      "C": 5}
            for gene, count in counts.items():
                rows.append({"patient_id": patient, "sample_id": f"{patient}_{cell_type}",
                             "cell_type": cell_type, "gene": gene, "n_cells": 30,
                             "total_counts": count})
    return pd.DataFrame(rows)


def _cfg() -> dict:
    cfg = rk.load_tier_config()
    cfg["top_per_cell_type"] = 3
    cfg["liana"] = {"enabled": False}
    cfg["open_targets"] = {"enabled": False}
    cfg["normal_tissue"] = {"enabled": False}
    cfg["literature"] = {"enabled": False}
    return cfg


def test_tiers_and_provenance():
    pathway = pd.DataFrame([
        {"cell_type": "myeloid", "contrast": "malignant_vs_myeloid",
         "source_type": "progeny", "source": "Path", "score": 3.0, "pvalue": 0.001,
         "padj": 0.01, "resource_version": "inline", "run_id": "test-pw"}
    ])
    networks = {"progeny": pd.DataFrame({"source": ["Path"], "target": ["A"], "weight": [1.0]})}
    external = {
        "ot_targets": {"A": {"ensembl_id": "ENSG_TEST", "score": 0.4}},
        "tractability": {"A": {"tractability": [{"label": "AB", "value": True}]}},
        "normal_tissue": {"A": {"safety": "high"}},
        "literature": {"A": 5},
    }
    cand, graph = rk.rank_candidates(
        _de(), _pb(), pathway, _cfg(), "test-rank", networks=networks, external=external
    )
    assert len(cand) == 3
    assert set(rk.OUTPUT_COLUMNS) <= set(cand.columns)
    assert cand["evidence_sources"].str.len().gt(0).all()
    assert cand["run_id"].eq("test-rank").all()
    row_a = cand[cand.gene == "A"].iloc[0]
    assert row_a["tier"] == "T2"  # T1 needs replication, which is absent
    assert row_a["ot_tractability"] is True
    assert row_a["normal_tissue_safety"] == "high"
    row_b = cand[cand.gene == "B"].iloc[0]
    assert pd.isna(row_b["ot_tractability"])  # unknown, never 0
    assert graph["edges"]
    for edge in graph["edges"]:
        prov = edge["provenance"]
        assert {"source", "version", "retrieved_at", "run_id"} <= set(prov)
        assert prov["run_id"] == "test-rank"


def test_t1_requires_every_rule():
    rules = _cfg()["tiers"]
    row = {
        "padj": 0.001, "CI low": 1.0, "CI high": 2.0,
        "malignant_specificity_log2": 2.0, "patient_consistency": 0.75,
        "pathway_support": 1, "tf_support": None, "gsea_support": None,
        "ot_tractability": True, "ot_genetic_association": 0.5,
        "normal_tissue_safety": "high", "replicate_in": "",
    }
    assert rk._tier(row, rules) == "T2"  # replication missing -> no T1
    row["replicate_in"] = float("nan")  # pandas reads empty CSV cells as NaN
    assert rk._tier(row, rules) == "T2"
    row["replicate_in"] = "GSE326201:malignant"
    assert rk._tier(row, rules) == "T2"  # lineage specificity unknown -> no T1
    row["lineage_specific"] = False
    assert rk._tier(row, rules) == "T2"  # hepatocyte-lineage gene -> no T1
    row["lineage_specific"] = True
    assert rk._tier(row, rules) == "T1"
    row["patient_consistency"] = None
    assert rk._tier(row, rules) == "T3"  # unknown is not zero, but cannot satisfy a rule


def test_down_regulated_genes_are_not_candidates():
    de = _de()
    de.loc[de.gene == "C", ["log2FC", "CI low", "CI high"]] = [-2.0, -2.2, -1.8]
    cand, _ = rk.rank_candidates(de, _pb(), pd.DataFrame(), _cfg(), "test-rank")
    assert "C" not in set(cand["gene"])


def test_hpa_liver_expression_is_low_safety():
    from targetops.ranking.evidence import classify_normal_tissue

    assert classify_normal_tissue("Tissue enriched", {"liver": "198523.8"}) == "low"
    assert classify_normal_tissue("Low tissue specificity", {}) == "low"
    assert classify_normal_tissue("Tissue enhanced", {"bone marrow": "1175.0"}) == "medium"
    assert classify_normal_tissue("Not detected", {}) == "high"
    assert classify_normal_tissue("", None) == "unknown"
