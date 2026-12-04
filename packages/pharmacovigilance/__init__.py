"""pharmacovigilance — structured ADE annotation + FAERS disproportionality.

Caller-agnostic logic layer for the P5 adverse-event pipeline (addendum §8.3,
§7 openFDA FAERS). ``ade_schema`` holds the NLP record/annotation models,
JSONL I/O, span-level Cohen's kappa and adjudication merge. ``faers`` computes
PRR/ROR with 95% CIs and chi-square from a 2x2 table and builds openFDA query
URLs (no network in tests).

Research and decision support only. A drug-ADE co-mention is not a causal safety
conclusion; disproportionality is not incidence or causation.
"""
from __future__ import annotations

from pharmacovigilance.ade_schema import (
    ADEAnnotation,
    AdjudicationError,
    Relation,
    Span,
    adjudicate,
    cohens_kappa,
    load_jsonl,
    save_jsonl,
)
from pharmacovigilance.faers import (
    CAVEAT,
    DisproportionalityResult,
    build_2x2,
    build_openfda_url,
    compute_disproportionality,
)

__all__ = [
    "ADEAnnotation",
    "AdjudicationError",
    "CAVEAT",
    "DisproportionalityResult",
    "Relation",
    "Span",
    "adjudicate",
    "build_2x2",
    "build_openfda_url",
    "cohens_kappa",
    "compute_disproportionality",
    "load_jsonl",
    "save_jsonl",
]

__version__ = "0.1.0"