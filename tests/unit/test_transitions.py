"""Unit tests for the limited transitions engine.

Governed by V3_PLAN.md Phase 9, Task 9.3.
"""

import pytest

from autoclipper.transitions import (
    TransitionType,
    build_transition_audio_filtergraph,
    build_transition_video_filtergraph,
    get_preset_transitions,
    parse_transition_type,
)


def test_parse_transition_type_valid():
    """Verify all 4 supported transition types parse accurately."""
    assert parse_transition_type("cut") == TransitionType.CUT
    assert parse_transition_type("crossfade") == TransitionType.CROSSFADE
    assert parse_transition_type("quick_zoom") == TransitionType.QUICK_ZOOM
    assert parse_transition_type("swipe") == TransitionType.SWIPE


def test_parse_transition_type_invalid_raises():
    """Verify unsupported transitions are rejected with clear message."""
    with pytest.raises(ValueError) as exc:
        parse_transition_type("star_wipe")
    assert "Unsupported transition 'star_wipe'" in str(exc.value)


def test_build_transition_video_cut():
    """Verify CUT produces instant concatenation filter."""
    fg = build_transition_video_filtergraph(
        v1_label="v1",
        v2_label="v2",
        out_label="out_v",
        transition=TransitionType.CUT,
        offset_s=10.0,
    )
    assert fg == "[v1][v2]concat=n=2:v=1:a=0[out_v]"


def test_build_transition_video_xfade():
    """Verify CROSSFADE, QUICK_ZOOM, and SWIPE generate corresponding xfade filters."""
    # Crossfade
    fg_fade = build_transition_video_filtergraph(
        v1_label="v1",
        v2_label="v2",
        out_label="out_v",
        transition=TransitionType.CROSSFADE,
        offset_s=15.0,
        duration_s=0.5,
    )
    assert "xfade=transition=fade:duration=0.50:offset=15.00[out_v]" in fg_fade

    # Quick zoom
    fg_zoom = build_transition_video_filtergraph(
        v1_label="v1",
        v2_label="v2",
        out_label="out_v",
        transition=TransitionType.QUICK_ZOOM,
        offset_s=3.0,
        duration_s=0.3,
    )
    assert "xfade=transition=zoomin:duration=0.30:offset=3.00[out_v]" in fg_zoom

    # Swipe
    fg_swipe = build_transition_video_filtergraph(
        v1_label="v1",
        v2_label="v2",
        out_label="out_v",
        transition=TransitionType.SWIPE,
        offset_s=8.0,
        duration_s=0.4,
    )
    assert "xfade=transition=slideleft:duration=0.40:offset=8.00[out_v]" in fg_swipe


def test_build_transition_audio_acrossfade():
    """Verify audio acrossfade filter string generation."""
    fg_audio = build_transition_audio_filtergraph(
        a1_label="a1",
        a2_label="a2",
        out_label="out_a",
        duration_s=0.4,
    )
    assert fg_audio == "[a1][a2]acrossfade=d=0.40:c1=tri:c2=tri[out_a]"


def test_get_preset_transitions():
    """Verify style presets pick appropriately from the fixed transition list."""
    viral_cfg = get_preset_transitions("viral")
    assert viral_cfg.hook_transition == TransitionType.QUICK_ZOOM
    assert viral_cfg.outro_transition == TransitionType.SWIPE

    cinematic_cfg = get_preset_transitions("cinematic")
    assert cinematic_cfg.hook_transition == TransitionType.CROSSFADE
    assert cinematic_cfg.outro_transition == TransitionType.CROSSFADE

    default_cfg = get_preset_transitions("minimal")
    assert default_cfg.hook_transition == TransitionType.CUT
    assert default_cfg.outro_transition == TransitionType.CROSSFADE
