"""Phase 1 negative & security tests: Auth, CSRF, Host/Origin/WS/SSE, API surface, DOM XSS, CSP."""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess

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
    """index.html must not contain .innerHTML, on*=, style=, googleapis, SESSION_TOKEN, or inline script/style."""
    h = INDEX_HTML.read_text(encoding="utf-8")
    assert ".innerHTML" not in h
    assert "googleapis" not in h
    assert "SESSION_TOKEN" not in h
    assert not re.search(r"\son[a-z]+\s*=", h, re.I)
    assert not re.search(r"\sstyle\s*=", h, re.I)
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
    assert "/api/session/csrf" in js

    for path in ("/", "/api/health", "/static/app.js", "/static/app.css"):
        res = client.get(path)
        assert res.status_code == 200, f"GET {path} returned {res.status_code}"
        csp = res.headers.get("content-security-policy", "")
        assert "default-src 'self'" in csp
        assert "script-src 'self'" in csp
        assert "style-src 'self'" in csp
        assert "base-uri 'none'" in csp
        assert "unsafe-inline" not in csp
        assert "fonts.googleapis.com" not in csp
        assert res.headers.get("x-content-type-options") == "nosniff"
        assert res.headers.get("x-frame-options") == "DENY"
        assert res.headers.get("referrer-policy") == "no-referrer"


def test_launch_bat_otp_bootstrap_and_fragment(client: TestClient, tmp_path: pathlib.Path):
    """C1: launch.bat reads & deletes data/.launch_otp and opens #otp=; bootstrap sets autoclipper_session."""
    from autoclipper.webapp import write_launch_otp_file

    bat = (REPO_ROOT / "launch.bat").read_text(encoding="utf-8")
    assert ".launch_otp" in bat
    assert "#otp=" in bat
    assert "?otp=" not in bat

    otp, otp_path = write_launch_otp_file(data_dir=tmp_path)
    assert otp_path.name == ".launch_otp"
    assert otp_path.read_text(encoding="utf-8").strip() == otp
    assert len(otp) >= 32

    boot = client.post("/api/session/bootstrap", json={"otp": otp}, headers={"Sec-Fetch-Site": "same-origin"})
    assert boot.status_code == 200
    assert "autoclipper_session" in boot.cookies
    set_cookie = boot.headers.get("set-cookie", "")
    assert "HttpOnly" in set_cookie
    assert "SameSite=strict" in set_cookie or "SameSite=Strict" in set_cookie


def test_session_csrf_recovery_endpoint(client: TestClient):
    """C1: GET /api/session/csrf recovers CSRF with valid cookie + same-origin, fails 403 otherwise."""
    from autoclipper.webapp import app

    # Fresh unauthenticated client without cookie -> 403
    anon_client = TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)
    r_no_cookie = anon_client.get("/api/session/csrf", headers={"Sec-Fetch-Site": "same-origin"})
    assert r_no_cookie.status_code == 403

    cookies, headers = _bootstrap_auth(client)
    # Valid cookie + same-origin -> 200 with matching csrf_token
    r_ok = client.get("/api/session/csrf", cookies=cookies, headers={"Sec-Fetch-Site": "same-origin"})
    assert r_ok.status_code == 200
    assert r_ok.json()["csrf_token"] == headers["X-CSRF-Token"]

    # Cross-site header -> 403 even with valid cookie
    r_cross = client.get("/api/session/csrf", cookies=cookies, headers={"Sec-Fetch-Site": "cross-site"})
    assert r_cross.status_code == 403


def test_middleware_enforces_json_checks_on_api_run_non_multipart(client: TestClient):
    """M2: Non-multipart POST /api/run must not bypass JSON Content-Type / depth / size enforcement."""
    cookies, headers = _bootstrap_auth(client)
    r_plain = client.post(
        "/api/run",
        content=b"not multipart",
        cookies=cookies,
        headers={**headers, "Content-Type": "text/plain"},
    )
    assert r_plain.status_code == 415


def test_all_untyped_payload_routes_reject_extra_fields_422(client: TestClient):
    """M2: All 15 strict Pydantic payload routes must reject unknown extra fields with 422."""
    cookies, headers = _bootstrap_auth(client)
    routes = [
        "/api/commands/parse",
        "/api/batch",
        "/api/publish/credentials",
        "/api/publish/credentials/test",
        "/api/accounts/disconnect",
        "/api/oauth/pkce/start",
        "/api/oauth/pkce/callback",
        "/api/publish/vid_m2/0/assist",
        "/api/clips/vid_m2/0/mark-posted",
        "/api/publish/confirm-token",
        "/api/publish/direct/vid_m2/0",
        "/api/schedules",
        "/api/consent/biometric",
        "/api/admin/wipe-all-data",
        "/api/admin/panic",
    ]
    from autoclipper import rate_limit

    for route in routes:
        rate_limit.reset_state()
        res = client.post(route, json={"unexpected_extra_m2": "boom"}, cookies=cookies, headers=headers)
        assert res.status_code == 422, f"{route} accepted unknown extra field (got {res.status_code}: {res.text})"


def test_oauth_pkce_callback_redacts_internal_errors(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """M2: api_oauth_pkce_callback must never leak raw exception text to clients."""
    cookies, headers = _bootstrap_auth(client)

    def _boom(**kwargs):
        raise RuntimeError("SECRET_PKCE_INTERNAL_DETAIL_XYZ")

    monkeypatch.setattr("autoclipper.api_publishers.exchange_pkce_code", _boom)
    res = client.post(
        "/api/oauth/pkce/callback",
        json={"code": "abc", "state": "xyz"},
        cookies=cookies,
        headers=headers,
    )
    assert res.status_code == 502
    body = res.json()
    assert body.get("error") == "oauth_callback_failed"
    assert body.get("request_id")
    assert "SECRET_PKCE_INTERNAL_DETAIL_XYZ" not in res.text


def _strip_js_comments_and_strings(src: str) -> str:
    """Replace JS comments and string/template literals with spaces while preserving newlines."""
    out: list[str] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if ch == "\\":
            i += 2
        elif ch == "/" and nxt == "/":
            i += 2
            while i < n and src[i] != "\n":
                i += 1
        elif ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (src[i] == "*" and src[i + 1] == "/"):
                if src[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
        elif ch in ("'", '"', "`"):
            quote = ch
            out.append(" ")
            i += 1
            while i < n:
                if src[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if src[i] == "\n":
                    out.append("\n")
                if src[i] == quote:
                    i += 1
                    break
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def test_app_js_valid_es_module_syntax_and_no_duplicate_top_level_decls(tmp_path: pathlib.Path):
    """app.js must be valid ES-module syntax (node --check) with zero duplicate top-level declarations."""
    mjs_path = tmp_path / "app.mjs"
    shutil.copyfile(APP_JS, mjs_path)

    proc = subprocess.run(
        ["node", "--check", str(mjs_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"node --check failed:\n{proc.stderr}"
    assert proc.stderr.strip() == "", f"node --check emitted stderr:\n{proc.stderr}"

    cleaned = _strip_js_comments_and_strings(APP_JS.read_text(encoding="utf-8"))
    decl_re = re.compile(r"^\s*(?:export\s+)?(?:(?:async\s+)?function\*?|const|let|class)\s+([A-Za-z_$][\w$]*)")
    seen: dict[str, int] = {}
    duplicates: list[tuple[str, int, int]] = []
    depth = 0
    for lineno, line in enumerate(cleaned.splitlines(), start=1):
        if depth == 0:
            m = decl_re.match(line)
            if m:
                name = m.group(1)
                if name in seen:
                    duplicates.append((name, seen[name], lineno))
                else:
                    seen[name] = lineno
        depth += line.count("{") - line.count("}")
    assert not duplicates, f"Duplicate top-level declarations in app.js: {duplicates}"


def test_app_js_executes_bootstrap_and_wires_actions_in_es_module_runtime(tmp_path: pathlib.Path):
    """Execute app.js as a real ES module in Node against an index.html DOM harness."""
    html = INDEX_HTML.read_text(encoding="utf-8")
    assert '<script type="module" src="/static/app.js">' in html

    html_ids = sorted(set(re.findall(r'\bid="([^"]+)"', html)))
    data_actions = sorted(set(re.findall(r'\bdata-action="([^"]+)"', html)))
    assert data_actions, "Expected data-action attributes in index.html"

    mjs_path = tmp_path / "app.mjs"
    shutil.copyfile(APP_JS, mjs_path)

    harness_path = tmp_path / "harness.mjs"
    harness_code = """
import { pathToFileURL } from 'node:url';

const HTML_IDS = __HTML_IDS__;
const DATA_ACTIONS = __DATA_ACTIONS__;

const fetchCalls = [];
const replaceStateCalls = [];

class MockElement {
  constructor(tagName = 'div', id = '') {
    this.tagName = tagName.toUpperCase();
    this.id = id;
    this.className = '';
    this.style = {};
    this.dataset = {};
    this.children = [];
    this.listeners = {};
    this.value = '';
    this.checked = false;
    this.textContent = '';
    this.files = [];
    this.hidden = false;
    this.disabled = false;
    this._classes = new Set();
    this.classList = {
      add: (...cls) => cls.forEach((c) => this._classes.add(c)),
      remove: (...cls) => cls.forEach((c) => this._classes.delete(c)),
      contains: (c) => this._classes.has(c),
    };
    Object.defineProperty(this, 'innerHTML', {
      get: () => '',
      set: () => {
        throw new Error('Forbidden .innerHTML assignment detected');
      },
    });
  }
  addEventListener(type, fn) {
    if (!this.listeners[type]) this.listeners[type] = [];
    this.listeners[type].push(fn);
  }
  replaceChildren(...nodes) {
    this.children = [...nodes];
  }
  appendChild(node) {
    this.children.push(node);
    return node;
  }
  querySelectorAll() {
    return [];
  }
  querySelector() {
    return new MockElement('div');
  }
}

const elementsById = new Map();
for (const id of HTML_IDS) {
  elementsById.set(id, new MockElement('div', id));
}

const tplEl = elementsById.get('clip-card-template') || new MockElement('template', 'clip-card-template');
tplEl.content = {
  cloneNode: () => ({
    querySelectorAll: () => [],
    querySelector: () => new MockElement('div'),
  }),
};
elementsById.set('clip-card-template', tplEl);

const actionElements = DATA_ACTIONS.map((action) => {
  const el = new MockElement('button');
  el.dataset.action = action;
  return el;
});

const windowObj = {
  location: { hash: '#otp=unit-test-otp-token' },
  addEventListener: () => {},
  scrollTo: () => {},
  fetch: async (input, init = {}) => {
    const url = typeof input === 'string' ? input : (input && input.url) || '';
    fetchCalls.push({ url, init });
    if (url === '/api/run') {
      return {
        ok: false,
        status: 403,
        json: async () => ({ detail: 'mocked' }),
      };
    }
    return {
      ok: true,
      status: 200,
      json: async () => ({ csrf_token: 'csrf-from-bootstrap' }),
    };
  },
};

const historyObj = {
  replaceState: (state, title, url) => {
    replaceStateCalls.push({ state, title, url });
    windowObj.location.hash = '';
  },
};

globalThis.window = windowObj;
globalThis.history = historyObj;
globalThis.fetch = windowObj.fetch;
globalThis.FormData = class FormData {
  constructor() {
    this._fields = new Map();
  }
  append(k, v) {
    this._fields.set(k, typeof v === 'object' && v !== null ? v : String(v));
  }
  has(k) {
    return this._fields.has(k);
  }
  get(k) {
    return this._fields.get(k);
  }
};
globalThis.Headers = class Headers {
  constructor(init = {}) {
    this._map = new Map(Object.entries(init || {}));
  }
  has(k) {
    return this._map.has(k);
  }
  set(k, v) {
    this._map.set(k, v);
  }
};
globalThis.document = {
  readyState: 'complete',
  getElementById: (id) => {
    if (!elementsById.has(id)) {
      elementsById.set(id, new MockElement('div', id));
    }
    return elementsById.get(id);
  },
  createElement: (tag) => new MockElement(tag),
  querySelectorAll: (selector) => {
    if (selector === '[data-action]') return actionElements;
    return [];
  },
  addEventListener: () => {},
};

await import(pathToFileURL(__MJS_PATH__).href);
await new Promise((r) => setTimeout(r, 20));

const bootstrapCall = fetchCalls.find((c) => c.url === '/api/session/bootstrap');
if (!bootstrapCall) {
  throw new Error('Expected /api/session/bootstrap fetch call on module load');
}
if (bootstrapCall.init.method !== 'POST' || bootstrapCall.init.credentials !== 'same-origin') {
  throw new Error('Invalid bootstrap fetch options: ' + JSON.stringify(bootstrapCall.init));
}
const parsedBody = JSON.parse(bootstrapCall.init.body || '{}');
if (parsedBody.otp !== 'unit-test-otp-token') {
  throw new Error('Unexpected OTP payload: ' + JSON.stringify(parsedBody));
}
if (replaceStateCalls.length === 0 || windowObj.location.hash !== '') {
  throw new Error('Expected history.replaceState to clear #otp= hash');
}

const grid = elementsById.get('clips-grid');
if (!grid || grid.children.length !== 3) {
  throw new Error('Expected createClipCards(3) to populate 3 clip cards');
}

const missingActions = actionElements
  .filter((el) => !el.listeners.click || el.listeners.click.length === 0)
  .map((el) => el.dataset.action);
if (missingActions.length > 0) {
  throw new Error('Unwired data-action handlers: ' + JSON.stringify(missingActions));
}

// Exercise #rights-attested DOM element + startPipeline FormData wiring
if (!HTML_IDS.includes('rights-attested')) {
  throw new Error('Expected #rights-attested in index.html');
}
const rightsEl = elementsById.get('rights-attested');
if (rightsEl.checked !== false) {
  throw new Error('Expected #rights-attested to default to unchecked');
}
const startBtn = actionElements.find((el) => el.dataset.action === 'startPipeline');
if (!startBtn) {
  throw new Error('Expected startPipeline action button');
}
elementsById.get('source-url').value = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ';
elementsById.get('channel-id').value = 'UC_ES_TEST';
rightsEl.checked = false;
await startBtn.listeners.click[0]();
const runCallFalse = [...fetchCalls].reverse().find((c) => c.url === '/api/run');
if (!runCallFalse || !(runCallFalse.init.body instanceof globalThis.FormData)) {
  throw new Error('Expected startPipeline to POST FormData to /api/run');
}
if (runCallFalse.init.body.get('rights_attested') !== 'false') {
  throw new Error('Expected rights_attested=false when unchecked, got: ' + runCallFalse.init.body.get('rights_attested'));
}

rightsEl.checked = true;
await startBtn.listeners.click[0]();
const runCallTrue = [...fetchCalls].reverse().find((c) => c.url === '/api/run');
if (!runCallTrue || runCallTrue.init.body.get('rights_attested') !== 'true') {
  throw new Error('Expected rights_attested=true when checked, got: ' + (runCallTrue && runCallTrue.init.body.get('rights_attested')));
}

// Simulate drag-and-drop when fileInput.files stays empty ([]), stale URL is present, and rights_attested=false
const fileInputEl = elementsById.get('file-input');
Object.defineProperty(fileInputEl, 'files', {
  get: () => [],
  set: () => {
    throw new TypeError('Cannot assign to read-only files property');
  },
  configurable: true,
});
const dropZoneEl = elementsById.get('upload-zone');
if (!dropZoneEl.listeners.drop || dropZoneEl.listeners.drop.length === 0) {
  throw new Error('Expected drop listener on #upload-zone');
}
elementsById.get('source-url').value = 'https://www.youtube.com/watch?v=staleUrl123';
rightsEl.checked = false;
const mockFile = { name: 'clip.mp4', size: 12999999 };
dropZoneEl.listeners.drop[0]({
  preventDefault: () => {},
  dataTransfer: { files: [mockFile] },
});

const callsBeforeDropRun = fetchCalls.length;
await startBtn.listeners.click[0]();
const runCallDrop = fetchCalls.slice(callsBeforeDropRun).find((c) => c.url === '/api/run');
if (!runCallDrop || !(runCallDrop.init.body instanceof globalThis.FormData)) {
  throw new Error('Expected startPipeline after drop to POST FormData to /api/run');
}
const droppedFile = runCallDrop.init.body.get('file');
if (!droppedFile || droppedFile.name !== 'clip.mp4') {
  throw new Error('Expected FormData file to contain dropped mockFile, got: ' + JSON.stringify(droppedFile));
}
if (runCallDrop.init.body.get('source') || runCallDrop.init.body.get('url') || runCallDrop.init.body.get('source_url')) {
  throw new Error('Expected stale URL to be omitted when file is uploaded');
}

// On 403 error response from /api/run, #btn-cancel must be hidden (hidden / .is-hidden, zero inline style=) and #btn-start re-enabled
const btnCancelEl = elementsById.get('btn-cancel');
const btnStartEl = elementsById.get('btn-start');
const cancelHiddenCleanly = (btnCancelEl.hidden === true || btnCancelEl.classList.contains('is-hidden')) &&
  (!btnCancelEl.style || !btnCancelEl.style.display);
if (!cancelHiddenCleanly) {
  throw new Error(
    'Expected #btn-cancel to be hidden via hidden/.is-hidden with zero inline style=, got hidden=' +
    btnCancelEl.hidden + ' classes=' + JSON.stringify([...btnCancelEl._classes]) + ' style=' + JSON.stringify(btnCancelEl.style)
  );
}
if (btnStartEl.disabled !== false) {
  throw new Error('Expected #btn-start to be re-enabled on 403 error');
}

console.log(JSON.stringify({
  ok: true,
  bootstrapCalls: fetchCalls.length,
  cards: grid.children.length,
  wiredActions: actionElements.length,
}));
"""
    harness_code = (
        harness_code.replace("__HTML_IDS__", json.dumps(html_ids))
        .replace("__DATA_ACTIONS__", json.dumps(data_actions))
        .replace("__MJS_PATH__", json.dumps(str(mjs_path)))
    )
    harness_path.write_text(harness_code, encoding="utf-8")

    proc = subprocess.run(
        ["node", "--input-type=module", "-e", harness_path.read_text(encoding="utf-8")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"ES-module runtime failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result["ok"] is True
    assert result["cards"] == 3
    assert result["wiredActions"] == len(data_actions)
