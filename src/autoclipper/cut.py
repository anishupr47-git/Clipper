"""Segment extractor module for AutoClipper.

Extracts frame-accurate video clips with speech padding,
re-encoding at constant 30 fps to eliminate subtitle drift and framing jitter.
Governed by PLAN.md §6.9, MODULES.md §2.13, and FIX.md A4.
"""

import logging
from pathlib import Path

from autoclipper.audio_polish import remove_filler_words_from_boundaries, trim_silence_from_words
from autoclipper.models import Candidate, Word
from autoclipper.security.proc import launch_sandboxed
from autoclipper.snapping import snap_to_word_boundaries

logger = logging.getLogger(__name__)


def calculate_cut_bounds(
    candidate: Candidate,
    source_duration: float,
    pad_start: float = 0.15,
    pad_end: float = 0.40,
    words: list[Word] | None = None,
    trim_silence: bool = False,
    remove_fillers: bool = False,
    min_dur: float = 15.0,
) -> tuple[float, float]:
    """Calculate padded cut bounds clamped to [0.0, source_duration], snapped to words if provided."""
    if words:
        start, end = snap_to_word_boundaries(
            candidate.start,
            candidate.end,
            words=words,
            pad_start_s=pad_start,
            pad_end_s=pad_end,
            min_dur=min_dur,
        )
        if remove_fillers:
            start, end, _ = remove_filler_words_from_boundaries(
                start, end, words=words, min_dur=min_dur, pad_start=pad_start, pad_end=pad_end
            )
        if trim_silence:
            start, end = trim_silence_from_words(
                start, end, words=words, min_dur=min_dur, pad_start=pad_start, pad_end=pad_end
            )
        return (max(0.0, start), min(source_duration, end))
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
    source_url: str | None = None,
    words: list[Word] | None = None,
    trim_silence: bool = False,
    remove_fillers: bool = False,
) -> Path:
    """Re-encode candidate moment into intermediate cut_{clip_idx}.mp4 locked to 30 fps.

    Supports surgical download sections for remote streams via yt-dlp, downloading
    only the exact 30-45 second window without pulling the full video file.
    """
    work_path = Path(work_dir).resolve()
    work_path.mkdir(parents=True, exist_ok=True)
    target_file = work_path / f"cut_{clip_idx}.mp4"

    start_t, end_t = calculate_cut_bounds(
        candidate,
        source_duration,
        words=words,
        trim_silence=trim_silence,
        remove_fillers=remove_fillers,
    )
    duration_t = max(0.1, end_t - start_t)

    # Check if this is a remote source stream (URL or placeholder)
    is_remote = bool(source_url) or source_path.name.endswith(".placeholder") or not Path(source_path).is_file()
    temp_raw: Path | None = None

    if is_remote:
        remote_url = source_url or (source_path.read_text(encoding="utf-8").strip() if source_path.is_file() else "")
        if not remote_url:
            raise ValueError(f"Remote cut requested but no valid URL found for {source_path}")

        raw_template = work_path / f"raw_section_{clip_idx}.%(ext)s"
        logger.info("Executing surgical section download for %.1fs - %.1fs...", start_t, end_t)
        # Prioritize AVC1 (H.264) streams over AV1 to prevent libdav1d pipe decode crashes
        format_spec = (
            "bestvideo[vcodec^=avc1][height<=1440]+bestaudio[acodec^=mp4a]/"
            "bestvideo[vcodec^=avc1]+bestaudio/"
            "bestvideo[height<=1440][ext=mp4]+bestaudio[ext=m4a]/"
            "best"
        )
        import sys

        from autoclipper.security.proc import run as safe_run
        from autoclipper.security.url_validator import build_hardened_ytdlp_opts, validate_media_url

        validated_remote = validate_media_url(remote_url)
        _, ytdlp_argv = build_hardened_ytdlp_opts(
            validated_remote.canonical_url,
            output_template=raw_template,
        )
        sep = ytdlp_argv.index("--")
        ytdlp_cmd = [
            sys.executable,
            "-m",
            "yt_dlp",
            *ytdlp_argv[1:sep],
            "-f",
            format_spec,
            "--download-sections",
            f"*{start_t:.3f}-{end_t:.3f}",
            "--force-keyframes-at-cuts",
            "--merge-output-format",
            "mp4",
            *ytdlp_argv[sep:],
        ]

        last_err = None
        for attempt in range(2):
            try:
                proc = safe_run(ytdlp_cmd, timeout=600)
                if proc.returncode != 0:
                    raise RuntimeError(proc.stderr.strip() or f"yt-dlp exited with code {proc.returncode}")
                found = list(work_path.glob(f"raw_section_{clip_idx}.*"))
                if found and found[0].stat().st_size > 0:
                    break
            except Exception as exc:
                last_err = exc
                logger.warning("Surgical download attempt %d failed: %s", attempt + 1, exc)
                import time
                time.sleep(1.0)

        found_raws = list(work_path.glob(f"raw_section_{clip_idx}.*"))
        if not found_raws or found_raws[0].stat().st_size == 0:
            raise FileNotFoundError(f"Surgical cut failed to download section for clip {clip_idx}: {last_err}")
        input_file = found_raws[0]
        temp_raw = input_file
        cut_args = []
    else:
        input_file = Path(source_path).resolve()
        cut_args = ["-ss", f"{start_t:.3f}", "-t", f"{duration_t:.3f}"]

    # Stream-copy first to avoid unnecessary intermediate re-encoding; fall back to re-encode if needed
    copy_cmd = [
        "ffmpeg",
        "-y",
        *cut_args,
        "-i", str(input_file),
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        str(target_file),
    ]
    fallback_cmd = [
        "ffmpeg",
        "-y",
        *cut_args,
        "-i", str(input_file),
        "-vf", "fps=30",
        "-c:v", "libx264",
        "-crf", str(crf),
        "-preset", "veryfast",
        "-c:a", "aac",
        "-b:a", "192k",
        str(target_file),
    ]

    try:
        res = launch_sandboxed(copy_cmd, work_path, timeout=300, cwd=work_path, read_paths=[input_file.parent])
        if res.returncode != 0 or (target_file.is_file() and target_file.stat().st_size == 0):
            logger.debug("Stream-copy cut fallback to re-encode for clip %s", clip_idx)
            res = launch_sandboxed(fallback_cmd, work_path, timeout=300, cwd=work_path, read_paths=[input_file.parent])
            if res.returncode != 0:
                logger.error("FFmpeg cut failed: %s", res.stderr)
                raise RuntimeError(f"FFmpeg cut failed (exit {res.returncode}): {res.stderr}")
    finally:
        if temp_raw and temp_raw.is_file():
            try:
                temp_raw.unlink()
            except Exception:
                pass

    return target_file
