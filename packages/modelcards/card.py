"""Model-card schema + loader/validator (SPEC v1.2 addendum §2.2).

One YAML file per model version. A metric row carries either ``mlflow_run_id``
or ``citation`` -- never neither (the machine-checkable form of the AGENTS.md
rule that every number comes from a logged run or a cited publication).
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

RESEARCH_ONLY_DISCLAIMER = (
    "Research and decision support only. Never diagnosis, prescribing or "
    "treatment selection."
)

SplitProtocol = Literal["patient", "site", "cohort"]
Engine = Literal["P4", "P5", "P6"]


class Metric(BaseModel):
    name: str
    value: float
    mlflow_run_id: str | None = None
    citation: str | None = None

    @model_validator(mode="after")
    def _provenance_required(self) -> Metric:
        if not self.mlflow_run_id and not self.citation:
            raise ValueError(
                f"metric {self.name!r} must carry either mlflow_run_id or citation"
            )
        return self


class Calibration(BaseModel):
    slope: float | None = None
    intercept: float | None = None
    ipcw_brier: float | None = None


class Subgroup(BaseModel):
    name: str
    n: int
    events: int
    metric: str
    value: float | None = None


class ModelCard(BaseModel):
    name: str
    version: str
    task: str
    engine: Engine
    cohort: str
    dataset_manifest: str
    dataset_checksum: str
    split_protocol: SplitProtocol
    metrics: list[Metric] = Field(default_factory=list)
    calibration: Calibration | None = None
    subgroups: list[Subgroup] = Field(default_factory=list)
    limitations: str
    intended_use: str
    research_only_disclaimer: str

    @model_validator(mode="after")
    def _disclaimer_non_empty(self) -> ModelCard:
        if not self.research_only_disclaimer.strip():
            raise ValueError("research_only_disclaimer must be non-empty")
        return self


def load_model_card(path: Path | str) -> ModelCard:
    """Load and validate a model-card YAML file."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return ModelCard.model_validate(raw)