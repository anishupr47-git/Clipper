"""Negative & security tests for Trim API transcript path containment (F1, F2)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autoclipper.config import Config
from autoclipper.trim.api import _SESSIONS
from autoclipper.trim.models import TimelineSegment


@pytest.fixture(scope="module")
def client():
    from autoclipper.webapp import app

    return TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def clean_sessions():
    _SESSIONS.clear()
    yield
    _SESSIONS.clear()


def _bootstrap_auth(client: TestClient) -> tuple[dict[str, str], dict[str, str]]:
    from autoclipper.webapp import issue_bootstrap_otp

    otp = issue_bootstrap_otp()
    res = client.post(
        "/api/session/bootstrap",
        json={"otp": otp},
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert res.status_code == 200
    return dict(res.cookies), {"X-CSRF-Token": res.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"}


def test_autotrim_rejects_traversal_video_id(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """F1: video_id containing path traversal must be rejected and never join raw transcripts/ path."""
    cookies, headers = _bootstrap_auth(client)
    evil_vid = "../../evil"
    _SESSIONS[f"{evil_vid}:0"] = type(
        "MockSession",
        (),
        {"segments": [TimelineSegment(segment_id="s1", source_start_s=0.0, source_end_s=10.0, order_idx=0)]},
    )()

    # Place a decoy file at transcripts/../../evil/words.json -> tmp_path/evil/words.json
    monkeypatch.chdir(tmp_path)
    evil_dir = tmp_path / "evil"
    evil_dir.mkdir(parents=True)
    (evil_dir / "words.json").write_text(json.dumps([{"word": "hi", "start": 1.0, "end": 1.2}]), encoding="utf-8")

    res = client.post(
        "/api/trim/autotrim",
        cookies=cookies,
        headers=headers,
        json={"video_id": evil_vid, "clip_idx": 0},
    )
    assert res.status_code in (400, 422), f"Expected 400/422 for traversal video_id, got {res.status_code}: {res.text}"


def test_autotrim_uses_safe_join_transcribe_json(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """F1: Valid video_id resolves work_dir/<video_id>/transcribe.json via safe_join."""
    cookies, headers = _bootstrap_auth(client)
    import autoclipper.config as cfg_mod

    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    monkeypatch.setattr(cfg_mod, "load_config", lambda: cfg)

    vid = "vid_safe_123"
    vid_dir = cfg.resolved_work_dir / vid
    vid_dir.mkdir(parents=True)
    (vid_dir / "transcribe.json").write_text(
        json.dumps([{"word": "um", "start": 2.0, "end": 2.3}, {"word": "ok", "start": 5.0, "end": 5.2}]),
        encoding="utf-8",
    )
    _SESSIONS[f"{vid}:0"] = type(
        "MockSession",
        (),
        {"segments": [TimelineSegment(segment_id="s1", source_start_s=0.0, source_end_s=10.0, order_idx=0)]},
    )()

    res = client.post(
        "/api/trim/autotrim",
        cookies=cookies,
        headers=headers,
        json={"video_id": vid, "clip_idx": 0},
    )
    assert res.status_code == 200, res.text
    assert res.json()["ok"] is True
