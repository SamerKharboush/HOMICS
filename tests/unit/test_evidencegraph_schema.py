"""Unit tests for entity/edge schema + endpoint-type enforcement (SPEC §6.1/§6.2)."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from evidencegraph.schema import (
    EDGE_ENDPOINTS,
    Edge,
    EdgeType,
    Entity,
    EntityType,
    Provenance,
)


def _prov() -> Provenance:
    return Provenance(
        source_id="PMID:12345",
        source_type="Publication",
        source_url="https://pubmed.ncbi.nlm.nih.gov/12345/",
        evidence_type="differential_expression",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_entity_and_edge_types_cover_spec():
    assert len(EntityType) == 16
    assert len(EdgeType) == 13


def test_expressed_gene_not_causal_endpoint():
    # EXPRESSES connects a gene to a cell population only — never a drug.
    assert (EntityType.GENE, EntityType.CELL_POPULATION) in EDGE_ENDPOINTS[EdgeType.EXPRESSES]
    assert (EntityType.DRUG, EntityType.CELL_POPULATION) not in EDGE_ENDPOINTS[EdgeType.EXPRESSES]


def test_literature_edge_not_causal_endpoint():
    # HAS_EVIDENCE attaches a Publication to a claim, never asserts a mechanism.
    assert (EntityType.PUBLICATION, EntityType.GENE) in EDGE_ENDPOINTS[EdgeType.HAS_EVIDENCE]
    assert (EntityType.PUBLICATION, EntityType.DRUG) not in EDGE_ENDPOINTS[EdgeType.HAS_EVIDENCE]


def test_valid_edge_constructs():
    edge = Edge(
        source_id="HGNC:TP53",
        type=EdgeType.EXPRESSES,
        target_id="CL:0000182",
        provenance=_prov(),
        source_type=EntityType.GENE,
        target_type=EntityType.CELL_POPULATION,
    )
    assert edge.type is EdgeType.EXPRESSES


def test_disallowed_endpoints_raise_on_construction():
    with pytest.raises(ValueError, match="does not allow"):
        Edge(
            source_id="RXNORM:1191",
            type=EdgeType.EXPRESSES,
            target_id="CL:0000182",
            provenance=_prov(),
            source_type=EntityType.DRUG,
            target_type=EntityType.CELL_POPULATION,
        )


def test_created_at_is_timezone_aware():
    prov = Provenance(
        source_id="PMID:1",
        source_type="Publication",
        source_url="https://x",
        evidence_type="x",
        created_at=datetime(2026, 1, 1),  # naive -> coerced to UTC
    )
    assert prov.created_at.tzinfo is not None


def test_bad_namespace_entity_rejected():
    with pytest.raises(ValueError, match="unknown namespace"):
        Entity(id="FOO:bar", type=EntityType.GENE)