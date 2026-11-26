"""Unit tests for manual clipping and SRT/VTT subtitle export (Task 3.4)."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from autoclipper.cli import app as cli_app
from autoclipper.config import Config
from autoclipper.models import Word
from autoclipper.subtitles import export_all_subtitles, export_srt, export_vtt
from autoclipper.webapp import app as webapp


@pytest.fixture
def sample_words():
    return [
        Word(w="Hello", s=10.0, e=10.5, p=0.98),
        Word(w="world", s=10.6, e=11.2, p=0.95),
        Word(w="this", s=12.0, e=12.4, p=0.99),
        Word(w="is", s=12.5, e=12.7, p=0.97),
        Word(w="Antigravity", s=12.8, e=13.5, p=0.96),
    ]


def test_export_srt_formatting(sample_words, tmp_path: Path):
    out_srt = tmp_path / "test.srt"
    export_srt(sample_words, out_srt, t0=10.0)

    assert out_srt.is_file()
    content = out_srt.read_text(encoding="utf-8")
    lines = content.strip().split("\n")

    # Sequence numbers
    assert "1" in lines[0]
    # Relative timestamp: 10.0 - 10.0 = 0.0s -> 00:00:00,000 to 00:00:03,500
    assert "00:00:00,000 --> 00:00:03,500" in content
    assert "Hello world this is Antigravity" in content


def test_export_vtt_formatting(sample_words, tmp_path: Path):
    out_vtt = tmp_path / "test.vtt"
    export_vtt(sample_words, out_vtt, t0=10.0)

    assert out_vtt.is_file()
    content = out_vtt.read_text(encoding="utf-8")

    assert content.startswith("WEBVTT\n\n")
    # Relative timestamp format with period separator
    assert "00:00:00.000 --> 00:00:03.500" in content
    assert "Hello world this is Antigravity" in content


def test_export_all_subtitles(sample_words, tmp_path: Path):
    base_target = tmp_path / "clip_0"

    exported = export_all_subtitles(
        words=sample_words,
        base_path_without_ext=base_target,
        t0=10.0,
    )

    assert exported["srt"].is_file()
    assert exported["vtt"].is_file()
    assert exported["ass"].is_file()
    assert exported["srt"].name == "clip_0.srt"
    assert exported["vtt"].name == "clip_0.vtt"
    assert exported["ass"].name == "clip_0.ass"


def test_cli_clip_manual(sample_words, tmp_path: Path):
    from autoclipper.ingest import Ingested

    runner = CliRunner()
    fake_video = tmp_path / "input.mp4"
    fake_video.write_bytes(b"dummy")

    mock_ingested = Ingested(
        video_id="dummy_clip_vid",
        source_path=fake_video,
        info={"id": "dummy_clip_vid"},
        heatmap=None,
        subtitles=sample_words,
        duration=60.0,
        is_remote=False,
    )

    with (
        patch("autoclipper.ingest.ingest", return_value=mock_ingested),
        patch("autoclipper.cut.cut_segment", return_value=tmp_path / "cut_0.mp4"),
        patch("autoclipper.framing_engine.plan", return_value=MagicMock()),
        patch("autoclipper.render.render_clip", return_value=tmp_path / "clip_0.mp4"),
        patch("autoclipper.package.package_clips"),
    ):
        res = runner.invoke(
            cli_app,
            [
                "clip",
                str(fake_video),
                "--start",
                "15.0",
                "--end",
                "35.0",
                "--title",
                "Hero Highlight",
                "--export-subs",
            ],
        )

        assert res.exit_code == 0
        assert "Successfully generated manual clip" in res.output


def test_webapp_subtitles_endpoint(tmp_path: Path):
    from autoclipper.webapp import issue_bootstrap_otp as _issue_otp
    client = TestClient(webapp, base_url="http://127.0.0.1:8000")
    _boot = client.post("/api/session/bootstrap", json={"otp": _issue_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(_boot.cookies)
    client.headers.update({"X-CSRF-Token": _boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})
    video_id = "test_vid_subs"
    out_dir = tmp_path / "output" / video_id
    out_dir.mkdir(parents=True, exist_ok=True)

    fake_srt = out_dir / "clip_0.srt"
    fake_srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nTest sub\n", encoding="utf-8")

    with patch("autoclipper.webapp._get_config") as mock_cfg:
        cfg = Config(output_dir=tmp_path / "output", work_dir=tmp_path / "work")
        mock_cfg.return_value = cfg

        res = client.get(f"/api/clip/{video_id}/0/subtitles?format=srt")
        assert res.status_code == 200
        assert "Test sub" in res.text
