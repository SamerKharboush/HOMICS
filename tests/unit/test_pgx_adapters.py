"""Unit tests for caller-output adapters (PharmCAT/Aldy/PyPGx/Cyrius)."""
from __future__ import annotations

from pathlib import Path

from pharmacogenomics.adapters import (
    parse_aldy,
    parse_cyrius,
    parse_pharmcat,
    parse_pypgx,
)

FIX = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "pgx"


def test_pharmcat_parses_calls():
    calls = parse_pharmcat(FIX / "SYNTHETIC_pharmcat.json")
    by_gene = {c.gene: c for c in calls}
    assert by_gene["CYP2D6"].candidates == ["*1/*1"]
    assert by_gene["CYP2D6"].copy_number == 2
    assert by_gene["CYP2D6"].caller == "PharmCAT"
    assert by_gene["CYP2C19"].candidates == ["*1/*2"]


def test_pharmcat_no_call_is_not_reference():
    calls = parse_pharmcat(FIX / "SYNTHETIC_pharmcat_nocall.json")
    cyp2c19 = next(c for c in calls if c.gene == "CYP2C19")
    assert cyp2c19.no_call is True
    assert cyp2c19.candidates == []
    assert all(c != "*1" for c in cyp2c19.candidates)


def test_aldy_parses_tsv():
    calls = parse_aldy(FIX / "SYNTHETIC_aldy.tsv")
    assert len(calls) == 2
    cyp2d6 = next(c for c in calls if c.gene == "CYP2D6")
    assert cyp2d6.candidates == ["*1/*1"]
    assert cyp2d6.quality == 0.99
    assert cyp2d6.caller == "Aldy"


def test_pypgx_parses_json():
    calls = parse_pypgx(FIX / "SYNTHETIC_pypgx.json")
    assert {c.gene for c in calls} == {"CYP2D6", "CYP2C19"}
    assert all(not c.no_call for c in calls)


def test_cyrius_parses_cyp2d6():
    calls = parse_cyrius(FIX / "SYNTHETIC_cyrius.tsv")
    assert len(calls) == 1
    call = calls[0]
    assert call.gene == "CYP2D6"
    assert call.candidates == ["*1/*1"]
    assert call.copy_number == 2
    assert call.caller == "Cyrius"


def test_missing_diplotype_never_becomes_reference(tmp_path):
    # A TSV row with an empty diplotype cell is a no-call, never "*1".
    tsv = tmp_path / "aldy.tsv"
    tsv.write_text("sample_id\tgene\tdiplotype\nS1\tCYP2D6\t\n", encoding="utf-8")
    call = parse_aldy(tsv)[0]
    assert call.no_call is True
    assert call.candidates == []