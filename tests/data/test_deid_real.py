"""Part E: DICOM de-identification on REAL pydicom sample files.

Uses ``pydicom.data.get_testdata_file`` (CT + MR, including files with private
tags). Marked ``data`` (excluded by default). After ``deidentify``:

- no addendum §5.1 tag carries its original value,
- no private (odd-group) tags remain,
- Study/Series/Acquisition dates are shifted by the same per-patient offset.

A broader PS3.15 Basic Profile subset check documents identifying tags the de-id
does NOT yet handle; that gap is captured by a strict ``xfail`` naming the tags.
"""
from __future__ import annotations

import pydicom
import pytest
from imagingops.deid import (
    REMOVE_TAGS,
    SHIFT_DATE_TAGS,
    deidentify,
    patient_pseudonym,
)
from pydicom.data import get_testdata_file

pytestmark = pytest.mark.data

SALT = "real-file-test-salt"

# addendum §5.1 removed tags + the date tags + PatientID (pseudonymised).
REMOVED_5_1 = [n for n in REMOVE_TAGS]  # PatientName, PatientBirthDate, ...

# PS3.15 Basic Profile identifying tags NOT handled by imagingops.deid (gap).
PS3_15_UNHANDLED = {
    "PatientAddress": 0x00101040,
    "InstitutionAddress": 0x00080081,
    "OperatorsName": 0x00080070,
    "StudyID": 0x00200010,
    "DeviceSerialNumber": 0x00181000,
    "StudyDescription": 0x00081030,
    "SeriesDescription": 0x0008103E,
}


def _read(name: str):
    path = get_testdata_file(name)
    assert path is not None, name
    return pydicom.dcmread(path, stop_before_pixels=True)


CT = "CT_small.dcm"  # 179 private tags
MR = "MR_small.dcm"
MR_SIEMENS = "MR-SIEMENS-DICOM-WithOverlays.dcm"  # 9 private tags, full §5.1 set


@pytest.mark.parametrize("fname", [CT, MR, MR_SIEMENS])
def test_no_5_1_tag_carries_original(fname):
    ds = _read(fname)
    originals = {}
    for name, tag in REMOVE_TAGS.items():
        if tag in ds:
            originals[name] = str(ds[tag].value)
    orig_pid = str(ds[0x00100020].value) if 0x00100020 in ds else None

    audit = deidentify(ds, patient_id="PATIENT-1", salt=SALT)

    # Removed tags are gone (never carry the original).
    for name in REMOVE_TAGS:
        tag = REMOVE_TAGS[name]
        assert tag not in ds, f"{name} still present"
    # PatientID is a pseudonym, not the original.
    assert ds.PatientID == patient_pseudonym("PATIENT-1", SALT)
    if orig_pid is not None:
        assert ds.PatientID != orig_pid
    # Shifted date tags changed by the audit offset (when they had a value).
    for name, tag in SHIFT_DATE_TAGS.items():
        if tag in ds and ds[tag].value:
            assert name in audit.shifted_date_tags


@pytest.mark.parametrize("fname", [CT, MR_SIEMENS])
def test_private_tags_removed(fname):
    ds = _read(fname)
    assert any(e.tag.is_private for e in ds), "expected private tags in fixture"
    audit = deidentify(ds, patient_id="PATIENT-2", salt=SALT)
    assert not any(e.tag.is_private for e in ds), "private tags survived de-id"
    assert audit.private_tags_removed > 0


def test_dates_shifted_consistently_per_patient():
    """Same patient_id -> same offset; dates move by exactly that offset."""
    from imagingops.deid import _offset_days, _secret_salt, _shift

    ds1 = _read(MR_SIEMENS)
    ds2 = _read(MR_SIEMENS)
    orig_study = str(ds1.StudyDate)
    a1 = deidentify(ds1, patient_id="LONGITUDINAL-9", salt=SALT)
    a2 = deidentify(ds2, patient_id="LONGITUDINAL-9", salt=SALT)

    assert a1.offset_days == a2.offset_days
    expected = _shift(orig_study, a1.offset_days)
    assert str(ds1.StudyDate) == expected
    assert str(ds2.StudyDate) == expected
    # Offset matches the documented per-patient derivation.
    assert a1.offset_days == _offset_days(_secret_salt(SALT), "LONGITUDINAL-9")


@pytest.mark.xfail(
    strict=True,
    reason="GAP: imagingops.deid does not replace Study/Series/SOP Instance UIDs, "
           "which PS3.15 Basic Profile requires (UIDs can embed institution roots "
           "and timestamps).",
)
def test_ps3_15_uids_replaced():
    """xfail gap: instance UIDs survive de-identification unchanged."""
    ds = _read(MR_SIEMENS)
    before = {k: str(ds.get(k)) for k in
              ("StudyInstanceUID", "SeriesInstanceUID", "SOPInstanceUID") if k in ds}
    assert before, "fixture file has no instance UIDs"
    deidentify(ds, patient_id="PATIENT-3", salt=SALT)
    kept = [k for k, v in before.items() if str(ds.get(k)) == v]
    assert kept == [], f"instance UIDs not replaced: {kept}"


@pytest.mark.xfail(
    strict=True,
    reason="GAP: imagingops.deid does not remove these PS3.15 Basic Profile "
           "identifying tags (PatientAddress, InstitutionAddress, OperatorsName, "
           "StudyID, DeviceSerialNumber, StudyDescription, SeriesDescription); "
           "they survive de-identification on real files.",
)
def test_ps3_15_basic_profile_subset_handled():
    """xfail gap: PS3.15 identifying tags beyond the §5.1 subset remain."""
    ds = _read(MR_SIEMENS)
    deidentify(ds, patient_id="PATIENT-3", salt=SALT)
    remaining = [name for name, tag in PS3_15_UNHANDLED.items() if tag in ds]
    # This assertion fails today (the tags remain) -> strict xfail documents the gap.
    assert remaining == [], f"unhandled PS3.15 identifying tags survived: {remaining}"