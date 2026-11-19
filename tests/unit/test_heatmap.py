"""Unit tests for autoclipper.heatmap module.

Catalogued in TESTS.md §2.2 (8 cases, 23-30).
"""

import pytest
from autoclipper.heatmap import peaks


def test_peaks_empty_heatmap():
    assert peaks(None, duration=100.0) == []
    assert peaks([], duration=100.0) == []


def test_peaks_too_few_bins():
    # Only 15 bins (< 20 bins required)
    bins = [
        {"start_time": i * 5.0, "end_time": (i + 1) * 5.0, "value": 0.95}
        for i in range(15)
    ]
    assert peaks(bins, duration=100.0) == []


def test_peaks_skip_head():
    # 25 bins across 100s. Spike at t=2.0s (in head 4% of 100s = 4.0s)
    bins = [
        {"start_time": 0.0, "end_time": 4.0, "value": 0.99}  # center 2.0s
    ] + [
        {"start_time": 4.0 + i * 4.0, "end_time": 8.0 + i * 4.0, "value": 0.50}
        for i in range(24)
    ]
    res = peaks(bins, duration=100.0)
    # The 0.99 spike in the first 4% should be skipped
    assert len(res) == 0


def test_peaks_min_value_threshold():
    # 25 bins, all below 0.70
    bins = [
        {"start_time": i * 4.0, "end_time": (i + 1) * 4.0, "value": 0.65}
        for i in range(25)
    ]
    assert peaks(bins, duration=100.0) == []


def test_peaks_center_math():
    # 25 bins. One peak at [10.0, 20.0] -> center = 15.0s, window = [0.0, 60.0]
    bins = [
        {"start_time": i * 4.0, "end_time": (i + 1) * 4.0, "value": 0.50}
        for i in range(25)
    ]
    bins[3] = {"start_time": 10.0, "end_time": 20.0, "value": 0.92}
    res = peaks(bins, duration=200.0)
    assert len(res) == 1
    start, end, score = res[0]
    # center is 15.0; window is [15-45, 15+45] clamped to [0.0, 60.0]
    assert start == 0.0
    assert end == 60.0
    assert score == 0.92


def test_peaks_nms_suppression():
    # 25 bins. Two peaks at 50s and 70s (gap is 20s < 45s min_gap)
    bins = [
        {"start_time": i * 4.0, "end_time": (i + 1) * 4.0, "value": 0.50}
        for i in range(25)
    ]
    bins[12] = {"start_time": 49.0, "end_time": 51.0, "value": 0.95}  # center 50
    bins[17] = {"start_time": 69.0, "end_time": 71.0, "value": 0.85}  # center 70
    res = peaks(bins, duration=200.0, min_gap=45.0)
    # The lower peak at 70s should be suppressed
    assert len(res) == 1
    assert res[0][2] == 0.95


def test_peaks_boundary_clamping():
    # Peak at center 10.0s in 100s video
    # 10 - 45 = -35 -> clamp 0.0; 10 + 45 = 55.0
    bins = [
        {"start_time": i * 4.0, "end_time": (i + 1) * 4.0, "value": 0.50}
        for i in range(25)
    ]
    bins[2] = {"start_time": 8.0, "end_time": 12.0, "value": 0.90}  # center 10
    res = peaks(bins, duration=100.0)
    assert len(res) == 1
    start, end, _ = res[0]
    assert start == 0.0
    assert end == 55.0


def test_peaks_stable_ties():
    # Two identical peaks at 20s and 80s (> 45s apart) with value 0.90
    bins = [
        {"start_time": i * 4.0, "end_time": (i + 1) * 4.0, "value": 0.50}
        for i in range(25)
    ]
    bins[5] = {"start_time": 18.0, "end_time": 22.0, "value": 0.90}  # center 20
    bins[20] = {"start_time": 78.0, "end_time": 82.0, "value": 0.90}  # center 80
    res = peaks(bins, duration=200.0)
    assert len(res) == 2
    # Deterministic order
    assert res[0][0] < res[1][0]
