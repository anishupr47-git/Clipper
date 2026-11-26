"""Hardened subprocess runner with CWD hijack guards, safe env, and Job Object cleanup (P1, P3, E1, E2, E4)."""
from __future__ import annotations

import ctypes
import functools
import logging
import os
import posixpath
import signal
import subprocess
import sys
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Any, Iterable, Sequence

logger = logging.getLogger(__name__)


class SubprocessSecurityError(ValueError):
    """Raised when a subprocess invocation violates list-arg, path, or binary security rules."""


_ACTIVE_LOCK = threading.Lock()
_ACTIVE_PROCS: dict[int, tuple[subprocess.Popen[Any], int | None]] = {}
_APPCONTAINER_INCOMPATIBLE_EXES: set[Path] = set()
_STATUS_DLL_INIT_FAILED = 0xC0000142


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


@functools.lru_cache(maxsize=1)
def _win32_dlls() -> tuple[ctypes.WinDLL, ctypes.WinDLL, ctypes.WinDLL]:
    """Return (kernel32, advapi32, userenv) WinDLLs with explicit 64-bit argtypes/restype."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    userenv = ctypes.WinDLL("userenv", use_last_error=True)

    # kernel32
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE

    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE

    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL

    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE

    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL

    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateJobObject.restype = wintypes.BOOL

    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess.restype = wintypes.BOOL

    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD

    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL

    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    kernel32.CreatePipe.argtypes = [
        ctypes.POINTER(wintypes.HANDLE),
        ctypes.POINTER(wintypes.HANDLE),
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.CreatePipe.restype = wintypes.BOOL

    kernel32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
    kernel32.SetHandleInformation.restype = wintypes.BOOL

    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE

    kernel32.InitializeProcThreadAttributeList.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    kernel32.InitializeProcThreadAttributeList.restype = wintypes.BOOL

    kernel32.UpdateProcThreadAttribute.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    kernel32.UpdateProcThreadAttribute.restype = wintypes.BOOL

    kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    kernel32.DeleteProcThreadAttributeList.restype = None

    kernel32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    kernel32.CreateProcessW.restype = wintypes.BOOL

    kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
    kernel32.ResumeThread.restype = wintypes.DWORD

    # advapi32
    advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD

    advapi32.SetEntriesInAclW.argtypes = [
        wintypes.ULONG,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.SetEntriesInAclW.restype = wintypes.DWORD

    advapi32.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD

    advapi32.FreeSid.argtypes = [ctypes.c_void_p]
    advapi32.FreeSid.restype = ctypes.c_void_p

    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.ULONG),
    ]
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL

    advapi32.GetSecurityDescriptorSacl.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.BOOL),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.BOOL),
    ]
    advapi32.GetSecurityDescriptorSacl.restype = wintypes.BOOL

    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.OpenProcessToken.restype = wintypes.BOOL

    advapi32.CreateRestrictedToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.CreateRestrictedToken.restype = wintypes.BOOL

    advapi32.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.ConvertStringSidToSidW.restype = wintypes.BOOL

    advapi32.SetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    advapi32.SetTokenInformation.restype = wintypes.BOOL

    advapi32.CreateProcessAsUserW.argtypes = [
        wintypes.HANDLE,
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    advapi32.CreateProcessAsUserW.restype = wintypes.BOOL

    # userenv
    userenv.CreateAppContainerProfile.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    userenv.CreateAppContainerProfile.restype = ctypes.c_long

    userenv.DeleteAppContainerProfile.argtypes = [wintypes.LPCWSTR]
    userenv.DeleteAppContainerProfile.restype = ctypes.c_long

    return kernel32, advapi32, userenv


def _attach_win32_job_object(pid: int, *, hardened: bool = False) -> int | None:
    """Bind child PID to a Windows Job Object with KILL_ON_JOB_CLOSE (and optional UI/process limits) (E2, SB1)."""
    if sys.platform != "win32":
        return None
    try:
        kernel32, _, _ = _win32_dlls()
        PROCESS_ALL_ACCESS = 0x1F0FFF
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
        JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
        JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
        JobObjectBasicUIRestrictions = 4
        JobObjectExtendedLimitInformation = 9
        JOB_OBJECT_UILIMIT_ALL = 0x000000FF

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

        class _BASIC_UI_RESTRICTIONS(ctypes.Structure):
            _fields_ = [("UIRestrictionsClass", ctypes.c_uint32)]

        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None

        info = _EXTENDED_LIMIT()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if hardened:
            info.BasicLimitInformation.LimitFlags |= (
                JOB_OBJECT_LIMIT_ACTIVE_PROCESS | JOB_OBJECT_LIMIT_PROCESS_MEMORY
            )
            info.BasicLimitInformation.ActiveProcessLimit = 8
            info.ProcessMemoryLimit = 2 * 1024 * 1024 * 1024
        ok = kernel32.SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            kernel32.CloseHandle(job)
            return None

        if hardened:
            ui = _BASIC_UI_RESTRICTIONS(UIRestrictionsClass=JOB_OBJECT_UILIMIT_ALL)
            if not kernel32.SetInformationJobObject(
                job,
                JobObjectBasicUIRestrictions,
                ctypes.byref(ui),
                ctypes.sizeof(ui),
            ):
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
                _win32_dlls()[0].TerminateJobObject(job_handle, 1)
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
                _win32_dlls()[0].CloseHandle(job_handle)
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


def build_linux_sandbox_cmd(
    cmd: Sequence[str],
    job_dir: Path | str,
    *,
    bwrap_path: str | None = None,
) -> list[str]:
    """Build bubblewrap command isolating network and restricting writes to job_dir (SB1)."""
    resolved_job = str(Path(job_dir).resolve())
    bwrap = bwrap_path or str(resolve_binary("bwrap") or "bwrap")
    return [
        bwrap,
        "--unshare-net",
        "--unshare-uts",
        "--ro-bind",
        "/",
        "/",
        "--bind",
        resolved_job,
        resolved_job,
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        posixpath.join("/", "tmp"),
        "--",
        *[str(x) for x in cmd],
    ]


def build_macos_sandbox_cmd(
    cmd: Sequence[str],
    job_dir: Path | str,
) -> tuple[list[str], str]:
    """Build macOS sandbox-exec command and Seatbelt profile denying network and restricting writes (SB1)."""
    resolved_job = str(Path(job_dir).resolve()).replace('"', '\\"')
    profile = (
        "(version 1)"
        "(deny default)"
        "(deny network*)"
        "(allow process-exec*)"
        "(allow process-fork)"
        "(allow sysctl-read)"
        "(allow mach-lookup)"
        "(allow file-read*)"
        f'(allow file-write* (subpath "{resolved_job}"))'
    )
    return ["sandbox-exec", "-f", "/dev/stdin", *[str(x) for x in cmd]], profile


class _Win32SandboxedProcess:
    """Minimal Popen-compatible wrapper around a Win32 CreateProcessW handle for _ACTIVE_PROCS/OP2."""

    def __init__(
        self,
        pid: int,
        proc_handle: int,
        stdout_read_fd: int,
        stderr_read_fd: int,
        *,
        text: bool,
    ) -> None:
        self.pid = pid
        self._proc_handle = proc_handle
        self._stdout_fd = stdout_read_fd
        self._stderr_fd = stderr_read_fd
        self._text = text
        self.returncode: int | None = None

    def kill(self) -> None:
        if sys.platform == "win32" and self._proc_handle:
            try:
                _win32_dlls()[0].TerminateProcess(self._proc_handle, 1)
            except Exception:
                pass

    def communicate(self, timeout: float | None = None) -> tuple[Any, Any]:
        stdout_chunks: list[bytes] = []
        stderr_chunks: list[bytes] = []

        def _drain(fd: int, sink: list[bytes]) -> None:
            try:
                with os.fdopen(fd, "rb") as stream:
                    sink.append(stream.read())
            except OSError:
                pass

        t_out = threading.Thread(target=_drain, args=(self._stdout_fd, stdout_chunks), daemon=True)
        t_err = threading.Thread(target=_drain, args=(self._stderr_fd, stderr_chunks), daemon=True)
        t_out.start()
        t_err.start()

        kernel32, _, _ = _win32_dlls()
        wait_ms = 0xFFFFFFFF if timeout is None else max(1, int(timeout * 1000))
        wait_res = kernel32.WaitForSingleObject(self._proc_handle, wait_ms)
        if wait_res == 0x00000102:  # WAIT_TIMEOUT
            raise subprocess.TimeoutExpired(cmd=[], timeout=timeout or 0)

        exit_code = wintypes.DWORD(1)
        kernel32.GetExitCodeProcess(self._proc_handle, ctypes.byref(exit_code))
        self.returncode = int(exit_code.value)

        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)

        out_b = b"".join(stdout_chunks)
        err_b = b"".join(stderr_chunks)
        if self._text:
            return out_b.decode("utf-8", errors="replace"), err_b.decode("utf-8", errors="replace")
        return out_b, err_b

    def close(self) -> None:
        if sys.platform == "win32" and self._proc_handle:
            try:
                _win32_dlls()[0].CloseHandle(self._proc_handle)
            except Exception:
                pass
            self._proc_handle = 0


def _win32_set_sid_acl(
    path: Path,
    sid_ptr: ctypes.c_void_p,
    access_mask: int,
    inherit: bool,
    *,
    access_mode: int,
) -> None:
    """Grant or revoke explicit Win32 DACL entry on path for the given SID using advapi32."""
    kernel32, advapi32, _ = _win32_dlls()

    SE_FILE_OBJECT = 1
    DACL_SECURITY_INFORMATION = 0x00000004
    TRUSTEE_IS_SID = 0
    TRUSTEE_IS_WELL_KNOWN_GROUP = 5
    SUB_CONTAINERS_AND_OBJECTS_INHERIT = 0x3
    NO_INHERITANCE = 0x0

    class _TRUSTEE_W(ctypes.Structure):
        _fields_ = [
            ("pMultipleTrustee", ctypes.c_void_p),
            ("MultipleTrusteeOperation", ctypes.c_int),
            ("TrusteeForm", ctypes.c_int),
            ("TrusteeType", ctypes.c_int),
            ("ptstrName", ctypes.c_void_p),
        ]

    class _EXPLICIT_ACCESS_W(ctypes.Structure):
        _fields_ = [
            ("grfAccessPermissions", wintypes.DWORD),
            ("grfAccessMode", ctypes.c_int),
            ("grfInheritance", wintypes.DWORD),
            ("Trustee", _TRUSTEE_W),
        ]

    old_dacl = ctypes.c_void_p()
    sec_desc = ctypes.c_void_p()
    err = advapi32.GetNamedSecurityInfoW(
        str(path),
        SE_FILE_OBJECT,
        DACL_SECURITY_INFORMATION,
        None,
        None,
        ctypes.byref(old_dacl),
        None,
        ctypes.byref(sec_desc),
    )
    if err != 0:
        raise OSError(f"GetNamedSecurityInfoW failed for {path}: {err}")

    try:
        ea = _EXPLICIT_ACCESS_W()
        ea.grfAccessPermissions = access_mask
        ea.grfAccessMode = access_mode
        ea.grfInheritance = SUB_CONTAINERS_AND_OBJECTS_INHERIT if inherit else NO_INHERITANCE
        ea.Trustee.pMultipleTrustee = None
        ea.Trustee.MultipleTrusteeOperation = 0
        ea.Trustee.TrusteeForm = TRUSTEE_IS_SID
        ea.Trustee.TrusteeType = TRUSTEE_IS_WELL_KNOWN_GROUP
        ea.Trustee.ptstrName = sid_ptr

        new_dacl = ctypes.c_void_p()
        err = advapi32.SetEntriesInAclW(1, ctypes.byref(ea), old_dacl, ctypes.byref(new_dacl))
        if err != 0:
            raise OSError(f"SetEntriesInAclW failed for {path}: {err}")
        try:
            err = advapi32.SetNamedSecurityInfoW(
                str(path),
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION,
                None,
                None,
                new_dacl,
                None,
            )
            if err != 0:
                raise OSError(f"SetNamedSecurityInfoW failed for {path}: {err}")
        finally:
            if new_dacl.value:
                kernel32.LocalFree(new_dacl)
    finally:
        if sec_desc.value:
            kernel32.LocalFree(sec_desc)


def _win32_grant_sid_acl(path: Path, sid_ptr: ctypes.c_void_p, access_mask: int, inherit: bool) -> None:
    """Grant explicit Win32 DACL entry on path for the given SID using advapi32."""
    _win32_set_sid_acl(path, sid_ptr, access_mask, inherit, access_mode=1)  # GRANT_ACCESS


def _win32_revoke_sid_acl(path: Path, sid_ptr: ctypes.c_void_p) -> None:
    """Revoke explicit Win32 DACL entry on path for the given SID using advapi32."""
    _win32_set_sid_acl(path, sid_ptr, 0, False, access_mode=4)  # REVOKE_ACCESS


_APPCONTAINER_PROFILE = "AutoClipper.MediaSandbox"
_APPCONTAINER_RX_CACHE: set[Path] = set()
_APPCONTAINER_LOCK = threading.Lock()


def _run_win32_appcontainer(
    exec_cmd: list[str],
    job_dir: Path,
    *,
    read_paths: Sequence[Path | str],
    safe_env: dict[str, str],
    cwd: Path | str | None,
    timeout: int,
    text: bool,
) -> subprocess.CompletedProcess:
    """Execute command inside a zero-network Win32 AppContainer with RW strictly on job_dir (SB1)."""
    import msvcrt
    import uuid

    kernel32, advapi32, userenv = _win32_dlls()

    profile_name = f"{_APPCONTAINER_PROFILE}.{uuid.uuid4().hex[:12]}"
    app_sid = ctypes.c_void_p()
    hr = userenv.CreateAppContainerProfile(
        profile_name,
        "AutoClipper Sandbox",
        "Zero-network media sandbox",
        None,
        0,
        ctypes.byref(app_sid),
    )
    if hr < 0:
        raise OSError(f"CreateAppContainerProfile failed: HRESULT=0x{hr & 0xFFFFFFFF:08x}")

    granted_transient: list[Path] = []
    try:
        FILE_GENERIC_READ = 0x00120089
        FILE_GENERIC_WRITE = 0x00120116
        FILE_GENERIC_EXECUTE = 0x001200A0
        DELETE = 0x00010000
        FILE_GENERIC_RW_DELETE = FILE_GENERIC_READ | FILE_GENERIC_WRITE | DELETE
        FILE_GENERIC_READ_EXEC = FILE_GENERIC_READ | FILE_GENERIC_EXECUTE

        # SB1: job_dir gets RWD only (never EXECUTE)
        _win32_grant_sid_acl(job_dir, app_sid, FILE_GENERIC_RW_DELETE, inherit=True)

        # Unconditionally resolve bare binary names (e.g. 'ffmpeg', 'ffprobe') so DLL dirs get RX
        resolved_exe = resolve_binary(exec_cmd[0])
        if resolved_exe is None:
            cand = Path(exec_cmd[0])
            if cand.is_file():
                resolved_exe = cand.resolve()
        if resolved_exe is not None:
            exec_cmd = [str(resolved_exe), *exec_cmd[1:]]
            rx_dirs: list[Path] = [resolved_exe.parent]
            if "python" in resolved_exe.stem.lower():
                rx_dirs.extend([Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve()])
            windir = os.environ.get("WINDIR", r"C:\Windows").lower()
            for p in rx_dirs:
                if (
                    p != job_dir
                    and p.exists()
                    and p not in granted_transient
                    and not str(p).lower().startswith(windir)
                ):
                    _win32_grant_sid_acl(p, app_sid, FILE_GENERIC_READ_EXEC, inherit=True)
                    granted_transient.append(p)

        # SB1: read_paths and cwd outside job_dir get READ only (never WRITE or EXECUTE)
        r_paths: list[Path] = []
        for rp in read_paths:
            p = Path(rp).resolve()
            if p.exists():
                r_paths.append(p)
        if cwd is not None:
            cp = Path(cwd).resolve()
            if cp.exists() and cp != job_dir:
                r_paths.append(cp)

        for p in r_paths:
            if p == job_dir or p in granted_transient:
                continue
            _win32_grant_sid_acl(p, app_sid, FILE_GENERIC_READ, inherit=p.is_dir())
            granted_transient.append(p)

        class _SECURITY_ATTRIBUTES(ctypes.Structure):
            _fields_ = [
                ("nLength", wintypes.DWORD),
                ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL),
            ]

        class _SECURITY_CAPABILITIES(ctypes.Structure):
            _fields_ = [
                ("AppContainerSid", ctypes.c_void_p),
                ("Capabilities", ctypes.c_void_p),
                ("CapabilityCount", wintypes.DWORD),
                ("Reserved", wintypes.DWORD),
            ]

        class _STARTUPINFOW(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("lpReserved", wintypes.LPWSTR),
                ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR),
                ("dwX", wintypes.DWORD),
                ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD),
                ("dwYSize", wintypes.DWORD),
                ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD),
                ("dwFillAttribute", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD),
                ("cbReserved2", wintypes.WORD),
                ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
                ("hStdInput", wintypes.HANDLE),
                ("hStdOutput", wintypes.HANDLE),
                ("hStdError", wintypes.HANDLE),
            ]

        class _STARTUPINFOEXW(ctypes.Structure):
            _fields_ = [
                ("StartupInfo", _STARTUPINFOW),
                ("lpAttributeList", ctypes.c_void_p),
            ]

        class _PROCESS_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("hProcess", wintypes.HANDLE),
                ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD),
                ("dwThreadId", wintypes.DWORD),
            ]

        sa = _SECURITY_ATTRIBUTES()
        sa.nLength = ctypes.sizeof(_SECURITY_ATTRIBUTES)
        sa.lpSecurityDescriptor = None
        sa.bInheritHandle = True

        out_r, out_w = wintypes.HANDLE(), wintypes.HANDLE()
        err_r, err_w = wintypes.HANDLE(), wintypes.HANDLE()
        if not kernel32.CreatePipe(ctypes.byref(out_r), ctypes.byref(out_w), ctypes.byref(sa), 0):
            raise OSError("CreatePipe stdout failed")
        if not kernel32.CreatePipe(ctypes.byref(err_r), ctypes.byref(err_w), ctypes.byref(sa), 0):
            kernel32.CloseHandle(out_r)
            kernel32.CloseHandle(out_w)
            raise OSError("CreatePipe stderr failed")

        HANDLE_FLAG_INHERIT = 0x00000001
        kernel32.SetHandleInformation(out_r, HANDLE_FLAG_INHERIT, 0)
        kernel32.SetHandleInformation(err_r, HANDLE_FLAG_INHERIT, 0)

        GENERIC_READ = 0x80000000
        FILE_SHARE_READ_WRITE = 0x00000003
        OPEN_EXISTING = 3
        nul_in = kernel32.CreateFileW(
            "NUL", GENERIC_READ, FILE_SHARE_READ_WRITE, ctypes.byref(sa), OPEN_EXISTING, 0, None
        )

        attr_size = ctypes.c_size_t(0)
        kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(attr_size))
        attr_buf = ctypes.create_string_buffer(attr_size.value)
        if not kernel32.InitializeProcThreadAttributeList(attr_buf, 1, 0, ctypes.byref(attr_size)):
            raise OSError("InitializeProcThreadAttributeList failed")

        try:
            sec_caps = _SECURITY_CAPABILITIES()
            sec_caps.AppContainerSid = app_sid
            sec_caps.Capabilities = None
            sec_caps.CapabilityCount = 0
            sec_caps.Reserved = 0

            PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES = 0x00020009
            if not kernel32.UpdateProcThreadAttribute(
                attr_buf,
                0,
                PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES,
                ctypes.byref(sec_caps),
                ctypes.sizeof(sec_caps),
                None,
                None,
            ):
                raise OSError("UpdateProcThreadAttribute failed")

            si = _STARTUPINFOEXW()
            si.StartupInfo.cb = ctypes.sizeof(_STARTUPINFOEXW)
            si.StartupInfo.dwFlags = 0x00000100  # STARTF_USESTDHANDLES
            si.StartupInfo.hStdInput = nul_in
            si.StartupInfo.hStdOutput = out_w
            si.StartupInfo.hStdError = err_w
            si.lpAttributeList = ctypes.cast(attr_buf, ctypes.c_void_p)

            env_str = "\0".join(f"{k}={v}" for k, v in safe_env.items()) + "\0\0"
            env_buf = ctypes.create_unicode_buffer(env_str)
            cmd_line = subprocess.list2cmdline(exec_cmd)
            cwd_str = str(cwd) if cwd is not None else str(job_dir)
            pi = _PROCESS_INFORMATION()

            EXTENDED_STARTUPINFO_PRESENT = 0x00080000
            CREATE_UNICODE_ENVIRONMENT = 0x00000400
            CREATE_NO_WINDOW = 0x08000000

            ok = kernel32.CreateProcessW(
                None,
                cmd_line,
                None,
                None,
                True,
                EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT | CREATE_NO_WINDOW,
                env_buf,
                cwd_str,
                ctypes.byref(si),
                ctypes.byref(pi),
            )
            if not ok:
                err_code = ctypes.get_last_error()
                raise OSError(f"CreateProcessW(AppContainer) failed: winerror={err_code}")
        finally:
            kernel32.DeleteProcThreadAttributeList(attr_buf)
            kernel32.CloseHandle(out_w)
            kernel32.CloseHandle(err_w)
            if nul_in and nul_in != wintypes.HANDLE(-1).value:
                kernel32.CloseHandle(nul_in)

        kernel32.CloseHandle(pi.hThread)
        out_fd = msvcrt.open_osfhandle(out_r.value, os.O_RDONLY)
        err_fd = msvcrt.open_osfhandle(err_r.value, os.O_RDONLY)
        proc = _Win32SandboxedProcess(int(pi.dwProcessId), int(pi.hProcess), out_fd, err_fd, text=text)
        job_handle = _attach_win32_job_object(proc.pid)
        proc_any: Any = proc
        with _ACTIVE_LOCK:
            _ACTIVE_PROCS[proc.pid] = (proc_any, job_handle)

        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            _kill_process_tree(proc_any, job_handle)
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
            proc.close()
            if job_handle:
                try:
                    kernel32.CloseHandle(job_handle)
                except Exception:
                    pass

        return subprocess.CompletedProcess(
            args=exec_cmd,
            returncode=proc.returncode if proc.returncode is not None else 1,
            stdout=stdout,
            stderr=stderr,
        )
    finally:
        for p in reversed(granted_transient):
            try:
                _win32_revoke_sid_acl(p, app_sid)
            except OSError:
                pass
        if app_sid.value:
            advapi32.FreeSid(app_sid)
        try:
            userenv.DeleteAppContainerProfile(profile_name)
        except OSError:
            pass


def _win32_set_low_mandatory_label(path: Path) -> None:
    """Apply Low Mandatory Label (S:(ML;;NW;;;LW)) to job_dir so Low-Integrity processes can write only there."""
    kernel32, advapi32, _ = _win32_dlls()
    SDDL_REVISION_1 = 1
    SE_FILE_OBJECT = 1
    LABEL_SECURITY_INFORMATION = 0x00000010

    p_sd = ctypes.c_void_p()
    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        "S:(ML;;NW;;;LW)", SDDL_REVISION_1, ctypes.byref(p_sd), None
    ):
        raise OSError(f"ConvertStringSecurityDescriptorToSecurityDescriptorW failed: winerror={ctypes.get_last_error()}")
    try:
        sacl_present = wintypes.BOOL()
        p_sacl = ctypes.c_void_p()
        sacl_defaulted = wintypes.BOOL()
        if not advapi32.GetSecurityDescriptorSacl(
            p_sd, ctypes.byref(sacl_present), ctypes.byref(p_sacl), ctypes.byref(sacl_defaulted)
        ):
            raise OSError(f"GetSecurityDescriptorSacl failed: winerror={ctypes.get_last_error()}")
        err = advapi32.SetNamedSecurityInfoW(
            str(path), SE_FILE_OBJECT, LABEL_SECURITY_INFORMATION, None, None, None, p_sacl
        )
        if err != 0:
            raise OSError(f"SetNamedSecurityInfoW(LABEL_SECURITY_INFORMATION) failed: winerror={err}")
    finally:
        kernel32.LocalFree(p_sd)


def _run_win32_restricted_low_integrity(
    exec_cmd: list[str],
    job_dir: Path,
    *,
    safe_env: dict[str, str],
    cwd: Path | str | None,
    timeout: int,
    text: bool,
) -> subprocess.CompletedProcess:
    """Run a child under Low-Integrity (S-1-16-4096) CreateRestrictedToken + Hardened Job Object (SB1)."""
    import msvcrt

    kernel32, advapi32, _ = _win32_dlls()

    _win32_set_low_mandatory_label(job_dir)

    TOKEN_ASSIGN_PRIMARY = 0x0001
    TOKEN_DUPLICATE = 0x0002
    TOKEN_QUERY = 0x0008
    TOKEN_ADJUST_DEFAULT = 0x0080
    DISABLE_MAX_PRIVILEGE = 0x1
    TokenIntegrityLevel = 25
    SE_GROUP_INTEGRITY = 0x00000020
    SE_GROUP_INTEGRITY_ENABLED = 0x00000040

    class _SID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", ctypes.c_uint32)]

    class _TOKEN_MANDATORY_LABEL(ctypes.Structure):
        _fields_ = [("Label", _SID_AND_ATTRIBUTES)]

    class _STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD),
            ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD),
            ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD),
            ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
            ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class _PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE),
            ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD),
            ("dwThreadId", wintypes.DWORD),
        ]

    class _SECURITY_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("nLength", wintypes.DWORD),
            ("lpSecurityDescriptor", ctypes.c_void_p),
            ("bInheritHandle", wintypes.BOOL),
        ]

    h_token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(),
        TOKEN_ASSIGN_PRIMARY | TOKEN_DUPLICATE | TOKEN_QUERY | TOKEN_ADJUST_DEFAULT,
        ctypes.byref(h_token),
    ):
        raise OSError(f"OpenProcessToken failed: winerror={ctypes.get_last_error()}")

    h_restricted = wintypes.HANDLE()
    try:
        if not advapi32.CreateRestrictedToken(
            h_token, DISABLE_MAX_PRIVILEGE, 0, None, 0, None, 0, None, ctypes.byref(h_restricted)
        ):
            raise OSError(f"CreateRestrictedToken failed: winerror={ctypes.get_last_error()}")
    finally:
        kernel32.CloseHandle(h_token)

    try:
        low_sid = ctypes.c_void_p()
        if not advapi32.ConvertStringSidToSidW("S-1-16-4096", ctypes.byref(low_sid)):
            raise OSError(f"ConvertStringSidToSidW(S-1-16-4096) failed: winerror={ctypes.get_last_error()}")
        try:
            tml = _TOKEN_MANDATORY_LABEL()
            tml.Label.Sid = low_sid
            tml.Label.Attributes = SE_GROUP_INTEGRITY | SE_GROUP_INTEGRITY_ENABLED
            if not advapi32.SetTokenInformation(
                h_restricted, TokenIntegrityLevel, ctypes.byref(tml), ctypes.sizeof(tml)
            ):
                raise OSError(f"SetTokenInformation(TokenIntegrityLevel) failed: winerror={ctypes.get_last_error()}")
        finally:
            kernel32.LocalFree(low_sid)

        sa = _SECURITY_ATTRIBUTES()
        sa.nLength = ctypes.sizeof(_SECURITY_ATTRIBUTES)
        sa.bInheritHandle = True
        sa.lpSecurityDescriptor = None

        out_r, out_w = wintypes.HANDLE(), wintypes.HANDLE()
        err_r, err_w = wintypes.HANDLE(), wintypes.HANDLE()
        if not kernel32.CreatePipe(ctypes.byref(out_r), ctypes.byref(out_w), ctypes.byref(sa), 0):
            raise OSError("CreatePipe(stdout) failed")
        if not kernel32.CreatePipe(ctypes.byref(err_r), ctypes.byref(err_w), ctypes.byref(sa), 0):
            kernel32.CloseHandle(out_r)
            kernel32.CloseHandle(out_w)
            raise OSError("CreatePipe(stderr) failed")

        HANDLE_FLAG_INHERIT = 0x00000001
        kernel32.SetHandleInformation(out_r, HANDLE_FLAG_INHERIT, 0)
        kernel32.SetHandleInformation(err_r, HANDLE_FLAG_INHERIT, 0)

        GENERIC_READ = 0x80000000
        FILE_SHARE_READ_WRITE = 0x00000003
        OPEN_EXISTING = 3
        nul_in = kernel32.CreateFileW(
            "NUL", GENERIC_READ, FILE_SHARE_READ_WRITE, ctypes.byref(sa), OPEN_EXISTING, 0, None
        )

        si = _STARTUPINFOW()
        si.cb = ctypes.sizeof(_STARTUPINFOW)
        si.dwFlags = 0x00000100  # STARTF_USESTDHANDLES
        si.hStdInput = nul_in
        si.hStdOutput = out_w
        si.hStdError = err_w

        env_str = "\0".join(f"{k}={v}" for k, v in safe_env.items()) + "\0\0"
        env_buf = ctypes.create_unicode_buffer(env_str)
        cmd_line = subprocess.list2cmdline(exec_cmd)
        cwd_str = str(cwd) if cwd is not None else str(job_dir)
        pi = _PROCESS_INFORMATION()

        CREATE_SUSPENDED = 0x00000004
        CREATE_UNICODE_ENVIRONMENT = 0x00000400
        CREATE_NO_WINDOW = 0x08000000

        try:
            ok = advapi32.CreateProcessAsUserW(
                h_restricted,
                None,
                cmd_line,
                None,
                None,
                True,
                CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT | CREATE_NO_WINDOW,
                env_buf,
                cwd_str,
                ctypes.byref(si),
                ctypes.byref(pi),
            )
            if not ok:
                raise OSError(f"CreateProcessAsUserW(LowIntegrity) failed: winerror={ctypes.get_last_error()}")
        finally:
            kernel32.CloseHandle(out_w)
            kernel32.CloseHandle(err_w)
            if nul_in and nul_in != wintypes.HANDLE(-1).value:
                kernel32.CloseHandle(nul_in)
    finally:
        kernel32.CloseHandle(h_restricted)

    job_handle = _attach_win32_job_object(int(pi.dwProcessId), hardened=True)
    kernel32.ResumeThread(pi.hThread)
    kernel32.CloseHandle(pi.hThread)

    out_fd = msvcrt.open_osfhandle(out_r.value, os.O_RDONLY)
    err_fd = msvcrt.open_osfhandle(err_r.value, os.O_RDONLY)
    proc = _Win32SandboxedProcess(int(pi.dwProcessId), int(pi.hProcess), out_fd, err_fd, text=text)
    proc_any: Any = proc
    with _ACTIVE_LOCK:
        _ACTIVE_PROCS[proc.pid] = (proc_any, job_handle)

    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _kill_process_tree(proc_any, job_handle)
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
        proc.close()
        if job_handle:
            try:
                kernel32.CloseHandle(job_handle)
            except Exception:
                pass

    return subprocess.CompletedProcess(
        args=exec_cmd,
        returncode=proc.returncode if proc.returncode is not None else 1,
        stdout=stdout,
        stderr=stderr,
    )


def launch_sandboxed(
    cmd: Sequence[str],
    job_dir: Path | str,
    timeout: int = 300,
    cwd: Path | str | None = None,
    *,
    extra_env: dict[str, str] | None = None,
    text: bool = True,
    read_paths: Sequence[Path | str] = (),
) -> subprocess.CompletedProcess:
    """Execute a command inside an OS-level zero-network, job_dir-scoped sandbox (SB1, OP2)."""
    exec_cmd = prepare_command(cmd)
    resolved_job = Path(job_dir).resolve()
    resolved_job.mkdir(parents=True, exist_ok=True)
    safe_env = build_safe_env(extra_env)

    if sys.platform == "win32":
        exe_path = resolve_binary(exec_cmd[0])
        if exe_path is not None and exe_path in _APPCONTAINER_INCOMPATIBLE_EXES:
            return _run_win32_restricted_low_integrity(
                exec_cmd,
                resolved_job,
                safe_env=safe_env,
                cwd=cwd,
                timeout=timeout,
                text=text,
            )
        try:
            res = _run_win32_appcontainer(
                exec_cmd,
                resolved_job,
                read_paths=read_paths,
                safe_env=safe_env,
                cwd=cwd,
                timeout=timeout,
                text=text,
            )
            if (res.returncode & 0xFFFFFFFF) == _STATUS_DLL_INIT_FAILED:
                logger.warning(
                    "Win32 AppContainer failed with 0xC0000142 for %s; caching and falling back to Low-Integrity RestrictedToken sandbox",
                    exe_path or exec_cmd[0],
                )
                if exe_path is not None:
                    _APPCONTAINER_INCOMPATIBLE_EXES.add(exe_path)
                return _run_win32_restricted_low_integrity(
                    exec_cmd,
                    resolved_job,
                    safe_env=safe_env,
                    cwd=cwd,
                    timeout=timeout,
                    text=text,
                )
            return res
        except subprocess.TimeoutExpired:
            raise
        except Exception as exc:
            logger.warning(
                "Win32 AppContainer sandbox unavailable (%s); falling back to Job Object + safe env",
                exc,
            )
            return run(exec_cmd, timeout=timeout, cwd=cwd or resolved_job, extra_env=extra_env, text=text)

    if sys.platform.startswith("linux"):
        bwrap = resolve_binary("bwrap")
        if bwrap is not None:
            wrapped = build_linux_sandbox_cmd(exec_cmd, resolved_job, bwrap_path=str(bwrap))
            return run(wrapped, timeout=timeout, cwd=cwd or resolved_job, extra_env=extra_env, text=text)
        logger.warning("bubblewrap (bwrap) not found on Linux; falling back to unsandboxed proc.run")
        return run(exec_cmd, timeout=timeout, cwd=cwd or resolved_job, extra_env=extra_env, text=text)

    if sys.platform == "darwin":
        sandbox_cmd, profile = build_macos_sandbox_cmd(exec_cmd, resolved_job)
        proc = subprocess.Popen(
            sandbox_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=text,
            errors="replace" if text else None,
            cwd=cwd or resolved_job,
            env=safe_env,
            start_new_session=True,
        )
        with _ACTIVE_LOCK:
            _ACTIVE_PROCS[proc.pid] = (proc, None)
        try:
            stdin_payload: Any = profile if text else profile.encode("utf-8")
            stdout, stderr = proc.communicate(input=stdin_payload, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            _kill_process_tree(proc, None)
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
        return subprocess.CompletedProcess(
            args=exec_cmd,
            returncode=proc.returncode,
            stdout=stdout,
            stderr=stderr,
        )

    return run(exec_cmd, timeout=timeout, cwd=cwd or resolved_job, extra_env=extra_env, text=text)
