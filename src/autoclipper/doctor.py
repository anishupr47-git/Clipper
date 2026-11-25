"""Doctor diagnostics module for AutoClipper.

Performs pre-flight environment checks: Python, FFmpeg, CUDA,
VRAM, Ollama, Deno, disk space, sources allowlist, and model assets.
Governed by PLAN.md §6.16.
"""

import json
import logging
import sys
from pathlib import Path

import yaml
from rich.console import Console
from rich.table import Table

from autoclipper.config import Config, load_config
from autoclipper.encoders import Libx264Encoder, get_encoder, list_available_encoders
from autoclipper.housekeeping import free_gb, vram_used_mb
from autoclipper.security.http_client import http_client
from autoclipper.security.proc import resolve_binary
from autoclipper.security.proc import run as safe_run

logger = logging.getLogger(__name__)

# Canonical asset relative paths with immutable SHA-256 digests (M1, P3)
REQUIRED_ASSETS = {
    Path("fonts/Montserrat-ExtraBold.ttf"): "d3ac6a843d3ba6d5cafd44cf39e437055c8aed7e261010f595f57d3c7b3e2c1b",
    Path("models/face_detection_yunet_2023mar.onnx"): "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
}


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
        filters = safe_run(
            [str(ffmpeg_bin), "-nostdin", "-filters"],
            timeout=5,
        ).stdout

        has_ass = " ass " in filters or "\nass " in filters or " ass\n" in filters
        if not has_ass:
            return False, "FFmpeg found, but missing libass filter"

        available = list_available_encoders()
        if not available:
            return False, "FFmpeg found, but no supported H.264 encoder (NVENC, AMF, QSV, VideoToolbox, or libx264) detected"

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

            hw_names = [e.display_name for e in available if e.is_hardware]
            if hw_names:
                return True, f"FFmpeg operational with {', '.join(hw_names)} ({primary.display_name} verified at {fps:.1f} fps) and libass"
            return True, f"FFmpeg operational with CPU libx264 ({fps:.1f} fps) and libass"

        hw_names = [e.display_name for e in available if e.is_hardware]
        if hw_names:
            return True, f"FFmpeg operational with {', '.join(hw_names)} and libass"
        return True, "FFmpeg operational with CPU libx264 and libass"
    except Exception as exc:
        return False, f"FFmpeg execution failed: {exc}"


def check_cuda() -> tuple[bool, str]:
    """Verify ctranslate2 CUDA support for Blackwell RTX 50-series."""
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
    """Verify Ollama is reachable on localhost and primary model is pulled."""
    try:
        status, _, body = http_client.request_local_ollama(
            "GET",
            "http://127.0.0.1:11434/api/tags",
            timeout_s=3.0,
        )
        if status == 200:
            data = json.loads(body.decode("utf-8"))
            models = [m.get("name", "") for m in data.get("models", [])]
            # Match model name prefix (e.g. qwen2.5:14b or qwen2.5:14b-instruct)
            found = any(m.startswith(model_name.split(":")[0]) for m in models)
            if found:
                return True, f"Ollama operational, model '{model_name}' available"
            return True, f"Ollama operational, but model '{model_name}' not yet pulled (Run: ollama pull {model_name})"
        return False, f"Ollama returned HTTP status {status}"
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
        full_path = assets_path / rel_path
        if not full_path.is_file():
            missing.append(str(rel_path))

    return len(missing) == 0, missing


def check_environment(cfg: Config | None = None) -> dict[str, tuple[bool, str]]:
    """Run all pre-flight diagnostic checks and return dictionary of results."""
    c = cfg or load_config()
    results: dict[str, tuple[bool, str]] = {}

    results["python"] = check_python_version()
    results["ffmpeg"] = check_ffmpeg()
    results["cuda"] = check_cuda()
    results["vram"] = check_gpu_vram(c.vram_baseline_mb)
    results["ollama"] = check_ollama(c.model)
    results["deno"] = check_deno()
    results["disk"] = check_disk_space(c.resolved_work_dir, c)

    sources_path = c.app_home / "sources.yaml"
    results["sources"] = check_sources_yaml(sources_path)

    assets_ok, missing = check_assets(c.resolved_assets_dir)
    if assets_ok:
        results["assets"] = (True, "All required fonts and ONNX models present")
    else:
        results["assets"] = (False, f"Missing assets: {', '.join(missing)}")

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
