"""Unit tests for the Trend Scout REST API router.
"""
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from autoclipper.scout.api import scout_limiter
from autoclipper.webapp import SESSION_TOKEN, app

client = TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.fixture(autouse=True)
def _ensure_authed_session():
    from autoclipper.webapp import issue_bootstrap_otp
    boot = client.post("/api/session/bootstrap", json={"otp": issue_bootstrap_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(boot.cookies)
    client.headers.update({"X-CSRF-Token": boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})


def test_get_trends_endpoint():
    res = client.get("/api/scout/trends?platform=all&tab=top&limit=10")
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["tab"] == "top"
    assert len(data["items"]) >= 3
    # Check item schema
    first = data["items"][0]
    assert "platform" in first
    assert "channel_name" in first
    assert "velocity_score" in first
    assert "growth_ratio" in first
    assert "is_allowlisted" in first


def test_get_rising_trends_endpoint():
    res = client.get("/api/scout/trends?tab=rising")
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["tab"] == "rising"
    # All items returned must satisfy rising conditions
    for it in data["items"]:
        assert it["is_rising"] is True
        assert 100 <= it["current_viewers"] <= 2000
        assert it["growth_ratio"] >= 2.0


def test_get_vod_heatmap_endpoint():
    res = client.get("/api/scout/heatmap?broadcaster_id=mock_user_1")
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["broadcaster_id"] == "mock_user_1"
    assert data["offsets_count"] > 0
    assert len(data["peaks"]) >= 1
    p = data["peaks"][0]
    assert "center_s" in p
    assert "density" in p
    assert "suggested_start_s" in p
    assert "suggested_end_s" in p


def test_allowlist_endpoints():
    headers = {"x-session-token": SESSION_TOKEN}

    # Add channel
    res_add = client.post(
        "/api/scout/allowlist",
        json={"action": "add", "channel": "pokimane"},
        headers=headers,
    )
    assert res_add.status_code == 200
    assert "pokimane" in res_add.json()["channels"]

    # Get allowlist
    res_get = client.get("/api/scout/allowlist")
    assert res_get.status_code == 200
    assert "pokimane" in res_get.json()["channels"]

    # Remove channel
    res_del = client.post(
        "/api/scout/allowlist",
        json={"action": "remove", "channel": "pokimane"},
        headers=headers,
    )
    assert res_del.status_code == 200
    assert "pokimane" not in res_del.json()["channels"]


def test_outreach_template_endpoint():
    res = client.get("/api/scout/outreach_template?channel=Tarik&title=Ace%20on%20Ascent")
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert "Tarik" in data["message"]
    assert "Ace on Ascent" in data["message"]


def test_scout_rate_limiting():
    with patch.object(scout_limiter, "check", return_value=False):
        res = client.get(
            "/api/scout/trends",
            headers={"x-session-token": SESSION_TOKEN},
        )
        assert res.status_code == 429
        assert "Rate limit exceeded" in res.json()["detail"]
