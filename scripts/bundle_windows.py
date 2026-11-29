"""Windows portable bundle creator for AutoClipper (Task 6.1).

Builds a self-contained, clean distribution directory and .zip archive
suitable for zero-install extraction on a clean Windows machine.
"""

import argparse
import hashlib
import json
import os
import shutil
import zipfile
from pathlib import Path
from typing import Any

EXCLUDE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "work",
    "output",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".user_uploaded",
    "dist",
    "build",
}

EXCLUDE_EXTS = {
    ".pyc",
    ".pyo",
    ".pyd",
    ".mp4",
    ".wav",
    ".mkv",
    ".avi",
    ".log",
}

REQUIRED_ENTRIES = [
    "launch.bat",
    "pyproject.toml",
    "config.yaml",
    "README.md",
    "src",
    "data",
    "assets",
    "docs",
]


def sha256_file(filepath: Path) -> str:
    """Compute SHA-256 checksum of a file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def build_portable_bundle(
    source_root: Path,
    dist_dir: Path,
    version: str = "1.0.0",
) -> Path:
    """Package AutoClipper into a portable Windows zip archive."""
    source_root = Path(source_root).resolve()
    dist_dir = Path(dist_dir).resolve()
    dist_dir.mkdir(parents=True, exist_ok=True)

    bundle_name = f"autoclipper-v{version}-windows-portable"
    target_dir = dist_dir / bundle_name

    if target_dir.exists():
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    manifest_files: dict[str, str] = {}

    for entry in REQUIRED_ENTRIES:
        src_path = source_root / entry
        dest_path = target_dir / entry

        if not src_path.exists():
            continue

        if src_path.is_file():
            shutil.copy2(src_path, dest_path)
            manifest_files[entry] = sha256_file(dest_path)
        elif src_path.is_dir():
            for root_str, dirs, files in os.walk(src_path):
                root = Path(root_str)
                # Filter out excluded directories in-place
                dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
                rel_root = root.relative_to(source_root)
                dest_root = target_dir / rel_root
                dest_root.mkdir(parents=True, exist_ok=True)

                for f in files:
                    if Path(f).suffix.lower() in EXCLUDE_EXTS:
                        continue
                    f_src = root / f
                    f_dest = dest_root / f
                    shutil.copy2(f_src, f_dest)
                    rel_key = str(f_dest.relative_to(target_dir)).replace("\\", "/")
                    manifest_files[rel_key] = sha256_file(f_dest)

    # Write manifest
    manifest_data = {
        "project": "AutoClipper",
        "version": version,
        "platform": "windows-x86_64",
        "files_count": len(manifest_files),
        "files": manifest_files,
    }
    manifest_path = target_dir / "bundle_manifest.json"
    manifest_path.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")

    # Zip target_dir
    zip_path = dist_dir / f"{bundle_name}.zip"
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in target_dir.rglob("*"):
            if file.is_file():
                zf.write(file, file.relative_to(dist_dir))

    return zip_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build AutoClipper Windows portable bundle.")
    parser.add_argument("--version", default="1.0.0", help="Release version tag")
    parser.add_argument("--dist", default="dist", help="Output distribution folder")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    zip_out = build_portable_bundle(root, Path(args.dist), version=args.version)
    print(f"[OK] Portable bundle built successfully: {zip_out}")
