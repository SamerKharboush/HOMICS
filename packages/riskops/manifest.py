"""Frozen cohort manifest + availability audit (SPEC §2.1).

``cohort_manifest.csv`` has exactly the SPEC §2.1 columns. The loader validates
types, unique ``patient_id``, survival time &gt;= 0, event in {0,1}, and date order
(``diagnosis_date`` &lt;= ``baseline_image_date`` &lt;= ``index_date`` when present).
The availability audit counts patients per modality and per combination; the
eligible cohort size is **computed** from the data, never predeclared.

A row with a missing survival time or event is kept (it may still be imageable)
but is not *eligible* for survival modelling. Eligible = non-missing
``overall_survival_months`` (&gt;= 0) and ``overall_survival_event`` in {0,1} and a
non-missing ``index_date`` (the time origin, addendum §8.4).
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

# Exactly the SPEC §2.1 cohort-manifest columns, in order.
MANIFEST_COLUMNS = [
    "patient_id", "cohort_id", "site_id", "case_id",
    "image_available", "ct_available", "mri_available", "segmentation_available",
    "clinical_available", "transcriptomics_available",
    "diagnosis_date", "baseline_image_date", "index_date",
    "overall_survival_months", "overall_survival_event",
    "progression_time", "progression_event",
    "etiology", "stage", "grade", "age", "sex",
]

MODALITY_FLAGS = [
    "image_available", "ct_available", "mri_available", "segmentation_available",
    "clinical_available", "transcriptomics_available",
]

_DATE_FIELDS = ("diagnosis_date", "baseline_image_date", "index_date")


class CohortRow(BaseModel):
    """One validated row of ``cohort_manifest.csv`` (SPEC §2.1)."""

    model_config = ConfigDict(extra="ignore")

    patient_id: str
    cohort_id: str | None = None
    site_id: str | None = None
    case_id: str | None = None
    image_available: bool = False
    ct_available: bool = False
    mri_available: bool = False
    segmentation_available: bool = False
    clinical_available: bool = False
    transcriptomics_available: bool = False
    diagnosis_date: date | None = None
    baseline_image_date: date | None = None
    index_date: date | None = None
    overall_survival_months: float | None = None
    overall_survival_event: int | None = None
    progression_time: float | None = None
    progression_event: int | None = None
    etiology: str | None = None
    stage: str | None = None
    grade: str | None = None
    age: float | None = None
    sex: str | None = None

    @field_validator("overall_survival_months", "progression_time")
    @classmethod
    def _time_non_negative(cls, value: float | None) -> float | None:
        if value is not None and value < 0:
            raise ValueError("survival/progression time must be >= 0")
        return value

    @field_validator("overall_survival_event", "progression_event")
    @classmethod
    def _event_binary(cls, value: int | None) -> int | None:
        if value is not None and value not in (0, 1):
            raise ValueError("event indicator must be 0 or 1")
        return value

    @model_validator(mode="after")
    def _date_order(self) -> CohortRow:
        chain = [self.diagnosis_date, self.baseline_image_date, self.index_date]
        present = [d for d in chain if d is not None]
        if any(a > b for a, b in zip(present, present[1:], strict=False)):
            raise ValueError(
                "date order must be diagnosis_date <= baseline_image_date <= index_date"
            )
        return self

    def is_eligible(self) -> bool:
        """Eligible for survival modelling (addendum §8.4 time origin = index_date)."""
        return (
            self.overall_survival_months is not None
            and self.overall_survival_event in (0, 1)
            and self.index_date is not None
        )


class ManifestAudit(BaseModel):
    """Availability audit result (SPEC §2.1). Counts are computed, not declared."""

    n_rows: int
    n_unique_patients: int
    modality_counts: dict[str, int]
    combination_counts: dict[str, int]
    n_eligible: int

    def summary(self) -> str:
        return (
            f"rows={self.n_rows} patients={self.n_unique_patients} "
            f"eligible={self.n_eligible}"
        )


def _coerce_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "t"}:
        return True
    if text in {"", "0", "false", "no", "n", "f", "nan", "none"}:
        return False
    raise ValueError(f"cannot read {value!r} as a boolean availability flag")


def _combination_key(row: CohortRow) -> str:
    """A compact label of which modalities are present, e.g. ``ct+clinical``."""
    present = [flag.removesuffix("_available") for flag in MODALITY_FLAGS
               if getattr(row, flag)]
    return "+".join(present) if present else "none"


def _clean_record(raw: pd.Series) -> dict:
    """Coerce one raw CSV row into a CohortRow-ready dict (NaN -> None)."""
    record = raw.to_dict()
    for flag in MODALITY_FLAGS:
        record[flag] = _coerce_bool(record[flag])
    for date_field in _DATE_FIELDS:
        value = record[date_field]
        record[date_field] = None if pd.isna(value) else str(value)
    for num_field in ("overall_survival_months", "progression_time", "age"):
        value = record[num_field]
        record[num_field] = None if pd.isna(value) else float(value)
    for int_field in ("overall_survival_event", "progression_event"):
        value = record[int_field]
        record[int_field] = None if pd.isna(value) else int(value)
    return record


def load_manifest(path: Path | str) -> pd.DataFrame:
    """Load and validate ``cohort_manifest.csv``; raise on any contract breach.

    Returns the validated frame with the exact SPEC §2.1 columns (coerced types).
    """
    path = Path(path)
    df = pd.read_csv(path)
    missing = [c for c in MANIFEST_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"manifest missing required columns: {missing}")
    extra = [c for c in df.columns if c not in MANIFEST_COLUMNS]
    df = df[MANIFEST_COLUMNS].copy()

    seen: set[str] = set()
    for idx, raw in df.iterrows():
        try:
            row = CohortRow(**_clean_record(raw))
        except Exception as exc:  # noqa: BLE001 - surface the offending row index
            raise ValueError(f"invalid manifest row at index {idx}: {exc}") from exc
        if row.patient_id in seen:
            raise ValueError(f"duplicate patient_id {row.patient_id!r}")
        seen.add(row.patient_id)

    if extra:
        # Extra columns are ignored, not rejected; note them for the caller.
        df.attrs["extra_columns"] = extra
    return df


def audit_availability(df: pd.DataFrame) -> ManifestAudit:
    """Count patients per modality and per combination; compute eligible size."""
    rows = [CohortRow(**_clean_record(raw)) for _, raw in df.iterrows()]

    modality_counts = {
        flag: sum(1 for r in rows if getattr(r, flag)) for flag in MODALITY_FLAGS
    }
    combination_counts: dict[str, int] = {}
    for r in rows:
        key = _combination_key(r)
        combination_counts[key] = combination_counts.get(key, 0) + 1

    return ManifestAudit(
        n_rows=len(rows),
        n_unique_patients=len({r.patient_id for r in rows}),
        modality_counts=modality_counts,
        combination_counts=dict(sorted(combination_counts.items())),
        n_eligible=sum(1 for r in rows if r.is_eligible()),
    )