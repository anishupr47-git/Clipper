"""Unit tests for Windows Portable Launcher & Packaging Utility (Task 6.1)."""

import json
import zipfile
from pathlib import Path

from scripts.bundle_windows import build_portable_bundle, sha256_file


def test_launch_bat_exists_and_contains_steps():
    launch_path = Path("launch.bat")
    assert launch_path.is_file(), "launch.bat must be present in the repository root"

    content = launch_path.read_text(encoding="utf-8")
    # Verify critical sequence
    assert "Checking Python environment" in content
    assert "uvicorn autoclipper.webapp:app" in content
    assert "autoclipper.cli doctor" in content
    assert "127.0.0.1:8000" in content
    assert "curl -s http://127.0.0.1:11434/api/tags" in content


def test_sha256_file(tmp_path: Path):
    sample = tmp_path / "sample.txt"
    sample.write_text("hello autoclipper", encoding="utf-8")
    digest = sha256_file(sample)
    assert len(digest) == 64
    assert isinstance(digest, str)


def test_build_portable_bundle_mocked(tmp_path: Path):
    source_root = tmp_path / "fake_repo"
    dist_dir = tmp_path / "dist"
    source_root.mkdir()

    # Create required files and directories
    (source_root / "launch.bat").write_text("@echo off\n", encoding="utf-8")
    (source_root / "pyproject.toml").write_text("[project]\nname='test'\n", encoding="utf-8")
    (source_root / "config.yaml").write_text("config_version: 2\n", encoding="utf-8")
    (source_root / "README.md").write_text("# Test\n", encoding="utf-8")
    (source_root / "src").mkdir()
    (source_root / "src" / "test.py").write_text("print('ok')\n", encoding="utf-8")
    (source_root / "data").mkdir()
    (source_root / "assets").mkdir()
    (source_root / "docs").mkdir()

    # Create transient files that must be excluded
    (source_root / "work").mkdir()
    (source_root / "work" / "temp.mp4").write_text("video_bytes", encoding="utf-8")
    (source_root / ".git").mkdir()
    (source_root / "src" / "test.pyc").write_text("bytecode", encoding="utf-8")

    zip_path = build_portable_bundle(source_root, dist_dir, version="1.0.0-test")
    assert zip_path.is_file()
    assert zip_path.name == "autoclipper-v1.0.0-test-windows-portable.zip"

    # Inspect zip contents
    with zipfile.ZipFile(zip_path, "r") as zf:
        namelist = zf.namelist()
        # Verify inclusions
        assert any("launch.bat" in n for n in namelist)
        assert any("pyproject.toml" in n for n in namelist)
        assert any("bundle_manifest.json" in n for n in namelist)
        # Verify exclusions
        assert not any("temp.mp4" in n for n in namelist)
        assert not any(".pyc" in n for n in namelist)
        assert not any(".git" in n for n in namelist)

        # Inspect manifest
        manifest_entry = [n for n in namelist if "bundle_manifest.json" in n][0]
        manifest_raw = zf.read(manifest_entry).decode("utf-8")
        manifest_data = json.loads(manifest_raw)
        assert manifest_data["version"] == "1.0.0-test"
        assert manifest_data["files_count"] >= 4
