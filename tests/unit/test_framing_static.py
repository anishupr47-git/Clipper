"""Unit tests for static filtergraph builder (FULL_FIT, FILL) and golden-frame tests.

Governed by AutoClipper Framing, Fidelity and Problem Catalog (v3) §3, §9 (Problem A1),
and §10 (Step 3).
"""

import subprocess
from pathlib import Path

import cv2
import numpy as np

from autoclipper.framing_engine import (
    build_fill_filtergraph,
    build_full_fit_filtergraph,
    build_static_filtergraph,
    get_framing_metadata,
)
from autoclipper.geometry import cover_zoom, scene_panel_rect


def test_full_fit_filtergraph_structure():
    graph = build_full_fit_filtergraph(1920, 1080, cw=1080, ch=1920, zoom=1.0, pan_x=0.5, pan_y=0.45)
    # Check quarter resolution background scaling (1080/4 = 270, 1920/4 = 480)
    assert "scale=270:480:force_original_aspect_ratio=increase" in graph
    assert "crop=270:480" in graph
    assert "boxblur=8:2" in graph
    assert "scale=1080:1920:flags=bilinear" in graph
    assert "eq=brightness=-0.06" in graph
    # Check foreground scaling and uncropped positioning
    assert "scale=1080:608:flags=lanczos" in graph
    assert "overlay=0:590:format=auto,format=yuv420p" in graph


def test_fill_filtergraph_structure():
    graph = build_fill_filtergraph(1920, 1080, cw=1080, ch=1920)
    # For 16:9 to 9:16, cover_zoom is 3.16049
    req_zoom = cover_zoom(1920, 1080, 1080, 1920)
    assert req_zoom > 3.0
    assert "scale=" in graph
    assert "crop=1080:1920:" in graph
    assert "format=yuv420p" in graph


def test_static_filtergraph_dispatcher():
    fit_graph = build_static_filtergraph("FULL_FIT", 1920, 1080)
    assert "split=2[bgsrc][fgsrc]" in fit_graph
    assert "boxblur" in fit_graph

    fill_graph = build_static_filtergraph("FILL", 1920, 1080)
    assert "crop=1080:1920" in fill_graph

    # Unknown mode defaults safely to FULL_FIT
    fallback_graph = build_static_filtergraph("UNKNOWN_MODE", 1920, 1080)
    assert "boxblur" in fallback_graph


def test_get_framing_metadata():
    meta = get_framing_metadata("FULL_FIT", 1920, 1080, cw=1080, ch=1920)
    assert meta["mode"] == "FULL_FIT"
    assert meta["canvas"] == [1080, 1920]
    assert meta["source"] == [1920, 1080]
    assert meta["fg_rect"] == [0, 590, 1080, 608]
    assert meta["scene_panel"] == [0, 590, 1080, 608]
    assert meta["backdrop"] == "quarter_res_blur"


def test_golden_frame_edge_preservation(tmp_path: Path):
    """Catalog v3 §9 Problem A1 & Rule 5: Golden-frame test.

    A synthetic 1920x1080 frame with Red left bar and Blue right bar must have
    both bars fully preserved within the scene panel in FULL_FIT, whereas a center
    crop loses both edges completely.
    """
    # 1. Create synthetic frame: Left 40px RED, Right 40px BLUE, Center GREEN
    w, h = 1920, 1080
    frame = np.zeros((h, w, 3), dtype=np.uint8)
    # OpenCV uses BGR ordering
    frame[:, :, 1] = 200                # Green backdrop
    frame[:, 0:40] = (0, 0, 255)         # Pure RED left bar (BGR)
    frame[:, (w - 40):w] = (255, 0, 0)   # Pure BLUE right bar (BGR)

    src_img = tmp_path / "synthetic_src.png"
    cv2.imwrite(str(src_img), frame)
    assert src_img.is_file()

    # 2. Render with FULL_FIT filtergraph
    cw, ch = 1080, 1920
    filtergraph = build_full_fit_filtergraph(w, h, cw=cw, ch=ch, zoom=1.0, pan_x=0.5, pan_y=0.45)
    out_img = tmp_path / "full_fit_out.png"

    cmd = [
        "ffmpeg",
        "-y",
        "-f", "image2",
        "-i", str(src_img),
        "-filter_complex", filtergraph,
        "-map", "[out]",
        "-frames:v", "1",
        str(out_img),
    ]
    res = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert res.returncode == 0, f"FFmpeg failed: {res.stderr}"
    assert out_img.is_file()

    # 3. Read rendered image and assert exact dimensions
    rendered = cv2.imread(str(out_img))
    assert rendered.shape == (ch, cw, 3), f"Expected {(ch, cw, 3)}, got {rendered.shape}"

    # 4. Verify scene panel bounds: y in [590, 1198]
    scene_x, scene_y, scene_w, scene_h = scene_panel_rect(cw, ch, layout="FULL_FIT", pan_y=0.45)
    assert (scene_x, scene_y, scene_w, scene_h) == (0, 590, 1080, 608)

    sample_y = scene_y + scene_h // 2  # Mid-height of the scene panel (~894)

    # Left edge sample (x=6): must be RED (high R, low B)
    left_pixel = rendered[sample_y, 6]  # BGR
    assert left_pixel[2] > 180, f"Expected red > 180 on left edge, got BGR {left_pixel}"
    assert left_pixel[0] < 80, f"Expected low blue on left edge, got BGR {left_pixel}"

    # Right edge sample (x=1073): must be BLUE (high B, low R)
    right_pixel = rendered[sample_y, cw - 7]  # BGR
    assert right_pixel[0] > 180, f"Expected blue > 180 on right edge, got BGR {right_pixel}"
    assert right_pixel[2] < 80, f"Expected low red on right edge, got BGR {right_pixel}"

    # 5. Contrast test: confirm that center crop fails to preserve both bars
    # In standard center-crop 9:16 from 16:9, crop width is 1080 * 1080 / 1920 = 607.5px out of 1920.
    # The center crop window is x from ~656 to ~1264.
    # Pixels x < 40 and x > 1880 are completely omitted!
    crop_w = int(h * (9 / 16))
    crop_x = (w - crop_w) // 2
    cropped_frame = frame[:, crop_x:(crop_x + crop_w)]
    # Check that in cropped_frame, NO pixels are pure red or pure blue
    has_red = np.any((cropped_frame[:, :, 2] > 240) & (cropped_frame[:, :, 0] < 50))
    has_blue = np.any((cropped_frame[:, :, 0] > 240) & (cropped_frame[:, :, 2] < 50))
    assert not has_red, "Center crop should NOT contain left red bar"
    assert not has_blue, "Center crop should NOT contain right blue bar"
