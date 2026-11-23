import pytest
from fastapi.testclient import TestClient

from autoclipper.webapp import SESSION_TOKEN, app

client = TestClient(app)


def test_valid_host_accepted():
    res = client.get("/", headers={"Host": "localhost:8000"})
    assert res.status_code == 200
    assert "session-token" in res.text

    res2 = client.get("/", headers={"Host": "127.0.0.1:8000"})
    assert res2.status_code == 200


def test_invalid_host_rejected_403():
    res = client.get("/", headers={"Host": "attacker.com"})
    assert res.status_code == 403
    assert res.json()["detail"] == "Invalid Host header"


def test_invalid_origin_rejected_403():
    res = client.get("/", headers={"Origin": "https://malicious-site.com"})
    assert res.status_code == 403
    assert res.json()["detail"] == "Cross-origin requests forbidden"


def test_valid_origin_accepted():
    res = client.get("/", headers={"Origin": "http://127.0.0.1:8000"})
    assert res.status_code == 200


def test_session_token_validation():
    # Bad session token rejected on mutating request
    res_bad = client.post(
        "/api/preset/import",
        json={"preset_data": {"name": "test"}},
        headers={"X-Session-Token": "invalid_fake_token"},
    )
    assert res_bad.status_code == 403
    assert res_bad.json()["detail"] == "Invalid session token"

    # Good session token accepted
    res_good = client.get("/api/presets", headers={"X-Session-Token": SESSION_TOKEN})
    assert res_good.status_code == 200
