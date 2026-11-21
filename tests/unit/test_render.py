"""Unit tests for autoclipper.render module."""

import struct
from pathlib import Path
from unittest.mock import patch, MagicMock
import pytest

from autoclipper.config import Config
from autoclipper.render import (
    check_faststart,
    parse_loudnorm_stats,
    build_loudnorm_filter,
    verify_output,
    render_clip,
    VerifyResult,
)


def _create_mock_mp4(moov_first: bool = True) -> bytes:
    """Helper to synthesize valid MP4 header boxes."""
    # Box header: 4 bytes size, 4 bytes type
    box1_type = b"moov" if moov_first else b"mdat"
    box2_type = b"mdat" if moov_first else b"moov"
    # size 16 = 8 bytes header + 8 bytes payload
    box1 = struct.pack(">I4s8s", 16, box1_type, b"\x00" * 8)
    box2 = struct.pack(">I4s8s", 16, box2_type, b"\x00" * 8)
    return box1 + box2


def test_check_faststart_valid(tmp_path: Path):
    mp4_file = tmp_path / "valid.mp4"
    mp4_file.write_bytes(_create_mock_mp4(moov_first=True))
    assert check_faststart(mp4_file) is True


def test_check_faststart_invalid(tmp_path: Path):
    mp4_file = tmp_path / "invalid.mp4"
    mp4_file.write_bytes(_create_mock_mp4(moov_first=False))
    assert check_faststart(mp4_file) is False


def test_parse_loudnorm_output():
    mock_stderr = """
[Parsed_loudnorm_0 @ 000001] 
{
    "input_i" : "-24.50",
    "input_tp" : "-3.20",
    "input_lra" : "8.50",
    "input_thresh" : "-35.10",
    "output_i" : "-14.00",
    "output_tp" : "-1.50",
    "output_lra" : "7.20",
    "output_thresh" : "-24.60",
    "normalization_type" : "dynamic",
    "target_offset" : "0.00"
}
"""
    stats = parse_loudnorm_stats(mock_stderr)
    assert stats["input_i"] == "-24.50"
    assert stats["input_tp"] == "-3.20"
    assert stats["input_lra"] == "8.50"
    assert stats["target_offset"] == "0.00"


def test_build_loudnorm_filter():
    stats = {
        "input_i": "-20.0",
        "input_tp": "-2.5",
        "input_lra": "9.0",
        "input_thresh": "-31.0",
        "target_offset": "+0.2",
    }
    filt = build_loudnorm_filter(stats)
    assert "loudnorm=I=-14:TP=-1.5:LRA=11" in filt
    assert "measured_I=-20.0" in filt
    assert "linear=true" in filt


def test_verify_output_missing_file(tmp_path: Path):
    missing = tmp_path / "missing.mp4"
    res = verify_output(missing)
    assert isinstance(res, VerifyResult)
    assert res.ok is False
    assert any("not found" in err.lower() for err in res.errors)


def test_render_clip_command_structure(tmp_path: Path):
    cfg = Config(app_home=tmp_path)
    cut_file = tmp_path / "cut_0.mp4"
    cut_file.write_bytes(b"data")
    ass_file = tmp_path / "captions.ass"
    ass_file.write_text("dummy", encoding="utf-8")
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
         patch("autoclipper.render.verify_output", return_value=VerifyResult(ok=True, errors=[])):
        mock_run.return_value.returncode = 0
        res = render_clip(cut_file, ass_file, out_file, cfg)
        assert res == out_file
        # Verify FFmpeg invocation
        cmd = mock_run.call_args[0][0]
        assert "-movflags" in cmd
        assert "+faststart" in cmd
        assert "-shortest" in cmd
        assert "1080:1920" in "".join(cmd) or "1080x1920" in "".join(cmd)


@pytest.mark.parametrize("aspect,expected_dim", [
    ("16:9", "1920:1080"),
    ("1:1", "1080:1080"),
    ("4:5", "1080:1350"),
])
def test_render_clip_aspect_ratios(tmp_path: Path, aspect: str, expected_dim: str):
    cfg = Config(app_home=tmp_path)
    cut_file = tmp_path / f"cut_{aspect.replace(':', '_')}.mp4"
    cut_file.write_bytes(b"data")
    out_file = tmp_path / f"clip_{aspect.replace(':', '_')}.mp4"

    mock_stats = {
        "input_i": "-22.0",
        "input_tp": "-2.0",
        "input_lra": "8.0",
        "input_thresh": "-32.0",
        "target_offset": "0.0",
    }

    with patch("autoclipper.render.run") as mock_run, \
         patch("autoclipper.render.analyze_loudness", return_value=mock_stats), \
         patch("autoclipper.render.verify_output", return_value=VerifyResult(ok=True, errors=[])):
        mock_run.return_value.returncode = 0
        res = render_clip(cut_file, None, out_file, cfg, aspect_ratio=aspect)
        assert res == out_file
        cmd = mock_run.call_args[0][0]
        cmd_str = " ".join(cmd)
        assert expected_dim in cmd_str

