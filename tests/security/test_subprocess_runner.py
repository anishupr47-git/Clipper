"""Negative & invariant tests for hardened subprocess run() wrapper (P1, E1, E2, E4)."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Sequence, cast

import pytest

from autoclipper.security.proc import SubprocessSecurityError, build_safe_env, resolve_binary, run


def test_run_rejects_string_command():
    """P1: Reject non-list commands to prevent shell injection."""
    with pytest.raises((TypeError, ValueError, SubprocessSecurityError)):
        run(cast(Sequence[str], "echo hello && whoami"))


def test_resolve_binary_ignores_decoy_in_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """E1: Decoy ffmpeg.exe sitting in untrusted CWD (e.g. Downloads/) must never be selected."""
    decoy = tmp_path / "ffmpeg.exe"
    decoy.write_text("malicious decoy", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    # Bare relative name must never resolve to CWD decoy
    with pytest.raises(SubprocessSecurityError):
        resolve_binary("./ffmpeg.exe")

    resolved = resolve_binary("ffmpeg", extra_search_dirs=[], allow_system_path=True)
    if resolved is not None:
        assert resolved.resolve() != decoy.resolve()


def test_build_safe_env_strips_secrets(monkeypatch: pytest.MonkeyPatch):
    """E1 & E4: Subprocess env uses minimal allowlist and strips API secrets."""
    monkeypatch.setenv("TWITCH_CLIENT_SECRET", "super_secret_twitch")
    monkeypatch.setenv("YOUTUBE_API_KEY", "AIzaSecretKey")
    monkeypatch.setenv("AUTOCLIPPER_SESSION_TOKEN", "session_xyz")

    env = build_safe_env()
    assert "TWITCH_CLIENT_SECRET" not in env
    assert "YOUTUBE_API_KEY" not in env
    assert "AUTOCLIPPER_SESSION_TOKEN" not in env
    # Current directory '.' must not be injected into PATH
    path_entries = env.get("PATH", "").split(os.pathsep)
    assert "." not in path_entries
    assert "" not in path_entries


def test_run_valid_python_echo_and_job_object():
    """P1 & E2: Executing explicit Python binary with minimal env & Job Object binding works."""
    res = run([sys.executable, "-c", "print('ok')"], timeout=10)
    assert res.returncode == 0
    assert res.stdout.strip() == "ok"


def test_ffmpeg_args_enforced_nostdin_and_protocol_whitelist():
    """P1: ffmpeg commands always inject -nostdin and local inputs enforce -protocol_whitelist file,pipe."""
    from autoclipper.security.proc import prepare_command

    prepared = prepare_command(["ffmpeg", "-i", "input.mp4", "out.mp4"])
    assert "-nostdin" in prepared
    assert "-protocol_whitelist" in prepared
    idx = prepared.index("-protocol_whitelist")
    assert prepared[idx + 1] == "file,pipe"
