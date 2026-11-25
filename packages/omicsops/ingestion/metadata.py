"""Patient/sample metadata table (ticket 03).

Pure functions operate on DataFrames so they are unit-testable on synthetic data.
Parsers turn raw GEO series-matrix text and the study Info.txt into the canonical
columns. The statistical unit is the patient/sample, never the cell.
"""
from __future__ import annotations

import gzip
import re
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "cohort_manifest.csv"

COHORT_COLUMNS = [
    "dataset", "sample_id", "patient_id", "biopsy_label", "tissue", "diagnosis", "source_field",
]

# Multi-region biopsies are labelled <patient><region letter>, e.g. H34a/H34b/H34c in GSE151530.
_REGION_SUFFIX = re.compile(r"^([A-Za-z]+\d+)[a-z]$")


def patient_from_biopsy(label: str) -> str:
    """Strip a trailing multi-region letter so all regions of one tumour share a patient id."""
    m = _REGION_SUFFIX.match(str(label))
    return m.group(1) if m else str(label)


# Map raw GEO "cancer type" characteristic values to the controlled vocabulary.
_DIAGNOSIS_MAP = {
    "hepatocellular carcinoma": "HCC",
    "hcc": "HCC",
    "intrahepatic cholangiocarcinoma": "iCCA",
    "icca": "iCCA",
    "cholangiocarcinoma": "iCCA",
}


def normalise_diagnosis(value: str | None) -> str:
    """Map a raw pathology string to HCC / iCCA / other / unknown."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "unknown"
    key = " ".join(str(value).replace("\xa0", " ").split()).lower()
    key = re.sub(r"[^a-z0-9 ]", "", key)  # drop stray replacement/control chars
    if not key or key in {"nan", "none"}:
        return "unknown"
    return _DIAGNOSIS_MAP.get(key, "other")


def parse_geo_series_matrix(text: str, dataset: str) -> pd.DataFrame:
    """Parse a GEO series-matrix (targ=gsm) into per-sample rows.

    Extracts sample accession, title and the 'cancer type' characteristic.
    """
    rows: list[dict] = []
    for block in text.split("^SAMPLE = ")[1:]:
        gsm = _field(block, "!Sample_geo_accession")
        title = _field(block, "!Sample_title")
        cancer = _char_field(block, "cancer type")
        rows.append(
            {
                "dataset": dataset,
                # Info.txt keys on the sample title (e.g. S001); prefer it so the
                # patient-id join works, fall back to the GSM accession.
                "sample_id": title or gsm,
                "patient_id": None,  # filled from Info.txt when available
                "biopsy_label": None,
                "tissue": "unknown",
                "diagnosis": normalise_diagnosis(cancer),
                "source_field": "cancer type",
            }
        )
    return pd.DataFrame(rows, columns=COHORT_COLUMNS)


def _field(block: str, key: str) -> str | None:
    for line in block.splitlines():
        if line.startswith(key + " = "):
            return line.split(" = ", 1)[1].strip()
    return None


def _char_field(block: str, name: str) -> str | None:
    prefix = "!Sample_characteristics_ch1 = "
    for line in block.splitlines():
        if line.startswith(prefix):
            val = line[len(prefix):].strip()
            if ":" in val:
                k, v = val.split(":", 1)
                if k.strip().lower() == name.lower():
                    return v.strip()
            elif val.lower() == name.lower():
                return val
    return None


def read_info_gz(path: Path | str) -> pd.DataFrame:
    """Read a study Info.txt(.gz): S_ID, Sample(patient), Cell, Type."""
    p = Path(path)
    opener = gzip.open if p.suffix == ".gz" else open
    with opener(p, "rt", encoding="utf-8", errors="replace") as fh:  # type: ignore[operator]
        return pd.read_csv(fh, sep="\t")


def attach_patient_ids(cohort: pd.DataFrame, info: pd.DataFrame) -> pd.DataFrame:
    """Join patient id (Info 'Sample' column) onto cohort by sample_id (S_ID).

    One sample maps to exactly one patient; enforced by validate_patient_mapping.
    """
    mapping = info[["S_ID", "Sample"]].drop_duplicates().rename(
        columns={"S_ID": "sample_id", "Sample": "patient_id"}
    )
    mapping["biopsy_label"] = mapping["patient_id"]
    mapping["patient_id"] = mapping["patient_id"].map(patient_from_biopsy)
    out = cohort.drop(columns=["patient_id", "biopsy_label"], errors="ignore").merge(
        mapping, on="sample_id", how="left"
    )
    return out[COHORT_COLUMNS]


def infer_tissue(sample_id: str) -> str:
    """Infer tissue from common sample-naming conventions (tumour/adjacent)."""
    s = str(sample_id).lower()
    if s.endswith("n") or "_n" in s or "adjacen" in s or "normal" in s:
        return "adjacent"
    if s.endswith("t") or "_t" in s or "tum" in s:
        return "tumour"
    return "other"


def validate_patient_mapping(cohort: pd.DataFrame) -> None:
    """Enforce: every sample -> exactly one patient; no null patient ids."""
    if cohort["patient_id"].isna().any():
        bad = cohort.loc[cohort["patient_id"].isna(), "sample_id"].tolist()
        raise ValueError(f"samples with no patient id: {bad}")
    dupes = cohort.groupby("sample_id")["patient_id"].nunique()
    bad = dupes[dupes > 1]
    if len(bad):
        raise ValueError(f"samples mapped to >1 patient: {bad.to_dict()}")


def build_cohort_manifest(
    dataset: str,
    series_matrix_text: str | None = None,
    info: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Build the cohort manifest from GEO text and/or an Info table."""
    if series_matrix_text is not None:
        cohort = parse_geo_series_matrix(series_matrix_text, dataset)
    elif info is not None:
        cohort = info[["S_ID"]].drop_duplicates().rename(columns={"S_ID": "sample_id"})
        cohort.insert(0, "dataset", dataset)
        cohort["tissue"] = cohort["sample_id"].map(infer_tissue)
        cohort["diagnosis"] = "unknown"
        cohort["source_field"] = "study annotation"
        cohort["patient_id"] = None
        cohort = cohort[COHORT_COLUMNS]
    else:
        raise ValueError("need series_matrix_text or info")

    if info is not None:
        cohort = attach_patient_ids(cohort, info)
    validate_patient_mapping(cohort)
    return cohort


def write_cohort_manifest(cohort: pd.DataFrame, out_path: Path | str = DEFAULT_OUT) -> Path:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    cohort = cohort.copy()
    if "biopsy_label" not in cohort.columns:
        cohort["biopsy_label"] = cohort["patient_id"]
    cohort[COHORT_COLUMNS].to_csv(out, index=False)
    return out