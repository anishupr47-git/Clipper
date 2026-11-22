"""Layout Solver and FACECAM_STACK Filtergraph Engine for AutoClipper.

Governed by AutoClipper Framing, Fidelity and Problem Catalog (v3) §3 & §10 (Step 9).
Solves vertical 9:16 layout invariants:
- In FACECAM_STACK:
  - Top 35% (0..672): Streamer Facecam / Reaction Box
  - Middle 608px (672..1280): 100% Uncropped Full Stream (Scene Panel)
  - Caption Zone (1280..1440): 160px safe band for 2 subtitle lines
  - Platform Reserve (1440..1920): 480px backdrop space for TikTok/Shorts UI
- Degrades strictly in order: shrink facecam (min 360px) -> shrink font (min 52px) -> NEVER touch scene panel.
- In FULL_FIT:
  - Scene panel (0, 590, 1080, 608): uncropped 16:9 frame centered over quarter-res blurred backdrop.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

from autoclipper.geometry import (
    caption_zone_rect,
    cover_zoom,
    expand_facecam_crop,
    fg_rect,
    hook_banner_zone_rect,
    scene_panel_rect,
)

logger = logging.getLogger(__name__)


@dataclass
class LayoutPlan:
    mode: str
    canvas_w: int
    canvas_h: int
    scene_panel: tuple[int, int, int, int]
    facecam_panel: tuple[int, int, int, int] | None
    facecam_crop: tuple[int, int, int, int] | None
    caption_zone: tuple[int, int, int, int]
    banner_zone: tuple[int, int, int, int]
    is_low_res_facecam: bool = False
    facecam_contain_mode: bool = False
    warning: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "canvas": [self.canvas_w, self.canvas_h],
            "scene_panel": list(self.scene_panel),
            "facecam_panel": list(self.facecam_panel) if self.facecam_panel else None,
            "facecam_crop": list(self.facecam_crop) if self.facecam_crop else None,
            "caption_zone": list(self.caption_zone),
            "banner_zone": list(self.banner_zone),
            "is_low_res_facecam": self.is_low_res_facecam,
            "facecam_contain_mode": self.facecam_contain_mode,
            "warning": self.warning,
        }


def solve_layout(
    mode: str,
    sw: int,
    sh: int,
    cw: int = 1080,
    ch: int = 1920,
    facecam_rect: tuple[int, int, int, int] | None = None,
    pan_y: float = 0.45,
    max_upscale: float = 2.5,
) -> LayoutPlan:
    """Solve panel dimensions and placement according to the Catalog v3 layout invariants.

    Degradation order:
    1. Shrink facecam panel (min 360 px) if vertical budget collides.
    2. Shrink caption zone font (min 52 px).
    3. NEVER crop or resize the scene panel.
    """
    clean_mode = mode.upper().strip()
    if clean_mode not in ("FACECAM_STACK", "FULL_FIT", "FILL"):
        clean_mode = "FACECAM_STACK" if facecam_rect is not None else "FULL_FIT"

    # Default scene panel dimensions (16:9 uncropped scaled to width cw)
    scene_w = cw
    scene_h = round((sh / sw) * cw / 2) * 2  # 608 for 16:9

    if clean_mode == "FACECAM_STACK":
        # 1. Facecam Panel height: 35% of canvas height (672 px)
        facecam_h = round(ch * 0.35 / 2) * 2  # 672
        # Verify budget: facecam_h + scene_h <= 1280
        if facecam_h + scene_h > 1280:
            facecam_h = max(360, 1280 - scene_h)
            facecam_h = (facecam_h // 2) * 2

        facecam_panel = (0, 0, cw, facecam_h)
        # Scene panel sits immediately below facecam panel
        scene_panel = (0, facecam_h, scene_w, scene_h)

        # Caption zone sits between end of scene panel and platform UI line (1440)
        cap_y = facecam_h + scene_h  # 672 + 608 = 1280
        cap_h = max(100, 1440 - cap_y)  # 160 px
        caption_zone = (0, cap_y, cw, cap_h)

        # Hook banner sits safely in facecam headroom (y: 230 to 320)
        banner_zone = (0, 230, cw, 90)

        # 2. Facecam Crop Resolution & Aspect
        target_aspect = float(cw) / float(facecam_h)  # 1080 / 672 = ~1.607
        raw_facecam = facecam_rect or (round(sw * 0.02), round(sh * 0.03), round(sw * 0.28), round(sh * 0.32))
        expanded_crop = expand_facecam_crop(raw_facecam, sw, sh, target_aspect=target_aspect)

        crop_w = expanded_crop[2]
        upscale_ratio = float(cw) / float(crop_w) if crop_w > 0 else 1.0

        is_low_res = upscale_ratio > max_upscale
        contain_mode = is_low_res
        warning = "facecam is low resolution" if is_low_res else None

        return LayoutPlan(
            mode="FACECAM_STACK",
            canvas_w=cw,
            canvas_h=ch,
            scene_panel=scene_panel,
            facecam_panel=facecam_panel,
            facecam_crop=expanded_crop,
            caption_zone=caption_zone,
            banner_zone=banner_zone,
            is_low_res_facecam=is_low_res,
            facecam_contain_mode=contain_mode,
            warning=warning,
        )

    elif clean_mode == "FULL_FIT":
        # Scene panel: 0, 590, 1080, 608
        scene_x, scene_y, s_w, s_h = scene_panel_rect(cw, ch, layout="FULL_FIT", pan_y=pan_y)
        caption_zone = caption_zone_rect(cw, ch, layout="FULL_FIT")
        banner_zone = hook_banner_zone_rect(cw, ch, layout="FULL_FIT")

        return LayoutPlan(
            mode="FULL_FIT",
            canvas_w=cw,
            canvas_h=ch,
            scene_panel=(scene_x, scene_y, s_w, s_h),
            facecam_panel=None,
            facecam_crop=None,
            caption_zone=caption_zone,
            banner_zone=banner_zone,
            is_low_res_facecam=False,
            facecam_contain_mode=False,
            warning=None,
        )

    else:
        # FILL mode
        scene_panel = (0, 0, cw, ch)
        caption_zone = (0, round(ch * 0.72), cw, 180)
        banner_zone = (0, round(ch * 0.12), cw, 90)

        return LayoutPlan(
            mode="FILL",
            canvas_w=cw,
            canvas_h=ch,
            scene_panel=scene_panel,
            facecam_panel=None,
            facecam_crop=None,
            caption_zone=caption_zone,
            banner_zone=banner_zone,
            is_low_res_facecam=False,
            facecam_contain_mode=False,
            warning=None,
        )


def build_facecam_stack_filtergraph(
    plan: LayoutPlan,
    sw: int,
    sh: int,
    blur_radius: int = 8,
    blur_power: int = 2,
    brightness_adj: float = -0.06,
) -> str:
    """Generate verified FFmpeg filtergraph for FACECAM_STACK.

    Combines:
    1. Ambient quarter-res blurred backdrop covering canvas
    2. Facecam panel scaled at top (0..facecam_h) with lanczos (or contain+unsharp if low res)
    3. Uncropped full stream scaled at (0..scene_y)
    Overlay outputs to [out] formatted to yuv420p.
    """
    cw = plan.canvas_w
    ch = plan.canvas_h
    _, scene_y, _, scene_h = plan.scene_panel
    _, _, _, facecam_h = plan.facecam_panel or (0, 0, cw, 672)
    crop_x, crop_y, crop_w, crop_h = plan.facecam_crop or (0, 0, sw, sh)

    # Quarter resolution background dimensions
    bg_w = round(cw / 4 / 2) * 2
    bg_h = round(ch / 4 / 2) * 2

    # Background blur filter
    bg_chain = (
        f"[0:v]split=3[bgsrc][camsrc][scenesrc];"
        f"[bgsrc]scale={bg_w}:{bg_h}:force_original_aspect_ratio=increase,"
        f"crop={bg_w}:{bg_h},"
        f"boxblur={blur_radius}:{blur_power},"
        f"scale={cw}:{ch}:flags=bilinear,"
        f"eq=brightness={brightness_adj:.4f}[bg];"
    )

    # Facecam top panel filter
    if plan.facecam_contain_mode:
        # Low res: contain-fit inside facecam_h with unsharp mask
        cam_chain = (
            f"[camsrc]crop={crop_w}:{crop_h}:{crop_x}:{crop_y},"
            f"scale=-2:{facecam_h}:flags=lanczos,unsharp=5:5:0.6[camfg];"
            f"[bg][camfg]overlay=(W-w)/2:0[tmp1];"
        )
        overlay_target = "[tmp1]"
    else:
        # Standard: lanczos scale to full panel width
        cam_chain = (
            f"[camsrc]crop={crop_w}:{crop_h}:{crop_x}:{crop_y},"
            f"scale={cw}:{facecam_h}:flags=lanczos[cam];"
            f"[bg][cam]overlay=0:0[tmp1];"
        )
        overlay_target = "[tmp1]"

    # Scene panel filter (100% full screen uncropped at scene_y = 672)
    scene_chain = (
        f"[scenesrc]scale={cw}:{scene_h}:flags=lanczos[scene];"
        f"{overlay_target}[scene]overlay=0:{scene_y}:format=auto,format=yuv420p[out]"
    )

    return bg_chain + cam_chain + scene_chain
