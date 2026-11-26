"""Tests for ticket 10 — decoupler activity on a DE statistic (offline)."""
from __future__ import annotations

import pandas as pd
from targetops.pathways import activity as pa


def _tiny_de() -> pd.DataFrame:
    genes = ["G1", "G2", "G3", "G4", "G5", "G6", "NULL"]
    return pd.DataFrame({
        "cell_type": ["malignant"] * len(genes),
        "contrast": ["malignant_vs_myeloid"] * len(genes),
        "gene": genes,
        "log2FC": [2.0, 2.0, 2.0, -2.0, -2.0, -2.0, 0.0],
        "pvalue": [0.001] * 6 + [0.9],
        "padj": [0.002] * 6 + [0.95],
    })


def _net() -> dict[str, pd.DataFrame]:
    return {
        "progeny": pd.DataFrame({
            "source": ["Path"] * 6,
            "target": ["G1", "G2", "G3", "G4", "G5", "G6"],
            "weight": [1.0, 1.0, 1.0, -1.0, -1.0, -1.0],
        }),
        "collectri": pd.DataFrame({
            "source": ["TF"] * 6,
            "target": ["G1", "G2", "G3", "G4", "G5", "G6"],
            "weight": [1.0, 1.0, 1.0, -1.0, -1.0, -1.0],
        }),
    }


def test_signed_statistic_direction():
    stat = pa.de_statistic(_tiny_de())
    assert stat["G1"] > 0
    assert stat["G4"] < 0
    assert 0 <= stat["NULL"] < stat["G1"]


def test_decoupler_activity_scores_and_pvalues():
    stat = pa.de_statistic(_tiny_de()).dropna()
    out = pa.decoupler_activity(stat, _net()["progeny"], method="ulm", tmin=3)
    assert list(out.columns) == ["source", "score", "pvalue", "padj"]
    assert (out["score"] > 0).all()  # weights align with planted direction
    assert (out["pvalue"] >= 0).all() and (out["pvalue"] <= 1).all()
    assert (out["padj"] >= out["pvalue"] - 1e-9).all()


def test_pathway_activity_records_resource_and_skips_gsea_offline():
    cfg = {"decoupler_method": "ulm", "min_genes_for_activity": 3,
           "gsea": {"enabled": False}, "resource_dir": "unused"}
    out = pa.pathway_activity(_tiny_de(), cfg, "test-run", networks=_net())
    assert set(out["source_type"]) == {"progeny", "collectri"}
    assert (out["resource_version"].str.startswith("inline-")).all()
    assert set(pa.OUTPUT_COLUMNS) <= set(out.columns)
