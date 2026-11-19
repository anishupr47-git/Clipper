"""Unit tests for autoclipper.cli module."""

from pathlib import Path
from unittest.mock import patch
import pytest
from typer.testing import CliRunner
from autoclipper.cli import app

runner = CliRunner()


def test_cli_help():
    res = runner.invoke(app, ["--help"])
    assert res.exit_code == 0
    assert "AutoClipper" in res.stdout


def test_cli_doctor():
    with patch("autoclipper.doctor.diagnose", return_value=True) as mock_diag:
        res = runner.invoke(app, ["doctor"])
        assert res.exit_code == 0
        mock_diag.assert_called_once()


def test_cli_posted(tmp_path: Path):
    with patch("autoclipper.housekeeping.mark_posted") as mock_mark:
        res = runner.invoke(app, ["posted", "dQw4w9WgXcQ"])
        assert res.exit_code == 0
        mock_mark.assert_called_once()


def test_cli_clean():
    with patch("autoclipper.housekeeping.sweep", return_value=1024) as mock_sweep:
        res = runner.invoke(app, ["clean"])
        assert res.exit_code == 0
        mock_sweep.assert_called_once()


def test_cli_stats():
    res = runner.invoke(app, ["stats"])
    assert res.exit_code == 0
    assert "Free Disk Headroom" in res.stdout


def test_cli_review():
    with patch("autoclipper.review.launch_review_ui") as mock_rev:
        res = runner.invoke(app, ["review", "dQw4w9WgXcQ"])
        assert res.exit_code == 0
        mock_rev.assert_called_once()


def test_cli_run_pipeline(tmp_path: Path):
    from autoclipper.ingest import Ingested
    from autoclipper.models import Word, Sentence, Candidate, FramePlan

    mock_ingested = Ingested(
        video_id="dQw4w9WgXcQ",
        source_path=tmp_path / "source.mp4",
        info={"id": "dQw4w9WgXcQ"},
        heatmap=None,
        duration=60.0,
        channel_title="Test Creator",
    )
    mock_words = [Word(w="Hello", s=0.0, e=1.0)]
    mock_sentences = [Sentence(idx=0, s=0.0, e=1.0, text="Hello")]
    mock_candidate = Candidate(
        start=0.0, end=30.0, text="Hello", reason="great hook", llm=0.9, final=0.9
    )
    mock_plan = FramePlan(fps=30.0, mode=["TRACK"], cx=[600.0], faces=[[]])

    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(f"""
work_dir: "{str(tmp_path / 'work').replace('\\', '/')}"
output_dir: "{str(tmp_path / 'output').replace('\\', '/')}"
""", encoding="utf-8")

    with patch("autoclipper.cli.housekeeping.sweep") as mock_swp, \
         patch("autoclipper.cli.ingest", return_value=mock_ingested) as mock_ing, \
         patch("autoclipper.cli.transcribe", return_value=mock_words) as mock_trans, \
         patch("autoclipper.cli.build_sentences", return_value=mock_sentences), \
         patch("autoclipper.cli.extract_candidates", return_value=[mock_candidate]), \
         patch("autoclipper.cli.OllamaLLM.unload") as mock_unload, \
         patch("autoclipper.cli.cut_segment", return_value=tmp_path / "cut_0.mp4") as mock_cut, \
         patch("autoclipper.cli.plan", return_value=mock_plan) as mock_pln, \
         patch("autoclipper.cli.generate_ass", return_value=tmp_path / "captions.ass"), \
         patch("autoclipper.cli.render_clip", return_value=tmp_path / "clip_0.mp4"), \
         patch("autoclipper.cli.package_clips", return_value=tmp_path / "output") as mock_pkg, \
         patch("autoclipper.cli.housekeeping.cleanup_after_render") as mock_clean:

        res = runner.invoke(
            app,
            ["run", "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "--top", "1", "--config", str(cfg_file)],
        )
        assert res.exit_code == 0
        mock_ing.assert_called_once()
        mock_trans.assert_called_once()
        mock_unload.assert_called_once()
        mock_cut.assert_called_once()
        mock_pln.assert_called_once()
        mock_pkg.assert_called_once()
        mock_clean.assert_called_once()
