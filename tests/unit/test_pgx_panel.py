"""Unit tests for the frozen P5 gene panel (addendum §7)."""
from __future__ import annotations

from pathlib import Path

import pytest
from pharmacogenomics.panel import PGX_PANEL, load_panel

REPO_ROOT = Path(__file__).resolve().parents[2]
PANEL_YAML = REPO_ROOT / "configs" / "pgx" / "panel.yaml"


def test_panel_is_the_ten_gene_addendum_panel():
    assert PGX_PANEL == (
        "CYP2C19", "CYP2C9", "CYP2D6", "CYP3A5", "DPYD",
        "TPMT", "NUDT15", "SLCO1B1", "UGT1A1", "VKORC1",
    )
    assert len(PGX_PANEL) == 10


def test_config_panel_matches_frozen_panel():
    assert load_panel(PANEL_YAML) == PGX_PANEL


def test_config_drift_is_rejected(tmp_path):
    bad = tmp_path / "panel.yaml"
    bad.write_text("genes: [CYP2D6, CYP2C19]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="frozen PGX_PANEL"):
        load_panel(bad)