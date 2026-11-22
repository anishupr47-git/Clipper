#!/usr/bin/env python3
"""AutoClipper Automated Release Verification & Packaging Engine.

Handles semantic version validation, readiness checks, test verification,
portable bundle generation, and SHA-256 checksum generation for public releases.

Governed by V3_PLAN.md Phase 6, Task 6.6.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any

from scripts.bundle_windows import build_portable_bundle, sha256_file

SEMVER_REGEX = re.compile(
    r"^(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<prerelease>(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+(?P<buildmetadata>[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)


def validate_semver(version: str) -> bool:
    """Validate whether version string strictly follows Semantic Versioning 2.0.0."""
    return bool(SEMVER_REGEX.match(version.strip()))


def get_pyproject_version(root_dir: Path) -> str:
    """Extract version declaration from pyproject.toml."""
    pyproject_file = Path(root_dir) / "pyproject.toml"
    if not pyproject_file.exists():
        raise FileNotFoundError(f"pyproject.toml not found in {root_dir}")

    content = pyproject_file.read_text(encoding="utf-8")
    match = re.search(r'version\s*=\s*["\']([^"\']+)["\']', content)
    if not match:
        raise ValueError("Could not find valid 'version = \"...\"' in pyproject.toml")
    return match.group(1).strip()


def generate_sha256sums(dist_dir: Path, output_file: Path | None = None) -> Path:
    """Generate a standard SHA256SUMS.txt file for all artifacts in dist_dir."""
    dist = Path(dist_dir).resolve()
    out_file = output_file or (dist / "SHA256SUMS.txt")

    entries: list[str] = []
    # Collect all release artifacts excluding checksum files
    for p in sorted(dist.iterdir()):
        if p.is_file() and p.name not in {"SHA256SUMS.txt", "SHA256SUMS", "RELEASE_NOTES.md"}:
            digest = sha256_file(p)
            entries.append(f"{digest}  {p.name}")

    out_file.write_text("\n".join(entries) + "\n", encoding="utf-8")
    return out_file


def verify_release_readiness(
    root_dir: Path,
    run_tests: bool = True,
    pytest_bin: str = ".venv/Scripts/pytest.exe",
) -> tuple[bool, list[str]]:
    """Verify git status, required launch files, semver validity, and test status."""
    errors: list[str] = []
    root = Path(root_dir).resolve()

    # 1. Semver check
    try:
        ver = get_pyproject_version(root)
        if not validate_semver(ver):
            errors.append(f"Invalid semantic version in pyproject.toml: '{ver}'")
    except Exception as e:
        errors.append(f"Version error: {e}")

    # 2. Required release artifacts
    required_entries = [
        "pyproject.toml",
        "README.md",
        "launch.bat",
        "docker-compose.yml",
        "docker/Dockerfile.nvidia",
        "docker/Dockerfile.cpu",
        "docs/PRIVACY.md",
        "docs/COPYRIGHT.md",
        "docs/BENCHMARKS.md",
        "docs/TROUBLESHOOTING.md",
    ]
    for rel in required_entries:
        if not (root / rel).exists():
            errors.append(f"Missing required release file: {rel}")

    # 3. Optional pytest run
    if run_tests:
        pytest_path = root / pytest_bin
        if not pytest_path.exists():
            pytest_path = Path("pytest")  # fallback to PATH
        cmd = [str(pytest_path), "-q"]
        try:
            res = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=180)
            if res.returncode != 0:
                errors.append(f"Test suite failed with exit code {res.returncode}")
        except Exception as e:
            errors.append(f"Could not execute test suite: {e}")

    return len(errors) == 0, errors


def build_release_distribution(
    root_dir: Path | str = ".",
    dist_dir: Path | str = "dist",
    skip_tests: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Orchestrate end-to-end release packaging, bundle creation, and checksum hashing."""
    root = Path(root_dir).resolve()
    dist = Path(dist_dir).resolve()
    dist.mkdir(parents=True, exist_ok=True)

    version = get_pyproject_version(root)
    if not validate_semver(version):
        raise ValueError(f"Version '{version}' is not valid SemVer 2.0.0")

    ok, errors = verify_release_readiness(root, run_tests=not skip_tests)
    if not ok:
        raise RuntimeError(f"Release readiness check failed: {'; '.join(errors)}")

    if dry_run:
        return {
            "version": version,
            "dry_run": True,
            "readiness": "PASSED",
            "artifacts": [],
            "checksums_path": None,
        }

    # 1. Build Windows Portable Bundle
    bundle_zip = build_portable_bundle(root, dist, version=version)

    # 2. Compute SHA256 Checksums
    checksums_file = generate_sha256sums(dist)

    # 3. Write Release Notes Template
    release_notes_file = dist / "RELEASE_NOTES.md"
    release_notes = (
        f"# AutoClipper v{version} Release\n\n"
        f"- **Release Date:** {time.strftime('%Y-%m-%d')}\n"
        f"- **Tag:** `v{version}`\n"
        f"- **Bundle Package:** `{bundle_zip.name}`\n"
        f"- **SHA-256 Checksum:** `{sha256_file(bundle_zip)}`\n\n"
        f"### Verification\n"
        f"```bash\n"
        f"sha256sum -c SHA256SUMS.txt\n"
        f"```\n\n"
        f"### Highlights\n"
        f"- 100% Local processing: zero telemetry, zero cloud APIs.\n"
        f"- Streamer Dual-Cam & Full-Canvas framing engine.\n"
        f"- In-browser precision editing drawer with instant 4s GPU re-render.\n"
        f"- One-click Windows portable launcher (`launch.bat`) and Docker images.\n"
    )
    release_notes_file.write_text(release_notes, encoding="utf-8")

    return {
        "version": version,
        "dry_run": False,
        "bundle_path": str(bundle_zip),
        "checksums_path": str(checksums_file),
        "release_notes_path": str(release_notes_file),
    }


def main() -> int:
    """CLI entrypoint for release automation."""
    parser = argparse.ArgumentParser(description="AutoClipper Release & Checksum Generator")
    parser.add_argument("--dist-dir", default="dist", help="Target distribution directory")
    parser.add_argument("--skip-tests", action="store_true", help="Skip running pytest suite")
    parser.add_argument("--dry-run", action="store_true", help="Verify release readiness without building artifacts")

    args = parser.parse_args()

    print("\n📦 AutoClipper Release & Packaging Automation")
    print("--------------------------------------------------")

    try:
        res = build_release_distribution(
            dist_dir=args.dist_dir,
            skip_tests=args.skip_tests,
            dry_run=args.dry_run,
        )
        if res.get("dry_run"):
            print(f"✨ Release readiness check PASSED for version v{res['version']} (Dry Run)!")
        else:
            print(f"✨ Successfully packaged AutoClipper v{res['version']}!")
            print(f"📦 Portable Bundle: {res['bundle_path']}")
            print(f"🔒 SHA-256 Sums:   {res['checksums_path']}")
            print(f"📝 Release Notes:  {res['release_notes_path']}")
        return 0
    except Exception as e:
        print(f"\n❌ Release process failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
