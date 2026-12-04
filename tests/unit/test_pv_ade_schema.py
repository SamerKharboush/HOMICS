"""Unit tests for ADE annotation schema, kappa, adjudication and JSONL I/O."""
from __future__ import annotations

from pathlib import Path

import pytest
from pharmacovigilance.ade_schema import (
    ADEAnnotation,
    AdjudicationError,
    Span,
    adjudicate,
    cohens_kappa,
    load_jsonl,
    save_jsonl,
)

FIX = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "pgx"


def _load(name):
    return {r.doc_id: r for r in load_jsonl(FIX / name)}


def test_load_jsonl():
    a = _load("SYNTHETIC_ade_a.jsonl")
    assert set(a) == {"D1", "D2"}
    assert a["D1"].annotator == "annA"


def test_kappa_known_example_is_negative():
    # D1: A marks DRUG (0,3),(10,12); B marks (0,3),(5,7). Hand-computed kappa=-0.5.
    a = _load("SYNTHETIC_ade_a.jsonl")["D1"]
    b = _load("SYNTHETIC_ade_b.jsonl")["D1"]
    assert cohens_kappa(a, b, "DRUG") == pytest_approx(-0.5)


def test_kappa_partial_overlap_is_zero():
    # D2: A marks AE (5,9); B marks (5,9),(20,22). Hand-computed kappa=0.0.
    a = _load("SYNTHETIC_ade_a.jsonl")["D2"]
    b = _load("SYNTHETIC_ade_b.jsonl")["D2"]
    assert cohens_kappa(a, b, "ADVERSE_EVENT") == pytest_approx(0.0)


def test_kappa_no_items_is_perfect():
    a = ADEAnnotation(doc_id="D", spans=[])
    b = ADEAnnotation(doc_id="D", spans=[])
    assert cohens_kappa(a, b, "DRUG") == 1.0


def test_adjudicate_merges_agreements_and_adjudicator():
    a = _load("SYNTHETIC_ade_a.jsonl")["D1"]
    b = _load("SYNTHETIC_ade_b.jsonl")["D1"]
    adj = _load("SYNTHETIC_ade_adj.jsonl")["D1"]
    ref = adjudicate(a, b, adj)
    spans = {(s.label, s.start, s.end) for s in ref.spans}
    assert spans == {("DRUG", 0, 3), ("DRUG", 10, 12), ("DRUG", 5, 7)}
    assert ref.annotator == "annC"


def test_adjudicate_rejects_mismatched_doc():
    a = ADEAnnotation(doc_id="D1", spans=[Span(label="DRUG", start=0, end=3)])
    b = ADEAnnotation(doc_id="D2", spans=[])
    adj = ADEAnnotation(doc_id="D1", spans=[])
    with pytest.raises(AdjudicationError, match="doc_id mismatch"):
        adjudicate(a, b, adj)


def test_jsonl_roundtrip(tmp_path):
    records = load_jsonl(FIX / "SYNTHETIC_ade_a.jsonl")
    out = tmp_path / "out.jsonl"
    save_jsonl(out, records)
    reloaded = load_jsonl(out)
    assert [r.model_dump() for r in reloaded] == [r.model_dump() for r in records]


def pytest_approx(expected, tol=1e-9):
    class _Approx:
        def __eq__(self, other):
            return abs(other - expected) <= tol

    return _Approx()