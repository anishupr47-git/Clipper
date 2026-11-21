"""Unit tests for rule-based subtle auto punch-in / zoom engine (Task 3.7)."""

from autoclipper.models import Word
from autoclipper.render import _build_filter_complex
from autoclipper.zoom import (
    ZoomCue,
    build_zoom_crop_filter,
    build_zoom_scale_expression,
    detect_zoom_cues,
)


def test_detect_zoom_cues_off():
    words = [Word(w="Hello", s=1.0, e=1.5), Word(w="world!", s=2.0, e=2.5)]
    assert detect_zoom_cues(words, clip_duration=30.0, intensity="off") == []
    assert detect_zoom_cues(words, clip_duration=30.0, intensity="unknown") == []


def test_detect_zoom_cues_punctuation_and_caps():
    words = [
        Word(w="This", s=3.0, e=3.4),
        Word(w="is", s=3.5, e=3.7),
        Word(w="AMAZING!", s=3.8, e=4.5),
        Word(w="And", s=12.0, e=12.3),
        Word(w="unbelievable?", s=12.4, e=13.0),
        Word(w="Next", s=13.1, e=13.5),
    ]

    cues = detect_zoom_cues(words, clip_duration=30.0, intensity="med")
    assert len(cues) >= 1
    assert cues[0].scale == 1.10
    # First cue is near 3.8s
    assert 3.5 <= cues[0].start <= 4.6


def test_detect_zoom_cues_determinism():
    words = [
        Word(w="Here", s=4.0, e=4.5),
        Word(w="is", s=4.6, e=4.8),
        Word(w="SHOCKING", s=4.9, e=5.5),
        Word(w="news", s=5.6, e=6.0),
    ]

    first_run = detect_zoom_cues(words, clip_duration=25.0, intensity="high")
    for _ in range(25):
        run_i = detect_zoom_cues(words, clip_duration=25.0, intensity="high")
        assert run_i == first_run


def test_detect_zoom_cues_frequency_cap():
    # Many consecutive exclamation words
    words = [Word(w=f"WORD{i}!", s=float(i * 2), e=float(i * 2 + 1)) for i in range(15)]

    cues = detect_zoom_cues(words, clip_duration=35.0, intensity="low", min_gap_s=6.0, max_zooms=3)
    assert len(cues) <= 3
    # Check minimum spacing
    for i in range(len(cues) - 1):
        assert (cues[i + 1].start - (cues[i].start + cues[i].duration)) >= 6.0


def test_build_zoom_scale_expression():
    cues = [
        ZoomCue(start=5.0, duration=2.2, scale=1.10),
        ZoomCue(start=15.0, duration=2.2, scale=1.10),
    ]
    expr = build_zoom_scale_expression(cues)
    assert "between(t\\,5.00\\,7.20)" in expr
    assert "between(t\\,15.00\\,17.20)" in expr
    assert "1.100" in expr


def test_build_zoom_crop_filter():
    cues = [ZoomCue(start=4.0, duration=2.0, scale=1.12)]
    filt = build_zoom_crop_filter(cues, aspect_ratio="9:16", crop_center_x=0.45)
    assert filt.startswith("crop=w='")
    assert ":h='" in filt
    assert ":x='" in filt
    assert ":y='" in filt
    assert "between(t\\,4.00\\,6.00)" in filt


def test_render_filter_complex_with_zoom():
    extra_inputs, fc = _build_filter_complex(
        aspect_ratio="9:16",
        target_w=1080,
        target_h=1920,
        has_stacked_cta=False,
        cta_video_path=None,
        banner_rgba=None,
        banner_visibility="none",
        cta_rgba=None,
        cta_visibility="none",
        clip_duration=30.0,
        ass_path=None,
        zoom_intensity="med",
    )

    assert "crop=w='" in fc
    assert "scale=1080:1920:flags=lanczos" in fc
