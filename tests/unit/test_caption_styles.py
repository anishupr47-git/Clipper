"""Unit tests for data-driven caption style templates and surgical caption-only re-rendering.

Governed by PLAN.md §4.3 and Phase 3 Task 3.3.
AC: switching style re-renders captions only.
"""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from autoclipper.caption_styles import (
    CaptionStyle,
    get_caption_style,
    load_caption_styles,
)
from autoclipper.captions import generate_ass
from autoclipper.config import Config
from autoclipper.editor import rerender_clip_captions
from autoclipper.models import Word
from autoclipper.webapp import app

client = TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.fixture(autouse=True)
def _ensure_authed_session():
    from autoclipper.webapp import issue_bootstrap_otp
    boot = client.post("/api/session/bootstrap", json={"otp": issue_bootstrap_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(boot.cookies)
    client.headers.update({"X-CSRF-Token": boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})


def test_load_all_built_in_caption_styles():
    """Verify at least 5 built-in caption styles exist as data files and parse correctly."""
    styles = load_caption_styles()
    assert len(styles) >= 5, f"Expected at least 5 styles, found {len(styles)}"

    expected_names = {"karaoke", "minimal", "bold_neon", "yellow_impact", "news_lower3rd"}
    assert expected_names.issubset(set(styles.keys()))

    for name in expected_names:
        st = styles[name]
        assert isinstance(st, CaptionStyle)
        assert st.name == name
        assert st.font_name
        assert st.primary_color.startswith("&H")
        assert st.highlight_color.startswith("&H")
        assert "9:16" in st.safe_zones
        assert "16:9" in st.safe_zones


def test_caption_style_safe_zone_resolution():
    """Verify aspect-ratio safe zone and stacked-CTA margins."""
    st = get_caption_style("karaoke")

    # 9:16 standard
    mv, mh, fs = st.resolve_geometry("9:16", is_stacked=False)
    assert mv == 200
    assert mh == 40
    assert fs == 48

    # 9:16 stacked CTA (elevated bottom margin)
    mv_stacked, _, _ = st.resolve_geometry("9:16", is_stacked=True)
    assert mv_stacked > mv


def test_switching_style_changes_ass_formatting(tmp_path: Path):
    """Verify distinct caption templates generate distinct font and color ASS styles."""
    words = [Word(w="Viral", s=1.0, e=1.5), Word(w="Clip", s=1.6, e=2.0)]

    # 1. Karaoke style
    karaoke_file = tmp_path / "karaoke.ass"
    generate_ass(words, t0=0.0, out_path=karaoke_file, style="karaoke")
    karaoke_ass = karaoke_file.read_text(encoding="utf-8")

    # 2. Bold neon style
    neon_file = tmp_path / "neon.ass"
    generate_ass(words, t0=0.0, out_path=neon_file, style="bold_neon")
    neon_ass = neon_file.read_text(encoding="utf-8")

    # 3. Yellow impact style
    yellow_file = tmp_path / "yellow.ass"
    generate_ass(words, t0=0.0, out_path=yellow_file, style="yellow_impact")
    yellow_ass = yellow_file.read_text(encoding="utf-8")

    # Assert distinct color tags generated
    assert karaoke_ass != neon_ass
    assert neon_ass != yellow_ass

    # Neon should have cyan/magenta colors (&H00FFFF00, &H00FF00FF)
    assert "00FFFF00" in neon_ass
    assert "00FF00FF" in neon_ass

    # Yellow impact should have bright yellow (&H0000D4FF)
    assert "0000D4FF" in yellow_ass


def test_switching_style_rerenders_captions_only(tmp_path: Path):
    """AC: switching style re-renders captions only (does not re-cut video)."""
    work_dir = tmp_path / "work" / "vid_style"
    work_dir.mkdir(parents=True)
    out_dir = tmp_path / "output" / "vid_style"
    out_dir.mkdir(parents=True)

    # Pre-existing cut segment from earlier pipeline run
    cut_file = work_dir / "cut_0.mp4"
    cut_file.write_bytes(b"existing_cut_bytes")

    # Pre-existing transcript
    words = [Word(w="Awesome", s=0.5, e=1.0), Word(w="Moment", s=1.1, e=1.8)]
    (work_dir / "transcribe.json").write_text(json.dumps([w.model_dump() for w in words]), encoding="utf-8")

    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")

    with (
        patch("autoclipper.editor.cut_segment") as mock_cut,
        patch("autoclipper.editor.plan") as mock_plan,
        patch("autoclipper.editor.render_clip") as mock_render,
    ):
        mock_plan_obj = MagicMock()
        mock_plan_obj.steps = []
        mock_plan.return_value = mock_plan_obj
        (work_dir / "clip_0.mp4").write_bytes(b"rendered_clip_data")

        out_clip = rerender_clip_captions(
            video_id="vid_style",
            clip_idx=0,
            style_name="news_lower3rd",
            cfg=cfg,
        )

        assert out_clip.is_file()
        # CRITICAL AC: cut_segment was NOT called! Upstream stages were NOT re-run!
        assert not mock_cut.called, "cut_segment must not be called when switching caption styles"
        assert mock_render.called

        # Subtitle file was regenerated with the requested style
        ass_path = work_dir / "captions_0.ass"
        assert ass_path.is_file()
        ass_text = ass_path.read_text(encoding="utf-8")
        assert "Cap,Montserrat" in ass_text


def test_caption_style_api_endpoints(tmp_path: Path):
    """Verify /api/caption-styles and /api/clip/{video_id}/{idx}/style endpoints."""
    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    out_dir = cfg.resolved_output_dir / "vid_style_api"
    out_dir.mkdir(parents=True)
    (out_dir / "clip_0.mp4").write_bytes(b"clip")

    with patch("autoclipper.webapp._get_config", return_value=cfg):
        # 1. GET style catalog
        res_list = client.get("/api/caption-styles")
        assert res_list.status_code == 200
        styles_data = res_list.json()["styles"]
        assert len(styles_data) >= 5
        style_names = [s["name"] for s in styles_data]
        assert "karaoke" in style_names
        assert "bold_neon" in style_names

        # 2. POST style switch
        with patch("autoclipper.editor.rerender_clip_captions", return_value=out_dir / "clip_0.mp4") as mock_rerender:
            res_switch = client.post(
                "/api/clip/vid_style_api/0/style",
                json={"style": "bold_neon"},
            )
            assert res_switch.status_code == 200
            data = res_switch.json()
            assert data["ok"] is True
            assert data["style"] == "bold_neon"
            assert mock_rerender.called
