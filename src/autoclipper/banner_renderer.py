"""Unified Banner & CTA Overlay Renderer for AutoClipper (Phase 6 Consolidation).

Combines:
- Hook banner pill rendering & in-frame RGBA alpha blending
- Lower-third CTA pill / brand logo overlay rendering
- WYSIWYG 2x supersampled banner overlay rendering & FFmpeg filter generation
"""

from __future__ import annotations

import io
import logging
import os
import re
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from autoclipper.safety import strip_emojis

logger = logging.getLogger(__name__)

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
    rect: list[float] = field(default_factory=lambda: [0.12, 0.115, 0.76, 0.075])
    font: OverlayFont = field(default_factory=OverlayFont)
    style: str = "viral_pill"
    timing: OverlayTiming = field(default_factory=OverlayTiming)
    fade: float = 0.3


def get_banner_alpha(
    t: float,
    hook_seconds: float = 4.0,
    ramp_in_s: float = 0.15,
    fade_out_s: float = 0.30,
) -> float:
    """Calculate banner opacity multiplier at timestamp t along the hook timeline."""
    if t < 0.0 or t >= hook_seconds:
        return 0.0
    if t < ramp_in_s:
        return float(t / ramp_in_s)
    fade_start = hook_seconds - fade_out_s
    if t <= fade_start:
        return 1.0
    return float(max(0.0, (hook_seconds - t) / fade_out_s))


def is_devanagari_text(text: str) -> bool:
    """Detect if string contains Devanagari Unicode characters."""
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


def _resolve_font(size: int, font_path: Path | None = None) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """Resolve Montserrat ExtraBold or system bold sans-serif font across platforms."""
    candidates: list[Path] = []
    if font_path:
        candidates.append(font_path)

    candidates.extend([
        Path("assets/fonts/Montserrat-ExtraBold.ttf"),
        Path("assets/fonts/Montserrat-Bold.ttf"),
    ])

    if sys.platform == "win32":
        windir = os.environ.get("WINDIR", "C:/Windows")
        candidates.extend([
            Path(f"{windir}/Fonts/arialbd.ttf"),
            Path(f"{windir}/Fonts/arial.ttf"),
            Path(f"{windir}/Fonts/seguiui.ttf"),
        ])
    elif sys.platform == "darwin":
        candidates.extend([
            Path("/System/Library/Fonts/SFNS.ttf"),
            Path("/System/Library/Fonts/Helvetica.ttc"),
            Path("/Library/Fonts/Arial Bold.ttf"),
            Path("/Library/Fonts/Arial.ttf"),
        ])
    else:
        candidates.extend([
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            Path("/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"),
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
            Path("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"),
            Path("/usr/local/share/fonts/DejaVuSans-Bold.ttf"),
        ])

    for c in candidates:
        if c.is_file():
            try:
                return ImageFont.truetype(str(c), size=size)
            except (OSError, ValueError):
                continue

    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _aspect_geometry(
    aspect_ratio: str,
    frame_w: int,
    pos_y: int | None,
    max_w: int | None,
    *,
    is_bottom: bool = False,
) -> tuple[int, int, int]:
    """Compute (effective_w, effective_y, effective_max_w) for pill/CTA overlays."""
    if aspect_ratio == "16:9":
        eff_w = frame_w if frame_w != 1080 else 1920
        default_y = 860 if is_bottom else 60
        eff_max_w = max_w if max_w is not None else 1400
    elif aspect_ratio == "1:1":
        eff_w = frame_w
        default_y = 880 if is_bottom else 80
        eff_max_w = max_w if max_w is not None else 900
    elif aspect_ratio == "4:5":
        eff_w = frame_w
        default_y = 1100 if is_bottom else 120
        eff_max_w = max_w if max_w is not None else 900
    else:
        eff_w = frame_w
        default_y = 1580 if is_bottom else 240
        eff_max_w = max_w if max_w is not None else 940
    return eff_w, (pos_y if pos_y is not None else default_y), eff_max_w


def render_banner_pill(
    text: str,
    frame_w: int = 1080,
    top_y: int | None = None,
    font_path: Path | None = None,
    max_lines: int = 2,
    max_w: int | None = None,
    aspect_ratio: str = "9:16",
) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """Render an RGBA pill banner with auto-shrinking text in the top safe zone."""
    clean_text = strip_emojis(text).strip().upper()
    if not clean_text:
        clean_text = "WATCH THIS"

    effective_w, effective_top, effective_max_w = _aspect_geometry(
        aspect_ratio, frame_w, top_y, max_w, is_bottom=False
    )

    padding_x = 40
    padding_y = 24
    content_max_w = effective_max_w - (2 * padding_x)

    font_size = 54
    min_font_size = 24
    best_lines: list[str] = [clean_text]
    best_font = None

    while font_size >= min_font_size:
        font = _resolve_font(font_size, font_path)
        chars_per_line = max(10, int(content_max_w / (font_size * 0.58)))
        lines = textwrap.wrap(clean_text, width=chars_per_line)

        if len(lines) <= max_lines:
            dummy_img = Image.new("RGBA", (1, 1))
            draw = ImageDraw.Draw(dummy_img)
            widths = [draw.textbbox((0, 0), line_item, font=font)[2] - draw.textbbox((0, 0), line_item, font=font)[0] for line_item in lines]
            if max(widths) <= content_max_w:
                best_lines = lines
                best_font = font
                break

        font_size -= 4

    if best_font is None:
        best_font = _resolve_font(min_font_size, font_path)
        best_lines = textwrap.wrap(clean_text, width=max(12, int(content_max_w / (min_font_size * 0.6))))[:max_lines]

    dummy_img = Image.new("RGBA", (1, 1))
    draw = ImageDraw.Draw(dummy_img)
    line_bboxes = [draw.textbbox((0, 0), line_item, font=best_font) for line_item in best_lines]
    line_widths = [b[2] - b[0] for b in line_bboxes]
    line_heights = [b[3] - b[1] for b in line_bboxes]

    max_line_w = max(line_widths) if line_widths else 200
    line_spacing = 8
    total_text_h = sum(line_heights) + line_spacing * (len(best_lines) - 1)

    pill_w = min(effective_max_w, max_line_w + (2 * padding_x))
    pill_h = total_text_h + (2 * padding_y)

    pill_img = Image.new("RGBA", (pill_w, pill_h), (0, 0, 0, 0))
    pdraw = ImageDraw.Draw(pill_img)
    pdraw.rounded_rectangle(
        [(0, 0), (pill_w - 1, pill_h - 1)],
        radius=min(pill_h // 2, 28),
        fill=(20, 20, 20, 225),
    )

    cur_y = padding_y
    for l_idx, line_item in enumerate(best_lines):
        lw = line_widths[l_idx]
        lh = line_heights[l_idx]
        lx = (pill_w - lw) // 2
        pdraw.text((lx, cur_y), line_item, font=best_font, fill=(255, 255, 255, 255))
        cur_y += lh + line_spacing

    pill_rgba = np.array(pill_img, dtype=np.uint8)
    safe_y = max(20, effective_top)
    x = max(0, (effective_w - pill_w) // 2)
    return pill_rgba, (x, safe_y, pill_w, pill_h)


def overlay_banner(
    frame_bgr: np.ndarray,
    banner_rgba: np.ndarray,
    x: int,
    y: int,
    alpha: float = 1.0,
) -> np.ndarray:
    """Alpha-blend banner RGBA into frame_bgr within the specified bounding box ROI."""
    if alpha <= 0.0:
        return frame_bgr

    h, w, _ = banner_rgba.shape
    fh, fw, _ = frame_bgr.shape

    x1, y1 = max(0, x), max(0, y)
    x2, y2 = min(fw, x + w), min(fh, y + h)
    if x1 >= x2 or y1 >= y2:
        return frame_bgr

    bx1, by1 = x1 - x, y1 - y
    bx2, by2 = bx1 + (x2 - x1), by1 + (y2 - y1)

    banner_roi = banner_rgba[by1:by2, bx1:bx2]
    frame_roi = frame_bgr[y1:y2, x1:x2]

    banner_bgr = banner_roi[:, :, [2, 1, 0]].astype(np.float32)
    effective_alpha = ((banner_roi[:, :, 3].astype(np.float32) / 255.0) * float(alpha))[:, :, np.newaxis]

    blended = frame_roi.astype(np.float32) * (1.0 - effective_alpha) + banner_bgr * effective_alpha
    frame_bgr[y1:y2, x1:x2] = np.clip(blended, 0, 255).astype(np.uint8)
    return frame_bgr


def render_cta_overlay(
    text: str = "",
    image_path: Path | str | None = None,
    frame_w: int = 1080,
    bottom_y: int | None = None,
    font_path: Path | None = None,
    max_w: int | None = None,
    aspect_ratio: str = "9:16",
) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """Render a lower-third CTA pill or branded badge overlay in the bottom safe zone."""
    clean_text = strip_emojis(text).strip().upper() if text else ""
    logo_img: Image.Image | None = None

    effective_w, effective_bottom, effective_max_w = _aspect_geometry(
        aspect_ratio, frame_w, bottom_y, max_w, is_bottom=True
    )

    if image_path:
        p = Path(image_path).resolve()
        if p.is_file():
            try:
                raw_logo = Image.open(p).convert("RGBA")
                target_h = 60
                aspect = raw_logo.width / max(1, raw_logo.height)
                target_w = max(10, min(240, int(target_h * aspect)))
                logo_img = raw_logo.resize((target_w, target_h), Image.Resampling.LANCZOS)
            except (OSError, ValueError):
                logo_img = None

    if not clean_text and not logo_img:
        clean_text = "FOLLOW FOR MORE"

    if logo_img and not clean_text:
        lw, lh = logo_img.size
        pill_w, pill_h = lw + 30, lh + 20
        pill_img = Image.new("RGBA", (pill_w, pill_h), (0, 0, 0, 0))
        pdraw = ImageDraw.Draw(pill_img)
        pdraw.rounded_rectangle([(0, 0), (pill_w - 1, pill_h - 1)], radius=16, fill=(15, 15, 15, 220))
        pill_img.paste(logo_img, (15, 10), mask=logo_img)
        pill_rgba = np.array(pill_img, dtype=np.uint8)
        x = max(0, (effective_w - pill_w) // 2)
        return pill_rgba, (x, effective_bottom, pill_w, pill_h)

    font_size = 42
    font = _resolve_font(font_size, font_path)
    dummy_img = Image.new("RGBA", (1, 1))
    draw = ImageDraw.Draw(dummy_img)
    bbox = draw.textbbox((0, 0), clean_text, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]

    avail_w = effective_max_w - (logo_img.width + 30 if logo_img else 0) - 80
    while text_w > avail_w and font_size > 22:
        font_size -= 4
        font = _resolve_font(font_size, font_path)
        bbox = draw.textbbox((0, 0), clean_text, font=font)
        text_w = bbox[2] - bbox[0]
        text_h = bbox[3] - bbox[1]

    padding_x, padding_y = 36, 20
    content_w = text_w + (logo_img.width + 20 if logo_img else 0)
    pill_w = min(effective_max_w, content_w + (2 * padding_x))
    pill_h = max(68, text_h + (2 * padding_y), (logo_img.height + 20 if logo_img else 0))

    pill_img = Image.new("RGBA", (pill_w, pill_h), (0, 0, 0, 0))
    pdraw = ImageDraw.Draw(pill_img)
    pdraw.rounded_rectangle(
        [(0, 0), (pill_w - 1, pill_h - 1)],
        radius=min(pill_h // 2, 24),
        fill=(12, 12, 12, 230),
        outline=(229, 9, 20, 200),
        width=2,
    )

    cur_x = padding_x
    if logo_img:
        logo_y = (pill_h - logo_img.height) // 2
        pill_img.paste(logo_img, (cur_x, logo_y), mask=logo_img)
        cur_x += logo_img.width + 20

    text_y = (pill_h - text_h) // 2 - 2
    pdraw.text((cur_x, text_y), clean_text, font=font, fill=(255, 255, 255, 255))

    pill_rgba = np.array(pill_img, dtype=np.uint8)
    x = max(0, (effective_w - pill_w) // 2)
    return pill_rgba, (x, effective_bottom, pill_w, pill_h)


def render_banner_overlay_image(
    overlay: OverlaySpec,
    canvas_w: int = 1080,
    canvas_h: int = 1920,
) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """Render high-DPI 2x supersampled banner overlay."""
    rx, ry, rw, rh = overlay.rect
    px = int(round(rx * canvas_w))
    py = int(round(ry * canvas_h))
    pw = max(60, int(round(rw * canvas_w)))
    ph = max(40, int(round(rh * canvas_h)))

    pw = pw if pw % 2 == 0 else pw + 1
    ph = ph if ph % 2 == 0 else ph + 1
    px = px if px % 2 == 0 else px - 1
    py = py if py % 2 == 0 else py - 1

    clean_text = re.sub(r"[\U00010000-\U0010ffff]", "", overlay.text.strip()[:120])
    if not clean_text:
        clean_text = "HOOK TEXT"

    style = BANNER_STYLES.get(overlay.style, BANNER_STYLES["viral_pill"])
    font_path = resolve_font_path(overlay.font.family, is_devanagari=is_devanagari_text(clean_text))

    scale = 2
    sw, sh = pw * scale, ph * scale
    img = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    f_size = max(24, min(72, overlay.font.size_px)) * scale
    try:
        font = ImageFont.truetype(str(font_path), size=f_size) if font_path else ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()

    radius = style["corner_radius"] * scale
    border_w = style["border_width"] * scale
    draw.rounded_rectangle(
        [(border_w // 2, border_w // 2), (sw - border_w // 2, sh - border_w // 2)],
        radius=radius,
        fill=style["bg_color"],
        outline=style["border_color"],
        width=border_w,
    )

    bbox = draw.textbbox((0, 0), clean_text, font=font)
    t_w, t_h = bbox[2] - bbox[0], bbox[3] - bbox[1]

    if t_w > (sw - 40 * scale) and f_size > (20 * scale):
        reduced_size = max(18 * scale, int(f_size * (sw - 40 * scale) / max(1, t_w)))
        try:
            font = ImageFont.truetype(str(font_path), size=reduced_size) if font_path else ImageFont.load_default()
            bbox = draw.textbbox((0, 0), clean_text, font=font)
            t_w, t_h = bbox[2] - bbox[0], bbox[3] - bbox[1]
        except Exception as exc:
            logger.debug("Font shrink fallback: %s", exc)

    tx = (sw - t_w) // 2
    ty = (sh - t_h) // 2 - bbox[1]
    draw.text((tx, ty), clean_text, fill=style["text_color"], font=font)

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


def render_banner_overlay(
    overlay: OverlaySpec | str,
    *,
    canvas_w: int = 1080,
    canvas_h: int = 1920,
    aspect_ratio: str = "9:16",
    as_png: bool = False,
) -> tuple[Any, tuple[int, int, int, int]]:
    """Unified banner overlay entrypoint supporting both OverlaySpec and plain text."""
    if isinstance(overlay, str):
        return render_banner_pill(overlay, frame_w=canvas_w, aspect_ratio=aspect_ratio)
    if as_png:
        return render_banner_overlay_png(overlay, canvas_w=canvas_w, canvas_h=canvas_h)
    return render_banner_overlay_image(overlay, canvas_w=canvas_w, canvas_h=canvas_h)


def resolve_overlay_timing(timing: OverlayTiming, clip_duration: float) -> tuple[float, float]:
    """Calculate explicit start and end seconds from timing mode."""
    mode = timing.mode.lower().strip()
    secs = max(1.0, float(timing.seconds))

    if mode == "first":
        return 0.0, min(clip_duration, secs)
    if mode == "last":
        return max(0.0, clip_duration - secs), clip_duration
    if mode == "full":
        return 0.0, clip_duration
    if mode == "custom":
        return max(0.0, timing.start_s), min(clip_duration, timing.end_s)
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
    """Generate FFmpeg filter string for banner overlay with smooth fades."""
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
    return f"{fade_chain}; {overlay_clause}", (px, py, 0, 0)
