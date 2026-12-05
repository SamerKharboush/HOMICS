"""EvidenceGraph — SQLAlchemy 2.x Core store over SQLite (tests) / PostgreSQL (prod).

Tables ``entities``, ``edges``, ``provenance`` (addendum §8.6). Edges are unique
on ``(source, type, target, provenance.source_id)``; a duplicate ``add_edge`` is a
no-op returning the existing edge. Edges are never deleted — ``supersede_edge``
marks the old edge with ``superseded_by``. JSON export/import match the targetops
``evidence_graph.json`` shape (``schema_version``, ``nodes``, ``edges``,
``edge_count``, ``node_count``; per-edge ``provenance`` per SPEC §6.2).
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    create_engine,
    insert,
    select,
    update,
)
from sqlalchemy.engine import Engine

from evidencegraph.ids import validate_id
from evidencegraph.schema import (
    Edge,
    EdgeType,
    Entity,
    EntityType,
    Provenance,
    check_endpoints,
)

SCHEMA_VERSION = "1.0"
SPEC_REF = "docs/spec/SPEC.md §6"


def normalise_database_url(url: str) -> str:
    """Map a bare ``postgresql://`` URL to the psycopg (v3) dialect.

    SQLAlchemy's ``postgresql://`` defaults to psycopg2, which is not installed;
    the platform ships ``psycopg[binary]`` (v3). Rewriting the scheme to
    ``postgresql+psycopg://`` selects that driver. Idempotent: an already
    dialect-qualified URL is returned unchanged. Single source of truth used by
    both the API's ``make_engine`` and this store's engine creation.
    """
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


metadata = MetaData()

entities = Table(
    "entities",
    metadata,
    Column("id", String, primary_key=True),
    Column("type", String, nullable=False),
    Column("attrs", JSON, nullable=False, default=dict),
    Index("ix_entities_type", "type"),
)

provenance = Table(
    "provenance",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("source_id", String, nullable=False),
    Column("source_type", String, nullable=False),
    Column("source_url", String, nullable=False),
    Column("evidence_type", String, nullable=False),
    Column("study_id", String),
    Column("cohort_id", String),
    Column("sample_count", Integer),
    Column("statistical_result", JSON),
    Column("confidence", Float),
    Column("extraction_method", String),
    Column("guideline_version", String),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

edges = Table(
    "edges",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("source_id", String, ForeignKey("entities.id"), nullable=False),
    Column("type", String, nullable=False),
    Column("target_id", String, ForeignKey("entities.id"), nullable=False),
    Column("provenance_id", Integer, ForeignKey("provenance.id"), nullable=False),
    Column("provenance_source_id", String, nullable=False),
    Column("superseded_by", Integer),
    UniqueConstraint(
        "source_id", "type", "target_id", "provenance_source_id",
        name="uq_edge_identity",
    ),
    Index("ix_edges_source", "source_id"),
    Index("ix_edges_target", "target_id"),
    Index("ix_edges_type", "type"),
)


def create_schema(engine: Engine) -> None:
    """Create the ``entities``/``edges``/``provenance`` tables if absent."""
    metadata.create_all(engine)


class EvidenceGraph:
    """Provenance-tracked evidence graph backed by a SQLAlchemy engine."""

    def __init__(self, engine_or_url: Engine | str) -> None:
        self.engine = (
            engine_or_url
            if isinstance(engine_or_url, Engine)
            else create_engine(normalise_database_url(engine_or_url))
        )
        create_schema(self.engine)

    # -- entities ---------------------------------------------------------
    def upsert_entity(self, entity: Entity) -> Entity:
        """Insert or merge by id; a conflicting entity type raises."""
        entity_id = validate_id(entity.id)
        attrs = dict(entity.model_extra or {})
        row = self._get_entity(entity_id)
        if row is None:
            with self.engine.begin() as conn:
                conn.execute(
                    insert(entities).values(
                        id=entity_id, type=entity.type.value, attrs=attrs
                    )
                )
            return entity
        if row["type"] != entity.type.value:
            raise ValueError(
                f"entity {entity_id} already exists as {row['type']!r}, "
                f"cannot retype to {entity.type.value!r}"
            )
        merged = {**row["attrs"], **attrs}
        with self.engine.begin() as conn:
            conn.execute(
                update(entities).where(entities.c.id == entity_id).values(attrs=merged)
            )
        return Entity(id=entity_id, type=entity.type, **merged)

    def _get_entity(self, entity_id: str) -> dict | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                select(entities).where(entities.c.id == entity_id)
            ).mappings().first()
        return dict(row) if row is not None else None

    def get_entity(self, entity_id: str) -> Entity | None:
        row = self._get_entity(validate_id(entity_id))
        if row is None:
            return None
        return Entity(id=row["id"], type=EntityType(row["type"]), **row["attrs"])

    # -- edges ------------------------------------------------------------
    def add_edge(self, edge: Edge) -> Edge:
        """Insert an edge; duplicate (source,type,target,source_id) is a no-op.

        Returns the stored edge — the existing one when the edge is a duplicate.
        """
        source_type = self._entity_type(edge.source_id)
        target_type = self._entity_type(edge.target_id)
        check_endpoints(edge.type, source_type, target_type)

        with self.engine.connect() as conn:
            existing = conn.execute(
                select(edges).where(
                    edges.c.source_id == edge.source_id,
                    edges.c.type == edge.type.value,
                    edges.c.target_id == edge.target_id,
                    edges.c.provenance_source_id == edge.provenance.source_id,
                )
            ).mappings().first()
        if existing is not None:
            return self._edge_from_row(existing)

        with self.engine.begin() as conn:
            prov_id = conn.execute(
                insert(provenance).values(**_prov_values(edge.provenance))
            ).inserted_primary_key[0]
            result = conn.execute(
                insert(edges).values(
                    source_id=edge.source_id,
                    type=edge.type.value,
                    target_id=edge.target_id,
                    provenance_id=prov_id,
                    provenance_source_id=edge.provenance.source_id,
                    superseded_by=edge.superseded_by,
                )
            )
            edge_id = result.inserted_primary_key[0]
            row = conn.execute(
                select(edges).where(edges.c.id == edge_id)
            ).mappings().first()
        return self._edge_from_row(row)

    def _entity_type(self, entity_id: str) -> EntityType | None:
        row = self._get_entity(validate_id(entity_id))
        return EntityType(row["type"]) if row is not None else None

    def _edge_from_row(self, row) -> Edge:
        with self.engine.connect() as conn:
            prov = conn.execute(
                select(provenance).where(provenance.c.id == row["provenance_id"])
            ).mappings().first()
        return Edge(
            source_id=row["source_id"],
            type=EdgeType(row["type"]),
            target_id=row["target_id"],
            provenance=_prov_from_row(prov),
            source_type=self._entity_type(row["source_id"]),
            target_type=self._entity_type(row["target_id"]),
            superseded_by=row["superseded_by"],
        )

    def supersede_edge(self, old: Edge, new: Edge) -> Edge:
        """Mark ``old`` superseded by ``new``; ``old`` is never deleted."""
        new_edge = self.add_edge(new)
        old_id = self._edge_id(old)
        new_id = self._edge_id(new_edge)
        if old_id is None or new_id is None:
            raise ValueError("both edges must be stored before superseding")
        with self.engine.begin() as conn:
            conn.execute(
                update(edges).where(edges.c.id == old_id).values(superseded_by=new_id)
            )
        old.superseded_by = new_id
        return old

    def _edge_id(self, edge: Edge) -> int | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                select(edges.c.id).where(
                    edges.c.source_id == edge.source_id,
                    edges.c.type == edge.type.value,
                    edges.c.target_id == edge.target_id,
                    edges.c.provenance_source_id == edge.provenance.source_id,
                )
            ).first()
        return int(row[0]) if row is not None else None

    def neighbors(
        self,
        entity_id: str,
        edge_types: list[EdgeType] | None = None,
        include_superseded: bool = False,
    ) -> list[str]:
        """Ids adjacent to ``entity_id``, optionally filtered by edge type."""
        entity_id = validate_id(entity_id)
        wanted = {t.value for t in edge_types} if edge_types else None
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(edges).where(
                    (edges.c.source_id == entity_id)
                    | (edges.c.target_id == entity_id)
                )
            ).mappings().all()
        found: set[str] = set()
        for row in rows:
            if wanted is not None and row["type"] not in wanted:
                continue
            if not include_superseded and row["superseded_by"] is not None:
                continue
            neighbor = row["target_id"] if row["source_id"] == entity_id else row["source_id"]
            found.add(neighbor)
        return sorted(found)

    def edges_for(self, entity_id: str) -> list[Edge]:
        """All edges where ``entity_id`` is the source or the target."""
        entity_id = validate_id(entity_id)
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(edges)
                .where(
                    (edges.c.source_id == entity_id) | (edges.c.target_id == entity_id)
                )
                .order_by(edges.c.id)
            ).mappings().all()
        return [self._edge_from_row(row) for row in rows]

    # -- integrity --------------------------------------------------------
    def verify(self) -> list[str]:
        """Return a list of integrity problems (empty list == healthy)."""
        problems: list[str] = []
        with self.engine.connect() as conn:
            entity_ids = {r[0] for r in conn.execute(select(entities.c.id)).all()}
            node_types = dict(conn.execute(select(entities.c.id, entities.c.type)).all())
            edge_rows = conn.execute(select(edges)).mappings().all()
            prov_ids = {r[0] for r in conn.execute(select(provenance.c.id)).all()}
        for row in edge_rows:
            if row["source_id"] not in entity_ids:
                problems.append(f"edge {row['id']}: dangling source {row['source_id']}")
            if row["target_id"] not in entity_ids:
                problems.append(f"edge {row['id']}: dangling target {row['target_id']}")
            if row["provenance_id"] not in prov_ids:
                problems.append(f"edge {row['id']}: missing provenance")
            s = node_types.get(row["source_id"])
            t = node_types.get(row["target_id"])
            if s is not None and t is not None:
                try:
                    check_endpoints(EdgeType(row["type"]), EntityType(s), EntityType(t))
                except ValueError as exc:
                    problems.append(f"edge {row['id']}: {exc}")
        return problems

    # -- JSON (targetops-compatible) --------------------------------------
    def to_json(self) -> dict:
        """Export the targetops ``evidence_graph.json`` shape."""
        with self.engine.connect() as conn:
            entity_rows = conn.execute(select(entities).order_by(entities.c.id)).mappings().all()
            edge_rows = conn.execute(select(edges).order_by(edges.c.id)).mappings().all()
            prov_rows = {
                r["id"]: r
                for r in conn.execute(select(provenance)).mappings().all()
            }
        nodes = [
            {"id": r["id"], "type": r["type"], **r["attrs"]} for r in entity_rows
        ]
        out_edges = [
            {
                "source": r["source_id"],
                "target": r["target_id"],
                "relation": r["type"],
                "provenance": _prov_json(prov_rows[r["provenance_id"]]),
            }
            for r in edge_rows
        ]
        return {
            "schema_version": SCHEMA_VERSION,
            "spec": SPEC_REF,
            "nodes": nodes,
            "edges": out_edges,
            "edge_count": len(out_edges),
            "node_count": len(nodes),
        }

    def ingest(self, result):
        """Load an ImportResult: upsert entities, then add edges. Returns self."""
        for entity in result.entities:
            self.upsert_entity(entity)
        for edge in result.edges:
            self.add_edge(edge)
        return self

    @classmethod
    def from_json(
        cls, data: dict, engine_or_url: Engine | str = "sqlite://"
    ) -> EvidenceGraph:
        """Load a targetops-shape dict into a fresh graph."""
        graph = cls(engine_or_url)
        node_types: dict[str, EntityType] = {}
        for node in data.get("nodes", []):
            entity = Entity(id=node["id"], type=EntityType(node["type"]))
            extra = {k: v for k, v in node.items() if k not in {"id", "type"}}
            if extra:
                entity = Entity(id=entity.id, type=entity.type, **extra)
            graph.upsert_entity(entity)
            node_types[entity.id] = entity.type
        for raw in data.get("edges", []):
            edge = Edge(
                source_id=raw["source"],
                type=EdgeType(raw["relation"]),
                target_id=raw["target"],
                provenance=Provenance.model_validate(raw["provenance"]),
                source_type=node_types.get(raw["source"]),
                target_type=node_types.get(raw["target"]),
            )
            graph.add_edge(edge)
        return graph


def _prov_values(prov: Provenance) -> dict:
    return {
        "source_id": prov.source_id,
        "source_type": prov.source_type,
        "source_url": prov.source_url,
        "evidence_type": prov.evidence_type,
        "study_id": prov.study_id,
        "cohort_id": prov.cohort_id,
        "sample_count": prov.sample_count,
        "statistical_result": prov.statistical_result,
        "confidence": prov.confidence,
        "extraction_method": prov.extraction_method,
        "guideline_version": prov.guideline_version,
        "created_at": prov.created_at.astimezone(UTC),
    }


def _prov_from_row(row) -> Provenance:
    return Provenance(
        source_id=row["source_id"],
        source_type=row["source_type"],
        source_url=row["source_url"],
        evidence_type=row["evidence_type"],
        study_id=row["study_id"],
        cohort_id=row["cohort_id"],
        sample_count=row["sample_count"],
        statistical_result=row["statistical_result"],
        confidence=row["confidence"],
        extraction_method=row["extraction_method"],
        guideline_version=row["guideline_version"],
        created_at=row["created_at"],
    )


def _prov_json(row) -> dict:
    created = row["created_at"]
    if isinstance(created, datetime) and created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    return {
        "source_id": row["source_id"],
        "source_type": row["source_type"],
        "source_url": row["source_url"],
        "evidence_type": row["evidence_type"],
        "study_id": row["study_id"],
        "cohort_id": row["cohort_id"],
        "sample_count": row["sample_count"],
        "statistical_result": row["statistical_result"],
        "confidence": row["confidence"],
        "extraction_method": row["extraction_method"],
        "guideline_version": row["guideline_version"],
        "created_at": created.isoformat() if isinstance(created, datetime) else created,
    }