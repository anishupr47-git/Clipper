"""Hook banner pill overlay renderer and compositor.

Governed by PLAN.md §6.12, RENDER_PIPELINE.md §5, and DSA_REFERENCE.md.
"""

import os
import sys
import textwrap
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from autoclipper.safety import strip_emojis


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


def _resolve_font(size: int, font_path: Path | None = None) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """Resolve Montserrat ExtraBold or system bold sans-serif font across platforms."""
    candidates = []
    if font_path:
        candidates.append(font_path)

    # Bundled asset fonts first
    candidates.extend([
        Path("assets/fonts/Montserrat-ExtraBold.ttf"),
        Path("assets/fonts/Montserrat-Bold.ttf"),
    ])

    # Cross-platform system font fallbacks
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
    else:  # Linux / POSIX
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


def render_banner_pill(
    text: str,
    frame_w: int = 1080,
    top_y: int | None = None,
    font_path: Path | None = None,
    max_lines: int = 2,
    max_w: int | None = None,
    aspect_ratio: str = "9:16",
) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """Render an RGBA pill banner with auto-shrinking text in the top safe zone.

    Adapts coordinates and width to the chosen aspect ratio.
    Returns (pill_rgba, (x, y, w, h)).
    """
    clean_text = strip_emojis(text).strip().upper()
    if not clean_text:
        clean_text = "WATCH THIS"

    # Adapt geometry to aspect ratio if not explicitly specified
    if aspect_ratio == "16:9":
        effective_w = frame_w if frame_w != 1080 else 1920
        effective_top = top_y if top_y is not None else 60
        effective_max_w = max_w if max_w is not None else 1400
    elif aspect_ratio == "1:1":
        effective_w = frame_w
        effective_top = top_y if top_y is not None else 80
        effective_max_w = max_w if max_w is not None else 900
    elif aspect_ratio == "4:5":
        effective_w = frame_w
        effective_top = top_y if top_y is not None else 120
        effective_max_w = max_w if max_w is not None else 900
    else:
        effective_w = frame_w
        effective_top = top_y if top_y is not None else 240
        effective_max_w = max_w if max_w is not None else 940

    padding_x = 40
    padding_y = 24
    content_max_w = effective_max_w - (2 * padding_x)

    # Auto-shrink font until text fits into <= max_lines lines within content_max_w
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
            widths = []
            for line_item in lines:
                bbox = draw.textbbox((0, 0), line_item, font=font)
                widths.append(bbox[2] - bbox[0])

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

    bg_color = (20, 20, 20, 225)
    radius = min(pill_h // 2, 28)
    pdraw.rounded_rectangle(
        [(0, 0), (pill_w - 1, pill_h - 1)],
        radius=radius,
        fill=bg_color,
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
    """Alpha-blend banner RGBA into frame_bgr only within the specified bounding box ROI.

    Zero allocations outside ROI; respects platform safe zone coordinates.
    """
    if alpha <= 0.0:
        return frame_bgr

    h, w, _ = banner_rgba.shape
    fh, fw, _ = frame_bgr.shape

    # Clamp ROI bounds to frame dimensions
    x1 = max(0, x)
    y1 = max(0, y)
    x2 = min(fw, x + w)
    y2 = min(fh, y + h)

    if x1 >= x2 or y1 >= y2:
        return frame_bgr

    bx1 = x1 - x
    by1 = y1 - y
    bx2 = bx1 + (x2 - x1)
    by2 = by1 + (y2 - y1)

    banner_roi = banner_rgba[by1:by2, bx1:bx2]
    frame_roi = frame_bgr[y1:y2, x1:x2]

    # Convert banner RGBA to BGR float
    banner_bgr = banner_roi[:, :, [2, 1, 0]].astype(np.float32)
    # Effective alpha channel [0.0, 1.0]
    effective_alpha = (banner_roi[:, :, 3].astype(np.float32) / 255.0) * float(alpha)
    effective_alpha = effective_alpha[:, :, np.newaxis]

    # In-place blend into frame_bgr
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
    """Render a lower-third CTA pill or branded badge overlay in the bottom safe zone.

    Supports custom Call to Action text, uploaded brand logo images, or a composite of both.
    Adapts coordinates to aspect ratio.
    Returns (rgba_image, (x, y, w, h)).
    """
    clean_text = strip_emojis(text).strip().upper() if text else ""
    logo_img: Image.Image | None = None

    if aspect_ratio == "16:9":
        effective_w = frame_w if frame_w != 1080 else 1920
        effective_bottom = bottom_y if bottom_y is not None else 860
        effective_max_w = max_w if max_w is not None else 1400
    elif aspect_ratio == "1:1":
        effective_w = frame_w
        effective_bottom = bottom_y if bottom_y is not None else 880
        effective_max_w = max_w if max_w is not None else 900
    elif aspect_ratio == "4:5":
        effective_w = frame_w
        effective_bottom = bottom_y if bottom_y is not None else 1100
        effective_max_w = max_w if max_w is not None else 900
    else:
        effective_w = frame_w
        effective_bottom = bottom_y if bottom_y is not None else 1580
        effective_max_w = max_w if max_w is not None else 940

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

    # If only logo without text
    if logo_img and not clean_text:
        lw, lh = logo_img.size
        pill_w = lw + 30
        pill_h = lh + 20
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

    padding_x = 36
    padding_y = 20
    content_w = text_w + (logo_img.width + 20 if logo_img else 0)
    pill_w = min(effective_max_w, content_w + (2 * padding_x))
    pill_h = max(68, text_h + (2 * padding_y), (logo_img.height + 20 if logo_img else 0))

    pill_img = Image.new("RGBA", (pill_w, pill_h), (0, 0, 0, 0))
    pdraw = ImageDraw.Draw(pill_img)

    # Netflix dark aesthetic with red left accent or border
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

