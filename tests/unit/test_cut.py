"""Unit tests for autoclipper.cut module.

Catalogued in TESTS.md §2.9 (cases 87-92).
"""

from pathlib import Path
from unittest.mock import patch

from autoclipper.cut import calculate_cut_bounds, cut_segment
from autoclipper.models import Candidate


def test_cut_padding_math():
    cand = Candidate(
        start=10.0, end=20.0, text="test", reason="r", llm=0.8
    )
    start, end = calculate_cut_bounds(cand, source_duration=100.0)
    # 10.0 - 0.15 = 9.85; 20.0 + 0.40 = 20.40
    assert round(start, 2) == 9.85
    assert round(end, 2) == 20.40


def test_cut_start_zero_clamp():
    cand = Candidate(
        start=0.05, end=10.0, text="test", reason="r", llm=0.8
    )
    start, end = calculate_cut_bounds(cand, source_duration=100.0)
    # 0.05 - 0.15 = -0.10 clamped to 0.0
    assert start == 0.0
    assert round(end, 2) == 10.40


def test_cut_duration_clamp():
    cand = Candidate(
        start=90.0, end=99.8, text="test", reason="r", llm=0.8
    )
    start, end = calculate_cut_bounds(cand, source_duration=100.0)
    # 99.8 + 0.40 = 100.2 clamped to 100.0
    assert round(start, 2) == 89.85
    assert end == 100.0


def test_cut_forced_30fps_flag(tmp_path: Path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"data")
    cand = Candidate(start=10.0, end=20.0, text="test", reason="r", llm=0.8)

    with patch("autoclipper.cut.launch_sandboxed") as mock_run:
        mock_run.return_value.returncode = 0
        cut_segment(source, tmp_path, cand, clip_idx=0, source_duration=100.0)
        cmd = mock_run.call_args[0][0]
        assert "-c" in cmd
        assert "copy" in cmd


def test_cut_crf12_reencode(tmp_path: Path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"data")
    cand = Candidate(start=10.0, end=20.0, text="test", reason="r", llm=0.8)

    with patch("autoclipper.cut.launch_sandboxed") as mock_run:
        mock_run.side_effect = [
            type("R", (), {"returncode": 1, "stderr": "keyframe"})(),
            type("R", (), {"returncode": 0, "stderr": ""})(),
        ]
        cut_segment(source, tmp_path, cand, clip_idx=0, source_duration=100.0, crf=12)
        assert mock_run.call_count == 2
        cmd = mock_run.call_args_list[1][0][0]
        assert "-vf" in cmd
        assert "fps=30" in cmd
        assert "-crf" in cmd
        crf_idx = cmd.index("-crf")
        assert cmd[crf_idx + 1] == "12"
        assert "-preset" in cmd
        preset_idx = cmd.index("-preset")
        assert cmd[preset_idx + 1] == "veryfast"


def test_cut_subprocess_call(tmp_path: Path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"data")
    cand = Candidate(start=10.0, end=20.0, text="test", reason="r", llm=0.8)

    with patch("autoclipper.cut.launch_sandboxed") as mock_run:
        mock_run.return_value.returncode = 0
        res_path = cut_segment(source, tmp_path, cand, clip_idx=1, source_duration=100.0)
        assert res_path == tmp_path / "cut_1.mp4"
        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        assert isinstance(cmd, list)
        assert cmd[0] == "ffmpeg"
