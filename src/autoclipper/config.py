"""Configuration management for AutoClipper.

Governed by PLAN.md §6.1, MODULES.md §2.2, and FIX.md C14.
"""

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigValidationError(ValueError):
    """Raised when configuration values are invalid with actionable human-readable explanations."""
    pass


class ScoringWeights(BaseModel):
    """Centralized candidate/hook/virality scoring weights (extra fields forbidden)."""

    model_config = ConfigDict(extra="forbid")

    llm: float = 0.35
    heat: float = 0.15
    energy: float = 0.15
    peaks: float = 0.10
    laughter: float = 0.10
    scene_changes: float = 0.05
    heur: float = 0.05
    agree: float = 0.05
    silence_penalty: float = 0.10

    def as_dict(self) -> dict[str, float]:
        return self.model_dump()

    @classmethod
    def base_defaults(cls) -> dict[str, float]:
        """5-factor base fusion weights summing to 1.0."""
        return {
            "llm": 0.45,
            "heat": 0.20,
            "energy": 0.15,
            "heur": 0.10,
            "agree": 0.10,
        }

    def get(self, key: str, default: float = 0.0) -> float:
        return float(getattr(self, key, default))

    def __getitem__(self, key: str) -> float:
        if not hasattr(self, key):
            raise KeyError(key)
        return float(getattr(self, key))

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key in type(self).model_fields


class Config(BaseSettings):
    """Pydantic settings model holding all pipeline parameters."""

    model_config = SettingsConfigDict(
        env_prefix="AUTOCLIPPER_",
        extra="forbid",
        case_sensitive=False,
    )

    config_version: int = 2
    model: str = "qwen2.5:14b"
    ollama_model_digest: str | None = None
    require_ollama_digest: bool = False
    num_ctx: int = 8192
    llm_timeout_s: float = 300.0
    min_dur: float = 25.0
    max_dur: float = 40.0
    top_n: int = 3
    window_s: float = 360.0
    overlap_s: float = 45.0
    min_gap_s: float = 45.0
    whisper_model: str = "large-v3-turbo"
    whisper_device: str = "auto"
    whisper_compute_type: str = "auto"
    language: str = "en"
    hook_seconds: float = 4.0
    fps: float = 30.0
    max_source_minutes: float = 240.0
    max_source_duration_s: float = 14400.0
    max_upload_bytes: int = 4 * 1024 * 1024 * 1024
    max_cta_image_bytes: int = 20 * 1024 * 1024
    min_free_gb: float = 15.0
    posted_grace_hours: float = 48.0
    keep_source: bool = False
    keep_cuts: bool = True
    caption_font: str = "Montserrat ExtraBold"
    caption_size: int | None = None
    video_encoder: str = "auto"
    encoder_preset: str = "balanced"
    llm_only_scoring: bool = False
    scoring_weights: ScoringWeights = Field(default_factory=ScoringWeights)
    # Audio polish settings (PLAN Phase 2 Task 2.4)
    audio_loudnorm: bool = True
    audio_target_lufs: float = -14.0
    audio_target_tp: float = -1.5
    audio_target_lra: float = 11.0
    audio_denoise: bool = False
    audio_trim_silence: bool = False
    audio_remove_fillers: bool = False

    # Overlay & Visual Branding settings (PLAN Phase 3 Task 3.5)
    watermark_path: Path | None = None
    watermark_position: str = "top-right"
    watermark_opacity: float = 0.85
    watermark_scale: float = 0.15
    progress_bar: bool = False
    progress_bar_color: str = "#e50914"
    progress_bar_height: int = 8
    auto_thumbnail: bool = True

    # Auto punch-in / zoom settings (PLAN Phase 3 Task 3.7)
    zoom_intensity: str = "off"  # "off" | "low" | "med" | "high"
    zoom_min_gap: float = 5.0

    # Keyword & Emoji Highlighting settings (PLAN Phase 3 Task 3.8)
    enable_keyword_highlights: bool = False
    enable_emojis: bool = False

    # Layout & Brand Kit Runtime Settings (PLAN Phase 4)
    aspect_ratio: str = "9:16"
    caption_style: str = "karaoke"
    banner_style: str = "enabled"
    custom_banner_text: str = ""
    cta_text: str = ""

    vram_baseline_mb: int = 1500
    rate_limit_requests_per_s: float = 0.333
    rate_limit_capacity: int = 2
    PROMPT_VERSION: str = "v1"
    SCHEMA_VERSION: str = "1"

    app_home: Path = Path(__file__).resolve().parent.parent.parent
    work_dir: Path = Path("work")
    output_dir: Path = Path("output")
    assets_dir: Path = Path("assets")

    @model_validator(mode="after")
    def validate_bounds(self) -> "Config":
        if self.min_dur > self.max_dur:
            raise ConfigValidationError(
                f"Invalid duration bounds: min_dur ({self.min_dur}s) cannot be greater than max_dur ({self.max_dur}s)."
            )
        if self.max_dur > self.max_source_duration_s:
            self.max_dur = float(self.max_source_duration_s)
        valid_aspects = {"9:16", "16:9", "1:1", "4:5"}
        if self.aspect_ratio not in valid_aspects:
            raise ConfigValidationError(
                f"Invalid aspect_ratio '{self.aspect_ratio}'. Must be one of: {sorted(valid_aspects)}."
            )
        valid_zooms = {"off", "low", "med", "high"}
        if self.zoom_intensity not in valid_zooms:
            raise ConfigValidationError(
                f"Invalid zoom_intensity '{self.zoom_intensity}'. Must be one of: {sorted(valid_zooms)}."
            )
        return self

    @property
    def resolved_work_dir(self) -> Path:
        """Resolve work directory against app_home if relative."""
        if self.work_dir.is_absolute():
            return self.work_dir
        return (self.app_home / self.work_dir).resolve()

    @property
    def resolved_output_dir(self) -> Path:
        """Resolve output directory against app_home if relative."""
        if self.output_dir.is_absolute():
            return self.output_dir
        return (self.app_home / self.output_dir).resolve()

    @property
    def resolved_assets_dir(self) -> Path:
        """Resolve assets directory against app_home if relative."""
        if self.assets_dir.is_absolute():
            return self.assets_dir
        return (self.app_home / self.assets_dir).resolve()


def migrate_config_dict(data: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Migrate legacy configuration dictionaries to the current config_version schema.

    Returns:
        (migrated_dict, list_of_migration_notices)
    """
    migrated = dict(data)
    notices: list[str] = []
    version = migrated.get("config_version", 1)

    if version == 1:
        # Legacy v1 migrations
        if "ollama_model" in migrated:
            migrated["model"] = migrated.pop("ollama_model")
            notices.append("Migrated legacy field 'ollama_model' -> 'model'.")
        if "fast_mode" in migrated:
            fast = migrated.pop("fast_mode")
            if fast:
                migrated["model"] = "qwen2.5:0.5b"
            notices.append(f"Migrated legacy field 'fast_mode={fast}' -> model selection.")
        if migrated.get("caption_style") == "karaoke_yellow":
            migrated["caption_style"] = "karaoke"
            notices.append("Migrated 'karaoke_yellow' caption style to 'karaoke'.")
        migrated["config_version"] = 2
        notices.append("Upgraded config_version 1 -> 2.")

    return migrated, notices


def load_config(config_path: Path | str | None = None) -> Config:
    """Load configuration from YAML file and environment variables without import side-effects."""
    target_path: Path | None = None

    if config_path is not None:
        target_path = Path(config_path)
    elif "AUTOCLIPPER_CONFIG" in os.environ:
        target_path = Path(os.environ["AUTOCLIPPER_CONFIG"])
    elif Path("config.yaml").is_file():
        target_path = Path("config.yaml")
    else:
        # Check relative to app_home
        default_home_cfg = Path(__file__).resolve().parent.parent.parent / "config.yaml"
        if default_home_cfg.is_file():
            target_path = default_home_cfg

    yaml_data: dict[str, Any] = {}
    if target_path is not None and target_path.is_file():
        with open(target_path, "r", encoding="utf-8") as f:
            loaded = yaml.safe_load(f)
            if isinstance(loaded, dict):
                yaml_data = loaded

    # Allow environment variables (AUTOCLIPPER_<FIELD>) to override YAML values
    for k in list(yaml_data.keys()):
        env_key = f"AUTOCLIPPER_{k.upper()}"
        if env_key in os.environ:
            yaml_data.pop(k)

    migrated_data, notices = migrate_config_dict(yaml_data)
    try:
        return Config(**migrated_data)
    except ValidationError as err:
        error_msgs = []
        for e in err.errors():
            loc = ".".join(str(p) for p in e.get("loc", []))
            msg = e.get("msg", "invalid value")
            error_msgs.append(f"Field '{loc}': {msg}")
        joined = "; ".join(error_msgs)
        raise ConfigValidationError(f"Invalid AutoClipper configuration: {joined}") from err
