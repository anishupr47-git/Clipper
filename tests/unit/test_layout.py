"""Unit tests for Layout Solver and FACECAM_STACK Engine.

Governed by AutoClipper Framing, Fidelity and Problem Catalog (v3) §3 & §10 (Step 9).
Verifies layout invariants, non-overlapping panels, low-res facecam degradation,
and real FFmpeg filtergraph execution.
"""

from pathlib import Path
import subprocess
import cv2
import numpy as np
import pytest

from autoclipper.fidelity import check_rect_intersection
from autoclipper.layout import (
    LayoutPlan,
    build_facecam_stack_filtergraph,
    solve_layout,
)


def test_facecam_stack_geometry_invariants():
    plan = solve_layout("FACECAM_STACK", sw=1920, sh=1080, cw=1080, ch=1920)

    # 1. Panel dimensions and positions
    assert plan.facecam_panel == (0, 0, 1080, 672)
    assert plan.scene_panel == (0, 672, 1080, 608)
    assert plan.caption_zone == (0, 1280, 1080, 160)
    assert plan.banner_zone == (0, 230, 1080, 90)

    # 2. Check height sum
    # 672 + 608 = 1280. 1280 + 160 = 1440. 1440 <= 1920 (480px platform reserve)
    assert plan.facecam_panel[3] + plan.scene_panel[3] == 1280
    assert plan.scene_panel[1] == 672
    assert plan.caption_zone[1] == 1280
    assert plan.facecam_panel[3] + plan.scene_panel[3] + plan.caption_zone[3] <= 1920

    # 3. All dimensions even
    for rect in [plan.facecam_panel, plan.scene_panel, plan.caption_zone, plan.banner_zone]:
        assert rect[0] % 2 == 0
        assert rect[1] % 2 == 0
        assert rect[2] % 2 == 0
        assert rect[3] % 2 == 0


def test_facecam_stack_overlay_safety():
    plan = solve_layout("FACECAM_STACK", sw=1920, sh=1080, cw=1080, ch=1920)

    # Assert ZERO intersection between scene panel and other zones
    assert not check_rect_intersection(plan.scene_panel, plan.facecam_panel)
    assert not check_rect_intersection(plan.scene_panel, plan.caption_zone)
    assert not check_rect_intersection(plan.scene_panel, plan.banner_zone)


def test_facecam_low_resolution_contain_degradation():
    # Small facecam box: 180x120 (1080 / 180 = 6.0x upscale >> 2.5x limit)
    raw_cam = (40, 50, 180, 120)
    plan = solve_layout("FACECAM_STACK", sw=1920, sh=1080, facecam_rect=raw_cam, max_upscale=2.5)

    assert plan.is_low_res_facecam is True
    assert plan.facecam_contain_mode is True
    assert plan.warning == "facecam is low resolution"

    # Filtergraph must use contain-mode with unsharp mask
    graph = build_facecam_stack_filtergraph(plan, sw=1920, sh=1080)
    assert "unsharp=5:5:0.6" in graph
    assert "scale=-2:672" in graph


def test_facecam_standard_filtergraph_structure():
    # Good resolution facecam: 500x300 (1080 / 500 = 2.16x <= 2.5x limit)
    raw_cam = (40, 50, 500, 300)
    plan = solve_layout("FACECAM_STACK", sw=1920, sh=1080, facecam_rect=raw_cam)

    assert plan.is_low_res_facecam is False
    assert plan.facecam_contain_mode is False
    assert plan.warning is None

    graph = build_facecam_stack_filtergraph(plan, sw=1920, sh=1080)
    assert "split=3[bgsrc][camsrc][scenesrc]" in graph
    assert "scale=1080:672:flags=lanczos[cam]" in graph
    assert "scale=1080:608:flags=lanczos[scene]" in graph
    assert "overlay=0:672" in graph
    assert "format=yuv420p[out]" in graph


def test_ffmpeg_render_facecam_stack(tmp_path: Path):
    """Catalog v3 §3 & §10: Real FFmpeg execution of FACECAM_STACK."""
    src = tmp_path / "stream_cam.mp4"
    # Create 1.0s synthetic video
    gen_cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc=duration=1:size=1920x1080:rate=30",
        "-c:v", "libx264",
        str(src),
    ]
    res_gen = subprocess.run(gen_cmd, capture_output=True, text=True)
    assert res_gen.returncode == 0

    plan = solve_layout("FACECAM_STACK", sw=1920, sh=1080, cw=1080, ch=1920)
    graph = build_facecam_stack_filtergraph(plan, sw=1920, sh=1080)
    out = tmp_path / "out_facecam_stack.mp4"

    cmd = [
        "ffmpeg", "-y",
        "-i", str(src),
        "-filter_complex", graph,
        "-map", "[out]",
        "-c:v", "libx264", "-preset", "ultrafast",
        str(out),
    ]
    res_render = subprocess.run(cmd, capture_output=True, text=True)
    assert res_render.returncode == 0, f"FFmpeg failed: {res_render.stderr}"
    assert out.is_file()

    # Check rendered dimensions with OpenCV
    cap = cv2.VideoCapture(str(out))
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()

    assert (w, h) == (1080, 1920), f"Expected 1080x1920, got {w}x{h}"
