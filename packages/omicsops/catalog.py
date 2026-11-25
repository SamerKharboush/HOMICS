"""Dataset catalog: pydantic schema + manifest loading/validation (ticket 01)."""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = REPO_ROOT / "datasets" / "manifests" / "hcc_discovery_v0.1.yaml"


class DatasetFile(BaseModel):
    name: str
    role: str = "supplementary"
    bytes: int | None = None
    sha256: str | None = None


class DatasetEntry(BaseModel):
    accession: str
    role: str
    expected_patients: int | None = None
    expected_samples: int | None = None
    organism: str
    reference_build: str
    licence: str
    source_url: str
    files: list[DatasetFile] = Field(default_factory=list)
    verified: bool = False
    verification_note: str = ""


class DatasetManifest(BaseModel):
    name: str
    version: str
    datasets: list[DatasetEntry]

    def by_accession(self, accession: str) -> DatasetEntry | None:
        for d in self.datasets:
            if d.accession == accession:
                return d
        return None


def load_manifest(path: Path | str = DEFAULT_MANIFEST) -> DatasetManifest:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return DatasetManifest.model_validate(raw)


def write_dataset_card(manifest: DatasetManifest, out_path: Path | str) -> Path:
    """Generate a dataset_card.yaml stub from the frozen manifest (SPEC §2.1)."""
    card = {
        "name": manifest.name,
        "version": manifest.version,
        "datasets": [
            {
                "accession": d.accession,
                "role": d.role,
                "reference_build": d.reference_build,
                "licence": d.licence,
                "expected_patients": d.expected_patients,
                "expected_samples": d.expected_samples,
                "verified": d.verified,
                "checksums": [
                    {"file": f.name, "bytes": f.bytes, "sha256": f.sha256}
                    for f in d.files
                ],
            }
            for d in manifest.datasets
        ],
    }
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(yaml.safe_dump(card, sort_keys=False), encoding="utf-8")
    return out