"""Unit tests for Framing JSON, POST /api/reframe fast-path endpoint, and housekeeping cuts preservation.

Governed by AutoClipper Framing, Fidelity and Problem Catalog (v3) §5, §6, §7, and §10 (Step 6).
"""

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from autoclipper.housekeeping import cleanup_after_render
from autoclipper.webapp import app

client = TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.fixture(autouse=True)
def _ensure_authed_session():
    from autoclipper.webapp import issue_bootstrap_otp
    boot = client.post("/api/session/bootstrap", json={"otp": issue_bootstrap_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(boot.cookies)
    client.headers.update({"X-CSRF-Token": boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})


def test_cleanup_after_render_preserves_cuts_when_keep_cuts_true(tmp_path: Path):
    work_dir = tmp_path / "work" / "stream_abc"
    work_dir.mkdir(parents=True)
    cut = work_dir / "cut_0.mp4"
    cut.write_bytes(b"cut media content")
    raw = work_dir / "temp.raw"
    raw.write_bytes(b"raw buffer")

    # cleanup_after_render with keep_cuts=True must keep cut_0.mp4
    freed = cleanup_after_render(work_dir, roots=[tmp_path], keep_source=True, keep_cuts=True)
    assert freed == len(b"raw buffer")
    assert cut.is_file(), "cut_0.mp4 must be preserved for surgical re-framing"
    assert not raw.is_file(), "raw buffers must still be cleaned"


@patch("autoclipper.editor.reframe_and_rerender_clip")
def test_post_api_reframe_fast_path(mock_reframe, tmp_path: Path):
    mock_reframe.return_value = tmp_path / "output" / "vid123" / "clip_0.mp4"

    payload = {
        "video_id": "vid123",
        "idx": 0,
        "mode": "FULL_FIT",
        "zoom": 1.0,
        "pan_x": 0.5,
        "pan_y": 0.45,
        "backdrop": "blur",
        "corner": "Auto",
        "apply_to_all": False,
    }

    response = client.post("/api/reframe", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["video_id"] == "vid123"
    assert data["idx"] == 0
    assert data["layout"] == "full_fit"
    assert "render_time_s" in data
    assert "framing" in data
    assert data["framing"]["mode"] == "FULL_FIT"
    assert data["framing"]["backdrop"] == "blur"
    assert data["warning"] is None


@patch("autoclipper.editor.reframe_and_rerender_clip")
def test_post_api_reframe_soft_image_warning(mock_reframe, tmp_path: Path):
    mock_reframe.return_value = tmp_path / "output" / "vid123" / "clip_0.mp4"

    # High zoom in fill mode -> effective upscale exceeds 1.0
    payload = {
        "video_id": "vid123",
        "idx": 0,
        "mode": "FILL",
        "layout": "fill",
        "zoom": 2.5,
        "pan_x": 0.5,
        "pan_y": 0.5,
    }

    response = client.post("/api/reframe", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["warning"] == "soft image"
    assert data["effective_upscale"] == 2.5


def test_post_api_reframe_missing_video_id():
    response = client.post("/api/reframe", json={"idx": 0})
    assert response.status_code == 400
