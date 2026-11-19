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
    assert cfg.keep_source is True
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
