"""Tests for ticket 09 — patient-aware pseudobulk DE."""
from __future__ import annotations

import numpy as np
import pandas as pd
from targetops.differential import de as dff


def _paired_long(n_patients: int = 6, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    genes = ["PLANTED", "NULL", "BG1", "BG2", "BG3"]
    rows = []
    for i in range(n_patients):
        patient = f"P{i + 1}"
        base = rng.uniform(0.8, 1.2, size=len(genes))
        for cell_type, scale in (("malignant", 20.0), ("myeloid", 1.0)):
            means = base * np.array([scale, 1.0, 1.0, 1.0, 1.0])
            counts = rng.poisson(means * 10).astype(float)
            for gene, count in zip(genes, counts, strict=True):
                rows.append({
                    "patient_id": patient, "sample_id": f"{patient}_{cell_type}",
                    "cell_type": cell_type, "gene": gene, "n_cells": 50,
                    "total_counts": count, "condition": cell_type,
                })
    return pd.DataFrame(rows)


def _cfg() -> dict:
    return {
        "compartments": {"myeloid": ["myeloid", "macrophage"]},
        "target_group": "malignant",
        "excluded_cell_types": ["hepatocyte", "unknown"],
        "min_patients_per_group": 3,
        "min_samples_per_gene": 3,
        "min_gene_total_count": 10,
        "alpha": 0.05,
        "fit_type": "mean",
        "cooks_filter": False,
        "independent_filter": True,
        "n_cpus": 1,
    }


def test_planted_effect_detected_null_not():
    de, skipped = dff.differential_expression(_paired_long(), _cfg(), "test-run")
    assert skipped.empty
    planted = de[de.gene == "PLANTED"].iloc[0]
    null = de[de.gene == "NULL"].iloc[0]
    assert planted.log2FC > 1.0
    assert planted.padj < 0.05
    assert planted["CI low"] > 0
    assert null.padj > 0.05
    assert set(dff.OUTPUT_COLUMNS) <= set(de.columns)
    assert (de.design == "~ patient_id + condition").all()
    assert (de.replicate_in == "").all()


def test_too_few_patients_skipped_with_reason():
    long = _paired_long(n_patients=2)
    de, skipped = dff.differential_expression(long, _cfg(), "test-run")
    assert de.empty
    assert len(skipped) == 1
    assert "only 2 case / 2 control patients" in skipped.iloc[0].reason


def test_excluded_compartment_never_used():
    cfg = _cfg()
    cfg["compartments"] = {"hepatocyte": ["hepatocyte"]}
    de, skipped = dff.differential_expression(_paired_long(), cfg, "test-run")
    assert de.empty
    assert "excluded cell type" in skipped.iloc[0].reason


def test_patients_not_cells_are_replicates():
    from targetops.differential.de import _pivot_counts

    long = _paired_long(n_patients=4)
    counts, meta = _pivot_counts(long, "condition")
    assert counts.shape == (5, 8)  # genes x 8 samples; 4 unique patients in metadata
    assert meta["patient_id"].nunique() == 4


def test_validation_mode_runs_compartment_and_lineage_contrasts():
    tumour = _paired_long()
    tumour["tissue"] = "tumour"
    adjacent = _paired_long(seed=11)
    adjacent = adjacent[adjacent.cell_type == "myeloid"].copy()
    adjacent["cell_type"] = "hepatocyte"  # normal hepatocytes: no PLANTED gain
    adjacent["sample_id"] = adjacent["patient_id"] + "_adj"
    adjacent["tissue"] = "adjacent"
    long = pd.concat([tumour, adjacent], ignore_index=True)
    cfg = _cfg()
    cfg["validation"] = {"tumour_epithelial": ["malignant", "hepatocyte"],
                         "min_patients_per_group": 3}
    de, skipped = dff.differential_expression(long, cfg, "test-val", mode="validation")
    assert skipped.empty
    assert set(de.contrast) == {
        "tumour_epithelial_vs_myeloid", "tumour_epithelial_vs_adjacent_hepatocyte"
    }
    lineage = de[(de.cell_type == "lineage_matched") & (de.gene == "PLANTED")].iloc[0]
    assert lineage.log2FC > 1.0 and lineage.padj < 0.05
