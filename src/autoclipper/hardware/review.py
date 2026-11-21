"""AutoClipper Hardware Review and Verdict Engine.

Evaluates system profile against requirements rules in data/requirements.json.
Produces per-component and overall readiness verdicts with plain-language reasons and concrete fixes.
Governed by V3_PLAN.md §4.0 Step 2 and Phase 1A Task 1.2.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from autoclipper.hardware.profiler import SystemProfile


class VerdictStatus(str, Enum):
    READY = "ready"
    LIMITS = "limits"
    BLOCKING = "blocking"
    UNKNOWN = "unknown"

    @property
    def symbol(self) -> str:
        if self == VerdictStatus.READY:
            return "✅"
        if self == VerdictStatus.LIMITS:
            return "⚠️"
        if self == VerdictStatus.BLOCKING:
            return "❌"
        return "❔"

    @property
    def display_name(self) -> str:
        if self == VerdictStatus.READY:
            return "Ready"
        if self == VerdictStatus.LIMITS:
            return "Works with limits"
        if self == VerdictStatus.BLOCKING:
            return "Blocking"
        return "Unknown"


@dataclass
class ComponentVerdict:
    component: str
    name: str
    status: VerdictStatus
    headline: str
    reason: str | None = None
    fix: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "component": self.component,
            "name": self.name,
            "status": self.status.value,
            "headline": self.headline,
            "reason": self.reason,
            "fix": self.fix,
        }


@dataclass
class ReviewReport:
    overall: VerdictStatus
    verdicts: dict[str, ComponentVerdict] = field(default_factory=dict)

    @property
    def blocking_count(self) -> int:
        return sum(1 for v in self.verdicts.values() if v.status == VerdictStatus.BLOCKING)

    @property
    def limits_count(self) -> int:
        return sum(1 for v in self.verdicts.values() if v.status == VerdictStatus.LIMITS)

    @property
    def ready_count(self) -> int:
        return sum(1 for v in self.verdicts.values() if v.status == VerdictStatus.READY)

    @property
    def summary(self) -> str:
        if self.overall == VerdictStatus.READY:
            return "Ready"
        if self.overall == VerdictStatus.LIMITS:
            return f"Ready with limits ({self.limits_count} advisory notices)"
        return f"Not ready ({self.blocking_count} blocking issue{'s' if self.blocking_count > 1 else ''})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall": self.overall.value,
            "summary": self.summary,
            "blocking_count": self.blocking_count,
            "limits_count": self.limits_count,
            "ready_count": self.ready_count,
            "verdicts": {k: v.to_dict() for k, v in self.verdicts.items()},
        }

    def format_console(self) -> str:
        lines = [
            "------------------------------------------------",
            "AutoClipper System Review                       ",
            "------------------------------------------------",
        ]

        display_order = ["os", "python", "cpu", "ram", "gpu", "ffmpeg", "ollama", "disk", "network"]
        for comp in display_order:
            if comp in self.verdicts:
                v = self.verdicts[comp]
                padded_name = f"{v.name:<14}"
                padded_head = f"{v.headline:<32}"
                lines.append(f"{padded_name} {padded_head} {v.status.symbol}")
                if v.status in (VerdictStatus.LIMITS, VerdictStatus.BLOCKING):
                    if v.reason:
                        lines.append(f"  └─ Reason: {v.reason}")
                    if v.fix:
                        lines.append(f"  └─ Fix:    {v.fix}")

        lines.append("------------------------------------------------")
        lines.append(f"Verdict: {self.summary}")
        lines.append("------------------------------------------------")
        return "\n".join(lines)


def _load_requirements(req_path: Path | str | None = None) -> dict[str, Any]:
    if req_path:
        p = Path(req_path)
    else:
        # Default to data/requirements.json
        p = Path("data/requirements.json")
        if not p.is_file():
            # Check relative to module directory
            alt = Path(__file__).resolve().parent.parent.parent.parent / "data" / "requirements.json"
            if alt.is_file():
                p = alt

    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def review(
    target: SystemProfile | dict[str, Any],
    requirements_path: Path | str | None = None,
) -> ReviewReport:
    """Evaluate system profile against requirements rules and produce readiness verdicts."""
    data = target.to_dict() if isinstance(target, SystemProfile) else target
    rules = _load_requirements(requirements_path).get("components", {})

    verdicts: dict[str, ComponentVerdict] = {}

    # 1. OS Check
    os_info = data.get("os", {})
    os_name = os_info.get("system", "Unknown")
    is_wsl = os_info.get("is_wsl", False)
    os_desc = f"{os_name} {os_info.get('release', '')} ({os_info.get('machine', '')})"
    if is_wsl:
        verdicts["os"] = ComponentVerdict(
            component="os",
            name="OS",
            status=VerdictStatus.LIMITS,
            headline=f"{os_desc} [WSL]",
            reason="Running inside Windows Subsystem for Linux (WSL). GPU passthrough requires WSL2 with CUDA driver support.",
            fix="Ensure NVIDIA Windows GPU driver 535+ is installed on host for WSL2 CUDA acceleration.",
        )
    elif os_name in ("Windows", "Linux", "Darwin"):
        verdicts["os"] = ComponentVerdict(
            component="os",
            name="OS",
            status=VerdictStatus.READY,
            headline=os_desc,
        )
    else:
        verdicts["os"] = ComponentVerdict(
            component="os",
            name="OS",
            status=VerdictStatus.UNKNOWN,
            headline=os_desc,
            reason=f"Unrecognized operating system '{os_name}'.",
            fix="AutoClipper is supported on Windows 10/11, Linux (x86_64), and macOS.",
        )

    # 2. Python Check
    py_info = data.get("python", {})
    py_ver = py_info.get("version", "")
    major = py_info.get("major", 0)
    minor = py_info.get("minor", 0)
    is_venv = py_info.get("is_venv", False)

    py_rules = rules.get("python", {})
    if major == 3 and minor in (11, 12):
        if is_venv:
            verdicts["python"] = ComponentVerdict(
                component="python",
                name="Python",
                status=VerdictStatus.READY,
                headline=f"{py_ver} (venv active)",
            )
        else:
            verdicts["python"] = ComponentVerdict(
                component="python",
                name="Python",
                status=VerdictStatus.LIMITS,
                headline=f"{py_ver} (no venv)",
                reason="Running directly in global Python environment without virtualenv.",
                fix="Create and activate a virtual environment: python -m venv .venv",
            )
    elif major == 3 and minor < 11:
        verdicts["python"] = ComponentVerdict(
            component="python",
            name="Python",
            status=VerdictStatus.BLOCKING,
            headline=f"{py_ver} (outdated)",
            reason=f"Python {py_ver} is too old. AutoClipper requires Python 3.11 or 3.12.",
            fix=py_rules.get("remediation", "Install Python 3.11 or 3.12 from python.org."),
        )
    else:
        verdicts["python"] = ComponentVerdict(
            component="python",
            name="Python",
            status=VerdictStatus.LIMITS,
            headline=f"{py_ver} (untested version)",
            reason=f"Python {py_ver} is untested and may have compatibility issues with CTranslate2 / torch.",
            fix="Python 3.11 or 3.12 is strongly recommended.",
        )

    # 3. CPU Check
    cpu_info = data.get("cpu", {})
    cores = cpu_info.get("cores_logical", 1)
    has_avx2 = cpu_info.get("has_avx2", False)
    cpu_model = cpu_info.get("model", "CPU")

    cpu_rules = rules.get("cpu", {})
    min_cores = cpu_rules.get("min_logical_cores", 2)
    rec_cores = cpu_rules.get("recommended_logical_cores", 8)

    if cores < min_cores:
        verdicts["cpu"] = ComponentVerdict(
            component="cpu",
            name="CPU",
            status=VerdictStatus.BLOCKING,
            headline=f"{cores} core(s)",
            reason=f"System has only {cores} core(s). Minimum required is {min_cores}.",
            fix="Run on a system with at least 2 physical cores.",
        )
    elif not has_avx2 or cores < rec_cores:
        reasons = []
        if not has_avx2:
            reasons.append("Missing AVX2 instructions (CPU inference will be slow)")
        if cores < rec_cores:
            reasons.append(f"{cores} cores (recommended: {rec_cores}+)")
        verdicts["cpu"] = ComponentVerdict(
            component="cpu",
            name="CPU",
            status=VerdictStatus.LIMITS,
            headline=f"{cores} cores, {'AVX2' if has_avx2 else 'no AVX2'}",
            reason="; ".join(reasons),
            fix=cpu_rules.get("remediation", "An 8-core CPU with AVX2 is recommended for optimal speed."),
        )
    else:
        verdicts["cpu"] = ComponentVerdict(
            component="cpu",
            name="CPU",
            status=VerdictStatus.READY,
            headline=f"{cores} cores, AVX2 ({cpu_model[:24]})",
        )

    # 4. RAM Check
    ram_info = data.get("ram", {})
    total_ram = ram_info.get("total_gb", 0.0)
    avail_ram = ram_info.get("available_gb", 0.0)

    ram_rules = rules.get("ram", {})
    min_ram = ram_rules.get("min_total_gb", 8.0)
    rec_ram = ram_rules.get("recommended_total_gb", 16.0)
    min_avail = ram_rules.get("min_available_gb", 4.0)

    if total_ram < min_ram:
        verdicts["ram"] = ComponentVerdict(
            component="ram",
            name="RAM",
            status=VerdictStatus.BLOCKING,
            headline=f"{total_ram:.1f} GB total",
            reason=f"System has only {total_ram:.1f} GB RAM. Minimum required is {min_ram:.1f} GB.",
            fix=ram_rules.get("remediation_min", "Upgrade system RAM to at least 8 GB."),
        )
    elif avail_ram < min_avail:
        verdicts["ram"] = ComponentVerdict(
            component="ram",
            name="RAM",
            status=VerdictStatus.LIMITS,
            headline=f"{total_ram:.1f} GB ({avail_ram:.1f} GB free)",
            reason=f"Available RAM ({avail_ram:.1f} GB) is very low. Whisper and LLM may exhaust memory.",
            fix=ram_rules.get("remediation_avail", "Close memory-heavy applications to free up RAM."),
        )
    elif total_ram < rec_ram:
        verdicts["ram"] = ComponentVerdict(
            component="ram",
            name="RAM",
            status=VerdictStatus.LIMITS,
            headline=f"{total_ram:.1f} GB ({avail_ram:.1f} GB free)",
            reason=f"Total RAM ({total_ram:.1f} GB) is below the recommended 16.0 GB.",
            fix="Close background apps during rendering for maximum throughput.",
        )
    else:
        verdicts["ram"] = ComponentVerdict(
            component="ram",
            name="RAM",
            status=VerdictStatus.READY,
            headline=f"{total_ram:.1f} GB ({avail_ram:.1f} GB free)",
        )

    # 5. GPU Check
    gpu_data = data.get("gpus", {})
    gpu_list = gpu_data.get("gpus", [])
    is_hybrid = gpu_data.get("is_hybrid", False)

    if not gpu_list:
        verdicts["gpu"] = ComponentVerdict(
            component="gpu",
            name="GPU",
            status=VerdictStatus.LIMITS,
            headline="No GPU detected (CPU mode)",
            reason="No discrete or integrated GPU detected. Video encoding and transcription will run in CPU fallback mode (significantly slower).",
            fix="For hardware acceleration, an NVIDIA, AMD, or Intel GPU with dedicated video encoding is recommended.",
        )
    else:
        discrete = [g for g in gpu_list if not g.get("is_integrated")]
        primary = max(discrete, key=lambda g: g.get("free_vram_mb", 0)) if discrete else gpu_list[0]
        vram_gb = round(primary.get("total_vram_mb", 0) / 1024, 1)
        free_gb = round(primary.get("free_vram_mb", 0) / 1024, 1)
        vendor = primary.get("vendor", "")

        if is_hybrid:
            headline = f"{primary.get('name', 'GPU')} ({vram_gb} GB, hybrid)"
            reason = "Hybrid dual-GPU system detected (integrated + discrete)."
            fix = "Ensure AutoClipper is configured to use the high-performance dedicated GPU in Windows Graphics Settings."
            # If high VRAM discrete, mark Ready or Limits based on free
            status = VerdictStatus.READY if free_gb >= 5.0 else VerdictStatus.LIMITS
            verdicts["gpu"] = ComponentVerdict(
                component="gpu",
                name="GPU",
                status=status,
                headline=headline,
                reason=reason if status == VerdictStatus.LIMITS else None,
                fix=fix if status == VerdictStatus.LIMITS else None,
            )
        elif vram_gb >= 6.0 and free_gb >= 4.5:
            verdicts["gpu"] = ComponentVerdict(
                component="gpu",
                name="GPU",
                status=VerdictStatus.READY,
                headline=f"{primary.get('name', 'GPU')} ({vram_gb} GB VRAM)",
            )
        elif vram_gb >= 4.0:
            verdicts["gpu"] = ComponentVerdict(
                component="gpu",
                name="GPU",
                status=VerdictStatus.LIMITS,
                headline=f"{primary.get('name', 'GPU')} ({vram_gb} GB VRAM)",
                reason=f"VRAM ({vram_gb} GB) is sufficient for 3B-7B models but too small for 14B models.",
                fix="Use 'Balanced' mode (7B model) or 'Fast' mode (3B model) to prevent GPU out-of-memory errors.",
            )
        else:
            verdicts["gpu"] = ComponentVerdict(
                component="gpu",
                name="GPU",
                status=VerdictStatus.LIMITS,
                headline=f"{primary.get('name', 'GPU')} ({vram_gb} GB VRAM)",
                reason=f"Very low VRAM ({vram_gb} GB) detected ({vendor}).",
                fix="Use small quantized models and CPU transcription fallback.",
            )

    # 6. FFmpeg Check
    ff_info = data.get("ffmpeg", {})
    ff_present = ff_info.get("present", False)
    has_libass = ff_info.get("has_libass", False)
    encoders = ff_info.get("encoders", [])

    ff_rules = rules.get("ffmpeg", {})
    if not ff_present:
        verdicts["ffmpeg"] = ComponentVerdict(
            component="ffmpeg",
            name="FFmpeg",
            status=VerdictStatus.BLOCKING,
            headline="not found on PATH",
            reason="FFmpeg executable was not found. AutoClipper cannot decode, cut, or render video without FFmpeg.",
            fix=ff_rules.get("remediation_missing", "Install FFmpeg 7+ (Windows: winget install Gyan.FFmpeg)."),
        )
    elif not has_libass:
        verdicts["ffmpeg"] = ComponentVerdict(
            component="ffmpeg",
            name="FFmpeg",
            status=VerdictStatus.BLOCKING,
            headline=f"v{ff_info.get('version', '')} (missing libass)",
            reason="FFmpeg is present but lacks the 'libass' filter required to render animated karaoke subtitles.",
            fix=ff_rules.get("remediation_libass", "Install a full build of FFmpeg with libass support enabled."),
        )
    elif not any(e in encoders for e in ["h264_nvenc", "h264_amf", "h264_qsv", "h264_videotoolbox"]):
        verdicts["ffmpeg"] = ComponentVerdict(
            component="ffmpeg",
            name="FFmpeg",
            status=VerdictStatus.LIMITS,
            headline=f"v{ff_info.get('version', '')} (libx264 only)",
            reason="No hardware-accelerated H.264 video encoder found in FFmpeg. Video rendering will use CPU libx264.",
            fix="Install GPU drivers or an FFmpeg build compiled with NVENC/AMF/QSV hardware encoder support.",
        )
    else:
        enc_names = ", ".join(e for e in encoders if e != "libx264")
        verdicts["ffmpeg"] = ComponentVerdict(
            component="ffmpeg",
            name="FFmpeg",
            status=VerdictStatus.READY,
            headline=f"v{ff_info.get('version', '')} ({enc_names})",
        )

    # 7. Ollama Check
    ol_info = data.get("ollama", {})
    ol_installed = ol_info.get("installed", False)
    ol_running = ol_info.get("running", False)
    ol_host = ol_info.get("host", "http://127.0.0.1:11434")
    ol_rules = rules.get("ollama", {})

    if not ol_installed:
        verdicts["ollama"] = ComponentVerdict(
            component="ollama",
            name="Ollama",
            status=VerdictStatus.BLOCKING,
            headline="not installed",
            reason="Ollama is not installed. AutoClipper requires Ollama to run local AI models.",
            fix=ol_rules.get("remediation_install", "Install Ollama from https://ollama.com/download."),
        )
    elif not ol_running:
        verdicts["ollama"] = ComponentVerdict(
            component="ollama",
            name="Ollama",
            status=VerdictStatus.BLOCKING,
            headline=f"installed, not running on {ol_host}",
            reason=f"Ollama is installed but the service is unreachable at {ol_host}.",
            fix=ol_rules.get("remediation_start", "Start Ollama by launching the Ollama app or running 'ollama serve'."),
        )
    else:
        models = ol_info.get("installed_models", [])
        m_count = len(models)
        verdicts["ollama"] = ComponentVerdict(
            component="ollama",
            name="Ollama",
            status=VerdictStatus.READY,
            headline=f"Running ({m_count} model{'s' if m_count != 1 else ''} available)",
        )

    # 8. Disk Check
    disk_info = data.get("disk", {})
    free_disk = disk_info.get("free_gb", 0.0)
    can_write = disk_info.get("can_write", True)
    disk_rules = rules.get("disk", {})
    min_disk = disk_rules.get("min_free_gb", 15.0)
    rec_disk = disk_rules.get("recommended_free_gb", 40.0)

    if not can_write:
        verdicts["disk"] = ComponentVerdict(
            component="disk",
            name="Disk",
            status=VerdictStatus.BLOCKING,
            headline="No write permission",
            reason="AutoClipper does not have write permissions to the working/output directory.",
            fix="Change folder permissions or run AutoClipper in a directory with write access.",
        )
    elif free_disk < min_disk:
        verdicts["disk"] = ComponentVerdict(
            component="disk",
            name="Disk",
            status=VerdictStatus.BLOCKING,
            headline=f"{free_disk:.1f} GB free",
            reason=f"Free disk space ({free_disk:.1f} GB) is below the minimum required ({min_disk:.1f} GB).",
            fix=disk_rules.get("remediation", f"Free up at least {min_disk:.1f} GB on the target drive."),
        )
    elif free_disk < rec_disk:
        verdicts["disk"] = ComponentVerdict(
            component="disk",
            name="Disk",
            status=VerdictStatus.LIMITS,
            headline=f"{free_disk:.1f} GB free",
            reason=f"Free disk space ({free_disk:.1f} GB) is sufficient for a few clips but below the recommended {rec_disk:.1f} GB.",
            fix="Clean up old video files to ensure headroom for larger models and long video cuts.",
        )
    else:
        verdicts["disk"] = ComponentVerdict(
            component="disk",
            name="Disk",
            status=VerdictStatus.READY,
            headline=f"{free_disk:.1f} GB free",
        )

    # 9. Network Check
    net_info = data.get("network", {})
    online = net_info.get("online", False)
    if online:
        verdicts["network"] = ComponentVerdict(
            component="network",
            name="Network",
            status=VerdictStatus.READY,
            headline="Online",
        )
    else:
        verdicts["network"] = ComponentVerdict(
            component="network",
            name="Network",
            status=VerdictStatus.LIMITS,
            headline="Offline / No Internet",
            reason="Unable to connect to the internet. Downloading models or YouTube media will not work without pre-cached files.",
            fix="Connect to the internet or run with --offline to use pre-downloaded local video files and models.",
        )

    # Compute Overall Verdict
    if any(v.status == VerdictStatus.BLOCKING for v in verdicts.values()):
        overall = VerdictStatus.BLOCKING
    elif any(v.status == VerdictStatus.LIMITS for v in verdicts.values()):
        overall = VerdictStatus.LIMITS
    else:
        overall = VerdictStatus.READY

    return ReviewReport(overall=overall, verdicts=verdicts)
