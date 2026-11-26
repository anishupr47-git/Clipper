"""Visual branding and overlays: watermark, dynamic progress bar, and smart cover thumbnail extraction."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import cv2

from autoclipper.security.proc import run

logger = logging.getLogger(__name__)


def build_progress_bar_filter(
    duration: float,
    color: str = "#e50914",
    height: int = 8,
    bottom_margin: int = 0,
) -> str:
    """Generate FFmpeg drawbox filter for an animated progress bar advancing across clip duration.

    Args:
        duration: Clip duration in seconds.
        color: Hex color string (e.g. '#e50914' or 'white@0.8').
        height: Height in pixels of the progress bar.
        bottom_margin: Distance from the bottom frame edge in pixels.

    Returns:
        FFmpeg filter string.
    """
    dur = max(0.1, float(duration))
    # Replace '#' with '0x' or standard name if needed by FFmpeg drawbox
    clean_color = color.strip()
    if clean_color.startswith("#"):
        clean_color = "0x" + clean_color[1:]

    return (
        f"drawbox=x=0:y=ih-{int(height)}-{int(bottom_margin)}:"
        f"w=iw*t/{dur:.3f}:h={int(height)}:color={clean_color}:t=fill"
    )


def get_watermark_coordinates(
    position: str = "top-right",
    margin: int = 30,
) -> str:
    """Compute FFmpeg overlay x:y positioning expression."""
    pos = position.lower().strip()
    if pos in ("top-left", "tl"):
        return f"{margin}:{margin}"
    elif pos in ("bottom-left", "bl"):
        return f"{margin}:main_h-overlay_h-{margin}"
    elif pos in ("bottom-right", "br"):
        return f"main_w-overlay_w-{margin}:main_h-overlay_h-{margin}"
    elif pos in ("center", "middle"):
        return "(main_w-overlay_w)/2:(main_h-overlay_h)/2"
    else:  # default top-right
        return f"main_w-overlay_w-{margin}:{margin}"


def build_watermark_filter_chain(
    input_label: str,
    watermark_idx: int,
    output_label: str,
    position: str = "top-right",
    opacity: float = 0.85,
    scale: float = 0.15,
    target_w: int = 1080,
    margin: int = 30,
) -> str:
    """Format FFmpeg filter complex expression to scale, adjust opacity, and overlay a watermark logo.

    Args:
        input_label: Upstream video stream label (e.g. 'curr').
        watermark_idx: FFmpeg input index for the watermark file.
        output_label: Resulting video stream label (e.g. 'v_wm').
        position: 'top-right', 'top-left', 'bottom-right', 'bottom-left', or 'center'.
        opacity: Opacity from 0.0 (transparent) to 1.0 (opaque).
        scale: Watermark width relative to target_w (default 0.15 = 15%).
        target_w: Target video width in pixels.
        margin: Padding in pixels from video boundary.
    """
    wm_w = max(32, int(target_w * max(0.01, min(1.0, scale))))
    op = max(0.0, min(1.0, opacity))
    coords = get_watermark_coordinates(position=position, margin=margin)

    wm_prep = f"[{watermark_idx}:v]scale={wm_w}:-1"
    if op < 0.99:
        wm_prep += f",format=rgba,colorchannelmixer=aa={op:.2f}"
    wm_prep += f"[wm_scaled_{watermark_idx}]"

    overlay_expr = f"[{input_label}][wm_scaled_{watermark_idx}]overlay={coords}[{output_label}]"
    return f"{wm_prep}; {overlay_expr}"


def extract_cover_thumbnail(
    video_path: Path | str,
    out_path: Path | str,
    num_samples: int = 15,
) -> Path:
    """Extract the sharpest, highest-clarity frame from a clip using Laplacian variance as a cover thumbnail.

    Args:
        video_path: Path to input MP4 video.
        out_path: Path to write the resulting JPG thumbnail.
        num_samples: Number of candidate frames to evaluate across the video.

    Returns:
        Path to the saved thumbnail image.
    """
    v_path = Path(video_path).resolve()
    target_out = Path(out_path).resolve()
    target_out.parent.mkdir(parents=True, exist_ok=True)

    if not v_path.is_file():
        raise FileNotFoundError(f"Video file not found: {v_path}")

    best_frame: Any = None
    best_score: float = -1.0

    try:
        cap = cv2.VideoCapture(str(v_path))
        if cap.isOpened():
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

            if total_frames > 10:
                # Sample frames from 10% to 90% of duration to avoid transition cuts/black frames
                start_frame = int(total_frames * 0.10)
                end_frame = int(total_frames * 0.90)
                step = max(1, (end_frame - start_frame) // max(1, num_samples))
                frame_indices = list(range(start_frame, end_frame, step))[:num_samples]

                for f_idx in frame_indices:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, f_idx)
                    ret, frame = cap.read()
                    if not ret or frame is None:
                        continue

                    # Convert to grayscale and measure sharpness via Laplacian variance
                    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    var_laplacian = cv2.Laplacian(gray, cv2.CV_64F).var()

                    if var_laplacian > best_score:
                        best_score = var_laplacian
                        best_frame = frame
            cap.release()
    except Exception as exc:
        logger.warning("OpenCV thumbnail extraction failed for %s: %s", v_path, exc)

    if best_frame is not None and best_score >= 0:
        cv2.imwrite(str(target_out), best_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
        logger.debug("Saved sharpest cover thumbnail (%s, score=%.1f) to %s", v_path.name, best_score, target_out)
        return target_out

    # Fallback to FFmpeg single-frame capture at 25% timestamp
    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-ss", "1.0",
            "-i", str(v_path),
            "-frames:v", "1",
            "-q:v", "2",
            str(target_out),
        ]
        res = run(cmd, timeout=30)
        if res.returncode == 0 and target_out.is_file():
            return target_out
    except Exception as exc:
        logger.warning("FFmpeg thumbnail extraction fallback failed: %s", exc)

    return target_out
