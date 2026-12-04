"""PharmCAT JSON adapter.

UNCERTAINTY: PharmCAT's machine-readable report is a large nested JSON (genes →
variants → matches → diplotypes); the exact schema varies by PharmCAT version.
This adapter implements a narrow, documented shape and leaves the full nested
schema to a future revision:

    {"calls": [
        {"gene": "CYP2D6", "sample_id": "S1",
         "diplotype": "*1/*2", "copy_number": 2, "sv": false, "no_call": false}
    ]}

A bare top-level list of the same call objects is also accepted. Missing
``diplotype``/``no_call`` yields a no-call, never ``*1``.
"""
from __future__ import annotations

import json
from pathlib import Path

from pharmacogenomics.adapters._common import make_call
from pharmacogenomics.models import CallerCall

CALLER = "PharmCAT"


def parse_pharmcat(path: str | Path) -> list[CallerCall]:
    """Parse a narrow PharmCAT JSON report into ``CallerCall`` objects."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = data["calls"] if isinstance(data, dict) else data
    calls: list[CallerCall] = []
    for row in rows:
        no_call = bool(row.get("no_call", False))
        dipl = row.get("diplotype")
        call = make_call(
            CALLER,
            row["gene"],
            row["sample_id"],
            None if no_call else dipl,
            copy_number=row.get("copy_number"),
            sv_flag=bool(row.get("sv", row.get("sv_flag", False))),
            quality=row.get("quality"),
            message=row.get("message"),
        )
        calls.append(call)
    return calls