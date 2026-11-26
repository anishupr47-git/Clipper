"""Baseline behavioral tests for framing, hysteresis, crops, and PV1 biometric consent."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from autoclipper import db as db_mod
from autoclipper.framing_engine import (
    StreamerFramingConfig,
    StreamerLayout,
    apply_mode_hysteresis,
    auto_select_framing,
    build_fill_filtergraph,
    build_full_fit_filtergraph,
    build_graph,
    build_static_filtergraph,
    build_streamer_filtergraph,
    detect_streamer_facecam_roi,
    get_framing_metadata,
    manual_crop_panel,
    require_biometric_consent,
    smooth_cx,
    smooth_framing_modes,
)


def test_framing_mode_hysteresis_merges_short_runs() -> None:
    """Short framing mode flickers (< min_duration_s) are merged into neighboring modes."""
    # At 10 fps with min_duration_s=2.0 -> min_frames=20
    modes = ["TRACK"] * 30 + ["BLUR"] * 5 + ["TRACK"] * 30
    smoothed = smooth_framing_modes(modes, fps=10.0, min_duration_s=2.5)
    assert all(m == "TRACK" for m in smoothed)

    smoothed_track = apply_mode_hysteresis(modes, fps=10.0, min_duration_s=2.0)
    assert all(m == "TRACK" for m in smoothed_track)


def test_static_and_streamer_filtergraphs_and_crops() -> None:
    """Static FULL_FIT, FILL, and Streamer DUAL_STACK/PIP/FULL_FIT filtergraphs are valid."""
    fg_full = build_full_fit_filtergraph(1920, 1080, 1080, 1920)
    assert "boxblur=" in fg_full
    assert "eq=brightness=-0.06" in fg_full
    assert "[out]" in fg_full

    fg_fill = build_fill_filtergraph(1920, 1080, 1080, 1920)
    assert "crop=1080:1920:" in fg_fill

    fg_dispatch = build_static_filtergraph("unknown_mode", 1920, 1080, 1080, 1920)
    assert "boxblur=" in fg_dispatch

    meta = get_framing_metadata("FULL_FIT", 1920, 1080, 1080, 1920)
    assert meta["mode"] == "FULL_FIT"
    assert meta["backdrop"] == "quarter_res_blur"

    roi = detect_streamer_facecam_roi([{"cx": 0.1, "cy": 0.1}], 1920, 1080)
    assert len(roi) == 4
    fg_dual = build_streamer_filtergraph(
        StreamerFramingConfig(layout=StreamerLayout.DUAL_STACK, facecam_roi=roi),
        1920,
        1080,
        1080,
        1920,
    )
    assert "vstack=inputs=2[v]" in fg_dual

    fg_pip = build_streamer_filtergraph(
        StreamerFramingConfig(layout=StreamerLayout.PIP, facecam_roi=roi),
        1920,
        1080,
        1080,
        1920,
    )
    assert "overlay=36:64[v]" in fg_pip


def test_panel_model_uniform_scale_and_manual_crop() -> None:
    """Panel model preserves uniform aspect scaling and produces valid filtergraphs."""
    panel = manual_crop_panel(1920, 1080, (0.1, 0.1, 0.5, 0.8), fill_canvas=False)
    graph, info = build_graph(1920, 1080, 1080, 1920, [panel], backdrop="blur")
    assert "[final]" in graph
    assert len(info) == 1


def test_auto_select_framing_modes() -> None:
    """Auto-selector handles vertical pass-through, podcast duo, and gaming fallback."""
    mode, _, conf, _ = auto_select_framing(1080, 1920)
    assert mode == "FILL"
    assert conf == 1.0

    dets = [[(100.0, 100.0, 200.0, 200.0), (900.0, 100.0, 200.0, 200.0)]] * 5
    mode_duo, _, _, _ = auto_select_framing(1920, 1080, detections_per_frame=dets, content_profile="podcast")
    assert mode_duo == "DUO_STACK"

    mode_game, _, _, _ = auto_select_framing(1920, 1080, content_profile="gaming")
    assert mode_game == "FULL_FIT"


def test_smooth_cx_respects_scene_cuts_and_bounds() -> None:
    """smooth_cx clamps within [0, frame_w - crop_w] and splits at scene cuts."""
    samples = np.array([100.0, 110.0, np.nan, 120.0, 900.0, 910.0, 920.0])
    out = smooth_cx(samples, crop_w=608.0, frame_w=1920.0, scene_cuts=[4])
    assert len(out) == len(samples)
    assert np.all(out >= 0.0)
    assert np.all(out <= 1920.0 - 608.0)


def test_pv1_biometric_consent_fail_closed(tmp_path: Path) -> None:
    """PV1: Face/speaker tracking fails closed when biometric consent is not granted."""
    db_file = tmp_path / "consent.db"
    conn = db_mod.get_connection(db_file)
    conn.close()

    with pytest.raises(PermissionError, match="consent"):
        require_biometric_consent(db_file)

    conn = db_mod.get_connection(db_file)
    try:
        db_mod.set_biometric_consent(conn, granted=True, consent_type="biometric")
    finally:
        conn.close()

    # Should not raise once consent is granted
    require_biometric_consent(db_file)
