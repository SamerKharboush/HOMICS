"""Caller-output adapters: parse PharmCAT / Aldy / PyPGx / Cyrius OUTPUTS.

Each ``parse_*`` returns ``list[CallerCall]``. These are thin parsers only; the
external callers themselves are run out of process (SPEC §4.3).
"""
from __future__ import annotations

from pharmacogenomics.adapters.aldy import parse_aldy
from pharmacogenomics.adapters.cyrius import parse_cyrius
from pharmacogenomics.adapters.pharmcat import parse_pharmcat
from pharmacogenomics.adapters.pypgx import parse_pypgx

__all__ = ["parse_aldy", "parse_cyrius", "parse_pharmcat", "parse_pypgx"]