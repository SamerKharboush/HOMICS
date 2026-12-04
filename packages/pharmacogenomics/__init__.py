"""pharmacogenomics — P5 star-allele consensus, phenotype translation, population summary.

Caller-agnostic logic layer (SPEC §4, addendum §6.1/§7/§8.2): parse caller
OUTPUTS, build an SV-aware consensus, translate diplotypes to CPIC phenotypes
from data tables, and summarise population frequencies over callable
denominators. Running the external callers (PharmCAT/Aldy/PyPGx/Cyrius) is out
of scope; only thin adapter parsers are provided.

Research and decision support only. Never diagnosis, prescribing or treatment
selection. Missing/no-call is never treated as reference (*1).
"""
from __future__ import annotations

from pharmacogenomics.consensus import consensus_all, consensus_call
from pharmacogenomics.models import CallerCall, ConsensusCall, PhenotypeCall
from pharmacogenomics.panel import PGX_PANEL, load_panel
from pharmacogenomics.phenotype import (
    apply_guideline_precedence,
    translate_consensus,
    translate_diplotype,
)

__all__ = [
    "CallerCall",
    "ConsensusCall",
    "PGX_PANEL",
    "PhenotypeCall",
    "apply_guideline_precedence",
    "consensus_all",
    "consensus_call",
    "load_panel",
    "translate_consensus",
    "translate_diplotype",
]

__version__ = "0.1.0"