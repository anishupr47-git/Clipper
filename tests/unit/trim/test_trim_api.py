"""Unit tests for the non-destructive multi-segment Trim REST API.
"""
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from autoclipper import rate_limit
from autoclipper.trim.api import _SESSIONS
from autoclipper.webapp import SESSION_TOKEN, app

client = TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.fixture(autouse=True)
def _ensure_authed_session():
    from autoclipper.webapp import issue_bootstrap_otp
    boot = client.post("/api/session/bootstrap", json={"otp": issue_bootstrap_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(boot.cookies)
    client.headers.update({"X-CSRF-Token": boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})


@pytest.fixture(autouse=True)
def clean_state():
    _SESSIONS.clear()
    yield
    _SESSIONS.clear()


def test_session_rate_limiter_isolation():
    rate_limit.reset_state()
    for _ in range(rate_limit.WRITE_LIMIT):
        allowed, _ = rate_limit.check_tier_limit("tok_a", "WRITE")
        assert allowed is True
    allowed, retry = rate_limit.check_tier_limit("tok_a", "WRITE")
    assert allowed is False and retry >= 1

    allowed_b, _ = rate_limit.check_tier_limit("tok_b", "WRITE")
    assert allowed_b is True


def test_trim_api_session_lifecycle():
    headers = {"x-session-token": SESSION_TOKEN}

    # 1. Initialize session
    res = client.post(
        "/api/trim/session",
        json={"video_id": "vid_api_1", "clip_idx": 0, "source_duration_s": 100.0, "start_s": 10.0, "end_s": 70.0},
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["session"]["total_duration_s"] == 60.0
    assert len(data["session"]["segments"]) == 1

    # 2. Split segment at 35.0s
    res_split = client.post(
        "/api/trim/split",
        json={"video_id": "vid_api_1", "clip_idx": 0, "split_time_s": 35.0},
        headers=headers,
    )
    assert res_split.status_code == 200
    split_data = res_split.json()
    assert len(split_data["session"]["segments"]) == 2
    assert split_data["session"]["segments"][0]["source_end_s"] == 35.0
    assert split_data["session"]["segments"][1]["source_start_s"] == 35.0

    seg2_id = split_data["session"]["segments"][1]["segment_id"]

    # 3. Delete second segment
    res_del = client.post(
        "/api/trim/delete",
        json={"video_id": "vid_api_1", "clip_idx": 0, "segment_id": seg2_id},
        headers=headers,
    )
    assert res_del.status_code == 200
    del_data = res_del.json()
    assert len(del_data["session"]["segments"]) == 1
    assert del_data["session"]["total_duration_s"] == 25.0

    # 4. Undo deletion
    res_undo = client.post(
        "/api/trim/undo",
        json={"video_id": "vid_api_1", "clip_idx": 0},
        headers=headers,
    )
    assert res_undo.status_code == 200
    assert len(res_undo.json()["session"]["segments"]) == 2

    # 5. Redo deletion
    res_redo = client.post(
        "/api/trim/redo",
        json={"video_id": "vid_api_1", "clip_idx": 0},
        headers=headers,
    )
    assert res_redo.status_code == 200
    assert len(res_redo.json()["session"]["segments"]) == 1


def test_trim_api_delete_word():
    headers = {"x-session-token": SESSION_TOKEN}

    # Initialize 0 -> 40s
    client.post(
        "/api/trim/session",
        json={"video_id": "vid_word_1", "clip_idx": 0, "source_duration_s": 100.0, "start_s": 0.0, "end_s": 40.0},
        headers=headers,
    )

    # Word at [15.0 - 20.0] deleted via word click
    res = client.post(
        "/api/trim/delete_word",
        json={"video_id": "vid_word_1", "clip_idx": 0, "word_start_s": 15.0, "word_end_s": 20.0},
        headers=headers,
    )
    assert res.status_code == 200
    data = res.json()
    # Should now have 2 segments: [0.0 - 15.0] and [20.0 - 40.0]
    assert len(data["session"]["segments"]) == 2
    assert data["session"]["total_duration_s"] == 35.0


def test_trim_api_rate_limiting():
    with patch.object(rate_limit, "check_tier_limit", return_value=(False, 5)):
        res = client.post(
            "/api/trim/session",
            json={"video_id": "vid_burst", "clip_idx": 0, "source_duration_s": 60.0},
            headers={"x-session-token": SESSION_TOKEN},
        )
        assert res.status_code == 429
        assert "Rate limit exceeded" in res.json()["error"]
