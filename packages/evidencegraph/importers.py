"""Import the real ``evidence_graph.json`` produced by ``targetops.ranking.evidence``.

``build_evidence_graph`` references nodes by ``"<NodeType>:<id>"`` (Gene,
CellPopulation, Pathway, Dataset, Sample, Source) and emits a relation
(``ENRICHED_IN``) that is outside the SPEC §6.1 enum. This module maps the
targetops shapes onto namespaced graph entities/edges without loss: anything it
cannot map faithfully is recorded in ``ImportResult.unmapped`` (with counts per
kind and the original refs) rather than silently dropped.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from evidencegraph.ids import validate_id
from evidencegraph.schema import (
    EDGE_ENDPOINTS,
    Edge,
    EdgeType,
    Entity,
    EntityType,
    Provenance,
)


@dataclass
class ImportResult:
    """Mapped entities/edges plus a per-(kind, label) record of what was skipped."""

    entities: list[Entity] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    # key "<kind>:<label>" -> {"count": int, "refs": [original ref, ...]}
    unmapped: dict[str, dict] = field(default_factory=dict)


def _record(unmapped: dict[str, dict], kind: str, label: str, ref: object) -> None:
    entry = unmapped.setdefault(f"{kind}:{label}", {"count": 0, "refs": []})
    entry["count"] += 1
    entry["refs"].append(ref)


def _map_node(node: dict) -> tuple[str, EntityType] | None:
    """Map a targetops ``<NodeType>:<local>`` node to (namespaced id, type).

    Returns ``None`` for node types with no faithful mapping (Sample, Source).
    """
    node_type = str(node["type"])
    local = str(node["id"])
    if node_type == "Gene":
        return f"HGNC:{local}", EntityType.GENE
    if node_type == "CellPopulation":
        dataset = str(node.get("dataset", "unknown"))
        return f"CELLPOP:{dataset}/{local}", EntityType.CELL_POPULATION
    if node_type == "Pathway":
        return f"PATHWAY:{local}", EntityType.PATHWAY
    if node_type == "Dataset":
        if local.startswith("EFO_"):
            return f"EFO:{local[4:]}", EntityType.DISEASE
        return f"COHORT:{local}", EntityType.COHORT
    return None


def import_targetops_graph(data: dict) -> ImportResult:
    """Map a ``build_evidence_graph`` dict onto graph entities/edges."""
    result = ImportResult()

    # original node id -> (mapped id, EntityType)
    id_map: dict[str, tuple[str, EntityType]] = {}
    for node in data.get("nodes", []):
        original = f"{node['type']}:{node['id']}"
        mapped = _map_node(node)
        if mapped is None:
            _record(result.unmapped, "node", str(node["type"]), original)
            continue
        mapped_id, entity_type = mapped
        extras = {k: v for k, v in node.items() if k not in {"id", "type"}}
        try:
            entity = Entity(id=validate_id(mapped_id), type=entity_type, **extras)
        except ValueError:
            _record(result.unmapped, "node", str(node["type"]), original)
            continue
        result.entities.append(entity)
        id_map[original] = (entity.id, entity.type)

    for raw in data.get("edges", []):
        relation = str(raw["relation"])
        source = str(raw["source"])
        target = str(raw["target"])
        ref = {"source": source, "target": target, "relation": relation}

        try:
            edge_type = EdgeType(relation)
        except ValueError:
            _record(result.unmapped, "edge", relation, ref)
            continue

        endpoints = id_map.get(source), id_map.get(target)
        if endpoints[0] is None or endpoints[1] is None:
            _record(result.unmapped, "edge", relation, ref)
            continue
        (source_id, source_type), (target_id, target_type) = endpoints

        if (source_type, target_type) not in EDGE_ENDPOINTS.get(edge_type, frozenset()):
            _record(result.unmapped, "edge", relation, ref)
            continue

        try:
            provenance = Provenance.model_validate(raw.get("provenance", {}))
        except ValueError:
            _record(result.unmapped, "edge", relation, ref)
            continue

        result.edges.append(
            Edge(
                source_id=source_id,
                type=edge_type,
                target_id=target_id,
                provenance=provenance,
                source_type=source_type,
                target_type=target_type,
            )
        )

    return result