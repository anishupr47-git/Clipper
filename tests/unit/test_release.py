"""Unit tests for the release packaging, SemVer validation, and checksum generation suite.

Governed by V3_PLAN.md Phase 6, Task 6.6.
"""

from pathlib import Path
import hashlib
import pytest

from scripts.release import (
    build_release_distribution,
    generate_sha256sums,
    get_pyproject_version,
    validate_semver,
    verify_release_readiness,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_validate_semver():
    """Verify semantic versioning validation adheres to SemVer 2.0.0."""
    valid_versions = [
        "0.1.0",
        "1.0.0",
        "1.0.0-rc1",
        "1.0.0-alpha.1",
        "2.3.4-beta.2+20261122",
        "10.20.30",
    ]
    for ver in valid_versions:
        assert validate_semver(ver) is True, f"Expected {ver} to be valid SemVer"

    invalid_versions = [
        "v1.0.0",  # leading 'v' not semver specification
        "1.0",
        "1.0.0.0",
        "release",
        "1.0.0-rc..1",
        "",
    ]
    for ver in invalid_versions:
        assert validate_semver(ver) is False, f"Expected {ver} to be invalid SemVer"


def test_get_pyproject_version():
    """Verify extracting version from pyproject.toml matches 1.0.0-rc1."""
    ver = get_pyproject_version(REPO_ROOT)
    assert ver == "1.0.0-rc1"
    assert validate_semver(ver) is True


def test_generate_sha256sums(tmp_path: Path):
    """Verify SHA256SUMS.txt format matches standard sha256sum output."""
    file1 = tmp_path / "artifact1.zip"
    file2 = tmp_path / "artifact2.whl"
    file1.write_bytes(b"artifact1_content_data")
    file2.write_bytes(b"artifact2_content_data")

    expected_hash1 = hashlib.sha256(b"artifact1_content_data").hexdigest()
    expected_hash2 = hashlib.sha256(b"artifact2_content_data").hexdigest()

    sums_path = generate_sha256sums(tmp_path)
    assert sums_path.exists()

    content = sums_path.read_text(encoding="utf-8")
    assert f"{expected_hash1}  artifact1.zip" in content
    assert f"{expected_hash2}  artifact2.whl" in content


def test_verify_release_readiness_pass():
    """Verify release readiness returns True on repository root without test suite execution."""
    ok, errors = verify_release_readiness(REPO_ROOT, run_tests=False)
    assert ok is True
    assert errors == []


def test_build_release_dry_run(tmp_path: Path):
    """Verify build_release_distribution executes dry run successfully without artifacts."""
    res = build_release_distribution(
        root_dir=REPO_ROOT,
        dist_dir=tmp_path / "dist",
        skip_tests=True,
        dry_run=True,
    )
    assert res["dry_run"] is True
    assert res["version"] == "1.0.0-rc1"
    assert res["readiness"] == "PASSED"
    assert res["artifacts"] == []
