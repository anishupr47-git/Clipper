"""Unit tests for autoclipper.track module.

Governed by PLAN.md §6.10, TESTS.md §2.4 (Tests 40-45), and DSA_REFERENCE.md §5.
"""

import cv2
import numpy as np

from autoclipper.framing_engine import (
    apply_mode_hysteresis,
    is_scene_cut,
    smooth_cx,
)


def test_smooth_cx_jitter():
    """Test 40: Synthetic high-frequency noise -> Median filter + EMA attenuates jitter."""
    np.random.seed(42)
    n = 100
    crop_w = 608.0
    frame_w = 1920.0
    base = 650.0
    # Add alternating high-frequency noise
    noise = np.array([15.0 if i % 2 == 0 else -15.0 for i in range(n)])
    raw_samples = np.full(n, base) + noise

    smoothed = smooth_cx(raw_samples, crop_w=crop_w, frame_w=frame_w)

    raw_jitter = np.std(np.diff(raw_samples))
    smoothed_jitter = np.std(np.diff(smoothed))

    assert smoothed_jitter < raw_jitter * 0.3
    assert len(smoothed) == n


def test_smooth_cx_dropout():
    """Test 41: Missing detections for 0.4s -> Gap filled without position reset."""
    # 0.4s at 6 fps is ~3 samples
    n = 30
    crop_w = 608.0
    frame_w = 1920.0
    raw_samples = np.linspace(400.0, 700.0, n)

    # Inject dropout of 3 samples (0.5s) in the middle
    dropout_start = 10
    dropout_len = 3
    raw_samples_with_nan = raw_samples.copy()
    raw_samples_with_nan[dropout_start : dropout_start + dropout_len] = np.nan

    smoothed = smooth_cx(raw_samples_with_nan, crop_w=crop_w, frame_w=frame_w)

    # Must contain zero NaNs
    assert not np.isnan(smoothed).any()
    # Must not reset to 0
    assert (smoothed > 300.0).all()
    # Smooth progression across dropout
    assert np.all(np.diff(smoothed) >= 0)


def test_smooth_cx_deadzone():
    """Test 42: Subject drifts within +/- 4% -> Camera center remains stationary."""
    n = 50
    crop_w = 608.0
    frame_w = 1920.0
    center = 650.0

    # Drift is strictly within +/- 4% of crop_w (4% of 608 = 24.32px)
    drift = 0.04 * crop_w * np.sin(np.linspace(0, 2 * np.pi, n))
    raw_samples = center + drift

    smoothed = smooth_cx(raw_samples, crop_w=crop_w, frame_w=frame_w)

    # Deadzone is +/- 6% of crop_w, so camera must remain completely stationary at initial center
    assert np.allclose(smoothed, smoothed[0], atol=1e-3)


def test_smooth_cx_bounds():
    """Test 43: Severe offset past frame width -> Clamped to [0, W - crop_w]."""
    crop_w = 608.0
    frame_w = 1920.0
    max_bound = frame_w - crop_w

    # Severe negative offset (past left boundary)
    left_samples = np.full(20, -150.0)
    smoothed_left = smooth_cx(left_samples, crop_w=crop_w, frame_w=frame_w)
    assert (smoothed_left >= 0.0).all()
    assert np.allclose(smoothed_left, 0.0)

    # Severe positive offset (past right boundary)
    right_samples = np.full(20, frame_w + 500.0)
    smoothed_right = smooth_cx(right_samples, crop_w=crop_w, frame_w=frame_w)
    assert (smoothed_right <= max_bound).all()
    assert np.allclose(smoothed_right, max_bound)

    # Mixed offsets with extreme outliers
    mixed = np.array([-500.0, 100.0, 600.0, 1200.0, 3000.0])
    smoothed_mixed = smooth_cx(mixed, crop_w=crop_w, frame_w=frame_w)
    assert (smoothed_mixed >= 0.0).all()
    assert (smoothed_mixed <= max_bound).all()


def test_scene_cut_reset():
    """Test 44: Histogram correlation < 0.5 -> Hard cut; EMA smoothing does not cross cut."""
    # 1. Test image histogram correlation function
    # Identical frames -> correlation = 1.0
    black_frame = np.zeros((100, 100, 3), dtype=np.uint8)
    white_frame = np.full((100, 100, 3), 255, dtype=np.uint8)
    assert is_scene_cut(black_frame, white_frame, threshold=0.50) is True
    assert is_scene_cut(black_frame, black_frame, threshold=0.50) is False

    # 2. Test that smooth_cx does not smooth across scene cut boundaries
    crop_w = 608.0
    frame_w = 1920.0
    # Scene 1: at 200px, Scene 2: at 1000px
    scene1 = np.full(10, 200.0)
    scene2 = np.full(10, 1000.0)
    samples = np.concatenate([scene1, scene2])

    # With scene cut at index 10:
    smoothed = smooth_cx(samples, crop_w=crop_w, frame_w=frame_w, scene_cuts=[10])

    # Index 9 should be at scene 1 (close to 200), Index 10 should immediately jump to scene 2 (close to 1000)
    assert np.isclose(smoothed[9], 200.0, atol=1.0)
    assert np.isclose(smoothed[10], 1000.0, atol=1.0)


def test_mode_hysteresis():
    """Test 45: Mode switch lasting 1.2s -> Merged into neighbor (kills flicker)."""
    fps = 6.0
    # 5s TRACK (30 frames), 1.2s BLUR (7 frames), 5s TRACK (30 frames)
    modes = ["TRACK"] * 30 + ["BLUR"] * 7 + ["TRACK"] * 30

    filtered = apply_mode_hysteresis(modes, fps=fps, min_duration_s=2.0)

    # The 7-frame (1.2s < 2.0s) BLUR segment must be merged into TRACK
    assert all(m == "TRACK" for m in filtered)
    assert len(filtered) == len(modes)


def test_plan_synthetic_video(tmp_path):
    """Test plan() produces a valid FramePlan on a synthetic video."""
    from autoclipper import db as db_mod
    from autoclipper.config import load_config
    from autoclipper.framing_engine import plan

    conn = db_mod.get_connection()
    try:
        db_mod.set_biometric_consent(conn, granted=True, details="test_track")
    finally:
        conn.close()

    video_path = tmp_path / "test_cut.mp4"
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    out = cv2.VideoWriter(str(video_path), fourcc, 30.0, (1920, 1080))
    for _ in range(30):
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        out.write(frame)
    out.release()

    cfg = load_config()
    fp = plan(video_path, cfg)
    assert fp.fps == 30.0
    assert len(fp.cx) == 30
    assert len(fp.mode) == 30
    assert len(fp.faces) == 30
    assert all(isinstance(c, float) for c in fp.cx)
