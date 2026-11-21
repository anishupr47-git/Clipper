"""Unit tests for the benchmark evaluation harness.

Governed by PLAN.md §4.3, §7.6, and Phase 2 Task 2.5.
"""

from pathlib import Path

from bench.evaluate import (
    compute_iou,
    evaluate_video_hits,
    generate_markdown_report,
    load_benchmark_dataset,
    run_benchmark_evaluation,
)


def test_load_benchmark_dataset():
    """Verify default catalog conforms to diversity and size requirements."""
    videos = load_benchmark_dataset()
    assert len(videos) >= 10, f"Expected >= 10 videos, got {len(videos)}"

    content_types = {v.content_type for v in videos}
    assert len(content_types) >= 3, f"Expected >= 3 content types, got {content_types}"
    assert "podcast" in content_types
    assert "lecture" in content_types
    assert "tech_review" in content_types

    for v in videos:
        assert v.video_id
        assert v.title
        assert v.duration > 0
        assert len(v.ground_truth_moments) >= 1
        for m in v.ground_truth_moments:
            assert m.start < m.end
            assert m.description


def test_compute_iou_math():
    """Verify temporal intersection-over-union calculation."""
    # 1. Exact match
    assert compute_iou(10.0, 30.0, 10.0, 30.0) == 1.0

    # 2. Completely disjoint
    assert compute_iou(0.0, 10.0, 20.0, 30.0) == 0.0

    # 3. 50% overlap: [0, 20] and [10, 30] -> intersection 10, union 30 -> 1/3
    assert abs(compute_iou(0.0, 20.0, 10.0, 30.0) - (10.0 / 30.0)) < 1e-4

    # 4. Nested interval: [10, 20] inside [0, 30] -> intersection 10, union 30 -> 1/3
    assert abs(compute_iou(10.0, 20.0, 0.0, 30.0) - (10.0 / 30.0)) < 1e-4


def test_evaluate_video_hits():
    """Verify hit detection respects top_k and IoU threshold."""
    ground_truth = [(100.0, 130.0), (500.0, 530.0)]

    # Prediction 1: IoU = 1.0 (exact hit on first GT)
    # Prediction 2: Miss
    # Prediction 3: Miss
    preds = [(100.0, 130.0), (200.0, 230.0), (300.0, 330.0)]

    hit, best_iou, best_p, best_g = evaluate_video_hits(preds, ground_truth, iou_threshold=0.50, top_k=3)
    assert hit is True
    assert best_iou == 1.0
    assert best_p == (100.0, 130.0)
    assert best_g == (100.0, 130.0)

    # If top_k=1 and first pred is a miss:
    preds_miss_first = [(200.0, 230.0), (100.0, 130.0)]
    hit_k1, iou_k1, _, _ = evaluate_video_hits(preds_miss_first, ground_truth, iou_threshold=0.50, top_k=1)
    assert hit_k1 is False
    assert iou_k1 == 0.0


def test_run_benchmark_evaluation_custom_predictions():
    """Verify evaluation aggregation across multiple content categories."""
    videos = load_benchmark_dataset()
    custom_preds = {}

    # Set hits for first 3 videos, misses for rest
    for i, v in enumerate(videos):
        if i < 8:
            # Overlap with first GT
            first_gt = v.ground_truth_moments[0]
            custom_preds[v.video_id] = [(first_gt.start, first_gt.end)]
        else:
            custom_preds[v.video_id] = [(9999.0, 10020.0)]

    results = run_benchmark_evaluation(predictions_map=custom_preds, iou_threshold=0.50)
    assert results["total_videos"] == len(videos)
    assert results["hit_at_3"] == round(8.0 / len(videos), 4)
    assert results["content_types_count"] >= 3
    assert "podcast" in results["category_summary"]


def test_generate_markdown_report_formatting(tmp_path: Path):
    """Verify generated report conforms to docs/BENCHMARKS.md specifications."""
    results = run_benchmark_evaluation(iou_threshold=0.50)
    report_md = generate_markdown_report(results)

    assert "# AutoClipper Candidate Discovery Benchmarks" in report_md
    assert "## 1. Executive Summary" in report_md
    assert "## 2. Category Performance Breakdown" in report_md
    assert "## 3. Per-Video Evaluation Matrix" in report_md
    assert "## 4. Hardware & Efficiency Telemetry" in report_md
    assert "## 5. Gate 2 Assessment" in report_md
    assert "PASSED" in report_md
