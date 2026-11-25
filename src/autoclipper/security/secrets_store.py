"""Secrets store, constant-time token checks, log scrubber, and ephemeral cookies lifecycle (S1-S4, DB2, A4)."""
from __future__ import annotations

import contextlib
import hmac
import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Iterator

from autoclipper.security.paths import ensure_user_only_dir


class SecretInstallError(RuntimeError):
    """Raised when reading/writing account credentials violates isolation or storage rules."""


_SCRUB_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Authorization headers / Bearer tokens
    (re.compile(r"(?i)(Authorization\s*:\s*Bearer\s+)([^\s\"']+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(Bearer\s+)([A-Za-z0-9._\-~+/=]{6,})"), r"\1[REDACTED]"),
    # Key=Value secret parameters (client_secret, access_token, refresh_token, etc.)
    (
        re.compile(
            r"(?i)((?:client_secret|access_token|refresh_token|api_key|token|secret|X-Amz-Signature|Signature)\s*[=:]\s*)([^\s&\"',;]+)"
        ),
        r"\1[REDACTED]",
    ),
    # Cookie headers
    (re.compile(r"(?i)(Cookie\s*:\s*[^\r\n=]+=)([^\s;\"'\r\n]+)"), r"\1[REDACTED]"),
)


def scrub_secrets(text: str) -> str:
    """Redact Bearer tokens, client_secrets, cookies, and signed URL parameters from logs (S2)."""
    if not text:
        return text
    out = text
    for pattern, repl in _SCRUB_PATTERNS:
        out = pattern.sub(repl, out)
    return out


class SecretScrubFilter(logging.Filter):
    """Central logging filter stripping credentials from log records before emission (S2)."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            scrubbed = scrub_secrets(rendered)
            if scrubbed != rendered:
                record.msg = scrubbed
                record.args = ()
        except Exception:
            pass
        return True


def verify_token_constant_time(provided: str | None, expected: str | None) -> bool:
    """Compare tokens using hmac.compare_digest to eliminate timing side-channels (DB2)."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


class SecretsStore:
    """Account-isolated OS Keychain store with strict per-account namespacing (S1, A4)."""

    SERVICE_PREFIX = "clipper"

    def __init__(self, *, storage_path: Path | str | None = None, use_keyring: bool = True) -> None:
        if storage_path is None:
            base = ensure_user_only_dir(Path(__file__).resolve().parent.parent.parent.parent / "data")
            self.storage_path = base / "credentials.json"
        else:
            self.storage_path = Path(storage_path).resolve()
            ensure_user_only_dir(self.storage_path.parent)
        self.use_keyring = use_keyring and (os.getenv("AUTOCLIPPER_DISABLE_KEYRING") != "1")

    @staticmethod
    def _namespaced_key(platform: str, account_id: str, field: str) -> tuple[str, str]:
        plat = platform.strip().lower()
        acct = account_id.strip()
        if not plat or not acct or ":" in plat or ":" in acct:
            raise SecretInstallError("Invalid platform or account_id for secret namespace")
        # Threat A4: Explicit per-account namespace prevents fallback across connected accounts.
        return f"{SecretsStore.SERVICE_PREFIX}:{plat}:{acct}", field.strip()

    def _read_fallback(self) -> dict[str, str]:
        if not self.storage_path.is_file():
            return {}
        try:
            raw = self.storage_path.read_text(encoding="utf-8")
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write_fallback(self, data: dict[str, str]) -> None:
        ensure_user_only_dir(self.storage_path.parent)
        tmp_path = self.storage_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        os.replace(tmp_path, self.storage_path)

    def set_account_secret(self, platform: str, account_id: str, field: str, value: str) -> None:
        service, key_name = self._namespaced_key(platform, account_id, field)
        storage_key = f"{service}:{key_name}"

        if self.use_keyring:
            try:
                import keyring

                keyring.set_password(service, key_name, value)
                return
            except Exception:
                pass

        data = self._read_fallback()
        data[storage_key] = value
        self._write_fallback(data)

    def get_account_secret(self, platform: str, account_id: str, field: str) -> str | None:
        service, key_name = self._namespaced_key(platform, account_id, field)
        storage_key = f"{service}:{key_name}"

        if self.use_keyring:
            try:
                import keyring

                val = keyring.get_password(service, key_name)
                if val is not None:
                    return val
            except Exception:
                pass

        data = self._read_fallback()
        return data.get(storage_key)

    def delete_account_secret(self, platform: str, account_id: str, field: str) -> None:
        service, key_name = self._namespaced_key(platform, account_id, field)
        storage_key = f"{service}:{key_name}"

        if self.use_keyring:
            try:
                import keyring

                keyring.delete_password(service, key_name)
            except Exception:
                pass

        data = self._read_fallback()
        if storage_key in data:
            del data[storage_key]
            self._write_fallback(data)


def secrets_store(*, storage_path: Path | str | None = None, use_keyring: bool = True) -> SecretsStore:
    """Factory returning the canonical SecretsStore wrapper."""
    return SecretsStore(storage_path=storage_path, use_keyring=use_keyring)


@contextlib.contextmanager
def ephemeral_cookies_file(src_cookies_path: Path | str) -> Iterator[Path]:
    """Copy a user-supplied cookies file to a user-only temp file and securely wipe it on exit (S4)."""
    src = Path(src_cookies_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Cookies file not found: {src}")

    content = src.read_bytes()
    fd, raw_tmp = tempfile.mkstemp(prefix="clipper_cookies_", suffix=".txt")
    tmp_path = Path(raw_tmp)
    try:
        os.chmod(tmp_path, 0o600)
    except OSError:
        pass

    try:
        with os.fdopen(fd, "wb") as f:
            f.write(content)
            f.flush()
        yield tmp_path
    finally:
        # Threat S4: Overwrite plaintext cookie bytes before unlinking so credentials do not linger.
        try:
            if tmp_path.exists():
                size = tmp_path.stat().st_size
                with open(tmp_path, "r+b") as f:
                    f.write(b"\x00" * size)
                    f.flush()
                tmp_path.unlink(missing_ok=True)
        except OSError:
            tmp_path.unlink(missing_ok=True)
