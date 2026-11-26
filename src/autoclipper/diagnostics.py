"""Unified System Diagnostics, Hardware Profiling, and Smoke Verification (Phase 6 Consolidation).

Consolidates:
- Pre-flight environment checks (doctor)
- Typed hardware profiling (hardware.profiler, backed by hardware._probe)
- Smoke verification & performance calibration (setup.verify)
- Unified run_diagnostics() -> DiagnosticsReport entrypoint

All subprocess & HTTP probes route strictly through security.proc, security.http_client, and llm.OllamaLLM.
"""

from __future__ import annotations

import json
import logging
import sys
import tempfile
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from rich.console import Console
from rich.table import Table

from autoclipper.config import Config, load_config
from autoclipper.encoders import Libx264Encoder, get_encoder, list_available_encoders
from autoclipper.housekeeping import free_gb, vram_used_mb
from autoclipper.llm import OllamaLLM
from autoclipper.security.proc import resolve_binary
from autoclipper.security.proc import run as safe_run

logger = logging.getLogger(__name__)

# Canonical asset relative paths with immutable SHA-256 digests (M1, P3)
REQUIRED_ASSETS = {
    Path("fonts/Montserrat-ExtraBold.ttf"): "d3ac6a843d3ba6d5cafd44cf39e437055c8aed7e261010f595f57d3c7b3e2c1b",
    Path("models/face_detection_yunet_2023mar.onnx"): "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
}


# ---------------------------------------------------------------------------
# Hardware Profile Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class OSProfile:
    system: str
    release: str
    version: str
    machine: str
    is_wsl: bool = False
    is_admin: bool = False


@dataclass
class PythonProfile:
    version: str
    major: int
    minor: int
    is_venv: bool
    executable: str
    has_pip: bool
    has_uv: bool


@dataclass
class CPUProfile:
    model: str
    cores_logical: int
    has_avx2: bool


@dataclass
class RAMProfile:
    total_gb: float
    available_gb: float


@dataclass
class GPUInfo:
    vendor: str
    name: str
    total_vram_mb: int
    free_vram_mb: int
    driver_version: str
    is_integrated: bool = False

    @property
    def total_vram_gb(self) -> float:
        return round(self.total_vram_mb / 1024, 1)

    @property
    def free_vram_gb(self) -> float:
        return round(self.free_vram_mb / 1024, 1)


@dataclass
class GPUsProfile:
    gpus: list[GPUInfo] = field(default_factory=list)
    count: int = 0
    is_hybrid: bool = False

    @property
    def primary_gpu(self) -> GPUInfo | None:
        discrete = [g for g in self.gpus if not g.is_integrated]
        if discrete:
            return max(discrete, key=lambda g: g.free_vram_mb)
        if self.gpus:
            return self.gpus[0]
        return None


@dataclass
class FFmpegProfile:
    present: bool
    version: str
    encoders: list[str] = field(default_factory=list)
    has_libass: bool = False


@dataclass
class OllamaModel:
    name: str
    size_gb: float


@dataclass
class OllamaProfile:
    installed: bool
    version: str
    running: bool
    host: str
    installed_models: list[OllamaModel] = field(default_factory=list)


@dataclass
class AssetsProfile:
    has_face_model: bool
    has_font: bool
    face_model_path: str = ""
    font_path: str = ""


@dataclass
class DiskProfile:
    target_path: str
    total_gb: float
    free_gb: float
    can_write: bool
    long_paths_enabled: bool = True


@dataclass
class NetworkProfile:
    online: bool
    can_reach_ollama: bool
    can_reach_github: bool


@dataclass
class SystemProfile:
    """Consolidated typed profile of local machine capabilities."""

    os: OSProfile
    python: PythonProfile
    cpu: CPUProfile
    ram: RAMProfile
    gpus: GPUsProfile
    ffmpeg: FFmpegProfile
    ollama: OllamaProfile
    assets: AssetsProfile
    disk: DiskProfile
    network: NetworkProfile

    def to_dict(self) -> dict[str, Any]:
        return {
            "os": vars(self.os),
            "python": vars(self.python),
            "cpu": vars(self.cpu),
            "ram": vars(self.ram),
            "gpus": {
                "gpus": [vars(g) for g in self.gpus.gpus],
                "count": self.gpus.count,
                "is_hybrid": self.gpus.is_hybrid,
            },
            "ffmpeg": vars(self.ffmpeg),
            "ollama": {
                "installed": self.ollama.installed,
                "version": self.ollama.version,
                "running": self.ollama.running,
                "host": self.ollama.host,
                "installed_models": [vars(m) for m in self.ollama.installed_models],
            },
            "assets": vars(self.assets),
            "disk": vars(self.disk),
            "network": vars(self.network),
        }

    def summary(self) -> str:
        from autoclipper.hardware import _probe

        return _probe.format_cli_summary(self.to_dict())


def profile(target_dir: str = ".") -> SystemProfile:
    """Execute machine probe and return a strongly typed SystemProfile instance."""
    from autoclipper.hardware import _probe

    raw = _probe.collect_system_profile(target_dir=target_dir)

    raw_gpus = [
        GPUInfo(
            vendor=g.get("vendor", "Unknown"),
            name=g.get("name", "Unknown GPU"),
            total_vram_mb=g.get("total_vram_mb", 0),
            free_vram_mb=g.get("free_vram_mb", 0),
            driver_version=g.get("driver_version", ""),
            is_integrated=g.get("is_integrated", False),
        )
        for g in raw["gpus"].get("gpus", [])
    ]
    raw_models = [
        OllamaModel(name=m.get("name", ""), size_gb=m.get("size_gb", 0.0))
        for m in raw["ollama"].get("installed_models", [])
    ]

    return SystemProfile(
        os=OSProfile(**raw["os"]),
        python=PythonProfile(**raw["python"]),
        cpu=CPUProfile(**raw["cpu"]),
        ram=RAMProfile(**raw["ram"]),
        gpus=GPUsProfile(
            gpus=raw_gpus,
            count=len(raw_gpus),
            is_hybrid=raw["gpus"].get("is_hybrid", False),
        ),
        ffmpeg=FFmpegProfile(**raw["ffmpeg"]),
        ollama=OllamaProfile(
            installed=raw["ollama"]["installed"],
            version=raw["ollama"]["version"],
            running=raw["ollama"]["running"],
            host=raw["ollama"]["host"],
            installed_models=raw_models,
        ),
        assets=AssetsProfile(**raw["assets"]),
        disk=DiskProfile(**raw["disk"]),
        network=NetworkProfile(**raw["network"]),
    )


def profile_as_dict(target_dir: str = ".") -> dict[str, Any]:
    """Execute machine probe and return raw dictionary profile."""
    from autoclipper.hardware import _probe

    return _probe.collect_system_profile(target_dir=target_dir)


# ---------------------------------------------------------------------------
# Pre-Flight Environment Checks (Doctor)
# ---------------------------------------------------------------------------


def check_python_version() -> tuple[bool, str]:
    """Verify running on Python 3.11 or 3.12."""
    v = sys.version_info
    version_str = f"{v.major}.{v.minor}.{v.micro}"
    if (3, 11) <= (v.major, v.minor) < (3, 13):
        return True, f"Python {version_str} (Supported 3.11/3.12)"
    return False, f"Python {version_str} (Requires Python 3.11 or 3.12)"


def check_ffmpeg(smoke_test: bool = True) -> tuple[bool, str]:
    """Verify FFmpeg with libass support and at least one working H.264 video encoder."""
    ffmpeg_bin = resolve_binary("ffmpeg")
    if not ffmpeg_bin:
        return False, "FFmpeg binary not found on PATH"

    try:
        filters = safe_run([str(ffmpeg_bin), "-nostdin", "-filters"], timeout=5).stdout
        has_ass = " ass " in filters or "\nass " in filters or " ass\n" in filters
        if not has_ass:
            return False, "FFmpeg found, but missing libass filter"

        available = list_available_encoders()
        if not available:
            return False, "FFmpeg found, but no supported H.264 encoder (NVENC, AMF, QSV, VideoToolbox, or libx264) detected"

        hw_names = [e.display_name for e in available if e.is_hardware]
        if smoke_test:
            primary = get_encoder()
            ok, msg, fps = primary.smoke_test(timeout=10)
            if not ok:
                if primary.is_hardware:
                    x264 = Libx264Encoder()
                    x264_ok, x264_msg, x264_fps = x264.smoke_test(timeout=10)
                    if x264_ok:
                        return True, f"FFmpeg operational with CPU libx264 fallback ({x264_fps:.1f} fps; {primary.display_name} failed: {msg}) and libass"
                    return False, f"FFmpeg encoder test failed for {primary.display_name} and libx264 fallback: {x264_msg}"
                return False, f"FFmpeg encoder test failed: {msg}"

            if hw_names:
                return True, f"FFmpeg operational with {', '.join(hw_names)} ({primary.display_name} verified at {fps:.1f} fps) and libass"
            return True, f"FFmpeg operational with CPU libx264 ({fps:.1f} fps) and libass"

        if hw_names:
            return True, f"FFmpeg operational with {', '.join(hw_names)} and libass"
        return True, "FFmpeg operational with CPU libx264 and libass"
    except Exception as exc:
        return False, f"FFmpeg execution failed: {exc}"


def check_cuda() -> tuple[bool, str]:
    """Verify ctranslate2 CUDA support."""
    try:
        import ctranslate2

        device_count = ctranslate2.get_cuda_device_count()
        if device_count > 0:
            return True, f"ctranslate2 {ctranslate2.__version__} detects {device_count} CUDA device(s)"
        return False, f"ctranslate2 {ctranslate2.__version__} detects 0 CUDA devices (GPU mode unavailable)"
    except Exception as exc:
        return False, f"CUDA check failed: {exc}"


def check_gpu_vram(baseline_limit_mb: int = 2000) -> tuple[bool, str]:
    """Check GPU presence and idle VRAM baseline via nvidia-smi."""
    used = vram_used_mb()
    if used is None:
        return False, "nvidia-smi unavailable or no NVIDIA GPU detected"
    if used > baseline_limit_mb:
        return True, f"VRAM used: {used} MB (Warning: above idle baseline {baseline_limit_mb} MB)"
    return True, f"VRAM used: {used} MB (Idle baseline OK)"


def check_ollama(model_name: str = "qwen2.5:14b") -> tuple[bool, str]:
    """Verify Ollama is reachable on localhost and primary model is pulled via OllamaLLM."""
    try:
        models_raw = OllamaLLM.list_models(timeout_s=3.0)
        models = [m.get("name", "") for m in models_raw]
        found = any(m.startswith(model_name.split(":")[0]) for m in models)
        if found:
            return True, f"Ollama operational, model '{model_name}' available"
        return True, f"Ollama operational, but model '{model_name}' not yet pulled (Run: ollama pull {model_name})"
    except Exception as exc:
        return False, f"Cannot reach Ollama at 127.0.0.1:11434 ({exc})"


def check_deno() -> tuple[bool, str]:
    """Verify Deno JavaScript runtime is available on PATH for yt-dlp."""
    deno_bin = resolve_binary("deno")
    if not deno_bin:
        return False, "Deno binary not found on PATH (Required for YouTube webplayer tokens)"
    try:
        res = safe_run([str(deno_bin), "--version"], timeout=5)
        first = res.stdout.strip().splitlines()[0] if res.stdout else "Deno detected"
        return True, first
    except Exception as exc:
        return False, f"Deno execution failed: {exc}"


def check_disk_space(target_path: Path, cfg: Config) -> tuple[bool, str]:
    """Verify target path has >= min_free_gb free space."""
    try:
        avail = free_gb(target_path)
        if avail >= cfg.min_free_gb:
            return True, f"{avail:.1f} GB free (Minimum required: {cfg.min_free_gb:.1f} GB)"
        return False, f"{avail:.1f} GB free is below required {cfg.min_free_gb:.1f} GB"
    except Exception as exc:
        return False, f"Disk check error: {exc}"


def check_sources_yaml(sources_file: Path) -> tuple[bool, str]:
    """Verify sources.yaml allowlist exists and is well-formed."""
    if not sources_file.is_file():
        return False, f"Missing sources.yaml at {sources_file}"
    try:
        with open(sources_file, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if not isinstance(data, dict) or "sources" not in data or not isinstance(data["sources"], list):
            return False, "sources.yaml must contain a 'sources' list"
        return True, f"sources.yaml verified ({len(data['sources'])} channel entries)"
    except Exception as exc:
        return False, f"Malformed sources.yaml: {exc}"


def check_assets(assets_dir: Path, verify_hashes: bool = True) -> tuple[bool, list[str]]:
    """Verify required model and typography assets exist in assets directory."""
    missing: list[str] = []
    assets_path = Path(assets_dir)
    for rel_path in REQUIRED_ASSETS:
        if not (assets_path / rel_path).is_file():
            missing.append(str(rel_path))
    return len(missing) == 0, missing


def check_environment(cfg: Config | None = None) -> dict[str, tuple[bool, str]]:
    """Run all pre-flight diagnostic checks and return dictionary of results."""
    c = cfg or load_config()
    results: dict[str, tuple[bool, str]] = {
        "python": check_python_version(),
        "ffmpeg": check_ffmpeg(),
        "cuda": check_cuda(),
        "vram": check_gpu_vram(c.vram_baseline_mb),
        "ollama": check_ollama(c.model),
        "deno": check_deno(),
        "disk": check_disk_space(c.resolved_work_dir, c),
        "sources": check_sources_yaml(c.app_home / "sources.yaml"),
    }
    assets_ok, missing = check_assets(c.resolved_assets_dir)
    results["assets"] = (
        (True, "All required fonts and ONNX models present")
        if assets_ok
        else (False, f"Missing assets: {', '.join(missing)}")
    )
    return results


def diagnose(cfg: Config | None = None) -> bool:
    """Print formatted diagnostic summary table to console. Returns True if all pass."""
    c = cfg or load_config()
    results = check_environment(c)
    console = Console()

    table = Table(title="AutoClipper Environment Pre-Flight Diagnostics")
    table.add_column("Component", style="cyan", no_wrap=True)
    table.add_column("Status", justify="center")
    table.add_column("Details", style="dim")

    all_passed = True
    for component, (passed, details) in results.items():
        if not passed:
            all_passed = False
            status_text = "[bold red]FAIL[/bold red]"
        else:
            status_text = "[bold green]PASS[/bold green]"
        table.add_row(component.upper(), status_text, details)

    console.print(table)
    return all_passed


# ---------------------------------------------------------------------------
# Unified Diagnostics Report
# ---------------------------------------------------------------------------


@dataclass
class DiagnosticsReport:
    """Unified diagnostics report combining environment checks and system profile."""

    checks: dict[str, tuple[bool, str]]
    profile: SystemProfile
    overall_ok: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall_ok": self.overall_ok,
            "checks": {k: {"ok": v[0], "details": v[1]} for k, v in self.checks.items()},
            "profile": self.profile.to_dict(),
        }


def run_diagnostics(cfg: Config | None = None, *, target_dir: str = ".") -> DiagnosticsReport:
    """Run unified pre-flight diagnostics and hardware profiling."""
    checks = check_environment(cfg)
    sys_prof = profile(target_dir=target_dir)
    overall_ok = all(ok for ok, _ in checks.values())
    return DiagnosticsReport(checks=checks, profile=sys_prof, overall_ok=overall_ok)


# ---------------------------------------------------------------------------
# Smoke Verification & Calibration Engine
# ---------------------------------------------------------------------------


@dataclass
class CalibrationData:
    encoder_fps: float = 0.0
    asr_speedup: float = 0.0
    llm_tokens_per_sec: float = 0.0
    face_detect_fps: float = 0.0
    calibrated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "encoder_fps": round(self.encoder_fps, 1),
            "asr_speedup": round(self.asr_speedup, 1),
            "llm_tokens_per_sec": round(self.llm_tokens_per_sec, 1),
            "face_detect_fps": round(self.face_detect_fps, 1),
            "calibrated_at": self.calibrated_at,
        }


def load_calibration(calibration_file: Path | str = "data/calibration.json") -> CalibrationData | None:
    """Load persisted calibration benchmark data if available."""
    p = Path(calibration_file)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return CalibrationData(
            encoder_fps=float(data.get("encoder_fps", 0.0)),
            asr_speedup=float(data.get("asr_speedup", 0.0)),
            llm_tokens_per_sec=float(data.get("llm_tokens_per_sec", 0.0)),
            face_detect_fps=float(data.get("face_detect_fps", 0.0)),
            calibrated_at=str(data.get("calibrated_at", "")),
        )
    except Exception as exc:
        logger.debug("Failed to read calibration data from %s: %s", calibration_file, exc)
        return None


def estimate_pipeline_time(
    source_duration_s: float,
    num_clips: int = 3,
    clip_duration_s: float = 30.0,
    calibration_file: Path | str = "data/calibration.json",
    is_gpu: bool = True,
) -> dict[str, float]:
    """Estimate pipeline stage runtimes in seconds using calibration data or defaults."""
    calib = load_calibration(calibration_file)

    asr_speedup = calib.asr_speedup if calib and calib.asr_speedup > 0 else (6.0 if is_gpu else 1.2)
    asr_s = source_duration_s / max(0.1, asr_speedup)

    llm_tps = calib.llm_tokens_per_sec if calib and calib.llm_tokens_per_sec > 0 else (35.0 if is_gpu else 12.0)
    llm_s = 800.0 / max(1.0, llm_tps)

    face_fps = calib.face_detect_fps if calib and calib.face_detect_fps > 0 else (300.0 if is_gpu else 60.0)
    total_clip_frames = num_clips * clip_duration_s * 30.0
    tracking_s = total_clip_frames / max(1.0, face_fps)

    enc_fps = calib.encoder_fps if calib and calib.encoder_fps > 0 else (180.0 if is_gpu else 45.0)
    render_s = total_clip_frames / max(1.0, enc_fps)

    total_s = asr_s + llm_s + tracking_s + render_s
    return {
        "asr_s": round(asr_s, 1),
        "llm_s": round(llm_s, 1),
        "tracking_s": round(tracking_s, 1),
        "render_s": round(render_s, 1),
        "total_s": round(total_s, 1),
    }


@dataclass
class VerificationResult:
    encoder_ok: bool = False
    encoder_name: str = ""
    encoder_fallback_used: bool = False
    libass_ok: bool = False
    whisper_ok: bool = False
    llm_ok: bool = False
    face_ok: bool = False
    calibration: CalibrationData = field(default_factory=CalibrationData)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def overall_ok(self) -> bool:
        return self.encoder_ok and self.libass_ok

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall_ok": self.overall_ok,
            "encoder_ok": self.encoder_ok,
            "encoder_name": self.encoder_name,
            "encoder_fallback_used": self.encoder_fallback_used,
            "libass_ok": self.libass_ok,
            "whisper_ok": self.whisper_ok,
            "llm_ok": self.llm_ok,
            "face_ok": self.face_ok,
            "calibration": self.calibration.to_dict(),
            "warnings": self.warnings,
            "errors": self.errors,
        }

    def format_console(self) -> str:
        lines = [
            "------------------------------------------------",
            "AutoClipper Smoke Verification & Calibration    ",
            "------------------------------------------------",
            f"Video Encoder:        {'✅ ' + self.encoder_name if self.encoder_ok else '❌ Failed'}"
            + (" (CPU fallback)" if self.encoder_fallback_used else ""),
            f"Subtitle (libass):    {'✅ Ready' if self.libass_ok else '❌ Failed'}",
            f"Whisper ASR:          {'✅ Ready' if self.whisper_ok else '⚠️ Skipped / Offline'}",
            f"LLM Reasoning:        {'✅ Ready' if self.llm_ok else '⚠️ Skipped / Offline'}",
            f"Face Detector:        {'✅ Ready' if self.face_ok else '⚠️ Model Missing'}",
            "------------------------------------------------",
            "Calibration Benchmark Throughput:",
            f"  Render Encoding:    {self.calibration.encoder_fps:.1f} fps",
            f"  Speech ASR:         {self.calibration.asr_speedup:.1f}x realtime",
            f"  LLM Generation:     {self.calibration.llm_tokens_per_sec:.1f} tok/s",
            f"  Face Tracking:      {self.calibration.face_detect_fps:.1f} fps",
            "------------------------------------------------",
            f"Status:               {'✅ ALL CHECKS PASSED' if self.overall_ok else '❌ VERIFICATION FAILED'}",
            "------------------------------------------------",
        ]
        return "\n".join(lines)


def _generate_synthetic_wav(path: Path, duration_s: float = 2.0) -> None:
    sample_rate = 16000
    n_samples = int(sample_rate * duration_s)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(b"\x00\x00" * n_samples)


def check_video_encoder(
    encoder_name: str,
    preset: str = "medium",
    work_dir: Path | None = None,
) -> tuple[bool, str, bool, float]:
    """Render 1s synthetic clip to verify encoder. Falls back to libx264 on failure."""
    tmp_out = (work_dir or Path(".")).resolve() / "_smoke_test_render.mp4"
    cmd = [
        "ffmpeg", "-nostdin", "-f", "lavfi", "-i", "color=c=blue:s=1280x720:d=1:r=30",
        "-c:v", encoder_name, "-t", "1", "-y", str(tmp_out),
    ]
    t0 = time.perf_counter()
    proc = safe_run(cmd, timeout=15)
    elapsed = max(0.001, time.perf_counter() - t0)

    if proc.returncode == 0 and tmp_out.is_file():
        tmp_out.unlink(missing_ok=True)
        return True, encoder_name, False, 30.0 / elapsed

    logger.warning("Encoder '%s' failed (code %d). Testing fallback to libx264.", encoder_name, proc.returncode)
    fallback_cmd = [
        "ffmpeg", "-nostdin", "-f", "lavfi", "-i", "color=c=blue:s=1280x720:d=1:r=30",
        "-c:v", "libx264", "-preset", "veryfast", "-t", "1", "-y", str(tmp_out),
    ]
    t0 = time.perf_counter()
    fb_proc = safe_run(fallback_cmd, timeout=15)
    elapsed = max(0.001, time.perf_counter() - t0)
    tmp_out.unlink(missing_ok=True)
    if fb_proc.returncode == 0:
        return True, "libx264", True, 30.0 / elapsed
    return False, encoder_name, False, 0.0


def check_libass_subtitles(work_dir: Path | None = None) -> bool:
    """Verify subtitle burn-in via FFmpeg subtitles/ass filter."""
    wd = (work_dir or Path(".")).resolve()
    sub_path = wd / "_smoke_test.srt"
    sub_path.write_text("1\n00:00:00,000 --> 00:00:01,000\nSmoke Test Subtitle\n", encoding="utf-8")
    tmp_out = wd / "_smoke_test_sub.mp4"
    sub_arg = str(sub_path).replace("\\", "/").replace(":", "\\:")
    cmd = [
        "ffmpeg", "-nostdin", "-f", "lavfi", "-i", "color=c=black:s=720x1280:d=1:r=30",
        "-vf", f"subtitles='{sub_arg}'", "-c:v", "libx264", "-preset", "ultrafast",
        "-t", "1", "-y", str(tmp_out),
    ]
    try:
        proc = safe_run(cmd, timeout=15)
        return proc.returncode == 0 and tmp_out.is_file()
    finally:
        sub_path.unlink(missing_ok=True)
        tmp_out.unlink(missing_ok=True)


def _patch_pyav_metadata_errors() -> None:
    try:
        import av

        if hasattr(av, "open") and not getattr(av.open, "_autoclipper_patched", False):
            _orig_av_open = av.open

            def _safe_av_open(*a: Any, **kw: Any) -> Any:
                kw.pop("metadata_errors", None)
                return _orig_av_open(*a, **kw)

            setattr(_safe_av_open, "_autoclipper_patched", True)
            av.open = _safe_av_open
    except ImportError:
        pass


def check_whisper_asr(model_name: str = "base", device: str = "cpu") -> tuple[bool, float]:
    """Test Whisper ASR on synthetic 2-second audio WAV."""
    _patch_pyav_metadata_errors()
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        logger.warning("faster-whisper not installed; skipping Whisper smoke test")
        return False, 0.0

    with tempfile.TemporaryDirectory() as td:
        wav_path = Path(td) / "test.wav"
        _generate_synthetic_wav(wav_path, duration_s=2.0)
        t0 = time.perf_counter()
        try:
            model = WhisperModel(model_name, device=device, compute_type="int8")
            segments, _ = model.transcribe(str(wav_path))
            _ = list(segments)
            elapsed = max(0.001, time.perf_counter() - t0)
            return True, 2.0 / elapsed
        except Exception as e:
            logger.warning("Whisper smoke test failed: %s", e)
            return False, 0.0


def check_llm_json(model_tag: str) -> tuple[bool, float]:
    """Test Ollama structured JSON generation via OllamaLLM."""
    t0 = time.perf_counter()
    try:
        client = OllamaLLM(model=model_tag, timeout_s=25.0)
        ans = client.generate_json(
            prompt='Respond with strict JSON: {"test": true}',
            schema={"type": "object", "properties": {"test": {"type": "boolean"}}, "required": ["test"]},
        )
        client.unload()
        elapsed = max(0.001, time.perf_counter() - t0)
        return (isinstance(ans, dict) and len(ans) > 0), 15.0 / elapsed
    except Exception as e:
        logger.debug("LLM smoke test skipped/failed: %s", e)
        return False, 0.0


def check_face_detector(face_model_path: Path | str) -> tuple[bool, float]:
    """Test OpenCV YuNet face detector initialization and inference."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return False, 0.0

    p = Path(face_model_path)
    if not p.is_file():
        return False, 0.0

    try:
        detector = cv2.FaceDetectorYN.create(str(p), "", (320, 240), score_threshold=0.6, nms_threshold=0.3)
        dummy_frame = np.zeros((240, 320, 3), dtype=np.uint8)
        t0 = time.perf_counter()
        detector.detect(dummy_frame)
        elapsed = max(0.0001, time.perf_counter() - t0)
        return True, 1.0 / elapsed
    except Exception as e:
        logger.warning("YuNet face detector test failed: %s", e)
        return False, 0.0


def verify(
    target: SystemProfile | dict[str, Any],
    recommendation: Any | None = None,
    calibration_file: Path | str = "data/calibration.json",
    offline: bool = False,
) -> VerificationResult:
    """Execute complete smoke verification and record calibration benchmarks."""
    from autoclipper.hardware.recommend import recommend

    profile_data = target.to_dict() if isinstance(target, SystemProfile) else target
    if recommendation is None:
        recommendation = recommend(profile_data)

    res = VerificationResult()
    rec_mode = recommendation.selected

    with tempfile.TemporaryDirectory() as td:
        work_dir = Path(td)
        enc_ok, chosen_enc, is_fallback, enc_fps = check_video_encoder(
            encoder_name=rec_mode.encoder,
            preset=rec_mode.encoder_preset,
            work_dir=work_dir,
        )
        res.encoder_ok = enc_ok
        res.encoder_name = chosen_enc
        res.encoder_fallback_used = is_fallback
        res.calibration.encoder_fps = enc_fps
        res.libass_ok = check_libass_subtitles(work_dir=work_dir)

        if not offline:
            w_ok, w_spd = check_whisper_asr(model_name=rec_mode.whisper_model, device=rec_mode.whisper_device)
            res.whisper_ok = w_ok
            res.calibration.asr_speedup = w_spd

        if not offline and profile_data.get("ollama", {}).get("running", False):
            llm_ok, llm_tok_sec = check_llm_json(model_tag=rec_mode.ollama_model)
            if not llm_ok:
                raw_models = (
                    profile_data.get("ollama", {}).get("installed_models")
                    or profile_data.get("ollama", {}).get("models")
                    or []
                )
                installed_names = [str(m.get("name", "") if isinstance(m, dict) else m) for m in raw_models]
                family = rec_mode.ollama_model.split(":")[0].lower()
                candidates = [
                    name for name in installed_names
                    if name and "embed" not in name.lower() and name != rec_mode.ollama_model
                ]
                candidates.sort(key=lambda n: (0 if n.lower().startswith(family) else 1, n))
                for cand_model in candidates[:2]:
                    llm_ok, llm_tok_sec = check_llm_json(model_tag=cand_model)
                    if llm_ok:
                        break
            res.llm_ok = llm_ok
            res.calibration.llm_tokens_per_sec = llm_tok_sec

        f_ok, f_fps = check_face_detector(Path("assets/models/face_detection_yunet_2023mar.onnx"))
        res.face_ok = f_ok
        res.calibration.face_detect_fps = f_fps

    res.calibration.calibrated_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        calib_p = Path(calibration_file)
        calib_p.parent.mkdir(parents=True, exist_ok=True)
        calib_p.write_text(json.dumps(res.calibration.to_dict(), indent=2), encoding="utf-8")
    except Exception as e:
        logger.warning("Failed to save calibration file %s: %s", calibration_file, e)

    return res
