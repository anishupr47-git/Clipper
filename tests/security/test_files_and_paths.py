"""Negative & invariant tests for safe_join, Windows path rules, and fstat verification (F1, F2, F4)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from autoclipper.security.paths import PathSecurityError, ensure_user_only_dir, safe_join, verify_opened_file


def test_safe_join_blocks_traversal_and_equal_root(tmp_path: Path):
    """F1: Reject .., equal-to-root, and mixed-case escapes."""
    root = tmp_path / "WorkDir"
    root.mkdir()

    # Valid child works
    ok = safe_join(root, "jobs", "clip.mp4")
    assert ok == (root / "jobs" / "clip.mp4").resolve()

    # Equal-to-root rejected by default (must resolve strictly inside root)
    with pytest.raises((ValueError, PathSecurityError)):
        safe_join(root, ".")
    with pytest.raises((ValueError, PathSecurityError)):
        safe_join(root)

    # Traversal attacks rejected
    for bad in ("..", "../WorkDir2/file.mp4", "..\\system32\\cmd.exe", "a/../../b", "/etc/passwd"):
        with pytest.raises((ValueError, PathSecurityError)):
            safe_join(root, bad)


@pytest.mark.parametrize(
    "bad_part",
    [
        r"\\evil-server\share\payload.mp4",
        "//evil-server/share/payload.mp4",
        r"\\?\C:\Windows\win.ini",
        r"\\.\PhysicalDrive0",
        "video.mp4:Zone.Identifier",
        "C:/Windows/win.ini",
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "com9.txt",
        "LPT1",
        "lpt5.mp4",
        "clip.mp4 ",
        "clip.mp4.",
        "bad\x00name.mp4",
    ],
)
def test_safe_join_blocks_windows_and_device_paths(tmp_path: Path, bad_part: str):
    """F2: Reject UNC, device paths, ADS colons, reserved names, trailing dots/spaces, and null bytes."""
    with pytest.raises((ValueError, PathSecurityError)):
        safe_join(tmp_path, bad_part)


def test_safe_join_blocks_symlinks(tmp_path: Path):
    """F2: Reject symlinks/junctions inside or pointing outside root."""
    root = tmp_path / "root"
    outside = tmp_path / "outside.txt"
    root.mkdir()
    outside.write_text("secret", encoding="utf-8")

    link_path = root / "escape.txt"
    try:
        os.symlink(outside, link_path)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation requires developer mode or privileges on this host")

    with pytest.raises((ValueError, PathSecurityError)):
        safe_join(root, "escape.txt")


def test_safe_join_blocks_reparse_point_mocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """F2: Reparse points / Windows NTFS junctions are blocked even if unprivileged OS blocks symlink()."""
    root = tmp_path / "root"
    root.mkdir()
    junction = root / "junction_dir"
    junction.mkdir()

    monkeypatch.setattr("autoclipper.security.paths._is_reparse_or_symlink", lambda p: p.name == "junction_dir")
    with pytest.raises(PathSecurityError, match="Symlink or reparse point"):
        safe_join(root, "junction_dir", "payload.mp4")


def test_verify_opened_file_and_user_only_dir(tmp_path: Path):
    """F4: Post-open fstat validation narrows check/use race and ensures user-only directory."""
    target_dir = ensure_user_only_dir(tmp_path / "vault")
    assert target_dir.is_dir()

    p = target_dir / "data.bin"
    p.write_bytes(b"hello")
    with open(p, "rb") as f:
        verify_opened_file(f, p)

    other = target_dir / "other.bin"
    other.write_bytes(b"world")
    with open(other, "rb") as f:
        with pytest.raises(PathSecurityError):
            verify_opened_file(f, p)
