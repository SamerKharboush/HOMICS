"""Scientific acceptance tests for P5 (SPEC §9.1): no-calls, callable denominators.

These assert the SPEC §9.1 P5 rules directly, not just the software behaviour:
missing variants are never assumed reference, and population frequencies use
callable-sample denominators only.
"""
from __future__ import annotations

import pandas as pd
from pharmacogenomics.adapters._common import make_call
from pharmacogenomics.consensus import consensus_call
from pharmacogenomics.models import ConsensusStatus
from pharmacogenomics.population import population_summary


def test_no_calls_are_not_assumed_reference():
    # A no-call caller must not be read as *1; an all-no-call sample stays no_call.
    mixed = [
        make_call("PharmCAT", "CYP2D6", "S1", None),
        make_call("Aldy", "CYP2D6", "S1", None),
    ]
    result = consensus_call(mixed)
    assert result.status == ConsensusStatus.NO_CALL
    assert result.diplotype is None
    assert result.diplotype != "*1"


def test_missing_variant_does_not_dilute_callable_consensus():
    calls = [
        make_call("PharmCAT", "CYP2C19", "S1", "*1/*1"),
        make_call("Aldy", "CYP2C19", "S1", None),  # missing coverage
    ]
    result = consensus_call(calls)
    # The no-call is excluded; the single callable caller is concordant.
    assert result.status == ConsensusStatus.CONCORDANT
    assert result.agreement == 1.0


def test_population_frequencies_use_callable_denominators():
    df = pd.DataFrame(
        [
            {"gene": "TPMT", "sample_id": "S1", "population": "EUR",
             "callable": True, "phenotype": "Normal Metabolizer"},
            {"gene": "TPMT", "sample_id": "S2", "population": "EUR",
             "callable": True, "phenotype": "Normal Metabolizer"},
            {"gene": "TPMT", "sample_id": "S3", "population": "EUR",
             "callable": False, "phenotype": "Indeterminate"},
        ]
    )
    summary = population_summary(df)
    eur = summary[0]
    assert eur["n_samples"] == 3
    assert eur["n_callable"] == 2  # S3 not callable -> excluded from denominator
    assert eur["call_rate"] == 2 / 3
    # Frequency is over callable n (2), not total n (3).
    assert eur["phenotypes"]["Normal Metabolizer"]["frequency"] == 1.0
    # Indeterminate (the non-callable sample) is not in the phenotype denominator.
    assert "Indeterminate" not in eur["phenotypes"]