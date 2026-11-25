"""Unit tests for autoclipper.config module."""

from pathlib import Path

import pytest

from autoclipper.config import Config, load_config


def test_default_config():
    cfg = Config()
    assert cfg.model == "qwen2.5:14b"
    assert cfg.num_ctx == 8192
    assert cfg.min_dur == 25.0
    assert cfg.max_dur == 40.0
    assert cfg.top_n == 3
    assert cfg.whisper_model == "large-v3-turbo"
    assert cfg.min_free_gb == 15.0
    assert cfg.keep_source is False
    assert cfg.fps == 30.0
    assert cfg.PROMPT_VERSION == "v1"
    assert cfg.SCHEMA_VERSION == "1"


def test_load_config_from_yaml(tmp_path: Path):
    yaml_file = tmp_path / "custom_config.yaml"
    yaml_file.write_text(
        """
model: "test-model:7b"
min_dur: 30.0
max_dur: 50.0
top_n: 5
min_free_gb: 20.0
keep_source: false
""",
        encoding="utf-8",
    )
    cfg = load_config(yaml_file)
    assert cfg.model == "test-model:7b"
    assert cfg.min_dur == 30.0
    assert cfg.max_dur == 50.0
    assert cfg.top_n == 5
    assert cfg.min_free_gb == 20.0
    assert cfg.keep_source is False
    # unchanged defaults
    assert cfg.num_ctx == 8192


def test_env_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text("model: 'from-yaml:14b'\n", encoding="utf-8")
    monkeypatch.setenv("AUTOCLIPPER_MODEL", "from-env:14b")
    monkeypatch.setenv("AUTOCLIPPER_TOP_N", "10")

    cfg = load_config(yaml_file)
    assert cfg.model == "from-env:14b"
    assert cfg.top_n == 10


def test_directory_resolution(tmp_path: Path):
    cfg = Config(app_home=tmp_path, work_dir=Path("custom_work"))
    resolved_work = cfg.resolved_work_dir
    assert resolved_work == (tmp_path / "custom_work").resolve()


def test_config_version_and_migration():
    from autoclipper.config import migrate_config_dict

    legacy_v1 = {
        "ollama_model": "mistral:7b",
        "fast_mode": True,
        "caption_style": "karaoke_yellow",
        "min_dur": 20.0,
        "max_dur": 35.0,
    }
    migrated, notices = migrate_config_dict(legacy_v1)
    assert migrated["config_version"] == 2
    assert migrated["model"] == "qwen2.5:0.5b"
    assert "ollama_model" not in migrated
    assert migrated["caption_style"] == "karaoke"
    assert len(notices) >= 3


def test_config_validation_errors(tmp_path: Path):
    from autoclipper.config import ConfigValidationError, load_config

    # min_dur > max_dur
    bad_dur = tmp_path / "bad_dur.yaml"
    bad_dur.write_text("min_dur: 50.0\nmax_dur: 30.0\n", encoding="utf-8")
    with pytest.raises(ConfigValidationError) as exc_info:
        load_config(bad_dur)
    assert "cannot be greater than max_dur" in str(exc_info.value)

    # Invalid aspect ratio
    bad_aspect = tmp_path / "bad_aspect.yaml"
    bad_aspect.write_text("aspect_ratio: '21:9'\n", encoding="utf-8")
    with pytest.raises(ConfigValidationError) as exc_info:
        load_config(bad_aspect)
    assert "Invalid aspect_ratio" in str(exc_info.value)

    # Invalid zoom intensity
    bad_zoom = tmp_path / "bad_zoom.yaml"
    bad_zoom.write_text("zoom_intensity: 'extreme'\n", encoding="utf-8")
    with pytest.raises(ConfigValidationError) as exc_info:
        load_config(bad_zoom)
    assert "Invalid zoom_intensity" in str(exc_info.value)

