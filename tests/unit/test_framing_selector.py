"""Unit tests for Auto Framing Selector, Content Profiles, and Hysteresis Smoothing.

Governed by AutoClipper Framing, Fidelity and Problem Catalog (v3) §3, §9 (Problems A1, A6, A7, A13, A15),
and §10 (Step 10).
"""

import pytest

from autoclipper.facecam import FacecamRect
from autoclipper.framing import auto_select_framing, smooth_framing_modes


def test_auto_selector_3_video_fixture_set():
    """Catalog v3 §10 Step 10: 3-video fixture set picks expected modes."""
    # Video 1: Streamer with facecam in top-left corner
    dets_streamer = [[(50.0, 40.0, 100.0, 100.0)] for _ in range(10)]
    mode1, reason1, conf1, rect1 = auto_select_framing(
        sw=1920,
        sh=1080,
        detections_per_frame=dets_streamer,
        content_profile="gaming",
    )
    assert mode1 == "FACECAM_STACK"
    assert "facecam" in reason1
    assert conf1 >= 0.70
    assert rect1 is not None

    # Video 2: Pure gameplay / IRL stream with NO webcam (empty detections)
    mode2, reason2, conf2, rect2 = auto_select_framing(
        sw=1920,
        sh=1080,
        detections_per_frame=[],
        content_profile="gaming",
    )
    assert mode2 == "FULL_FIT"
    assert "100% full screen" in reason2
    assert conf2 >= 0.85
    assert rect2 is None

    # Video 3: Native vertical 9:16 source (1080x1920)
    mode3, reason3, conf3, _ = auto_select_framing(
        sw=1080,
        sh=1920,
        content_profile="vlog",
    )
    assert mode3 == "FILL"
    assert "vertical source passed through" in reason3
    assert conf3 == 1.0


def test_auto_selector_podcast_duo_stack():
    """Catalog v3 §9 Problem A6: Multi-speaker podcast detection -> DUO_STACK."""
    # Two distinct faces detected across frames (e.g. host and guest)
    dets_podcast = [
        [(200.0, 300.0, 150.0, 150.0), (1400.0, 300.0, 150.0, 150.0)]
        for _ in range(10)
    ]
    mode, reason, conf, _ = auto_select_framing(
        sw=1920,
        sh=1080,
        detections_per_frame=dets_podcast,
        content_profile="podcast",
    )
    assert mode == "DUO_STACK"
    assert "two distinct speakers" in reason
    assert conf >= 0.80


def test_auto_selector_vlog_smart_track():
    """Catalog v3 §3: Single central talking head -> SMART_TRACK."""
    # Single large centered face (w=400, h=400 on 1920x1080 -> area 160,000 >> 6%)
    dets_vlog = [[(760.0, 200.0, 400.0, 400.0)] for _ in range(10)]
    mode, reason, conf, _ = auto_select_framing(
        sw=1920,
        sh=1080,
        detections_per_frame=dets_vlog,
        content_profile="vlog",
    )
    assert mode == "SMART_TRACK"
    assert "single central talking head" in reason
    assert conf >= 0.80


def test_auto_selector_user_preference_override():
    mode, reason, conf, _ = auto_select_framing(
        sw=1920,
        sh=1080,
        pref_mode="FULL_FIT",
    )
    assert mode == "FULL_FIT"
    assert reason == "user preset preference"
    assert conf == 1.0


def test_smooth_framing_modes_hysteresis():
    """Catalog v3 §9 Problem A13: Eliminating rapid framing flicker.

    A 0.33s glitch (10 frames at 30 fps) between long FULL_FIT segments must be merged.
    """
    fps = 30.0
    # 3.3s of FULL_FIT, then 0.33s of FACECAM_STACK (flicker/glitch), then 3.3s of FULL_FIT
    raw_modes = ["FULL_FIT"] * 100 + ["FACECAM_STACK"] * 10 + ["FULL_FIT"] * 100
    smoothed = smooth_framing_modes(raw_modes, fps=fps, min_duration_s=2.5)

    # The 10 glitch frames must be absorbed into FULL_FIT
    assert len(smoothed) == len(raw_modes)
    assert all(m == "FULL_FIT" for m in smoothed)
