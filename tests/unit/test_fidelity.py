"""Unit tests for Fidelity Verification Engine (F1-F8).

Governed by AutoClipper Framing, Fidelity and Problem Catalog (v3) §1, §8, and §10 (Step 5).
Guarantees that known-bad renders (e.g. center-crop) are strictly rejected.
"""

from pathlib import Path
import json
import subprocess
import cv2
import numpy as np
import pytest

from autoclipper.fidelity import (
    check_av_sync,
    check_overlay_rule,
    check_rect_intersection,
    check_temporal_accuracy,
    create_provenance,
    measure_spatial_ssim,
    verify_fidelity,
)
from autoclipper.framing import build_full_fit_filtergraph
from autoclipper.geometry import caption_zone_rect, hook_banner_zone_rect, scene_panel_rect


def test_overlay_rule_invariants():
    # FULL_FIT layout:
    # Scene: (0, 590, 1080, 608) -> spans y from 590 to 1198
    # Banner: (0, 220, 1080, 100) -> spans y from 220 to 320
    # Captions: (0, 1198, 1080, 242) -> spans y from 1198 to 1440
    scene = scene_panel_rect(1080, 1920, layout="FULL_FIT", pan_y=0.45)
    banner = hook_banner_zone_rect(1080, 1920, layout="FULL_FIT")
    captions = caption_zone_rect(1080, 1920, layout="FULL_FIT")

    assert not check_rect_intersection(scene, banner)
    assert not check_rect_intersection(scene, captions)
    assert check_overlay_rule(scene, [banner, captions])

    # Violating overlay that intrudes into the scene panel
    bad_overlay = (0, 700, 1080, 100)
    assert check_rect_intersection(scene, bad_overlay)
    assert not check_overlay_rule(scene, [bad_overlay])


def test_create_provenance(tmp_path: Path):
    clip = tmp_path / "test_clip.mp4"
    clip.write_bytes(b"dummy clip content")
    src = tmp_path / "src_video.mp4"
    src.write_bytes(b"dummy src content")

    framing_meta = {"mode": "FULL_FIT", "canvas": [1080, 1920], "scene_panel": [0, 590, 1080, 608]}
    prov = create_provenance(
        clip_path=clip,
        source_path=src,
        start=10.0,
        end=35.0,
        mode="FULL_FIT",
        framing_rects=framing_meta,
        ffmpeg_cmd=["ffmpeg", "-i", "input.mp4", "out.mp4"],
    )

    assert prov["clip_name"] == "test_clip.mp4"
    assert prov["duration"] == 25.0
    assert prov["source_sha256"] != ""
    prov_file = tmp_path / "test_clip_provenance.json"
    assert prov_file.is_file()


def test_fidelity_verification_good_vs_bad_render(tmp_path: Path):
    """Catalog v3 §8 & §10: Known-bad render rejection test.

    Generates synthetic source video (1920x1080, 2.0s, 30fps).
    Renders:
    1. Good clip via FULL_FIT (SSIM >= 0.97) -> verify_fidelity PASSES
    2. Bad clip via Center Crop (crops 16:9 to 9:16) -> verify_fidelity FAILS
    """
    src = tmp_path / "stream_source.mp4"
    # Create 2.0s synthetic video with colored geometry and sound
    gen_cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc=duration=2:size=1920x1080:rate=30",
        "-f", "lavfi", "-i", "sine=frequency=1000:duration=2",
        "-c:v", "libx264", "-c:a", "aac",
        str(src),
    ]
    res_gen = subprocess.run(gen_cmd, capture_output=True, text=True)
    assert res_gen.returncode == 0
    assert src.is_file()

    # 1. Good render: FULL_FIT
    good_clip = tmp_path / "good_full_fit.mp4"
    fit_graph = build_full_fit_filtergraph(1920, 1080, cw=1080, ch=1920, zoom=1.0, pan_x=0.5, pan_y=0.45)
    render_good_cmd = [
        "ffmpeg", "-y",
        "-i", str(src),
        "-filter_complex", fit_graph,
        "-map", "[out]",
        "-map", "0:a",
        "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac",
        str(good_clip),
    ]
    res_good = subprocess.run(render_good_cmd, capture_output=True, text=True)
    assert res_good.returncode == 0
    assert good_clip.is_file()

    good_meta = {"mode": "FULL_FIT", "scene_panel": [0, 590, 1080, 608]}
    good_prov = {
        "clip_name": good_clip.name,
        "start": 0.0,
        "end": 2.0,
        "mode": "FULL_FIT",
        "framing_rects": good_meta,
    }

    result_good = verify_fidelity(
        good_clip,
        src,
        provenance=good_prov,
        framing_metadata=good_meta,
        expected_duration=2.0,
        min_ssim=0.97,
    )
    assert result_good.ok, f"Expected good render to pass fidelity, got errors: {result_good.errors}"
    assert result_good.f1_spatial_ssim is not None
    assert result_good.f1_spatial_ssim >= 0.97, f"Good SSIM was {result_good.f1_spatial_ssim}"

    # 2. Bad render: Old Center-Crop (1080x1920 cropping 16:9 center)
    bad_clip = tmp_path / "bad_center_crop.mp4"
    # Harsh center crop: crops ih*9/16 from center
    bad_crop_graph = "crop=ih*9/16:ih:(iw-ow)/2:0,scale=1080:1920[out]"
    render_bad_cmd = [
        "ffmpeg", "-y",
        "-i", str(src),
        "-vf", bad_crop_graph,
        "-map", "0:a",
        "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac",
        str(bad_clip),
    ]
    res_bad = subprocess.run(render_bad_cmd, capture_output=True, text=True)
    assert res_bad.returncode == 0
    assert bad_clip.is_file()

    bad_prov = {
        "clip_name": bad_clip.name,
        "start": 0.0,
        "end": 2.0,
        "mode": "FULL_FIT",
        "framing_rects": good_meta,
    }

    result_bad = verify_fidelity(
        bad_clip,
        src,
        provenance=bad_prov,
        framing_metadata=good_meta,
        expected_duration=2.0,
        min_ssim=0.97,
    )
    # MUST FAIL spatial SSIM guarantee F1!
    assert not result_bad.ok, "Bad center crop must be rejected by verify_fidelity"
    assert any("F1 Spatial" in err for err in result_bad.errors)
    assert result_bad.f1_spatial_ssim is not None
    assert result_bad.f1_spatial_ssim < 0.90, f"Bad center-crop SSIM should be low, got {result_bad.f1_spatial_ssim}"
