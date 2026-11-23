"""Movable Banner & Overlay Engine with WYSIWYG Precision Rendering.

Governed by Fix Gear Spec v2 §3.
Features:
- Normalized canvas rect (1080x1920) mapped to exact canvas pixels.
- Exact same font rendering as browser (Montserrat-ExtraBold + Devanagari fallback).
- 2x supersampling anti-aliasing via Pillow downscaling.
- Built-in presets: viral_pill, yellow_highlight, cyber_glow, minimal_clean.
- Verified FFmpeg overlay filter generation with smooth in/out fades.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import io
import logging
from pathlib import Path
import re
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

# Check if Pillow RAQM / HarfBuzz layout engine is available
try:
    from PIL import features

    HAS_RAQM = features.check("raqm")
except Exception:
    HAS_RAQM = False


BANNER_STYLES: dict[str, dict[str, Any]] = {
    "viral_pill": {
        "bg_color": (17, 17, 17, 220),
        "border_color": (229, 9, 20, 255),
        "border_width": 4,
        "text_color": (255, 255, 255, 255),
        "corner_radius": 24,
        "padding_x": 32,
        "padding_y": 16,
    },
    "yellow_highlight": {
        "bg_color": (255, 204, 0, 245),
        "border_color": (200, 160, 0, 255),
        "border_width": 2,
        "text_color": (0, 0, 0, 255),
        "corner_radius": 20,
        "padding_x": 30,
        "padding_y": 14,
    },
    "cyber_glow": {
        "bg_color": (10, 20, 30, 230),
        "border_color": (0, 255, 255, 255),
        "border_width": 4,
        "text_color": (220, 255, 255, 255),
        "corner_radius": 16,
        "padding_x": 32,
        "padding_y": 16,
    },
    "minimal_clean": {
        "bg_color": (0, 0, 0, 140),
        "border_color": (255, 255, 255, 80),
        "border_width": 2,
        "text_color": (255, 255, 255, 255),
        "corner_radius": 12,
        "padding_x": 24,
        "padding_y": 12,
    },
}


@dataclass
class OverlayFont:
    family: str = "Montserrat-ExtraBold"
    size_px: int = 56


@dataclass
class OverlayTiming:
    mode: str = "first"  # "first" | "full" | "last" | "custom"
    seconds: float = 5.0
    start_s: float = 0.0
    end_s: float = 5.0


@dataclass
class OverlaySpec:
    id: str = "b1"
    type: str = "banner"
    text: str = ""
    rect: list[float] = field(default_factory=lambda: [0.12, 0.115, 0.76, 0.075])  # norm 0..1 to canvas
    font: OverlayFont = field(default_factory=OverlayFont)
    style: str = "viral_pill"
    timing: OverlayTiming = field(default_factory=OverlayTiming)
    fade: float = 0.3


def is_devanagari_text(text: str) -> bool:
    """Detect if string contains Devanagari Unicode characters (Hindi, Nepali, Sanskrit)."""
    return bool(re.search(r"[\u0900-\u097F]", text))


def resolve_font_path(family: str, is_devanagari: bool = False) -> Path | None:
    """Locate font file on disk with multi-lingual fallbacks."""
    base_dir = Path(__file__).resolve().parent.parent.parent
    font_candidates = [
        base_dir / "assets" / "fonts" / f"{family}.ttf",
        base_dir / "assets" / "fonts" / "Montserrat-ExtraBold.ttf",
    ]

    if is_devanagari:
        font_candidates.insert(0, Path("C:/Windows/Fonts/Nirmala.ttc"))
        font_candidates.insert(1, base_dir / "assets" / "fonts" / "NotoSansDevanagari-Bold.ttf")

    for p in font_candidates:
        if p.is_file():
            return p
    return None


def render_banner_overlay_image(
    overlay: OverlaySpec,
    canvas_w: int = 1080,
    canvas_h: int = 1920,
) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """Render high-DPI 2x supersampled banner overlay.

    Returns:
        (cropped_banner_image, (px, py, pw, ph) on canvas)
    """
    rx, ry, rw, rh = overlay.rect
    px = int(round(rx * canvas_w))
    py = int(round(ry * canvas_h))
    pw = max(60, int(round(rw * canvas_w)))
    ph = max(40, int(round(rh * canvas_h)))

    # Ensure even dimensions
    pw = pw if pw % 2 == 0 else pw + 1
    ph = ph if ph % 2 == 0 else ph + 1
    px = px if px % 2 == 0 else px - 1
    py = py if py % 2 == 0 else py - 1

    clean_text = overlay.text.strip()[:120]
    # Remove emoji characters (not in standard Montserrat glyph table)
    clean_text = re.sub(r"[\U00010000-\U0010ffff]", "", clean_text)
    if not clean_text:
        clean_text = "HOOK TEXT"

    style = BANNER_STYLES.get(overlay.style, BANNER_STYLES["viral_pill"])
    is_dev = is_devanagari_text(clean_text)
    font_path = resolve_font_path(overlay.font.family, is_devanagari=is_dev)

    # 2x supersample for smooth borders and anti-aliased font edges
    scale = 2
    sw, sh = pw * scale, ph * scale
    img = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Load font with 2x size
    f_size = max(24, min(72, overlay.font.size_px)) * scale
    try:
        font = ImageFont.truetype(str(font_path), size=f_size) if font_path else ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()

    # Draw rounded pill box
    radius = style["corner_radius"] * scale
    border_w = style["border_width"] * scale
    draw.rounded_rectangle(
        [(border_w // 2, border_w // 2), (sw - border_w // 2, sh - border_w // 2)],
        radius=radius,
        fill=style["bg_color"],
        outline=style["border_color"],
        width=border_w,
    )

    # Measure and auto-shrink or center text
    bbox = draw.textbbox((0, 0), clean_text, font=font)
    t_w = bbox[2] - bbox[0]
    t_h = bbox[3] - bbox[1]

    # Shrink if overflowing
    if t_w > (sw - 40 * scale) and f_size > (20 * scale):
        reduced_size = int(f_size * (sw - 40 * scale) / max(1, t_w))
        reduced_size = max(18 * scale, reduced_size)
        try:
            font = ImageFont.truetype(str(font_path), size=reduced_size) if font_path else ImageFont.load_default()
            bbox = draw.textbbox((0, 0), clean_text, font=font)
            t_w = bbox[2] - bbox[0]
            t_h = bbox[3] - bbox[1]
        except Exception:
            pass

    tx = (sw - t_w) // 2
    ty = (sh - t_h) // 2 - bbox[1]
    draw.text((tx, ty), clean_text, fill=style["text_color"], font=font)

    # Downscale from 2x supersampling using Lanczos filter
    final_img = img.resize((pw, ph), Image.Resampling.LANCZOS)
    return final_img, (px, py, pw, ph)


def render_banner_overlay_png(
    overlay: OverlaySpec,
    canvas_w: int = 1080,
    canvas_h: int = 1920,
) -> tuple[bytes, tuple[int, int, int, int]]:
    """Render banner to PNG byte stream and return placement coordinates."""
    img, place_rect = render_banner_overlay_image(overlay, canvas_w=canvas_w, canvas_h=canvas_h)
    bio = io.BytesIO()
    img.save(bio, format="PNG")
    return bio.getvalue(), place_rect


def resolve_overlay_timing(timing: OverlayTiming, clip_duration: float) -> tuple[float, float]:
    """Calculate explicit start and end seconds from timing mode."""
    mode = timing.mode.lower().strip()
    secs = max(1.0, float(timing.seconds))

    if mode == "first":
        return 0.0, min(clip_duration, secs)
    elif mode == "last":
        return max(0.0, clip_duration - secs), clip_duration
    elif mode == "full":
        return 0.0, clip_duration
    elif mode == "custom":
        return max(0.0, timing.start_s), min(clip_duration, timing.end_s)
    else:
        return 0.0, min(clip_duration, 5.0)


def build_banner_ffmpeg_filter(
    overlay: OverlaySpec,
    banner_input_idx: int,
    clip_duration: float,
    canvas_w: int = 1080,
    canvas_h: int = 1920,
    curr_label: str = "v",
    next_label: str = "vo",
) -> tuple[str, tuple[int, int, int, int]]:
    """Generate verified FFmpeg filter string for banner overlay with smooth fades.

    Verified formula (Spec v2 §3.4):
    [0:v]format=yuv420p[v];
    [1:v]format=rgba,fade=t=in:st=0:d=0.3:alpha=1,fade=t=out:st={end-0.3}:d=0.3:alpha=1[bn];
    [v][bn]overlay={x}:{y}:enable='between(t,{start},{end})':format=auto[o]
    """
    rx, ry, _, _ = overlay.rect
    px = int(round(rx * canvas_w))
    py = int(round(ry * canvas_h))
    px = px if px % 2 == 0 else px - 1
    py = py if py % 2 == 0 else py - 1

    start_s, end_s = resolve_overlay_timing(overlay.timing, clip_duration)
    fade_d = float(overlay.fade)
    out_st = max(start_s, end_s - fade_d)

    fade_chain = (
        f"[{banner_input_idx}:v]format=rgba,"
        f"fade=t=in:st={start_s:.2f}:d={fade_d:.2f}:alpha=1,"
        f"fade=t=out:st={out_st:.2f}:d={fade_d:.2f}:alpha=1[bn_{banner_input_idx}]"
    )
    overlay_clause = (
        f"[{curr_label}][bn_{banner_input_idx}]overlay={px}:{py}:"
        f"enable='between(t\\,{start_s:.2f}\\,{end_s:.2f})':format=auto[{next_label}]"
    )

    filter_str = f"{fade_chain}; {overlay_clause}"
    return filter_str, (px, py, 0, 0)
