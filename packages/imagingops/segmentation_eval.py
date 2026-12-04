"""Binary-mask segmentation metrics for E-P6-SEG (addendum §6.2).

Dice coefficient and 95th-percentile Hausdorff distance (HD95) for binary masks,
per case and aggregated. Implemented with numpy + scipy.ndimage (no MONAI/nnU-Net
dependency). Published E-P6-SEG targets are cited to ``docs/research/sota-2026.md``
only and are never produced here; this module only *measures* a candidate mask.
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import distance_transform_edt

EPS = 1e-9


def _as_binary(mask: np.ndarray) -> np.ndarray:
    return np.asarray(mask).astype(bool)


def dice(pred: np.ndarray, target: np.ndarray) -> float:
    """Dice coefficient between two binary masks (1.0 = perfect overlap)."""
    p, t = _as_binary(pred), _as_binary(target)
    if p.shape != t.shape:
        raise ValueError(f"shape mismatch: {p.shape} vs {t.shape}")
    total = p.sum() + t.sum()
    if total == 0:
        return 1.0  # both empty -> perfect agreement
    return float(2.0 * np.logical_and(p, t).sum() / total)


def hd95(pred: np.ndarray, target: np.ndarray) -> float:
    """95th-percentile Hausdorff distance in voxels (0.0 = identical)."""
    p, t = _as_binary(pred), _as_binary(target)
    if p.shape != t.shape:
        raise ValueError(f"shape mismatch: {p.shape} vs {t.shape}")
    if p.sum() == 0 and t.sum() == 0:
        return 0.0
    if p.sum() == 0 or t.sum() == 0:
        return float("inf")  # one empty, one not -> maximally distant
    d_p = distance_transform_edt(~p)  # distance to nearest target voxel
    d_t = distance_transform_edt(~t)  # distance to nearest pred voxel
    surface = np.concatenate([d_p[t], d_t[p]])
    return float(np.percentile(surface, 95))


def segmentation_report(
    predictions: list[np.ndarray],
    targets: list[np.ndarray],
) -> dict:
    """Per-case Dice/HD95 plus aggregate mean Dice and mean HD95."""
    per_case = [
        {"case": i, "dice": dice(p, t), "hd95": hd95(p, t)}
        for i, (p, t) in enumerate(zip(predictions, targets, strict=True))
    ]
    if not per_case:
        return {"per_case": [], "mean_dice": None, "mean_hd95": None, "n_cases": 0}
    return {
        "per_case": per_case,
        "mean_dice": float(np.mean([c["dice"] for c in per_case])),
        "mean_hd95": float(np.mean([c["hd95"] for c in per_case])),
        "n_cases": len(per_case),
    }