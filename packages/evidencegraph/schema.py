"""Typed entities, typed edges, per-edge provenance and the endpoint table.

Entity types and relationship types are the enumerations of SPEC §6.1;
per-edge provenance fields are exactly SPEC §6.2. An edge is only valid between
endpoint pairs the ``EDGE_ENDPOINTS`` table permits, so a malformed link (e.g. a
gene expressed by a drug) fails at construction time rather than at query time.
"""
from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from evidencegraph.ids import parse_id


class EntityType(StrEnum):
    """The 16 entity types of SPEC §6.1."""

    DISEASE = "Disease"
    COHORT = "Patient cohort"
    CELL_POPULATION = "Cell population"
    GENE = "Gene"
    PATHWAY = "Pathway"
    DRUG = "Drug"
    PROTEIN_TARGET = "Protein target"
    VARIANT = "Variant"
    STAR_ALLELE = "Star allele"
    DIPLOTYPE = "Diplotype"
    PHENOTYPE = "Phenotype"
    ADVERSE_EVENT = "Adverse event"
    PUBLICATION = "Publication"
    GUIDELINE = "Guideline"
    MODEL = "Model"
    PREDICTION = "Prediction"


class EdgeType(StrEnum):
    """The 13 relationship types of SPEC §6.1."""

    HAS_CELL_POPULATION = "HAS_CELL_POPULATION"
    EXPRESSES = "EXPRESSES"
    ACTIVATES = "ACTIVATES"
    ASSOCIATED_WITH = "ASSOCIATED_WITH"
    HAS_EVIDENCE = "HAS_EVIDENCE"
    SUPPORTS = "SUPPORTS"
    TARGETED_BY = "TARGETED_BY"
    PARTICIPATES_IN = "PARTICIPATES_IN"
    LINKED_TO = "LINKED_TO"
    HAS_VARIANT = "HAS_VARIANT"
    DEFINES = "DEFINES"
    TRANSLATES_TO = "TRANSLATES_TO"
    ANNOTATES = "ANNOTATES"


class Provenance(BaseModel):
    """Per-edge provenance — the exact field set of SPEC §6.2.

    ``created_at`` is always timezone-aware. Extra keys emitted by the targetops
    writer (``source``, ``version``, ``retrieved_at``, ``run_id``) are ignored on
    load; the twelve SPEC fields are what the graph stores and re-exports.
    """

    model_config = ConfigDict(extra="ignore")

    source_id: str
    source_type: str
    source_url: str
    evidence_type: str
    study_id: str | None = None
    cohort_id: str | None = None
    sample_count: int | None = None
    statistical_result: dict | None = None
    confidence: float | None = None
    extraction_method: str | None = None
    guideline_version: str | None = None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class Entity(BaseModel):
    """A node: namespaced id (addendum §8.6) + entity type + free attributes."""

    model_config = ConfigDict(extra="allow")

    id: str
    type: EntityType

    @field_validator("id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        parse_id(value)  # raises ValueError on unknown namespace / bad shape
        return value


class Edge(BaseModel):
    """A typed, provenance-carrying link between two entities.

    ``source_type``/``target_type`` are the resolved entity types of the
    endpoints; they let construction enforce the ``EDGE_ENDPOINTS`` table.
    ``superseded_by`` points at the edge that replaced this one — an edge is
    never deleted, only marked.
    """

    model_config = ConfigDict(extra="ignore")

    source_id: str
    type: EdgeType
    target_id: str
    provenance: Provenance
    source_type: EntityType | None = None
    target_type: EntityType | None = None
    superseded_by: int | None = None

    @field_validator("source_id", "target_id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        parse_id(value)
        return value

    @model_validator(mode="after")
    def _endpoints_allowed(self) -> Edge:
        check_endpoints(self.type, self.source_type, self.target_type)
        return self


# EdgeType -> set of allowed (source EntityType, target EntityType) pairs.
#
# Derived from the meaning of each relationship in SPEC §6.1 and the blueprint.
# Two SPEC §6.2 cautions are baked in: an expressed gene is *not* causal, so
# EXPRESSES / ASSOCIATED_WITH only connect observational or attribute-like
# entity types (never a Drug dosing a target); a literature mention is *not*
# causal either, so HAS_EVIDENCE / SUPPORTS / ANNOTATES attach a source
# (Publication/Guideline/Model) to a claim and never assert a mechanism.
EDGE_ENDPOINTS: dict[EdgeType, frozenset[tuple[EntityType, EntityType]]] = {
    # A cohort/data-holding entity contains cell populations.
    EdgeType.HAS_CELL_POPULATION: frozenset({(EntityType.COHORT, EntityType.CELL_POPULATION)}),
    # Observational, non-causal: gene product measured in a cell population.
    EdgeType.EXPRESSES: frozenset({(EntityType.GENE, EntityType.CELL_POPULATION)}),
    # Causal signalling: a gene/protein product turns a pathway on.
    EdgeType.ACTIVATES: frozenset(
        {
            (EntityType.GENE, EntityType.PATHWAY),
            (EntityType.PROTEIN_TARGET, EntityType.PATHWAY),
        }
    ),
    # Non-causal association/co-occurrence between genetics and phenotype.
    EdgeType.ASSOCIATED_WITH: frozenset(
        {
            (EntityType.GENE, EntityType.DISEASE),
            (EntityType.GENE, EntityType.PHENOTYPE),
            (EntityType.GENE, EntityType.CELL_POPULATION),
            (EntityType.VARIANT, EntityType.PHENOTYPE),
            (EntityType.VARIANT, EntityType.DISEASE),
            (EntityType.VARIANT, EntityType.ADVERSE_EVENT),
        }
    ),
    # Non-causal: a source asserts evidence about an entity.
    EdgeType.HAS_EVIDENCE: frozenset(
        {
            (EntityType.PUBLICATION, EntityType.GENE),
            (EntityType.PUBLICATION, EntityType.VARIANT),
            (EntityType.PUBLICATION, EntityType.ADVERSE_EVENT),
            (EntityType.PUBLICATION, EntityType.PREDICTION),
        }
    ),
    # Non-causal: a source backs a derived claim (prediction/model).
    EdgeType.SUPPORTS: frozenset(
        {
            (EntityType.PUBLICATION, EntityType.PREDICTION),
            (EntityType.PUBLICATION, EntityType.MODEL),
            (EntityType.GUIDELINE, EntityType.PREDICTION),
            (EntityType.MODEL, EntityType.PREDICTION),
        }
    ),
    # A target (protein/gene) is druggable by a compound.
    EdgeType.TARGETED_BY: frozenset(
        {
            (EntityType.PROTEIN_TARGET, EntityType.DRUG),
            (EntityType.GENE, EntityType.DRUG),
        }
    ),
    # Membership in a biological process/pathway.
    EdgeType.PARTICIPATES_IN: frozenset(
        {
            (EntityType.GENE, EntityType.PATHWAY),
            (EntityType.PROTEIN_TARGET, EntityType.PATHWAY),
            (EntityType.VARIANT, EntityType.PATHWAY),
        }
    ),
    # Generic non-causal link between loosely related entities.
    EdgeType.LINKED_TO: frozenset(
        {
            (EntityType.GENE, EntityType.DISEASE),
            (EntityType.PROTEIN_TARGET, EntityType.DISEASE),
            (EntityType.DRUG, EntityType.DISEASE),
            (EntityType.PREDICTION, EntityType.COHORT),
        }
    ),
    # A gene/protein carries a variant.
    EdgeType.HAS_VARIANT: frozenset(
        {
            (EntityType.GENE, EntityType.VARIANT),
            (EntityType.PROTEIN_TARGET, EntityType.VARIANT),
        }
    ),
    # A star allele defines a diplotype; a gene defines its star alleles.
    EdgeType.DEFINES: frozenset(
        {
            (EntityType.GENE, EntityType.STAR_ALLELE),
            (EntityType.STAR_ALLELE, EntityType.DIPLOTYPE),
        }
    ),
    # CPIC: a diplotype/star allele calls a phenotype.
    EdgeType.TRANSLATES_TO: frozenset(
        {
            (EntityType.DIPLOTYPE, EntityType.PHENOTYPE),
            (EntityType.STAR_ALLELE, EntityType.PHENOTYPE),
            (EntityType.VARIANT, EntityType.PHENOTYPE),
        }
    ),
    # Non-causal annotation by an external source or guideline.
    EdgeType.ANNOTATES: frozenset(
        {
            (EntityType.PUBLICATION, EntityType.GENE),
            (EntityType.PUBLICATION, EntityType.DRUG),
            (EntityType.GUIDELINE, EntityType.DRUG),
            (EntityType.GUIDELINE, EntityType.PHENOTYPE),
            (EntityType.MODEL, EntityType.PREDICTION),
        }
    ),
}


def check_endpoints(
    edge_type: EdgeType,
    source_type: EntityType | None,
    target_type: EntityType | None,
) -> None:
    """Raise ``ValueError`` when the (source, target) pair is disallowed.

    If either endpoint type is unknown (``None``), the check is skipped so a
    graph can be loaded before every node's type is resolved.
    """
    if source_type is None or target_type is None:
        return
    allowed = EDGE_ENDPOINTS.get(edge_type, frozenset())
    if (source_type, target_type) not in allowed:
        pairs = sorted((s.value, t.value) for s, t in allowed)
        raise ValueError(
            f"edge {edge_type.value} does not allow "
            f"({source_type.value} -> {target_type.value}); allowed: {pairs}"
        )