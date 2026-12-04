"""Import the REAL targetops build_evidence_graph output into the graph store."""
from __future__ import annotations

import pandas as pd
from evidencegraph.importers import import_targetops_graph
from evidencegraph.schema import EdgeType, EntityType
from evidencegraph.store import EvidenceGraph
from targetops.ranking.evidence import build_evidence_graph


def _tiny_inputs() -> dict:
    candidates = pd.DataFrame(
        [
            {
                "gene": "TP53",
                "cell_type": "Malignant cells",
                "evidence_sources": "pseudobulk_counts.parquet",
                "malignant_specificity_log2": None,
                "patient_consistency": None,
            }
        ]
    )
    de = pd.DataFrame(
        columns=["cell_type", "gene", "log2FC", "padj", "contrast", "n_patients"]
    )
    pathway = pd.DataFrame(
        [
            {
                "source": "REACTOME_CELL_CYCLE",
                "source_type": "reactome",
                "padj": 0.01,
                "score": 1.0,
                "cell_type": "Malignant cells",
                "resource_version": "v1",
            }
        ]
    )
    cohort = pd.DataFrame([{"patient_id": "H08"}])
    cfg = {
        "open_targets": {"enabled": True, "api_version": "v4", "api": "http://unused"},
        "disease_id": "EFO_0000182",
    }
    return {
        "candidates": candidates,
        "de": de,
        "pathway": pathway,
        "cohort": cohort,
        "run_id": "testrun",
        "cfg": cfg,
    }


def test_import_real_targetops_graph():
    data = build_evidence_graph(**_tiny_inputs())

    result = import_targetops_graph(data)

    # Mapped entities use the new namespaces.
    entity_ids = {e.id for e in result.entities}
    assert "HGNC:TP53" in entity_ids
    assert "CELLPOP:GSE151530/Malignant cells" in entity_ids
    assert "EFO:0000182" in entity_ids
    assert "COHORT:GSE151530" in entity_ids
    assert "PATHWAY:REACTOME_CELL_CYCLE" in entity_ids

    # EXPRESSES (gene -> cell population) survives the mapping.
    expresses = [e for e in result.edges if e.type is EdgeType.EXPRESSES]
    assert expresses
    assert all(e.source_type is EntityType.GENE for e in expresses)

    # Unmapped: Sample + Source nodes, ENRICHED_IN relation, and edges whose
    # endpoints (Source) could not be mapped. Counts must be exact, never silent.
    assert result.unmapped["node:Sample"]["count"] == 1
    assert result.unmapped["node:Source"]["count"] == 2
    assert result.unmapped["edge:ENRICHED_IN"]["count"] == 1
    # HAS_EVIDENCE (Source->Gene) and ANNOTATES (Source->Gene) dropped: Source unmapped.
    assert result.unmapped["edge:HAS_EVIDENCE"]["count"] == 1
    assert result.unmapped["edge:ANNOTATES"]["count"] == 1

    # Ingest into sqlite and confirm a clean graph with the mapped content.
    graph = EvidenceGraph("sqlite://").ingest(result)
    assert graph.verify() == []
    assert graph.get_entity("HGNC:TP53").type is EntityType.GENE
    assert graph.get_entity("CELLPOP:GSE151530/Malignant cells") is not None
    json_edges = graph.to_json()["edges"]
    assert any(e["relation"] == "EXPRESSES" for e in json_edges)