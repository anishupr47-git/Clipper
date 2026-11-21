"""Streamer Dual-Cam & Full-Canvas Framing Engine for AutoClipper (Task 5.5).

Solves the dual-focal point dilemma in gaming, reaction, and stream clips:
- DUAL_STACK: Streamer facecam on top, full gameplay on bottom. Zero black gaps.
- FULL_FIT: 'Screen Record' mode. 100% of original 16:9 canvas preserved without cropping,
  centered over ambient animated blurred backdrop.
- PIP: Picture-in-picture reaction box overlaid onto gameplay.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Any


class StreamerLayout(str, Enum):
    DUAL_STACK = "dual_stack"
    FULL_FIT = "full_fit"
    PIP = "pip"
    CENTER_TRACK = "center_track"


@dataclass
class StreamerFramingConfig:
    layout: StreamerLayout = StreamerLayout.DUAL_STACK
    split_ratio: float = 0.35  # Fraction of height given to top streamer cam (0.25 to 0.50)
    zoom: float = 1.0          # 0.7 (wide/fit) to 2.5 (punch-in)
    pan_x: float = 0.5         # Horizontal anchor 0.0 (left) to 1.0 (right)
    pan_y: float = 0.5         # Vertical anchor 0.0 (top) to 1.0 (bottom)
    facecam_roi: tuple[float, float, float, float] | None = None  # (norm_x, norm_y, norm_w, norm_h)
    gameplay_roi: tuple[float, float, float, float] | None = None


def detect_streamer_facecam_roi(
    faces: list[dict[str, Any]] | None,
    video_w: int,
    video_h: int,
) -> tuple[float, float, float, float]:
    """Identify the streamer webcam box in a 16:9 canvas based on face locations.

    Returns normalized (x, y, w, h). If no face detected, defaults to top-left quadrant.
    """
    if not faces:
        # Default typical streamer facecam location: top-left corner
        return (0.0, 0.0, 0.35, 0.45)

    # Pick face closest to a screen edge/corner (streamers almost never sit dead center)
    best_roi = None
    min_dist_to_corner = float("inf")

    for f in faces:
        cx = f.get("cx", 0.5)
        cy = f.get("cy", 0.5)
        # Distance to nearest of the 4 corners: (0,0), (1,0), (0,1), (1,1)
        corners = [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0)]
        dist = min((cx - kx) ** 2 + (cy - ky) ** 2 for kx, ky in corners)

        if dist < min_dist_to_corner:
            min_dist_to_corner = dist
            # Create a padded facecam ROI around the face center
            w = 0.35
            h = 0.45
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
    """Generate the FFmpeg -filter_complex string for streamer layouts with zero black gaps."""
    # Clamping
    split_ratio = max(0.20, min(0.60, config.split_ratio))
    top_h = int(out_h * split_ratio)
    # Ensure even dimensions
    if top_h % 2 != 0:
        top_h -= 1
    bot_h = out_h - top_h

    if config.layout == StreamerLayout.DUAL_STACK:
        # Top: Streamer facecam cropped and scaled to out_w x top_h
        roi = config.facecam_roi or (0.0, 0.0, 0.35, 0.45)
        crop_x = int(roi[0] * in_w)
        crop_y = int(roi[1] * in_h)
        crop_w = max(64, int(roi[2] * in_w))
        crop_h = max(64, int(roi[3] * in_h))

        # Bottom: Main gameplay action cropped and scaled to out_w x bot_h
        # Use pan_x and zoom to frame the center gameplay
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

    elif config.layout == StreamerLayout.FULL_FIT:
        # Screen Recording mode: full 16:9 video completely visible, zero cropping
        # Ambient blurred background fills top and bottom
        return (
            f"[0:v]split=2[bg_in][fg_in];"
            f"[bg_in]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h},"
            f"boxblur=20:5[bg];"
            f"[fg_in]scale={out_w}:-2[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2[v]"
        )

    elif config.layout == StreamerLayout.PIP:
        # Picture-in-picture: gameplay full vertical crop, facecam floating in corner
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

    else:
        # Center track fallback
        zoom = max(0.7, min(2.5, config.zoom))
        cw = max(64, int(out_w / zoom))
        ch = max(64, int(out_h / zoom))
        cx = max(0, min(in_w - cw, int(config.pan_x * in_w - cw / 2)))
        cy = max(0, min(in_h - ch, int(config.pan_y * in_h - ch / 2)))
        return f"[0:v]crop={cw}:{ch}:{cx}:{cy},scale={out_w}:{out_h}[v]"
