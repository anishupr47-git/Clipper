"""Unit tests for Streamer Precision Re-render & Editing API (Task 5.6 & 5.7)."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from autoclipper.config import Config
from autoclipper.editor import get_reframe_override, reframe_and_rerender_clip, save_reframe_override
from autoclipper.streamer_framing import StreamerLayout
from autoclipper.webapp import app

client = TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.fixture(autouse=True)
def _ensure_authed_session():
    from autoclipper.webapp import issue_bootstrap_otp
    boot = client.post("/api/session/bootstrap", json={"otp": issue_bootstrap_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(boot.cookies)
    client.headers.update({"X-CSRF-Token": boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})


def test_save_and_get_precision_reframe_override(tmp_path: Path):
    cfg = Config(app_home=tmp_path, work_dir=Path("work"), output_dir=Path("output"))
    save_reframe_override(
        video_id="vid_test_streamer",
        clip_idx=0,
        cx=0.45,
        cy=0.60,
        zoom=1.25,
        layout="dual_stack",
        split_ratio=0.40,
        mode="TRACK",
        cfg=cfg,
    )
    override = get_reframe_override("vid_test_streamer", 0, cfg=cfg)
    assert override is not None
    assert override["cx"] == 0.45
    assert override["cy"] == 0.60
    assert override["zoom"] == 1.25
    assert override["layout"] == "dual_stack"
    assert override["split_ratio"] == 0.40


@patch("autoclipper.editor.render_clip")
@patch("autoclipper.editor.plan")
@patch("shutil.copy2")
def test_reframe_and_rerender_dual_stack(mock_copy, mock_plan, mock_render, tmp_path: Path):
    cfg = Config(app_home=tmp_path, work_dir=Path("work"), output_dir=Path("output"))
    work_dir = cfg.resolved_work_dir / "vid123"
    work_dir.mkdir(parents=True, exist_ok=True)
    cut_file = work_dir / "cut_0.mp4"
    cut_file.write_bytes(b"dummy")

    mock_plan_inst = MagicMock()
    mock_plan_inst.cx = [0.5]
    mock_plan_inst.mode = ["TRACK"]
    mock_plan.return_value = mock_plan_inst

    reframe_and_rerender_clip(
        video_id="vid123",
        clip_idx=0,
        cx=0.55,
        cy=0.50,
        zoom=1.5,
        layout="dual_stack",
        split_ratio=0.35,
        cfg=cfg,
    )

    assert mock_render.called
    kwargs = mock_render.call_args[1]
    assert kwargs["crop_center_x"] == 0.55
    streamer_cfg = kwargs.get("streamer_config")
    assert streamer_cfg is not None
    assert streamer_cfg.layout == StreamerLayout.DUAL_STACK
    assert streamer_cfg.zoom == 1.5
    assert streamer_cfg.split_ratio == 0.35


@patch("autoclipper.editor.reframe_and_rerender_clip")
def test_webapp_precision_reframe_api(mock_reframe, tmp_path: Path):
    mock_reframe.return_value = tmp_path / "output" / "vid99" / "clip_0.mp4"

    payload = {
        "cx": 0.65,
        "cy": 0.50,
        "zoom": 1.2,
        "layout": "full_fit",
        "split_ratio": 0.35,
        "mode": "STREAMER",
    }
    response = client.post("/api/clip/vid99/0/reframe", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["cx"] == 0.65
    assert data["layout"] == "full_fit"
    assert data["zoom"] == 1.2
