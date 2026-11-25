"""Path jail, Windows device/reserved-name guards, and fstat TOCTOU checks (SECURITY.md F1, F2, F4, PV6)."""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path
from typing import IO

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class PathSecurityError(ValueError):
    """Raised when a path violates containment, device, symlink, or naming rules."""


# Threat F2: Windows MS-DOS device names are silently redirected by Win32 APIs regardless of extension.
_WINDOWS_RESERVED_STEMS = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def _validate_part(part: str) -> list[str]:
    """Validate raw relative path component against UNC, ADS, device, and reserved-name tricks."""
    if not isinstance(part, str):
        part = str(part)

    # Threat F2: Null byte truncation attacks.
    if "\x00" in part:
        raise PathSecurityError("Null byte not allowed in path component")

    # Threat F2: UNC paths (\\server\share) and Windows device namespaces (\\?\, \\.\).
    if part.startswith("\\\\") or part.startswith("//") or part.startswith("/") or part.startswith("\\"):
        raise PathSecurityError(f"Absolute, UNC, or device path disallowed: {part!r}")

    # Threat F2: Drive prefixes (C:) and NTFS Alternate Data Streams (file.mp4:stream).
    if ":" in part:
        raise PathSecurityError(f"Colon / ADS / drive prefix disallowed: {part!r}")

    segments = [seg for seg in re.split(r"[\\/]+", part) if seg != ""]
    if not segments:
        raise PathSecurityError("Empty path component disallowed")

    for seg in segments:
        if seg in (".", ".."):
            # Explicit dot-segment check blocks equal-to-root ('.') and traversal ('..') upfront.
            raise PathSecurityError(f"Relative dot segment {seg!r} disallowed in safe_join")

        # Threat F2: Windows silently strips trailing spaces and dots, enabling extension/collision bypasses.
        if seg.endswith(".") or seg.endswith(" "):
            raise PathSecurityError(f"Trailing dot or space disallowed in segment: {seg!r}")

        stem = seg.split(".", 1)[0].upper()
        if stem in _WINDOWS_RESERVED_STEMS:
            raise PathSecurityError(f"Reserved OS device name disallowed: {seg!r}")

    return segments


def _is_reparse_or_symlink(path: Path) -> bool:
    """Detect symlinks and Windows NTFS junctions/reparse points without following them."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    file_attrs = getattr(st, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    return bool(file_attrs & reparse_flag)


def safe_join(root: Path | str, *parts: str | Path, allow_root: bool = False) -> Path:
    """Resolve child path strictly inside root, blocking traversal, symlinks, and OS device names.

    Threat F1/F2: Prevents escaping workspace/work/output directories or opening Windows device nodes.
    """
    resolved_root = Path(root).resolve()
    if not parts:
        if allow_root:
            return resolved_root
        raise PathSecurityError("safe_join requires at least one relative child component")

    collected_segments: list[str] = []
    for p in parts:
        collected_segments.extend(_validate_part(str(p)))

    # Walk each segment before resolve() to catch symlinks/junctions inside the root tree.
    probe = resolved_root
    for seg in collected_segments:
        probe = probe / seg
        if probe.exists() or os.path.islink(probe):
            if _is_reparse_or_symlink(probe):
                raise PathSecurityError(f"Symlink or reparse point disallowed: {probe}")

    target = resolved_root.joinpath(*collected_segments).resolve()

    if not target.is_relative_to(resolved_root):
        raise PathSecurityError(f"Path traversal detected: {parts!r} escapes {resolved_root}")
    if not allow_root and target == resolved_root:
        raise PathSecurityError("Target path cannot equal root directory")

    return target


def verify_opened_file(file_obj: IO[bytes] | IO[str], expected_path: Path | str) -> None:
    """Verify an open file descriptor still matches expected_path (F4 TOCTOU check)."""
    expected = Path(expected_path)
    if _is_reparse_or_symlink(expected):
        raise PathSecurityError(f"Symlink target disallowed on open: {expected}")

    fd_stat = os.fstat(file_obj.fileno())
    path_stat = os.lstat(expected)
    if stat.S_ISLNK(path_stat.st_mode):
        raise PathSecurityError(f"Symlink opened unexpectedly: {expected}")

    if fd_stat.st_ino and path_stat.st_ino and (
        fd_stat.st_ino != path_stat.st_ino or fd_stat.st_dev != path_stat.st_dev
    ):
        raise PathSecurityError(f"File changed between path check and open: {expected}")


def ensure_user_only_dir(path: Path | str) -> Path:
    """Create directory with restrictive user-only permissions (0700 on Unix)."""
    p = Path(path).resolve()
    p.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p, 0o700)
    except OSError:
        pass
    return p


def resolve_video_dir(base_dir: Path | str, video_id: str) -> Path:
    """Validate video_id against ^[A-Za-z0-9_-]{1,64}$ and join safely inside base_dir (H3)."""
    from fastapi import HTTPException

    if not isinstance(video_id, str) or not _VIDEO_ID_RE.fullmatch(video_id):
        raise HTTPException(400, "Invalid video_id format")
    try:
        return safe_join(base_dir, video_id)
    except PathSecurityError as exc:
        raise HTTPException(400, "Invalid video_id path") from exc
