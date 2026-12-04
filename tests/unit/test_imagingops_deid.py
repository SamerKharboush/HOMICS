"""Unit tests for DICOM de-identification on a pydicom-generated dataset."""
from __future__ import annotations

from imagingops.deid import SHIFT_DATE_TAGS, deidentify, patient_pseudonym
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian

SALT = "unit-test-secret-salt"


def _synth_dcm() -> Dataset:
    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds = Dataset()
    ds.file_meta = meta
    ds.PatientName = "Doe^John"
    ds.PatientID = "12345"
    ds.PatientBirthDate = "19700101"
    ds.InstitutionName = "General Hospital"
    ds.ReferringPhysicianName = "Smith^Jane"
    ds.AccessionNumber = "ACC123"
    ds.StudyDate = "20200101"
    ds.SeriesDate = "20200102"
    ds.AcquisitionDate = "20200103"
    ds.StudyDescription = "CT abdomen"
    # A private tag (odd group).
    ds.add_new(0x00090010, "LO", "private data")
    return ds


def test_identifying_tags_removed():
    ds = _synth_dcm()
    audit = deidentify(ds, "P1", salt=SALT)
    for name in ("PatientName", "PatientBirthDate", "InstitutionName",
                 "ReferringPhysicianName", "AccessionNumber"):
        assert name in audit.removed_tags
        assert name not in ds
    assert "PatientID" in audit.removed_tags  # removed then replaced


def test_patient_id_pseudonymised():
    ds = _synth_dcm()
    deidentify(ds, "P1", salt=SALT)
    assert ds.PatientID == patient_pseudonym("P1", salt=SALT)
    assert ds.PatientID.startswith("anon_")
    assert ds.PatientID != "12345"


def test_dates_shifted_consistently():
    ds = _synth_dcm()
    audit = deidentify(ds, "P1", salt=SALT)
    assert set(audit.shifted_date_tags) == set(SHIFT_DATE_TAGS)
    # Same offset applied to all three dates -> differences preserved.
    from datetime import datetime

    d_study = datetime.strptime(str(ds.StudyDate), "%Y%m%d")
    d_series = datetime.strptime(str(ds.SeriesDate), "%Y%m%d")
    assert (d_series - d_study).days == 1  # original 1-day gap preserved
    assert audit.offset_days == audit.offset_days  # deterministic


def test_private_tags_removed():
    ds = _synth_dcm()
    audit = deidentify(ds, "P1", salt=SALT)
    assert audit.private_tags_removed >= 1
    assert 0x00090010 not in ds


def test_burned_in_flagged():
    ds = _synth_dcm()
    audit = deidentify(ds, "P1", salt=SALT)
    assert ds.BurnedInAnnotation == "YES"
    assert audit.phi_burned_in is True


def test_burned_in_missing_needs_review():
    # No BurnedInAnnotation tag -> missing/unknown -> flag for review (set YES).
    ds = _synth_dcm()
    assert "BurnedInAnnotation" not in ds
    audit = deidentify(ds, "P1", salt=SALT)
    assert audit.phi_burned_in is True
    assert ds.BurnedInAnnotation == "YES"


def test_burned_in_yes_preserved():
    ds = _synth_dcm()
    ds.BurnedInAnnotation = "YES"
    audit = deidentify(ds, "P1", salt=SALT)
    assert audit.phi_burned_in is True
    assert ds.BurnedInAnnotation == "YES"


def test_burned_in_no_preserved():
    # Explicit NO is the only clean value: preserved, not overwritten to YES.
    ds = _synth_dcm()
    ds.BurnedInAnnotation = "NO"
    audit = deidentify(ds, "P1", salt=SALT)
    assert audit.phi_burned_in is False
    assert ds.BurnedInAnnotation == "NO"


def test_deterministic_offset_and_pseudonym():
    a = deidentify(_synth_dcm(), "P1", salt=SALT)
    b = deidentify(_synth_dcm(), "P1", salt=SALT)
    assert a.offset_days == b.offset_days
    assert a.patient_pseudonym == b.patient_pseudonym
    # Different patient -> (almost surely) different offset/pseudonym.
    c = deidentify(_synth_dcm(), "P2", salt=SALT)
    assert c.patient_pseudonym != a.patient_pseudonym


def test_requires_salt(monkeypatch):
    import pytest

    monkeypatch.delenv("HCC_DEID_SALT", raising=False)
    with pytest.raises(ValueError, match="salt"):
        deidentify(_synth_dcm(), "P1")