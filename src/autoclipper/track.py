"""Face detection and framing plan generation.

Governed by PLAN.md §6.10, TESTS.md §2.4, and DSA_REFERENCE.md §5.
"""

import logging
from pathlib import Path
from typing import List, Optional

import cv2
import numpy as np

from autoclipper.config import Config
from autoclipper.models import FramePlan

logger = logging.getLogger(__name__)


def is_scene_cut(frame_a: np.ndarray, frame_b: np.ndarray, threshold: float = 0.50) -> bool:
    """Determine if a hard scene cut occurred between two consecutive frames using HSV correlation."""
    if frame_a.shape != frame_b.shape:
        return True

    hsv_a = cv2.cvtColor(frame_a, cv2.COLOR_BGR2HSV)
    hsv_b = cv2.cvtColor(frame_b, cv2.COLOR_BGR2HSV)

    # 3D HSV histogram: 8 bins per channel for fast, illumination-robust correlation
    hist_a = cv2.calcHist([hsv_a], [0, 1, 2], None, [8, 8, 8], [0, 180, 0, 256, 0, 256])
    hist_b = cv2.calcHist([hsv_b], [0, 1, 2], None, [8, 8, 8], [0, 180, 0, 256, 0, 256])

    cv2.normalize(hist_a, hist_a, 0, 1, cv2.NORM_MINMAX)
    cv2.normalize(hist_b, hist_b, 0, 1, cv2.NORM_MINMAX)

    corr = cv2.compareHist(hist_a, hist_b, cv2.HISTCMP_CORREL)
    return bool(corr < threshold)


def apply_mode_hysteresis(modes: list[str], fps: float, min_duration_s: float = 2.0) -> list[str]:
    """Merge framing mode segments shorter than min_duration_s into neighboring segments to eliminate flicker."""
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

        for idx, (m, start, length) in enumerate(runs):
            if length < min_frames:
                target_mode = runs[idx - 1][0] if idx > 0 else runs[idx + 1][0]
                for j in range(start, start + length):
                    res[j] = target_mode
                changed = True
                break

    return res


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

    # Stage 1: Linear Gap Fill (Hold at edges, linear interpolation across gaps)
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

    # Stage 2: Median Filter (k=5 sliding window to reject outlier spikes)
    if n >= k_median:
        pad_w = k_median // 2
        padded = np.pad(filled, pad_w, mode="edge")
        median_filtered = np.empty(n, dtype=np.float64)
        for i in range(n):
            median_filtered[i] = np.median(padded[i : i + k_median])
    else:
        median_filtered = filled.copy()

    # Stage 3: Forward-Backward EMA (Zero-phase smoothing, alpha=0.15)
    # Forward pass
    forward_ema = np.empty(n, dtype=np.float64)
    forward_ema[0] = median_filtered[0]
    for t in range(1, n):
        forward_ema[t] = alpha * median_filtered[t] + (1.0 - alpha) * forward_ema[t - 1]

    # Backward pass
    zero_phase = np.empty(n, dtype=np.float64)
    zero_phase[-1] = forward_ema[-1]
    for t in range(n - 2, -1, -1):
        zero_phase[t] = alpha * forward_ema[t] + (1.0 - alpha) * zero_phase[t + 1]

    # Stage 4 & 5: Dead Zone Filter (+/- 6% crop width) with Smoothstep Easing
    dead_zone = dead_zone_pct * crop_w
    cam_pos = zero_phase[0]
    smoothed = np.empty(n, dtype=np.float64)
    smoothed[0] = cam_pos

    for t in range(1, n):
        diff = zero_phase[t] - cam_pos
        if abs(diff) > dead_zone:
            # Move camera center smoothly when exceeding dead zone
            if diff > 0:
                cam_pos = zero_phase[t] - dead_zone
            else:
                cam_pos = zero_phase[t] + dead_zone
        smoothed[t] = cam_pos

    # Stage 7: Boundary Clamping [0, W - crop_w]
    max_bound = max(0.0, frame_w - crop_w)
    return np.clip(smoothed, 0.0, max_bound)


def smooth_cx(
    samples: np.ndarray,
    crop_w: float,
    frame_w: float,
    scene_cuts: Optional[List[int]] = None,
) -> np.ndarray:
    """Smooth raw horizontal crop coordinates cx across time with deadzone and boundary clamping.

    Governed by PLAN.md §6.10 and DSA_REFERENCE.md §5.
    """
    n = len(samples)
    if n == 0:
        return np.array([], dtype=np.float64)

    if not scene_cuts:
        return _smooth_segment(samples, crop_w=crop_w, frame_w=frame_w)

    # Split and smooth across scene cut boundaries independently
    sorted_cuts = sorted([c for c in set(scene_cuts) if 0 < c < n])
    if not sorted_cuts:
        return _smooth_segment(samples, crop_w=crop_w, frame_w=frame_w)

    boundaries = [0] + sorted_cuts + [n]
    result_segments = []
    for i in range(len(boundaries) - 1):
        seg = samples[boundaries[i] : boundaries[i + 1]]
        smoothed_seg = _smooth_segment(seg, crop_w=crop_w, frame_w=frame_w)
        result_segments.append(smoothed_seg)

    return np.concatenate(result_segments)


def require_biometric_consent(db_path: Path | str | None = None) -> None:
    """Enforce explicit user consent before biometric face tracking (PV1)."""
    from autoclipper import db as db_mod

    conn = db_mod.get_connection(db_path)
    try:
        if not db_mod.has_biometric_consent(conn, "biometric"):
            raise PermissionError("Biometric face tracking requires explicit user consent.")
    finally:
        conn.close()


def plan(cut_path: Path, cfg: Config) -> FramePlan:
    """Generate per-frame framing plan (TRACK, STACK, BLUR) for a cut video.

    Sampled at 6 fps with OpenCV YuNet face detection and interpolated to full 30 fps.
    """
    require_biometric_consent()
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

    # Vertical 9:16 target crop width
    crop_w = min(frame_w, int(round(frame_h * 9.0 / 16.0)))
    default_cx = max(0.0, float((frame_w - crop_w) / 2.0))

    # Sampling step for ~6 fps
    step = max(1, int(round(fps / 6.0)))

    # Locate YuNet ONNX model
    detector = None
    model_candidates = [
        cfg.resolved_assets_dir / "models" / "face_detection_yunet_2023mar.onnx",
        Path("assets/models/face_detection_yunet_2023mar.onnx"),
    ]
    for cand in model_candidates:
        if cand.is_file():
            try:
                # Target downscaled width = 640px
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

            # Scene cut detection
            if prev_frame is not None and is_scene_cut(prev_frame, frame, threshold=0.50):
                scene_cuts.append(sample_idx)

            prev_frame = frame.copy()

            # Face detection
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

            # Framing mode & raw cx
            if num_faces == 1:
                fx, fy, fw, fh = detected_faces[0]
                face_area = fw * fh
                frame_area = frame_w * frame_h
                if face_area / frame_area >= 0.015:
                    mode = "TRACK"
                    face_cx = fx + (fw / 2.0)
                    raw_cx = face_cx - (crop_w / 2.0)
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
        # Fallback if no frames read
        return FramePlan(
            fps=fps,
            mode=["BLUR"] * max(1, total_frames),
            cx=[default_cx] * max(1, total_frames),
            faces=[[] for _ in range(max(1, total_frames))],
        )

    # Apply mode hysteresis
    sample_fps = fps / step
    smoothed_modes = apply_mode_hysteresis(sample_modes, fps=sample_fps, min_duration_s=2.0)

    # Smooth cx coordinates for TRACK mode
    sample_raw_arr = np.array(sample_raw_cx, dtype=np.float64)
    # Set non-TRACK frames to default center or NaN for smooth transition
    for idx, m in enumerate(smoothed_modes):
        if m != "TRACK":
            sample_raw_arr[idx] = default_cx

    smoothed_cx_samples = smooth_cx(
        sample_raw_arr,
        crop_w=float(crop_w),
        frame_w=float(frame_w),
        scene_cuts=scene_cuts,
    )

    # Interpolate from 6 fps samples to full frame timeline (30 fps)
    all_frame_indices = np.arange(total_frames)
    interp_cx = np.interp(all_frame_indices, sample_indices, smoothed_cx_samples)

    # Expand modes to all frames
    full_modes: list[str] = []
    full_faces: list[list[tuple[float, float, float, float]]] = []

    for f_idx in range(total_frames):
        # Nearest sample index
        nearest_sample_idx = min(len(sample_indices) - 1, int(round(f_idx / step)))
        full_modes.append(smoothed_modes[nearest_sample_idx])
        full_faces.append(sample_faces[nearest_sample_idx])

    return FramePlan(
        fps=fps,
        mode=full_modes,
        cx=[float(x) for x in interp_cx],
        faces=full_faces,
    )
