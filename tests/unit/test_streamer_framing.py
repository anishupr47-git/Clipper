"""Unit tests for Streamer Dual-Cam & Full-Canvas Framing Engine (Task 5.5)."""

from autoclipper.streamer_framing import (
    StreamerFramingConfig,
    StreamerLayout,
    build_streamer_filtergraph,
    detect_streamer_facecam_roi,
)


def test_streamer_facecam_detection():
    # 1. No faces detected -> returns top-left corner default
    default_roi = detect_streamer_facecam_roi([], 1920, 1080)
    assert default_roi == (0.0, 0.0, 0.35, 0.45)

    # 2. Face in top-right corner
    faces = [
        {"cx": 0.88, "cy": 0.15},  # Corner streamer facecam
        {"cx": 0.50, "cy": 0.50},  # Center game character
    ]
    corner_roi = detect_streamer_facecam_roi(faces, 1920, 1080)
    # Streamer webcam should be anchored around top-right
    assert corner_roi[0] > 0.5  # x is on the right side
    assert corner_roi[1] < 0.2  # y is near the top


def test_dual_stack_filtergraph():
    config = StreamerFramingConfig(
        layout=StreamerLayout.DUAL_STACK,
        split_ratio=0.35,
        zoom=1.2,
        pan_x=0.5,
        pan_y=0.5,
        facecam_roi=(0.0, 0.0, 0.35, 0.45),
    )
    fg = build_streamer_filtergraph(config, in_w=1920, in_h=1080, out_w=1080, out_h=1920)

    assert "vstack=inputs=2[v]" in fg
    assert "crop=" in fg
    assert "scale=1080:" in fg
    assert "[cam_out][game_out]vstack" in fg


def test_full_fit_filtergraph():
    config = StreamerFramingConfig(layout=StreamerLayout.FULL_FIT)
    fg = build_streamer_filtergraph(config, in_w=1920, in_h=1080, out_w=1080, out_h=1920)

    # Screen record mode preserves 100% of video with ambient blurred backdrop
    assert "boxblur=20:5" in fg
    assert "scale=1080:-2" in fg
    assert "overlay=(W-w)/2:(H-h)/2[v]" in fg


def test_pip_filtergraph():
    config = StreamerFramingConfig(layout=StreamerLayout.PIP)
    fg = build_streamer_filtergraph(config, in_w=1920, in_h=1080, out_w=1080, out_h=1920)

    assert "[main][pip]overlay=" in fg
    assert "scale=1080:1920" in fg


def test_clamping_and_bounds():
    # Extreme values should be clamped safely without error
    config = StreamerFramingConfig(
        layout=StreamerLayout.DUAL_STACK,
        split_ratio=0.99,  # clamped to <= 0.60
        zoom=10.0,         # clamped to <= 2.5
        pan_x=-5.0,        # clamped to >= 0.0
    )
    fg = build_streamer_filtergraph(config, in_w=1920, in_h=1080, out_w=1080, out_h=1920)
    assert "vstack=inputs=2[v]" in fg
