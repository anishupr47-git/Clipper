import io
import pytest
from PIL import Image

from autoclipper.banner_overlay import (
    BANNER_STYLES,
    OverlayFont,
    OverlaySpec,
    OverlayTiming,
    build_banner_ffmpeg_filter,
    is_devanagari_text,
    render_banner_overlay_png,
    resolve_overlay_timing,
)


def test_render_banner_overlay_png():
    spec = OverlaySpec(
        id="b1",
        text="HE REALLY DID IT",
        rect=[0.1, 0.1, 0.8, 0.08],
        style="viral_pill",
    )
    png_bytes, place_rect = render_banner_overlay_png(spec, canvas_w=1080, canvas_h=1920)
    assert len(png_bytes) > 0
    img = Image.open(io.BytesIO(png_bytes))
    assert img.mode == "RGBA"
    assert place_rect[2] > 0 and place_rect[3] > 0
    # Coordinates and dimensions are even
    assert place_rect[0] % 2 == 0
    assert place_rect[1] % 2 == 0
    assert place_rect[2] % 2 == 0
    assert place_rect[3] % 2 == 0


def test_devanagari_detection():
    assert is_devanagari_text("नमस्ते विश्व") is True
    assert is_devanagari_text("यो भिडियो हेर्नुहोस्") is True
    assert is_devanagari_text("Hello World 123") is False


def test_timing_resolution():
    clip_dur = 30.0

    t_first = OverlayTiming(mode="first", seconds=5.0)
    assert resolve_overlay_timing(t_first, clip_dur) == (0.0, 5.0)

    t_last = OverlayTiming(mode="last", seconds=5.0)
    assert resolve_overlay_timing(t_last, clip_dur) == (25.0, 30.0)

    t_full = OverlayTiming(mode="full")
    assert resolve_overlay_timing(t_full, clip_dur) == (0.0, 30.0)

    t_custom = OverlayTiming(mode="custom", start_s=10.0, end_s=20.0)
    assert resolve_overlay_timing(t_custom, clip_dur) == (10.0, 20.0)


def test_build_banner_ffmpeg_filter():
    spec = OverlaySpec(
        id="b1",
        rect=[0.1, 0.2, 0.8, 0.08],
        timing=OverlayTiming(mode="first", seconds=4.0),
        fade=0.3,
    )
    filter_str, (px, py, _, _) = build_banner_ffmpeg_filter(
        spec,
        banner_input_idx=1,
        clip_duration=30.0,
        canvas_w=1080,
        canvas_h=1920,
    )
    assert "format=rgba" in filter_str
    assert "fade=t=in:st=0.00:d=0.30:alpha=1" in filter_str
    assert "fade=t=out:st=3.70:d=0.30:alpha=1" in filter_str
    assert "between(t\\,0.00\\,4.00)" in filter_str


def test_all_banner_presets_render():
    for style_name in BANNER_STYLES:
        spec = OverlaySpec(
            text="TEST STYLE PRESET",
            style=style_name,
        )
        png_bytes, _ = render_banner_overlay_png(spec, canvas_w=1080, canvas_h=1920)
        assert len(png_bytes) > 0
