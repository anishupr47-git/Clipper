"""Unit tests for manual crop reframe override engine and web endpoints (Task 3.6)."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from autoclipper.config import Config
from autoclipper.editor import (
    get_reframe_override,
    reframe_and_rerender_clip,
    reset_reframe_override,
    save_reframe_override,
)
from autoclipper.models import FramePlan
from autoclipper.webapp import app as webapp


def test_save_and_get_reframe_override(tmp_path: Path):
    cfg = Config(work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    video_id = "test_vid_reframe"

    # Initially None
    assert get_reframe_override(video_id, 0, cfg=cfg) is None

    # Save override
    saved_p = save_reframe_override(video_id, 0, cx=0.35, mode="TRACK", cfg=cfg)
    assert saved_p.is_file()
    data = json.loads(saved_p.read_text(encoding="utf-8"))
    assert data["cx"] == 0.35
    assert data["mode"] == "TRACK"

    # Get override
    ov = get_reframe_override(video_id, 0, cfg=cfg)
    assert ov is not None
    assert ov["cx"] == 0.35

    # Reset override
    assert reset_reframe_override(video_id, 0, cfg=cfg) is True
    assert get_reframe_override(video_id, 0, cfg=cfg) is None
    assert reset_reframe_override(video_id, 0, cfg=cfg) is False


def test_reframe_and_rerender_clip(tmp_path: Path):
    video_id = "test_rerender"
    cfg = Config(work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    work_dir = cfg.resolved_work_dir / video_id
    work_dir.mkdir(parents=True, exist_ok=True)

    fake_cut = work_dir / "cut_0.mp4"
    fake_cut.write_bytes(b"dummy_cut")

    dummy_plan = FramePlan(
        fps=30.0,
        mode=["BLUR", "BLUR"],
        cx=[0.5, 0.5],
        faces=[[], []],
    )

    with (
        patch("autoclipper.editor.plan", return_value=dummy_plan) as mock_plan,
        patch("autoclipper.editor.render_clip") as mock_render,
    ):
        mock_render.side_effect = lambda **kwargs: Path(kwargs["out_path"]).write_bytes(b"dummy_clip")

        out_file = reframe_and_rerender_clip(
            video_id=video_id,
            clip_idx=0,
            cx=0.25,
            mode="TRACK",
            cfg=cfg,
        )

        assert out_file.is_file()
        assert out_file.parent == cfg.resolved_output_dir / video_id
        mock_plan.assert_called_once()
        mock_render.assert_called_once()
        _, render_kwargs = mock_render.call_args
        assert render_kwargs["crop_center_x"] == 0.25
        plan_passed = render_kwargs["plan"]
        assert plan_passed.cx == [0.25, 0.25]
        assert plan_passed.mode == ["TRACK", "TRACK"]


def test_webapp_reframe_endpoints(tmp_path: Path):
    from autoclipper.webapp import issue_bootstrap_otp as _issue_otp
    client = TestClient(webapp, base_url="http://127.0.0.1:8000")
    _boot = client.post("/api/session/bootstrap", json={"otp": _issue_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(_boot.cookies)
    client.headers.update({"X-CSRF-Token": _boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})
    video_id = "test_api_reframe"
    cfg = Config(work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    work_dir = cfg.resolved_work_dir / video_id
    work_dir.mkdir(parents=True, exist_ok=True)
    fake_cut = work_dir / "cut_0.mp4"
    fake_cut.write_bytes(b"cut_bytes")

    with (
        patch("autoclipper.webapp._get_config", return_value=cfg),
        patch("autoclipper.editor.cut_segment", return_value=fake_cut),
        patch("autoclipper.editor.plan", return_value=MagicMock(cx=[0.5], mode=["BLUR"])),
        patch("autoclipper.editor.render_clip") as mock_render,
    ):
        mock_render.side_effect = lambda **kwargs: Path(kwargs["out_path"]).write_bytes(b"clip_bytes")

        # GET initial
        res = client.get(f"/api/clip/{video_id}/0/reframe")
        assert res.status_code == 200
        assert res.json()["has_override"] is False

        # POST reframe
        post_res = client.post(f"/api/clip/{video_id}/0/reframe", json={"cx": 0.42, "mode": "TRACK"})
        assert post_res.status_code == 200
        assert post_res.json()["ok"] is True
        assert post_res.json()["cx"] == 0.42

        # Verify persisted via GET
        get_res2 = client.get(f"/api/clip/{video_id}/0/reframe")
        assert get_res2.status_code == 200
        assert get_res2.json()["has_override"] is True
        assert get_res2.json()["cx"] == 0.42

        # POST reset
        reset_res = client.post(f"/api/clip/{video_id}/0/reframe/reset")
        assert reset_res.status_code == 200
        assert reset_res.json()["ok"] is True

        # Verify reset
        get_res3 = client.get(f"/api/clip/{video_id}/0/reframe")
        assert get_res3.json()["has_override"] is False
