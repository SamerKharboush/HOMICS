"""DICOM de-identification (addendum §5.1).

Removes the identifying tag groups, removes private (odd-group) tags, shifts
Study/Series/Acquisition dates by a **per-patient deterministic offset** keyed by a
secret salt from the environment (never written to the output), replaces
``PatientID`` with a deterministic pseudonym, and flags ``BurnedInAnnotation=YES``
for review. Returns an audit record of every tag changed.

The salt is read from ``HCC_DEID_SALT`` (env only -- never a config file, never a
log line, addendum §5.4). The same ``patient_id`` + salt always yields the same
offset and pseudonym, so a longitudinal study stays internally consistent, while
the offset is not reversible without the salt.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from datetime import datetime, timedelta

from pydantic import BaseModel

# Tags removed outright (addendum §5.1).
REMOVE_TAGS = {
    "PatientName": (0x0010, 0x0010),
    "PatientBirthDate": (0x0010, 0x0030),
    "InstitutionName": (0x0008, 0x0080),
    "ReferringPhysicianName": (0x0008, 0x0090),
    "AccessionNumber": (0x0008, 0x0050),
}
# Date tags shifted by the per-patient offset (addendum §5.1).
SHIFT_DATE_TAGS = {
    "StudyDate": (0x0008, 0x0020),
    "SeriesDate": (0x0008, 0x0021),
    "AcquisitionDate": (0x0008, 0x0022),
}
_PATIENT_ID = (0x0010, 0x0020)
_BURNED_IN = (0x0028, 0x0301)
# Deterministic offset range in days (DESIGN PARAMETER).
MAX_OFFSET_DAYS = 365


class DeidAudit(BaseModel):
    """Audit record of what de-identification changed (addendum §5.1)."""

    patient_pseudonym: str
    removed_tags: list[str]
    shifted_date_tags: list[str]
    offset_days: int
    private_tags_removed: int
    phi_burned_in: bool


def _secret_salt(salt: str | None) -> bytes:
    value = salt if salt is not None else os.environ.get("HCC_DEID_SALT")
    if not value:
        raise ValueError(
            "de-identification requires a secret salt (set HCC_DEID_SALT or pass salt=)"
        )
    return value.encode("utf-8")


def _digest(salt: bytes, patient_id: str) -> bytes:
    return hmac.new(salt, patient_id.encode("utf-8"), hashlib.sha256).digest()


def patient_pseudonym(patient_id: str, salt: str | None = None) -> str:
    """Deterministic, non-reversible pseudonym for a patient id."""
    return "anon_" + _digest(_secret_salt(salt), patient_id).hex()[:16]


def _pseudonym_from_salt(salt_bytes: bytes, patient_id: str) -> str:
    return "anon_" + _digest(salt_bytes, patient_id).hex()[:16]


def _offset_days(salt: bytes, patient_id: str) -> int:
    """Deterministic offset in ``[-MAX_OFFSET_DAYS, MAX_OFFSET_DAYS]``."""
    raw = int.from_bytes(_digest(salt, patient_id)[:4], "big")
    return (raw % (2 * MAX_OFFSET_DAYS + 1)) - MAX_OFFSET_DAYS


def _shift(value: str, days: int) -> str:
    if not value:
        return value
    return (datetime.strptime(value, "%Y%m%d") + timedelta(days=days)).strftime("%Y%m%d")


def deidentify(dataset, patient_id: str, salt: str | None = None) -> DeidAudit:
    """De-identify one pydicom ``Dataset`` in place; return the audit record."""
    salt_bytes = _secret_salt(salt)
    removed: list[str] = []
    shifted: list[str] = []
    private_removed = 0

    # Remove private (odd-group) tags.
    for elem in list(dataset):
        if elem.tag.is_private:
            del dataset[elem.tag]
            private_removed += 1

    # Remove identifying tags.
    for name, tag in REMOVE_TAGS.items():
        if tag in dataset:
            del dataset[tag]
            removed.append(name)

    # Replace PatientID with a deterministic pseudonym.
    if _PATIENT_ID in dataset:
        del dataset[_PATIENT_ID]
        removed.append("PatientID")
    dataset.PatientID = _pseudonym_from_salt(salt_bytes, patient_id)

    # Shift dates by the per-patient offset.
    days = _offset_days(salt_bytes, patient_id)
    for name, tag in SHIFT_DATE_TAGS.items():
        if tag in dataset and dataset[tag].value:
            dataset[tag].value = _shift(str(dataset[tag].value), days)
            shifted.append(name)

    # Burned-in annotation: preserve the original value; never overwrite YES on
    # every file. Needs human review (quarantine from export) when the original is
    # YES or the tag is missing/unknown; explicitly NO is the only "clean" value.
    original = None
    if _BURNED_IN in dataset and dataset[_BURNED_IN].value not in (None, ""):
        original = str(dataset[_BURNED_IN].value).strip().upper()
    if original == "NO":
        phi_burned_in = False  # preserve NO
    elif original == "YES":
        phi_burned_in = True  # preserve YES
    else:
        phi_burned_in = True  # missing/unknown -> flag for review
        dataset.BurnedInAnnotation = "YES"

    return DeidAudit(
        patient_pseudonym=dataset.PatientID,
        removed_tags=removed,
        shifted_date_tags=shifted,
        offset_days=days,
        private_tags_removed=private_removed,
        phi_burned_in=phi_burned_in,
    )