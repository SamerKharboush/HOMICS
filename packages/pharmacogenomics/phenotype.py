"""Diplotype → phenotype translation driven ENTIRELY by data tables.

CPIC/DPWG allele-function and activity values are NEVER hand-typed here. The
translator reads a table file (``configs/pgx/phenotypes.yaml`` in production,
``tests/fixtures/pgx/SYNTHETIC_phenotypes.yaml`` in tests) with this shape::

    name: CPIC
    version: "2026.01"
    genes:
      CYP2D6:
        activity: {"*1": 1.0, "*2": 1.0, "*4": 0.0}   # allele -> value
        ranges:                                        # inclusive [min, max]
          - {min: 2.0, phenotype: Ultrarapid Metabolizer}
          - {min: 1.5, max: 2.0, phenotype: Normal Metabolizer}
          - {min: 0.5, max: 1.0, phenotype: Intermediate Metabolizer}
          - {min: 0.0, max: 0.5, phenotype: Poor Metabolizer}
      TPMT:
        explicit: {"*1/*1": Normal Metabolizer, "*1/*2": Intermediate Metabolizer}

Diplotype parsing splits ``*a/*b``; any allele absent from the table, or an
unresolved consensus, yields ``Indeterminate`` — never ``Normal``.

Guideline precedence CPIC &gt; DPWG &gt; FDA; a newer version supersedes an older
one (the old record is kept, marked ``superseded`` with ``superseded_by``).
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from pharmacogenomics.models import ConsensusCall, ConsensusStatus, PhenotypeCall

INDETERMINATE = "Indeterminate"

# Lower rank = higher precedence (addendum §8.2: CPIC > DPWG > FDA label).
_PRECEDENCE = {"CPIC": 0, "DPWG": 1, "FDA": 2}


def load_phenotype_table(path: str | Path) -> dict:
    """Load the allele-function / activity / phenotype data table from YAML."""
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _split_diplotype(diplotype: str) -> list[str]:
    return [part.strip() for part in diplotype.split("/")]


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version)) or (0,)


def translate_diplotype(gene: str, diplotype: str | None, table: dict) -> str:
    """Translate one diplotype to a phenotype string using the data table."""
    if not diplotype:
        return INDETERMINATE
    gene_table = (table.get("genes") or {}).get(gene.upper())
    if not gene_table:
        return INDETERMINATE

    explicit = gene_table.get("explicit")
    if explicit and diplotype in explicit:
        return explicit[diplotype]

    activity = gene_table.get("activity")
    ranges = gene_table.get("ranges")
    if activity and ranges:
        alleles = _split_diplotype(diplotype)
        if len(alleles) != 2 or any(a not in activity for a in alleles):
            return INDETERMINATE
        score = activity[alleles[0]] + activity[alleles[1]]
        for rule in ranges:
            low = rule.get("min", float("-inf"))
            high = rule.get("max", float("inf"))
            if low <= score <= high:
                return rule["phenotype"]
    return INDETERMINATE


def _record_id(call: PhenotypeCall) -> str:
    return call.id or (
        f"{call.gene}:{call.sample_id}:{call.guideline_name}:{call.guideline_version}"
    )


def _governing_key(call: PhenotypeCall) -> tuple[int, tuple[int, ...]]:
    rank = _PRECEDENCE.get(call.guideline_name.upper(), len(_PRECEDENCE))
    # Higher version wins within a guideline: negate by sorting on rank asc then
    # version desc. Use a tuple that sorts the newer version first.
    return (rank, tuple(-n for n in _version_key(call.guideline_version)))


def apply_guideline_precedence(calls: list[PhenotypeCall]) -> list[PhenotypeCall]:
    """Mark superseded records within each (gene, sample) group.

    The governing record is CPIC &gt; DPWG &gt; FDA, then the newer version. Every
    other record is kept with ``superseded=True`` and ``superseded_by`` set to the
    governing record's id. Returns a new list; inputs are not mutated.
    """
    groups: dict[tuple[str, str], list[PhenotypeCall]] = {}
    for call in calls:
        groups.setdefault((call.gene, call.sample_id), []).append(call)

    out: list[PhenotypeCall] = []
    for group in groups.values():
        governing = min(group, key=_governing_key)
        gov_id = _record_id(governing)
        for call in group:
            if call is governing:
                out.append(call.model_copy(update={"superseded": False, "superseded_by": None}))
            else:
                out.append(
                    call.model_copy(update={"superseded": True, "superseded_by": gov_id})
                )
    return out


def translate_consensus(
    consensus: ConsensusCall,
    table: dict,
    *,
    guideline_name: str,
    guideline_version: str,
) -> PhenotypeCall:
    """Translate a ``ConsensusCall`` to a ``PhenotypeCall``.

    Unresolved calls (``no_call``, ``discordant``, or ``sv_uncertain`` without a
    resolved diplotype) translate to ``Indeterminate`` — never ``Normal``.
    """
    unresolved = consensus.status in {ConsensusStatus.NO_CALL, ConsensusStatus.DISCORDANT} or (
        consensus.status == ConsensusStatus.SV_UNCERTAIN and consensus.diplotype is None
    )
    phenotype = (
        INDETERMINATE
        if unresolved
        else translate_diplotype(consensus.gene, consensus.diplotype, table)
    )
    return PhenotypeCall(
        gene=consensus.gene,
        sample_id=consensus.sample_id,
        diplotype=consensus.diplotype,
        phenotype=phenotype,
        guideline_name=guideline_name,
        guideline_version=guideline_version,
    )