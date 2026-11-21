"""Data-driven caption style templates for AutoClipper.

Loads customizable subtitle styles from data/caption_styles/*.json
specifying fonts, colors, active highlights, outlines, shadows, alignments,
and aspect-ratio-specific safe zones.

Governed by PLAN.md §4.3 and Phase 3 Task 3.3.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class SafeZone(BaseModel):
    """Aspect-ratio-specific layout parameters for captions."""

    margin_v: int = 180
    margin_h: int = 40
    font_size: int = 48


class CaptionStyle(BaseModel):
    """Complete visual styling definition for subtitle generation."""

    name: str
    label: str = ""
    font_name: str = "Montserrat ExtraBold"
    font_size_scale: float = 1.0
    primary_color: str = "&H00FFFFFF"
    highlight_color: str = "&H0000FFFF"
    outline_color: str = "&H00000000"
    shadow_color: str = "&H80000000"
    outline_width: float = 3.0
    shadow_depth: float = 2.0
    alignment: int = 2
    margin_v: int = 180
    margin_h: int = 40
    bold: bool = True
    uppercase: bool = True
    safe_zones: dict[str, SafeZone] = Field(default_factory=dict)

    def resolve_geometry(self, aspect_ratio: str, is_stacked: bool = False) -> tuple[int, int, int]:
        """Return (margin_v, margin_h, font_size) adapting to aspect ratio and stacked CTA."""
        if aspect_ratio in self.safe_zones:
            sz = self.safe_zones[aspect_ratio]
            mv = sz.margin_v
            mh = sz.margin_h
            fs = sz.font_size
        else:
            mv = self.margin_v
            mh = self.margin_h
            fs = int(48 * self.font_size_scale)

        if is_stacked and aspect_ratio in ("9:16", "4:5"):
            mv = int(mv * 1.5)  # push captions up to avoid overlapping bottom CTA video

        return (mv, mh, fs)


_STYLES_CACHE: dict[str, CaptionStyle] = {}


def _default_styles_dir() -> Path:
    """Resolve default data/caption_styles directory."""
    return Path(__file__).resolve().parent.parent.parent / "data" / "caption_styles"


def load_caption_styles(styles_dir: Path | str | None = None) -> dict[str, CaptionStyle]:
    """Load all caption style JSON templates from disk."""
    global _STYLES_CACHE
    p = Path(styles_dir).resolve() if styles_dir else _default_styles_dir()
    if not p.is_dir():
        # Return fallback default style
        return {"karaoke": CaptionStyle(name="karaoke", label="Karaoke Pop (Default)")}

    styles: dict[str, CaptionStyle] = {}
    for jf in p.glob("*.json"):
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
            style = CaptionStyle(**data)
            styles[style.name] = style
        except Exception as exc:
            logger.warning("Failed loading caption style from %s: %s", jf, exc)

    if not styles:
        styles["karaoke"] = CaptionStyle(name="karaoke", label="Karaoke Pop (Default)")

    _STYLES_CACHE = styles
    return styles


def get_caption_style(name: str | None = None, styles_dir: Path | str | None = None) -> CaptionStyle:
    """Retrieve requested style by name, falling back to 'karaoke' or first available."""
    styles = load_caption_styles(styles_dir)
    target = (name or "karaoke").strip().lower()
    if target in styles:
        return styles[target]
    if "karaoke" in styles:
        return styles["karaoke"]
    return next(iter(styles.values()))


def list_caption_styles(styles_dir: Path | str | None = None) -> list[dict[str, Any]]:
    """List available style descriptors for UI dropdowns and CLI selectors."""
    styles = load_caption_styles(styles_dir)
    return [
        {
            "name": s.name,
            "label": s.label or s.name.title(),
            "font_name": s.font_name,
            "primary_color": s.primary_color,
            "highlight_color": s.highlight_color,
            "bold": s.bold,
            "uppercase": s.uppercase,
        }
        for s in styles.values()
    ]
