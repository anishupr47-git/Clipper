"""Unit tests for inline caption editing, persistence, undo/reset, and final render appearance.

Governed by PLAN.md §4.3 and Phase 3 Task 3.2.
AC: edited text appears in the final render; undo/reset works.
"""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from autoclipper.config import Config
from autoclipper.editor import (
    get_clip_words,
    reset_caption_edits,
    save_caption_edits,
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


def test_save_and_get_caption_edits(tmp_path: Path):
    """Verify saving caption edits persists changes and marks is_edited=True."""
    work_dir = tmp_path / "work" / "vid_edit"
    work_dir.mkdir(parents=True)

    # Initial transcript
    orig_words = [Word(w="Original", s=1.0, e=1.5), Word(w="Text", s=1.6, e=2.0)]
    (work_dir / "transcribe.json").write_text(
        json.dumps([w.model_dump() for w in orig_words]),
        encoding="utf-8",
    )

    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")

    # Initially, original words are loaded
    loaded, is_edited = get_clip_words("vid_edit", 0, cfg=cfg)
    assert len(loaded) == 2
    assert loaded[0].w == "Original"
    assert is_edited is False

    # Save edited words
    edited_words = [
        Word(w="Corrected", s=1.0, e=1.5),
        Word(w="Subtitles", s=1.6, e=2.0),
    ]
    edit_file = save_caption_edits("vid_edit", 0, edited_words, cfg=cfg)
    assert edit_file.is_file()

    # Now get_clip_words returns the edited words
    loaded_after, is_edited_after = get_clip_words("vid_edit", 0, cfg=cfg)
    assert len(loaded_after) == 2
    assert loaded_after[0].w == "Corrected"
    assert loaded_after[1].w == "Subtitles"
    assert is_edited_after is True


def test_reset_caption_edits_undo(tmp_path: Path):
    """AC: undo/reset works."""
    work_dir = tmp_path / "work" / "vid_undo"
    work_dir.mkdir(parents=True)

    orig_words = [Word(w="KeepMe", s=0.0, e=1.0)]
    (work_dir / "transcribe.json").write_text(
        json.dumps([w.model_dump() for w in orig_words]),
        encoding="utf-8",
    )

    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")

    # Save edits
    save_caption_edits("vid_undo", 0, [Word(w="TemporaryTypo", s=0.0, e=1.0)], cfg=cfg)
    assert (work_dir / "caption_edits_0.json").is_file()

    # Perform Reset / Undo
    restored_words = reset_caption_edits("vid_undo", 0, cfg=cfg)
    assert len(restored_words) == 1
    assert restored_words[0].w == "KeepMe"
    assert not (work_dir / "caption_edits_0.json").exists()

    loaded, is_edited = get_clip_words("vid_undo", 0, cfg=cfg)
    assert loaded[0].w == "KeepMe"
    assert is_edited is False


def test_edited_text_appears_in_final_render(tmp_path: Path):
    """AC: edited text appears in the final render."""
    work_dir = tmp_path / "work" / "vid_render"
    work_dir.mkdir(parents=True)
    out_dir = tmp_path / "output" / "vid_render"
    out_dir.mkdir(parents=True)

    (work_dir / "source_vid_render.mp4").write_bytes(b"dummy_source")

    # Original transcript has a typo: "Noodlez"
    orig_words = [
        Word(w="Eating", s=2.0, e=2.5),
        Word(w="Noodlez", s=2.6, e=3.2),
        Word(w="today", s=3.3, e=4.0),
        Word(w="always", s=20.0, e=20.5),
    ]
    (work_dir / "transcribe.json").write_text(
        json.dumps([w.model_dump() for w in orig_words]),
        encoding="utf-8",
    )

    cfg = Config(
        app_home=tmp_path,
        work_dir=tmp_path / "work",
        output_dir=tmp_path / "output",
        min_dur=15.0,
        max_dur=40.0,
    )

    # User fixes typo: "Noodlez" -> "Noodles"
    fixed_words = [
        Word(w="Eating", s=2.0, e=2.5),
        Word(w="Noodles", s=2.6, e=3.2),
        Word(w="today", s=3.3, e=4.0),
        Word(w="always", s=20.0, e=20.5),
    ]
    save_caption_edits("vid_render", 0, fixed_words, cfg=cfg)

    with (
        patch("autoclipper.editor.cut_segment") as mock_cut,
        patch("autoclipper.editor.plan") as mock_plan,
        patch("autoclipper.editor.render_clip") as mock_render,
    ):
        mock_cut.return_value = work_dir / "cut_0.mp4"
        mock_plan_obj = MagicMock()
        mock_plan_obj.steps = []
        mock_plan.return_value = mock_plan_obj
        (work_dir / "clip_0.mp4").write_bytes(b"dummy_clip")

        trim_and_rerender_clip(
            video_id="vid_render",
            clip_idx=0,
            new_start=2.0,
            new_end=22.0,
            cfg=cfg,
        )

        assert mock_render.called
        # Check generated .ass subtitle file contains "Noodles" and NOT "Noodlez"
        ass_path = work_dir / "captions_0.ass"
        assert ass_path.is_file()
        ass_content = ass_path.read_text(encoding="utf-8")
        assert "Noodles" in ass_content
        assert "Noodlez" not in ass_content


def test_caption_api_endpoints(tmp_path: Path):
    """Verify GET, POST, and RESET caption API endpoints."""
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    work_dir = cfg.resolved_work_dir / "vid_cap_api"
    work_dir.mkdir(parents=True)
    out_dir = cfg.resolved_output_dir / "vid_cap_api"
    out_dir.mkdir(parents=True)

    words = [Word(w="Hello", s=0.0, e=1.0), Word(w="World", s=1.1, e=2.0)]
    (work_dir / "transcribe.json").write_text(json.dumps([w.model_dump() for w in words]), encoding="utf-8")
    (out_dir / "clip_0.mp4").write_bytes(b"clip")

    with patch("autoclipper.webapp._get_config", return_value=cfg):
        # 1. GET captions
        res_get = client.get("/api/clip/vid_cap_api/0/captions")
        assert res_get.status_code == 200
        data_get = res_get.json()
        assert data_get["is_edited"] is False
        assert len(data_get["words"]) == 2

        # 2. POST save captions
        with patch("autoclipper.editor.trim_and_rerender_clip", return_value=out_dir / "clip_0.mp4"):
            res_post = client.post(
                "/api/clip/vid_cap_api/0/captions",
                json={
                    "words": [
                        {"w": "Hello", "s": 0.0, "e": 1.0},
                        {"w": "Universe", "s": 1.1, "e": 2.0},
                    ]
                },
            )
            assert res_post.status_code == 200
            assert res_post.json()["ok"] is True

        # Check saved
        res_get2 = client.get("/api/clip/vid_cap_api/0/captions")
        assert res_get2.json()["is_edited"] is True
        assert res_get2.json()["words"][1]["w"] == "Universe"

        # 3. POST reset captions
        with patch("autoclipper.editor.trim_and_rerender_clip", return_value=out_dir / "clip_0.mp4"):
            res_reset = client.post("/api/clip/vid_cap_api/0/captions/reset")
            assert res_reset.status_code == 200
            assert res_reset.json()["ok"] is True

        # Check reset
        res_get3 = client.get("/api/clip/vid_cap_api/0/captions")
        assert res_get3.json()["is_edited"] is False
        assert res_get3.json()["words"][1]["w"] == "World"
