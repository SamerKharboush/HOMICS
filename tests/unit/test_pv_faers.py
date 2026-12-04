"""Unit tests for FAERS disproportionality (PRR/ROR/chi-square) + openFDA URL."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from pharmacovigilance.faers import (
    CAVEAT,
    build_2x2,
    build_openfda_url,
    compute_disproportionality,
)

FIX = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "pgx"


def test_prr_ror_against_hand_computed_values():
    # a=2,b=1,c=1,d=2 -> PRR=(2/3)/(1/3)=2.0; ROR=(2*2)/(1*1)=4.0.
    res = compute_disproportionality(2, 1, 1, 2)
    assert res.prr == pytest_approx(2.0)
    assert res.ror == pytest_approx(4.0)
    assert res.corrected is False
    # chi-square = n(ad-bc)^2 / ((a+b)(c+d)(a+c)(b+d)) = 6*9/81 = 0.6667.
    assert res.chi_square == pytest_approx(0.6666667, tol=1e-4)
    assert res.caveat == CAVEAT


def test_prr_ci_brackets_estimate():
    res = compute_disproportionality(2, 1, 1, 2)
    assert res.prr_ci_low < res.prr < res.prr_ci_high
    assert res.ror_ci_low < res.ror < res.ror_ci_high


def test_zero_cell_applies_haldane_correction():
    res = compute_disproportionality(0, 5, 5, 5)
    assert res.corrected is True
    # Haldane 0.5 added to every cell.
    assert (res.a, res.b, res.c, res.d) == (0.5, 5.5, 5.5, 5.5)
    assert res.prr > 0 and res.ror > 0


def test_build_2x2_from_case_dataframe():
    df = pd.read_csv(FIX / "SYNTHETIC_faers_cases.csv", comment="#")
    assert build_2x2(df, "drug", "event", drug_true="yes", event_true="yes") == (2, 1, 1, 2)


def test_openfda_url_is_built_without_network():
    url = build_openfda_url("metformin", "nausea", limit=500)
    assert url.startswith("https://api.fda.gov/drug/event.json?")
    assert "metformin" in url and "nausea" in url
    assert "limit=500" in url


@pytest.mark.network
def test_openfda_url_is_reachable():
    import httpx

    url = build_openfda_url("metformin", limit=1)
    assert httpx.get(url, timeout=10).status_code == 200


def pytest_approx(expected, tol=1e-9):
    class _Approx:
        def __eq__(self, other):
            return abs(other - expected) <= tol

    return _Approx()