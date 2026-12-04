"""Unit tests for the addendum §8.2 consensus rules — every branch."""
from __future__ import annotations

from pharmacogenomics.adapters._common import make_call
from pharmacogenomics.consensus import consensus_all, consensus_call
from pharmacogenomics.models import ConsensusStatus


def _c(caller, gene, dipl, **kw):
    return make_call(caller, gene, "S1", dipl, **kw)


def test_unanimous_is_concordant():
    calls = [_c("PharmCAT", "CYP2C19", "*1/*1"), _c("Aldy", "CYP2C19", "*1/*1")]
    result = consensus_call(calls)
    assert result.status == ConsensusStatus.CONCORDANT
    assert result.diplotype == "*1/*1"
    assert result.agreement == 1.0


def test_majority_without_sv_disagreement():
    calls = [
        _c("PharmCAT", "CYP2C19", "*1/*1"),
        _c("Aldy", "CYP2C19", "*1/*1"),
        _c("PyPGx", "CYP2C19", "*1/*1"),
        _c("Cyrius", "CYP2C19", "*1/*2"),
    ]
    result = consensus_call(calls)
    assert result.status == ConsensusStatus.MAJORITY
    assert result.diplotype == "*1/*1"
    assert result.agreement == 0.75  # 3 of 4 non-no-call callers


def test_cyp2d6_copy_number_disagreement_routes_to_cyrius():
    calls = [
        _c("PharmCAT", "CYP2D6", "*1/*1", copy_number=2),
        _c("Aldy", "CYP2D6", "*1/*2", copy_number=2),
        _c("Cyrius", "CYP2D6", "*1/*1", copy_number=3),
    ]
    result = consensus_call(calls)
    assert result.status == ConsensusStatus.SV_UNCERTAIN
    assert result.diplotype == "*1/*1"  # Cyrius tiebreak
    assert result.agreement == 2 / 3


def test_cyp2d6_hybrid_flag_routes_to_cyrius():
    calls = [
        _c("PharmCAT", "CYP2D6", "*1/*1", copy_number=2),
        _c("Aldy", "CYP2D6", "*1/*2", copy_number=2, sv_flag=True),
        _c("Cyrius", "CYP2D6", "*1/*2", copy_number=2),
    ]
    result = consensus_call(calls)
    assert result.status == ConsensusStatus.SV_UNCERTAIN
    assert result.diplotype == "*1/*2"


def test_sv_uncertain_without_cyrius_resolution_has_no_diplotype():
    calls = [
        _c("PharmCAT", "CYP2D6", "*1/*1", copy_number=2),
        _c("Aldy", "CYP2D6", "*1/*2", copy_number=3),
    ]
    result = consensus_call(calls)
    assert result.status == ConsensusStatus.SV_UNCERTAIN
    assert result.diplotype is None
    assert result.agreement == 0.0


def test_no_majority_is_discordant_with_no_diplotype():
    calls = [
        _c("PharmCAT", "CYP2C19", "*1/*1"),
        _c("Aldy", "CYP2C19", "*1/*1"),
        _c("PyPGx", "CYP2C19", "*1/*2"),
        _c("Cyrius", "CYP2C19", "*1/*2"),
    ]
    result = consensus_call(calls)
    assert result.status == ConsensusStatus.DISCORDANT
    assert result.diplotype is None
    assert set(result.candidates) == {"*1/*1", "*1/*2"}


def test_all_no_call_is_no_call_not_reference():
    calls = [_c("PharmCAT", "CYP2D6", None), _c("Aldy", "CYP2D6", None)]
    result = consensus_call(calls)
    assert result.status == ConsensusStatus.NO_CALL
    assert result.diplotype is None
    assert result.agreement == 0.0


def test_no_call_excluded_from_agreement_denominator():
    calls = [
        _c("PharmCAT", "CYP2C19", "*1/*1"),
        _c("Aldy", "CYP2C19", "*1/*1"),
        _c("PyPGx", "CYP2C19", None),  # no-call must not dilute agreement
    ]
    result = consensus_call(calls)
    assert result.status == ConsensusStatus.CONCORDANT
    assert result.agreement == 1.0  # 2 of 2 callable callers, not 2 of 3


def test_consensus_all_groups_by_gene_and_sample():
    calls = [
        _c("PharmCAT", "CYP2D6", "*1/*1"),
        _c("Aldy", "CYP2D6", "*1/*1"),
        _c("PharmCAT", "CYP2C19", "*1/*2"),
    ]
    results = consensus_all(calls)
    assert {(r.gene, r.sample_id) for r in results} == {("CYP2D6", "S1"), ("CYP2C19", "S1")}