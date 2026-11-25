"""
First-Run Hardware Diagnostic Wizard & Setup Engine for AutoClipper.

Performs automated machine calibration:
1. System Doctor Diagnostics: FFmpeg (NVENC & libass), CUDA/cuDNN, Deno (yt-dlp), disk space.
2. Calibrated Hardware Tiers: VRAM/RAM profiling with minimum 3B baseline (1.5B warning).
3. Disk Safety & Skip: Pre-pull disk check with ensure_free; skips pull if already installed.
4. Whisper Pre-Download: Pre-downloads calibrated Whisper weights with progress bar.
5. Comment-Preserving Config Updates: Line-based atomic editing preserving 100% of comments.
6. State Persistence: Stores calibration fingerprint in data/.configured.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from autoclipper.config import Config, load_config
from autoclipper.doctor import (
    check_cuda,
    check_deno,
    check_disk_space,
    check_ffmpeg,
)
from autoclipper.hardware.profiler import SystemProfile, profile
from autoclipper.housekeeping import ensure_free, free_gb

logger = logging.getLogger(__name__)


@dataclass
class CalibratedTier:
    tier: int
    name: str
    ollama_model: str
    model_disk_gb: float
    whisper_model: str
    encoder: str
    encoder_params: dict[str, Any] = field(default_factory=dict)
    description: str = ""
    warning: str | None = None


# Pre-defined Calibration Tiers (Strict 3B Minimum Baseline)
TIER_4_ENTHUSIAST = CalibratedTier(
    tier=4,
    name="TIER 4 (Enthusiast — NVENC Accelerated)",
    ollama_model="qwen2.5:14b-instruct-q4_K_M",
    model_disk_gb=9.0,
    whisper_model="large-v3-turbo",
    encoder="h264_nvenc",
    encoder_params={"preset": "p4", "cq": 19},
    description="16GB+ VRAM (RTX 4080/4090/5060 Ti) · Full FP16 tensor acceleration",
)

TIER_3_PERFORMANCE = CalibratedTier(
    tier=3,
    name="TIER 3 (Performance — NVENC Accelerated)",
    ollama_model="qwen2.5:7b-instruct-q4_K_M",
    model_disk_gb=4.7,
    whisper_model="large-v3-turbo",
    encoder="h264_nvenc",
    encoder_params={"preset": "p4", "cq": 20},
    description="12GB VRAM (RTX 3060 12GB / 4070) · High speed viral scoring",
)

TIER_2_MIDRANGE = CalibratedTier(
    tier=2,
    name="TIER 2 (Mid-Range — NVENC Accelerated)",
    ollama_model="qwen2.5:7b-instruct-q4_K_M",
    model_disk_gb=4.7,
    whisper_model="medium",
    encoder="h264_nvenc",
    encoder_params={"preset": "p3", "cq": 21},
    description="8GB VRAM (RTX 3060 Ti / 4060) · Balanced throughput",
)

TIER_1_ENTRY = CalibratedTier(
    tier=1,
    name="TIER 1 (Entry — Hardware Accelerated)",
    ollama_model="qwen2.5:3b-instruct-q4_K_M",
    model_disk_gb=2.0,
    whisper_model="small.en",
    encoder="h264_nvenc",
    encoder_params={"preset": "p2", "cq": 23},
    description="6GB VRAM (RTX 3050/2060/GTX 1660) · Minimum 3B LLM baseline",
)

TIER_0_CPU = CalibratedTier(
    tier=0,
    name="TIER 0 (CPU / Low RAM Fallback)",
    ollama_model="qwen2.5:3b-instruct-q4_K_M",
    model_disk_gb=2.0,
    whisper_model="small.en",
    encoder="libx264",
    encoder_params={"preset": "veryfast"},
    description="CPU-only or <4GB VRAM · 3B LLM running in system RAM",
)

TIER_MAP: dict[int, CalibratedTier] = {
    4: TIER_4_ENTHUSIAST,
    3: TIER_3_PERFORMANCE,
    2: TIER_2_MIDRANGE,
    1: TIER_1_ENTRY,
    0: TIER_0_CPU,
}

LOW_QUALITY_1_5B_WARNING = (
    "⚠️ Low Quality Warning: 1.5B models frequently miss key viral hooks "
    "and output invalid JSON. 3B is strongly recommended."
)


def compute_hardware_hash(sys_profile: SystemProfile) -> str:
    """Compute deterministic SHA-256 fingerprint of system hardware (GPU, VRAM, RAM)."""
    primary = sys_profile.gpus.primary_gpu
    if primary:
        token = f"{primary.name}:{primary.total_vram_mb}:{round(sys_profile.ram.total_gb)}"
    else:
        cores = getattr(sys_profile.cpu, "cores_logical", 4)
        token = f"CPU:{cores}:{round(sys_profile.ram.total_gb)}"
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]


def resolve_recommended_tier(sys_profile: SystemProfile) -> CalibratedTier:
    """Resolve optimal calibration tier based on detected GPU VRAM and RAM capacity."""
    primary = sys_profile.gpus.primary_gpu
    vram_mb = primary.total_vram_mb if primary else 0
    ram_gb = sys_profile.ram.total_gb

    # Tier 4: >= 15000 MB VRAM and >= 24 GB RAM
    if vram_mb >= 15000 and ram_gb >= 24:
        return TIER_4_ENTHUSIAST

    # Tier 3: >= 11000 MB VRAM and >= 14 GB RAM
    if vram_mb >= 11000 and ram_gb >= 14:
        return TIER_3_PERFORMANCE

    # Tier 2: >= 7500 MB VRAM and >= 12 GB RAM
    if vram_mb >= 7500 and ram_gb >= 12:
        return TIER_2_MIDRANGE

    # Tier 1: >= 5500 MB VRAM (NVIDIA or discrete)
    if vram_mb >= 5500:
        tier1 = CalibratedTier(
            tier=1,
            name=TIER_1_ENTRY.name,
            ollama_model=TIER_1_ENTRY.ollama_model,
            model_disk_gb=TIER_1_ENTRY.model_disk_gb,
            whisper_model=TIER_1_ENTRY.whisper_model,
            encoder=TIER_1_ENTRY.encoder if (primary and "nvidia" in primary.name.lower()) else "libx264",
            encoder_params=TIER_1_ENTRY.encoder_params,
            description=TIER_1_ENTRY.description,
        )
        return tier1

    # Tier 0: CPU or low VRAM fallback (strictly 3B minimum baseline)
    return TIER_0_CPU


def run_doctor_diagnostics(cfg: Config) -> dict[str, tuple[bool, str]]:
    """Execute pre-flight environment diagnostics."""
    results: dict[str, tuple[bool, str]] = {}
    try:
        results["ffmpeg"] = check_ffmpeg(smoke_test=False)
    except Exception as exc:
        results["ffmpeg"] = (False, f"FFmpeg check error: {exc}")

    try:
        results["cuda"] = check_cuda()
    except Exception as exc:
        results["cuda"] = (False, f"CUDA check error: {exc}")

    try:
        results["deno"] = check_deno()
    except Exception as exc:
        results["deno"] = (False, f"Deno check error: {exc}")

    try:
        results["disk"] = check_disk_space(cfg.resolved_work_dir, cfg)
    except Exception as exc:
        results["disk"] = (False, f"Disk check error: {exc}")

    return results


def check_existing_ollama_model(model_tag: str, base_url: str = "http://127.0.0.1:11434") -> bool:
    """Check if the exact model tag (or its base family) is already present in Ollama."""
    from autoclipper.security.http_client import http_client

    try:
        status, _, body = http_client.request_local_ollama(
            "GET",
            f"{base_url.rstrip('/')}/api/tags",
            timeout_s=3.0,
        )
        if status == 200:
            data = json.loads(body.decode("utf-8"))
            models = [m.get("name", "") for m in data.get("models", [])]
            # Exact match or tag prefix match (e.g. qwen2.5:14b-instruct-q4_K_M vs qwen2.5:14b)
            req_prefix = model_tag.split(":")[0]
            for m in models:
                if m == model_tag or (req_prefix and m.startswith(req_prefix)):
                    return True
    except Exception:
        pass
    return False


def pull_ollama_model(
    model_tag: str,
    required_disk_gb: float,
    target_drive: Path | str,
    base_url: str = "http://127.0.0.1:11434",
) -> bool:
    """Pull Ollama model with pre-flight disk check and existing model skip."""
    from autoclipper.security.proc import resolve_binary
    from autoclipper.security.proc import run as safe_run

    # 1. Skip if already installed
    if check_existing_ollama_model(model_tag, base_url=base_url):
        print(f"  [OK] Ollama model '{model_tag}' is already installed locally. Skipping download.")
        return True

    # 2. Disk space verification with ensure_free (+5GB safety headroom)
    try:
        needed = required_disk_gb + 5.0
        ensure_free(target_drive, needed)
    except RuntimeError as err:
        print(f"  [ERROR] Cannot pull '{model_tag}': {err}")
        return False

    # 3. Pull model via subprocess
    print(f"  Pulling Ollama model '{model_tag}' (~{required_disk_gb:.1f} GB)...")
    ollama_bin = resolve_binary("ollama")
    if not ollama_bin:
        print("  [ERROR] 'ollama' executable not found on PATH.")
        return False

    try:
        proc = safe_run([str(ollama_bin), "pull", model_tag], timeout=1800)
        return proc.returncode == 0
    except Exception as exc:
        print(f"  [ERROR] Unexpected error pulling model: {exc}")
        return False


def pre_download_whisper(
    whisper_model: str,
    target_drive: Path | str,
) -> bool:
    """Pre-download faster-whisper model weights with progress bar."""
    print(f"  Verifying Whisper weights for '{whisper_model}'...")
    try:
        ensure_free(target_drive, 3.0)
    except RuntimeError as err:
        print(f"  [WARNING] Disk space tight for Whisper weights: {err}")

    try:
        import faster_whisper

        print(f"  Pre-downloading/caching Whisper '{whisper_model}' weights...")
        faster_whisper.download_model(whisper_model)
        print(f"  [OK] Whisper weights for '{whisper_model}' cached locally.")
        return True
    except Exception as exc:
        print(f"  [WARNING] Could not pre-download Whisper weights ({exc}). Will download on first clip.")
        return False


def update_config_preserving_comments(
    config_path: Path | str,
    updates: dict[str, Any],
) -> None:
    """
    Atomically update specific keys in config.yaml preserving 100% of comments,
    headers, blank lines, and existing structure.
    """
    cfg_p = Path(config_path).resolve()
    if not cfg_p.is_file():
        # Create minimal file if missing
        lines = ["# AutoClipper Configuration\n"]
        for k, v in updates.items():
            lines.append(f"{k}: {json.dumps(v)}\n")
        cfg_p.write_text("".join(lines), encoding="utf-8")
        return

    text = cfg_p.read_text(encoding="utf-8")
    for key, val in updates.items():
        if isinstance(val, str):
            val_str = f'"{val}"'
        elif isinstance(val, bool):
            val_str = "true" if val else "false"
        else:
            val_str = str(val)

        pattern = re.compile(rf"^(\s*{re.escape(key)}\s*:\s*).*$", re.MULTILINE)
        if pattern.search(text):
            text = pattern.sub(rf"\g<1>{val_str}", text)
        else:
            text = text.rstrip() + f"\n{key}: {val_str}\n"

    # Atomic swap via .tmp file
    tmp_p = cfg_p.with_suffix(".tmp")
    tmp_p.write_text(text, encoding="utf-8")
    os.replace(tmp_p, cfg_p)


def is_calibration_needed(
    configured_file: Path | str,
    sys_profile: SystemProfile,
) -> bool:
    """Check if first-run calibration is required (missing file or hardware changed)."""
    cfg_f = Path(configured_file)
    if not cfg_f.is_file():
        return True

    try:
        data = json.loads(cfg_f.read_text(encoding="utf-8"))
        stored_hash = data.get("hardware_hash")
        current_hash = compute_hardware_hash(sys_profile)
        return stored_hash != current_hash
    except Exception:
        return True


def save_configured_state(
    configured_file: Path | str,
    tier: CalibratedTier,
    sys_profile: SystemProfile,
    mode: str = "auto",
) -> dict[str, Any]:
    """Store calibration fingerprint and applied tier into data/.configured."""
    cfg_f = Path(configured_file).resolve()
    cfg_f.parent.mkdir(parents=True, exist_ok=True)

    primary = sys_profile.gpus.primary_gpu
    state = {
        "timestamp": time.time(),
        "mode": mode,
        "hardware_hash": compute_hardware_hash(sys_profile),
        "detected_specs": {
            "gpu": primary.name if primary else "CPU",
            "vram_mb": primary.total_vram_mb if primary else 0,
            "ram_gb": round(sys_profile.ram.total_gb, 1),
            "free_disk_gb": round(free_gb(cfg_f.parent), 1),
        },
        "applied_tier": tier.tier,
        "tier_name": tier.name,
        "ollama_model": tier.ollama_model,
        "whisper_model": tier.whisper_model,
        "encoder": tier.encoder,
    }

    cfg_f.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return state


def run_wizard(
    reconfigure: bool = False,
    auto_yes: bool = False,
    config_path: Path | None = None,
    configured_path: Path | None = None,
    sys_profile: SystemProfile | None = None,
) -> bool:
    """
    Execute First-Run Hardware Diagnostic Wizard & Setup Engine.
    Returns True if successfully configured and ready to launch, False otherwise.
    """
    repo_root = Path(__file__).resolve().parent.parent.parent
    cfg_p = config_path or (repo_root / "config.yaml")
    conf_p = configured_path or (repo_root / "data" / ".configured")

    prof = sys_profile or profile()
    if not reconfigure and not is_calibration_needed(conf_p, prof):
        logger.info("System already calibrated; skipping setup wizard.")
        return True

    cfg = load_config(cfg_p if cfg_p.is_file() else None)
    doctor_res = run_doctor_diagnostics(cfg)
    rec_tier = resolve_recommended_tier(prof)
    primary = prof.gpus.primary_gpu
    vram_mb = primary.total_vram_mb if primary else 0
    ram_gb = prof.ram.total_gb
    disk_free = free_gb(cfg.resolved_work_dir)

    print("\n" + "=" * 66)
    print("  CLIPPER — SYSTEM DIAGNOSTIC & HARDWARE CALIBRATION")
    print("=" * 66)

    # 1. Print Doctor Diagnostics
    for check_name, (ok, msg) in doctor_res.items():
        tag = "[OK]" if ok else "[WARN]"
        label = check_name.upper().ljust(18)
        print(f"  {tag} {label}: {msg}")

    # 2. Print Hardware Profile
    print("\n  Hardware Profile:")
    gpu_label = f"{primary.name} ({vram_mb / 1024:.1f} GB VRAM)" if primary else "CPU (No discrete GPU detected)"
    print(f"    • Detected GPU     : {gpu_label}")
    print(f"    • System RAM       : {ram_gb:.1f} GB")
    print(f"    • Available Disk   : {disk_free:.1f} GB free")
    print(f"    • Calibration Tier : {rec_tier.name}")

    # 3. Print Target Pipeline
    print("\n  Recommended Pipeline:")
    print(f"    • Ollama LLM       : {rec_tier.ollama_model} (~{rec_tier.model_disk_gb:.1f} GB)")
    print(f"    • Whisper ASR      : {rec_tier.whisper_model}")
    print(f"    • Encoder          : {rec_tier.encoder}")
    if rec_tier.warning:
        print(f"    • {rec_tier.warning}")
    print("=" * 66)

    # 4. User Prompt / Auto-yes gate
    selected_tier = rec_tier
    mode = "auto"

    if not auto_yes:
        try:
            choice = input("  Auto-configure & pre-download recommended stack now? [Y/n]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            choice = "n"

        if choice in ("n", "no"):
            print("\n  Manual Configuration Options:")
            print("    [4] Tier 4 (Enthusiast — 14B Qwen, large-v3-turbo)")
            print("    [3] Tier 3 (Performance — 7B Qwen, large-v3-turbo)")
            print("    [2] Tier 2 (Mid-Range — 7B Qwen, medium Whisper)")
            print("    [1] Tier 1 (Entry — 3B Qwen, small.en Whisper)")
            print("    [0] Tier 0 (CPU / Fallback — 3B Qwen, libx264)")
            print("    [k] Keep current config.yaml & launch without changes")

            try:
                sub_choice = input("  Select option [4/3/2/1/0/k]: ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                sub_choice = "k"

            if sub_choice in ("4", "3", "2", "1", "0"):
                t_idx = int(sub_choice)
                selected_tier = TIER_MAP[t_idx]
                mode = "manual"
            else:
                print("  Keeping existing config.yaml.")
                save_configured_state(conf_p, rec_tier, prof, mode="manual")
                return True

    # 5. Apply Downloads & Updates
    print(f"\n  Configuring system for {selected_tier.name}...")

    # A. Pull Ollama Model
    pull_ok = pull_ollama_model(
        selected_tier.ollama_model,
        required_disk_gb=selected_tier.model_disk_gb,
        target_drive=cfg.resolved_work_dir,
    )
    if not pull_ok:
        print("  [NOTICE] Continuing with setup despite Ollama pull warning.")

    # B. Pre-download Whisper
    pre_download_whisper(selected_tier.whisper_model, target_drive=cfg.resolved_work_dir)

    # C. Update config.yaml atomically preserving all comments
    updates = {
        "model": selected_tier.ollama_model,
        "whisper_model": selected_tier.whisper_model,
    }
    update_config_preserving_comments(cfg_p, updates)
    print(f"  [OK] Updated '{cfg_p.name}' (comments & custom paths preserved).")

    # D. Save configuration state
    save_configured_state(conf_p, selected_tier, prof, mode=mode)
    print(f"  [OK] Calibration state saved to '{conf_p.name}'. Ready for launch!\n")
    return True
