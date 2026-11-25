"""QC: filter cohort to HCC only, removing iCCA (ticket 04).

Thresholds/rules come from configs/scrna/filters.yaml (per-dataset), never
hard-coded. Emits a filter report auditing every removed sample with a reason.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_FILTERS = REPO_ROOT / "configs" / "scrna" / "filters.yaml"
DEFAULT_REPORT = REPO_ROOT / "outputs" / "hcc-discovery-v0.1" / "filter_report.csv"

REPORT_COLUMNS = ["sample_id", "dataset", "removed", "reason"]


def load_filters(path: Path | str = DEFAULT_FILTERS) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def filter_cohort(
    cohort: pd.DataFrame,
    filters: dict,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (kept_cohort, filter_report). Rules are per-dataset from config.

    A sample is removed if its diagnosis is not in the dataset's keep list.
    Unknown diagnoses are flagged (removed with reason 'unknown_diagnosis'), never
    silently kept.
    """
    keep_by_dataset: dict[str, list[str]] = {
        ds: cfg["keep_diagnoses"] for ds, cfg in filters["datasets"].items()
    }
    default_keep: list[str] = filters.get("default_keep_diagnoses", ["HCC"])

    report_rows: list[dict] = []
    keep_mask: list[bool] = []
    for _, row in cohort.iterrows():
        ds = row["dataset"]
        diag = row["diagnosis"]
        keep = keep_by_dataset.get(ds, default_keep)
        if diag == "unknown":
            report_rows.append(
                {"sample_id": row["sample_id"], "dataset": ds, "removed": True,
                 "reason": "unknown_diagnosis"}
            )
            keep_mask.append(False)
        elif diag not in keep:
            report_rows.append(
                {"sample_id": row["sample_id"], "dataset": ds, "removed": True,
                 "reason": f"diagnosis_not_in_keep:{diag}"}
            )
            keep_mask.append(False)
        else:
            report_rows.append(
                {"sample_id": row["sample_id"], "dataset": ds, "removed": False,
                 "reason": "kept"}
            )
            keep_mask.append(True)

    report = pd.DataFrame(report_rows, columns=REPORT_COLUMNS)
    kept = cohort[pd.Series(keep_mask, index=cohort.index)].reset_index(drop=True)
    return kept, report


def write_filter_report(report: pd.DataFrame, out_path: Path | str = DEFAULT_REPORT) -> Path:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    report.to_csv(out, index=False)
    return out