from fastapi.testclient import TestClient

from autoclipper.webapp import app

client = TestClient(app, base_url="http://127.0.0.1:8000")


def test_webapp_index_contains_fix_gear_ui_components():
    res = client.get("/")
    assert res.status_code == 200
    html = res.text

    js_res = client.get("/static/app.js")
    assert js_res.status_code == 200
    app_js = js_res.text
    ui_bundle = html + "\n" + app_js

    # Security: no token leaked in DOM; ES module bootstrap script loaded
    assert '<meta name="session-token"' not in html
    assert "window.SESSION_TOKEN =" not in html
    assert '<script type="module" src="/static/app.js"></script>' in html

    # Header Link Accounts button
    assert 'id="btn-accounts"' in html
    assert "Link Accounts" in html

    # Connected Accounts Modal & Token Setup Manual (inline handlers moved to app.js for CSP)
    assert 'id="accounts-modal"' in html
    assert 'id="token-guide-content"' in html
    assert "toggleTokenGuide" in app_js
    assert 'id="guide-tab-yt"' in html
    assert 'id="guide-pane-zero"' in html
    assert 'id="input-yt-token"' in html
    assert 'id="input-tt-token"' in html
    assert 'id="input-ig-token"' in html
    assert 'id="input-x-token"' in html
    assert "saveAccountsCredentials" in app_js
    assert "testAccountConnection" in app_js

    # Manual Crop Tool UI
    for marker in (
        "clip-crop-box",
        "crop-ratio-cover",
        "crop-ratio-contain",
        "crop-ratio-11",
        "crop-ratio-45",
        "crop-ratio-custom",
        "crop-overlay-wrap",
        "crop-box-element",
        "applyCropFraming",
        "resetCrop",
        "Safe Zone Guides",
        "clip-banner-box",
        "banner-movable-wrapper",
        "banner-preview-img",
        "banner-style-pill",
        "banner-style-yellow",
        "banner-style-glow",
        "banner-style-clean",
        "applyBannerOverlay",
        "Assisted Upload (1-Click)",
        "executeAssistedUpload",
    ):
        assert marker in ui_bundle, f"Missing UI marker: {marker}"

    assert 'id="toast-pill"' in html
