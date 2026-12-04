"""Unit tests for namespaced ID parsing/validation (addendum §8.6)."""
from __future__ import annotations

import pytest
from evidencegraph.ids import ALLOWED_NAMESPACES, parse_id, validate_id


def test_parse_external_namespace():
    assert parse_id("HGNC:TP53") == ("HGNC", "TP53")
    assert parse_id("ENSG:ENSG00000141510") == ("ENSG", "ENSG00000141510")


def test_namespace_is_case_normalised():
    assert parse_id("rxnorm:1191") == ("RXNORM", "1191")
    assert validate_id("meddra:10019211") == "MEDDRA:10019211"


def test_internal_namespaces_allowed():
    for ns in ("COHORT", "MODEL", "PREDICTION"):
        assert ns in ALLOWED_NAMESPACES
        assert parse_id(f"{ns}:abc123") == (ns, "abc123")


def test_unknown_namespace_rejected():
    with pytest.raises(ValueError, match="unknown namespace"):
        parse_id("FOO:bar")


def test_missing_colon_rejected():
    with pytest.raises(ValueError, match="not namespaced"):
        parse_id("HGNC123")


def test_empty_local_rejected():
    with pytest.raises(ValueError, match="empty local"):
        parse_id("HGNC:")


def test_all_addendum_namespaces_present():
    expected = {"HGNC", "ENSG", "CL", "MONDO", "EFO", "RXNORM", "MEDDRA", "PHARMVAR", "PMID"}
    assert expected <= ALLOWED_NAMESPACES