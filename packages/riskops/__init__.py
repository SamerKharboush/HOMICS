"""riskops — P6 multimodal HCC risk statistical core (SPEC §5, addendum §8.4).

The validated statistical core every P6 model plugs into: the frozen cohort
manifest (SPEC §2.1), patient-/site-level splits with leakage guards, survival
metrics with IPCW and bootstrap CIs, a reference Cox PH model, the I01–I05
imaging ladder enumeration, and an MLflow-logged nested-CV experiment runner.

Deep-learning encoders, nnU-Net and MONAI training are out of scope. Research
and decision support only. Never diagnosis, prescribing or treatment selection.
Every reported number comes from a run logged in MLflow or a cited publication.
"""
from __future__ import annotations

from riskops.manifest import CohortRow, ManifestAudit, audit_availability, load_manifest
from riskops.splits import (
    assert_no_leakage,
    assert_no_post_index_inputs,
    kfold_patient_indices,
    nested_cv_indices,
    site_held_out_indices,
)

__all__ = [
    "CohortRow",
    "ManifestAudit",
    "assert_no_leakage",
    "assert_no_post_index_inputs",
    "audit_availability",
    "kfold_patient_indices",
    "load_manifest",
    "nested_cv_indices",
    "site_held_out_indices",
]

__version__ = "0.1.0"