"""SV-aware consensus over caller outputs — exactly addendum §8.2.

Rules (evaluated in this order):
  1. no non-no-call caller            -> ``no_call`` (never reference);
  2. all callers identical single call -> ``concordant``;
  3. CYP2D6 copy-number / hybrid (SV) disagreement -> Cyrius tiebreak,
     ``sv_uncertain``;
  4. a strict majority of non-no-call callers -> ``majority``;
  5. otherwise -> ``discordant`` with **no** diplotype (no phenotype emitted).

Agreement = fraction of non-no-call callers that agree on the emitted diplotype
(0.0 when nothing is emitted). No-call is never treated as ``*1``.
"""
from __future__ import annotations

from collections import defaultdict

from pharmacogenomics.models import CallerCall, ConsensusCall, ConsensusStatus
from pharmacogenomics.panel import CYP2D6


def _support(non_no: list[CallerCall]) -> dict[str, int]:
    """Count, per diplotype, how many non-no-call callers include it."""
    counts: dict[str, int] = defaultdict(int)
    for call in non_no:
        for dipl in set(call.candidates):
            counts[dipl] += 1
    return dict(counts)


def _union(non_no: list[CallerCall]) -> list[str]:
    return sorted({d for call in non_no for d in call.candidates})


def _cyrius_tiebreak(non_no: list[CallerCall]) -> tuple[str | None, list[str]]:
    """Return (diplotype, candidates) from the Cyrius call, if any."""
    cyrius = next((c for c in non_no if c.caller.strip().lower() == "cyrius"), None)
    if cyrius is None or not cyrius.candidates:
        return None, _union(non_no)
    if len(cyrius.candidates) == 1:
        return cyrius.candidates[0], list(cyrius.candidates)
    return None, list(cyrius.candidates)


def consensus_call(calls: list[CallerCall]) -> ConsensusCall:
    """Merge one gene/sample's caller outputs into a ``ConsensusCall``."""
    gene = calls[0].gene if calls else ""
    sample_id = calls[0].sample_id if calls else ""
    callers = sorted({c.caller for c in calls})
    non_no = [c for c in calls if not c.no_call and c.candidates]

    if not non_no:
        return ConsensusCall(
            gene=gene, sample_id=sample_id, status=ConsensusStatus.NO_CALL,
            agreement=0.0, callers=callers,
        )

    n = len(non_no)
    support = _support(non_no)

    # 2. unanimous: every caller emits the same single diplotype.
    candidate_sets = [frozenset(c.candidates) for c in non_no]
    union = set().union(*candidate_sets)
    if len(union) == 1 and all(cs == union for cs in candidate_sets):
        dipl = next(iter(union))
        return ConsensusCall(
            gene=gene, sample_id=sample_id, diplotype=dipl, candidates=[dipl],
            status=ConsensusStatus.CONCORDANT, agreement=1.0, callers=callers,
        )

    # 3. CYP2D6 SV (copy-number / hybrid) disagreement -> Cyrius tiebreak.
    if gene.upper() == CYP2D6:
        copy_numbers = {c.copy_number for c in non_no if c.copy_number is not None}
        sv_involved = any(c.sv_flag for c in non_no) or len(copy_numbers) > 1
        if sv_involved:
            dipl, cands = _cyrius_tiebreak(non_no)
            agreement = (support.get(dipl, 0) / n) if dipl else 0.0
            return ConsensusCall(
                gene=gene, sample_id=sample_id, diplotype=dipl, candidates=cands,
                status=ConsensusStatus.SV_UNCERTAIN, agreement=agreement, callers=callers,
            )

    # 4. strict majority of non-no-call callers.
    majority = [d for d, k in support.items() if k > n / 2]
    if majority:
        dipl = max(majority, key=lambda d: support[d])
        return ConsensusCall(
            gene=gene, sample_id=sample_id, diplotype=dipl, candidates=[dipl],
            status=ConsensusStatus.MAJORITY, agreement=support[dipl] / n, callers=callers,
        )

    # 5. no majority -> discordant, no diplotype.
    return ConsensusCall(
        gene=gene, sample_id=sample_id, candidates=_union(non_no),
        status=ConsensusStatus.DISCORDANT, agreement=0.0, callers=callers,
    )


def consensus_all(calls: list[CallerCall]) -> list[ConsensusCall]:
    """Group caller outputs by (gene, sample_id) and consensus each group."""
    groups: dict[tuple[str, str], list[CallerCall]] = defaultdict(list)
    for call in calls:
        groups[(call.gene, call.sample_id)].append(call)
    return [consensus_call(group) for _, group in sorted(groups.items())]