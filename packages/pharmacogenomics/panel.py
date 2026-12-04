"""P5 pharmacogene panel — the 10-gene panel from addendum §7 (blueprint §3.4).

Frozen constant + a loader for the mirrored config file ``configs/pgx/panel.yaml``.
The frozen tuple is authoritative; the config must match it. Adding a gene is a
SPEC change, not a config edit — the constant guards against silent drift.
"""
from __future__ import annotations

from pathlib import Path

import yaml

# The P5 gene panel, exactly as restored in addendum §7 (blueprint §3.4).
# CYP2D6 is the SV-complex gene that drives the consensus tiebreak (SPEC §4.3,
# addendum §8.2); the rest are the standard CPIC pharmacogenes.
PGX_PANEL: tuple[str, ...] = (
    "CYP2C19",
    "CYP2C9",
    "CYP2D6",
    "CYP3A5",
    "DPYD",
    "TPMT",
    "NUDT15",
    "SLCO1B1",
    "UGT1A1",
    "VKORC1",
)

# The one gene whose structural-variant diplotypes make consensus hard.
CYP2D6 = "CYP2D6"


def load_panel(path: str | Path) -> tuple[str, ...]:
    """Load the panel from ``configs/pgx/panel.yaml`` and assert it matches.

    Returns the frozen ``PGX_PANEL`` unchanged. A config that drifts from the
    frozen panel raises ``ValueError`` — the constant, not the file, is the
    source of truth.
    """
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    genes = tuple(data["genes"])
    if genes != PGX_PANEL:
        raise ValueError(f"configs/pgx/panel.yaml {list(genes)} != frozen PGX_PANEL")
    return PGX_PANEL