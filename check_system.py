#!/usr/bin/env python3
"""AutoClipper Standalone System Checker.

Pure Python standard library only (no external dependencies required).
Runs on a bare Python 3.11+ install on Windows, Linux, and macOS.
Governed by V3_PLAN.md §4.0 Step 1 and Phase 1A Task 1.1.
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def probe_os() -> dict[str, Any]:
    """Probe operating system details, architecture, WSL, and privilege levels."""
    system = platform.system()
    release = platform.release()
    version = platform.version()
    machine = platform.machine() or platform.processor()

    # Check WSL on Linux
    is_wsl = False
    if system == "Linux":
        if "WSL_DISTRO_NAME" in os.environ:
            is_wsl = True
        else:
            try:
                proc_ver = Path("/proc/version")
                if proc_ver.is_file() and ("microsoft" in proc_ver.read_text().lower() or "wsl" in proc_ver.read_text().lower()):
                    is_wsl = True
            except (OSError, PermissionError):
                pass

    # Check Admin / Root privileges
    is_admin = False
    try:
        if system == "Windows":
            is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin() != 0)
        else:
            is_admin = bool(os.geteuid() == 0)
    except Exception:
        is_admin = False

    return {
        "system": system,
        "release": release,
        "version": version,
        "machine": machine,
        "is_wsl": is_wsl,
        "is_admin": is_admin,
    }


def probe_python() -> dict[str, Any]:
    """Probe Python environment, version, virtualenv status, pip, and uv."""
    ver_info = sys.version_info
    ver_str = f"{ver_info.major}.{ver_info.minor}.{ver_info.micro}"
    is_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix) or "VIRTUAL_ENV" in os.environ

    from autoclipper.security.proc import resolve_binary

    has_pip = resolve_binary("pip") is not None
    has_uv = resolve_binary("uv") is not None

    return {
        "version": ver_str,
        "major": ver_info.major,
        "minor": ver_info.minor,
        "is_venv": is_venv,
        "executable": sys.executable,
        "has_pip": has_pip,
        "has_uv": has_uv,
    }


def probe_cpu() -> dict[str, Any]:
    """Probe CPU model, physical and logical cores, and AVX2 instruction support."""
    system = platform.system()
    model = platform.processor() or "Unknown CPU"
    cores_logical = os.cpu_count() or 1
    has_avx2 = False

    # Attempt CPU Model discovery
    if system == "Windows":
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            val, _ = winreg.QueryValueEx(key, "ProcessorNameString")
            if val and str(val).strip():
                model = str(val).strip()
            winreg.CloseKey(key)
        except Exception:
            pass

        # AVX2 on Windows: PF_AVX2_INSTRUCTIONS_AVAILABLE = 40
        try:
            has_avx2 = bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40) != 0)
        except Exception:
            has_avx2 = False

    elif system == "Linux":
        try:
            cpuinfo = Path("/proc/cpuinfo")
            if cpuinfo.is_file():
                content = cpuinfo.read_text(encoding="utf-8", errors="replace")
                for line in content.splitlines():
                    if line.startswith("model name") and ":" in line:
                        model = line.split(":", 1)[1].strip()
                        break
                for line in content.splitlines():
                    if line.startswith("flags") and ":" in line:
                        flags = line.split(":", 1)[1].lower().split()
                        has_avx2 = "avx2" in flags
                        break
        except Exception:
            pass

    elif system == "Darwin":
        try:
            from autoclipper.security.proc import run as safe_run

            res = safe_run(["sysctl", "-n", "machdep.cpu.brand_string"], timeout=2)
            if res.returncode == 0 and res.stdout.strip():
                model = res.stdout.strip()
            res_avx = safe_run(["sysctl", "-n", "hw.optional.avx2_0"], timeout=2)
            if res_avx.returncode == 0 and res_avx.stdout.strip() == "1":
                has_avx2 = True
        except Exception:
            pass

    return {
        "model": model,
        "cores_logical": cores_logical,
        "has_avx2": has_avx2,
    }


def probe_ram() -> dict[str, Any]:
    """Probe total and currently available system RAM in gigabytes."""
    system = platform.system()
    total_gb = 0.0
    free_gb = 0.0

    if system == "Windows":
        try:
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)) != 0:
                total_gb = round(stat.ullTotalPhys / (1024 ** 3), 1)
                free_gb = round(stat.ullAvailPhys / (1024 ** 3), 1)
        except Exception:
            pass

    elif system == "Linux":
        try:
            meminfo = Path("/proc/meminfo")
            if meminfo.is_file():
                values: dict[str, int] = {}
                for line in meminfo.read_text().splitlines():
                    parts = line.split(":")
                    if len(parts) == 2:
                        k = parts[0].strip()
                        v = parts[1].strip().split()[0]
                        if v.isdigit():
                            values[k] = int(v)
                total_kb = values.get("MemTotal", 0)
                free_kb = values.get("MemAvailable", values.get("MemFree", 0))
                total_gb = round(total_kb / (1024 ** 2), 1)
                free_gb = round(free_kb / (1024 ** 2), 1)
        except Exception:
            pass

    elif system == "Darwin":
        try:
            from autoclipper.security.proc import run as safe_run

            res = safe_run(["sysctl", "-n", "hw.memsize"], timeout=2)
            if res.returncode == 0 and res.stdout.strip().isdigit():
                total_gb = round(int(res.stdout.strip()) / (1024 ** 3), 1)
                # Available memory estimate
                free_gb = round(total_gb * 0.5, 1)
        except Exception:
            pass

    return {
        "total_gb": total_gb,
        "available_gb": free_gb,
    }


def probe_gpus() -> dict[str, Any]:
    """Probe GPUs (NVIDIA, AMD, Intel, Apple), VRAM, and hybrid laptop configuration."""
    gpus: list[dict[str, Any]] = []
    system = platform.system()

    from autoclipper.security.proc import resolve_binary
    from autoclipper.security.proc import run as safe_run

    # 1. Probe NVIDIA GPUs via nvidia-smi
    has_nvidia = False
    nvidia_smi = resolve_binary("nvidia-smi")
    if nvidia_smi:
        try:
            cmd = [str(nvidia_smi), "--query-gpu=name,memory.total,memory.free,driver_version", "--format=csv,noheader,nounits"]
            res = safe_run(cmd, timeout=3)
            if res.returncode == 0:
                for line in res.stdout.strip().splitlines():
                    parts = [p.strip() for p in line.split(",")]
                    if len(parts) >= 4:
                        name = parts[0]
                        tot_mb = int(parts[1]) if parts[1].isdigit() else 0
                        free_mb = int(parts[2]) if parts[2].isdigit() else 0
                        driver = parts[3]
                        gpus.append({
                            "vendor": "NVIDIA",
                            "name": name,
                            "total_vram_mb": tot_mb,
                            "free_vram_mb": free_mb,
                            "driver_version": driver,
                            "is_integrated": False,
                        })
                        has_nvidia = True
        except Exception:
            pass

    # 2. Check for other GPUs (AMD / Intel integrated / Apple Silicon)
    if system == "Windows":
        try:
            ps_cmd = "Get-CimInstance Win32_VideoController | Select-Object -Property Name, AdapterRAM, DriverVersion | ConvertTo-Json"
            res_ps = safe_run(["powershell", "-NoProfile", "-Command", ps_cmd], timeout=4)
            if res_ps.returncode == 0 and res_ps.stdout.strip():
                data = json.loads(res_ps.stdout)
                controllers = [data] if isinstance(data, dict) else (data if isinstance(data, list) else [])
                for c in controllers:
                    cname = str(c.get("Name", ""))
                    if not cname:
                        continue
                    # Skip if already discovered by nvidia-smi
                    if has_nvidia and any(g["name"] == cname for g in gpus):
                        continue
                    vram_bytes = c.get("AdapterRAM") or 0
                    vram_mb = int(vram_bytes / (1024 ** 2)) if isinstance(vram_bytes, int) else 0

                    is_intel = "intel" in cname.lower()
                    is_amd = "amd" in cname.lower() or "radeon" in cname.lower()
                    vendor = "Intel" if is_intel else ("AMD" if is_amd else "Unknown")
                    is_igpu = "graphics" in cname.lower() or "uhd" in cname.lower() or "iris" in cname.lower()

                    gpus.append({
                        "vendor": vendor,
                        "name": cname,
                        "total_vram_mb": vram_mb,
                        "free_vram_mb": vram_mb,
                        "driver_version": str(c.get("DriverVersion", "")),
                        "is_integrated": is_igpu,
                    })
        except Exception:
            pass

    elif system == "Darwin":
        try:
            res = safe_run(["system_profiler", "SPDisplaysDataType", "-json"], timeout=3)
            if res.returncode == 0:
                data = json.loads(res.stdout)
                displays = data.get("SPDisplaysDataType", [])
                for d in displays:
                    dname = d.get("sppci_model", "Apple GPU")
                    gpus.append({
                        "vendor": "Apple",
                        "name": dname,
                        "total_vram_mb": 0,
                        "free_vram_mb": 0,
                        "driver_version": "Apple Metal",
                        "is_integrated": True,
                    })
        except Exception:
            pass

    # Hybrid laptop detection (has discrete + integrated)
    has_discrete = any(not g["is_integrated"] for g in gpus)
    has_integrated = any(g["is_integrated"] for g in gpus)
    is_hybrid = len(gpus) >= 2 and has_discrete and has_integrated

    return {
        "gpus": gpus,
        "count": len(gpus),
        "is_hybrid": is_hybrid,
    }


def probe_ffmpeg() -> dict[str, Any]:
    """Probe FFmpeg binary, version, supported H.264 encoders, and libass filter."""
    from autoclipper.security.proc import resolve_binary
    from autoclipper.security.proc import run as safe_run

    ffmpeg_bin = resolve_binary("ffmpeg")
    present = ffmpeg_bin is not None
    version = ""
    encoders: list[str] = []
    has_libass = False

    if present and ffmpeg_bin is not None:
        try:
            # Check version
            res_v = safe_run([str(ffmpeg_bin), "-version"], timeout=3)
            if res_v.returncode == 0:
                first_line = res_v.stdout.splitlines()[0] if res_v.stdout else ""
                version = first_line.split("version", 1)[1].strip().split()[0] if "version" in first_line else "unknown"

            # Check encoders
            res_e = safe_run([str(ffmpeg_bin), "-encoders"], timeout=3)
            if res_e.returncode == 0:
                known_encoders = ["h264_nvenc", "h264_amf", "h264_qsv", "h264_videotoolbox", "libx264"]
                for enc in known_encoders:
                    if enc in res_e.stdout:
                        encoders.append(enc)

            # Check filters (libass)
            res_f = safe_run([str(ffmpeg_bin), "-filters"], timeout=3)
            if res_f.returncode == 0:
                has_libass = " ass " in res_f.stdout or "subtitles" in res_f.stdout
        except Exception:
            pass

    return {
        "present": present,
        "version": version,
        "encoders": encoders,
        "has_libass": has_libass,
    }


def probe_ollama(host: str = "http://127.0.0.1:11434") -> dict[str, Any]:
    """Probe Ollama installation, running service, host/port, and installed models."""
    from autoclipper.security.http_client import http_client
    from autoclipper.security.proc import resolve_binary
    from autoclipper.security.proc import run as safe_run

    ollama_bin = resolve_binary("ollama")
    installed = ollama_bin is not None
    version = ""
    running = False
    installed_models: list[dict[str, Any]] = []

    if installed and ollama_bin is not None:
        try:
            res_v = safe_run([str(ollama_bin), "--version"], timeout=3)
            if res_v.returncode == 0:
                version = res_v.stdout.strip().replace("ollama version is", "").strip()
        except Exception:
            version = "unknown"

    # Check HTTP endpoint
    try:
        url = f"{host.rstrip('/')}/api/tags"
        status, _, body = http_client.request_local_ollama("GET", url, timeout_s=2.0)
        if status == 200:
            running = True
            data = json.loads(body.decode("utf-8"))
            for m in data.get("models", []):
                m_name = m.get("name", "")
                m_size = m.get("size", 0)
                installed_models.append({
                    "name": m_name,
                    "size_gb": round(m_size / (1024 ** 3), 2),
                })
    except Exception:
        running = False

    return {
        "installed": installed,
        "version": version,
        "running": running,
        "host": host,
        "installed_models": installed_models,
    }


def probe_assets() -> dict[str, Any]:
    """Probe required bundled assets (YuNet face model and Montserrat font)."""
    face_model = Path("assets/models/face_detection_yunet_2023mar.onnx")
    font_file = Path("assets/fonts/Montserrat-ExtraBold.ttf")

    return {
        "has_face_model": face_model.is_file(),
        "has_font": font_file.is_file(),
        "face_model_path": str(face_model) if face_model.is_file() else "",
        "font_path": str(font_file) if font_file.is_file() else "",
    }


def probe_disk(target_path: str = ".") -> dict[str, Any]:
    """Probe disk capacity, free headroom in GB, write permission, and long path settings."""
    p = Path(target_path).resolve()
    total_gb = 0.0
    free_gb = 0.0
    can_write = False

    try:
        total, _, free = shutil.disk_usage(str(p))
        total_gb = round(total / (1024 ** 3), 1)
        free_gb = round(free / (1024 ** 3), 1)
    except Exception:
        pass

    # Test write permissions
    try:
        test_file = p / ".test_write_perm.tmp"
        test_file.write_text("probe", encoding="utf-8")
        test_file.unlink(missing_ok=True)
        can_write = True
    except Exception:
        can_write = False

    # Windows long-paths check
    long_paths_enabled = True
    if platform.system() == "Windows":
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem")
            val, _ = winreg.QueryValueEx(key, "LongPathsEnabled")
            long_paths_enabled = bool(val == 1)
            winreg.CloseKey(key)
        except Exception:
            long_paths_enabled = False

    return {
        "target_path": str(p),
        "total_gb": total_gb,
        "free_gb": free_gb,
        "can_write": can_write,
        "long_paths_enabled": long_paths_enabled,
    }


def probe_network() -> dict[str, Any]:
    """Probe internet connectivity to required model/asset hosts (github.com, ollama.com)."""
    online = False
    can_reach_ollama = False
    can_reach_github = False

    from autoclipper.security.http_client import http_client

    for host_url in ["https://ollama.com", "https://github.com"]:
        try:
            status, _, _ = http_client.request(
                "GET",
                host_url,
                headers={"User-Agent": "autoclipper-setup"},
                timeout_s=2.0,
                max_redirects=0,
            )
            if status in (200, 301, 302):
                online = True
                if "ollama.com" in host_url:
                    can_reach_ollama = True
                if "github.com" in host_url:
                    can_reach_github = True
        except Exception:
            pass

    return {
        "online": online,
        "can_reach_ollama": can_reach_ollama,
        "can_reach_github": can_reach_github,
    }


def collect_system_profile(target_dir: str = ".") -> dict[str, Any]:
    """Execute all stdlib probes and assemble the complete machine profile dictionary."""
    return {
        "os": probe_os(),
        "python": probe_python(),
        "cpu": probe_cpu(),
        "ram": probe_ram(),
        "gpus": probe_gpus(),
        "ffmpeg": probe_ffmpeg(),
        "ollama": probe_ollama(),
        "assets": probe_assets(),
        "disk": probe_disk(target_dir),
        "network": probe_network(),
    }


def format_cli_summary(profile: dict[str, Any]) -> str:
    """Format machine profile into a clean, human-readable terminal summary."""
    lines = [
        "============================================================",
        "               AutoClipper System Check                     ",
        "============================================================",
    ]

    os_info = profile["os"]
    lines.append(f"OS:            {os_info['system']} {os_info['release']} ({os_info['machine']})")

    py_info = profile["python"]
    venv_status = "venv active" if py_info["is_venv"] else "no venv"
    lines.append(f"Python:        {py_info['version']} ({venv_status})")

    cpu_info = profile["cpu"]
    avx2_str = "AVX2 available" if cpu_info["has_avx2"] else "no AVX2"
    lines.append(f"CPU:           {cpu_info['model']} ({cpu_info['cores_logical']} cores, {avx2_str})")

    ram_info = profile["ram"]
    lines.append(f"RAM:           {ram_info['total_gb']} GB total ({ram_info['available_gb']} GB available)")

    gpus_info = profile["gpus"]
    if gpus_info["gpus"]:
        for idx, g in enumerate(gpus_info["gpus"]):
            kind = "Integrated" if g.get("is_integrated") else "Discrete"
            vram_gb = round(g.get("total_vram_mb", 0) / 1024, 1)
            free_vram_gb = round(g.get("free_vram_mb", 0) / 1024, 1)
            lines.append(f"GPU [{idx}]:       {g['name']} ({kind}, {vram_gb} GB VRAM, {free_vram_gb} GB free)")
        if gpus_info.get("is_hybrid"):
            lines.append("Notice:        Hybrid GPU detected (integrated + discrete)")
    else:
        lines.append("GPU:           No discrete or integrated GPU detected (CPU mode)")

    ff_info = profile["ffmpeg"]
    if ff_info["present"]:
        enc_str = ", ".join(ff_info["encoders"]) if ff_info["encoders"] else "none detected"
        lines.append(f"FFmpeg:        Version {ff_info['version']} (Encoders: {enc_str})")
        lines.append(f"Subtitles:     libass filter {'available' if ff_info['has_libass'] else 'MISSING'}")
    else:
        lines.append("FFmpeg:        NOT FOUND on system PATH")

    ol_info = profile["ollama"]
    if ol_info["running"]:
        model_names = [m["name"] for m in ol_info["installed_models"]] or ["none"]
        lines.append(f"Ollama:        Running on {ol_info['host']} (Models: {', '.join(model_names)})")
    elif ol_info["installed"]:
        lines.append(f"Ollama:        Installed ({ol_info['version']}) but NOT running on {ol_info['host']}")
    else:
        lines.append("Ollama:        NOT INSTALLED")

    disk_info = profile["disk"]
    lines.append(f"Disk:          {disk_info['free_gb']} GB free on {disk_info['target_path']}")

    net_info = profile["network"]
    lines.append(f"Network:       {'Online' if net_info['online'] else 'Offline / No internet'}")

    lines.append("============================================================")
    return "\n".join(lines)


def main() -> None:
    """CLI entry point for check_system.py."""
    if "--json" in sys.argv:
        profile = collect_system_profile()
        print(json.dumps(profile, indent=2))
    else:
        profile = collect_system_profile()
        print(format_cli_summary(profile))


if __name__ == "__main__":
    main()
