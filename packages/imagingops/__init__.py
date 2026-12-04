"""imagingops — P6 imaging utilities (addendum §5.1, §6.2).

DICOM de-identification (addendum §5.1) and binary-mask segmentation metrics
(Dice, HD95) for E-P6-SEG. Deep-learning encoders, nnU-Net and MONAI training are
out of scope. Research and decision support only.
"""
from __future__ import annotations

from imagingops.deid import DeidAudit, deidentify
from imagingops.segmentation_eval import dice, hd95, segmentation_report

__all__ = [
    "DeidAudit",
    "deidentify",
    "dice",
    "hd95",
    "segmentation_report",
]

__version__ = "0.1.0"