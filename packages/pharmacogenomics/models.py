"""Pydantic models for the P5 calling layer (addendum §8.2).

``CallerCall`` is one caller's OUTPUT for one gene/sample (diplotype candidates,
copy number, SV flag, no-call flag, quality). ``ConsensusCall`` is the merged
call with an agreement score and a status. ``PhenotypeCall`` carries the
guideline name + version and a supersession flag.

No model treats a missing/no-call as the reference allele: a ``CallerCall`` with
no candidates is ``no_call``, and consensus never emits ``*1`` without coverage.
"""
from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator


class ConsensusStatus(StrEnum):
    """Consensus status enum — exactly the addendum §8.2 outcomes."""

    CONCORDANT = "concordant"
    MAJORITY = "majority"
    SV_UNCERTAIN = "sv_uncertain"
    DISCORDANT = "discordant"
    NO_CALL = "no_call"


class CallerCall(BaseModel):
    """One caller's output for one gene/sample.

    ``candidates`` is the list of diplotype candidates the caller emitted (an
    ambiguous call keeps &gt;1; a resolved call keeps exactly one). An empty
    ``candidates`` list with ``no_call`` true is a no-call — never reference.
    ``copy_number`` and ``sv_flag`` feed the CYP2D6 SV tiebreak.
    """

    model_config = ConfigDict(extra="ignore")

    caller: str
    gene: str
    sample_id: str
    candidates: list[str] = []
    copy_number: int | None = None
    sv_flag: bool = False
    no_call: bool = False
    quality: float | None = None
    message: str | None = None

    @field_validator("candidates")
    @classmethod
    def _no_candidates_means_no_call(cls, value: list[str]) -> list[str]:
        # A blank/whitespace candidate is not a call; drop it so callers cannot
        # smuggle a reference allele in as an empty string.
        return [c.strip() for c in value if c and c.strip()]


class ConsensusCall(BaseModel):
    """Merged call for one gene/sample (addendum §8.2).

    ``diplotype`` is ``None`` for ``no_call``, ``discordant`` and an unresolved
    ``sv_uncertain``; ``candidates`` always carries the surviving candidates.
    ``agreement`` is the fraction of non-no-call callers agreeing on the emitted
    diplotype (0.0 when nothing is emitted).
    """

    model_config = ConfigDict(extra="ignore")

    gene: str
    sample_id: str
    diplotype: str | None = None
    candidates: list[str] = []
    status: ConsensusStatus
    agreement: float = 0.0
    callers: list[str] = []


class PhenotypeCall(BaseModel):
    """Diplotype → phenotype translation with guideline provenance.

    ``superseded`` marks an older guideline release kept for audit;
    ``superseded_by`` names the governing record (addendum §8.2). An unresolved
    or discordant call translates to ``Indeterminate`` — never ``Normal``.
    """

    model_config = ConfigDict(extra="ignore")

    id: str | None = None
    gene: str
    sample_id: str
    diplotype: str | None = None
    phenotype: str
    guideline_name: str
    guideline_version: str
    superseded: bool = False
    superseded_by: str | None = None