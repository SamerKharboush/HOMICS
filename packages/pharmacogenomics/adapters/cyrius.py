"""Cyrius TSV adapter (CYP2D6 structural-variant caller).

UNCERTAINTY: Cyrius emits a per-sample report with columns such as
``Sample``, ``CYP2D6_diplotype`` / ``CYP2D6 star-allele combination`` and
``CYP2D6_CN`` / ``CYP2D6 copy number``; exact headers vary by version. This
adapter locates columns by substring. A copy number that is not a plain integer
(e.g. a hybrid ``*68+*1`` style CN) is left unset and the call is flagged
``sv_flag`` so the consensus SV tiebreak can route it. Cyrius only calls CYP2D6.
"""
from __future__ import annotations

from pathlib import Path

from pharmacogenomics.adapters._common import find_col, make_call, read_tsv, to_int
from pharmacogenomics.models import CallerCall

CALLER = "Cyrius"
GENE = "CYP2D6"


def parse_cyrius(path: str | Path) -> list[CallerCall]:
    """Parse a Cyrius CYP2D6 TSV report into ``CallerCall`` objects."""
    rows = read_tsv(path)
    calls: list[CallerCall] = []
    for row in rows:
        sample_col = find_col(row, "sample")
        dipl_col = find_col(row, "diplotype", "combination", "star-allele", "star allele")
        cn_col = find_col(row, "copy number", "_cn", "copy_number")
        if not (sample_col and dipl_col):
            raise ValueError("Cyrius TSV missing sample/diplotype column")
        raw_cn = row.get(cn_col) if cn_col else None
        cn = to_int(raw_cn)
        # A non-integer copy number is itself an SV signal.
        sv_flag = cn is None and raw_cn is not None and raw_cn.strip() != ""
        calls.append(
            make_call(
                CALLER,
                GENE,
                row[sample_col],
                row[dipl_col],
                copy_number=cn,
                sv_flag=sv_flag,
            )
        )
    return calls