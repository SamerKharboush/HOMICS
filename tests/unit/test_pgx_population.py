"""Unit tests for the E-P5-POP population summary (addendum §6.1)."""
from __future__ import annotations

import pandas as pd
from pharmacogenomics.population import population_summary, wilson_ci


def test_wilson_ci_matches_hand_computed_value():
    # Hand-computed for k=1, n=10, z=1.96: (0.017875, 0.404157).
    low, high = wilson_ci(1, 10, z=1.96)
    assert low == pytest_approx(0.017875)
    assert high == pytest_approx(0.404157)


def test_wilson_ci_empty_denominator():
    assert wilson_ci(0, 0) == (0.0, 0.0)


def pytest_approx(expected, tol=1e-3):
    class _Approx:
        def __eq__(self, other):
            return abs(other - expected) <= tol

    return _Approx()


def _frame():
    return pd.DataFrame(
        [
            {"gene": "CYP2D6", "sample_id": "S1", "population": "EUR", "callable": True,
             "phenotype": "Normal Metabolizer"},
            {"gene": "CYP2D6", "sample_id": "S2", "population": "EUR", "callable": True,
             "phenotype": "Normal Metabolizer"},
            {"gene": "CYP2D6", "sample_id": "S3", "population": "EUR", "callable": False,
             "phenotype": "Indeterminate"},
            {"gene": "CYP2D6", "sample_id": "S4", "population": "EUR", "callable": True,
             "phenotype": "Poor Metabolizer"},
            {"gene": "CYP2D6", "sample_id": "S5", "population": "AFR", "callable": True,
             "phenotype": "Poor Metabolizer"},
        ]
    )


def test_relatedness_exclusion_and_callable_denominator():
    summary = population_summary(_frame(), related_ids=["S4"])
    eur = next(s for s in summary if s["population"] == "EUR")
    # S4 excluded before grouping.
    assert eur["n_samples"] == 3
    assert eur["n_callable"] == 2
    assert eur["call_rate"] == 2 / 3
    # Phenotype frequencies are over the CALLABLE denominator only.
    assert eur["phenotypes"]["Normal Metabolizer"]["count"] == 2
    assert eur["phenotypes"]["Normal Metabolizer"]["frequency"] == 1.0
    assert "Poor Metabolizer" not in eur["phenotypes"]  # S4 was related, removed


def test_summary_groups_by_population():
    summary = population_summary(_frame(), related_ids=["S4"])
    pops = {s["population"] for s in summary}
    assert pops == {"EUR", "AFR"}
    afr = next(s for s in summary if s["population"] == "AFR")
    assert afr["n_callable"] == 1
    assert afr["phenotypes"]["Poor Metabolizer"]["frequency"] == 1.0


def test_non_callable_stays_out_of_phenotype_denominator():
    summary = population_summary(_frame())  # S4 kept, only S3 non-callable
    eur = next(s for s in summary if s["population"] == "EUR")
    assert eur["n_samples"] == 4
    assert eur["n_callable"] == 3
    total = sum(p["count"] for p in eur["phenotypes"].values())
    assert total == eur["n_callable"]