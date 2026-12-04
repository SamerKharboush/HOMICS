"""I01–I05 imaging ladder enumeration (addendum §7, blueprint §4.4).

The ladder is a set of E-P6-MM sub-arms, defined as **names + feature-sets only**
(no model is trained here). The single source is ``configs/hcc_risk/ladder.yaml``;
this module loads and validates it so experiments and the API share one ladder.

- I01 clinical baseline
- I02 classical radiomics
- I03 imaging deep-learning representation
- I04 clinical + radiomics
- I05 clinical + radiomics + deep learning
"""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LADDER = REPO_ROOT / "configs" / "hcc_risk" / "ladder.yaml"


class LadderArm(BaseModel):
    id: str
    name: str
    feature_sets: list[str]


def load_ladder(path: Path | str = DEFAULT_LADDER) -> list[LadderArm]:
    """Load and validate the I01–I05 ladder config."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    arms = [LadderArm.model_validate(a) for a in raw["arms"]]
    ids = [a.id for a in arms]
    if ids != ["I01", "I02", "I03", "I04", "I05"]:
        raise ValueError(f"ladder arms must be I01..I05 in order, got {ids}")
    return arms