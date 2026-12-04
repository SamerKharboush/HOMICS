"""Unit tests for the EvidenceGraph store: merge, dedupe, supersession, verify."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from evidencegraph.schema import Edge, EdgeType, Entity, EntityType, Provenance
from evidencegraph.store import EvidenceGraph, edges, provenance
from sqlalchemy import insert


@pytest.fixture
def graph() -> EvidenceGraph:
    engine = "sqlite://"
    g = EvidenceGraph(engine)
    return g


def _prov(source_id: str = "PMID:12345") -> Provenance:
    return Provenance(
        source_id=source_id,
        source_type="Publication",
        source_url="https://pubmed.ncbi.nlm.nih.gov/12345/",
        evidence_type="differential_expression",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def _edge(source: str, target: str, etype: EdgeType, st: EntityType, tt: EntityType,
          source_id: str = "PMID:12345") -> Edge:
    return Edge(
        source_id=source, type=etype, target_id=target, provenance=_prov(source_id),
        source_type=st, target_type=tt,
    )


def test_merge_same_id_same_type(graph):
    graph.upsert_entity(Entity(id="HGNC:TP53", type=EntityType.GENE, role="tumour"))
    graph.upsert_entity(Entity(id="HGNC:TP53", type=EntityType.GENE, tissue="liver"))
    got = graph.get_entity("HGNC:TP53")
    assert got.type is EntityType.GENE
    assert got.model_extra["role"] == "tumour"
    assert got.model_extra["tissue"] == "liver"


def test_merge_conflicting_type_raises(graph):
    graph.upsert_entity(Entity(id="HGNC:TP53", type=EntityType.GENE))
    with pytest.raises(ValueError, match="cannot retype"):
        graph.upsert_entity(Entity(id="HGNC:TP53", type=EntityType.DRUG))


def test_duplicate_edge_is_noop(graph):
    graph.upsert_entity(Entity(id="HGNC:TP53", type=EntityType.GENE))
    graph.upsert_entity(Entity(id="CL:0000182", type=EntityType.CELL_POPULATION))
    e = _edge("HGNC:TP53", "CL:0000182", EdgeType.EXPRESSES, EntityType.GENE,
              EntityType.CELL_POPULATION)
    first = graph.add_edge(e)
    second = graph.add_edge(e)
    assert len(graph.edges_for("HGNC:TP53")) == 1
    assert first.superseded_by is None and second.superseded_by is None


def test_supersede_and_neighbors_filtering(graph):
    graph.upsert_entity(Entity(id="HGNC:TP53", type=EntityType.GENE))
    graph.upsert_entity(Entity(id="MONDO:0007256", type=EntityType.DISEASE))
    graph.upsert_entity(Entity(id="EFO:0000500", type=EntityType.PHENOTYPE))
    old = graph.add_edge(_edge("HGNC:TP53", "MONDO:0007256", EdgeType.ASSOCIATED_WITH,
                               EntityType.GENE, EntityType.DISEASE))
    new = _edge("HGNC:TP53", "EFO:0000500", EdgeType.ASSOCIATED_WITH,
                EntityType.GENE, EntityType.PHENOTYPE)
    graph.supersede_edge(old, new)
    assert graph.neighbors("HGNC:TP53") == ["EFO:0000500"]
    assert graph.neighbors("HGNC:TP53", include_superseded=True) == [
        "EFO:0000500", "MONDO:0007256"
    ]
    # old edge is retained, only marked
    assert any(e.superseded_by is not None for e in graph.edges_for("HGNC:TP53"))


def test_neighbors_edge_type_filter(graph):
    graph.upsert_entity(Entity(id="HGNC:TP53", type=EntityType.GENE))
    graph.upsert_entity(Entity(id="CL:0000182", type=EntityType.CELL_POPULATION))
    graph.upsert_entity(Entity(id="MONDO:0007256", type=EntityType.DISEASE))
    graph.add_edge(_edge("HGNC:TP53", "CL:0000182", EdgeType.EXPRESSES,
                         EntityType.GENE, EntityType.CELL_POPULATION))
    graph.add_edge(_edge("HGNC:TP53", "MONDO:0007256", EdgeType.ASSOCIATED_WITH,
                         EntityType.GENE, EntityType.DISEASE))
    assert graph.neighbors("HGNC:TP53", edge_types=[EdgeType.EXPRESSES]) == ["CL:0000182"]


def test_verify_clean(graph):
    graph.upsert_entity(Entity(id="HGNC:TP53", type=EntityType.GENE))
    graph.upsert_entity(Entity(id="CL:0000182", type=EntityType.CELL_POPULATION))
    graph.add_edge(_edge("HGNC:TP53", "CL:0000182", EdgeType.EXPRESSES,
                         EntityType.GENE, EntityType.CELL_POPULATION))
    assert graph.verify() == []


def test_verify_dangling_endpoint(graph):
    graph.upsert_entity(Entity(id="CL:0000182", type=EntityType.CELL_POPULATION))
    # source HGNC:TP53 never upserted -> dangling
    graph.add_edge(_edge("HGNC:TP53", "CL:0000182", EdgeType.EXPRESSES,
                         EntityType.GENE, EntityType.CELL_POPULATION))
    problems = graph.verify()
    assert any("dangling source" in p for p in problems)


def test_verify_missing_provenance(graph):
    graph.upsert_entity(Entity(id="HGNC:TP53", type=EntityType.GENE))
    graph.upsert_entity(Entity(id="CL:0000182", type=EntityType.CELL_POPULATION))
    with graph.engine.begin() as conn:
        conn.execute(insert(edges).values(
            source_id="HGNC:TP53", type="EXPRESSES", target_id="CL:0000182",
            provenance_id=999, provenance_source_id="PMID:12345", superseded_by=None,
        ))
    assert any("missing provenance" in p for p in graph.verify())


def test_verify_disallowed_endpoint_types(graph):
    graph.upsert_entity(Entity(id="RXNORM:1191", type=EntityType.DRUG))
    graph.upsert_entity(Entity(id="CL:0000182", type=EntityType.CELL_POPULATION))
    with graph.engine.begin() as conn:
        prov_id = conn.execute(insert(provenance).values(
            source_id="PMID:1", source_type="Publication", source_url="https://x",
            evidence_type="x", created_at=datetime(2026, 1, 1, tzinfo=UTC),
        )).inserted_primary_key[0]
        conn.execute(insert(edges).values(
            source_id="RXNORM:1191", type="EXPRESSES", target_id="CL:0000182",
            provenance_id=prov_id, provenance_source_id="PMID:1", superseded_by=None,
        ))
    assert any("does not allow" in p for p in graph.verify())