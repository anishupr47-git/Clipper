"""Static Filtergraph Builder for AutoClipper (Catalog v3 §3).

Provides deterministic FFmpeg filtergraph strings for static framing modes:
- FULL_FIT: 100% of the stream frame visible, uncropped and uncovered (pan_y=0.45),
  centered over ambient quarter-resolution blurred backdrop (-6% brightness).
- FILL: Source covers the canvas with user pan/zoom controls.

Governed by AutoClipper Framing, Fidelity and Problem Catalog (v3) §3 & §10 (Step 3).
"""

from __future__ import annotations

import logging
from typing import Any

from autoclipper.geometry import cover_zoom, fg_rect, scene_panel_rect

logger = logging.getLogger(__name__)


def build_full_fit_filtergraph(
    sw: int,
    sh: int,
    cw: int = 1080,
    ch: int = 1920,
    zoom: float = 1.0,
    pan_x: float = 0.5,
    pan_y: float = 0.45,
    blur_radius: int = 8,
    blur_power: int = 2,
    brightness_adj: float = -0.06,
) -> str:
    """Generate the verified FFmpeg FULL_FIT filtergraph.

    Structure:
    [0:v]split=2[bgsrc][fgsrc];
    [bgsrc]scale={cw/4}:{ch/4}:force_original_aspect_ratio=increase,crop={cw/4}:{ch/4},
           boxblur={blur_radius}:{blur_power},scale={cw}:{ch}:flags=bilinear,eq=brightness={brightness_adj}[bg];
    [fgsrc]scale={w}:{h}:flags=lanczos[fg];
    [bg][fg]overlay={x}:{y}:format=auto,format=yuv420p[out]

    Overlay accepts negative x/y when zoomed, so zoom and pan require no extra crop.
    Quarter-resolution blurring is ~2x faster than full resolution.
    """
    if sw <= 0 or sh <= 0 or cw <= 0 or ch <= 0:
        raise ValueError(f"Invalid dimensions: sw={sw}, sh={sh}, cw={cw}, ch={ch}")

    # Calculate foreground position and dimensions via single-source-of-truth geometry
    x, y, w, h = fg_rect(sw, sh, cw, ch, zoom=zoom, pan_x=pan_x, pan_y=pan_y)

    # Quarter-resolution background scale dimensions (ensured even integers)
    bg_w = round(cw / 4 / 2) * 2
    bg_h = round(ch / 4 / 2) * 2

    # Format numeric values safely
    b_adj = round(float(brightness_adj), 4)

    filtergraph = (
        f"[0:v]split=2[bgsrc][fgsrc];"
        f"[bgsrc]scale={bg_w}:{bg_h}:force_original_aspect_ratio=increase,"
        f"crop={bg_w}:{bg_h},"
        f"boxblur={blur_radius}:{blur_power},"
        f"scale={cw}:{ch}:flags=bilinear,"
        f"eq=brightness={b_adj}[bg];"
        f"[fgsrc]scale={w}:{h}:flags=lanczos[fg];"
        f"[bg][fg]overlay={x}:{y}:format=auto,format=yuv420p[out]"
    )
    return filtergraph


def build_fill_filtergraph(
    sw: int,
    sh: int,
    cw: int = 1080,
    ch: int = 1920,
    zoom: float | None = None,
    pan_x: float = 0.5,
    pan_y: float = 0.5,
) -> str:
    """Generate FFmpeg FILL filtergraph where source covers the full canvas.

    If zoom is not provided, defaults to cover_zoom(sw, sh, cw, ch).
    If source already matches canvas aspect ratio, passes through with format=yuv420p.
    """
    if sw <= 0 or sh <= 0 or cw <= 0 or ch <= 0:
        raise ValueError(f"Invalid dimensions: sw={sw}, sh={sh}, cw={cw}, ch={ch}")

    req_cover = cover_zoom(sw, sh, cw, ch)
    eff_zoom = req_cover if zoom is None else max(req_cover, zoom)

    x, y, w, h = fg_rect(sw, sh, cw, ch, zoom=eff_zoom, pan_x=pan_x, pan_y=pan_y)

    # In cover mode, w >= cw and h >= ch. x <= 0 and y <= 0.
    crop_x = min(max(0, w - cw), max(0, -x))
    crop_y = min(max(0, h - ch), max(0, -y))

    # Ensure even offsets for yuv420p
    crop_x = (crop_x // 2) * 2
    crop_y = (crop_y // 2) * 2

    filtergraph = f"[0:v]scale={w}:{h}:flags=lanczos,crop={cw}:{ch}:{crop_x}:{crop_y},format=yuv420p[out]"
    return filtergraph


def build_static_filtergraph(
    mode: str,
    sw: int,
    sh: int,
    cw: int = 1080,
    ch: int = 1920,
    zoom: float = 1.0,
    pan_x: float = 0.5,
    pan_y: float = 0.45,
) -> str:
    """Unified dispatcher for static framing modes (FULL_FIT, FILL)."""
    clean_mode = mode.upper().strip()
    if clean_mode == "FULL_FIT":
        return build_full_fit_filtergraph(sw, sh, cw=cw, ch=ch, zoom=zoom, pan_x=pan_x, pan_y=pan_y)
    elif clean_mode == "FILL":
        return build_fill_filtergraph(sw, sh, cw=cw, ch=ch, zoom=zoom, pan_x=pan_x, pan_y=pan_y)
    else:
        # Default fallback is FULL_FIT to prevent accidental center-cropping
        logger.warning("Unrecognized static framing mode '%s', defaulting to FULL_FIT", mode)
        return build_full_fit_filtergraph(sw, sh, cw=cw, ch=ch, zoom=zoom, pan_x=pan_x, pan_y=pan_y)


def get_framing_metadata(
    mode: str,
    sw: int,
    sh: int,
    cw: int = 1080,
    ch: int = 1920,
    zoom: float = 1.0,
    pan_x: float = 0.5,
    pan_y: float = 0.45,
) -> dict[str, Any]:
    """Return structured framing metadata dictionary for provenance, UI, and verification."""
    clean_mode = mode.upper().strip()
    eff_zoom = cover_zoom(sw, sh, cw, ch) if clean_mode == "FILL" and zoom == 1.0 else zoom
    x, y, w, h = fg_rect(sw, sh, cw, ch, zoom=eff_zoom, pan_x=pan_x, pan_y=pan_y)
    scene_x, scene_y, scene_w, scene_h = scene_panel_rect(cw, ch, layout=clean_mode, pan_y=pan_y)

    return {
        "mode": clean_mode,
        "canvas": [cw, ch],
        "source": [sw, sh],
        "zoom": round(eff_zoom, 3),
        "pan_x": round(pan_x, 3),
        "pan_y": round(pan_y, 3),
        "fg_rect": [x, y, w, h],
        "scene_panel": [scene_x, scene_y, scene_w, scene_h],
        "backdrop": "quarter_res_blur" if clean_mode == "FULL_FIT" else "none",
    }
