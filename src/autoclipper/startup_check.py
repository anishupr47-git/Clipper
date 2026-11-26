"""Runtime security self-check gate (OP1)."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import stat
import sys
from pathlib import Path
from typing import Any

from autoclipper import db as db_mod
from autoclipper.security.paths import ensure_user_only_dir

logger = logging.getLogger(__name__)

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


class StartupCheckError(RuntimeError):
    """Raised when a mandatory startup security invariant fails."""


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


_BUNDLED_BIN_DIRS = ("bin", "vendor", "tools", "assets/bin", "ffmpeg")
_BINARY_SUFFIXES = frozenset({".exe", ".dll", ".so", ".dylib"})


def _discover_bundled_binaries(root: Path) -> list[Path]:
    found: list[Path] = []
    for rel_dir in _BUNDLED_BIN_DIRS:
        cand_dir = root / rel_dir
        if not cand_dir.is_dir():
            continue
        for item in sorted(cand_dir.rglob("*")):
            if not item.is_file():
                continue
            if item.suffix.lower() in _BINARY_SUFFIXES or os.access(item, os.X_OK):
                found.append(item.resolve())
    return found


def verify_bundled_binaries(
    *,
    repo_root: Path | None = None,
    manifest_path: Path | None = None,
) -> None:
    """Verify SHA-256 digests for bundled binaries; fail closed if binaries exist without a valid manifest (OP1)."""
    root = (repo_root or Path(__file__).resolve().parent.parent.parent).resolve()
    manifest = manifest_path or (root / "data" / "binary_hashes.json")
    bundled_bins = _discover_bundled_binaries(root)

    if not manifest.is_file():
        if bundled_bins:
            names = ", ".join(str(p.relative_to(root)) for p in bundled_bins)
            raise StartupCheckError(f"Bundled binaries present ({names}) but manifest {manifest} is missing")
        logger.info("No bundled binaries present; allowing host-installed PATH binaries.")
        return

    try:
        data: dict[str, Any] = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Manifest root must be a JSON object")
    except Exception as exc:
        raise StartupCheckError(f"Invalid binary hash manifest {manifest}: {exc}") from exc

    verified_paths: set[Path] = set()
    for rel_path, expected_sha in data.items():
        bin_path = (root / rel_path).resolve()
        if not bin_path.is_relative_to(root):
            raise StartupCheckError(f"Manifest entry escapes repository root: {rel_path}")
        if not bin_path.is_file():
            raise StartupCheckError(f"Bundled binary missing: {bin_path}")
        actual_sha = _sha256_file(bin_path)
        if not hmac.compare_digest(actual_sha.lower(), str(expected_sha).strip().lower()):
            raise StartupCheckError(f"Bundled binary SHA-256 mismatch for {rel_path}")
        verified_paths.add(bin_path)

    unverified = [str(p.relative_to(root)) for p in bundled_bins if p not in verified_paths]
    if unverified:
        raise StartupCheckError(f"Bundled binaries missing from manifest {manifest}: {', '.join(unverified)}")


def run_startup_checks(
    *,
    host: str = "127.0.0.1",
    debug: bool = False,
    data_dir: Path | str | None = None,
    db_path: Path | str | None = None,
    manifest_path: Path | None = None,
) -> list[str]:
    """Run all OP1 startup security invariants; raise StartupCheckError on any failure."""
    passed: list[str] = []

    # 1. Core dump suppression (DB2)
    db_mod.suppress_core_dumps()
    passed.append("core_dumps_suppressed")

    # 2. Loopback bind or explicit container mode
    container_mode = os.getenv("CLIPPER_CONTAINER_MODE", "").strip() == "1"
    if not container_mode and host.strip().lower() not in _LOOPBACK_HOSTS:
        raise StartupCheckError(
            f"Refusing non-loopback bind host {host!r} without CLIPPER_CONTAINER_MODE=1"
        )
    passed.append("bind_host_loopback_or_container")

    # 3. Debug mode disabled
    if debug:
        raise StartupCheckError("Refusing startup with debug=True")
    passed.append("debug_disabled")

    # 4. User-only data/ ACLs and zero data/credentials.json
    resolved_data = (
        ensure_user_only_dir(data_dir)
        if data_dir is not None
        else ensure_user_only_dir(Path(__file__).resolve().parent.parent.parent / "data")
    )
    if sys.platform != "win32":
        mode = stat.S_IMODE(resolved_data.stat().st_mode)
        if mode & 0o077:
            raise StartupCheckError(f"Insecure permissions on {resolved_data}: {oct(mode)}")
    passed.append("data_dir_acls_ok")

    legacy_creds = resolved_data / "credentials.json"
    if legacy_creds.exists():
        raise StartupCheckError(
            f"Legacy plaintext credentials file found at {legacy_creds}; remove before startup."
        )
    passed.append("zero_legacy_credentials_json")

    # 5. Unbroken audit_log hash chain
    conn = db_mod.get_connection(db_path or (resolved_data / "autoclipper.db"))
    try:
        if not db_mod.verify_audit_chain(conn):
            raise StartupCheckError("audit_log hash chain verification failed")
    finally:
        conn.close()
    passed.append("audit_chain_intact")

    # 6. Bundled binary SHA-256 verification (if manifest present)
    verify_bundled_binaries(manifest_path=manifest_path)
    passed.append("bundled_binaries_ok")

    return passed


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for startup self-check; exits non-zero on failure."""
    import argparse

    parser = argparse.ArgumentParser(description="AutoClipper startup security self-check")
    parser.add_argument(
        "--host",
        default=os.getenv("AUTOCLIPPER_HOST", "127.0.0.1"),
        help="Intended bind host to validate against loopback/container policy",
    )
    args = parser.parse_args(argv)

    try:
        checks = run_startup_checks(host=args.host)
        logger.info("Startup security checks passed: %s", ", ".join(checks))
        return 0
    except Exception as exc:
        logger.critical("Startup security check failed: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
