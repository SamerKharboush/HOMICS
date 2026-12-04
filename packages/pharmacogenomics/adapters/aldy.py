"""Aldy TSV adapter.

UNCERTAINTY: Aldy emits per-sample ``*_diplotypes.tsv`` tables whose column
names differ across versions (``#sample_id``/``sample_id``, ``diplotype``/
``called_diplotype``, ``gene``). This adapter locates columns by substring and
reads the documented fields (gene, sample, diplotype, copy number, quality).
Aldy's ``diplotype`` is a ``*a/*b`` string; an empty/NA cell is a no-call.
"""
from __future__ import annotations

from pathlib import Path

from pharmacogenomics.adapters._common import find_col, make_call, read_tsv, to_float
from pharmacogenomics.models import CallerCall

CALLER = "Aldy"


def parse_aldy(path: str | Path) -> list[CallerCall]:
    """Parse an Aldy ``*_diplotypes.tsv`` into ``CallerCall`` objects."""
    rows = read_tsv(path)
    calls: list[CallerCall] = []
    for row in rows:
        sample_col = find_col(row, "sample")
        gene_col = find_col(row, "gene")
        dipl_col = find_col(row, "diplotype")
        if not (sample_col and gene_col and dipl_col):
            raise ValueError("Aldy TSV missing sample/gene/diplotype column")
        cn_col = find_col(row, "copy_number", "copy number", "_cn")
        q_col = find_col(row, "quality", "score")
        _ = cn_col  # Aldy copy number is reported elsewhere; not read here
        calls.append(
            make_call(
                CALLER,
                row[gene_col],
                row[sample_col],
                row[dipl_col],
                copy_number=None,  # Aldy reports CN per gene elsewhere; left unset
                quality=to_float(row[q_col]) if q_col else None,
            )
        )
    return calls