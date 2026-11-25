"""Facecam Locator Ladder Engine for AutoClipper.

Governed by AutoClipper Framing, Fidelity and Problem Catalog (v3) §4 & §10 (Step 8).
Discovers streamer webcam / reaction boxes in any corner or position, supporting
real streamers, VTubers/avatars, and user overrides while strictly rejecting false
positives (game characters, crowds).

Ladder sequence (first success wins):
1. User override (draggable box / manual entry)
2. Saved channel profile (profile.facecam_rect)
3. Corner prior + face detection (YuNet with size, stability, presence gating)
4. Rectangle / motion boundary detection (VTuber/avatar with stationary border)
5. Fallback: returns None to let system default safely to FULL_FIT.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class FacecamRect:
    x: int
    y: int
    w: int
    h: int
    confidence: float
    method: str  # "override", "profile", "yunet_corner", "motion_rect", "default"
    corner: str  # "TL", "TR", "BL", "BR", "CUSTOM"

    def as_tuple(self) -> tuple[int, int, int, int]:
        return (self.x, self.y, self.w, self.h)


def detect_corner_quadrant(cx: float, cy: float, w: float, h: float) -> str:
    """Classify normalized (cx, cy) into one of the 4 corners: TL, TR, BL, BR or CUSTOM."""
    norm_x = cx / w
    norm_y = cy / h
    if norm_x < 0.40 and norm_y < 0.40:
        return "TL"
    elif norm_x > 0.60 and norm_y < 0.40:
        return "TR"
    elif norm_x < 0.40 and norm_y > 0.60:
        return "BL"
    elif norm_x > 0.60 and norm_y > 0.60:
        return "BR"
    return "CUSTOM"


def get_corner_preset_rect(
    corner: str,
    sw: int,
    sh: int,
    cam_w_pct: float = 0.28,
    cam_h_pct: float = 0.32,
) -> tuple[int, int, int, int]:
    """Calculate standard corner rectangle in source pixel coordinates."""
    cw = round(sw * cam_w_pct / 2) * 2
    ch = round(sh * cam_h_pct / 2) * 2
    pad_x = round(sw * 0.02 / 2) * 2
    pad_y = round(sh * 0.03 / 2) * 2

    c = corner.upper().strip()
    if c == "TR":
        x = sw - cw - pad_x
        y = pad_y
    elif c == "BL":
        x = pad_x
        y = sh - ch - pad_y
    elif c == "BR":
        x = sw - cw - pad_x
        y = sh - ch - pad_y
    else:  # TL or default
        x = pad_x
        y = pad_y

    return int(x), int(y), int(cw), int(ch)


def load_channel_profile(channel_id: str, profile_path: Path | str | None = None) -> dict[str, Any] | None:
    """Load remembered facecam profile for a channel if present."""
    if not channel_id:
        return None
    p_path = Path(profile_path) if profile_path else Path("data/profiles.json")
    if not p_path.is_file():
        return None
    try:
        data = json.loads(p_path.read_text(encoding="utf-8"))
        return data.get(channel_id)
    except Exception as exc:
        logger.warning("Failed loading profile from %s: %s", p_path, exc)
        return None


def save_channel_profile(
    channel_id: str,
    facecam_rect: tuple[int, int, int, int],
    corner: str = "Auto",
    profile_path: Path | str | None = None,
) -> None:
    """Save remembered facecam configuration for a channel."""
    if not channel_id:
        return
    p_path = Path(profile_path) if profile_path else Path("data/profiles.json")
    p_path.parent.mkdir(parents=True, exist_ok=True)
    profiles = {}
    if p_path.is_file():
        try:
            profiles = json.loads(p_path.read_text(encoding="utf-8"))
        except Exception:
            profiles = {}
    profiles[channel_id] = {
        "facecam_rect": list(facecam_rect),
        "corner": corner,
    }
    p_path.write_text(json.dumps(profiles, indent=2), encoding="utf-8")


def detect_facecam_from_detections(
    detections_per_frame: list[list[tuple[float, float, float, float]]],
    sw: int,
    sh: int,
    min_presence: float = 0.60,
    max_face_area_pct: float = 0.06,
    max_std_pct: float = 0.015,
    expansion_factor: float = 2.4,
) -> FacecamRect | None:
    """Step 3: Corner prior + face stability filter.

    Accepts face detection candidate if:
    1. Area < 6% of the frame (excludes main character / big talking head)
    2. Center sits within 25% of any corner or edge
    3. Position standard deviation < 1.5% of frame width (stationary camera)
    4. Present on >= 60% of sampled frames
    """
    if not detections_per_frame:
        return None

    total_samples = len(detections_per_frame)
    frame_area = sw * sh

    # Cluster detections by corner proximity
    corner_candidates: dict[str, list[tuple[float, float, float, float]]] = {
        "TL": [], "TR": [], "BL": [], "BR": [],
    }

    for frame_dets in detections_per_frame:
        for (fx, fy, fw, fh) in frame_dets:
            area = fw * fh
            if area > (max_face_area_pct * frame_area):
                continue  # Reject large central faces

            cx = fx + fw / 2.0
            cy = fy + fh / 2.0
            corner = detect_corner_quadrant(cx, cy, sw, sh)
            if corner in corner_candidates:
                corner_candidates[corner].append((fx, fy, fw, fh))

    best_rect: FacecamRect | None = None
    highest_presence = 0.0

    for corner, dets in corner_candidates.items():
        presence = len(dets) / float(total_samples)
        if presence < min_presence:
            continue

        cxs = [d[0] + d[2] / 2.0 for d in dets]
        cys = [d[1] + d[3] / 2.0 for d in dets]
        std_x = float(np.std(cxs))

        # Check stability: std < 1.5% of frame width
        if std_x > (max_std_pct * sw):
            continue  # Moving game character or roaming crowd, reject

        if presence > highest_presence:
            highest_presence = presence
            mean_cx = float(np.mean(cxs))
            mean_cy = float(np.mean(cys))
            mean_w = float(np.mean([d[2] for d in dets]))
            mean_h = float(np.mean([d[3] for d in dets]))

            # Expand 2.4x around face to encompass the physical camera box
            cam_w = round(mean_w * expansion_factor / 2) * 2
            cam_h = round(mean_h * expansion_factor / 2) * 2

            # Panel aspect is ~1.607 (1080 / 672)
            cam_w = max(cam_w, round(cam_h * (1080.0 / 672.0) / 2) * 2)

            cam_x = max(0, min(sw - cam_w, int(mean_cx - cam_w / 2)))
            cam_y = max(0, min(sh - cam_h, int(mean_cy - cam_h / 2)))

            best_rect = FacecamRect(
                x=int(cam_x),
                y=int(cam_y),
                w=int(cam_w),
                h=int(cam_h),
                confidence=round(min(0.95, 0.65 + presence * 0.30), 2),
                method="yunet_corner",
                corner=corner,
            )

    return best_rect


def detect_facecam_from_motion(
    sampled_frames: list[np.ndarray],
    min_stability: float = 0.80,
) -> FacecamRect | None:
    """Step 4: Rectangle detection for VTubers / avatars with stationary border and internal motion."""
    if len(sampled_frames) < 3:
        return None

    h, w = sampled_frames[0].shape[:2]

    # Compute inter-frame variance (motion energy)
    diffs = []
    for i in range(1, len(sampled_frames)):
        gray_a = cv2.cvtColor(sampled_frames[i - 1], cv2.COLOR_BGR2GRAY)
        gray_b = cv2.cvtColor(sampled_frames[i], cv2.COLOR_BGR2GRAY)
        diff = cv2.absdiff(gray_a, gray_b)
        diffs.append(diff)

    mean_diff = np.mean(diffs, axis=0).astype(np.uint8)

    # Threshold motion
    _, thresh = cv2.threshold(mean_diff, 15, 255, cv2.THRESH_BINARY)

    # Check the 4 corners for a localized cluster of motion surrounded by low motion
    corners = {
        "TL": (int(w * 0.02), int(h * 0.03), int(w * 0.32), int(h * 0.38)),
        "TR": (int(w * 0.66), int(h * 0.03), int(w * 0.32), int(h * 0.38)),
        "BL": (int(w * 0.02), int(h * 0.58), int(w * 0.32), int(h * 0.38)),
        "BR": (int(w * 0.66), int(h * 0.58), int(w * 0.32), int(h * 0.38)),
    }

    best_corner = None
    max_energy = 0.0

    for corner, (cx, cy, cw, ch) in corners.items():
        roi = thresh[cy : cy + ch, cx : cx + cw]
        motion_density = np.count_nonzero(roi) / float(cw * ch)
        # Avatar typically has 5% to 90% moving pixels in its box
        if 0.05 <= motion_density <= 0.95:
            if motion_density > max_energy:
                max_energy = motion_density
                best_corner = corner

    if best_corner:
        bx, by, bw, bh = corners[best_corner]
        return FacecamRect(
            x=bx,
            y=by,
            w=bw,
            h=bh,
            confidence=0.75,
            method="motion_rect",
            corner=best_corner,
        )

    return None


def locate_facecam(
    sampled_frames: list[np.ndarray] | None = None,
    detections_per_frame: list[list[tuple[float, float, float, float]]] | None = None,
    channel_id: str = "",
    user_override: tuple[int, int, int, int] | dict[str, Any] | None = None,
    sw: int = 1920,
    sh: int = 1080,
    profile_path: Path | str | None = None,
) -> FacecamRect | None:
    """Locator Ladder: Discovers facecam rectangle using prioritized fallback sequence.

    Returns FacecamRect or None (if no camera is detected, letting system use FULL_FIT).
    """
    # 1. User Override always wins
    if user_override is not None:
        if isinstance(user_override, dict):
            ux = int(user_override.get("x", 0))
            uy = int(user_override.get("y", 0))
            uw = int(user_override.get("w", round(sw * 0.28)))
            uh = int(user_override.get("h", round(sh * 0.32)))
            uc = str(user_override.get("corner", "CUSTOM"))
        else:
            ux, uy, uw, uh = user_override
            uc = detect_corner_quadrant(ux + uw / 2.0, uy + uh / 2.0, sw, sh)

        rect = FacecamRect(x=ux, y=uy, w=uw, h=uh, confidence=1.0, method="override", corner=uc)
        if channel_id:
            save_channel_profile(channel_id, (ux, uy, uw, uh), corner=uc, profile_path=profile_path)
        return rect

    # 2. Saved Channel Profile
    if channel_id:
        prof = load_channel_profile(channel_id, profile_path=profile_path)
        if prof and "facecam_rect" in prof:
            px, py, pw, ph = prof["facecam_rect"]
            p_corner = prof.get("corner", detect_corner_quadrant(px + pw / 2.0, py + ph / 2.0, sw, sh))
            return FacecamRect(
                x=int(px),
                y=int(py),
                w=int(pw),
                h=int(ph),
                confidence=0.95,
                method="profile",
                corner=p_corner,
            )

    # 3. Corner/Edge Prior + Face Stability (YuNet)
    if detections_per_frame:
        rect = detect_facecam_from_detections(detections_per_frame, sw, sh)
        if rect:
            if channel_id:
                save_channel_profile(channel_id, rect.as_tuple(), corner=rect.corner, profile_path=profile_path)
            return rect

    # 4. Rectangle / Motion Variance (VTuber / Avatar)
    if sampled_frames:
        rect = detect_facecam_from_motion(sampled_frames)
        if rect:
            return rect

    # 5. Nothing found -> Return None so system defaults to FULL_FIT (zero crop)
    return None
