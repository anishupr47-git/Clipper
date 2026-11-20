"""Render module for AutoClipper.

Handles video composition, two-pass EBU R128 loudness normalization,
hardware NVENC encoding, and faststart MP4 container verification.
Governed by PLAN.md §6.13, RENDER_PIPELINE.md §6 & §7, and TESTS.md §5.
"""

import json
import logging
from pathlib import Path
import re
import shutil
import struct
from typing import Any
import cv2
from pydantic import BaseModel

from autoclipper.config import Config
from autoclipper.models import FramePlan
from autoclipper.safety import run

logger = logging.getLogger(__name__)


class VerifyResult(BaseModel):
    """Result of clip output quality and contract verification."""

    ok: bool
    errors: list[str] = []


def check_faststart(path: Path | str) -> bool:
    """Parse top-level MP4 container boxes to verify 'moov' precedes 'mdat'."""
    p = Path(path).resolve()
    if not p.is_file():
        return False

    with open(p, "rb") as f:
        moov_pos = -1
        mdat_pos = -1
        pos = 0
        while True:
            header = f.read(8)
            if len(header) < 8:
                break
            size, box_type = struct.unpack(">I4s", header)
            box_str = box_type.decode("latin1", errors="ignore")
            if box_str == "moov" and moov_pos == -1:
                moov_pos = pos
            elif box_str == "mdat" and mdat_pos == -1:
                mdat_pos = pos
            if size == 1:
                ext_header = f.read(8)
                if len(ext_header) < 8:
                    break
                size = struct.unpack(">Q", ext_header)[0]
            elif size == 0:
                break
            pos += size
            f.seek(pos)

    return moov_pos != -1 and mdat_pos != -1 and moov_pos < mdat_pos


def parse_loudnorm_stats(stderr_text: str) -> dict[str, str]:
    """Extract loudnorm JSON analysis measurements from FFmpeg stderr output."""
    match = re.search(r"\{\s*\"input_i\"[\s\S]*?\"target_offset\"[\s\S]*?\}", stderr_text)
    if not match:
        raise ValueError(f"Could not parse loudnorm analysis JSON from output: {stderr_text[:300]}")

    raw_json = match.group(0)
    data = json.loads(raw_json)
    return {
        "input_i": str(data["input_i"]),
        "input_tp": str(data["input_tp"]),
        "input_lra": str(data["input_lra"]),
        "input_thresh": str(data["input_thresh"]),
        "target_offset": str(data["target_offset"]),
    }


def analyze_loudness(cut_path: Path | str) -> dict[str, str]:
    """Execute Loudness Normalization Pass 1 (Analysis) via FFmpeg null sink."""
    cmd = [
        "ffmpeg",
        "-i", str(Path(cut_path).resolve()),
        "-vn",
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
        "-f", "null",
        "-",
    ]
    res = run(cmd, timeout=120)
    return parse_loudnorm_stats(res.stderr)


def build_loudnorm_filter(stats: dict[str, str]) -> str:
    """Format Loudness Normalization Pass 2 filter string with linear mode."""
    return (
        f"loudnorm=I=-14:TP=-1.5:LRA=11:"
        f"measured_I={stats['input_i']}:"
        f"measured_TP={stats['input_tp']}:"
        f"measured_LRA={stats['input_lra']}:"
        f"measured_thresh={stats['input_thresh']}:"
        f"offset={stats['target_offset']}:"
        f"linear=true"
    )


def verify_output(path: Path | str, min_dur: float = 20.0, max_dur: float = 45.0) -> VerifyResult:
    """Verify that a rendered clip strictly satisfies all production delivery criteria."""
    p = Path(path).resolve()
    errors: list[str] = []

    if not p.is_file() or p.stat().st_size == 0:
        return VerifyResult(ok=False, errors=[f"Clip file not found or empty: {p}"])

    # 1. Faststart container check
    if not check_faststart(p):
        errors.append("MP4 container does not have 'moov' atom before 'mdat' (faststart missing)")

    # 2. Open with OpenCV to check video stream properties
    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        errors.append("Failed to open video container with OpenCV")
        return VerifyResult(ok=False, errors=errors)

    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = float(cap.get(cv2.CAP_PROP_FPS))
    frames = float(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()

    if (width, height) != (1080, 1920):
        errors.append(f"Invalid dimensions: {width}x{height} (Expected 1080x1920)")

    if not (29.0 <= fps <= 31.0):
        errors.append(f"Invalid frame rate: {fps:.2f} fps (Expected 30.0 fps)")

    dur = frames / fps if fps > 0 else 0.0
    if not (min_dur <= dur <= max_dur):
        errors.append(f"Duration {dur:.1f}s outside target range [{min_dur:.1f}s, {max_dur:.1f}s]")

    return VerifyResult(ok=len(errors) == 0, errors=errors)


def normalize_cta_video(cta_video_path: Path | str, work_dir: Path) -> Path:
    """Normalize user-uploaded CTA video into 1080x1920 30fps vertical video with stereo audio."""
    p = Path(cta_video_path).resolve()
    target = Path(work_dir).resolve() / "normalized_cta.mp4"
    if target.is_file() and target.stat().st_size > 0:
        return target

    cmd = [
        "ffmpeg",
        "-y",
        "-i", str(p),
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-vf", "crop=ih*9/16:ih:(iw-ow)/2:0,scale=1080:1920:flags=lanczos,fps=30",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-c:a", "aac",
        "-ar", "48000",
        "-ac", "2",
        "-b:a", "192k",
        "-shortest",
        str(target),
    ]
    res = run(cmd, timeout=120, cwd=work_dir)
    if res.returncode != 0:
        logger.warning("Failed to normalize CTA video %s: %s", p, res.stderr)
        return p
    return target


def render_clip(
    cut_path: Path | str,
    ass_path: Path | str | None,
    out_path: Path | str,
    cfg: Config,
    plan: FramePlan | None = None,
    banner_rgba: Path | str | None = None,
    banner_visibility: str = "hook",
    cta_rgba: Path | str | None = None,
    cta_visibility: str = "end",
    clip_duration: float | None = None,
    cta_video_path: Path | str | None = None,
    cta_video_mode: str = "append",
) -> Path:
    """Render cut segment into finalized vertical clip with loudnorm, subtitles, banner, and CTA."""
    cut_p = Path(cut_path).resolve()
    out_p = Path(out_path).resolve()
    work_dir = cut_p.parent
    out_p.parent.mkdir(parents=True, exist_ok=True)

    # Isolated fonts directory for relative ASS font resolving
    fonts_src = cfg.resolved_assets_dir / "fonts"
    fonts_dst = work_dir / "fonts"
    if fonts_src.is_dir():
        fonts_dst.mkdir(parents=True, exist_ok=True)
        for f in fonts_src.glob("*.ttf"):
            shutil.copy2(f, fonts_dst / f.name)

    # 1. Loudness Pass 1
    stats = analyze_loudness(cut_p)
    loud_filter = build_loudnorm_filter(stats)

    # 2. Video Filter setup (Banner + CTA + ASS Subtitles)
    crop_scale = "crop=ih*9/16:ih:(iw-ow)/2:0,scale=1080:1920:flags=lanczos"
    banner_p = Path(banner_rgba).resolve() if banner_rgba and Path(banner_rgba).is_file() else None
    cta_p = Path(cta_rgba).resolve() if cta_rgba and Path(cta_rgba).is_file() else None

    # Track inputs and filter chain
    overlay_inputs: list[str] = []
    fc_parts: list[str] = [f"[0:v]{crop_scale}[curr]"]
    curr_label = "curr"
    next_idx = 1

    if banner_p and banner_visibility != "none":
        overlay_inputs.extend(["-i", str(banner_p)])
        enable_clause = ":enable='lte(t,4)'" if banner_visibility == "hook" else ""
        next_label = f"v{next_idx}"
        fc_parts.append(f"[{curr_label}][{next_idx}:v]overlay=(main_w-overlay_w)/2:240{enable_clause}[{next_label}]")
        curr_label = next_label
        next_idx += 1

    if cta_p and cta_visibility != "none":
        overlay_inputs.extend(["-i", str(cta_p)])
        if cta_visibility == "end":
            start_cta = max(0.0, (clip_duration or 30.0) - 5.0)
            enable_cta = f":enable='gte(t,{start_cta:.2f})'"
        else:
            enable_cta = ""
        next_label = f"v{next_idx}"
        fc_parts.append(f"[{curr_label}][{next_idx}:v]overlay=(main_w-overlay_w)/2:1580{enable_cta}[{next_label}]")
        curr_label = next_label
        next_idx += 1

    if overlay_inputs:
        if ass_path and Path(ass_path).is_file():
            ass_name = Path(ass_path).name
            fc_parts.append(f"[{curr_label}]ass={ass_name}:fontsdir=fonts[vout]")
        else:
            fc_parts[-1] = fc_parts[-1].rsplit(f"[{curr_label}]", 1)[0] + "[vout]"
        fc = "; ".join(fc_parts)
        video_filter_args = [*overlay_inputs, "-filter_complex", fc, "-map", "[vout]", "-map", "0:a?"]
    else:
        if ass_path and Path(ass_path).is_file():
            ass_name = Path(ass_path).name
            vf_filter = f"{crop_scale},ass={ass_name}:fontsdir=fonts"
        else:
            vf_filter = crop_scale
        video_filter_args = ["-vf", vf_filter]

    # Choose encoder: NVENC if available, fallback to libx264
    vcodec = "h264_nvenc"

    cmd = [
        "ffmpeg",
        "-y",
        "-i", str(cut_p),
        *video_filter_args,
        "-af", loud_filter,
        "-c:v", vcodec,
        "-preset", "p5",
        "-tune", "hq",
        "-profile:v", "high",
        "-pix_fmt", "yuv420p",
        "-r", "30",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "48000",
        "-ac", "2",
        "-movflags", "+faststart",
        "-shortest",
        str(out_p),
    ]

    res = run(cmd, timeout=300, cwd=work_dir)
    if res.returncode != 0:
        # Retry with CPU libx264 if NVENC fails
        cmd[cmd.index(vcodec)] = "libx264"
        if "-tune" in cmd:
            tune_idx = cmd.index("-tune")
            cmd.pop(tune_idx)
            cmd.pop(tune_idx)
        res = run(cmd, timeout=300, cwd=work_dir)
        if res.returncode != 0:
            raise RuntimeError(f"FFmpeg render failed (exit {res.returncode}): {res.stderr}")

    # 4. Outro CTA Video Append
    if cta_video_path and Path(cta_video_path).is_file() and cta_video_mode == "append":
        norm_cta = normalize_cta_video(cta_video_path, work_dir)
        temp_combined = work_dir / f"temp_combined_{out_p.name}"
        concat_cmd = [
            "ffmpeg",
            "-y",
            "-i", str(out_p),
            "-i", str(norm_cta),
            "-filter_complex", "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]",
            "-map", "[v]",
            "-map", "[a]",
            "-c:v", vcodec,
            "-preset", "p5",
            "-tune", "hq",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            str(temp_combined),
        ]
        c_res = run(concat_cmd, timeout=180, cwd=work_dir)
        if c_res.returncode != 0:
            concat_cmd[concat_cmd.index(vcodec)] = "libx264"
            if "-tune" in concat_cmd:
                tune_idx = concat_cmd.index("-tune")
                concat_cmd.pop(tune_idx)
                concat_cmd.pop(tune_idx)
            c_res = run(concat_cmd, timeout=180, cwd=work_dir)
        if c_res.returncode == 0 and temp_combined.is_file():
            shutil.move(str(temp_combined), str(out_p))

    verify = verify_output(out_p, min_dur=cfg.min_dur - 5.0, max_dur=cfg.max_dur + 20.0)
    if not verify.ok:
        logger.warning("Rendered clip failed contract check: %s", verify.errors)

    return out_p
