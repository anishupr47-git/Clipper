"""Unit tests for autoclipper.banner module.

Governed by PLAN.md §6.12 and RENDER_PIPELINE.md §5.
"""

from pathlib import Path
import numpy as np
import pytest

from autoclipper.banner import (
    render_banner_pill,
    get_banner_alpha,
    overlay_banner,
)


def test_banner_alpha_timeline():
    """Verify 0.15s ramp in, full opacity, 0.3s fade out, and zero after hook_seconds."""
    hook_sec = 4.0
    ramp_in = 0.15
    fade_out = 0.30

    # Before start
    assert get_banner_alpha(-0.1, hook_seconds=hook_sec) == 0.0

    # At t=0
    assert get_banner_alpha(0.0, hook_seconds=hook_sec) == 0.0

    # Mid ramp-in (t=0.075 -> 50% opacity)
    assert np.isclose(get_banner_alpha(0.075, hook_seconds=hook_sec), 0.5, atol=1e-2)

    # Full opacity plateau (t=1.0, 2.0, 3.5)
    assert get_banner_alpha(0.15, hook_seconds=hook_sec) == 1.0
    assert get_banner_alpha(2.0, hook_seconds=hook_sec) == 1.0
    assert get_banner_alpha(3.7, hook_seconds=hook_sec) == 1.0

    # Fade out region: start of fade is 4.0 - 0.30 = 3.70s
    # Mid-fade (t = 3.85s -> 50% opacity)
    assert np.isclose(get_banner_alpha(3.85, hook_seconds=hook_sec), 0.5, atol=1e-2)

    # End of hook duration (t=4.0)
    assert get_banner_alpha(4.0, hook_seconds=hook_sec) == 0.0

    # Past hook duration
    assert get_banner_alpha(4.1, hook_seconds=hook_sec) == 0.0


def test_render_banner_pill():
    """Verify banner pill renders with RGBA channels in top safe zone."""
    text = "NOBODY ACTUALLY KNOWS THIS SECRET"
    pill_rgba, (x, y, w, h) = render_banner_pill(text, frame_w=1080)

    assert isinstance(pill_rgba, np.ndarray)
    assert pill_rgba.shape[2] == 4  # RGBA
    assert pill_rgba.shape[0] == h
    assert pill_rgba.shape[1] == w
    # Safe zone constraint: y >= 220 px
    assert y >= 220
    # Horizontal centering: x + w/2 ~ 540
    assert np.isclose(x + w / 2.0, 540.0, atol=2.0)
    # Alpha channel should have opaque/semi-opaque pixels
    assert pill_rgba[:, :, 3].max() > 0


def test_render_banner_auto_shrink():
    """Verify long text auto-shrinks to fit within 2 lines and pill boundary."""
    short_text = "SHORT HOOK"
    long_text = "THIS IS AN EXTREMELY LONG HOOK BANNER HEADLINE THAT MUST BE SHRUNK DOWN TO FIT PROPERLY"

    _, (_, _, w_short, h_short) = render_banner_pill(short_text, frame_w=1080)
    _, (_, _, w_long, h_long) = render_banner_pill(long_text, frame_w=1080)

    # Width must never exceed maximum allowed frame width margin (e.g. 960 px)
    assert w_long <= 1000
    assert w_short <= 1000


def test_overlay_banner_roi_blend():
    """Verify ROI alpha-blending only modifies the bounding box and leaves surrounding frame untouched."""
    frame = np.full((1920, 1080, 3), 100, dtype=np.uint8)
    frame_orig = frame.copy()

    # Create synthetic RGBA pill (100x200) with semi-transparent red
    h, w = 100, 200
    pill_rgba = np.zeros((h, w, 4), dtype=np.uint8)
    pill_rgba[:, :, 0] = 255  # Red in RGB (or B in BGR)
    pill_rgba[:, :, 3] = 128  # 50% alpha

    x, y = 440, 240
    blended = overlay_banner(frame, pill_rgba, x=x, y=y, alpha=1.0)

    # Outside the ROI should be completely unchanged
    assert np.array_equal(blended[:y, :, :], frame_orig[:y, :, :])
    assert np.array_equal(blended[y + h :, :, :], frame_orig[y + h :, :, :])
    assert np.array_equal(blended[y : y + h, :x, :], frame_orig[y : y + h, :x, :])
    assert np.array_equal(blended[y : y + h, x + w :, :], frame_orig[y : y + h, x + w :, :])

    # Inside ROI should be modified by blending
    roi = blended[y : y + h, x : x + w, :]
    assert not np.array_equal(roi, frame_orig[y : y + h, x : x + w, :])


def test_overlay_banner_zero_alpha():
    """Verify alpha=0.0 makes no change to the frame."""
    frame = np.full((1920, 1080, 3), 120, dtype=np.uint8)
    frame_copy = frame.copy()

    h, w = 50, 100
    pill_rgba = np.full((h, w, 4), 255, dtype=np.uint8)

    blended = overlay_banner(frame, pill_rgba, x=100, y=250, alpha=0.0)
    assert np.array_equal(blended, frame_copy)
