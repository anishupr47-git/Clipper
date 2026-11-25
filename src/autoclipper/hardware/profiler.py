"""AutoClipper Hardware Profiler Engine.

Collects machine capabilities across CPU, RAM, GPU, FFmpeg, Ollama, disk, and network.
Governed by V3_PLAN.md §4.0 Step 1 and Phase 1A Task 1.1.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from autoclipper.hardware import _probe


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
        """Return the best discrete GPU, or first integrated GPU, or None."""
        discrete = [g for g in self.gpus if not g.is_integrated]
        if discrete:
            # Sort by highest free VRAM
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
    """Consolidated typed profile of the local machine capabilities."""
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
        """Convert typed profile into raw dictionary representation."""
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
        """Generate human-readable console summary."""
        return _probe.format_cli_summary(self.to_dict())


def profile(target_dir: str = ".") -> SystemProfile:
    """Execute machine probe and return a strongly typed SystemProfile instance."""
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
    return _probe.collect_system_profile(target_dir=target_dir)
