"""Unit tests for JSON round-trip (targetops ``evidence_graph.json`` shape)."""
from __future__ import annotations

from datetime import UTC, datetime

from evidencegraph.schema import Edge, EdgeType, Entity, EntityType, Provenance
from evidencegraph.store import EvidenceGraph


def _prov(source_id: str = "PMID:12345", **extra) -> Provenance:
    base = dict(
        source_id=source_id,
        source_type="Publication",
        source_url="https://pubmed.ncbi.nlm.nih.gov/12345/",
        evidence_type="differential_expression",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    base.update(extra)
    return Provenance(**base)


def _small_graph() -> EvidenceGraph:
    g = EvidenceGraph("sqlite://")
    g.upsert_entity(Entity(id="HGNC:TP53", type=EntityType.GENE, label="TP53"))
    g.upsert_entity(Entity(id="CL:0000182", type=EntityType.CELL_POPULATION))
    g.upsert_entity(Entity(id="MONDO:0007256", type=EntityType.DISEASE))
    g.add_edge(Edge(
        source_id="HGNC:TP53", type=EdgeType.EXPRESSES, target_id="CL:0000182",
        provenance=_prov(), source_type=EntityType.GENE,
        target_type=EntityType.CELL_POPULATION,
    ))
    g.add_edge(Edge(
        source_id="HGNC:TP53", type=EdgeType.ASSOCIATED_WITH, target_id="MONDO:0007256",
        provenance=_prov("PMID:999"), source_type=EntityType.GENE,
        target_type=EntityType.DISEASE,
    ))
    return g


def test_roundtrip_synthetic_graph():
    g = _small_graph()
    data = g.to_json()
    assert data["schema_version"] == "1.0"
    assert data["node_count"] == 3 and data["edge_count"] == 2
    restored = EvidenceGraph.from_json(data)
    assert restored.to_json() == data
    assert restored.verify() == []


def test_targetops_writer_shape_roundtrip():
    # Mirrors packages/targetops/ranking/evidence.py build_evidence_graph output:
    # nodes carry id/type + attrs; edges carry source/target/relation/provenance;
    # provenance carries the SPEC §6.2 fields plus writer extras (source, version,
    # retrieved_at, run_id) that must be ignored on load.
    fixture = {
        "schema_version": "1.0",
        "spec": "docs/spec/SPEC.md §6",
        "nodes": [
            {"id": "HGNC:TP53", "type": "Gene", "label": "TP53"},
            {"id": "CL:0000182", "type": "Cell population", "dataset": "GSE151530"},
        ],
        "edges": [
            {
                "source": "HGNC:TP53",
                "target": "CL:0000182",
                "relation": "EXPRESSES",
                "provenance": {
                    "source_id": "pseudobulk_counts.parquet",
                    "source_type": "pseudobulk_counts.parquet",
                    "source": "pseudobulk_counts.parquet",
                    "source_url": "outputs/hcc-discovery-v0.1",
                    "version": "0.1",
                    "evidence_type": "malignant_specificity",
                    "study_id": "hcc-discovery-v0.1",
                    "cohort_id": "GSE151530",
                    "sample_count": None,
                    "statistical_result": {"log2FC": 1.5},
                    "confidence": None,
                    "extraction_method": "pseudobulk mean comparison",
                    "guideline_version": None,
                    "retrieved_at": "2026-01-01T00:00:00+00:00",
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "run_id": "abc123",
                },
            }
        ],
        "edge_count": 1,
        "node_count": 2,
    }
    g = EvidenceGraph.from_json(fixture)
    assert g.verify() == []
    out = g.to_json()
    assert out["node_count"] == 2 and out["edge_count"] == 1
    prov = out["edges"][0]["provenance"]
    # writer extras are dropped; SPEC §6.2 fields survive
    assert "run_id" not in prov and "version" not in prov
    assert prov["source_id"] == "pseudobulk_counts.parquet"
    assert prov["statistical_result"] == {"log2FC": 1.5}
    assert prov["created_at"].startswith("2026-01-01T00:00:00")