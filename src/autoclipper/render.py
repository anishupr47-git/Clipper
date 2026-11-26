"""Render module for AutoClipper.

Handles video composition, two-pass EBU R128 loudness normalization,
hardware NVENC encoding, and faststart MP4 container verification.
Governed by PLAN.md §6.13, RENDER_PIPELINE.md §6 & §7, and TESTS.md §5.
"""

import json
import logging
import os
import re
import shutil
import struct
from pathlib import Path
from typing import Any

import cv2
from pydantic import BaseModel

from autoclipper.audio_polish import build_audio_polish_filters
from autoclipper.config import Config
from autoclipper.encoders import BaseVideoEncoder, get_encoder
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


ASPECT_RATIO_PRESETS = {
    "9:16": {"width": 1080, "height": 1920, "name": "Vertical (Shorts / Reels / TikTok)"},
    "16:9": {"width": 1920, "height": 1080, "name": "Widescreen (YouTube Standard / X)"},
    "1:1": {"width": 1080, "height": 1080, "name": "Square (Instagram / X Feed)"},
    "4:5": {"width": 1080, "height": 1350, "name": "Portrait (Instagram Post)"},
}


def verify_output(
    path: Path | str,
    min_dur: float = 20.0,
    max_dur: float = 45.0,
    target_dim: tuple[int, int] = (1080, 1920),
) -> VerifyResult:
    """Verify that a rendered clip strictly satisfies production delivery criteria."""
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

    if (width, height) != target_dim:
        errors.append(f"Invalid dimensions: {width}x{height} (Expected {target_dim[0]}x{target_dim[1]})")

    if not (29.0 <= fps <= 31.0):
        errors.append(f"Invalid frame rate: {fps:.2f} fps (Expected 30.0 fps)")

    dur = frames / fps if fps > 0 else 0.0
    if not (min_dur <= dur <= max_dur):
        errors.append(f"Duration {dur:.1f}s outside target range [{min_dur:.1f}s, {max_dur:.1f}s]")

    return VerifyResult(ok=len(errors) == 0, errors=errors)


def _media_has_audio(path: Path | str) -> bool:
    """Probe whether a media file contains at least one audio stream."""
    p = Path(path).resolve()
    if not p.is_file():
        return False
    try:
        res = run(
            [
                "ffprobe",
                "-v", "error",
                "-select_streams", "a",
                "-show_entries", "stream=codec_type",
                "-of", "csv=p=0",
                str(p),
            ],
            timeout=15,
        )
        return res.returncode == 0 and bool(res.stdout and res.stdout.strip())
    except Exception:
        return False


def cta_cache_path(work_dir: Path, cta_video_path: Path | str, tw: int, th: int) -> Path:
    """Return content-addressed normalized CTA cache path keyed by source SHA-256 prefix."""
    import hashlib

    p = Path(cta_video_path).resolve()
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return Path(work_dir).resolve() / f"normalized_cta_{h.hexdigest()[:12]}_{tw}x{th}.mp4"


def normalize_cta_video(
    cta_video_path: Path | str,
    work_dir: Path,
    aspect_ratio: str = "9:16",
) -> Path:
    """Normalize user-uploaded CTA video into target resolution 30fps video with stereo audio."""
    p = Path(cta_video_path).resolve()
    target_cfg = ASPECT_RATIO_PRESETS.get(aspect_ratio, ASPECT_RATIO_PRESETS["9:16"])
    tw, th = target_cfg["width"], target_cfg["height"]
    target = cta_cache_path(Path(work_dir), p, tw, th)
    if target.is_file() and target.stat().st_size > 0:
        return target

    if aspect_ratio == "16:9":
        crop_scale = f"scale={tw}:{th}:force_original_aspect_ratio=decrease,pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p,fps=30"
    else:
        crop_scale = f"scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th}:(iw-ow)/2:(ih-oh)/2,setsar=1,format=yuv420p,fps=30"

    has_audio = _media_has_audio(p)
    if has_audio:
        cmd = [
            "ffmpeg",
            "-y",
            "-i", str(p),
            "-vf", crop_scale,
            "-af", "aresample=48000",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-c:a", "aac",
            "-ar", "48000",
            "-ac", "2",
            "-b:a", "192k",
            str(target),
        ]
    else:
        cmd = [
            "ffmpeg",
            "-y",
            "-i", str(p),
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
            "-vf", crop_scale,
            "-map", "0:v:0",
            "-map", "1:a:0",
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


def _build_filter_complex(
    aspect_ratio: str,
    target_w: int,
    target_h: int,
    has_stacked_cta: bool,
    cta_video_path: Path | str | None,
    banner_rgba: Path | str | None,
    banner_visibility: str,
    cta_rgba: Path | str | None,
    cta_visibility: str,
    clip_duration: float,
    ass_path: Path | str | None,
    watermark_path: Path | str | None = None,
    watermark_position: str = "top-right",
    watermark_opacity: float = 0.85,
    watermark_scale: float = 0.15,
    progress_bar: bool = False,
    progress_bar_color: str = "#e50914",
    progress_bar_height: int = 8,
    crop_center_x: float | None = None,
    zoom_intensity: str = "off",
    zoom_cues: Any = None,
    streamer_config: Any | None = None,
    in_w: int = 1920,
    in_h: int = 1080,
) -> tuple[list[str], str]:
    """Assemble FFmpeg filter_complex graph adapting to aspect ratio and overlay layers."""
    extra_inputs: list[str] = []
    fc_parts: list[str] = []
    curr_label = "curr"
    next_idx = 1

    # Format horizontal crop center expression
    if crop_center_x is not None:
        if 0.0 <= crop_center_x <= 1.0:
            cx_expr = f"min(max(0\\,iw*{crop_center_x:.4f}-ow/2)\\,iw-ow)"
        else:
            cx_expr = f"min(max(0\\,{crop_center_x:.1f}-ow/2)\\,iw-ow)"
    else:
        cx_expr = "(iw-ow)/2"

    # Always reserve input index 1 for stacked CTA video when active so audio mix knows exact index 1.
    cta_input_idx: int | None = None
    if has_stacked_cta and cta_video_path:
        cta_v_p = Path(cta_video_path).resolve()
        extra_inputs.extend(["-stream_loop", "-1", "-i", str(cta_v_p)])
        cta_input_idx = next_idx
        next_idx += 1

    # Detect whether streamer_config represents FULL_FIT (16:9 centered with blurred top/bottom margins)
    is_full_fit_cfg = False
    if streamer_config is not None:
        if isinstance(streamer_config, dict):
            panels_cfg = streamer_config.get("panels", [])
            is_full_fit_cfg = len(panels_cfg) == 1 and str(panels_cfg[0].get("fit", "")).lower() == "contain"
        else:
            st_layout = getattr(streamer_config, "layout", None)
            is_full_fit_cfg = st_layout in ("FULL_FIT", "full_fit") or getattr(st_layout, "value", None) == "full_fit"

    if streamer_config is not None:
        from autoclipper.framing import build_full_fit_filtergraph
        from autoclipper.streamer_framing import StreamerLayout, build_streamer_filtergraph

        if (isinstance(streamer_config, dict) and "panels" in streamer_config) or hasattr(streamer_config, "panels"):
            from autoclipper.panel_model import build_graph as build_panel_graph

            if isinstance(streamer_config, dict):
                p_list = streamer_config.get("panels", [])
                bd = streamer_config.get("backdrop", {})
                bd_type = bd.get("type", "blur") if isinstance(bd, dict) else str(bd)
                solid_color = bd.get("color", "000000").lstrip("#") if isinstance(bd, dict) else "000000"
            else:
                p_list = getattr(streamer_config, "panels", [])
                bd_type = getattr(streamer_config, "backdrop", "blur")
                solid_color = "000000"

            base_graph, _ = build_panel_graph(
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
            fc_parts.append(base_graph)
        else:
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
                )
                base_graph = base_graph.rstrip()
                if base_graph.endswith("[out]"):
                    base_graph = base_graph[:-5] + f"[{curr_label}]"
                fc_parts.append(base_graph)
            else:
                base_graph = build_streamer_filtergraph(streamer_config, in_w=in_w, in_h=in_h, out_w=target_w, out_h=target_h)
                base_graph = base_graph.rstrip()
                if base_graph.endswith("[v]"):
                    base_graph = base_graph[:-3] + f"[{curr_label}]"
                fc_parts.append(base_graph)
    elif has_stacked_cta and cta_input_idx is not None:
        if aspect_ratio == "9:16":
            top_filter = f"crop=min(iw\\,ih):min(iw\\,ih):{cx_expr}:(ih-oh)/2,scale=1080:1080:flags=lanczos,setsar=1"
            bot_filter = "scale=1080:840:force_original_aspect_ratio=increase,crop=1080:840:(iw-ow)/2:(ih-oh)/2,setsar=1"
            fc_parts.append(
                f"[0:v]{top_filter}[top_v]; "
                f"[{cta_input_idx}:v]{bot_filter}[cta_v]; "
                f"[top_v][cta_v]vstack=inputs=2[{curr_label}]"
            )
        elif aspect_ratio == "4:5":
            top_filter = f"crop=min(iw\\,ih*4/3):min(iw*3/4\\,ih):{cx_expr}:(ih-oh)/2,scale=1080:810:flags=lanczos,setsar=1"
            bot_filter = "scale=1080:540:force_original_aspect_ratio=increase,crop=1080:540:(iw-ow)/2:(ih-oh)/2,setsar=1"
            fc_parts.append(
                f"[0:v]{top_filter}[top_v]; "
                f"[{cta_input_idx}:v]{bot_filter}[cta_v]; "
                f"[top_v][cta_v]vstack=inputs=2[{curr_label}]"
            )
        elif aspect_ratio == "1:1":
            top_filter = f"crop=min(iw\\,ih):min(iw\\,ih):{cx_expr}:(ih-oh)/2,scale=1080:640:force_original_aspect_ratio=decrease,pad=1080:640:(ow-iw)/2:(oh-ih)/2:black,setsar=1"
            bot_filter = "scale=1080:440:force_original_aspect_ratio=increase,crop=1080:440:(iw-ow)/2:(ih-oh)/2,setsar=1"
            fc_parts.append(
                f"[0:v]{top_filter}[top_v]; "
                f"[{cta_input_idx}:v]{bot_filter}[cta_v]; "
                f"[top_v][cta_v]vstack=inputs=2[{curr_label}]"
            )
        else:  # 16:9 widescreen PiP CTA
            fc_parts.append(
                f"[0:v]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1[base_v]; "
                f"[{cta_input_idx}:v]scale=480:270:force_original_aspect_ratio=increase,crop=480:270:(iw-ow)/2:(ih-oh)/2,setsar=1[cta_v]; "
                f"[base_v][cta_v]overlay=main_w-overlay_w-40:main_h-overlay_h-40:shortest=1[{curr_label}]"
            )
    else:
        # Check if auto punch-in / zoom is active (Task 3.7)
        z_cues = []
        if zoom_intensity and zoom_intensity != "off":
            from autoclipper.zoom import build_zoom_crop_filter, detect_zoom_cues

            z_cues = zoom_cues if zoom_cues is not None else detect_zoom_cues(None, clip_duration, intensity=zoom_intensity)

        if z_cues:
            from autoclipper.zoom import build_zoom_crop_filter

            z_filter = build_zoom_crop_filter(z_cues, aspect_ratio=aspect_ratio, crop_center_x=crop_center_x)
            crop_scale = f"{z_filter},scale={target_w}:{target_h}:flags=lanczos"
        elif aspect_ratio == "16:9":
            crop_scale = f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:black"
        elif aspect_ratio == "1:1":
            crop_scale = f"crop=min(iw\\,ih):min(iw\\,ih):{cx_expr}:(ih-oh)/2,scale={target_w}:{target_h}:flags=lanczos"
        elif aspect_ratio == "4:5":
            crop_scale = f"crop=ih*4/5:ih:{cx_expr}:0,scale={target_w}:{target_h}:flags=lanczos"
        else:
            crop_scale = f"crop=ih*9/16:ih:{cx_expr}:0,scale={target_w}:{target_h}:flags=lanczos"
        fc_parts.append(f"[0:v]{crop_scale}[{curr_label}]")

    # Composite stacked CTA video even when streamer_config (FULL_FIT / DUAL_STACK / full-screen manual crop) is active!
    if streamer_config is not None and has_stacked_cta and cta_input_idx is not None:
        stacked_label = "curr_cta_vid"
        if aspect_ratio == "16:9":
            fc_parts.append(
                f"[{cta_input_idx}:v]scale=480:270:force_original_aspect_ratio=increase,crop=480:270:(iw-ow)/2:(ih-oh)/2,setsar=1[cta_v]; "
                f"[{curr_label}][cta_v]overlay=main_w-overlay_w-40:main_h-overlay_h-40:shortest=1[{stacked_label}]"
            )
        elif is_full_fit_cfg:
            # FULL_FIT leaves bottom blurred padding free below the uncropped 16:9 panel (y=1220..1828 on 9:16)
            cta_w = target_w
            cta_h = 608 if aspect_ratio == "9:16" else (460 if aspect_ratio == "4:5" else 360)
            cta_y = target_h - cta_h - (92 if aspect_ratio == "9:16" else 40)
            fc_parts.append(
                f"[{cta_input_idx}:v]scale={cta_w}:{cta_h}:force_original_aspect_ratio=increase,crop={cta_w}:{cta_h}:(iw-ow)/2:(ih-oh)/2,setsar=1[cta_v]; "
                f"[{curr_label}][cta_v]overlay=0:{cta_y}:shortest=1[{stacked_label}]"
            )
        else:
            # Full-screen cover / dual-stack: reserve top section for full video and stack CTA video cleanly underneath
            top_h = int(round(target_h * 0.625 / 2.0) * 2)  # 1200 on 1920, 844 on 1350
            bot_h = target_h - top_h
            fc_parts.append(
                f"[{curr_label}]scale={target_w}:{top_h}:force_original_aspect_ratio=increase,crop={target_w}:{top_h}:(iw-ow)/2:(ih-oh)/4,setsar=1[top_v]; "
                f"[{cta_input_idx}:v]scale={target_w}:{bot_h}:force_original_aspect_ratio=increase,crop={target_w}:{bot_h}:(iw-ow)/2:(ih-oh)/2,setsar=1[cta_v]; "
                f"[top_v][cta_v]vstack=inputs=2[{stacked_label}]"
            )
        curr_label = stacked_label

    banner_p = Path(banner_rgba).resolve() if banner_rgba and Path(banner_rgba).is_file() else None
    cta_p = Path(cta_rgba).resolve() if cta_rgba and Path(cta_rgba).is_file() else None

    if banner_p and banner_visibility != "none":
        extra_inputs.extend(["-i", str(banner_p)])
        enable_clause = ":enable='lte(t,4)'" if banner_visibility == "hook" else ""
        next_label = f"v{next_idx}"
        b_y = 120 if has_stacked_cta else (60 if aspect_ratio == "16:9" else (100 if aspect_ratio == "1:1" else 240))
        fc_parts.append(f"[{curr_label}][{next_idx}:v]overlay=(main_w-overlay_w)/2:{b_y}{enable_clause}[{next_label}]")
        curr_label = next_label
        next_idx += 1

    if cta_p and cta_visibility != "none":
        extra_inputs.extend(["-i", str(cta_p)])
        enable_cta = f":enable='gte(t,{max(0.0, clip_duration - 5.0):.2f})'" if cta_visibility == "end" else ""
        next_label = f"v{next_idx}"
        c_y = int(target_h * 0.82)
        fc_parts.append(f"[{curr_label}][{next_idx}:v]overlay=(main_w-overlay_w)/2:{c_y}{enable_cta}[{next_label}]")
        curr_label = next_label
        next_idx += 1

    # Watermark overlay (Task 3.5)
    wm_p = Path(watermark_path).resolve() if watermark_path and Path(watermark_path).is_file() else None
    if wm_p:
        from autoclipper.overlays import build_watermark_filter_chain

        extra_inputs.extend(["-i", str(wm_p)])
        next_label = f"v{next_idx}"
        wm_chain = build_watermark_filter_chain(
            input_label=curr_label,
            watermark_idx=next_idx,
            output_label=next_label,
            position=watermark_position,
            opacity=watermark_opacity,
            scale=watermark_scale,
            target_w=target_w,
        )
        fc_parts.append(wm_chain)
        curr_label = next_label
        next_idx += 1

    # Progress bar overlay (Task 3.5)
    if progress_bar:
        from autoclipper.overlays import build_progress_bar_filter

        pb_filter = build_progress_bar_filter(
            duration=clip_duration,
            color=progress_bar_color,
            height=progress_bar_height,
        )
        next_label = "v_pb"
        fc_parts.append(f"[{curr_label}]{pb_filter}[{next_label}]")
        curr_label = next_label

    if ass_path and Path(ass_path).is_file():
        ass_name = Path(ass_path).name
        fc_parts.append(f"[{curr_label}]ass={ass_name}:fontsdir=fonts[vout]")
    else:
        fc_parts.append(f"[{curr_label}]null[vout]")

    return extra_inputs, "; ".join(fc_parts)


def _make_libx264_fallback_cmd(cmd: list[str], hw_codec: str) -> list[str]:
    """Convert a hardware FFmpeg encoding command into a portable libx264 software command."""
    fallback_cmd = list(cmd)
    if "-c:v" in fallback_cmd:
        idx = fallback_cmd.index("-c:v")
        if idx + 1 < len(fallback_cmd):
            fallback_cmd[idx + 1] = "libx264"
    elif hw_codec in fallback_cmd:
        fallback_cmd[fallback_cmd.index(hw_codec)] = "libx264"

    for flag in ["-tune", "-quality", "-b:v"]:
        while flag in fallback_cmd:
            f_idx = fallback_cmd.index(flag)
            fallback_cmd.pop(f_idx)
            if f_idx < len(fallback_cmd):
                fallback_cmd.pop(f_idx)

    if "-preset" in fallback_cmd:
        p_idx = fallback_cmd.index("-preset")
        if p_idx + 1 < len(fallback_cmd):
            fallback_cmd[p_idx + 1] = "veryfast"
    else:
        fallback_cmd.insert(-1, "-preset")
        fallback_cmd.insert(-1, "veryfast")

    if "-crf" not in fallback_cmd:
        fallback_cmd.insert(-1, "-crf")
        fallback_cmd.insert(-1, "18")

    if "-pix_fmt" in fallback_cmd:
        pf_idx = fallback_cmd.index("-pix_fmt")
        if pf_idx + 1 < len(fallback_cmd):
            fallback_cmd[pf_idx + 1] = "yuv420p"
    else:
        fallback_cmd.insert(-1, "-pix_fmt")
        fallback_cmd.insert(-1, "yuv420p")

    return fallback_cmd


def _run_encode_with_fallback(
    cmd: list[str],
    work_dir: Path,
    encoder: BaseVideoEncoder | None = None,
    vcodec: str = "h264_nvenc",
) -> Any:
    """Execute FFmpeg render command with hardware encoder, falling back gracefully to libx264 on failure."""
    res = run(cmd, timeout=300, cwd=work_dir)
    is_hw = encoder.is_hardware if encoder is not None else (vcodec != "libx264")
    enc_name = encoder.name if encoder is not None else vcodec
    enc_display = encoder.display_name if encoder is not None else enc_name

    if res.returncode != 0 and is_hw:
        logger.warning("%s encoding failed (exit %d), falling back to CPU libx264...", enc_display, res.returncode)
        fallback_cmd = _make_libx264_fallback_cmd(cmd, enc_name)
        res = run(fallback_cmd, timeout=300, cwd=work_dir)
        if res.returncode != 0:
            raise RuntimeError(f"FFmpeg render failed with both {enc_display} and libx264 fallback (exit {res.returncode}): {res.stderr}")
    elif res.returncode != 0:
        raise RuntimeError(f"FFmpeg render failed (exit {res.returncode}): {res.stderr}")
    return res


def _append_outro_cta(
    out_p: Path,
    cta_video_path: Path | str,
    work_dir: Path,
    aspect_ratio: str,
    encoder: BaseVideoEncoder | None = None,
    vcodec: str = "h264_nvenc",
    quality: str = "balanced",
) -> None:
    """Append normalized CTA outro video to the rendered clip."""
    norm_cta = normalize_cta_video(cta_video_path, work_dir, aspect_ratio=aspect_ratio)
    temp_combined = work_dir / f"temp_combined_{out_p.name}"

    enc = encoder if encoder is not None else get_encoder(vcodec)
    enc_args = enc.ffmpeg_args(quality=quality)
    main_has_audio = _media_has_audio(out_p)
    cta_has_audio = _media_has_audio(norm_cta)

    # Attempt stream-copy concatenation first when both streams have matching layout
    if main_has_audio and cta_has_audio:
        concat_list = work_dir / f"concat_{out_p.stem}.txt"
        try:
            concat_list.write_text(
                f"file '{out_p.resolve().as_posix()}'\nfile '{norm_cta.resolve().as_posix()}'\n",
                encoding="utf-8",
            )
            copy_cmd = [
                "ffmpeg",
                "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", str(concat_list),
                "-c", "copy",
                "-map_metadata", "-1",
                "-movflags", "+faststart",
                str(temp_combined),
            ]
            copy_res = run(copy_cmd, timeout=180, cwd=work_dir)
            if copy_res.returncode == 0 and temp_combined.is_file() and temp_combined.stat().st_size > 0:
                os.replace(str(temp_combined), str(out_p))
                return
        except Exception as exc:
            logger.debug("CTA stream-copy concat fallback to re-encode: %s", exc)
        finally:
            concat_list.unlink(missing_ok=True)

    if main_has_audio and cta_has_audio:
        concat_fc = (
            "[0:v]setsar=1,fps=30,format=yuv420p[v0]; "
            "[1:v]setsar=1,fps=30,format=yuv420p[v1]; "
            "[0:a]aresample=48000,aformat=channel_layouts=stereo[a0]; "
            "[1:a]aresample=48000,aformat=channel_layouts=stereo[a1]; "
            "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]"
        )
        map_args = ["-map", "[v]", "-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    else:
        concat_fc = (
            "[0:v]setsar=1,fps=30,format=yuv420p[v0]; "
            "[1:v]setsar=1,fps=30,format=yuv420p[v1]; "
            "[v0][v1]concat=n=2:v=1:a=0[v]"
        )
        map_args = ["-map", "[v]", "-an"]

    concat_cmd = [
        "ffmpeg",
        "-y",
        "-i", str(out_p),
        "-i", str(norm_cta),
        "-filter_complex", concat_fc,
        "-map_metadata", "-1",
        *enc_args,
        *map_args,
        "-movflags", "+faststart",
        str(temp_combined),
    ]
    try:
        c_res = _run_encode_with_fallback(concat_cmd, work_dir=work_dir, encoder=enc, vcodec=enc.name)
        if c_res.returncode == 0 and temp_combined.is_file():
            shutil.move(str(temp_combined), str(out_p))
    except Exception as exc:
        logger.warning("Failed to append outro CTA video: %s", exc)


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
    cta_video_mode: str = "stacked_below",
    cta_audio_mode: str = "mute",
    aspect_ratio: str = "9:16",
    encoder: str | BaseVideoEncoder | None = None,
    crop_center_x: float | None = None,
    streamer_config: Any | None = None,
) -> Path:
    """Render cut segment into finalized clip with loudness normalization, subtitles, banner, and stacked/outro CTA."""
    cut_p = Path(cut_path).resolve()
    out_p = Path(out_path).resolve()
    work_dir = cut_p.parent
    out_p.parent.mkdir(parents=True, exist_ok=True)

    # Resolution from aspect ratio preset
    ar_cfg = ASPECT_RATIO_PRESETS.get(aspect_ratio, ASPECT_RATIO_PRESETS["9:16"])
    target_w, target_h = ar_cfg["width"], ar_cfg["height"]

    # Probe source resolution and duration
    in_w, in_h = 1920, 1080
    probe_cap = cv2.VideoCapture(str(cut_p))
    if probe_cap.isOpened():
        in_w = int(probe_cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 1920
        in_h = int(probe_cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 1080
        if clip_duration is None or clip_duration <= 0:
            cnt = probe_cap.get(cv2.CAP_PROP_FRAME_COUNT)
            fps_val = probe_cap.get(cv2.CAP_PROP_FPS) or 30.0
            clip_duration = cnt / fps_val if fps_val > 0 else 30.0
        probe_cap.release()
    elif clip_duration is None or clip_duration <= 0:
        clip_duration = 30.0

    # Isolated fonts directory for relative ASS font resolving (avoid redundant copying)
    fonts_src = cfg.resolved_assets_dir / "fonts"
    fonts_dst = work_dir / "fonts"
    if fonts_src.is_dir() and not (fonts_dst.is_dir() and any(fonts_dst.iterdir())):
        fonts_dst.mkdir(parents=True, exist_ok=True)
        for f in fonts_src.glob("*.ttf"):
            shutil.copy2(f, fonts_dst / f.name)

    # 1. Loudness Analysis Pass & Audio Polish
    stats = None
    if getattr(cfg, "audio_loudnorm", True):
        stats = analyze_loudness(cut_p)

    audio_filter = build_audio_polish_filters(
        stats=stats,
        denoise=getattr(cfg, "audio_denoise", False),
        target_i=getattr(cfg, "audio_target_lufs", -14.0),
        target_tp=getattr(cfg, "audio_target_tp", -1.5),
        target_lra=getattr(cfg, "audio_target_lra", 11.0),
        enable_loudnorm=getattr(cfg, "audio_loudnorm", True),
    )

    # 2. Check if CTA video stacked mode is active
    has_stacked_cta = bool(
        cta_video_path
        and Path(cta_video_path).is_file()
        and cta_video_mode in ("stacked_below", "stacked")
    )

    computed_plan_cx = (sum(plan.cx) / len(plan.cx)) if (plan and getattr(plan, "cx", None)) else None
    active_crop_cx = crop_center_x if crop_center_x is not None else computed_plan_cx

    extra_inputs, full_fc = _build_filter_complex(
        aspect_ratio=aspect_ratio,
        target_w=target_w,
        target_h=target_h,
        has_stacked_cta=has_stacked_cta,
        cta_video_path=cta_video_path,
        banner_rgba=banner_rgba,
        banner_visibility=banner_visibility,
        cta_rgba=cta_rgba,
        cta_visibility=cta_visibility,
        clip_duration=clip_duration,
        ass_path=ass_path,
        watermark_path=getattr(cfg, "watermark_path", None),
        watermark_position=getattr(cfg, "watermark_position", "top-right"),
        watermark_opacity=getattr(cfg, "watermark_opacity", 0.85),
        watermark_scale=getattr(cfg, "watermark_scale", 0.15),
        progress_bar=getattr(cfg, "progress_bar", False),
        progress_bar_color=getattr(cfg, "progress_bar_color", "#e50914"),
        progress_bar_height=getattr(cfg, "progress_bar_height", 8),
        crop_center_x=active_crop_cx,
        zoom_intensity=getattr(cfg, "zoom_intensity", "off"),
        streamer_config=streamer_config,
        in_w=in_w,
        in_h=in_h,
    )

    mix_cta_audio = (
        has_stacked_cta
        and cta_video_path is not None
        and cta_audio_mode == "mix"
        and _media_has_audio(cta_video_path)
    )
    if mix_cta_audio:
        full_fc = (
            f"{full_fc}; "
            f"[0:a]{audio_filter}[a_main]; "
            f"[1:a]aresample=48000,volume=0.125[a_cta]; "
            f"[a_main][a_cta]amix=inputs=2:duration=first:dropout_transition=2[aout]"
        )
        video_filter_args = [*extra_inputs, "-filter_complex", full_fc, "-map", "[vout]", "-map", "[aout]"]
        audio_cmd_args: list[str] = []
    else:
        video_filter_args = [*extra_inputs, "-filter_complex", full_fc, "-map", "[vout]", "-map", "0:a?"]
        audio_cmd_args = ["-af", audio_filter]

    # 3. Resolve active encoder and encode
    quality = getattr(cfg, "encoder_preset", "balanced")
    if isinstance(encoder, BaseVideoEncoder):
        active_encoder = encoder
    elif isinstance(encoder, str) and encoder != "auto":
        active_encoder = get_encoder(encoder)
    else:
        configured_enc = getattr(cfg, "video_encoder", "auto")
        active_encoder = get_encoder(None if configured_enc == "auto" else configured_enc)

    enc_args = active_encoder.ffmpeg_args(quality=quality)
    cmd = [
        "ffmpeg",
        "-y",
        "-i", str(cut_p),
        *video_filter_args,
        *audio_cmd_args,
        *enc_args,
        "-r", "30",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "48000",
        "-ac", "2",
        "-movflags", "+faststart",
        "-map_metadata", "-1",
        "-shortest",
        "-t", f"{clip_duration:.3f}",
        str(out_p),
    ]

    _run_encode_with_fallback(cmd, work_dir=work_dir, encoder=active_encoder, vcodec=active_encoder.name)

    # 4. Outro CTA Video Append
    if cta_video_path and Path(cta_video_path).is_file() and cta_video_mode == "append":
        _append_outro_cta(
            out_p=out_p,
            cta_video_path=cta_video_path,
            work_dir=work_dir,
            aspect_ratio=aspect_ratio,
            encoder=active_encoder,
            vcodec=active_encoder.name,
            quality=quality,
        )

    verify = verify_output(
        out_p,
        min_dur=cfg.min_dur - 5.0,
        max_dur=cfg.max_dur + 20.0,
        target_dim=(target_w, target_h),
    )
    if not verify.ok:
        logger.warning("Rendered clip failed contract check: %s", verify.errors)

    # 6. Extract sharpest cover thumbnail frame if enabled (Task 3.5)
    if getattr(cfg, "auto_thumbnail", True):
        try:
            from autoclipper.overlays import extract_cover_thumbnail

            thumb_name = out_p.stem.replace("clip_", "thumbnail_") + ".jpg"
            if not thumb_name.startswith("thumbnail_"):
                thumb_name = f"thumbnail_{out_p.stem}.jpg"
            extract_cover_thumbnail(out_p, out_p.parent / thumb_name)
        except Exception as exc:
            logger.debug("Automatic thumbnail extraction skipped: %s", exc)

    return out_p
