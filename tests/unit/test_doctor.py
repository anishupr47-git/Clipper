"""Unit tests for autoclipper.doctor module."""

from pathlib import Path
from unittest.mock import patch
import pytest

from autoclipper.doctor import (
    check_python_version,
    check_disk_space,
    check_sources_yaml,
    check_assets,
    check_environment,
    diagnose,
)
from autoclipper.config import Config


def test_check_python_version():
    ok, msg = check_python_version()
    # Running under 3.12, should be True
    assert ok is True
    assert "3.1" in msg


def test_check_disk_space(tmp_path: Path):
    cfg = Config(min_free_gb=15.0)
    with patch("autoclipper.doctor.free_gb", return_value=25.0):
        ok, msg = check_disk_space(tmp_path, cfg)
        assert ok is True

    with patch("autoclipper.doctor.free_gb", return_value=5.0):
        ok, msg = check_disk_space(tmp_path, cfg)
        assert ok is False


def test_check_sources_yaml(tmp_path: Path):
    src_file = tmp_path / "sources.yaml"
    src_file.write_text(
        """
sources:
  - channel_id: UC123
    name: "Tester"
    license: own
    proof: "Owner"
""",
        encoding="utf-8",
    )
    ok, msg = check_sources_yaml(src_file)
    assert ok is True

    # Missing file
    missing = tmp_path / "nonexistent.yaml"
    ok, msg = check_sources_yaml(missing)
    assert ok is False


def test_check_assets_missing(tmp_path: Path):
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    ok, missing = check_assets(assets_dir)
    assert ok is False
    assert len(missing) > 0


def test_check_assets_present(tmp_path: Path):
    assets_dir = tmp_path / "assets"
    fonts = assets_dir / "fonts"
    fonts.mkdir(parents=True)
    font_file = fonts / "Montserrat-ExtraBold.ttf"
    font_file.write_bytes(b"dummy font")

    models = assets_dir / "models"
    models.mkdir(parents=True)
    model_file = models / "face_detection_yunet_2023mar.onnx"
    model_file.write_bytes(b"dummy model")

    ok, missing = check_assets(assets_dir, verify_hashes=False)
    assert ok is True
    assert len(missing) == 0


def test_check_environment_structure(tmp_path: Path):
    cfg = Config(app_home=tmp_path)
    res = check_environment(cfg)
    assert isinstance(res, dict)
    assert "python" in res
    assert "disk" in res
    assert "sources" in res
