"""Unit tests for the model-card schema + validator (addendum §2.2) and CLI."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from modelcards.card import RESEARCH_ONLY_DISCLAIMER, load_model_card
from omicsops.cli import app
from typer.testing import CliRunner

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = REPO_ROOT / "experiments" / "model_cards" / "TEMPLATE.yaml"
runner = CliRunner()


def _valid_card() -> dict:
    return {
        "name": "example-model",
        "version": "0.1",
        "task": "survival",
        "engine": "P6",
        "cohort": "TCGA-LIHC",
        "dataset_manifest": "datasets/manifests/hcc_discovery_v0.1.yaml",
        "dataset_checksum": "deadbeef",
        "split_protocol": "patient",
        "metrics": [
            {"name": "c_index", "value": 0.7, "mlflow_run_id": "abc123"},
            {"name": "dice", "value": 0.5, "citation": "PMC13374201"},
        ],
        "calibration": None,
        "subgroups": [],
        "limitations": "single cohort",
        "intended_use": "research",
        "research_only_disclaimer": RESEARCH_ONLY_DISCLAIMER,
    }


def _write(tmp_path: Path, card: dict) -> Path:
    path = tmp_path / "card.yaml"
    path.write_text(yaml.safe_dump(card, sort_keys=False), encoding="utf-8")
    return path


def test_template_is_valid():
    card = load_model_card(TEMPLATE)
    assert card.metrics == []


def test_valid_card_passes(tmp_path):
    card = load_model_card(_write(tmp_path, _valid_card()))
    assert len(card.metrics) == 2


def test_metric_without_provenance_fails(tmp_path):
    card = _valid_card()
    card["metrics"] = [{"name": "c_index", "value": 0.7}]
    with pytest.raises(ValueError, match="mlflow_run_id or citation"):
        load_model_card(_write(tmp_path, card))


def test_bad_split_protocol_fails(tmp_path):
    card = _valid_card()
    card["split_protocol"] = "cell"
    with pytest.raises(ValueError):
        load_model_card(_write(tmp_path, card))


def test_empty_disclaimer_fails(tmp_path):
    card = _valid_card()
    card["research_only_disclaimer"] = "   "
    with pytest.raises(ValueError, match="non-empty"):
        load_model_card(_write(tmp_path, card))


def test_cli_validate_ok():
    result = runner.invoke(app, ["model-card", "validate", str(TEMPLATE)])
    assert result.exit_code == 0


def test_cli_validate_bad_card_exit_1(tmp_path):
    card = _valid_card()
    card["metrics"] = [{"name": "c_index", "value": 0.7}]
    result = runner.invoke(app, ["model-card", "validate", str(_write(tmp_path, card))])
    assert result.exit_code == 1