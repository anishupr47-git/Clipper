"""Unit tests for Facecam Locator Ladder (Catalog v3 §4, §9 Problems A2-A4, §10 Step 8).

Verifies streamer facecam detection across corners, avatar/VTuber detection,
false-positive rejection (game characters, moving crowds), and profile memory.
"""

from pathlib import Path
import json
import numpy as np
import pytest

from autoclipper.facecam import (
    FacecamRect,
    detect_corner_quadrant,
    get_corner_preset_rect,
    load_channel_profile,
    locate_facecam,
    save_channel_profile,
)


def test_detect_corner_quadrant():
    w, h = 1920, 1080
    assert detect_corner_quadrant(150, 120, w, h) == "TL"
    assert detect_corner_quadrant(1750, 120, w, h) == "TR"
    assert detect_corner_quadrant(150, 950, w, h) == "BL"
    assert detect_corner_quadrant(1750, 950, w, h) == "BR"
    assert detect_corner_quadrant(960, 540, w, h) == "CUSTOM"


def test_get_corner_preset_rect():
    w, h = 1920, 1080
    tl = get_corner_preset_rect("TL", w, h)
    assert tl[0] < 100 and tl[1] < 100
    assert tl[2] > 400 and tl[3] > 300

    br = get_corner_preset_rect("BR", w, h)
    assert br[0] > 1300 and br[1] > 600


def test_channel_profile_persistence(tmp_path: Path):
    prof_file = tmp_path / "profiles.json"
    save_channel_profile("kaicenat", (40, 760, 480, 270), corner="BL", profile_path=prof_file)

    loaded = load_channel_profile("kaicenat", profile_path=prof_file)
    assert loaded is not None
    assert loaded["facecam_rect"] == [40, 760, 480, 270]
    assert loaded["corner"] == "BL"


def test_locator_ladder_user_override():
    # User override must win regardless of other inputs
    override = (50, 60, 400, 250)
    rect = locate_facecam(user_override=override, sw=1920, sh=1080)
    assert rect is not None
    assert rect.method == "override"
    assert rect.confidence == 1.0
    assert rect.as_tuple() == override


def test_locator_ladder_saved_profile(tmp_path: Path):
    prof_file = tmp_path / "profiles.json"
    save_channel_profile("streamer_x", (1400, 50, 460, 280), corner="TR", profile_path=prof_file)

    rect = locate_facecam(channel_id="streamer_x", profile_path=prof_file)
    assert rect is not None
    assert rect.method == "profile"
    assert rect.confidence == 0.95
    assert rect.corner == "TR"
    assert rect.as_tuple() == (1400, 50, 460, 280)


def test_locator_ladder_yunet_corner_face():
    # Stationary facecam in top-left across 10 sampled frames
    # Face size: 100x100 (area 10,000 / 2,073,600 = ~0.48% of frame)
    w, h = 1920, 1080
    detections = []
    for _ in range(10):
        # Slightly jittered face in top-left
        jitter = np.random.uniform(-5.0, 5.0)
        detections.append([(60.0 + jitter, 50.0 + jitter, 100.0, 100.0)])

    rect = locate_facecam(detections_per_frame=detections, sw=w, sh=h)
    assert rect is not None
    assert rect.method == "yunet_corner"
    assert rect.corner == "TL"
    assert rect.confidence >= 0.85
    # Encompasses expanded camera box
    assert rect.w >= 200 and rect.h >= 200


def test_locator_ladder_rejects_central_game_character():
    """Catalog v3 §9 Problem A4: False positive rejection.

    A main game character moving in the center of the frame must be rejected.
    """
    w, h = 1920, 1080
    detections = []
    for i in range(10):
        # Face right in the center (x=900 to 1020, y=500)
        detections.append([(900.0 + i * 10, 500.0, 120.0, 120.0)])

    rect = locate_facecam(detections_per_frame=detections, sw=w, sh=h)
    # Must NOT return a facecam rect; defaults to None (FULL_FIT)
    assert rect is None


def test_locator_ladder_rejects_moving_crowd_in_corner():
    """Catalog v3 §9 Problem A4: Moving face stability test.

    A moving person passing through a corner (std > 1.5% of frame width) must be rejected.
    """
    w, h = 1920, 1080
    detections = []
    for i in range(10):
        # Face starts at x=50 and runs to x=350 (movement 300px >> 1.5% of 1920 = 28.8px)
        detections.append([(50.0 + i * 30.0, 800.0, 90.0, 90.0)])

    rect = locate_facecam(detections_per_frame=detections, sw=w, sh=h)
    assert rect is None


def test_locator_ladder_vtuber_motion_rect():
    """Catalog v3 §9 Problem A3: VTuber / avatar detection without face detection.

    Detects stationary animated avatar in bottom-right corner.
    """
    w, h = 640, 360
    frames = []
    for i in range(5):
        frame = np.full((h, w, 3), 40, dtype=np.uint8)  # Static backdrop
        # Animate pixels inside bottom-right corner (x: 430..620, y: 220..340)
        noise = np.random.randint(0, 200, (120, 190, 3), dtype=np.uint8)
        frame[220:340, 430:620] = noise
        frames.append(frame)

    rect = locate_facecam(sampled_frames=frames, sw=w, sh=h)
    assert rect is not None
    assert rect.method == "motion_rect"
    assert rect.corner == "BR"
    assert rect.confidence >= 0.70


def test_locator_ladder_empty_stream_fallback():
    # Stream without webcam returns None, signaling the pipeline to use FULL_FIT
    rect = locate_facecam(sampled_frames=None, detections_per_frame=[], sw=1920, sh=1080)
    assert rect is None
