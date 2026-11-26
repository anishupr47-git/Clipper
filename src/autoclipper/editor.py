"""Interactive editor and surgical re-rendering engine for AutoClipper.

Supports clip trimming (adjust start/end bounds with word snapping), waveform
extraction, caption edits, style template re-renders, and manual crop re-framing
WITHOUT re-running heavy upstream ingest, transcribe, or LLM stages.

Governed by PLAN.md §4.3 and Phase 3 Tasks 3.1, 3.2, 3.3, and 3.6.
"""

from __future__ import annotations

import json
import logging
import math
import wave
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from autoclipper.captions import generate_ass
from autoclipper.config import Config, load_config
from autoclipper.cut import cut_segment
from autoclipper.framing_engine import plan
from autoclipper.models import Candidate, FramePlan, Word
from autoclipper.package import atomic_write_json, link_or_copy
from autoclipper.render import render_clip
from autoclipper.security.paths import resolve_video_dir
from autoclipper.security.proc import launch_sandboxed
from autoclipper.snapping import snap_to_word_boundaries

logger = logging.getLogger(__name__)


class _ClipMetaModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    aspect_ratio: str = "9:16"
    banner: dict[str, Any] = Field(default_factory=dict)
    cta: dict[str, Any] = Field(default_factory=dict)
    reframe_overrides: dict[str, Any] = Field(default_factory=dict)
    job_flags: dict[str, Any] = Field(default_factory=dict)


def _load_clip_meta(work_dir: Path) -> _ClipMetaModel:
    meta_path = work_dir / "meta.json"
    if meta_path.is_file():
        try:
            raw = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return _ClipMetaModel.model_validate(raw)
        except Exception as exc:
            logger.debug("Failed parsing canonical meta.json at %s: %s", meta_path, exc)
    return _ClipMetaModel()


def load_transcribed_words(work_dir: Path | str) -> list[Word]:
    """Retrieve word-level transcript from work_dir cache or json dump."""
    work_path = Path(work_dir).resolve()

    # 1. Try direct transcribe.json (cache envelope or raw list)
    t_file = work_path / "transcribe.json"
    if t_file.is_file():
        try:
            raw = json.loads(t_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and "data" in raw and "words" in raw["data"]:
                return [Word(**w) for w in raw["data"]["words"]]
            if isinstance(raw, dict) and "words" in raw:
                return [Word(**w) for w in raw["words"]]
            if isinstance(raw, list):
                return [Word(**w) for w in raw]
        except Exception as exc:
            logger.debug("Failed reading transcribe.json: %s", exc)

    # 2. Search for any cached words inside work_dir
    for candidate_file in work_path.glob("*.json"):
        if candidate_file.name == "transcribe.json":
            continue
        try:
            data = json.loads(candidate_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "data" in data and "words" in data["data"]:
                return [Word(**w) for w in data["data"]["words"]]
        except Exception:
            continue

    return []


def compute_waveform_peaks(
    media_path: Path | str,
    num_points: int = 100,
    work_dir: Path | str | None = None,
) -> list[float]:
    """Extract downsampled audio waveform amplitude envelope normalized to [0.0, 1.0]."""
    media_p = Path(media_path).resolve()
    if not media_p.is_file():
        return [0.1] * num_points

    # Extract 16kHz mono WAV slice using ffmpeg
    wav_target = (Path(work_dir) if work_dir else media_p.parent) / f"temp_wave_{media_p.stem}.wav"
    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(media_p),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-t",
            "60",
            str(wav_target),
        ]
        launch_sandboxed(cmd, wav_target.parent, timeout=30, read_paths=[media_p.parent])

        if not wav_target.is_file() or wav_target.stat().st_size < 100:
            return [0.1] * num_points

        with wave.open(str(wav_target), "rb") as wf:
            n_frames = wf.getnframes()
            if n_frames == 0:
                return [0.1] * num_points
            raw_bytes = wf.readframes(n_frames)

        import struct

        n_samples = len(raw_bytes) // 2
        if n_samples == 0:
            return [0.1] * num_points

        samples = struct.unpack(f"<{n_samples}h", raw_bytes[: n_samples * 2])
        chunk_size = max(1, n_samples // num_points)
        peaks: list[float] = []

        for i in range(0, min(n_samples, chunk_size * num_points), chunk_size):
            chunk = samples[i : i + chunk_size]
            if not chunk:
                continue
            # RMS amplitude of chunk
            sq_sum = sum(s * s for s in chunk)
            rms = math.sqrt(sq_sum / len(chunk)) / 32768.0
            peaks.append(round(min(1.0, rms * 3.5), 3))

        # Pad or trim to exact num_points
        if len(peaks) < num_points:
            peaks.extend([0.05] * (num_points - len(peaks)))
        return peaks[:num_points]
    except Exception as exc:
        logger.debug("Waveform extraction failed: %s", exc)
        return [0.1] * num_points
    finally:
        if wav_target.is_file():
            try:
                wav_target.unlink()
            except OSError:
                pass


def find_source_video_file(work_dir: Path) -> Path | None:
    """Locate full or partial source video inside work directory."""
    for ext in ("mp4", "mkv", "mov", "webm"):
        matches = list(work_dir.glob(f"source*.{ext}"))
        if matches and matches[0].stat().st_size > 0:
            return matches[0]

    # Look for raw downloaded section
    matches = list(work_dir.glob("raw_section_*.mp4"))
    if matches and matches[0].stat().st_size > 0:
        return matches[0]

    return None


def save_caption_edits(
    video_id: str,
    clip_idx: int,
    words: list[Word],
    cfg: Config | None = None,
) -> Path:
    """Save user-edited word tokens for a clip, persisting changes across restarts."""
    config = cfg or load_config()
    work_dir = resolve_video_dir(config.resolved_work_dir, video_id)
    work_dir.mkdir(parents=True, exist_ok=True)
    edit_file = work_dir / f"caption_edits_{clip_idx}.json"
    atomic_write_json(edit_file, [w.model_dump() for w in words])
    return edit_file


def reset_caption_edits(
    video_id: str,
    clip_idx: int,
    cfg: Config | None = None,
) -> list[Word]:
    """Delete edited caption store (undo/reset) and return original transcript words."""
    config = cfg or load_config()
    work_dir = resolve_video_dir(config.resolved_work_dir, video_id)
    edit_file = work_dir / f"caption_edits_{clip_idx}.json"
    if edit_file.is_file():
        try:
            edit_file.unlink()
        except OSError as e:
            logger.debug("Failed deleting caption edits file: %s", e)

    return load_transcribed_words(work_dir)


def get_clip_words(
    video_id: str,
    clip_idx: int,
    cfg: Config | None = None,
    clip_start: float | None = None,
    clip_end: float | None = None,
) -> tuple[list[Word], bool]:
    """Return words for clip and whether custom user edits are currently active."""
    config = cfg or load_config()
    work_dir = resolve_video_dir(config.resolved_work_dir, video_id)
    edit_file = work_dir / f"caption_edits_{clip_idx}.json"

    if edit_file.is_file():
        try:
            data = json.loads(edit_file.read_text(encoding="utf-8"))
            return [Word(**w) for w in data], True
        except Exception as exc:
            logger.warning("Could not parse caption edits: %s", exc)

    all_words = load_transcribed_words(work_dir)
    if clip_start is not None and clip_end is not None:
        clip_words = [w for w in all_words if (w.s >= clip_start - 0.2 and w.e <= clip_end + 0.3)]
        return clip_words, False
    return all_words, False


def trim_and_rerender_clip(
    video_id: str,
    clip_idx: int,
    new_start: float,
    new_end: float,
    cfg: Config | None = None,
    custom_words: list[Word] | None = None,
    caption_style: str | None = None,
    reframe_cx: float | None = None,
) -> Path:
    """Surgically re-render a single clip with adjusted trim bounds using cached upstream artifacts.

    AC: trimmed clip re-renders without re-running upstream stages.
    """
    config = cfg or load_config()
    work_dir = resolve_video_dir(config.resolved_work_dir, video_id)
    out_dir = resolve_video_dir(config.resolved_output_dir, video_id)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not work_dir.is_dir():
        raise FileNotFoundError(f"Work directory for video '{video_id}' not found: {work_dir}")

    # 1. Load cached transcript or active user caption edits
    if custom_words is not None:
        words = custom_words
    else:
        edit_file = work_dir / f"caption_edits_{clip_idx}.json"
        if edit_file.is_file():
            try:
                raw_edits = json.loads(edit_file.read_text(encoding="utf-8"))
                words = [Word(**w) for w in raw_edits]
            except Exception:
                words = load_transcribed_words(work_dir)
        else:
            words = load_transcribed_words(work_dir)

    # 2. Snap boundaries to word timings to guarantee no mid-word cuts
    if words:
        snapped_start, snapped_end = snap_to_word_boundaries(
            new_start,
            new_end,
            words=words,
            min_dur=config.min_dur,
            max_dur=config.max_dur,
            pad_start_s=0.15,
            pad_end_s=0.30,
        )
    else:
        snapped_start = max(0.0, new_start)
        snapped_end = max(snapped_start + config.min_dur, new_end)

    # 3. Locate source video
    source_file = find_source_video_file(work_dir)
    existing_cut = work_dir / f"cut_{clip_idx}.mp4"

    # If full source is not found, existing cut can be re-trimmed or used as source
    effective_source = source_file or existing_cut
    if not effective_source or not effective_source.is_file():
        raise FileNotFoundError(f"No source video artifact found in {work_dir} to cut from.")

    # 4. Surgical Cut (Stage 6) using existing source video
    cand = Candidate(
        start=snapped_start,
        end=snapped_end,
        text="",
        reason="Trimmed by user",
        llm=0.85,
    )

    # Cut segment directly
    cut_file = cut_segment(
        source_path=effective_source,
        work_dir=work_dir,
        candidate=cand,
        clip_idx=clip_idx,
        source_duration=snapped_end + 10.0,
        words=words if words else None,
    )

    # 5. Framing / Face tracking (Stage 7)
    frame_plan: FramePlan = plan(cut_file, config)
    override = get_reframe_override(video_id, clip_idx, cfg=config)
    effective_cx = reframe_cx if reframe_cx is not None else (override.get("cx") if override else None)
    if effective_cx is not None:
        frame_plan.cx = [float(effective_cx)] * len(frame_plan.cx)
        frame_plan.mode = [override.get("mode", "TRACK") if override else "TRACK"] * len(frame_plan.mode)

    # 6. Captions generation (Stage 8)
    burn_captions = caption_style != "none"
    clip_meta = _load_clip_meta(work_dir)
    aspect_ratio = clip_meta.aspect_ratio or "9:16"

    ass_file: Path | None = None
    if burn_captions and words:
        ass_path = work_dir / f"captions_{clip_idx}.ass"
        ass_file = generate_ass(
            words,
            t0=max(0.0, snapped_start - 0.15),
            out_path=ass_path,
            font_name=getattr(config, "caption_font", "Montserrat ExtraBold"),
            font_size=getattr(config, "caption_size", None),
            aspect_ratio=aspect_ratio,
            style=caption_style,
        )

    # 7. Render Finalized Clip (Stage 9)
    work_clip_p = work_dir / f"clip_{clip_idx}.mp4"
    clip_dur = round(snapped_end - snapped_start, 1)

    # Preserve banner/CTA overlays and CTA video metadata if present
    cta_meta: dict[str, Any] = {}
    cta_meta_file = work_dir / f"cta_meta_{clip_idx}.json"
    if cta_meta_file.is_file():
        try:
            cta_meta = json.loads(cta_meta_file.read_text(encoding="utf-8"))
        except Exception:
            cta_meta = {}

    banner_p = work_dir / f"banner_{clip_idx}.png"
    cta_p = work_dir / f"cta_{clip_idx}.png"
    cta_vid_p = (
        Path(cta_meta["cta_video_path"])
        if cta_meta.get("cta_video_path") and Path(cta_meta["cta_video_path"]).is_file()
        else None
    )

    render_clip(
        cut_path=cut_file,
        ass_path=ass_file,
        out_path=work_clip_p,
        cfg=config,
        plan=frame_plan,
        banner_rgba=banner_p if banner_p.is_file() else None,
        banner_visibility=cta_meta.get("banner_visibility", clip_meta.banner.get("visibility", "hook")),
        cta_rgba=cta_p if cta_p.is_file() else None,
        cta_visibility=cta_meta.get("cta_visibility", clip_meta.cta.get("visibility", "end")),
        clip_duration=clip_dur,
        cta_video_path=cta_vid_p,
        cta_video_mode=cta_meta.get("cta_video_mode", "stacked_below"),
        cta_audio_mode=cta_meta.get("cta_audio_mode", "mute"),
        aspect_ratio=aspect_ratio,
    )

    # Link/copy to output directory
    final_out_p = out_dir / f"clip_{clip_idx}.mp4"
    link_or_copy(work_clip_p, final_out_p)

    # 8. Update upload_metadata.json
    meta_json = out_dir / "upload_metadata.json"
    if meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            if isinstance(mdata, list) and clip_idx < len(mdata):
                mdata[clip_idx]["start"] = snapped_start
                mdata[clip_idx]["end"] = snapped_end
                mdata[clip_idx]["duration"] = clip_dur
                atomic_write_json(meta_json, mdata)
        except Exception as m_err:
            logger.debug("Failed updating metadata for trimmed clip: %s", m_err)

    logger.info("Successfully re-rendered trimmed clip %d: %.1fs - %.1fs", clip_idx, snapped_start, snapped_end)
    return final_out_p


def rerender_clip_captions(
    video_id: str,
    clip_idx: int,
    style_name: str,
    cfg: Config | None = None,
) -> Path:
    """Re-render subtitles only using the specified style template without re-cutting video.

    AC: switching style re-renders captions only.
    """
    config = cfg or load_config()
    work_dir = resolve_video_dir(config.resolved_work_dir, video_id)
    out_dir = resolve_video_dir(config.resolved_output_dir, video_id)
    out_dir.mkdir(parents=True, exist_ok=True)

    cut_file = work_dir / f"cut_{clip_idx}.mp4"
    if not cut_file.is_file():
        raise FileNotFoundError(f"Existing cut video not found at {cut_file}")

    # Load active words
    words, _ = get_clip_words(video_id, clip_idx, cfg=config)
    if not words:
        raise ValueError(f"No word timestamps found for {video_id} clip {clip_idx}")

    # Read start timestamp from metadata or words
    t0 = words[0].s
    meta_json = out_dir / "upload_metadata.json"
    if meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            if clip_idx < len(mdata):
                t0 = float(mdata[clip_idx].get("start", words[0].s))
        except Exception:
            pass

    clip_meta = _load_clip_meta(work_dir)
    aspect_ratio = clip_meta.aspect_ratio or "9:16"

    # Re-generate captions only
    ass_path = work_dir / f"captions_{clip_idx}.ass"
    ass_file = generate_ass(
        words=words,
        t0=max(0.0, t0 - 0.15),
        out_path=ass_path,
        aspect_ratio=aspect_ratio,
        style=style_name,
    )

    cta_meta: dict[str, Any] = {}
    cta_meta_file = work_dir / f"cta_meta_{clip_idx}.json"
    if cta_meta_file.is_file():
        try:
            cta_meta = json.loads(cta_meta_file.read_text(encoding="utf-8"))
        except Exception:
            cta_meta = {}

    banner_p = work_dir / f"banner_{clip_idx}.png"
    cta_p = work_dir / f"cta_{clip_idx}.png"
    cta_vid_p = (
        Path(cta_meta["cta_video_path"])
        if cta_meta.get("cta_video_path") and Path(cta_meta["cta_video_path"]).is_file()
        else None
    )

    frame_plan = plan(cut_file, config)
    work_clip_p = work_dir / f"clip_{clip_idx}.mp4"
    final_out_p = out_dir / f"clip_{clip_idx}.mp4"

    render_clip(
        cut_path=cut_file,
        ass_path=ass_file,
        out_path=work_clip_p,
        cfg=config,
        plan=frame_plan,
        banner_rgba=banner_p if banner_p.is_file() else None,
        banner_visibility=cta_meta.get("banner_visibility", clip_meta.banner.get("visibility", "hook")),
        cta_rgba=cta_p if cta_p.is_file() else None,
        cta_visibility=cta_meta.get("cta_visibility", clip_meta.cta.get("visibility", "end")),
        cta_video_path=cta_vid_p,
        cta_video_mode=cta_meta.get("cta_video_mode", "stacked_below"),
        cta_audio_mode=cta_meta.get("cta_audio_mode", "mute"),
        aspect_ratio=aspect_ratio,
    )

    link_or_copy(work_clip_p, final_out_p)
    logger.info("Successfully re-rendered captions for clip %d with style '%s'", clip_idx, style_name)
    return final_out_p


def save_reframe_override(
    video_id: str,
    clip_idx: int,
    cx: float = 0.5,
    cy: float = 0.5,
    zoom: float = 1.0,
    layout: str = "dual_stack",
    split_ratio: float = 0.35,
    mode: str = "TRACK",
    cfg: Config | None = None,
) -> Path:
    """Persist user-specified crop center and streamer layout override for a clip."""
    config = cfg or load_config()
    work_dir = resolve_video_dir(config.resolved_work_dir, video_id)
    work_dir.mkdir(parents=True, exist_ok=True)
    reframe_file = work_dir / f"reframe_{clip_idx}.json"
    data = {
        "cx": float(cx),
        "cy": float(cy),
        "zoom": float(zoom),
        "layout": str(layout),
        "split_ratio": float(split_ratio),
        "mode": mode,
    }
    atomic_write_json(reframe_file, data)
    return reframe_file


def get_reframe_override(
    video_id: str,
    clip_idx: int,
    cfg: Config | None = None,
) -> dict[str, Any] | None:
    """Retrieve persisted crop center override for a clip if present."""
    config = cfg or load_config()
    work_dir = resolve_video_dir(config.resolved_work_dir, video_id)
    reframe_file = work_dir / f"reframe_{clip_idx}.json"
    if reframe_file.is_file():
        try:
            return json.loads(reframe_file.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def reset_reframe_override(
    video_id: str,
    clip_idx: int,
    cfg: Config | None = None,
) -> bool:
    """Remove user crop center override, returning clip framing to automated face tracking."""
    config = cfg or load_config()
    work_dir = resolve_video_dir(config.resolved_work_dir, video_id)
    reframe_file = work_dir / f"reframe_{clip_idx}.json"
    if reframe_file.is_file():
        try:
            reframe_file.unlink()
            return True
        except OSError:
            pass
    return False


def reframe_and_rerender_clip(
    video_id: str,
    clip_idx: int,
    cx: float = 0.5,
    cy: float = 0.5,
    zoom: float = 1.0,
    layout: str = "dual_stack",
    split_ratio: float = 0.35,
    mode: str = "TRACK",
    cfg: Config | None = None,
) -> Path:
    """Surgically re-render a clip with adjusted framing/streamer layout without re-running upstream stages.

    AC: override persists and re-renders only that clip.
    """
    from autoclipper.framing_engine import StreamerFramingConfig, StreamerLayout

    config = cfg or load_config()
    work_dir = resolve_video_dir(config.resolved_work_dir, video_id)
    out_dir = resolve_video_dir(config.resolved_output_dir, video_id)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Persist override
    save_reframe_override(
        video_id=video_id,
        clip_idx=clip_idx,
        cx=cx,
        cy=cy,
        zoom=zoom,
        layout=layout,
        split_ratio=split_ratio,
        mode=mode,
        cfg=config,
    )

    # 2. Locate cut file or output clip
    cut_file = work_dir / f"cut_{clip_idx}.mp4"
    if not cut_file.is_file():
        cut_file = work_dir / f"clip_{clip_idx}.mp4"
        if not cut_file.is_file():
            cut_file = out_dir / f"clip_{clip_idx}.mp4"

    if not cut_file.is_file():
        raise FileNotFoundError(f"Media for clip {clip_idx} not found at {cut_file}")

    # 3. Locate ASS subtitle file if available
    ass_file = work_dir / f"captions_{clip_idx}.ass"
    if not ass_file.is_file():
        ass_file = out_dir / f"clip_{clip_idx}.ass"
    actual_ass = ass_file if ass_file.is_file() else None

    # 4. Create frame plan
    frame_plan = plan(cut_file, config)
    frame_plan.cx = [float(cx)] * len(frame_plan.cx)
    frame_plan.mode = [mode] * len(frame_plan.mode)

    work_clip_p = work_dir / f"clip_{clip_idx}.mp4"
    final_out_p = out_dir / f"clip_{clip_idx}.mp4"

    # 5. Check if streamer layout is requested
    streamer_cfg = None
    if layout in {StreamerLayout.DUAL_STACK.value, StreamerLayout.FULL_FIT.value, StreamerLayout.PIP.value}:
        streamer_cfg = StreamerFramingConfig(
            layout=StreamerLayout(layout),
            split_ratio=float(split_ratio),
            zoom=float(zoom),
            pan_x=float(cx),
            pan_y=float(cy),
        )

    # Preserve CTA video/banner metadata across reframing
    cta_meta: dict[str, Any] = {}
    cta_meta_file = work_dir / f"cta_meta_{clip_idx}.json"
    if cta_meta_file.is_file():
        try:
            cta_meta = json.loads(cta_meta_file.read_text(encoding="utf-8"))
        except Exception:
            cta_meta = {}
    banner_p = work_dir / f"banner_{clip_idx}.png"
    cta_p = work_dir / f"cta_{clip_idx}.png"
    cta_vid_p = (
        Path(cta_meta["cta_video_path"])
        if cta_meta.get("cta_video_path") and Path(cta_meta["cta_video_path"]).is_file()
        else None
    )

    # 6. Render only this clip with precision overrides
    clip_meta = _load_clip_meta(work_dir)
    aspect_ratio = clip_meta.aspect_ratio or "9:16"

    render_clip(
        cut_path=cut_file,
        ass_path=actual_ass,
        out_path=work_clip_p,
        cfg=config,
        plan=frame_plan,
        banner_rgba=banner_p if banner_p.is_file() else None,
        banner_visibility=cta_meta.get("banner_visibility", clip_meta.banner.get("visibility", "hook")),
        cta_rgba=cta_p if cta_p.is_file() else None,
        cta_visibility=cta_meta.get("cta_visibility", clip_meta.cta.get("visibility", "end")),
        cta_video_path=cta_vid_p,
        cta_video_mode=cta_meta.get("cta_video_mode", "stacked_below"),
        cta_audio_mode=cta_meta.get("cta_audio_mode", "mute"),
        aspect_ratio=aspect_ratio,
        crop_center_x=cx,
        streamer_config=streamer_cfg,
    )

    link_or_copy(work_clip_p, final_out_p)
    logger.info("Successfully reframed clip %d to layout=%s, cx=%.2f, zoom=%.2f and re-rendered output to %s", clip_idx, layout, cx, zoom, final_out_p)
    return final_out_p
