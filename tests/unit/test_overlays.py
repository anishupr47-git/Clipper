"""Unit tests for visual branding and overlays: watermark, progress bar, cover thumbnail (Task 3.5)."""

from pathlib import Path

import cv2
import numpy as np

from autoclipper.config import Config
from autoclipper.overlays import (
    build_progress_bar_filter,
    build_watermark_filter_chain,
    extract_cover_thumbnail,
    get_watermark_coordinates,
)
from autoclipper.render import _build_filter_complex


def test_build_progress_bar_filter():
    filt = build_progress_bar_filter(duration=30.0, color="#e50914", height=10, bottom_margin=5)
    assert "drawbox=x=0:y=ih-10-5" in filt
    assert "w=iw*t/30.000:h=10" in filt
    assert "color=0xe50914:t=fill" in filt


def test_get_watermark_coordinates():
    assert get_watermark_coordinates("top-left", margin=20) == "20:20"
    assert get_watermark_coordinates("bottom-right", margin=30) == "main_w-overlay_w-30:main_h-overlay_h-30"
    assert get_watermark_coordinates("center") == "(main_w-overlay_w)/2:(main_h-overlay_h)/2"
    assert "main_w-overlay_w" in get_watermark_coordinates("top-right")


def test_build_watermark_filter_chain():
    chain = build_watermark_filter_chain(
        input_label="v0",
        watermark_idx=2,
        output_label="v_wm",
        position="top-right",
        opacity=0.8,
        scale=0.15,
        target_w=1080,
    )
    assert "[2:v]scale=" in chain
    assert "colorchannelmixer=aa=0.80" in chain
    assert "[v0][wm_scaled_2]overlay=" in chain
    assert "[v_wm]" in chain


def test_extract_cover_thumbnail_laplacian(tmp_path: Path):
    video_path = tmp_path / "test_sharpness.mp4"
    thumb_path = tmp_path / "thumb.jpg"

    # Create a small synthetic video with 20 frames:
    # Most frames blank, frame 10 has a sharp high-contrast grid pattern
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    out = cv2.VideoWriter(str(video_path), fourcc, 30.0, (320, 240))

    for idx in range(25):
        if idx == 12:
            # High-contrast checkerboard with high Laplacian variance
            frame = np.zeros((240, 320, 3), dtype=np.uint8)
            frame[::20, :, :] = 255
            frame[:, ::20, :] = 255
        else:
            # Low-contrast flat gray frame
            frame = np.full((240, 320, 3), 128, dtype=np.uint8)
        out.write(frame)
    out.release()

    res = extract_cover_thumbnail(video_path, thumb_path, num_samples=10)
    assert res.is_file()
    assert thumb_path.stat().st_size > 0

    # Verify extracted image is readable
    img = cv2.imread(str(res))
    assert img is not None
    assert img.shape[0] == 240
    assert img.shape[1] == 320


def test_build_filter_complex_with_overlays(tmp_path: Path):
    fake_logo = tmp_path / "logo.png"
    fake_logo.write_bytes(b"\x89PNG\r\n\x1a\n")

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
        watermark_path=fake_logo,
        watermark_position="top-right",
        progress_bar=True,
        progress_bar_color="#00ffcc",
        progress_bar_height=8,
    )

    assert str(fake_logo) in extra_inputs
    assert "wm_scaled" in fc
    assert "drawbox=x=0:y=ih-8-0" in fc
    assert "0x00ffcc" in fc


def test_render_clip_auto_thumbnail_toggle(tmp_path: Path):
    cfg = Config(output_dir=tmp_path / "output", work_dir=tmp_path / "work")
    assert cfg.auto_thumbnail is True
    assert cfg.progress_bar is False
    assert cfg.watermark_path is None

    cfg.auto_thumbnail = False
    assert cfg.auto_thumbnail is False
