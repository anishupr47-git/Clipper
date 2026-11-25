"""Phase 1 negative & security tests: Auth, CSRF, Host/Origin/WS/SSE, API surface, DOM XSS, CSP."""
from __future__ import annotations

import pathlib
import re

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
INDEX_HTML = REPO_ROOT / "src" / "autoclipper" / "templates" / "index.html"
APP_JS = REPO_ROOT / "src" / "autoclipper" / "static" / "app.js"
APP_CSS = REPO_ROOT / "src" / "autoclipper" / "static" / "app.css"


@pytest.fixture(scope="module")
def client():
    from autoclipper.webapp import app

    return TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)


def _bootstrap_auth(client: TestClient) -> tuple[dict[str, str], dict[str, str]]:
    """Issue a fresh one-time OTP, exchange it via /api/session/bootstrap, and return (cookies, headers)."""
    from autoclipper.webapp import issue_bootstrap_otp

    otp = issue_bootstrap_otp()
    res = client.post(
        "/api/session/bootstrap",
        json={"otp": otp},
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert res.status_code == 200, f"Bootstrap failed: {res.status_code} {res.text}"
    data = res.json()
    csrf_token = data["csrf_token"]
    cookies = dict(res.cookies)
    return cookies, {"X-CSRF-Token": csrf_token, "Sec-Fetch-Site": "same-origin"}


def test_unauthenticated_post_api_run_rejected(client: TestClient):
    """Missing/omitted token on POST /api/run must be rejected with 401 or 403."""
    res = client.post("/api/run", data={"source": "https://example.com/v.mp4"})
    assert res.status_code in (401, 403), f"Expected 401/403, got {res.status_code}"


def test_unauthenticated_get_api_jobs_rejected(client: TestClient):
    """Unauthenticated GET /api/jobs must be rejected with 401 or 403."""
    res = client.get("/api/jobs")
    assert res.status_code in (401, 403), f"Expected 401/403, got {res.status_code}"


def test_health_endpoint_unauthenticated_ok(client: TestClient):
    """GET /api/health remains accessible without auth."""
    res = client.get("/api/health")
    assert res.status_code == 200


def test_otp_bootstrap_one_time_and_cookie_flags(client: TestClient):
    """POST /api/session/bootstrap exchanges one-time OTP for HttpOnly SameSite=Strict cookie + CSRF token."""
    from autoclipper.webapp import issue_bootstrap_otp

    # Invalid OTP rejected
    bad = client.post("/api/session/bootstrap", json={"otp": "invalid-otp"})
    assert bad.status_code == 403

    otp = issue_bootstrap_otp()
    ok = client.post("/api/session/bootstrap", json={"otp": otp})
    assert ok.status_code == 200
    body = ok.json()
    assert body.get("csrf_token")
    set_cookie = ok.headers.get("set-cookie", "")
    assert "HttpOnly" in set_cookie
    assert "SameSite=strict" in set_cookie or "SameSite=Strict" in set_cookie
    assert "Path=/" in set_cookie

    # Replay of same OTP must fail
    replay = client.post("/api/session/bootstrap", json={"otp": otp})
    assert replay.status_code == 403


def test_csrf_required_on_mutations(client: TestClient):
    """Authenticated mutations without or with wrong X-CSRF-Token must fail with 403."""
    cookies, headers = _bootstrap_auth(client)

    # GET /api/jobs works with cookie
    res_get = client.get("/api/jobs", cookies=cookies)
    assert res_get.status_code == 200

    # POST without CSRF header fails
    res_no_csrf = client.post("/api/cancel/nonexistent", json={}, cookies=cookies)
    assert res_no_csrf.status_code == 403

    # POST with wrong CSRF header fails
    res_bad_csrf = client.post(
        "/api/cancel/nonexistent",
        json={},
        cookies=cookies,
        headers={"X-CSRF-Token": "wrong-token"},
    )
    assert res_bad_csrf.status_code == 403

    # POST with valid cookie + CSRF succeeds
    res_ok = client.post("/api/cancel/nonexistent", json={}, cookies=cookies, headers=headers)
    assert res_ok.status_code == 200


def test_host_origin_sec_fetch_site_and_no_cors(client: TestClient):
    """Bad Host, bad Origin, or Sec-Fetch-Site: cross-site returns 403; zero CORS/PNA headers."""
    r_host = client.get("/api/health", headers={"Host": "evil.com:8000"})
    assert r_host.status_code == 403

    r_port = client.get("/api/health", headers={"Host": "127.0.0.1:9999"})
    assert r_port.status_code == 403

    r_origin = client.get("/api/health", headers={"Origin": "https://evil.com"})
    assert r_origin.status_code == 403

    r_sfs = client.get("/api/health", headers={"Sec-Fetch-Site": "cross-site"})
    assert r_sfs.status_code == 403

    # Zero CORS / PNA headers on normal or preflight requests
    r_ok = client.get("/api/health", headers={"Origin": "http://127.0.0.1:8000", "Sec-Fetch-Site": "same-origin"})
    assert r_ok.status_code == 200
    lower_headers = {k.lower() for k in r_ok.headers.keys()}
    assert "access-control-allow-origin" not in lower_headers
    assert "access-control-allow-private-network" not in lower_headers


def test_ws_and_sse_bad_origin_rejected(client: TestClient):
    """N5: WebSocket upgrade and SSE with bad Origin are rejected."""
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises((WebSocketDisconnect, Exception)):
        with client.websocket_connect("/ws", headers={"Origin": "https://evil.com"}):
            pass

    r_sse = client.get(
        "/api/jobs",
        headers={"Accept": "text/event-stream", "Origin": "https://evil.com"},
    )
    assert r_sse.status_code == 403


def test_openapi_disabled_and_json_content_type_and_caps(client: TestClient):
    """OpenAPI disabled (404), non-JSON body on JSON endpoint -> 415, oversized/deep JSON rejected."""
    assert client.get("/openapi.json").status_code == 404
    assert client.get("/docs").status_code == 404

    cookies, headers = _bootstrap_auth(client)

    # Wrong Content-Type on JSON endpoint -> 415
    r_ct = client.post(
        "/api/trim/session",
        content=b"hello",
        cookies=cookies,
        headers={**headers, "Content-Type": "text/plain"},
    )
    assert r_ct.status_code == 415

    # Deep JSON (>32 levels) -> 400
    deep = "1"
    for _ in range(40):
        deep = f"[{deep}]"
    r_deep = client.post(
        "/api/trim/session",
        content=deep.encode("utf-8"),
        cookies=cookies,
        headers={**headers, "Content-Type": "application/json"},
    )
    assert r_deep.status_code == 400

    # Oversized JSON (>1 MiB) -> 413
    big = b'{"x":"' + (b"a" * (1_048_576 + 100)) + b'"}'
    r_big = client.post(
        "/api/trim/session",
        content=big,
        cookies=cookies,
        headers={**headers, "Content-Type": "application/json"},
    )
    assert r_big.status_code == 413


def test_global_exception_handler_no_leak(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """Unhandled exceptions return opaque {error, request_id} with zero raw exception/path leaks."""
    from autoclipper import webapp

    def _boom():
        raise RuntimeError("SECRET_INTERNAL_PATH C:\\secret\\db.sqlite")

    monkeypatch.setattr(webapp, "_get_config", _boom)
    cookies, _ = _bootstrap_auth(client)
    res = client.get("/api/meta/somevid", cookies=cookies)
    assert res.status_code == 500
    body = res.json()
    assert body.get("error") == "Internal server error"
    assert body.get("request_id")
    assert "SECRET_INTERNAL_PATH" not in res.text
    assert "db.sqlite" not in res.text


def test_pydantic_extra_forbid(client: TestClient):
    """Request Pydantic models and Config reject extra unknown fields."""
    from pydantic import ValidationError

    from autoclipper.config import Config

    with pytest.raises(ValidationError):
        Config(unknown_extra_field="boom")

    cookies, headers = _bootstrap_auth(client)
    r_extra = client.post(
        "/api/manual-clip",
        json={"source": "x.mp4", "start": 0.0, "end": 10.0, "unexpected_field": 123},
        cookies=cookies,
        headers=headers,
    )
    assert r_extra.status_code == 422


def test_index_html_no_xss_sinks_inline_handlers_or_googleapis():
    """index.html must not contain .innerHTML, on*=, googleapis, SESSION_TOKEN, or inline script/style."""
    h = INDEX_HTML.read_text(encoding="utf-8")
    assert ".innerHTML" not in h
    assert "googleapis" not in h
    assert "SESSION_TOKEN" not in h
    assert not re.search(r"\son[a-z]+\s*=", h, re.I)
    assert "<style" not in h.lower()
    assert "<img src=x onerror=alert(1)>" not in h


def test_static_assets_and_security_headers(client: TestClient):
    """Static app.js and app.css exist, are served, have no innerHTML, and responses carry CSP + security headers."""
    assert APP_JS.is_file(), "src/autoclipper/static/app.js missing"
    assert APP_CSS.is_file(), "src/autoclipper/static/app.css missing"

    js = APP_JS.read_text(encoding="utf-8")
    assert ".innerHTML" not in js
    assert "insertAdjacentHTML" not in js
    assert "document.write" not in js
    assert "window.SESSION_TOKEN" not in js
    assert "localStorage" not in js
    assert "sessionStorage" not in js
    assert "history.replaceState" in js
    assert "/api/session/bootstrap" in js

    for path in ("/", "/api/health", "/static/app.js", "/static/app.css"):
        res = client.get(path)
        assert res.status_code == 200, f"GET {path} returned {res.status_code}"
        csp = res.headers.get("content-security-policy", "")
        assert "default-src 'self'" in csp
        assert "script-src 'self'" in csp
        assert "unsafe-inline" not in csp
        assert "fonts.googleapis.com" not in csp
        assert res.headers.get("x-content-type-options") == "nosniff"
        assert res.headers.get("x-frame-options") == "DENY"
        assert res.headers.get("referrer-policy") == "no-referrer"
