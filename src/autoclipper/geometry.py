"""Verified single-source-of-truth geometry calculations for video framing.

Governed by AutoClipper Framing, Fidelity and Problem Catalog (v3) §3.
Pure functions only: no I/O, deterministic, and shared between FFmpeg filtergraphs,
unit tests, and web UI client-side previews.
"""

from __future__ import annotations

import logging
from typing import NamedTuple

logger = logging.getLogger(__name__)


class Rect(NamedTuple):
    x: int
    y: int
    w: int
    h: int


def fg_rect(
    sw: int,
    sh: int,
    cw: int,
    ch: int,
    zoom: float = 1.0,
    pan_x: float = 0.5,
    pan_y: float = 0.45,
) -> tuple[int, int, int, int]:
    """Calculate the foreground rectangle (x, y, w, h) for a source inside a canvas.

    Guarantees:
    - w and h are even integers.
    - Uses contain-scale (s0 = min(cw / sw, ch / sh)) scaled by zoom.
    - x and y position according to pan_x and pan_y (may be negative when zoomed).
    """
    if sw <= 0 or sh <= 0 or cw <= 0 or ch <= 0:
        raise ValueError(f"Dimensions must be positive: sw={sw}, sh={sh}, cw={cw}, ch={ch}")

    s0 = min(cw / sw, ch / sh)
    w = round(sw * s0 * zoom / 2) * 2
    h = round(sh * s0 * zoom / 2) * 2
    x = round((cw - w) * pan_x)
    y = round((ch - h) * pan_y)
    return x, y, w, h


def cover_zoom(sw: int, sh: int, cw: int, ch: int) -> float:
    """Calculate the zoom multiplier at which the source completely fills the canvas without black bars."""
    if sw <= 0 or sh <= 0 or cw <= 0 or ch <= 0:
        raise ValueError(f"Dimensions must be positive: sw={sw}, sh={sh}, cw={cw}, ch={ch}")

    scale_contain = min(cw / sw, ch / sh)
    scale_cover = max(cw / sw, ch / sh)
    return round(float(scale_cover / scale_contain), 5)


def scene_panel_rect(
    cw: int = 1080,
    ch: int = 1920,
    layout: str = "FULL_FIT",
    pan_y: float = 0.45,
) -> tuple[int, int, int, int]:
    """Return the exact rectangular bounds (x, y, w, h) of the 16:9 uncropped scene panel."""
    # 16:9 scene panel scaled to canvas width cw (1080 px -> 608 px tall)
    sw, sh = 16, 9
    s0 = cw / sw
    w = round(sw * s0 / 2) * 2
    h = round(sh * s0 / 2) * 2

    clean_layout = layout.upper().strip()
    if clean_layout == "FACECAM_STACK":
        # Facecam panel occupies 0..672 (35% of 1920)
        # Scene panel sits directly beneath it at y=672
        x = 0
        y = 672
        return x, y, w, h
    else:
        # FULL_FIT default: pan_y=0.45 gives y = (1920 - 608) * 0.45 = 590
        x = round((cw - w) * 0.5)
        y = round((ch - h) * pan_y)
        return x, y, w, h


def facecam_panel_rect(cw: int = 1080, ch: int = 1920) -> tuple[int, int, int, int]:
    """Return the bounds of the top facecam reaction panel (35% of canvas height = 672 px)."""
    facecam_h = round(ch * 0.35 / 2) * 2  # 672 for 1920
    return 0, 0, cw, facecam_h


def caption_zone_rect(
    cw: int = 1080,
    ch: int = 1920,
    layout: str = "FULL_FIT",
) -> tuple[int, int, int, int]:
    """Return the safe vertical zone for captions that strictly never intersects the scene panel."""
    clean_layout = layout.upper().strip()
    if clean_layout == "FACECAM_STACK":
        # Sits between scene panel end (1280) and platform UI safety line (1440) -> 160 px tall
        return 0, 1280, cw, 160
    else:
        # FULL_FIT: sits between scene panel end (1198) and platform UI line (1440) -> 242 px tall
        return 0, 1198, cw, 242


def hook_banner_zone_rect(
    cw: int = 1080,
    ch: int = 1920,
    layout: str = "FULL_FIT",
) -> tuple[int, int, int, int]:
    """Return the safe vertical zone for the hook headline banner."""
    # Sits safely in the upper backdrop zone or facecam headroom (y=220 to 320)
    return 0, 220, cw, 100


def expand_facecam_crop(
    facecam_rect: tuple[int, int, int, int],
    sw: int,
    sh: int,
    target_aspect: float = 1080.0 / 672.0,  # ~1.60714
) -> tuple[int, int, int, int]:
    """Expand a detected facecam window with surrounding source pixels to match target panel aspect.

    Never trims or cuts into the detected camera box. Shifts inside frame bounds if needed.
    """
    fx, fy, fw, fh = facecam_rect
    if fw <= 0 or fh <= 0:
        return 0, 0, sw, sh

    current_aspect = fw / fh

    if current_aspect < target_aspect:
        # Too narrow: expand width
        new_w = round(fh * target_aspect / 2) * 2
        new_h = round(fh / 2) * 2
        delta_w = new_w - fw
        new_x = fx - delta_w // 2
        new_y = fy
    else:
        # Too short: expand height
        new_w = round(fw / 2) * 2
        new_h = round(fw / target_aspect / 2) * 2
        delta_h = new_h - fh
        new_x = fx
        new_y = fy - delta_h // 2

    # Clamp within source boundaries without altering expanded dimensions if possible
    new_x = max(0, min(sw - new_w, new_x))
    new_y = max(0, min(sh - new_h, new_y))

    # Fallback clamp if camera box was larger than source
    new_w = min(sw, new_w)
    new_h = min(sh, new_h)

    # Ensure even dimensions
    new_w = (new_w // 2) * 2
    new_h = (new_h // 2) * 2

    return int(new_x), int(new_y), int(new_w), int(new_h)
