"""Unit tests verifying documentation completeness, link integrity, and legal compliance.

Governed by V3_PLAN.md Phase 6, Task 6.4.
"""

from pathlib import Path
import re
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_required_documentation_files_exist():
    """Verify all core documentation and legal files are present."""
    required_files = [
        "README.md",
        "docs/PRIVACY.md",
        "docs/COPYRIGHT.md",
        "docs/BENCHMARKS.md",
        "docs/TROUBLESHOOTING.md",
        "docs/DOCKER.md",
        "docs/ARCHITECTURE.md",
        "docs/PROGRESS.md",
        "docs/AUDIT.md",
    ]
    for rel_path in required_files:
        full_path = REPO_ROOT / rel_path
        assert full_path.exists(), f"Required documentation file missing: {rel_path}"
        assert full_path.stat().st_size > 100, f"Documentation file {rel_path} is unexpectedly empty"


def test_privacy_guarantee_content():
    """Verify PRIVACY.md explicitly guarantees 100% local operation and zero telemetry."""
    privacy_file = REPO_ROOT / "docs" / "PRIVACY.md"
    content = privacy_file.read_text(encoding="utf-8")

    assert "100% Local" in content
    assert "Zero Telemetry" in content
    assert "Zero Cloud APIs" in content
    assert "127.0.0.1" in content


def test_copyright_and_licensing_content():
    """Verify COPYRIGHT.md covers Fair Use, attribution, and dependency licenses."""
    copyright_file = REPO_ROOT / "docs" / "COPYRIGHT.md"
    content = copyright_file.read_text(encoding="utf-8")

    assert "Fair Use" in content
    assert "upload_metadata.json" in content
    assert "MIT License" in content
    assert "Montserrat Font" in content
    assert "OpenCV" in content
    assert "yt-dlp" in content


def test_benchmarks_hardware_tiers():
    """Verify BENCHMARKS.md specifies real performance figures across all 4 hardware tiers."""
    benchmarks_file = REPO_ROOT / "docs" / "BENCHMARKS.md"
    content = benchmarks_file.read_text(encoding="utf-8")

    assert "Tier 1: Enthusiast GPU" in content
    assert "Tier 2: Mid-Range GPU" in content
    assert "Tier 3: Entry GPU" in content
    assert "Tier 4: CPU-Only Fallback" in content
    assert "hit@3 Rate" in content


def test_troubleshooting_doctor_coverage():
    """Verify TROUBLESHOOTING.md provides remedies matching doctor check diagnostics."""
    troubleshooting_file = REPO_ROOT / "docs" / "TROUBLESHOOTING.md"
    content = troubleshooting_file.read_text(encoding="utf-8")

    assert "autoclipper doctor" in content
    assert "check_python_version" in content
    assert "check_ffmpeg" in content
    assert "check_cuda" in content
    assert "check_ollama" in content
    assert "check_deno" in content
    assert "check_disk_space" in content


def test_readme_relative_links():
    """Verify all internal markdown links in README.md point to actual existing files."""
    readme_file = REPO_ROOT / "README.md"
    content = readme_file.read_text(encoding="utf-8")

    # Match markdown links: [text](path)
    links = re.findall(r"\[.*?\]\((?!http|#)(.*?)\)", content)
    for link in links:
        # Strip anchor if any
        target = link.split("#")[0]
        if target:
            target_path = REPO_ROOT / target
            assert target_path.exists(), f"Broken relative link in README.md: {link} -> {target_path}"
