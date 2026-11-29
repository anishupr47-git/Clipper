"""Unit tests for the reproducible demo runner and storyboard specifications.

Governed by V3_PLAN.md Phase 6, Task 6.5.
"""

import json
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from autoclipper.cli import app
from autoclipper.render import VerifyResult
from scripts.demo import run_demo_job

runner = CliRunner()
REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_demo_storyboard_structure():
    """Verify DEMO_STORYBOARD.md contains all 6 scenes, timings, and calls to action."""
    storyboard = REPO_ROOT / "docs" / "DEMO_STORYBOARD.md"
    assert storyboard.exists()
    content = storyboard.read_text(encoding="utf-8")

    assert "Scene 1" in content
    assert "Scene 2" in content
    assert "Scene 3" in content
    assert "Scene 4" in content
    assert "Scene 5" in content
    assert "Scene 6" in content
    assert "0:00" in content
    assert "1:00" in content
    assert "Streamer Dual-Cam" in content
    assert "autoclipper demo" in content


@patch("scripts.demo.generate_synthetic_source")
@patch("scripts.demo.render_clip")
@patch("scripts.demo.verify_output")
def test_demo_job_execution(mock_verify, mock_render, mock_gen_source, tmp_path):
    """Verify run_demo_job coordinates media generation, captions, banner, and metadata."""
    dummy_source = tmp_path / "work" / "demo_source.mp4"
    dummy_source.parent.mkdir(parents=True, exist_ok=True)
    dummy_source.write_bytes(b"dummy_source_data")

    dummy_clip = tmp_path / "clip_0.mp4"
    dummy_clip.write_bytes(b"dummy_clip_data")

    mock_gen_source.return_value = dummy_source
    mock_render.return_value = dummy_clip
    mock_verify.return_value = VerifyResult(ok=True, errors=[])

    out_dir = tmp_path / "demo_out"
    res = run_demo_job(
        output_dir=out_dir,
        duration_s=15.0,
        force_cpu=True,
        hook_text="PROVEN 100% LOCAL",
    )

    assert res["ok"] is True
    assert res["duration_seconds"] == 15.0
    assert Path(res["clip_path"]).name == "clip_0.mp4"

    # Verify upload_metadata.json was packaged
    meta_path = Path(res["metadata_path"])
    assert meta_path.exists()
    with open(meta_path, "r", encoding="utf-8") as f:
        meta_list = json.load(f)
    assert len(meta_list) == 1
    assert meta_list[0]["hook"] == "PROVEN 100% LOCAL"
    assert "LocalAI" in meta_list[0]["hashtags"][0]

    # Verify report.md was created
    report_path = Path(res["report_path"])
    assert report_path.exists()
    assert "AutoClipper Demo Showcase Report" in report_path.read_text(encoding="utf-8")


def test_demo_cli_help():
    """Verify autoclipper demo is exposed in CLI help with all documented options."""
    import re

    result = runner.invoke(app, ["demo", "--help"], env={"COLUMNS": "200", "NO_COLOR": "1", "TERM": "dumb"})
    assert result.exit_code == 0
    clean = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
    assert "--output-dir" in clean or "-o" in clean
    assert "--duration" in clean or "-d" in clean
    assert "--cpu" in clean
    assert "--hook" in clean
