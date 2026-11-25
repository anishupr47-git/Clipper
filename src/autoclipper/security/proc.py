"""Hardened subprocess runner with CWD hijack guards, safe env, and Job Object cleanup (P1, P3, E1, E2, E4)."""
from __future__ import annotations

import ctypes
import logging
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Iterable, Sequence

logger = logging.getLogger(__name__)


class SubprocessSecurityError(ValueError):
    """Raised when a subprocess invocation violates list-arg, path, or binary security rules."""


_ACTIVE_LOCK = threading.Lock()
_ACTIVE_PROCS: dict[int, tuple[subprocess.Popen[Any], int | None]] = {}


_SAFE_ENV_KEYS = frozenset(
    {
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "PROGRAMDATA",
        "COMSPEC",
        "WINDIR",
        "TEMP",
        "TMP",
        "LOCALAPPDATA",
        "APPDATA",
        "USERPROFILE",
        "HOME",
        "CUDA_PATH",
        "CUDA_HOME",
        "LANG",
        "LC_ALL",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "PATHEXT",
    }
)


def build_safe_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """Build a minimal allowlisted environment stripping secrets and CWD from PATH (E1, E4)."""
    env: dict[str, str] = {}
    for key in _SAFE_ENV_KEYS:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val

    # Filter PATH to exclude '.' / empty entries and current working directory (blocks CWD hijacking).
    try:
        cwd_resolved = str(Path.cwd().resolve()).lower()
    except OSError:
        cwd_resolved = ""

    clean_path_parts: list[str] = []
    for raw_entry in os.environ.get("PATH", "").split(os.pathsep):
        entry = raw_entry.strip()
        if not entry or entry == ".":
            continue
        try:
            if cwd_resolved and str(Path(entry).resolve()).lower() == cwd_resolved:
                continue
        except OSError:
            continue
        clean_path_parts.append(entry)

    env["PATH"] = os.pathsep.join(clean_path_parts)

    if extra_env:
        env.update(extra_env)
    return env


def resolve_binary(
    binary: str | Path,
    *,
    extra_search_dirs: Iterable[Path] = (),
    allow_system_path: bool = True,
) -> Path | None:
    """Resolve an executable path without CWD / relative-path hijacking (E1)."""
    raw = str(binary).strip()
    if not raw:
        raise SubprocessSecurityError("Empty executable name")

    # Threat E1: Reject explicit relative paths like './ffmpeg.exe' or '../ffmpeg' targeting untrusted CWDs.
    if raw.startswith(".") or ("/" in raw or "\\" in raw):
        p = Path(raw)
        if not p.is_absolute():
            raise SubprocessSecurityError(f"Relative executable path disallowed: {raw!r}")
        if p.is_file():
            return p.resolve()
        raise SubprocessSecurityError(f"Absolute executable not found: {raw!r}")

    # Search allowlisted bundle directories first.
    suffixes = ("", ".exe") if sys.platform == "win32" else ("",)
    for d in extra_search_dirs:
        base = Path(d)
        for sfx in suffixes:
            cand = base / f"{raw}{sfx}"
            if cand.is_file():
                return cand.resolve()

    if allow_system_path:
        # Threat E1: Never use shutil.which() on Windows because Python's stdlib prepends CWD
        # to the search path on win32, which would execute a decoy ffmpeg.exe in Downloads/.
        safe_path = build_safe_env().get("PATH", "")
        for entry in safe_path.split(os.pathsep):
            base = Path(entry)
            if not base.is_absolute():
                continue
            for sfx in suffixes:
                cand = base / f"{raw}{sfx}"
                if cand.is_file():
                    return cand.resolve()

    return None


def prepare_command(cmd: Sequence[str]) -> list[str]:
    """Validate list command and apply FFmpeg safety flags (-nostdin, -protocol_whitelist) (P1)."""
    if not isinstance(cmd, (list, tuple)) or not cmd:
        raise SubprocessSecurityError("Command must be a non-empty list/tuple of strings (shell=True banned)")

    exec_cmd = [str(x) for x in cmd]
    stem = Path(exec_cmd[0]).stem.lower()

    if stem == "ffmpeg":
        if "-nostdin" not in exec_cmd:
            exec_cmd = [exec_cmd[0], "-nostdin", *exec_cmd[1:]]

        # Threat P1: Force local/pipe inputs to safe protocol whitelist when caller has not specified one.
        if "-protocol_whitelist" not in exec_cmd:
            has_remote = any(
                arg.startswith("http://") or arg.startswith("https://")
                for arg in exec_cmd[1:]
            )
            if not has_remote:
                exec_cmd = [exec_cmd[0], "-protocol_whitelist", "file,pipe", *exec_cmd[1:]]

    return exec_cmd


def _attach_win32_job_object(pid: int) -> int | None:
    """Bind child PID to a Windows Job Object with KILL_ON_JOB_CLOSE so orphans die on crash (E2)."""
    if sys.platform != "win32":
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        PROCESS_ALL_ACCESS = 0x1F0FFF
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
        JobObjectExtendedLimitInformation = 9

        class _IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class _BASIC_LIMIT(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", ctypes.c_uint32),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", ctypes.c_uint32),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", ctypes.c_uint32),
                ("SchedulingClass", ctypes.c_uint32),
            ]

        class _EXTENDED_LIMIT(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BASIC_LIMIT),
                ("IoInfo", _IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None

        info = _EXTENDED_LIMIT()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = kernel32.SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            kernel32.CloseHandle(job)
            return None

        proc_handle = kernel32.OpenProcess(PROCESS_ALL_ACCESS, False, pid)
        if not proc_handle:
            kernel32.CloseHandle(job)
            return None

        assigned = kernel32.AssignProcessToJobObject(job, proc_handle)
        kernel32.CloseHandle(proc_handle)
        if not assigned:
            kernel32.CloseHandle(job)
            return None
        return int(job)
    except Exception:
        return None


def _redact_cmd_for_logs(exec_cmd: list[str]) -> str:
    redacted: list[str] = []
    skip_next = False
    for item in exec_cmd:
        if skip_next:
            redacted.append("***")
            skip_next = False
        elif item in ("--cookies", "--cookies-from-browser", "--password", "--video-password"):
            redacted.append(item)
            skip_next = True
        else:
            redacted.append(item)
    return " ".join(redacted)


def _kill_process_tree(proc: subprocess.Popen[Any], job_handle: int | None = None) -> None:
    """Forcefully terminate a child process and its entire process tree (E2, OP2)."""
    is_windows = sys.platform == "win32"
    if is_windows:
        if job_handle:
            try:
                ctypes.windll.kernel32.TerminateJobObject(job_handle, 1)
            except Exception:
                pass
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except Exception:
            pass
    else:
        try:
            if hasattr(os, "getpgid") and hasattr(os, "killpg"):
                pgid = os.getpgid(proc.pid)
                sig = getattr(signal, "SIGKILL", signal.SIGTERM)
                os.killpg(pgid, sig)
            else:
                proc.kill()
        except (ProcessLookupError, OSError):
            pass
    try:
        proc.kill()
    except (ProcessLookupError, OSError):
        pass


def active_process_count() -> int:
    """Return the number of currently tracked active child processes."""
    with _ACTIVE_LOCK:
        return len(_ACTIVE_PROCS)


def terminate_all_active_processes() -> int:
    """Terminate all active tracked child process trees immediately (OP2 emergency panic)."""
    with _ACTIVE_LOCK:
        snapshot = list(_ACTIVE_PROCS.items())
        _ACTIVE_PROCS.clear()
    killed = 0
    for _, (proc, job_handle) in snapshot:
        _kill_process_tree(proc, job_handle)
        killed += 1
    return killed


def run(
    cmd: list[str],
    timeout: int = 300,
    cwd: Path | str | None = None,
    *,
    extra_env: dict[str, str] | None = None,
    text: bool = True,
) -> subprocess.CompletedProcess:
    """Execute a subprocess safely with list-only args, minimal env, Job Object binding, and tree kill."""
    exec_cmd = prepare_command(cmd)
    logger.debug("Executing command: %s", _redact_cmd_for_logs(exec_cmd))

    is_windows = sys.platform == "win32"
    safe_env = build_safe_env(extra_env)

    proc = subprocess.Popen(
        exec_cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=text,
        errors="replace" if text else None,
        cwd=cwd,
        env=safe_env,
        start_new_session=not is_windows,
    )
    job_handle = _attach_win32_job_object(proc.pid)
    with _ACTIVE_LOCK:
        _ACTIVE_PROCS[proc.pid] = (proc, job_handle)

    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _kill_process_tree(proc, job_handle)
        proc.communicate()
        raise subprocess.TimeoutExpired(
            cmd=exec_cmd,
            timeout=timeout,
            output=exc.output,
            stderr=exc.stderr,
        ) from exc
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE_PROCS.pop(proc.pid, None)
        if job_handle and sys.platform == "win32":
            try:
                ctypes.windll.kernel32.CloseHandle(job_handle)
            except Exception:
                pass

    return subprocess.CompletedProcess(
        args=exec_cmd,
        returncode=proc.returncode,
        stdout=stdout,
        stderr=stderr,
    )


def spawn_detached(cmd: Sequence[str]) -> int:
    """Launch a validated non-blocking GUI helper (e.g. file manager) with safe env."""
    exec_cmd = prepare_command(cmd)
    safe_env = build_safe_env()
    proc = subprocess.Popen(
        exec_cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=safe_env,
        start_new_session=True,
    )
    return int(proc.pid)
