"""Unit tests for video encoder abstraction layer and fallback mechanisms.

Governed by PLAN.md §4.2 and Phase 1B Task 1.8.
"""

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import cv2
import pytest

from autoclipper.config import Config
from autoclipper.encoders import (
    AmfEncoder,
    Libx264Encoder,
    NvencEncoder,
    QsvEncoder,
    VideoToolboxEncoder,
    get_encoder,
    list_available_encoders,
)
from autoclipper.render import _make_libx264_fallback_cmd, _run_encode_with_fallback, render_clip


def test_nvenc_encoder_presets():
    enc = NvencEncoder()
    assert enc.name == "h264_nvenc"
    assert enc.is_hardware is True

    fast = enc.ffmpeg_args("fast")
    assert "-preset" in fast and fast[fast.index("-preset") + 1] == "p2"

    balanced = enc.ffmpeg_args("balanced")
    assert "-preset" in balanced and balanced[balanced.index("-preset") + 1] == "p4"

    best = enc.ffmpeg_args("best")
    assert "-preset" in best and best[best.index("-preset") + 1] == "p6"


def test_amf_encoder_presets():
    enc = AmfEncoder()
    assert enc.name == "h264_amf"
    assert enc.is_hardware is True

    fast = enc.ffmpeg_args("fast")
    assert "-quality" in fast and fast[fast.index("-quality") + 1] == "speed"

    balanced = enc.ffmpeg_args("balanced")
    assert "-quality" in balanced and balanced[balanced.index("-quality") + 1] == "balanced"

    best = enc.ffmpeg_args("best")
    assert "-quality" in best and best[best.index("-quality") + 1] == "quality"


def test_qsv_encoder_presets():
    enc = QsvEncoder()
    assert enc.name == "h264_qsv"
    assert enc.is_hardware is True

    fast = enc.ffmpeg_args("fast")
    assert "-preset" in fast and fast[fast.index("-preset") + 1] == "veryfast"

    balanced = enc.ffmpeg_args("balanced")
    assert "-preset" in balanced and balanced[balanced.index("-preset") + 1] == "medium"

    best = enc.ffmpeg_args("best")
    assert "-preset" in best and best[best.index("-preset") + 1] == "slow"


def test_videotoolbox_encoder_presets():
    enc = VideoToolboxEncoder()
    assert enc.name == "h264_videotoolbox"
    assert enc.is_hardware is True

    fast = enc.ffmpeg_args("fast")
    assert "-b:v" in fast and fast[fast.index("-b:v") + 1] == "4500k"

    balanced = enc.ffmpeg_args("balanced")
    assert "-b:v" in balanced and balanced[balanced.index("-b:v") + 1] == "6000k"

    best = enc.ffmpeg_args("best")
    assert "-b:v" in best and best[best.index("-b:v") + 1] == "9000k"


def test_libx264_encoder_presets():
    enc = Libx264Encoder()
    assert enc.name == "libx264"
    assert enc.is_hardware is False

    fast = enc.ffmpeg_args("fast")
    assert "-preset" in fast and fast[fast.index("-preset") + 1] == "ultrafast"
    assert "-crf" in fast and fast[fast.index("-crf") + 1] == "23"

    balanced = enc.ffmpeg_args("balanced")
    assert "-preset" in balanced and balanced[balanced.index("-preset") + 1] == "veryfast"
    assert "-crf" in balanced and balanced[balanced.index("-crf") + 1] == "18"

    best = enc.ffmpeg_args("best")
    assert "-preset" in best and best[best.index("-preset") + 1] == "medium"
    assert "-crf" in best and best[best.index("-crf") + 1] == "17"


def test_get_encoder_by_name():
    assert isinstance(get_encoder("h264_nvenc"), NvencEncoder)
    assert isinstance(get_encoder("h264_amf"), AmfEncoder)
    assert isinstance(get_encoder("h264_qsv"), QsvEncoder)
    assert isinstance(get_encoder("h264_videotoolbox"), VideoToolboxEncoder)
    assert isinstance(get_encoder("libx264"), Libx264Encoder)


def test_get_encoder_auto_priority_darwin():
    with patch("sys.platform", "darwin"):
        with patch.object(VideoToolboxEncoder, "available", return_value=True):
            enc = get_encoder()
            assert isinstance(enc, VideoToolboxEncoder)

        with patch.object(VideoToolboxEncoder, "available", return_value=False):
            with patch.object(Libx264Encoder, "available", return_value=True):
                enc = get_encoder()
                assert isinstance(enc, Libx264Encoder)


def test_get_encoder_auto_priority_linux_windows():
    with patch("sys.platform", "win32"):
        # When NVENC is available
        with patch.object(NvencEncoder, "available", return_value=True):
            assert isinstance(get_encoder(), NvencEncoder)

        # When only AMF is available
        with patch.object(NvencEncoder, "available", return_value=False):
            with patch.object(AmfEncoder, "available", return_value=True):
                assert isinstance(get_encoder(), AmfEncoder)

        # When only QSV is available
        with patch.object(NvencEncoder, "available", return_value=False):
            with patch.object(AmfEncoder, "available", return_value=False):
                with patch.object(QsvEncoder, "available", return_value=True):
                    assert isinstance(get_encoder(), QsvEncoder)

        # When only libx264 is available
        with patch.object(NvencEncoder, "available", return_value=False):
            with patch.object(AmfEncoder, "available", return_value=False):
                with patch.object(QsvEncoder, "available", return_value=False):
                    assert isinstance(get_encoder(), Libx264Encoder)


def test_list_available_encoders():
    with patch.object(NvencEncoder, "available", return_value=True):
        with patch.object(AmfEncoder, "available", return_value=False):
            with patch.object(QsvEncoder, "available", return_value=False):
                with patch.object(VideoToolboxEncoder, "available", return_value=False):
                    with patch.object(Libx264Encoder, "available", return_value=True):
                        encoders = list_available_encoders()
                        names = [e.name for e in encoders]
                        assert "h264_nvenc" in names
                        assert "libx264" in names
                        assert "h264_amf" not in names


def test_smoke_test_failure():
    enc = NvencEncoder()
    mock_proc = MagicMock()
    mock_proc.returncode = 1
    mock_proc.stderr = "No NVENC capable devices found"

    with patch("autoclipper.encoders.safe_run", return_value=mock_proc):
        ok, msg, fps = enc.smoke_test()
        assert ok is False
        assert "failed" in msg
        assert fps == 0.0


def test_make_libx264_fallback_cmd():
    orig_cmd = [
        "ffmpeg", "-y", "-i", "input.mp4",
        "-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "out.mp4"
    ]
    fb = _make_libx264_fallback_cmd(orig_cmd, "h264_nvenc")
    assert "-c:v" in fb
    assert fb[fb.index("-c:v") + 1] == "libx264"
    assert "-tune" not in fb
    assert "-preset" in fb
    assert fb[fb.index("-preset") + 1] == "veryfast"
    assert "-crf" in fb
    assert fb[fb.index("-crf") + 1] == "18"


def test_run_encode_with_fallback_triggers_libx264(tmp_path: Path):
    cmd = [
        "ffmpeg", "-y", "-i", "input.mp4",
        "-c:v", "h264_nvenc", "-preset", "p4", "-tune", "hq", "out.mp4"
    ]

    call_count = 0

    def fake_run(run_cmd, **kwargs):
        nonlocal call_count
        call_count += 1
        res = MagicMock()
        if call_count == 1:
            res.returncode = 1
            res.stderr = "Driver out of date"
        else:
            res.returncode = 0
            res.stderr = ""
        return res

    with patch("autoclipper.render.run", side_effect=fake_run):
        res = _run_encode_with_fallback(cmd, work_dir=tmp_path, encoder=NvencEncoder())
        assert res.returncode == 0
        assert call_count == 2


def test_run_encode_with_fallback_raises_if_fallback_fails(tmp_path: Path):
    cmd = ["ffmpeg", "-y", "-c:v", "h264_nvenc", "out.mp4"]
    mock_res = MagicMock()
    mock_res.returncode = 1
    mock_res.stderr = "Fatal render error"

    with patch("autoclipper.render.run", return_value=mock_res):
        with pytest.raises(RuntimeError, match="FFmpeg render failed"):
            _run_encode_with_fallback(cmd, work_dir=tmp_path, encoder=NvencEncoder())


def test_libx264_renders_all_four_aspect_ratios(tmp_path: Path):
    """PLAN.md 1.8 AC: libx264 path produces valid output for all four aspect ratios."""
    # Create 1-second synthetic 1920x1080 source clip
    src_clip = tmp_path / "synthetic_source.mp4"
    create_cmd = [
        "ffmpeg", "-nostdin", "-y",
        "-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=30:duration=1.5",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
        "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac",
        str(src_clip),
    ]
    proc = subprocess.run(create_cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        pytest.skip(f"FFmpeg unable to generate synthetic source: {proc.stderr}")

    cfg = Config(min_dur=0.5, max_dur=10.0, app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "out")
    encoder = Libx264Encoder()

    aspects = {
        "9:16": (1080, 1920),
        "16:9": (1920, 1080),
        "1:1": (1080, 1080),
        "4:5": (1080, 1350),
    }

    for ar, (expected_w, expected_h) in aspects.items():
        out_clip = tmp_path / f"rendered_{ar.replace(':', '_')}.mp4"
        res_path = render_clip(
            cut_path=src_clip,
            ass_path=None,
            out_path=out_clip,
            cfg=cfg,
            clip_duration=1.0,
            aspect_ratio=ar,
            encoder=encoder,
        )
        assert res_path.is_file(), f"Rendered output missing for {ar}"
        assert res_path.stat().st_size > 1000, f"Rendered file too small for {ar}"

        # Verify output dimensions with OpenCV
        cap = cv2.VideoCapture(str(res_path))
        assert cap.isOpened(), f"OpenCV failed to open {ar} clip"
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()

        assert (w, h) == (expected_w, expected_h), f"Dimensions mismatch for {ar}: expected {(expected_w, expected_h)}, got {(w, h)}"
