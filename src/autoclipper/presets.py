"""Presets and Brand Kits for AutoClipper.

A preset fully determines style, layout, CTA, outro, and aspect ratio,
and can be exported, imported, and shared as a single JSON file.
Governed by PLAN.md §4.5 and Phase 4 Task 4.1.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from autoclipper.config import Config, load_config

logger = logging.getLogger(__name__)


class Preset(BaseModel):
    """Declarative specification of styling, framing, branding, and platform layout."""

    model_config = ConfigDict(extra="forbid")

    name: str
    label: str
    description: str = ""
    aspect_ratio: str = "9:16"
    framing_pref: str = "auto"
    caption_style: str = "karaoke"
    banner_style: str = "enabled"
    banner_visibility: str = "hook"
    custom_banner_text: str | None = None
    cta_text: str | None = None
    cta_visibility: str = "end"
    cta_video_mode: str = "append"
    cta_audio_mode: str = "mute"
    zoom_intensity: str = "off"
    enable_keyword_highlights: bool = False
    enable_emojis: bool = False
    progress_bar: bool = False
    progress_bar_color: str = "#e50914"
    progress_bar_height: int = 8
    watermark_position: str = "top-right"
    watermark_opacity: float = 0.85
    extra_meta: dict[str, str] = Field(default_factory=dict)


def _resolve_presets_dir(directory: Path | None = None) -> Path:
    if directory is not None:
        return Path(directory).resolve()
    # Check default project data/presets
    default_dir = Path(__file__).resolve().parent.parent.parent / "data" / "presets"
    if default_dir.is_dir():
        return default_dir
    alt_dir = Path("data/presets").resolve()
    if alt_dir.is_dir():
        return alt_dir
    return default_dir


def load_presets(directory: Path | None = None) -> dict[str, Preset]:
    """Discover and parse all JSON preset brand kits from the presets directory."""
    p_dir = _resolve_presets_dir(directory)
    presets: dict[str, Preset] = {}

    if not p_dir.is_dir():
        logger.debug("Presets directory not found at %s", p_dir)
        return presets

    for file_path in sorted(p_dir.glob("*.json")):
        try:
            raw = json.loads(file_path.read_text(encoding="utf-8"))
            preset = Preset(**raw)
            presets[preset.name] = preset
        except Exception as exc:
            logger.warning("Failed to load preset from %s: %s", file_path, exc)

    return presets


def get_preset(name: str, directory: Path | None = None) -> Preset:
    """Retrieve preset by name with case-insensitive fallback to 'podcast'."""
    presets = load_presets(directory)
    lookup = name.lower().strip()
    if lookup in presets:
        return presets[lookup]

    # Search by label substring
    for p in presets.values():
        if lookup in p.name.lower() or lookup in p.label.lower():
            return p

    if "podcast" in presets:
        return presets["podcast"]
    elif presets:
        return next(iter(presets.values()))

    # Hardcoded fallback preset if directory empty
    return Preset(
        name="podcast",
        label="Podcast & Longform Conversation",
        description="Default high-retention conversation preset.",
    )


def export_preset(preset: Preset, target_path: Path | str) -> Path:
    """Export a preset brand kit as a standalone, shareable single JSON file."""
    t_path = Path(target_path).resolve()
    t_path.parent.mkdir(parents=True, exist_ok=True)
    t_path.write_text(json.dumps(preset.model_dump(), indent=2), encoding="utf-8")
    logger.info("Exported preset '%s' to %s", preset.name, t_path)
    return t_path


def import_preset(source_path: Path | str, target_dir: Path | None = None) -> Preset:
    """Import and validate a shared preset JSON file into the presets directory."""
    s_path = Path(source_path).resolve()
    if not s_path.is_file():
        raise FileNotFoundError(f"Preset file to import not found: {s_path}")

    raw = json.loads(s_path.read_text(encoding="utf-8"))
    preset = Preset(**raw)

    dest_dir = _resolve_presets_dir(target_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    target_file = dest_dir / f"{preset.name}.json"
    target_file.write_text(json.dumps(preset.model_dump(), indent=2), encoding="utf-8")
    logger.info("Imported preset '%s' into %s", preset.name, target_file)
    return preset


def apply_preset_to_config(preset: Preset, cfg: Config | None = None) -> Config:
    """Apply preset values to an existing or fresh Config object."""
    config = cfg.model_copy(deep=True) if cfg is not None else load_config()

    config.zoom_intensity = preset.zoom_intensity
    config.enable_keyword_highlights = preset.enable_keyword_highlights
    config.enable_emojis = preset.enable_emojis
    config.progress_bar = preset.progress_bar
    config.progress_bar_color = preset.progress_bar_color
    config.progress_bar_height = preset.progress_bar_height
    config.watermark_position = preset.watermark_position
    config.watermark_opacity = preset.watermark_opacity

    return config
