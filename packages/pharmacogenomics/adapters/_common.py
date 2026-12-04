"""Shared helpers for caller-output adapters.

Each adapter turns one caller's on-disk OUTPUT into ``CallerCall`` objects. The
parsers are deliberately narrow: they read the documented columns/fields and
fail loudly on a missing required column rather than guess. Where a tool's exact
format is uncertain, the module docstring says so and synthetic fixtures pin the
assumed shape.

A row with no usable diplotype becomes ``no_call=True`` — never a ``*1``.
"""
from __future__ import annotations

import csv
from collections.abc import Iterable, Mapping
from pathlib import Path

from pharmacogenomics.models import CallerCall

_NO_CALL_TOKENS = {"", "na", "n/a", "none", "no call", "nocall", ".", "-", "unknown"}


def make_call(
    caller: str,
    gene: str,
    sample_id: str,
    diplotype: str | Iterable[str] | None,
    *,
    copy_number: int | None = None,
    sv_flag: bool = False,
    quality: float | None = None,
    message: str | None = None,
) -> CallerCall:
    """Build a ``CallerCall`` from loose fields, normalising no-call tokens."""
    if diplotype is None:
        candidates: list[str] = []
    elif isinstance(diplotype, str):
        candidates = [diplotype]
    else:
        candidates = list(diplotype)
    candidates = [c for c in candidates if c and c.strip().lower() not in _NO_CALL_TOKENS]
    return CallerCall(
        caller=caller,
        gene=gene.strip().upper(),
        sample_id=str(sample_id).strip(),
        candidates=candidates,
        copy_number=copy_number,
        sv_flag=sv_flag,
        no_call=not candidates,
        quality=quality,
        message=message,
    )


def read_tsv(path: str | Path) -> list[dict[str, str]]:
    """Read a TSV into a list of dicts (stdlib csv; no pandas needed).

    Comment lines (``# ...``) are skipped so a leading ``# SYNTHETIC`` banner
    does not become the header. A real header such as ``#sample_id`` (no space
    after ``#``) is kept.
    """
    with Path(path).open(encoding="utf-8", newline="") as fh:
        lines = [
            line
            for line in fh
            if not (line.startswith("# ") or line.startswith("#\t") or not line.strip())
        ]
    return list(csv.DictReader(lines, delimiter="\t"))


def find_col(row: Mapping[str, str], *needles: str) -> str | None:
    """Return the first column name containing any needle (case-insensitive)."""
    for key in row:
        low = key.lower()
        if any(n in low for n in needles):
            return key
    return None


def to_int(value: str | None) -> int | None:
    """Parse an int, tolerating blanks and NA tokens; ``None`` otherwise."""
    if value is None or value.strip().lower() in _NO_CALL_TOKENS:
        return None
    try:
        return int(float(value))
    except ValueError:
        return None


def to_float(value: str | None) -> float | None:
    """Parse a float, tolerating blanks and NA tokens; ``None`` otherwise."""
    if value is None or value.strip().lower() in _NO_CALL_TOKENS:
        return None
    try:
        return float(value)
    except ValueError:
        return None