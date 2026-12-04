"""evidencegraph — shared, provenance-tracked evidence graph (SPEC §6, addendum §8.6).

Typed entities and typed, provenance-carrying edges joining the P4/P5/P6 engines.
Storage is SQLAlchemy 2.x Core over SQLite (tests) or PostgreSQL (prod).
"""
from __future__ import annotations

from evidencegraph.ids import ALLOWED_NAMESPACES, parse_id, validate_id
from evidencegraph.importers import ImportResult, import_targetops_graph
from evidencegraph.schema import (
    EDGE_ENDPOINTS,
    Edge,
    EdgeType,
    Entity,
    EntityType,
    Provenance,
    check_endpoints,
)
from evidencegraph.store import EvidenceGraph, create_schema

__all__ = [
    "ALLOWED_NAMESPACES",
    "EDGE_ENDPOINTS",
    "Entity",
    "EntityType",
    "Edge",
    "EdgeType",
    "EvidenceGraph",
    "ImportResult",
    "import_targetops_graph",
    "Provenance",
    "check_endpoints",
    "create_schema",
    "parse_id",
    "validate_id",
]

__version__ = "0.1.0"