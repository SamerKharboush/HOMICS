"""DICOM de-identification (addendum §5.1).

Applies a documented **action table** to every dataset (recursively into
sequences):

- ``remove``      — delete the tag outright.
- ``blank``       — keep the tag but set an empty value.
- ``replace-UID`` — replace the UID with a deterministic salted UID under the
  ``2.25`` UUID-derived root (``pydicom.uid.generate_uid`` with
  ``entropy_srcs=[salt, original uid]``). The same original UID always maps to
  the same new UID, so a longitudinal study stays internally consistent and
  ``ReferencedSOPInstanceUID`` references inside sequences stay valid.
- ``shift-date``  — shift Study/Series/Acquisition dates by a **per-patient
  deterministic offset** keyed by a secret salt (the offset is kept, the
  original dates are not).

``PatientID`` is replaced with a deterministic pseudonym. ``BurnedInAnnotation``
is preserved (``NO``) or flagged ``YES`` for review. Every action is recorded in
the returned :class:`DeidAudit`.

The salt is read from ``HCC_DEID_SALT`` (env only -- never a config file, never a
log line, addendum §5.4). The same ``patient_id`` + salt always yields the same
offset, pseudonym and UID mapping, while none of it is reversible without the
salt.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from datetime import datetime, timedelta

from pydantic import BaseModel
from pydicom.uid import generate_uid

# --- action table (addendum §5.1) ----------------------------------------
# remove: identifying tags deleted outright.
REMOVE_TAGS: dict[str, tuple[int, int]] = {
    "PatientName": (0x0010, 0x0010),
    "PatientBirthDate": (0x0010, 0x0030),
    "InstitutionName": (0x0008, 0x0080),
    "ReferringPhysicianName": (0x0008, 0x0090),
    "AccessionNumber": (0x0008, 0x0050),
    # PS3.15 Basic Profile identifying tags.
    "PatientAddress": (0x0010, 0x1040),
    "InstitutionAddress": (0x0008, 0x0081),
    "OperatorsName": (0x0008, 0x0070),
    "StudyID": (0x0020, 0x0010),
    "DeviceSerialNumber": (0x0018, 0x1000),
    "StudyDescription": (0x0008, 0x1030),
    "SeriesDescription": (0x0008, 0x103E),
}
# blank: kept but emptied.
BLANK_TAGS: dict[str, tuple[int, int]] = {
    "OtherPatientIDs": (0x0010, 0x1000),
    "OtherPatientNames": (0x0010, 0x1001),
    "PatientTelephoneNumbers": (0x0010, 0x2154),
    "PerformingPhysicianName": (0x0008, 0x1050),
    "RequestingPhysician": (0x0032, 0x1090),
    "PhysiciansOfRecord": (0x0008, 0x1048),
    "InstitutionalDepartmentName": (0x0008, 0x1040),
    "StationName": (0x0008, 0x1010),
    "PatientComments": (0x0010, 0x4000),
    "AdditionalPatientHistory": (0x0010, 0x2000),
}
# replace-UID: deterministic salted UIDs (references stay consistent).
REPLACE_UID_TAGS: dict[str, tuple[int, int]] = {
    "StudyInstanceUID": (0x0020, 0x000D),
    "SeriesInstanceUID": (0x0020, 0x000E),
    "SOPInstanceUID": (0x0008, 0x0018),
    "FrameOfReferenceUID": (0x0020, 0x0052),
    "ReferencedSOPInstanceUID": (0x0008, 0x1155),
}
# shift-date: moved by the per-patient offset.
SHIFT_DATE_TAGS: dict[str, tuple[int, int]] = {
    "StudyDate": (0x0008, 0x0020),
    "SeriesDate": (0x0008, 0x0021),
    "AcquisitionDate": (0x0008, 0x0022),
}

_PATIENT_ID = (0x0010, 0x0020)
_BURNED_IN = (0x0028, 0x0301)
_MEDIA_STORAGE_SOP_INSTANCE_UID = (0x0002, 0x0003)
# Deterministic offset range in days (DESIGN PARAMETER).
MAX_OFFSET_DAYS = 365


class DeidAudit(BaseModel):
    """Audit record of what de-identification changed (addendum §5.1)."""

    patient_pseudonym: str
    removed_tags: list[str]
    blanked_tags: list[str]
    replaced_uids: list[str]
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


def _new_uid(salt_bytes: bytes, original_uid: str) -> str:
    """Deterministic salted UID under the 2.25 root; same input -> same output."""
    return generate_uid(prefix="2.25.", entropy_srcs=[salt_bytes.hex(), str(original_uid)])


def _process(dataset, salt_bytes: bytes, days: int, audit: dict, top: bool) -> None:
    """Apply the action table to one dataset, recursing into sequences."""
    # Remove private (odd-group) tags.
    for elem in list(dataset):
        if elem.tag.is_private:
            del dataset[elem.tag]
            audit["private_tags_removed"] += 1

    # remove
    for name, tag in REMOVE_TAGS.items():
        if tag in dataset:
            del dataset[tag]
            audit["removed_tags"].append(name)
    # blank
    for name, tag in BLANK_TAGS.items():
        if tag in dataset:
            dataset[tag].value = ""
            audit["blanked_tags"].append(name)
    # replace-UID
    for name, tag in REPLACE_UID_TAGS.items():
        if tag in dataset and dataset[tag].value:
            dataset[tag].value = _new_uid(salt_bytes, str(dataset[tag].value))
            audit["replaced_uids"].append(name)
    # shift-date
    for name, tag in SHIFT_DATE_TAGS.items():
        if tag in dataset and dataset[tag].value:
            dataset[tag].value = _shift(str(dataset[tag].value), days)
            audit["shifted_date_tags"].append(name)

    # PatientID pseudonym (top level only).
    if top and _PATIENT_ID in dataset:
        del dataset[_PATIENT_ID]
        audit["removed_tags"].append("PatientID")
    if top:
        dataset.PatientID = _pseudonym_from_salt(salt_bytes, audit["patient_id"])

    # Recurse into sequence items.
    for elem in list(dataset):
        if elem.VR == "SQ":
            for item in elem.value:
                _process(item, salt_bytes, days, audit, top=False)


def deidentify(dataset, patient_id: str, salt: str | None = None) -> DeidAudit:
    """De-identify one pydicom ``Dataset`` in place; return the audit record."""
    salt_bytes = _secret_salt(salt)
    days = _offset_days(salt_bytes, patient_id)
    audit: dict = {
        "patient_id": patient_id,
        "removed_tags": [],
        "blanked_tags": [],
        "replaced_uids": [],
        "shifted_date_tags": [],
        "private_tags_removed": 0,
    }

    _process(dataset, salt_bytes, days, audit, top=True)

    # Keep file_meta.MediaStorageSOPInstanceUID in sync with SOPInstanceUID.
    file_meta = getattr(dataset, "file_meta", None)
    if (
        file_meta is not None
        and _MEDIA_STORAGE_SOP_INSTANCE_UID in file_meta
        and (0x0008, 0x0018) in dataset
    ):
        file_meta[_MEDIA_STORAGE_SOP_INSTANCE_UID].value = dataset[(0x0008, 0x0018)].value

    # Burned-in annotation: preserve NO/YES; missing/unknown -> flag for review.
    original = None
    if _BURNED_IN in dataset and dataset[_BURNED_IN].value not in (None, ""):
        original = str(dataset[_BURNED_IN].value).strip().upper()
    if original == "NO":
        phi_burned_in = False
    elif original == "YES":
        phi_burned_in = True
    else:
        phi_burned_in = True
        dataset.BurnedInAnnotation = "YES"

    return DeidAudit(
        patient_pseudonym=dataset.PatientID,
        removed_tags=audit["removed_tags"],
        blanked_tags=audit["blanked_tags"],
        replaced_uids=audit["replaced_uids"],
        shifted_date_tags=audit["shifted_date_tags"],
        offset_days=days,
        private_tags_removed=audit["private_tags_removed"],
        phi_burned_in=phi_burned_in,
    )