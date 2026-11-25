"""Tests for the benchmark harness and comparison plots.

Run with: python -m pytest tests -q
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
SOTA = ROOT / "docs" / "research" / "sota-2026.md"
BASE = ROOT / "benchmarks" / "published_baselines.csv"
CAP = ROOT / "benchmarks" / "capability_matrix.csv"
SCRIPT = ROOT / "scripts" / "make_comparison_plots.py"

ALLOWED_STATES = {"planned", "yes", "partial", "no", "unknown"}


def _sota_text() -> str:
    return SOTA.read_text(encoding="utf-8")


def _normalise(s: str) -> str:
    """Normalise a number/string for comparison: drop commas, spaces, % and
    trailing dots so '0.742', '87.4', '5,573' and '84.45' compare equal."""
    return (s.replace(",", "").replace(" ", "").replace("%", "")
             .replace("\u2013", "-").strip().rstrip("."))


def test_source_urls_appear_in_sota():
    text = _sota_text()
    df = pd.read_csv(BASE)
    for url in df["source_url"].dropna().unique():
        assert url in text, f"source_url not found verbatim in sota-2026.md: {url}"


def test_values_appear_in_sota():
    norm_text = _normalise(_sota_text())
    df = pd.read_csv(BASE)
    for val in df["value"].dropna().unique():
        # try a few equivalent string forms
        candidates = {str(val), f"{val:g}" if isinstance(val, float) else str(val)}
        ok = any(_normalise(c) and _normalise(c) in norm_text for c in candidates)
        assert ok, f"value {val!r} not found in sota-2026.md after normalisation"


def test_capability_matrix_allowed_values():
    df = pd.read_csv(CAP)
    tools = [c for c in df.columns if c != "capability"]
    assert tools, "capability matrix has no tool columns"
    assert "HepatoOmics (planned)" in df.columns, "HepatoOmics column must say planned"
    for col in tools:
        for v in df[col].dropna().unique():
            assert str(v).strip().lower() in ALLOWED_STATES, (
                f"disallowed capability value {v!r} in column {col}")


def test_plot_script_runs(tmp_path):
    out = tmp_path / "figs"
    res = subprocess.run(
        [sys.executable, str(SCRIPT), "--out-dir", str(out)],
        capture_output=True, text=True)
    assert res.returncode == 0, f"plot script failed:\n{res.stderr}"
    expected = [
        "capability_matrix.png", "capability_matrix.svg",
        "task_cyp2d6_calling.png", "task_hcc_survival.png",
        "task_liver_tumour_segmentation.png", "task_ade_relation_extraction.png",
        "differentiation.png",
    ]
    for name in expected:
        assert (out / name).exists(), f"missing expected figure: {name}"
        assert (out / name).stat().st_size > 0, f"empty figure: {name}"