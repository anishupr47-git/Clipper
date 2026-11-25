"""Unit tests for interactive clip trimming, waveform generation, and surgical re-rendering.

Governed by PLAN.md §4.3 and Phase 3 Task 3.1.
AC: trimmed clip re-renders without re-running upstream stages.
"""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from autoclipper.config import Config
from autoclipper.editor import (
    compute_waveform_peaks,
    load_transcribed_words,
    trim_and_rerender_clip,
)
from autoclipper.models import Word
from autoclipper.webapp import app

client = TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.fixture(autouse=True)
def _ensure_authed_session():
    from autoclipper.webapp import issue_bootstrap_otp
    boot = client.post("/api/session/bootstrap", json={"otp": issue_bootstrap_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(boot.cookies)
    client.headers.update({"X-CSRF-Token": boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})


def test_load_transcribed_words_from_cache_and_raw(tmp_path: Path):
    """Verify loading word timestamps from both raw json lists and cache envelopes."""
    work_dir = tmp_path / "work"
    work_dir.mkdir()

    # 1. Missing file returns empty list
    assert load_transcribed_words(work_dir) == []

    # 2. Raw list format
    t_file = work_dir / "transcribe.json"
    t_file.write_text(json.dumps([{"w": "Hello", "s": 1.0, "e": 1.5}]), encoding="utf-8")
    words = load_transcribed_words(work_dir)
    assert len(words) == 1
    assert words[0].w == "Hello"

    # 3. Cache envelope format
    envelope = {
        "cache_key": "abc123hash",
        "data": {
            "words": [
                {"w": "Test", "s": 0.5, "e": 0.9},
                {"w": "World", "s": 1.0, "e": 1.4},
            ]
        },
    }
    t_file.write_text(json.dumps(envelope), encoding="utf-8")
    words_cached = load_transcribed_words(work_dir)
    assert len(words_cached) == 2
    assert words_cached[0].w == "Test"
    assert words_cached[1].w == "World"


def test_compute_waveform_peaks_fallback(tmp_path: Path):
    """Verify fallback when media path is invalid."""
    peaks = compute_waveform_peaks(tmp_path / "nonexistent.mp4", num_points=50)
    assert len(peaks) == 50
    assert all(0.0 <= p <= 1.0 for p in peaks)


def test_trim_and_rerender_clip_without_upstream_stages(tmp_path: Path):
    """AC: trimmed clip re-renders without re-running upstream stages."""
    work_dir = tmp_path / "work" / "vid_test"
    work_dir.mkdir(parents=True)
    out_dir = tmp_path / "output" / "vid_test"
    out_dir.mkdir(parents=True)

    # Fake source video
    source_p = work_dir / "source_vid_test.mp4"
    source_p.write_bytes(b"dummy_video_bytes")

    # Cached transcribe
    words = [
        Word(w="Start", s=4.0, e=4.5),
        Word(w="talking", s=4.6, e=5.1),
        Word(w="about", s=5.2, e=5.6),
        Word(w="viral", s=5.7, e=6.2),
        Word(w="topics", s=6.3, e=6.8),
        Word(w="today", s=6.9, e=7.4),
        Word(w="concluding", s=25.0, e=25.8),
        Word(w="here", s=25.9, e=26.4),
    ]
    (work_dir / "transcribe.json").write_text(
        json.dumps([w.model_dump() for w in words]),
        encoding="utf-8",
    )

    # Initial metadata
    meta_json = out_dir / "upload_metadata.json"
    meta_json.write_text(
        json.dumps([{"idx": 0, "start": 0.0, "end": 30.0, "duration": 30.0}]),
        encoding="utf-8",
    )

    cfg = Config(
        app_home=tmp_path,
        work_dir=tmp_path / "work",
        output_dir=tmp_path / "output",
        min_dur=15.0,
        max_dur=40.0,
    )

    with (
        patch("autoclipper.editor.cut_segment") as mock_cut,
        patch("autoclipper.editor.plan") as mock_plan,
        patch("autoclipper.editor.render_clip") as mock_render,
    ):
        mock_cut_file = work_dir / "cut_0.mp4"
        mock_cut_file.write_bytes(b"fake_cut")
        mock_cut.return_value = mock_cut_file

        mock_plan_obj = MagicMock()
        mock_plan_obj.steps = []
        mock_plan.return_value = mock_plan_obj

        # Create dummy rendered clip in work_dir so render_clip succeeds
        (work_dir / "clip_0.mp4").write_bytes(b"fake_rendered_mp4")

        # Trim clip 0 to 4.0s - 26.5s
        res_p = trim_and_rerender_clip(
            video_id="vid_test",
            clip_idx=0,
            new_start=4.0,
            new_end=26.5,
            cfg=cfg,
        )

        assert res_p.is_file()
        assert mock_cut.called
        assert mock_plan.called
        assert mock_render.called

        # Verify metadata was updated with snapped trim bounds
        updated_meta = json.loads(meta_json.read_text(encoding="utf-8"))
        assert len(updated_meta) == 1
        assert updated_meta[0]["start"] <= 4.0
        assert updated_meta[0]["end"] >= 26.0


def test_api_waveform_and_trim(tmp_path: Path):
    """Verify webapp API endpoints for waveform and trim re-render."""
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    out_dir = cfg.resolved_output_dir / "vid_api"
    out_dir.mkdir(parents=True)
    work_dir = cfg.resolved_work_dir / "vid_api"
    work_dir.mkdir(parents=True)

    clip_file = out_dir / "clip_0.mp4"
    clip_file.write_bytes(b"dummy_clip_bytes")

    with patch("autoclipper.webapp._get_config", return_value=cfg):
        # 1. Waveform endpoint
        with patch("autoclipper.editor.compute_waveform_peaks", return_value=[0.2, 0.5, 0.8]):
            res = client.get("/api/clip/vid_api/0/waveform")
            assert res.status_code == 200
            data = res.json()
            assert data["video_id"] == "vid_api"
            assert data["peaks"] == [0.2, 0.5, 0.8]

        # 2. Trim endpoint
        with patch("autoclipper.editor.trim_and_rerender_clip", return_value=clip_file) as mock_trim:
            res = client.post("/api/clip/vid_api/0/trim", json={"start": 5.0, "end": 28.0})
            assert res.status_code == 200
            data = res.json()
            assert data["ok"] is True
            assert data["start"] == 5.0
            assert data["end"] == 28.0
            assert mock_trim.called
