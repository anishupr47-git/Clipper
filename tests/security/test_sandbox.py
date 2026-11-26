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
    deadline = time.monotonic() + 30.0
    while active_process_count() == 0 and time.monotonic() < deadline:
        time.sleep(0.05)

    assert active_process_count() >= 1
    killed = terminate_all_active_processes()
    assert killed >= 1
    t.join(timeout=25.0)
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


def test_windows_appcontainer_bare_ffmpeg_and_ffprobe_user_private_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reproduce 0xC0000142 (3221225794) when bare ffprobe/ffmpeg live in a user-private dir."""
    if sys.platform != "win32":
        pytest.skip("Windows-only AppContainer ACL test")

    import getpass
    import os
    import shutil
    import subprocess

    ffprobe_src = proc.resolve_binary("ffprobe")
    ffmpeg_src = proc.resolve_binary("ffmpeg")
    if ffprobe_src is None or ffmpeg_src is None:
        pytest.skip("ffprobe/ffmpeg not installed on host")

    private_bin = tmp_path / "private_bin"
    private_bin.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ffprobe_src, private_bin / "ffprobe.exe")
    shutil.copy2(ffmpeg_src, private_bin / "ffmpeg.exe")
    for dll in ffprobe_src.parent.glob("*.dll"):
        shutil.copy2(dll, private_bin / dll.name)

    user_name = getpass.getuser()
    subprocess.run(
        ["icacls", str(private_bin), "/inheritance:r", "/grant:r", f"{user_name}:(OI)(CI)F"],
        check=True,
        capture_output=True,
    )

    monkeypatch.setenv("PATH", f"{private_bin}{os.pathsep}{os.environ.get('PATH', '')}")
    job_dir = tmp_path / "job"
    job_dir.mkdir(parents=True, exist_ok=True)

    res_probe = proc.launch_sandboxed(["ffprobe", "-version"], job_dir=job_dir, timeout=15)
    assert res_probe.returncode == 0, (
        f"ffprobe failed with exit={res_probe.returncode} (0x{res_probe.returncode & 0xFFFFFFFF:08x}): {res_probe.stderr}"
    )
    res_ffmpeg = proc.launch_sandboxed(["ffmpeg", "-version"], job_dir=job_dir, timeout=15)
    assert res_ffmpeg.returncode == 0, (
        f"ffmpeg failed with exit={res_ffmpeg.returncode} (0x{res_ffmpeg.returncode & 0xFFFFFFFF:08x}): {res_ffmpeg.stderr}"
    )


def test_windows_appcontainer_acl_matrix_least_privilege(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify SB1 ACL matrix: RX on exe_path.parent, R on read_paths, RWD (no X) on job_dir."""
    if sys.platform != "win32":
        pytest.skip("Windows-only AppContainer ACL matrix test")

    recorded: list[tuple[Path, int, bool]] = []
    orig_grant = proc._win32_grant_sid_acl

    def _spy_grant(path: Path, sid_ptr: object, access_mask: int, inherit: bool) -> None:
        recorded.append((Path(path).resolve(), access_mask, inherit))
        orig_grant(path, sid_ptr, access_mask, inherit)

    monkeypatch.setattr(proc, "_win32_grant_sid_acl", _spy_grant)

    job_dir = (tmp_path / "job").resolve()
    job_dir.mkdir(parents=True, exist_ok=True)
    read_dir = (tmp_path / "media_in").resolve()
    read_dir.mkdir(parents=True, exist_ok=True)

    res = proc.launch_sandboxed(
        [sys.executable, "-c", "print('ok')"],
        job_dir=job_dir,
        timeout=15,
        read_paths=[read_dir],
    )
    assert res.returncode == 0, res.stderr

    FILE_GENERIC_READ = 0x00120089
    FILE_GENERIC_WRITE = 0x00120116
    FILE_GENERIC_EXECUTE = 0x001200A0
    DELETE = 0x00010000
    FILE_WRITE_DATA = 0x0002
    FILE_EXECUTE = 0x0020

    exe_dir = Path(sys.executable).resolve().parent
    exe_grants = [m for p, m, _ in recorded if p == exe_dir]
    read_grants = [m for p, m, _ in recorded if p == read_dir]
    job_grants = [m for p, m, _ in recorded if p == job_dir]

    assert exe_grants and all((m & (FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)) == (FILE_GENERIC_READ | FILE_GENERIC_EXECUTE) and not (m & FILE_WRITE_DATA) for m in exe_grants)
    assert read_grants and all(m == FILE_GENERIC_READ and not (m & (FILE_WRITE_DATA | FILE_EXECUTE)) for m in read_grants)
    assert job_grants and all((m & (FILE_GENERIC_READ | FILE_GENERIC_WRITE | DELETE)) == (FILE_GENERIC_READ | FILE_GENERIC_WRITE | DELETE) and not (m & FILE_EXECUTE) for m in job_grants)


def test_windows_subsystem_linked_ffprobe_and_ffmpeg_sandbox_execution(tmp_path: Path) -> None:
    """Real ffprobe/ffmpeg (0xC0000142 in AppContainer) must run via Low-Integrity RestrictedToken and deny writes outside job_dir."""
    if sys.platform != "win32":
        pytest.skip("Windows-only Low-Integrity RestrictedToken fallback test")

    if proc.resolve_binary("ffprobe") is None or proc.resolve_binary("ffmpeg") is None:
        pytest.skip("ffprobe/ffmpeg not installed on host")

    job_dir = (tmp_path / "job_low_integrity").resolve()
    job_dir.mkdir(parents=True, exist_ok=True)

    res_probe = proc.launch_sandboxed(["ffprobe", "-version"], job_dir=job_dir, timeout=15)
    assert res_probe.returncode == 0, (
        f"ffprobe failed with exit={res_probe.returncode} (0x{res_probe.returncode & 0xFFFFFFFF:08x}): {res_probe.stderr}"
    )

    res_ffmpeg = proc.launch_sandboxed(["ffmpeg", "-version"], job_dir=job_dir, timeout=15)
    assert res_ffmpeg.returncode == 0, (
        f"ffmpeg failed with exit={res_ffmpeg.returncode} (0x{res_ffmpeg.returncode & 0xFFFFFFFF:08x}): {res_ffmpeg.stderr}"
    )

    # Verify Low-Integrity RestrictedToken denies writes to Medium-integrity paths outside job_dir
    # while allowing writes inside job_dir.
    outside_dir = (tmp_path / "outside_medium").resolve()
    outside_dir.mkdir(parents=True, exist_ok=True)
    outside_file = outside_dir / "denied.txt"
    inside_file = job_dir / "allowed.txt"

    script = (
        "import pathlib\n"
        f"pathlib.Path({str(inside_file)!r}).write_text('ok', encoding='utf-8')\n"
        "outside_denied = False\n"
        "try:\n"
        f"    pathlib.Path({str(outside_file)!r}).write_text('pwned', encoding='utf-8')\n"
        "except PermissionError:\n"
        "    outside_denied = True\n"
        "print(f'outside_denied={outside_denied}')\n"
    )
    res_write = proc.launch_sandboxed([sys.executable, "-c", script], job_dir=job_dir, timeout=15)
    assert res_write.returncode == 0, res_write.stderr
    assert inside_file.read_text(encoding="utf-8") == "ok"
    assert "outside_denied=True" in res_write.stdout, res_write.stdout
    assert not outside_file.exists()
