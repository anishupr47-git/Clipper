import pytest
from fastapi.testclient import TestClient

from autoclipper.webapp import app

client = TestClient(app)


def test_webapp_index_contains_fix_gear_ui_components():
    res = client.get("/")
    assert res.status_code == 200
    html = res.text

    # Security Session Token injected
    assert '<meta name="session-token"' in html
    assert "window.SESSION_TOKEN =" in html

    # Header Link Accounts button
    assert 'id="btn-accounts"' in html
    assert "Link Accounts" in html

    # Connected Accounts Modal & Token Setup Manual
    assert 'id="accounts-modal"' in html
    assert 'id="token-guide-content"' in html
    assert "toggleTokenGuide()" in html
    assert 'id="guide-tab-yt"' in html
    assert 'id="guide-pane-zero"' in html
    assert 'id="input-yt-token"' in html
    assert 'id="input-tt-token"' in html
    assert 'id="input-ig-token"' in html
    assert 'id="input-x-token"' in html
    assert "saveAccountsCredentials()" in html
    assert "testAccountConnection('youtube')" in html

    # Manual Crop Tool UI
    assert "clip-crop-box" in html
    assert "crop-ratio-cover" in html
    assert "crop-ratio-contain" in html
    assert "crop-ratio-11" in html
    assert "crop-ratio-45" in html
    assert "crop-ratio-custom" in html
    assert "crop-overlay-wrap" in html
    assert "crop-box-element" in html
    assert "applyCropFraming" in html
    assert "resetCrop" in html
    assert "Safe Zone Guides" in html

    # Movable Banner Overlay UI
    assert "clip-banner-box" in html
    assert "banner-movable-wrapper" in html
    assert "banner-preview-img" in html
    assert "banner-style-pill" in html
    assert "banner-style-yellow" in html
    assert "banner-style-glow" in html
    assert "banner-style-clean" in html
    assert "applyBannerOverlay" in html

    # Assisted Manual Upload 1-Click Button & Toast Pill
    assert "Assisted Upload (1-Click)" in html
    assert "executeAssistedUpload" in html
    assert 'id="toast-pill"' in html
