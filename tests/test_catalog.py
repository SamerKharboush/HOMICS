"""Tests for ticket 01 — dataset catalog schema + dataset card."""
from __future__ import annotations

import pytest
from omicsops import catalog


def test_manifest_loads_and_is_valid():
    m = catalog.load_manifest()
    assert m.name == "hcc-discovery-v0.1"
    accs = {d.accession for d in m.datasets}
    assert accs == {"GSE151530", "GSE189903", "GSE326201"}
    for d in m.datasets:
        assert d.organism
        assert d.reference_build
        assert d.licence
        assert d.source_url.startswith("https://")


def test_all_three_accessions_verified():
    m = catalog.load_manifest()
    for d in m.datasets:
        assert d.verified is True, f"{d.accession} not verified"
        assert d.verification_note


def test_gse151530_sample_count_matches_observation():
    m = catalog.load_manifest()
    d = m.by_accession("GSE151530")
    assert d is not None
    assert d.expected_samples == 46  # observed on GEO 2026-11-25


def test_write_dataset_card(tmp_path):
    m = catalog.load_manifest()
    out = catalog.write_dataset_card(m, tmp_path / "dataset_card.yaml")
    assert out.exists()
    import yaml

    card = yaml.safe_load(out.read_text(encoding="utf-8"))
    assert len(card["datasets"]) == 3
    assert card["datasets"][0]["accession"] == "GSE151530"


def test_schema_rejects_missing_required_field():
    import pydantic

    with pytest.raises(pydantic.ValidationError):
        catalog.DatasetEntry(role="x", organism="Homo sapiens")  # no accession/url/build/licence