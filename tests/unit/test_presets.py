"""Unit tests for Brand Kits & Presets engine (Task 4.1)."""

from pathlib import Path

from fastapi.testclient import TestClient

from autoclipper.config import Config
from autoclipper.presets import (
    Preset,
    apply_preset_to_config,
    export_preset,
    get_preset,
    import_preset,
    load_presets,
)
from autoclipper.webapp import app as webapp


def test_load_built_in_presets():
    presets = load_presets()
    assert isinstance(presets, dict)
    assert "podcast" in presets
    assert "gaming" in presets
    assert "interview" in presets
    assert "lecture" in presets

    # Verify podcast preset attributes
    p = presets["podcast"]
    assert p.aspect_ratio == "9:16"
    assert p.caption_style == "yellow_impact"
    assert p.progress_bar is True
    assert p.progress_bar_color == "#e50914"

    # Verify lecture preset attributes
    lec = presets["lecture"]
    assert lec.aspect_ratio == "16:9"
    assert lec.caption_style == "minimal"
    assert lec.banner_style == "none"


def test_get_preset_by_name_and_fallback():
    p1 = get_preset("gaming")
    assert p1.name == "gaming"
    assert p1.zoom_intensity == "high"

    # Case insensitivity
    p2 = get_preset("INTERVIEW")
    assert p2.name == "interview"

    # Fallback for unknown
    p3 = get_preset("nonexistent_preset_xyz")
    assert p3.name in ("podcast", "gaming", "interview", "lecture")


def test_apply_preset_to_config(tmp_path: Path):
    cfg = Config(work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    assert cfg.zoom_intensity == "off"
    assert cfg.progress_bar is False

    preset = get_preset("gaming")
    updated_cfg = apply_preset_to_config(preset, cfg)

    assert updated_cfg.zoom_intensity == "high"
    assert updated_cfg.progress_bar is True
    assert updated_cfg.progress_bar_color == "#00ffcc"
    assert updated_cfg.enable_keyword_highlights is True
    assert updated_cfg.enable_emojis is True


def test_export_and_import_preset(tmp_path: Path):
    custom = Preset(
        name="custom_tech",
        label="Custom Tech Review",
        description="Clean 1:1 square preset for LinkedIn / Twitter",
        aspect_ratio="1:1",
        caption_style="minimal",
        progress_bar=True,
        progress_bar_color="#10b981",
    )

    out_file = tmp_path / "custom_tech.json"
    exported = export_preset(custom, out_file)
    assert exported.is_file()

    # Import into temporary presets folder
    imported_dir = tmp_path / "imported_presets"
    imported = import_preset(exported, target_dir=imported_dir)
    assert imported.name == "custom_tech"
    assert imported.aspect_ratio == "1:1"
    assert (imported_dir / "custom_tech.json").is_file()


def test_webapp_presets_endpoints():
    from autoclipper.webapp import issue_bootstrap_otp as _issue_otp
    client = TestClient(webapp, base_url="http://127.0.0.1:8000")
    _boot = client.post("/api/session/bootstrap", json={"otp": _issue_otp()}, headers={"Sec-Fetch-Site": "same-origin"})
    client.cookies.update(_boot.cookies)
    client.headers.update({"X-CSRF-Token": _boot.json()["csrf_token"], "Sec-Fetch-Site": "same-origin"})

    # 1. GET /api/presets
    res = client.get("/api/presets")
    assert res.status_code == 200
    data = res.json()
    assert "presets" in data
    names = [p["name"] for p in data["presets"]]
    assert "podcast" in names
    assert "gaming" in names

    # 2. GET /api/preset/podcast
    res_single = client.get("/api/preset/podcast")
    assert res_single.status_code == 200
    assert res_single.json()["name"] == "podcast"
    assert res_single.json()["caption_style"] == "yellow_impact"

    # 3. POST /api/preset/import
    payload = {
        "preset_data": {
            "name": "api_test_kit",
            "label": "API Test Brand Kit",
            "aspect_ratio": "4:5",
            "caption_style": "bold_neon",
        }
    }
    res_import = client.post("/api/preset/import", json=payload)
    assert res_import.status_code == 200
    assert res_import.json()["ok"] is True
    assert res_import.json()["preset"]["name"] == "api_test_kit"
