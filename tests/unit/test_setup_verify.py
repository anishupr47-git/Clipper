"""Tests for AutoClipper Smoke Verification and Calibration Engine.

Governed by V3_PLAN.md Phase 1A Task 1.6.
Verifies synthetic WAV generation, encoder testing with auto-fallback to libx264,
libass subtitle test, YuNet face detector forward pass, and calibration output.
"""

from __future__ import annotations

import json
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

from autoclipper.setup.verify import (
    VerificationResult,
    _generate_synthetic_wav,
    check_face_detector,
    check_libass_subtitles,
    check_video_encoder,
    verify,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "profiles"


def load_profile(name: str) -> dict:
    path = FIXTURES_DIR / name
    assert path.is_file(), f"Fixture {name} not found at {path}"
    return json.loads(path.read_text(encoding="utf-8"))


def test_generate_synthetic_wav(tmp_path: Path):
    wav_path = tmp_path / "test.wav"
    _generate_synthetic_wav(wav_path, duration_s=1.5)

    assert wav_path.is_file()
    with wave.open(str(wav_path), "rb") as w:
        assert w.getnchannels() == 1
        assert w.getframerate() == 16000
        assert w.getsampwidth() == 2
        assert w.getnframes() == int(16000 * 1.5)


def test_video_encoder_success_unit(tmp_path: Path):
    with patch("autoclipper.setup.verify.safe_run") as mock_run:
        def side_effect(cmd, timeout):
            out_file = Path(cmd[-1])
            out_file.write_bytes(b"dummy mp4")
            proc = MagicMock()
            proc.returncode = 0
            return proc

        mock_run.side_effect = side_effect

        ok, chosen, fallback, fps = check_video_encoder("h264_nvenc", work_dir=tmp_path)
        assert ok is True
        assert chosen == "h264_nvenc"
        assert fallback is False
        assert fps > 0


def test_video_encoder_fallback_unit(tmp_path: Path):
    with patch("autoclipper.setup.verify.safe_run") as mock_run:
        def side_effect(cmd, timeout):
            proc = MagicMock()
            if "-c:v" in cmd and cmd[cmd.index("-c:v") + 1] == "h264_nvenc":
                proc.returncode = 1
            else:
                out_file = Path(cmd[-1])
                out_file.write_bytes(b"dummy mp4")
                proc.returncode = 0
            return proc

        mock_run.side_effect = side_effect

        ok, chosen, fallback, fps = check_video_encoder("h264_nvenc", work_dir=tmp_path)
        assert ok is True
        assert chosen == "libx264"
        assert fallback is True
        assert fps > 0


def test_libass_subtitles_unit(tmp_path: Path):
    with patch("autoclipper.setup.verify.safe_run") as mock_run:
        def side_effect(cmd, timeout):
            out_file = Path(cmd[-1])
            out_file.write_bytes(b"dummy mp4")
            proc = MagicMock()
            proc.returncode = 0
            return proc

        mock_run.side_effect = side_effect

        ok = check_libass_subtitles(work_dir=tmp_path)
        assert ok is True


def test_face_detector_real_or_mock():
    face_model_path = Path("assets/models/face_detection_yunet_2023mar.onnx")
    if face_model_path.is_file():
        ok, fps = check_face_detector(face_model_path)
        assert ok is True
        assert fps > 0


def test_verify_calibration_persistence(tmp_path: Path):
    calib_file = tmp_path / "calibration.json"
    pdata = load_profile("gpu_8gb_nvidia.json")

    with patch("autoclipper.setup.verify.check_video_encoder", return_value=(True, "h264_nvenc", False, 120.0)), \
         patch("autoclipper.setup.verify.check_libass_subtitles", return_value=True), \
         patch("autoclipper.setup.verify.check_face_detector", return_value=(True, 45.0)):

        res = verify(pdata, calibration_file=calib_file, offline=True)

        assert isinstance(res, VerificationResult)
        assert res.overall_ok is True
        assert res.encoder_ok is True
        assert res.libass_ok is True
        assert res.calibration.encoder_fps == 120.0

        assert calib_file.is_file()
        saved = json.loads(calib_file.read_text(encoding="utf-8"))
        assert saved["encoder_fps"] == 120.0
        assert "calibrated_at" in saved

        console = res.format_console()
        assert "AutoClipper Smoke Verification & Calibration" in console
        assert "ALL CHECKS PASSED" in console
