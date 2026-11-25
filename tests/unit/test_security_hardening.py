from fastapi.testclient import TestClient

from autoclipper.webapp import app, issue_bootstrap_otp

client = TestClient(app, base_url="http://127.0.0.1:8000")


def test_valid_host_accepted():
    res = client.get("/", headers={"Host": "localhost:8000"})
    assert res.status_code == 200
    assert "session-token" not in res.text

    res2 = client.get("/", headers={"Host": "127.0.0.1:8000"})
    assert res2.status_code == 200


def test_invalid_host_rejected_403():
    res = client.get("/", headers={"Host": "attacker.com"})
    assert res.status_code == 403
    assert res.json()["error"] == "Invalid Host header"


def test_invalid_origin_rejected_403():
    res = client.get("/", headers={"Origin": "https://malicious-site.com"})
    assert res.status_code == 403
    assert res.json()["error"] == "Cross-origin requests forbidden"


def test_valid_origin_accepted():
    res = client.get("/", headers={"Origin": "http://127.0.0.1:8000"})
    assert res.status_code == 200


def test_session_token_validation():
    # Unauthenticated request to protected endpoint rejected with 401
    res_unauth = client.post(
        "/api/preset/import",
        json={"preset_data": {"name": "test"}},
        headers={"X-Session-Token": "invalid_fake_token"},
    )
    assert res_unauth.status_code == 401

    # OTP bootstrap -> cookie + CSRF token accepted
    otp = issue_bootstrap_otp()
    boot = client.post("/api/session/bootstrap", json={"otp": otp}, headers={"Sec-Fetch-Site": "same-origin"})
    assert boot.status_code == 200
    csrf = boot.json()["csrf_token"]
    cookies = dict(boot.cookies)

    res_good = client.get("/api/presets", cookies=cookies, headers={"Sec-Fetch-Site": "same-origin"})
    assert res_good.status_code == 200

    res_bad_csrf = client.post(
        "/api/preset/import",
        json={"preset_data": {"name": "test"}},
        cookies=cookies,
        headers={"X-CSRF-Token": "wrong", "Sec-Fetch-Site": "same-origin"},
    )
    assert res_bad_csrf.status_code == 403
    assert csrf
