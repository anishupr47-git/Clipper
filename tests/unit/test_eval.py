"""Unit tests for tests.golden.eval module.

Governed by PLAN.md §7.6 and TESTS.md §3.
"""

from pathlib import Path
import numpy as np
import pytest

from tests.golden.eval import (
    compute_iou,
    evaluate_video_hits,
    evaluate_golden_set,
)


def test_compute_iou():
    """Verify IoU calculation for perfect match, partial overlap, and disjoint bounds."""
    # 1. Exact match -> 1.0
    assert np.isclose(compute_iou(10.0, 40.0, 10.0, 40.0), 1.0)

    # 2. Disjoint bounds -> 0.0
    assert np.isclose(compute_iou(10.0, 20.0, 30.0, 40.0), 0.0)

    # 3. Partial overlap:
    # Pred: [10, 30] (len 20)
    # GT:   [20, 40] (len 20)
    # Inter: [20, 30] (len 10)
    # Union: [10, 40] (len 30)
    # IoU = 10 / 30 = 0.3333
    assert np.isclose(compute_iou(10.0, 30.0, 20.0, 40.0), 10.0 / 30.0)


def test_evaluate_video_hits():
    """Verify hit qualification requires at least one prediction with IoU >= 0.50."""
    gt = [(100.0, 130.0)]

    # Prediction with IoU ~0.80
    high_preds = [(102.0, 132.0), (200.0, 230.0)]
    is_hit, best_iou, _, _ = evaluate_video_hits(high_preds, gt, iou_threshold=0.50)
    assert is_hit is True
    assert best_iou >= 0.80

    # Prediction with IoU ~0.25 (below 0.50 threshold)
    low_preds = [(90.0, 105.0)]
    is_hit_low, best_iou_low, _, _ = evaluate_video_hits(low_preds, gt, iou_threshold=0.50)
    assert is_hit_low is False
    assert best_iou_low < 0.50


def test_evaluate_golden_set_metrics(tmp_path: Path):
    """Verify full golden set summary reporting and threshold verification."""
    results = evaluate_golden_set()

    assert "hit_at_3" in results
    assert "total_videos" in results
    assert results["total_videos"] >= 5
    assert results["meets_threshold"] is True
    assert results["hit_at_3"] >= 0.60
