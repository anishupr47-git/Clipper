"""Negative & containment tests for OS-level sandboxing (SB1, OP2, P1)."""
from __future__ import annotations

import logging
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from autoclipper.security import proc
from autoclipper.security.proc import (
    SubprocessSecurityError,
    active_process_count,
    terminate_all_active_processes,
)


def test_launch_sandboxed_rejects_non_list_command(tmp_path: Path) -> None:
    """SB1/P1: launch_sandboxed must reject string commands (shell=True banned)."""
    bad_cmd: Any = "echo evil"
    with pytest.raises((TypeError, ValueError, SubprocessSecurityError)):
        proc.launch_sandboxed(bad_cmd, tmp_path)


def test_launch_sandboxed_strips_secrets_and_enforces_ffmpeg_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SB1/P1/E4: launch_sandboxed preserves build_safe_env and -nostdin/-protocol_whitelist."""
    monkeypatch.setenv("TWITCH_CLIENT_SECRET", "top_secret_value")
    monkeypatch.setenv("YOUTUBE_API_KEY", "AIzaTopSecret")

    res = proc.launch_sandboxed(
        [
            sys.executable,
            "-c",
            "import os; print('TWITCH_CLIENT_SECRET' in os.environ, 'YOUTUBE_API_KEY' in os.environ)",
        ],
        tmp_path,
        timeout=15,
    )
    assert res.returncode == 0
    assert res.stdout.strip() == "False False"

    prepared = proc.prepare_command(["ffmpeg", "-i", "in.mp4", "out.mp4"])
    assert "-nostdin" in prepared
    assert "-protocol_whitelist" in prepared
    assert prepared[prepared.index("-protocol_whitelist") + 1] == "file,pipe"


def test_launch_sandboxed_tracks_active_procs_for_op2_panic(tmp_path: Path) -> None:
    """OP2: launch_sandboxed registers child in _ACTIVE_PROCS so panic kill terminates it."""
    results: list[Exception | object] = []

    def _worker() -> None:
        try:
            proc.launch_sandboxed(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                tmp_path,
                timeout=35,
            )
        except Exception as exc:
            results.append(exc)

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    deadline = time.monotonic() + 5.0
    while active_process_count() == 0 and time.monotonic() < deadline:
        time.sleep(0.05)

    assert active_process_count() >= 1
    killed = terminate_all_active_processes()
    assert killed >= 1
    t.join(timeout=5.0)
    assert not t.is_alive()
    assert active_process_count() == 0


def test_linux_bwrap_command_builder(tmp_path: Path) -> None:
    """SB1: Linux sandbox builder wraps command in unshared-net bwrap with job_dir RW only."""
    job_dir = (tmp_path / "job_123").resolve()
    job_dir.mkdir()
    wrapped = proc.build_linux_sandbox_cmd(["ffmpeg", "-version"], job_dir, bwrap_path="/usr/bin/bwrap")
    assert wrapped[:6] == ["/usr/bin/bwrap", "--unshare-net", "--unshare-uts", "--ro-bind", "/", "/"]
    assert "--bind" in wrapped
    b_idx = wrapped.index("--bind")
    assert wrapped[b_idx + 1] == str(job_dir)
    assert wrapped[b_idx + 2] == str(job_dir)
    assert "--" in wrapped
    sep_idx = wrapped.index("--")
    assert wrapped[sep_idx + 1 :] == ["ffmpeg", "-version"]


def test_macos_seatbelt_profile_builder(tmp_path: Path) -> None:
    """SB1: macOS Seatbelt profile denies network and restricts writes to job_dir."""
    job_dir = (tmp_path / "job_mac").resolve()
    job_dir.mkdir()
    cmd, profile = proc.build_macos_sandbox_cmd(["ffmpeg", "-version"], job_dir)
    assert cmd[:3] == ["sandbox-exec", "-f", "/dev/stdin"]
    assert cmd[3:] == ["ffmpeg", "-version"]
    assert "(version 1)" in profile
    assert "(deny default)" in profile
    assert "(deny network*)" in profile
    assert "(allow file-read*)" in profile
    assert f'(allow file-write* (subpath "{job_dir}"))' in profile


def test_sandboxed_process_blocks_network_and_outside_writes(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """SB1: Sandboxed child cannot open outbound sockets or write outside job_dir."""
    job_dir = (tmp_path / "job_rw").resolve()
    job_dir.mkdir()
    outside_dir = (tmp_path / "outside_restricted").resolve()
    outside_dir.mkdir()
    sentinel = outside_dir / "sentinel.txt"

    # Spin up a local loopback TCP listener to prove even loopback connect is blocked in zero-net sandbox
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    try:
        script = (
            "import pathlib, socket, sys\n"
            f"job_file = pathlib.Path({str(job_dir / 'ok.txt')!r})\n"
            "job_file.write_text('allowed', encoding='utf-8')\n"
            f"sentinel = pathlib.Path({str(sentinel)!r})\n"
            "net_blocked = False\n"
            "try:\n"
            f"    s = socket.create_connection(('127.0.0.1', {port}), timeout=1.0)\n"
            "    s.close()\n"
            "except OSError:\n"
            "    net_blocked = True\n"
            "fs_blocked = False\n"
            "try:\n"
            "    sentinel.write_text('pwned', encoding='utf-8')\n"
            "except OSError:\n"
            "    fs_blocked = True\n"
            "print(f'net_blocked={net_blocked} fs_blocked={fs_blocked}')\n"
        )
        with caplog.at_level(logging.WARNING):
            res = proc.launch_sandboxed([sys.executable, "-c", script], job_dir, timeout=20)
        assert res.returncode == 0, f"Sandboxed child failed: {res.stderr}"
        assert (job_dir / "ok.txt").read_text(encoding="utf-8") == "allowed"
        assert "net_blocked=True" in res.stdout, f"Network was NOT blocked: {res.stdout}"
        assert "fs_blocked=True" in res.stdout, f"Outside write was NOT blocked: {res.stdout}"
        assert not sentinel.exists()
    finally:
        srv.close()
