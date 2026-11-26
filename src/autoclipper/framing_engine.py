"""Unified Framing Engine for AutoClipper (Phase 6 Consolidation).

Consolidates:
- Static filtergraph builders (FULL_FIT, FILL)
- Streamer dual-cam & PiP layouts (DUAL_STACK, FULL_FIT, PIP, CENTER_TRACK)
- Unified panel model (contain, expand, cover with uniform-scale & even-dim invariants)
- Face detection, scene-cut detection, hysteresis mode smoothing, and zero-phase path smoothing
- PV1 biometric consent enforcement (fail-closed against SQLite user_consents)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, List, Optional, Tuple

import cv2
import numpy as np

from autoclipper.config import Config
from autoclipper.geometry import cover_zoom, fg_rect, scene_panel_rect
from autoclipper.models import FramePlan

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums & Config Dataclasses
# ---------------------------------------------------------------------------


class StreamerLayout(str, Enum):
    DUAL_STACK = "dual_stack"
    FULL_FIT = "full_fit"
    PIP = "pip"
    CENTER_TRACK = "center_track"


@dataclass
class StreamerFramingConfig:
    layout: StreamerLayout = StreamerLayout.DUAL_STACK
    split_ratio: float = 0.35
    zoom: float = 1.0
    pan_x: float = 0.5
    pan_y: float = 0.5
    facecam_roi: tuple[float, float, float, float] | None = None
    gameplay_roi: tuple[float, float, float, float] | None = None


# ---------------------------------------------------------------------------
# PV1 Biometric Consent Guard
# ---------------------------------------------------------------------------


def require_biometric_consent(db_path: Path | str | None = None) -> None:
    """Enforce explicit user consent before biometric face tracking (PV1)."""
    from autoclipper import db as db_mod

    conn = db_mod.get_connection(db_path)
    try:
        if not db_mod.has_biometric_consent(conn, "biometric"):
            raise PermissionError("Biometric face tracking requires explicit user consent.")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Geometry & Panel Model
# ---------------------------------------------------------------------------


def even(v: float | int) -> int:
    """Round and clamp value to nearest even integer for YUV420p video compatibility."""
    return int(round(float(v) / 2.0)) * 2


def panel_rects(
    sw: int,
    sh: int,
    cw: int,
    ch: int,
    p: dict[str, Any],
) -> Tuple[Tuple[int, int, int, int], Tuple[int, int, int, int]]:
    """Convert normalized panel spec to pixel rectangles (crop_rect, place_rect)."""
    sx, sy = round(p["src"][0] * sw), round(p["src"][1] * sh)
    sww, shh = round(p["src"][2] * sw), round(p["src"][3] * sh)
    dx, dy = even(p["dst"][0] * cw), even(p["dst"][1] * ch)
    dw, dh = even(p["dst"][2] * cw), even(p["dst"][3] * ch)
    fit = p.get("fit", "contain")

    if sww <= 0 or shh <= 0 or dw <= 0 or dh <= 0:
        raise ValueError("empty rectangle")

    if fit == "contain":
        s = min(dw / sww, dh / shh)
        w, h = even(sww * s), even(shh * s)
        return (sx, sy, sww, shh), (dx + (dw - w) // 2, dy + (dh - h) // 2, w, h)

    aspect = dw / dh
    if fit == "expand":
        ww, hh = float(sww), float(shh)
        if ww / hh < aspect:
            ww = hh * aspect
        else:
            hh = ww / aspect
        ww, hh = min(ww, float(sw)), min(hh, float(sh))
        cx, cy = sx + sww / 2.0, sy + shh / 2.0
        x0 = min(max(cx - ww / 2.0, 0.0), sw - ww)
        y0 = min(max(cy - hh / 2.0, 0.0), sh - hh)
    elif fit == "cover":
        s = max(dw / sww, dh / shh)
        ww, hh = dw / s, dh / s
        fx, fy = p.get("focus", (0.5, 0.5))
        x0 = sx + (sww - ww) * fx
        y0 = sy + (shh - hh) * fy
    else:
        raise ValueError(f"unknown fit {fit!r}")

    return (even(x0), even(y0), even(ww), even(hh)), (dx, dy, dw, dh)


def build_graph(
    sw: int,
    sh: int,
    cw: int,
    ch: int,
    panels: list[dict[str, Any]],
    backdrop: str = "blur",
    solid_hex: str = "000000",
) -> Tuple[str, list[Tuple[Tuple[int, int, int, int], Tuple[int, int, int, int], float]]]:
    """Build unified FFmpeg filtergraph for backdrop and panel layouts."""
    n = len(panels)
    if n == 0:
        raise ValueError("At least one panel required")

    qw, qh = cw // 4, ch // 4
    if backdrop == "blur":
        head = f"[0:v]split={n + 1}[bgsrc]" + "".join(f"[p{i}]" for i in range(n))
        parts = [
            head,
            f"[bgsrc]scale={qw}:{qh}:force_original_aspect_ratio=increase,crop={qw}:{qh},"
            f"boxblur=8:2,scale={cw}:{ch}:flags=bilinear,eq=brightness=-0.06[bg]",
        ]
        first_overlay_opts = ""
    elif backdrop == "solid":
        head = f"[0:v]split={n}" + "".join(f"[p{i}]" for i in range(n)) if n > 1 else "[0:v]null[p0]"
        parts = [head, f"color=c=0x{solid_hex}:s={cw}x{ch}[bg]"]
        first_overlay_opts = ":shortest=1"
    else:
        raise ValueError("backdrop must be 'blur' or 'solid'")

    info: list[Tuple[Tuple[int, int, int, int], Tuple[int, int, int, int], float]] = []
    last = "bg"

    for i, p in enumerate(panels):
        (cx, cy, cwid, chei), (px, py, pw, ph) = panel_rects(sw, sh, cw, ch, p)

        if cx < 0 or cy < 0 or cx + cwid > sw or cy + chei > sh:
            raise ValueError(f"panel {i}: crop rect outside the source frame")

        scale_x = pw / cwid
        scale_y = ph / chei
        if abs((scale_x / scale_y) - 1.0) > 0.01:
            raise ValueError(f"panel {i}: non-uniform scale would distort the picture")

        info.append(((cx, cy, cwid, chei), (px, py, pw, ph), scale_x))
        out = "final" if i == n - 1 else f"t{i}"
        extra = first_overlay_opts if i == 0 else ""

        parts.append(f"[p{i}]crop={cwid}:{chei}:{cx}:{cy},scale={pw}:{ph}:flags=lanczos[f{i}]")
        if i == n - 1:
            parts.append(f"[{last}][f{i}]overlay={px}:{py}:format=auto{extra},format=yuv420p[{out}]")
        else:
            parts.append(f"[{last}][f{i}]overlay={px}:{py}:format=auto{extra}[{out}]")
        last = out

    return ";".join(parts), info


def manual_crop_panel(
    sw: int,
    sh: int,
    box: Tuple[float, float, float, float] | list[float],
    fill_canvas: bool,
    cw: int = 1080,
    ch: int = 1920,
    backdrop: str = "blur",
) -> dict[str, Any]:
    """Convert normalized crop box (x, y, w, h in 0..1) to a panel dict."""
    x, y, w, h = [min(max(float(v), 0.0), 1.0) for v in box]
    w, h = min(w, 1.0 - x), min(h, 1.0 - y)
    return {
        "src": (x, y, w, h),
        "dst": (0.0, 0.0, 1.0, 1.0),
        "fit": "cover" if fill_canvas else "contain",
    }


# ---------------------------------------------------------------------------
# Static & Streamer Filtergraph Builders
# ---------------------------------------------------------------------------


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
    """Generate deterministic FFmpeg FULL_FIT filtergraph."""
    if sw <= 0 or sh <= 0 or cw <= 0 or ch <= 0:
        raise ValueError(f"Invalid dimensions: sw={sw}, sh={sh}, cw={cw}, ch={ch}")

    x, y, w, h = fg_rect(sw, sh, cw, ch, zoom=zoom, pan_x=pan_x, pan_y=pan_y)
    bg_w = round(cw / 4 / 2) * 2
    bg_h = round(ch / 4 / 2) * 2
    b_adj = round(float(brightness_adj), 4)

    return (
        f"[0:v]split=2[bgsrc][fgsrc];"
        f"[bgsrc]scale={bg_w}:{bg_h}:force_original_aspect_ratio=increase,"
        f"crop={bg_w}:{bg_h},"
        f"boxblur={blur_radius}:{blur_power},"
        f"scale={cw}:{ch}:flags=bilinear,"
        f"eq=brightness={b_adj}[bg];"
        f"[fgsrc]scale={w}:{h}:flags=lanczos[fg];"
        f"[bg][fg]overlay={x}:{y}:format=auto,format=yuv420p[out]"
    )


def build_fill_filtergraph(
    sw: int,
    sh: int,
    cw: int = 1080,
    ch: int = 1920,
    zoom: float | None = None,
    pan_x: float = 0.5,
    pan_y: float = 0.5,
) -> str:
    """Generate FFmpeg FILL filtergraph where source covers the full canvas."""
    if sw <= 0 or sh <= 0 or cw <= 0 or ch <= 0:
        raise ValueError(f"Invalid dimensions: sw={sw}, sh={sh}, cw={cw}, ch={ch}")

    req_cover = cover_zoom(sw, sh, cw, ch)
    eff_zoom = req_cover if zoom is None else max(req_cover, zoom)
    x, y, w, h = fg_rect(sw, sh, cw, ch, zoom=eff_zoom, pan_x=pan_x, pan_y=pan_y)

    crop_x = ((min(max(0, w - cw), max(0, -x))) // 2) * 2
    crop_y = ((min(max(0, h - ch), max(0, -y))) // 2) * 2

    return f"[0:v]scale={w}:{h}:flags=lanczos,crop={cw}:{ch}:{crop_x}:{crop_y},format=yuv420p[out]"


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
    if clean_mode == "FILL":
        return build_fill_filtergraph(sw, sh, cw=cw, ch=ch, zoom=zoom, pan_x=pan_x, pan_y=pan_y)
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


def detect_streamer_facecam_roi(
    faces: list[dict[str, Any]] | None,
    video_w: int,
    video_h: int,
) -> tuple[float, float, float, float]:
    """Identify the streamer webcam box in a 16:9 canvas based on face locations."""
    if not faces:
        return (0.0, 0.0, 0.35, 0.45)

    best_roi = None
    min_dist_to_corner = float("inf")
    corners = [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0)]

    for f in faces:
        cx = f.get("cx", 0.5)
        cy = f.get("cy", 0.5)
        dist = min((cx - kx) ** 2 + (cy - ky) ** 2 for kx, ky in corners)
        if dist < min_dist_to_corner:
            min_dist_to_corner = dist
            w, h = 0.35, 0.45
            x = max(0.0, min(1.0 - w, cx - w / 2))
            y = max(0.0, min(1.0 - h, cy - h / 2))
            best_roi = (round(x, 3), round(y, 3), round(w, 3), round(h, 3))

    return best_roi or (0.0, 0.0, 0.35, 0.45)


def build_streamer_filtergraph(
    config: StreamerFramingConfig,
    in_w: int = 1920,
    in_h: int = 1080,
    out_w: int = 1080,
    out_h: int = 1920,
) -> str:
    """Generate the FFmpeg -filter_complex string for streamer layouts."""
    split_ratio = max(0.20, min(0.60, config.split_ratio))
    top_h = int(out_h * split_ratio)
    if top_h % 2 != 0:
        top_h -= 1
    bot_h = out_h - top_h

    if config.layout == StreamerLayout.DUAL_STACK:
        roi = config.facecam_roi or (0.0, 0.0, 0.35, 0.45)
        crop_x = int(roi[0] * in_w)
        crop_y = int(roi[1] * in_h)
        crop_w = max(64, int(roi[2] * in_w))
        crop_h = max(64, int(roi[3] * in_h))

        zoom = max(0.7, min(2.5, config.zoom))
        game_w = max(64, int(in_w / zoom))
        game_h = max(64, int(in_h / zoom))
        game_x = max(0, min(in_w - game_w, int(config.pan_x * in_w - game_w / 2)))
        game_y = max(0, min(in_h - game_h, int(config.pan_y * in_h - game_h / 2)))

        return (
            f"[0:v]split=2[cam_in][game_in];"
            f"[cam_in]crop={crop_w}:{crop_h}:{crop_x}:{crop_y},"
            f"scale={out_w}:{top_h}:force_original_aspect_ratio=increase,crop={out_w}:{top_h}[cam_out];"
            f"[game_in]crop={game_w}:{game_h}:{game_x}:{game_y},"
            f"scale={out_w}:{bot_h}:force_original_aspect_ratio=increase,crop={out_w}:{bot_h}[game_out];"
            f"[cam_out][game_out]vstack=inputs=2[v]"
        )

    if config.layout == StreamerLayout.FULL_FIT:
        return (
            f"[0:v]split=2[bg_in][fg_in];"
            f"[bg_in]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h},"
            f"boxblur=20:5[bg];"
            f"[fg_in]scale={out_w}:-2[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2[v]"
        )

    if config.layout == StreamerLayout.PIP:
        roi = config.facecam_roi or (0.0, 0.0, 0.35, 0.45)
        crop_x = int(roi[0] * in_w)
        crop_y = int(roi[1] * in_h)
        crop_w = max(64, int(roi[2] * in_w))
        crop_h = max(64, int(roi[3] * in_h))
        pip_w = int(out_w * 0.38)
        pip_h = int(pip_w * (crop_h / crop_w))

        return (
            f"[0:v]split=2[main_in][pip_in];"
            f"[main_in]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h}[main];"
            f"[pip_in]crop={crop_w}:{crop_h}:{crop_x}:{crop_y},scale={pip_w}:{pip_h}[pip];"
            f"[main][pip]overlay=36:64[v]"
        )

    zoom = max(0.7, min(2.5, config.zoom))
    cw = max(64, int(out_w / zoom))
    ch = max(64, int(out_h / zoom))
    cx = max(0, min(in_w - cw, int(config.pan_x * in_w - cw / 2)))
    cy = max(0, min(in_h - ch, int(config.pan_y * in_h - ch / 2)))
    return f"[0:v]crop={cw}:{ch}:{cx}:{cy},scale={out_w}:{out_h}[v]"


def build_framing_filtergraph(
    streamer_config: Any,
    in_w: int,
    in_h: int,
    target_w: int,
    target_h: int,
    curr_label: str = "curr",
) -> tuple[str, bool]:
    """Build the base framing filtergraph for render.py from a panel or streamer config.

    Returns:
        (filter_clause_ending_in_[curr_label], is_full_fit_cfg)
    """
    is_full_fit_cfg = False
    if isinstance(streamer_config, dict):
        panels_cfg = streamer_config.get("panels", [])
        is_full_fit_cfg = len(panels_cfg) == 1 and str(panels_cfg[0].get("fit", "")).lower() == "contain"
    else:
        st_layout = getattr(streamer_config, "layout", None)
        is_full_fit_cfg = st_layout in ("FULL_FIT", "full_fit") or getattr(st_layout, "value", None) == "full_fit"

    if (isinstance(streamer_config, dict) and "panels" in streamer_config) or hasattr(streamer_config, "panels"):
        if isinstance(streamer_config, dict):
            p_list = streamer_config.get("panels", [])
            bd = streamer_config.get("backdrop", {})
            bd_type = bd.get("type", "blur") if isinstance(bd, dict) else str(bd)
            solid_color = bd.get("color", "000000").lstrip("#") if isinstance(bd, dict) else "000000"
        else:
            p_list = getattr(streamer_config, "panels", [])
            bd_type = getattr(streamer_config, "backdrop", "blur")
            solid_color = "000000"

        base_graph, _ = build_graph(
            sw=in_w,
            sh=in_h,
            cw=target_w,
            ch=target_h,
            panels=p_list,
            backdrop=bd_type,
            solid_hex=solid_color,
        )
        base_graph = base_graph.rstrip()
        if base_graph.endswith("[final]"):
            base_graph = base_graph[:-7] + f"[{curr_label}]"
        return base_graph, is_full_fit_cfg

    st_layout = getattr(streamer_config, "layout", None)
    if st_layout in (StreamerLayout.FULL_FIT, "FULL_FIT", "full_fit"):
        base_graph = build_full_fit_filtergraph(
            sw=in_w,
            sh=in_h,
            cw=target_w,
            ch=target_h,
            zoom=getattr(streamer_config, "zoom", 1.0),
            pan_x=getattr(streamer_config, "pan_x", 0.5),
            pan_y=getattr(streamer_config, "pan_y", 0.45),
        ).rstrip()
        if base_graph.endswith("[out]"):
            base_graph = base_graph[:-5] + f"[{curr_label}]"
        return base_graph, True

    base_graph = build_streamer_filtergraph(
        streamer_config,
        in_w=in_w,
        in_h=in_h,
        out_w=target_w,
        out_h=target_h,
    ).rstrip()
    if base_graph.endswith("[v]"):
        base_graph = base_graph[:-3] + f"[{curr_label}]"
    return base_graph, is_full_fit_cfg


# ---------------------------------------------------------------------------
# Auto-Selection, Hysteresis & Path Smoothing
# ---------------------------------------------------------------------------


def auto_select_framing(
    sw: int,
    sh: int,
    channel_id: str = "",
    detections_per_frame: list[list[tuple[float, float, float, float]]] | None = None,
    sampled_frames: list[Any] | None = None,
    user_override: tuple[int, int, int, int] | dict[str, Any] | None = None,
    content_profile: str = "gaming",
    aspect_ratio: str = "9:16",
    pref_mode: str = "auto",
) -> tuple[str, str, float, Any]:
    """Automated framing selector returning (mode, reason, confidence, facecam_rect)."""
    clean_pref = pref_mode.upper().strip()
    if clean_pref not in ("AUTO", ""):
        return clean_pref, "user preset preference", 1.0, None

    aspect = sw / sh
    if 0.54 <= aspect <= 0.58:
        return "FILL", "vertical source passed through (no blur)", 1.0, None

    prof = content_profile.lower().strip()

    if prof in ("podcast", "interview", "debate") and detections_per_frame:
        multi_face_count = sum(1 for d in detections_per_frame if len(d) >= 2)
        if multi_face_count / max(1, len(detections_per_frame)) >= 0.50:
            return "DUO_STACK", "two distinct speakers in podcast/interview", 0.85, None

    from autoclipper.facecam import locate_facecam

    cam_rect = locate_facecam(
        sampled_frames=sampled_frames,
        detections_per_frame=detections_per_frame,
        channel_id=channel_id,
        user_override=user_override,
        sw=sw,
        sh=sh,
    )
    if cam_rect is not None and cam_rect.confidence >= 0.70:
        return (
            "FACECAM_STACK",
            f"static facecam {cam_rect.corner} ({cam_rect.method})",
            cam_rect.confidence,
            cam_rect,
        )

    if prof in ("vlog", "education", "commentary") and detections_per_frame:
        single_face_count = sum(1 for d in detections_per_frame if len(d) == 1)
        if single_face_count / max(1, len(detections_per_frame)) >= 0.60:
            large_faces = [
                d[0] for d in detections_per_frame
                if len(d) == 1 and (d[0][2] * d[0][3]) >= (0.06 * sw * sh)
            ]
            if len(large_faces) >= 3:
                return "SMART_TRACK", "single central talking head", 0.85, None

    return "FULL_FIT", "100% full screen stream preserved (no face close-up)", 0.90, None


def is_scene_cut(frame_a: np.ndarray, frame_b: np.ndarray, threshold: float = 0.50) -> bool:
    """Determine if a hard scene cut occurred between two consecutive frames using HSV correlation."""
    if frame_a.shape != frame_b.shape:
        return True

    hsv_a = cv2.cvtColor(frame_a, cv2.COLOR_BGR2HSV)
    hsv_b = cv2.cvtColor(frame_b, cv2.COLOR_BGR2HSV)

    hist_a = cv2.calcHist([hsv_a], [0, 1, 2], None, [8, 8, 8], [0, 180, 0, 256, 0, 256])
    hist_b = cv2.calcHist([hsv_b], [0, 1, 2], None, [8, 8, 8], [0, 180, 0, 256, 0, 256])

    cv2.normalize(hist_a, hist_a, 0, 1, cv2.NORM_MINMAX)
    cv2.normalize(hist_b, hist_b, 0, 1, cv2.NORM_MINMAX)

    corr = cv2.compareHist(hist_a, hist_b, cv2.HISTCMP_CORREL)
    return bool(corr < threshold)


def apply_mode_hysteresis(modes: list[str], fps: float, min_duration_s: float = 2.0) -> list[str]:
    """Merge framing mode segments shorter than min_duration_s into neighboring segments."""
    if not modes or fps <= 0:
        return list(modes)

    min_frames = int(round(min_duration_s * fps))
    if min_frames <= 1 or len(modes) <= min_frames:
        return list(modes)

    res = list(modes)
    changed = True
    while changed:
        changed = False
        runs: list[tuple[str, int, int]] = []
        cur_mode = res[0]
        cur_start = 0
        for i in range(1, len(res)):
            if res[i] != cur_mode:
                runs.append((cur_mode, cur_start, i - cur_start))
                cur_mode = res[i]
                cur_start = i
        runs.append((cur_mode, cur_start, len(res) - cur_start))

        if len(runs) <= 1:
            break

        for idx, (_m, start, length) in enumerate(runs):
            if length < min_frames:
                target_mode = runs[idx - 1][0] if idx > 0 else runs[idx + 1][0]
                for j in range(start, start + length):
                    res[j] = target_mode
                changed = True
                break

    return res


def smooth_framing_modes(
    modes: list[str],
    fps: float = 30.0,
    min_duration_s: float = 2.5,
) -> list[str]:
    """Hysteresis filter eliminating rapid framing flicker."""
    return apply_mode_hysteresis(modes, fps=fps, min_duration_s=min_duration_s)


def _smooth_segment(
    seg: np.ndarray,
    crop_w: float,
    frame_w: float,
    alpha: float = 0.15,
    k_median: int = 5,
    dead_zone_pct: float = 0.06,
) -> np.ndarray:
    """Vectorized face path smoothing pipeline for a single continuous shot."""
    n = len(seg)
    if n == 0:
        return np.array([], dtype=np.float64)

    default_cx = max(0.0, (frame_w - crop_w) / 2.0)

    isnan = np.isnan(seg)
    if isnan.all():
        filled = np.full(n, default_cx, dtype=np.float64)
    elif isnan.any():
        valid_indices = np.where(~isnan)[0]
        x_indices = np.arange(n)
        filled = np.interp(x_indices, valid_indices, seg[valid_indices])
    else:
        filled = seg.astype(np.float64, copy=True)

    if n <= 2:
        return np.clip(filled, 0.0, max(0.0, frame_w - crop_w))

    if n >= k_median:
        pad_w = k_median // 2
        padded = np.pad(filled, pad_w, mode="edge")
        median_filtered = np.empty(n, dtype=np.float64)
        for i in range(n):
            median_filtered[i] = np.median(padded[i : i + k_median])
    else:
        median_filtered = filled.copy()

    forward_ema = np.empty(n, dtype=np.float64)
    forward_ema[0] = median_filtered[0]
    for t in range(1, n):
        forward_ema[t] = alpha * median_filtered[t] + (1.0 - alpha) * forward_ema[t - 1]

    zero_phase = np.empty(n, dtype=np.float64)
    zero_phase[-1] = forward_ema[-1]
    for t in range(n - 2, -1, -1):
        zero_phase[t] = alpha * forward_ema[t] + (1.0 - alpha) * zero_phase[t + 1]

    dead_zone = dead_zone_pct * crop_w
    cam_pos = zero_phase[0]
    smoothed = np.empty(n, dtype=np.float64)
    smoothed[0] = cam_pos

    for t in range(1, n):
        diff = zero_phase[t] - cam_pos
        if abs(diff) > dead_zone:
            cam_pos = zero_phase[t] - dead_zone if diff > 0 else zero_phase[t] + dead_zone
        smoothed[t] = cam_pos

    max_bound = max(0.0, frame_w - crop_w)
    return np.clip(smoothed, 0.0, max_bound)


def smooth_cx(
    samples: np.ndarray,
    crop_w: float,
    frame_w: float,
    scene_cuts: Optional[List[int]] = None,
) -> np.ndarray:
    """Smooth raw horizontal crop coordinates cx across time with deadzone and boundary clamping."""
    n = len(samples)
    if n == 0:
        return np.array([], dtype=np.float64)

    if not scene_cuts:
        return _smooth_segment(samples, crop_w=crop_w, frame_w=frame_w)

    sorted_cuts = sorted([c for c in set(scene_cuts) if 0 < c < n])
    if not sorted_cuts:
        return _smooth_segment(samples, crop_w=crop_w, frame_w=frame_w)

    boundaries = [0] + sorted_cuts + [n]
    result_segments = [
        _smooth_segment(samples[boundaries[i] : boundaries[i + 1]], crop_w=crop_w, frame_w=frame_w)
        for i in range(len(boundaries) - 1)
    ]
    return np.concatenate(result_segments)


# ---------------------------------------------------------------------------
# Primary Framing Plan Entrypoints
# ---------------------------------------------------------------------------


def compute_framing_plan(cut_path: Path, cfg: Config, *, db_path: Path | str | None = None) -> FramePlan:
    """Generate per-frame framing plan (TRACK, STACK, BLUR) for a cut video.

    Enforces PV1 biometric consent before running face detection.
    """
    require_biometric_consent(db_path)
    cap = cv2.VideoCapture(str(cut_path))
    if not cap.isOpened():
        raise RuntimeError(f"Failed to open video file for framing analysis: {cut_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    frame_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    frame_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    if total_frames <= 0 or frame_w <= 0 or frame_h <= 0:
        cap.release()
        raise RuntimeError(f"Invalid video stream dimensions in {cut_path}")

    crop_w = min(frame_w, int(round(frame_h * 9.0 / 16.0)))
    default_cx = max(0.0, float((frame_w - crop_w) / 2.0))
    step = max(1, int(round(fps / 6.0)))

    detector = None
    model_candidates = [
        cfg.resolved_assets_dir / "models" / "face_detection_yunet_2023mar.onnx",
        Path("assets/models/face_detection_yunet_2023mar.onnx"),
    ]
    for cand in model_candidates:
        if cand.is_file():
            try:
                target_w = 640
                target_h = int(frame_h * (640.0 / frame_w))
                detector = cv2.FaceDetectorYN.create(
                    str(cand),
                    "",
                    (target_w, target_h),
                    score_threshold=0.70,
                    nms_threshold=0.3,
                )
                logger.info("Initialized YuNet face detector from %s", cand)
                break
            except Exception as e:
                logger.warning("Failed to initialize YuNet detector: %s", e)

    sample_indices: list[int] = []
    sample_faces: list[list[tuple[float, float, float, float]]] = []
    sample_raw_cx: list[float] = []
    sample_modes: list[str] = []
    scene_cuts: list[int] = []

    prev_frame: Optional[np.ndarray] = None
    frame_idx = 0
    scale = 640.0 / frame_w if frame_w > 0 else 1.0

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        if frame_idx % step == 0:
            sample_idx = len(sample_indices)
            sample_indices.append(frame_idx)

            if prev_frame is not None and is_scene_cut(prev_frame, frame, threshold=0.50):
                scene_cuts.append(sample_idx)

            prev_frame = frame.copy()

            detected_faces: list[tuple[float, float, float, float]] = []
            if detector is not None:
                small = cv2.resize(frame, (640, int(frame_h * scale)))
                faces = detector.detect(small)[1]
                if faces is not None:
                    for f in faces:
                        fx, fy, fw, fh = f[0] / scale, f[1] / scale, f[2] / scale, f[3] / scale
                        detected_faces.append((float(fx), float(fy), float(fw), float(fh)))

            sample_faces.append(detected_faces)
            num_faces = len(detected_faces)

            if num_faces == 1:
                fx, fy, fw, fh = detected_faces[0]
                if (fw * fh) / (frame_w * frame_h) >= 0.015:
                    mode = "TRACK"
                    raw_cx = (fx + (fw / 2.0)) - (crop_w / 2.0)
                else:
                    mode = "BLUR"
                    raw_cx = default_cx
            elif num_faces == 2:
                mode = "STACK"
                raw_cx = default_cx
            else:
                mode = "BLUR"
                raw_cx = default_cx

            sample_modes.append(mode)
            sample_raw_cx.append(raw_cx)

        frame_idx += 1

    cap.release()

    if not sample_indices:
        return FramePlan(
            fps=fps,
            mode=["BLUR"] * max(1, total_frames),
            cx=[default_cx] * max(1, total_frames),
            faces=[[] for _ in range(max(1, total_frames))],
        )

    sample_fps = fps / step
    smoothed_modes = apply_mode_hysteresis(sample_modes, fps=sample_fps, min_duration_s=2.0)

    sample_raw_arr = np.array(sample_raw_cx, dtype=np.float64)
    for idx, m in enumerate(smoothed_modes):
        if m != "TRACK":
            sample_raw_arr[idx] = default_cx

    smoothed_cx_samples = smooth_cx(
        sample_raw_arr,
        crop_w=float(crop_w),
        frame_w=float(frame_w),
        scene_cuts=scene_cuts,
    )

    all_frame_indices = np.arange(total_frames)
    interp_cx = np.interp(all_frame_indices, sample_indices, smoothed_cx_samples)

    full_modes: list[str] = []
    full_faces: list[list[tuple[float, float, float, float]]] = []
    for f_idx in range(total_frames):
        nearest_sample_idx = min(len(sample_indices) - 1, int(round(f_idx / step)))
        full_modes.append(smoothed_modes[nearest_sample_idx])
        full_faces.append(sample_faces[nearest_sample_idx])

    return FramePlan(
        fps=fps,
        mode=full_modes,
        cx=[float(x) for x in interp_cx],
        faces=full_faces,
    )


def plan(cut_path: Path, cfg: Config) -> FramePlan:
    """Alias for compute_framing_plan(cut_path, cfg)."""
    return compute_framing_plan(cut_path, cfg)
