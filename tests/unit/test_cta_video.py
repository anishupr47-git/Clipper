"""Unit tests for CTA video compositing (stacked_below + append) alongside full-screen framing and banners."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from autoclipper.config import Config
from autoclipper.render import VerifyResult, _build_filter_complex, normalize_cta_video, render_clip
from autoclipper.streamer_framing import StreamerFramingConfig, StreamerLayout
from autoclipper.webapp import FramingRequest, PanelSpec, _execute_panel_framing


def test_stacked_cta_video_renders_alongside_full_fit_and_banners(tmp_path: Path):
    """Verify stacked_below CTA video is composited even when streamer_config=FULL_FIT is active."""
    cta_vid = tmp_path / "cta_outro.mp4"
    cta_vid.write_bytes(b"fake_mp4")
    banner_png = tmp_path / "banner_0.png"
    banner_png.write_bytes(b"fake_png")
    cta_png = tmp_path / "cta_0.png"
    cta_png.write_bytes(b"fake_png")

    cfg = StreamerFramingConfig(layout=StreamerLayout.FULL_FIT, zoom=1.0, pan_x=0.5, pan_y=0.45)

    extra_inputs, fc = _build_filter_complex(
        aspect_ratio="9:16",
        target_w=1080,
        target_h=1920,
        has_stacked_cta=True,
        cta_video_path=cta_vid,
        banner_rgba=banner_png,
        banner_visibility="hook",
        cta_rgba=cta_png,
        cta_visibility="end",
        clip_duration=30.0,
        ass_path=None,
        streamer_config=cfg,
        in_w=1920,
        in_h=1080,
    )

    assert "-stream_loop" in extra_inputs
    assert str(cta_vid.resolve()) in extra_inputs
    assert str(banner_png.resolve()) in extra_inputs
    assert str(cta_png.resolve()) in extra_inputs
    # FULL_FIT blur + CTA overlay + banner overlay + cta pill overlay all present
    assert "boxblur" in fc
    assert "[cta_v]" in fc
    assert "overlay=" in fc


def test_stacked_cta_video_renders_alongside_fullscreen_panel_cover(tmp_path: Path):
    """Verify stacked_below CTA video renders even when manual crop fills 100% of 9:16 screen (cover)."""
    cta_vid = tmp_path / "cta_outro.mp4"
    cta_vid.write_bytes(b"fake_mp4")
    banner_png = tmp_path / "banner_0.png"
    banner_png.write_bytes(b"fake_png")

    panel_cfg = {
        "canvas": [1080, 1920],
        "backdrop": {"type": "blur", "brightness": -0.06},
        "panels": [{"src": [0.3, 0.0, 0.4, 1.0], "dst": [0.0, 0.0, 1.0, 1.0], "fit": "cover"}],
    }

    extra_inputs, fc = _build_filter_complex(
        aspect_ratio="9:16",
        target_w=1080,
        target_h=1920,
        has_stacked_cta=True,
        cta_video_path=cta_vid,
        banner_rgba=banner_png,
        banner_visibility="always",
        cta_rgba=None,
        cta_visibility="none",
        clip_duration=25.0,
        ass_path=None,
        streamer_config=panel_cfg,
        in_w=1920,
        in_h=1080,
    )

    assert str(cta_vid.resolve()) in extra_inputs
    assert str(banner_png.resolve()) in extra_inputs
    assert "vstack=inputs=2" in fc
    assert "[cta_v]" in fc


def test_normalize_cta_video_uses_safe_increase_crop_for_portrait_cta(tmp_path: Path):
    """Verify normalize_cta_video never uses raw ih*9/16 crop that crashes on portrait CTA videos."""
    cta_vid = tmp_path / "portrait_cta.mp4"
    cta_vid.write_bytes(b"fake_mp4")

    with patch("autoclipper.render.run") as mock_run, patch("autoclipper.render._media_has_audio", return_value=False):
        mock_run.return_value = MagicMock(returncode=0, stderr="")
        normalize_cta_video(cta_vid, tmp_path, aspect_ratio="9:16")

        cmd = mock_run.call_args[0][0]
        cmd_str = " ".join(cmd)
        assert "force_original_aspect_ratio=increase,crop=1080:1920" in cmd_str
        assert "setsar=1" in cmd_str
        assert "format=yuv420p" in cmd_str


def test_render_clip_mixes_cta_audio_when_requested(tmp_path: Path):
    """Verify cta_audio_mode='mix' maps mixed main+CTA audio when CTA has an audio stream."""
    cfg = Config(app_home=tmp_path)
    cut_file = tmp_path / "cut_0.mp4"
    cut_file.write_bytes(b"data")
    cta_vid = tmp_path / "cta_video.mp4"
    cta_vid.write_bytes(b"cta")
    out_file = tmp_path / "clip_0.mp4"

    mock_stats = {
        "input_i": "-22.0",
        "input_tp": "-2.0",
        "input_lra": "8.0",
        "input_thresh": "-32.0",
        "target_offset": "0.0",
    }

    with patch("autoclipper.render.run") as mock_run, \
         patch("autoclipper.render.analyze_loudness", return_value=mock_stats), \
         patch("autoclipper.render.verify_output", return_value=VerifyResult(ok=True, errors=[])), \
         patch("autoclipper.render._media_has_audio", return_value=True):
        mock_run.return_value = MagicMock(returncode=0, stderr="")
        render_clip(
            cut_file,
            None,
            out_file,
            cfg,
            cta_video_path=cta_vid,
            cta_video_mode="stacked_below",
            cta_audio_mode="mix",
            streamer_config=StreamerFramingConfig(layout=StreamerLayout.FULL_FIT),
        )
        cmd = mock_run.call_args[0][0]
        cmd_str = " ".join(cmd)
        assert "amix=inputs=2" in cmd_str
        assert "volume=0.125" in cmd_str
        assert "[aout]" in cmd


def test_panel_framing_rerender_preserves_cta_video_and_overlay(tmp_path: Path):
    """Verify manual crop / banner burn re-render preserves persisted cta_meta_{idx}.json settings."""
    vid = "testvid1234"
    work_dir = tmp_path / "work" / vid
    out_dir = tmp_path / "output" / vid
    work_dir.mkdir(parents=True)
    out_dir.mkdir(parents=True)

    (work_dir / "cut_0.mp4").write_bytes(b"cut")
    cta_vid = tmp_path / "cta_vid.mp4"
    cta_vid.write_bytes(b"cta_vid")
    cta_png = work_dir / "cta_0.png"
    cta_png.write_bytes(b"cta_png")

    (work_dir / "cta_meta_0.json").write_text(
        json.dumps(
            {
                "cta_video_path": str(cta_vid),
                "cta_video_mode": "stacked_below",
                "cta_audio_mode": "mute",
                "cta_visibility": "end",
                "cta_rgba_path": str(cta_png),
            }
        ),
        encoding="utf-8",
    )

    cfg = Config(app_home=tmp_path)
    req = FramingRequest(
        canvas=(1080, 1920),
        panels=[PanelSpec(src=(0.25, 0.0, 0.5, 1.0), dst=(0.0, 0.0, 1.0, 1.0), fit="cover")],
        rerender=True,
    )

    with patch("autoclipper.webapp._get_config", return_value=cfg), \
         patch("autoclipper.render.render_clip") as mock_render:
        _execute_panel_framing(vid, 0, req)
        assert mock_render.called
        _, kwargs = mock_render.call_args
        assert kwargs.get("cta_video_path") == cta_vid
        assert kwargs.get("cta_video_mode") == "stacked_below"
        assert kwargs.get("cta_rgba") == cta_png
