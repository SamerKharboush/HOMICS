"""PyPGx JSON adapter.

UNCERTAINTY: PyPGx writes a structured result (per gene: ``diplotype``,
``phenotype``, ``activity_score``); the on-disk JSON shape differs between the
CLI and the library API. This adapter implements a narrow shape and accepts a
per-gene mapping as well as a ``calls`` list:

    {"calls": [{"gene": "CYP2D6", "sample_id": "S1", "diplotype": "*1/*1"}]}

or ``{"CYP2D6": {"sample_id": "S1", "diplotype": "*1/*1"}}``. Missing diplotype
is a no-call.
"""
from __future__ import annotations

import json
from pathlib import Path

from pharmacogenomics.adapters._common import make_call
from pharmacogenomics.models import CallerCall

CALLER = "PyPGx"


def parse_pypgx(path: str | Path) -> list[CallerCall]:
    """Parse a narrow PyPGx JSON result into ``CallerCall`` objects."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    calls: list[CallerCall] = []
    if isinstance(data, dict) and "calls" in data:
        rows = data["calls"]
    elif isinstance(data, list):
        rows = data
    else:  # per-gene mapping
        rows = []
        for gene, payload in data.items():
            rows.append({"gene": gene, **payload})
    for row in rows:
        no_call = bool(row.get("no_call", False))
        calls.append(
            make_call(
                CALLER,
                row["gene"],
                row["sample_id"],
                None if no_call else row.get("diplotype"),
                copy_number=row.get("copy_number"),
                sv_flag=bool(row.get("sv", row.get("sv_flag", False))),
                quality=row.get("quality"),
            )
        )
    return calls