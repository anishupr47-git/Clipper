"""Segment extractor module for AutoClipper.

Extracts frame-accurate video clips with speech padding,
re-encoding at constant 30 fps to eliminate subtitle drift and framing jitter.
Governed by PLAN.md §6.9, MODULES.md §2.13, and FIX.md A4.
"""

import logging
from pathlib import Path
from autoclipper.models import Candidate
from autoclipper.safety import run

logger = logging.getLogger(__name__)


def calculate_cut_bounds(
    candidate: Candidate,
    source_duration: float,
    pad_start: float = 0.15,
    pad_end: float = 0.40,
) -> tuple[float, float]:
    """Calculate padded cut bounds clamped to [0.0, source_duration]."""
    start = max(0.0, candidate.start - pad_start)
    end = min(source_duration, candidate.end + pad_end)
    return (start, end)


def cut_segment(
    source_path: Path,
    work_dir: Path,
    candidate: Candidate,
    clip_idx: int,
    source_duration: float,
    crf: int = 12,
) -> Path:
    """Re-encode candidate moment into intermediate cut_{clip_idx}.mp4 locked to 30 fps."""
    work_path = Path(work_dir).resolve()
    work_path.mkdir(parents=True, exist_ok=True)
    target_file = work_path / f"cut_{clip_idx}.mp4"

    start_t, end_t = calculate_cut_bounds(candidate, source_duration)
    duration_t = max(0.1, end_t - start_t)

    cmd = [
        "ffmpeg",
        "-y",
        "-ss", f"{start_t:.3f}",
        "-i", str(Path(source_path).resolve()),
        "-t", f"{duration_t:.3f}",
        "-vf", "fps=30",
        "-c:v", "libx264",
        "-crf", str(crf),
        "-preset", "veryfast",
        "-c:a", "aac",
        "-b:a", "192k",
        str(target_file),
    ]

    res = run(cmd, timeout=300, cwd=work_path)
    if res.returncode != 0:
        logger.error("FFmpeg cut failed: %s", res.stderr)
        raise RuntimeError(f"FFmpeg cut failed (exit {res.returncode}): {res.stderr}")

    return target_file
