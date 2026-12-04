"""Unit tests for Dice and HD95 on hand-made masks."""
from __future__ import annotations

import numpy as np
from imagingops.segmentation_eval import dice, hd95, segmentation_report


def test_dice_identical():
    m = np.zeros((10, 10), dtype=int)
    m[2:5, 2:5] = 1
    assert dice(m, m) == 1.0


def test_dice_disjoint():
    a = np.zeros((10, 10), dtype=int)
    b = np.zeros((10, 10), dtype=int)
    a[0:3, 0:3] = 1
    b[7:10, 7:10] = 1
    assert dice(a, b) == 0.0


def test_dice_half_overlap():
    a = np.zeros((4, 4), dtype=int)
    b = np.zeros((4, 4), dtype=int)
    a[0:2, 0:2] = 1  # 4 voxels
    b[1:3, 0:2] = 1  # 4 voxels, overlap 2
    # 2*2 / (4+4) = 0.5
    assert dice(a, b) == 0.5


def test_dice_both_empty_is_one():
    z = np.zeros((5, 5), dtype=int)
    assert dice(z, z) == 1.0


def test_hd95_identical_is_zero():
    m = np.zeros((8, 8), dtype=int)
    m[2:5, 2:5] = 1
    assert hd95(m, m) == 0.0


def test_hd95_positive_for_shifted():
    a = np.zeros((10, 10), dtype=int)
    b = np.zeros((10, 10), dtype=int)
    a[2:5, 2:5] = 1
    b[5:8, 5:8] = 1
    assert hd95(a, b) > 0.0


def test_hd95_one_empty_is_inf():
    a = np.zeros((5, 5), dtype=int)
    b = np.zeros((5, 5), dtype=int)
    b[1, 1] = 1
    assert hd95(a, b) == float("inf")


def test_segmentation_report_aggregate():
    a = np.zeros((6, 6), dtype=int)
    a[1:4, 1:4] = 1
    report = segmentation_report([a, a], [a, a])
    assert report["n_cases"] == 2
    assert report["mean_dice"] == 1.0
    assert report["mean_hd95"] == 0.0
    assert len(report["per_case"]) == 2