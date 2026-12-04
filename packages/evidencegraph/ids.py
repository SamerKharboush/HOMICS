"""Namespaced stable identifiers: ``"<namespace>:<local id>"`` (addendum §8.6).

External namespaces are fixed by the addendum; internal namespaces cover the
cohorts, models and predictions the platform mints itself, plus the cell
populations and pathways imported from targetops (``CELLPOP``, ``PATHWAY`` — see
importers.py). Unknown namespaces are rejected so a typo never silently creates a
new entity space.

Mapping applied by ``importers.import_targetops_graph``:

- ``Gene:<sym>``        -> ``HGNC:<sym>``
- ``CellPopulation:<l>``-> ``CELLPOP:<dataset>/<label>``
- ``Pathway:<name>``    -> ``PATHWAY:<name>``
- ``Dataset:GSE<id>``   -> ``COHORT:<accession>``
- ``Dataset:EFO<id>``   -> ``EFO:<number>``
"""
from __future__ import annotations

# External namespaces named in SPEC v1.2 addendum §8.6.
EXTERNAL_NAMESPACES = frozenset(
    {"HGNC", "ENSG", "CL", "MONDO", "EFO", "RXNORM", "MEDDRA", "PHARMVAR", "PMID"}
)

# Internal namespaces for platform-minted cohorts, models, predictions and
# imported targetops entities that the addendum does not give an external id.
INTERNAL_NAMESPACES = frozenset(
    {
        "COHORT",      # patient cohort / dataset accession (e.g. a GEO series)
        "MODEL",       # trained model version
        "PREDICTION",  # a per-sample/patient prediction
        "CELLPOP",     # cell population: "<dataset>/<label>" (see importers.py)
        "PATHWAY",     # pathway/gene-set: "<name>" (see importers.py)
    }
)

ALLOWED_NAMESPACES = EXTERNAL_NAMESPACES | INTERNAL_NAMESPACES


def parse_id(value: str) -> tuple[str, str]:
    """Split ``"<namespace>:<local>"`` into ``(NAMESPACE, local)``.

    The namespace is upper-cased (``rxnorm`` -> ``RXNORM``); the local id is
    kept verbatim. Raises ``ValueError`` for a missing colon, an unknown
    namespace or an empty local id.
    """
    if ":" not in value:
        raise ValueError(f"ID {value!r} is not namespaced ('<namespace>:<local>')")
    namespace, local = value.split(":", 1)
    namespace = namespace.strip().upper()
    local = local.strip()
    if namespace not in ALLOWED_NAMESPACES:
        raise ValueError(
            f"unknown namespace {namespace!r} in ID {value!r}; "
            f"allowed: {sorted(ALLOWED_NAMESPACES)}"
        )
    if not local:
        raise ValueError(f"ID {value!r} has an empty local part")
    return namespace, local


def validate_id(value: str) -> str:
    """Return the canonical ``"NAMESPACE:local"`` form or raise ``ValueError``."""
    namespace, local = parse_id(value)
    return f"{namespace}:{local}"