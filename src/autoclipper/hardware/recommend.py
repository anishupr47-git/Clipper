"""AutoClipper Hardware Recommendation Engine.

Selects optimal operational tier (T0-T4) and generates Fast, Balanced, and Best configurations
tailored to the machine's CPU, RAM, GPU VRAM, and FFmpeg encoders.
Governed by V3_PLAN.md §4.0 Step 3 and Phase 1A Task 1.3.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from autoclipper.hardware.profiler import SystemProfile
from autoclipper.hardware.review import ReviewReport, review


@dataclass
class ProfileRecommendation:
    mode: str  # fast, balanced, best
    whisper_model: str
    whisper_compute_type: str
    whisper_device: str
    ollama_model: str
    encoder: str
    encoder_preset: str
    resolution: str
    face_tracking: bool
    max_workers: int
    est_vram_mb: int
    est_ram_gb: float
    est_time_per_10min: str
    download_size_gb: float
    description: str
    is_default: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "whisper_model": self.whisper_model,
            "whisper_compute_type": self.whisper_compute_type,
            "whisper_device": self.whisper_device,
            "ollama_model": self.ollama_model,
            "encoder": self.encoder,
            "encoder_preset": self.encoder_preset,
            "resolution": self.resolution,
            "face_tracking": self.face_tracking,
            "max_workers": self.max_workers,
            "est_vram_mb": self.est_vram_mb,
            "est_ram_gb": self.est_ram_gb,
            "est_time_per_10min": self.est_time_per_10min,
            "download_size_gb": self.download_size_gb,
            "description": self.description,
            "is_default": self.is_default,
        }


@dataclass
class RecommendedConfiguration:
    tier: str  # T0, T1, T2, T3, T4
    tier_name: str
    primary_hardware: str
    fast: ProfileRecommendation
    balanced: ProfileRecommendation
    best: ProfileRecommendation
    selected_mode: str = "balanced"
    notes: list[str] = field(default_factory=list)

    @property
    def selected(self) -> ProfileRecommendation:
        if self.selected_mode == "fast":
            return self.fast
        if self.selected_mode == "best":
            return self.best
        return self.balanced

    def to_dict(self) -> dict[str, Any]:
        return {
            "tier": self.tier,
            "tier_name": self.tier_name,
            "primary_hardware": self.primary_hardware,
            "selected_mode": self.selected_mode,
            "fast": self.fast.to_dict(),
            "balanced": self.balanced.to_dict(),
            "best": self.best.to_dict(),
            "notes": self.notes,
        }

    def format_console(self) -> str:
        lines = [
            "------------------------------------------------",
            "AutoClipper Hardware Recommendations            ",
            "------------------------------------------------",
            f"Detected Tier:    {self.tier} ({self.tier_name})",
            f"Primary Hardware: {self.primary_hardware}",
            "",
            "Available Profiles:",
        ]

        for prof in (self.fast, self.balanced, self.best):
            marker = " (Default)" if prof.is_default else ""
            lines.append(f"  [{prof.mode.upper()}]{marker}")
            lines.append(f"    Description:    {prof.description}")
            lines.append(f"    Whisper Model:  {prof.whisper_model} ({prof.whisper_compute_type}, {prof.whisper_device})")
            lines.append(f"    Ollama Model:   {prof.ollama_model}")
            lines.append(f"    Video Encoder:  {prof.encoder} (preset {prof.encoder_preset}) @ {prof.resolution}")
            lines.append(f"    Face Tracking:  {'Enabled' if prof.face_tracking else 'Disabled'}")
            lines.append(f"    Est. Resources: {prof.est_vram_mb} MB VRAM, {prof.est_ram_gb:.1f} GB RAM")
            lines.append(f"    Est. Runtime:   {prof.est_time_per_10min}")
            lines.append(f"    Download Size:  {prof.download_size_gb:.1f} GB")
            lines.append("")

        lines.append("------------------------------------------------")
        return "\n".join(lines)


def _load_tiers(tiers_path: Path | str | None = None) -> dict[str, Any]:
    if tiers_path:
        p = Path(tiers_path)
    else:
        p = Path("data/tiers.json")
        if not p.is_file():
            alt = Path(__file__).resolve().parent.parent.parent.parent / "data" / "tiers.json"
            if alt.is_file():
                p = alt

    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8")).get("tiers", {})
        except Exception:
            pass
    return {}


def determine_tier(profile_data: dict[str, Any]) -> tuple[str, str]:
    """Classify machine into T0-T4 tier based on GPU VRAM or Apple unified memory.

    Returns (tier_code, hardware_description).
    """
    gpus_data = profile_data.get("gpus", {})
    gpu_list = gpus_data.get("gpus", [])
    os_info = profile_data.get("os", {})
    is_apple = os_info.get("system") == "Darwin"
    ram_info = profile_data.get("ram", {})
    total_ram = ram_info.get("total_gb", 8.0)

    # 1. Apple Silicon classification
    if is_apple:
        if total_ram < 16.0:
            return "T1", f"Apple Silicon Unified Memory ({total_ram:.0f} GB)"
        elif total_ram < 32.0:
            return "T2", f"Apple Silicon Unified Memory ({total_ram:.0f} GB)"
        elif total_ram < 64.0:
            return "T3", f"Apple Silicon Unified Memory ({total_ram:.0f} GB)"
        else:
            return "T4", f"Apple Silicon Unified Memory ({total_ram:.0f} GB)"

    # 2. Discrete / Dedicated GPU classification
    discrete = [g for g in gpu_list if not g.get("is_integrated")]
    if not discrete:
        cpu_model = profile_data.get("cpu", {}).get("model", "CPU")
        return "T0", f"{cpu_model} (CPU-only / iGPU)"

    primary = max(discrete, key=lambda g: g.get("total_vram_mb", 0))
    vram_mb = primary.get("total_vram_mb", 0)
    vram_gb = round(vram_mb / 1024, 1)
    name = primary.get("name", "GPU")
    desc = f"{name} ({vram_gb:.1f} GB VRAM)"

    if vram_gb < 4.0:
        return "T0", desc
    elif vram_gb < 8.0:
        return "T1", desc
    elif vram_gb < 12.0:
        return "T2", desc
    elif vram_gb < 16.0:
        return "T3", desc
    else:
        return "T4", desc


def select_encoder(
    profile_data: dict[str, Any],
    tier: str,
) -> tuple[str, dict[str, str]]:
    """Select best supported hardware video encoder and map presets for fast/balanced/best.

    Returns (encoder_name, preset_map).
    """
    ff_info = profile_data.get("ffmpeg", {})
    available_encoders = ff_info.get("encoders", ["libx264"])
    os_name = profile_data.get("os", {}).get("system", "")

    gpus_data = profile_data.get("gpus", {})
    gpu_list = gpus_data.get("gpus", [])
    discrete = [g for g in gpu_list if not g.get("is_integrated")]
    primary_vendor = discrete[0].get("vendor", "") if discrete else ""

    if "h264_nvenc" in available_encoders and ("NVIDIA" in primary_vendor or not primary_vendor):
        return "h264_nvenc", {"fast": "p2", "balanced": "p4", "best": "p6"}
    if "h264_videotoolbox" in available_encoders and os_name == "Darwin":
        return "h264_videotoolbox", {"fast": "default", "balanced": "default", "best": "default"}
    if "h264_amf" in available_encoders and "AMD" in primary_vendor:
        return "h264_amf", {"fast": "speed", "balanced": "balanced", "best": "quality"}
    if "h264_qsv" in available_encoders and ("Intel" in primary_vendor or tier == "T0"):
        return "h264_qsv", {"fast": "veryfast", "balanced": "medium", "best": "slow"}

    # Software fallback
    return "libx264", {"fast": "ultrafast", "balanced": "veryfast", "best": "medium"}


def recommend(
    target: SystemProfile | dict[str, Any],
    report: ReviewReport | None = None,
    tiers_path: Path | str | None = None,
) -> RecommendedConfiguration:
    """Analyze profile and review report to generate tailored configuration recommendations."""
    profile_data = target.to_dict() if isinstance(target, SystemProfile) else target
    if report is None:
        report = review(profile_data)

    tiers_table = _load_tiers(tiers_path)
    tier_code, hardware_desc = determine_tier(profile_data)
    tier_data = tiers_table.get(tier_code, {})
    modes_data = tier_data.get("modes", {})

    encoder_name, preset_map = select_encoder(profile_data, tier_code)

    # Hardware capabilities check
    gpus_data = profile_data.get("gpus", {})
    gpu_list = gpus_data.get("gpus", [])
    discrete = [g for g in gpu_list if not g.get("is_integrated")]
    max_physical_vram_mb = discrete[0].get("total_vram_mb", 0) if discrete else 0
    is_nvidia = any("NVIDIA" in g.get("vendor", "") for g in (discrete or gpu_list))

    notes: list[str] = []
    if tier_code == "T0":
        notes.append("System running without dedicated GPU. Video transcription and encoding will use CPU.")
    elif gpus_data.get("is_hybrid", False):
        notes.append("Hybrid dual-GPU detected. Ensure AutoClipper runs on the dedicated GPU for best performance.")

    # Build profiles for fast, balanced, best
    built_modes: dict[str, ProfileRecommendation] = {}
    for mode_key in ("fast", "balanced", "best"):
        raw_m = modes_data.get(mode_key, {})

        # Whisper device adaptation
        w_device = raw_m.get("whisper_device", "cpu")
        w_compute = raw_m.get("whisper_compute_type", "int8")
        if tier_code == "T0" or not is_nvidia:
            # Non-CUDA devices run Whisper on CPU in CTranslate2
            w_device = "cpu"
            w_compute = "int8"

        # VRAM ceiling enforcement: strictly never recommend >85% of physical VRAM
        est_vram = raw_m.get("est_vram_mb", 0)
        if max_physical_vram_mb > 0:
            headroom_limit = int(max_physical_vram_mb * 0.85)
            if est_vram > headroom_limit:
                est_vram = headroom_limit

        built_modes[mode_key] = ProfileRecommendation(
            mode=mode_key,
            whisper_model=raw_m.get("whisper_model", "small"),
            whisper_compute_type=w_compute,
            whisper_device=w_device,
            ollama_model=raw_m.get("ollama_model", "llama3.2:3b"),
            encoder=encoder_name,
            encoder_preset=preset_map.get(mode_key, "medium"),
            resolution=raw_m.get("resolution", "1080x1920"),
            face_tracking=raw_m.get("face_tracking", False),
            max_workers=raw_m.get("max_workers", 1),
            est_vram_mb=est_vram,
            est_ram_gb=raw_m.get("est_ram_gb", 8.0),
            est_time_per_10min=raw_m.get("est_time_per_10min", "~5 minutes (estimate)"),
            download_size_gb=raw_m.get("download_size_gb", 5.0),
            description=raw_m.get("description", ""),
            is_default=(mode_key == "balanced"),
        )

    return RecommendedConfiguration(
        tier=tier_code,
        tier_name=tier_data.get("name", tier_code),
        primary_hardware=hardware_desc,
        fast=built_modes["fast"],
        balanced=built_modes["balanced"],
        best=built_modes["best"],
        selected_mode="balanced",
        notes=notes,
    )
