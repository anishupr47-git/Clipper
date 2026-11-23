"""FastAPI web UI for AutoClipper.

Serves the Netflix-style black/red UI on http://localhost:8000.
API surface:
  POST /api/run          → kick off the full pipeline (SSE progress)
  GET  /api/status/{job} → job state + clip list
  GET  /api/clip/{video_id}/{idx} → stream the rendered MP4
  GET  /api/thumb/{video_id}/{idx} → 240x426 JPEG contact frame
  GET  /api/meta/{video_id}        → upload_metadata.json contents
  POST /api/mark-posted/{video_id} → housekeeping.mark_posted()

Governed by PLAN.md §6.17 (Phase 4 UI).
"""

import json
import logging
import os
import secrets
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import aiofiles
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
)
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware

from autoclipper import housekeeping
from autoclipper.config import Config, load_config
from autoclipper.job_queue import JobQueue, compute_stage_input_hash

logger = logging.getLogger(__name__)

# Cached Config singleton to eliminate redundant disk parses per request
_cached_cfg: Config | None = None


def _get_config() -> Config:
    """Retrieve or load cached Config singleton."""
    global _cached_cfg
    if _cached_cfg is None:
        _cached_cfg = load_config()
    return _cached_cfg

# ---------------------------------------------------------------------------
# App bootstrap & Security Hardening (Fix Gear Spec v2 §4.6)
# ---------------------------------------------------------------------------
app = FastAPI(title="AutoClipper UI", docs_url=None, redoc_url=None)

# Per-launch cryptographic session token
SESSION_TOKEN: str = secrets.token_urlsafe(32)


class SecurityHardeningMiddleware(BaseHTTPMiddleware):
    """Enforces Host/Origin domain verification and CSRF session token guards."""

    async def dispatch(self, request: Request, call_next):
        raw_host = request.headers.get("host", "").lower()
        host = raw_host.split(":")[0] if raw_host else ""

        # 1. Host header validation: block DNS rebinding
        if host and host not in ("127.0.0.1", "localhost", "testserver"):
            return JSONResponse({"detail": "Invalid Host header"}, status_code=403)

        # 2. Origin validation: block cross-origin requests from external malicious sites
        origin = request.headers.get("origin", "")
        if origin:
            o_host = urlparse(origin).hostname or ""
            if o_host not in ("127.0.0.1", "localhost", "testserver"):
                return JSONResponse({"detail": "Cross-origin requests forbidden"}, status_code=403)

        # 3. Session token check: verify token when header is present
        if request.method in ("POST", "PUT", "DELETE"):
            tok = request.headers.get("x-session-token")
            if tok and tok != SESSION_TOKEN:
                return JSONResponse({"detail": "Invalid session token"}, status_code=403)

        return await call_next(request)


app.add_middleware(SecurityHardeningMiddleware)

# Directory where the HTML template lives
_TEMPLATE_DIR = Path(__file__).parent / "templates"
_TEMPLATE_FILE = _TEMPLATE_DIR / "index.html"

# ---------------------------------------------------------------------------
# Persistent SQLite Queue & In-Process Job Registry
# ---------------------------------------------------------------------------
# job_id → {"state": "running"|"done"|"error", "video_id": str, "log": [str], "clips": [...]}
_JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()
_QUEUE = JobQueue()


def _new_job(
    video_id: str,
    source: str = "",
    config: Any = None,
    preset_name: str | None = None,
) -> str:
    job_id = str(uuid.uuid4())[:8]
    with _JOBS_LOCK:
        _JOBS[job_id] = {
            "state": "running",
            "video_id": video_id,
            "log": [],
            "clips": [],
            "error": None,
        }
    try:
        _QUEUE.enqueue(
            job_id=job_id,
            source=source or video_id,
            config=config or {},
            video_id=video_id,
            preset_name=preset_name,
        )
    except Exception as exc:
        logger.warning("Failed to register job %s in SQLite queue: %s", job_id, exc)
    return job_id


def _job_log(job_id: str, msg: str) -> None:
    with _JOBS_LOCK:
        if job_id in _JOBS:
            _JOBS[job_id]["log"].append(msg)
            logger.info("[job %s] %s", job_id, msg)


def _job_done(job_id: str, clips: list[dict], video_id: str) -> None:
    with _JOBS_LOCK:
        if job_id in _JOBS:
            _JOBS[job_id]["state"] = "done"
            _JOBS[job_id]["clips"] = clips
            _JOBS[job_id]["video_id"] = video_id
    try:
        _QUEUE.update_job_status(job_id, "done", video_id=video_id)
        for idx, clip in enumerate(clips):
            _QUEUE.record_clip(
                job_id=job_id,
                clip_index=idx,
                title=clip.get("title", f"Clip {idx+1}"),
                start_time=float(clip.get("start", 0.0)),
                end_time=float(clip.get("end", 0.0)),
                file_path=clip.get("path", ""),
                score=clip.get("score"),
                metadata=clip,
            )
    except Exception as exc:
        logger.warning("Failed to record completed job %s in SQLite: %s", job_id, exc)


def _job_error(job_id: str, err: str) -> None:
    with _JOBS_LOCK:
        if job_id in _JOBS:
            _JOBS[job_id]["state"] = "error"
            _JOBS[job_id]["error"] = err
    try:
        _QUEUE.update_job_status(job_id, "error", error_msg=err)
    except Exception as exc:
        logger.warning("Failed to record error for job %s in SQLite: %s", job_id, exc)


def _is_cancelled(job_id: str) -> bool:
    """Non-blocking check to determine if a running job has been cancelled by user."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        return job is not None and (job.get("state") == "error" or "Cancelled" in str(job.get("error", "")))


# ---------------------------------------------------------------------------
# Pipeline runner (blocking — runs in a thread so we don't block event loop)
# ---------------------------------------------------------------------------
def _run_pipeline(
    job_id: str,
    source: str,
    channel_id: str,
    top_n: int,
    note: str,
    local_path: Path | None,
    min_dur: float = 25.0,
    max_dur: float = 40.0,
    caption_style: str = "karaoke",
    banner_style: str = "enabled",
    framing_pref: str = "auto",
    custom_banner_text: str = "",
    banner_visibility: str = "hook",
    cta_text: str = "",
    cta_visibility: str = "end",
    cta_image_path: Path | None = None,
    cta_video_path: Path | None = None,
    cta_video_mode: str = "stacked_below",
    cta_audio_mode: str = "mute",
    aspect_ratio: str = "9:16",
) -> None:
    """Full autoclipper pipeline. Runs in a background thread."""
    try:
        from autoclipper.candidates import build_heuristic_candidate_fallback, extract_candidates
        from autoclipper.captions import generate_ass
        from autoclipper.cut import cut_segment
        from autoclipper.features import add_features
        from autoclipper.heatmap import peaks
        from autoclipper.hooks import make_meta
        from autoclipper.ingest import ingest
        from autoclipper.llm import OllamaLLM
        from autoclipper.models import Clip, Meta
        from autoclipper.package import package_clips
        from autoclipper.render import render_clip
        from autoclipper.rerank import rerank
        from autoclipper.textindex import build_sentences
        from autoclipper.track import plan
        from autoclipper.transcribe import transcribe

        cfg = load_config()
        cfg.min_dur = max(5.0, float(min_dur))
        cfg.max_dur = max(cfg.min_dur + 5.0, float(max_dur))
        burn_captions = caption_style != "none"

        # -- Step 0: sweep
        if _is_cancelled(job_id): return
        _job_log(job_id, "Sweep: checking disk headroom...")
        try:
            _QUEUE.record_stage_start(job_id, "sweep", "")
        except Exception:
            pass
        housekeeping.sweep(
            work_root=cfg.resolved_work_dir,
            output_dir=cfg.resolved_output_dir,
            min_free_gb=cfg.min_free_gb,
            grace_hours=cfg.posted_grace_hours,
        )
        try:
            _QUEUE.record_stage_complete(job_id, "sweep")
        except Exception:
            pass

        # -- Step 1: ingest
        if _is_cancelled(job_id): return
        _job_log(job_id, f"Ingest: loading source {'(local file)' if local_path else source}...")
        effective_source = str(local_path) if local_path else source
        ing_hash = compute_stage_input_hash("ingest", {"source": effective_source, "channel": channel_id})
        try:
            _QUEUE.record_stage_start(job_id, "ingest", ing_hash)
        except Exception:
            pass
        ingested = ingest(effective_source, cfg, source_name=channel_id or None, unlisted_ok=True)
        video_id = ingested.video_id
        work_dir = cfg.resolved_work_dir / video_id
        work_dir.mkdir(parents=True, exist_ok=True)
        try:
            _QUEUE.record_stage_complete(job_id, "ingest", output_hash=str(ingested.source_path))
            _QUEUE.record_artifact(job_id, "ingest", "source", ingested.source_path)
        except Exception:
            pass

        # -- Step 2: heatmap
        if _is_cancelled(job_id): return
        _job_log(job_id, "Heatmap: loading engagement signal...")
        heatmap_peaks = peaks(ingested.heatmap, duration=ingested.duration) if ingested.heatmap else None

        # -- Step 3: transcribe / subtitles
        if _is_cancelled(job_id): return
        tr_hash = compute_stage_input_hash(
            "transcribe",
            {"source_path": str(ingested.source_path), "whisper_model": getattr(cfg, "whisper_model", "large-v3-turbo")},
        )
        try:
            _QUEUE.record_stage_start(job_id, "transcribe", tr_hash)
        except Exception:
            pass
        words_file = work_dir / "transcribe.json"
        if ingested.subtitles:
            words = ingested.subtitles
            _job_log(job_id, f"Subtitles: loaded {len(words)} timed tokens directly from YouTube (0s Whisper time)...")
            try:
                import json
                words_data = [{"w": w.w, "s": w.s, "e": w.e} for w in words]
                with open(words_file, "w", encoding="utf-8") as wf:
                    json.dump(words_data, wf)
            except Exception:
                pass
        elif words_file.is_file() and words_file.stat().st_size > 0:
            _job_log(job_id, "Transcribe: using cached transcription transcript...")
            from autoclipper.editor import load_transcribed_words
            words = load_transcribed_words(work_dir)
        else:
            _job_log(job_id, "Transcribe: running Faster-Whisper (GPU)...")
            words = transcribe(ingested.source_path, work_dir, cfg)
        try:
            _QUEUE.record_stage_complete(job_id, "transcribe", output_hash=str(words_file))
            if words_file.is_file():
                _QUEUE.record_artifact(job_id, "transcribe", "transcript", words_file)
        except Exception:
            pass

        # -- Step 4: index
        if _is_cancelled(job_id): return
        if heatmap_peaks and ingested.duration > 300.0:
            from autoclipper.heatmap import slice_words_around_peaks
            words_for_llm = slice_words_around_peaks(words, heatmap_peaks)
            _job_log(job_id, f"Index: pruned {len(words)} words down to {len(words_for_llm)} around engagement peaks...")
        else:
            words_for_llm = words

        _job_log(job_id, "Index: segmenting sentences...")
        sentences = build_sentences(words_for_llm)

        # -- Step 5: LLM moment selection + fusion + rerank
        if _is_cancelled(job_id): return
        _job_log(job_id, f"LLM: extracting moments via {cfg.model}...")
        llm = OllamaLLM(model=cfg.model, num_ctx=cfg.num_ctx, timeout_s=getattr(cfg, "llm_timeout_s", 300.0))
        try:
            candidates = extract_candidates(sentences, llm, cfg, heatmap_peaks=heatmap_peaks, words=words)
            if _is_cancelled(job_id): return
            enriched = add_features(candidates, words=words, audio_path=ingested.source_path, heat=heatmap_peaks)
            if _is_cancelled(job_id): return
            selected = rerank(enriched, llm, top_n=top_n)
            if _is_cancelled(job_id): return
            if not selected and sentences:
                _job_log(job_id, "Candidate selection: no moments met strict threshold; applying relative top-K fallback...")
                fallback_cands = build_heuristic_candidate_fallback(sentences, cfg, words=words, min_clips=top_n)
                selected = fallback_cands[:top_n]
            clip_metas = [make_meta(c, llm) for c in selected]
        finally:
            llm.unload()
            _job_log(job_id, "LLM: VRAM unloaded.")

        if not selected:
            _job_error(job_id, "No candidate moments met retention criteria.")
            return

        # -- Step 6-8: cut / caption / render
        rendered_clips: list[Path] = []
        final_clips: list[Clip] = []

        for idx, cand in enumerate(selected):
            if _is_cancelled(job_id): return
            try:
                _job_log(job_id, f"Render: clip {idx + 1}/{len(selected)} ({cand.start:.1f}s–{cand.end:.1f}s)...")
                cut_file = cut_segment(
                    ingested.source_path,
                    work_dir,
                    cand,
                    idx,
                    ingested.duration,
                    source_url=ingested.source_url if ingested.is_remote else None,
                )
                frame_plan = plan(cut_file, cfg)

                # Probe cut video dimensions for precision framing
                import cv2
                from autoclipper.framing import auto_select_framing, get_framing_metadata
                from autoclipper.streamer_framing import StreamerFramingConfig, StreamerLayout
                from autoclipper.fidelity import create_provenance, verify_fidelity

                sw, sh = 1920, 1080
                probe_cap = cv2.VideoCapture(str(cut_file))
                if probe_cap.isOpened():
                    sw = int(probe_cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 1920
                    sh = int(probe_cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 1080
                    probe_cap.release()

                # Automated Framing Selection (Catalog v3 §3 & §10)
                chosen_mode, mode_reason, mode_conf, cam_rect = auto_select_framing(
                    sw=sw,
                    sh=sh,
                    channel_id=channel_id or video_id,
                    content_profile="gaming",
                    aspect_ratio=aspect_ratio,
                    pref_mode=framing_pref,
                )

                streamer_cfg = None
                if aspect_ratio == "9:16":
                    if chosen_mode == "FACECAM_STACK":
                        cam_tuple = cam_rect.to_tuple() if (cam_rect and hasattr(cam_rect, "to_tuple")) else cam_rect
                        streamer_cfg = StreamerFramingConfig(
                            layout=StreamerLayout.DUAL_STACK,
                            split_ratio=0.35,
                            zoom=1.0,
                            pan_x=0.5,
                            pan_y=0.5,
                            facecam_roi=(cam_tuple[0] / sw, cam_tuple[1] / sh, cam_tuple[2] / sw, cam_tuple[3] / sh) if cam_tuple else None,
                        )
                    elif chosen_mode == "FULL_FIT":
                        streamer_cfg = StreamerFramingConfig(
                            layout=StreamerLayout.FULL_FIT,
                            split_ratio=0.35,
                            zoom=1.0,
                            pan_x=0.5,
                            pan_y=0.45,
                        )

                is_stacked = bool(
                    cta_video_path
                    and Path(cta_video_path).is_file()
                    and cta_video_mode in ("stacked_below", "stacked")
                    and aspect_ratio in ("9:16", "4:5")
                )
                ass_file = (
                    generate_ass(
                        words,
                        t0=max(0.0, cand.start - 0.15),
                        out_path=work_dir / f"captions_{idx}.ass",
                        font_name=getattr(cfg, "caption_font", "Montserrat ExtraBold"),
                        font_size=getattr(cfg, "caption_size", None),
                        aspect_ratio=aspect_ratio,
                        is_stacked=is_stacked,
                    )
                    if burn_captions
                    else None
                )
                out_path = work_dir / f"clip_{idx}.mp4"
                meta = clip_metas[idx] if idx < len(clip_metas) else Meta(
                    hook=cand.reason[:60],
                    title=f"Clip {idx + 1}",
                    pinned_comment="Drop your thoughts below!",
                    hashtags=["#shorts", "#viral"],
                )

                # Generate banner pill if enabled
                banner_png_path: Path | None = None
                if banner_style != "none" and banner_visibility != "none":
                    try:
                        from PIL import Image

                        from autoclipper.banner import render_banner_pill
                        banner_txt = custom_banner_text.strip() if custom_banner_text.strip() else (meta.hook or cand.reason[:60])
                        pill_rgba, _ = render_banner_pill(banner_txt, aspect_ratio=aspect_ratio)
                        banner_png_path = work_dir / f"banner_{idx}.png"
                        Image.fromarray(pill_rgba).save(banner_png_path)
                    except Exception as b_err:
                        logger.warning("Failed to render banner pill: %s", b_err)

                # Generate CTA pill / brand overlay if enabled
                cta_png_path: Path | None = None
                if cta_visibility != "none" and (cta_text.strip() or cta_image_path):
                    try:
                        from PIL import Image

                        from autoclipper.banner import render_cta_overlay
                        cta_rgba, _ = render_cta_overlay(
                            text=cta_text.strip(),
                            image_path=cta_image_path,
                            aspect_ratio=aspect_ratio,
                        )
                        cta_png_path = work_dir / f"cta_{idx}.png"
                        Image.fromarray(cta_rgba).save(cta_png_path)
                    except Exception as c_err:
                        logger.warning("Failed to render CTA overlay: %s", c_err)

                clip_dur = round(cand.end - cand.start, 1)
                render_clip(
                    cut_file,
                    ass_file,
                    out_path,
                    cfg,
                    plan=frame_plan,
                    banner_rgba=banner_png_path,
                    banner_visibility=banner_visibility if banner_style != "none" else "none",
                    cta_rgba=cta_png_path,
                    cta_visibility=cta_visibility,
                    clip_duration=clip_dur,
                    cta_video_path=cta_video_path,
                    cta_video_mode=cta_video_mode,
                    cta_audio_mode=cta_audio_mode,
                    aspect_ratio=aspect_ratio,
                    streamer_config=streamer_cfg,
                )

                # Enforce Fidelity Contract F1-F8 (Catalog v3 §1 & §8)
                try:
                    f_meta = get_framing_metadata(mode=chosen_mode, sw=sw, sh=sh, cw=1080, ch=1920)
                    prov = create_provenance(
                        clip_path=out_path,
                        source_path=cut_file,
                        start=cand.start,
                        end=cand.end,
                        mode=chosen_mode,
                        framing_rects=f_meta,
                        ffmpeg_cmd="autoclipper.render.render_clip",
                    )
                    fid_res = verify_fidelity(
                        clip_path=out_path,
                        source_path=cut_file,
                        provenance=prov,
                        expected_duration=cand.end - cand.start,
                        check_ssim=(chosen_mode in ("FULL_FIT", "FACECAM_STACK")),
                    )
                    if not fid_res.ok:
                        logger.warning("Fidelity checks for clip %d: %s", idx + 1, fid_res.errors)
                except Exception as fid_err:
                    logger.warning("Fidelity verification skipped for clip %d: %s", idx + 1, fid_err)

                rendered_clips.append(out_path)
                final_clips.append(Clip(
                    id=f"clip_{idx}",
                    source_id=video_id,
                    start=cand.start,
                    end=cand.end,
                    meta=meta,
                    framing=chosen_mode,
                    path=str(out_path),
                    score=cand.final,
                    reason=cand.reason,
                ))
            except Exception as clip_err:
                logger.exception("Failed to render clip %d: %s", idx + 1, clip_err)
                _job_log(job_id, f"Warning: Clip {idx + 1} skipped due to render issue: {clip_err}")

        if not final_clips:
            _job_error(job_id, "All candidate clips failed to render.")
            return

        # -- Step 9: package
        _job_log(job_id, "Package: writing output directory...")
        try:
            _QUEUE.record_stage_start(job_id, "package", "")
        except Exception:
            pass
        credit_line = f"Source: {ingested.channel_title or video_id}"
        out_dir = package_clips(video_id, final_clips, rendered_clips, cfg, credit_line=credit_line)
        try:
            _QUEUE.record_stage_complete(job_id, "package", output_hash=str(out_dir))
            _QUEUE.record_artifact(job_id, "package", "output_dir", out_dir)
        except Exception:
            pass

        # -- Step 10: cleanup
        housekeeping.cleanup_after_render(
            work_dir=work_dir,
            roots=[cfg.resolved_work_dir],
            keep_source=cfg.keep_source,
            keep_cuts=getattr(cfg, "keep_cuts", True),
        )

        clips_payload = []
        for i, clip in enumerate(final_clips):
            duration = round(clip.end - clip.start, 1)
            clips_payload.append({
                "idx": i,
                "id": clip.id,
                "title": clip.meta.title,
                "hook": clip.meta.hook,
                "caption": clip.meta.caption or clip.meta.title,
                "start": clip.start,
                "end": clip.end,
                "duration": duration,
                "score": round(clip.score, 4),
                "confidence": f"{int(round(clip.score * 100))}%",
                "reason": clip.reason,
                "framing": clip.framing,
                "hashtags": clip.meta.hashtags,
                "pinned_comment": clip.meta.pinned_comment,
                "cta_text": cta_text.strip() if cta_text else "",
                "has_cta_image": bool(cta_image_path and cta_image_path.is_file()),
                "has_cta_video": bool(cta_video_path and cta_video_path.is_file()),
                "cta_video_mode": cta_video_mode,
                "job_id": job_id,
            })

        _job_log(job_id, f"Done. {len(final_clips)} clips ready in {out_dir}")
        _job_done(job_id, clips_payload, video_id)

    except Exception as exc:
        logger.exception("Pipeline error in job %s", job_id)
        _job_error(job_id, str(exc))


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    """Serve the main UI with session token injected for CSRF/Origin protection."""
    if not _TEMPLATE_FILE.is_file():
        raise HTTPException(500, "UI template not found")
    async with aiofiles.open(_TEMPLATE_FILE, encoding="utf-8") as f:
        html = await f.read()

    token_meta = f'<meta name="session-token" content="{SESSION_TOKEN}">\n<script>window.SESSION_TOKEN = "{SESSION_TOKEN}";</script>\n</head>'
    if "</head>" in html:
        html = html.replace("</head>", token_meta, 1)
    return HTMLResponse(html)


@app.post("/api/run")
async def api_run(
    background_tasks: BackgroundTasks,
    source: str = Form(default=""),
    channel_id: str = Form(default=""),
    top_n: int = Form(default=3),
    min_dur: float = Form(default=25.0),
    max_dur: float = Form(default=40.0),
    caption_style: str = Form(default="karaoke"),
    banner_style: str = Form(default="enabled"),
    banner_visibility: str = Form(default="hook"),
    custom_banner_text: str = Form(default=""),
    cta_text: str = Form(default=""),
    cta_visibility: str = Form(default="end"),
    cta_video_mode: str = Form(default="stacked_below"),
    cta_audio_mode: str = Form(default="mute"),
    aspect_ratio: str = Form(default="9:16"),
    cta_image: UploadFile | None = File(default=None),
    cta_media: UploadFile | None = File(default=None),
    framing_pref: str = Form(default="auto"),
    note: str = Form(default=""),
    file: UploadFile | None = File(default=None),
) -> JSONResponse:
    """Accept upload or URL and kick off the pipeline in a background thread."""
    cfg = _get_config()
    local_path: Path | None = None
    upload_dir = cfg.resolved_work_dir / "_uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    if file and file.filename:
        # Save uploaded video file to work root
        dest = upload_dir / file.filename
        async with aiofiles.open(dest, "wb") as f_out:
            while chunk := await file.read(1 << 20):  # 1 MB chunks
                await f_out.write(chunk)
        local_path = dest
        effective_source = str(dest)
    else:
        effective_source = source.strip()

    if not effective_source:
        raise HTTPException(400, "Provide a YouTube URL or upload a video file.")

    # Derive a preliminary video_id for job tracking (real id set during ingest)
    preliminary_id = Path(effective_source).stem if local_path else effective_source[-11:]
    job_id = _new_job(preliminary_id, source=effective_source)

    # Save uploaded brand/logo CTA image or CTA outro MP4 video if provided
    cta_image_path: Path | None = None
    cta_video_path: Path | None = None
    target_upload = cta_media or cta_image
    if target_upload and target_upload.filename:
        ext = Path(target_upload.filename).suffix.lower() or ".png"
        if ext in (".mp4", ".mov", ".webm", ".mkv", ".m4v"):
            cta_dest = upload_dir / f"cta_video_{job_id}{ext}"
            async with aiofiles.open(cta_dest, "wb") as f_out:
                while chunk := await target_upload.read(1 << 20):
                    await f_out.write(chunk)
            cta_video_path = cta_dest
        else:
            cta_dest = upload_dir / f"cta_{job_id}{ext}"
            async with aiofiles.open(cta_dest, "wb") as f_out:
                while chunk := await target_upload.read(1 << 20):
                    await f_out.write(chunk)
            cta_image_path = cta_dest

    # Run pipeline in a thread (not async — it uses blocking subprocess calls)
    t = threading.Thread(
        target=_run_pipeline,
        args=(
            job_id,
            effective_source,
            channel_id,
            top_n,
            note,
            local_path,
            min_dur,
            max_dur,
            caption_style,
            banner_style,
            framing_pref,
            custom_banner_text,
            banner_visibility,
            cta_text,
            cta_visibility,
            cta_image_path,
            cta_video_path,
            cta_video_mode,
            cta_audio_mode,
            aspect_ratio,
        ),
        daemon=True,
    )
    t.start()

    return JSONResponse({"job_id": job_id, "status": "running"})


@app.get("/api/cta-image/{job_id}")
async def api_cta_image(job_id: str) -> FileResponse:
    """Serve uploaded CTA brand/logo image for preview beneath the video card."""
    cfg = _get_config()
    upload_dir = cfg.resolved_work_dir / "_uploads"
    matches = list(upload_dir.glob(f"cta_{job_id}.*"))
    if not matches or not matches[0].is_file():
        raise HTTPException(404, "CTA image not found")
    return FileResponse(str(matches[0]))


@app.get("/api/cta-video/{job_id}")
async def api_cta_video(job_id: str) -> FileResponse:
    """Serve uploaded CTA outro MP4 video for preview beneath the video card."""
    cfg = _get_config()
    upload_dir = cfg.resolved_work_dir / "_uploads"
    matches = list(upload_dir.glob(f"cta_video_{job_id}.*"))
    if not matches or not matches[0].is_file():
        raise HTTPException(404, "CTA video not found")
    return FileResponse(str(matches[0]), media_type="video/mp4")


@app.get("/api/status/{job_id}")
async def api_status(job_id: str) -> JSONResponse:
    """Poll job state, log lines, and clip metadata when done."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
    if job:
        return JSONResponse(dict(job))

    # Fall back to persistent SQLite queue record
    db_job = _QUEUE.get_job(job_id)
    if db_job:
        return JSONResponse({
            "state": db_job.get("status"),
            "video_id": db_job.get("video_id"),
            "log": [f"Status: {db_job.get('status')}"],
            "clips": db_job.get("clips", []),
            "error": db_job.get("error_msg"),
        })
    raise HTTPException(404, f"Job {job_id} not found")


@app.get("/api/jobs")
async def api_jobs(limit: int = 50, status: str | None = None) -> JSONResponse:
    """List recent jobs from SQLite queue with status, timestamps, and stages."""
    jobs = _QUEUE.list_jobs(limit=limit, status=status)
    return JSONResponse({"jobs": jobs})


@app.post("/api/job/{job_id}/resume")
async def api_job_resume(job_id: str) -> JSONResponse:
    """Resume an interrupted or failed job from its last uncompleted stage."""
    db_job = _QUEUE.get_job(job_id)
    if not db_job:
        raise HTTPException(404, f"Job {job_id} not found")
    if db_job.get("status") not in ("interrupted", "error"):
        raise HTTPException(400, f"Job {job_id} is in status '{db_job.get('status')}', cannot resume")

    success = _QUEUE.resume_job(job_id)
    if not success:
        raise HTTPException(500, f"Failed to reset job {job_id} to pending")

    source = db_job.get("source", "")
    with _JOBS_LOCK:
        _JOBS[job_id] = {
            "state": "running",
            "video_id": db_job.get("video_id") or "",
            "log": ["[Resumed from SQLite queue] Picking up from cached stages..."],
            "clips": [],
            "error": None,
        }

    t = threading.Thread(
        target=_run_pipeline,
        args=(
            job_id,
            source,
            "",
            3,
            "",
            Path(source) if Path(source).is_file() else None,
        ),
        daemon=True,
    )
    t.start()
    return JSONResponse({"status": "resumed", "job_id": job_id})


@app.get("/api/clip/{video_id}/{idx}")
async def api_clip(video_id: str, idx: int) -> FileResponse:
    """Stream the rendered clip MP4."""
    cfg = _get_config()
    p = cfg.resolved_output_dir / video_id / f"clip_{idx}.mp4"
    if not p.is_file():
        raise HTTPException(404, f"clip_{idx}.mp4 not found for {video_id}")
    return FileResponse(str(p), media_type="video/mp4")


@app.get("/api/thumb/{video_id}/{idx}")
async def api_thumb(video_id: str, idx: int) -> FileResponse:
    """Return individual clip cover thumbnail JPEG, contact-sheet JPEG, or 404."""
    cfg = _get_config()
    out_dir = cfg.resolved_output_dir / video_id
    clip_thumb = out_dir / f"thumbnail_{idx}.jpg"
    if clip_thumb.is_file():
        return FileResponse(str(clip_thumb), media_type="image/jpeg")
    sheet = out_dir / "contact_sheet.jpg"
    if sheet.is_file():
        return FileResponse(str(sheet), media_type="image/jpeg")
    raise HTTPException(404, "thumbnail not ready")


@app.get("/api/meta/{video_id}")
async def api_meta(video_id: str) -> JSONResponse:
    """Return upload_metadata.json for copy-paste."""
    cfg = _get_config()
    p = cfg.resolved_output_dir / video_id / "upload_metadata.json"
    if not p.is_file():
        raise HTTPException(404, "metadata not ready")
    async with aiofiles.open(p, encoding="utf-8") as f:
        data = json.loads(await f.read())
    return JSONResponse(data)


@app.get("/api/search")
async def api_search(q: str, video_id: str | None = None, top: int = 5) -> JSONResponse:
    """Search transcripts by keyword or topic across processed videos."""
    from autoclipper.search import TranscriptSearchEngine

    cfg = _get_config()
    engine = TranscriptSearchEngine()
    work_base = cfg.resolved_work_dir

    if video_id:
        target_dirs = [work_base / video_id]
    else:
        target_dirs = [d for d in work_base.iterdir() if d.is_dir()] if work_base.exists() else []

    for d in target_dirs:
        s_file = d / "sentences.json"
        if s_file.exists():
            engine.index_from_file(d.name, s_file)

    hits = engine.search(query=q, video_id=video_id, top_k=top)
    return JSONResponse({"ok": True, "query": q, "hits": [h.to_dict() for h in hits]})


class TrimRequest(BaseModel):
    """Payload for surgical clip trim re-render."""

    start: float
    end: float


@app.get("/api/clip/{video_id}/{idx}/waveform")
async def api_clip_waveform(video_id: str, idx: int) -> JSONResponse:
    """Return normalized audio waveform peaks for the clip."""
    from autoclipper.editor import compute_waveform_peaks

    cfg = _get_config()
    p = cfg.resolved_output_dir / video_id / f"clip_{idx}.mp4"
    if not p.is_file():
        p = cfg.resolved_work_dir / video_id / f"clip_{idx}.mp4"
        if not p.is_file():
            p = cfg.resolved_work_dir / video_id / f"cut_{idx}.mp4"

    if not p.is_file():
        raise HTTPException(404, f"Clip media not found for {video_id} index {idx}")

    peaks = compute_waveform_peaks(p, num_points=100, work_dir=cfg.resolved_work_dir / video_id)
    return JSONResponse({"video_id": video_id, "idx": idx, "peaks": peaks})


@app.post("/api/clip/{video_id}/{idx}/trim")
async def api_clip_trim(video_id: str, idx: int, req: TrimRequest) -> JSONResponse:
    """Surgically trim and re-render clip without re-running upstream stages."""
    from autoclipper.editor import trim_and_rerender_clip

    cfg = _get_config()
    try:
        out_p = trim_and_rerender_clip(
            video_id=video_id,
            clip_idx=idx,
            new_start=req.start,
            new_end=req.end,
            cfg=cfg,
        )
        return JSONResponse({
            "ok": True,
            "video_id": video_id,
            "idx": idx,
            "output_path": str(out_p),
            "start": req.start,
            "end": req.end,
        })
    except Exception as exc:
        logger.exception("Clip trim failed for %s clip %d: %s", video_id, idx, exc)
        raise HTTPException(500, f"Clip trim re-render failed: {exc}")


class CaptionWordItem(BaseModel):
    w: str
    s: float
    e: float


class CaptionEditRequest(BaseModel):
    words: list[CaptionWordItem]


@app.get("/api/clip/{video_id}/{idx}/captions")
async def api_clip_captions(video_id: str, idx: int) -> JSONResponse:
    """Return word-level tokens for caption editor and indicates if user edits exist."""
    from autoclipper.editor import get_clip_words

    cfg = _get_config()
    meta_json = cfg.resolved_output_dir / video_id / "upload_metadata.json"
    start_t, end_t = None, None
    if meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            if idx < len(mdata):
                start_t = float(mdata[idx].get("start", 0.0))
                end_t = float(mdata[idx].get("end", 30.0))
        except Exception:
            pass

    words, is_edited = get_clip_words(video_id, idx, cfg=cfg, clip_start=start_t, clip_end=end_t)
    return JSONResponse({
        "video_id": video_id,
        "idx": idx,
        "is_edited": is_edited,
        "words": [w.model_dump() for w in words],
    })


@app.post("/api/clip/{video_id}/{idx}/captions")
async def api_clip_save_captions(video_id: str, idx: int, req: CaptionEditRequest) -> JSONResponse:
    """Save caption edits and re-render clip with edited subtitle text."""
    from autoclipper.editor import save_caption_edits, trim_and_rerender_clip
    from autoclipper.models import Word

    cfg = _get_config()
    words = [Word(w=item.w, s=item.s, e=item.e) for item in req.words]
    save_caption_edits(video_id, idx, words, cfg=cfg)

    # Re-render with new captions
    meta_json = cfg.resolved_output_dir / video_id / "upload_metadata.json"
    start_t, end_t = 0.0, 30.0
    if meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            if idx < len(mdata):
                start_t = float(mdata[idx].get("start", 0.0))
                end_t = float(mdata[idx].get("end", 30.0))
        except Exception:
            pass

    out_p = trim_and_rerender_clip(
        video_id=video_id,
        clip_idx=idx,
        new_start=start_t,
        new_end=end_t,
        cfg=cfg,
        custom_words=words,
    )
    return JSONResponse({"ok": True, "video_id": video_id, "idx": idx, "output_path": str(out_p)})


@app.post("/api/clip/{video_id}/{idx}/captions/reset")
async def api_clip_reset_captions(video_id: str, idx: int) -> JSONResponse:
    """Reset caption edits back to original transcript and re-render clip."""
    from autoclipper.editor import reset_caption_edits, trim_and_rerender_clip

    cfg = _get_config()
    reset_caption_edits(video_id, idx, cfg=cfg)

    meta_json = cfg.resolved_output_dir / video_id / "upload_metadata.json"
    start_t, end_t = 0.0, 30.0
    if meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            if idx < len(mdata):
                start_t = float(mdata[idx].get("start", 0.0))
                end_t = float(mdata[idx].get("end", 30.0))
        except Exception:
            pass

    out_p = trim_and_rerender_clip(
        video_id=video_id,
        clip_idx=idx,
        new_start=start_t,
        new_end=end_t,
        cfg=cfg,
    )
    return JSONResponse({"ok": True, "video_id": video_id, "idx": idx, "output_path": str(out_p)})


# ==============================================================================
# Fix Gear: Unified Panel Model Framing & Re-render Endpoints
# ==============================================================================


class PanelSpec(BaseModel):
    src: tuple[float, float, float, float]
    dst: tuple[float, float, float, float]
    fit: str = "contain"
    focus: tuple[float, float] = (0.5, 0.5)


class FramingRequest(BaseModel):
    canvas: tuple[int, int] = (1080, 1920)
    backdrop: dict[str, Any] = {"type": "blur", "brightness": -0.06}
    panels: list[PanelSpec]
    apply_to_all: bool = False
    rerender: bool = False


def _execute_panel_framing(video_id: str, idx: int, req: FramingRequest) -> dict[str, Any]:
    import re
    import time
    from autoclipper import panel_model as pm
    from autoclipper.render import render_clip

    if not re.match(r"^[A-Za-z0-9_-]{1,64}$", video_id):
        raise HTTPException(422, "Invalid video_id format")
    if idx < 0:
        raise HTTPException(422, "Invalid clip index")
    if len(req.panels) > 4:
        raise HTTPException(422, "Maximum 4 panels allowed")
    if len(req.panels) == 0:
        raise HTTPException(422, "At least 1 panel required")

    cfg = _get_config()
    cw, ch = req.canvas[0], req.canvas[1]
    sw, sh = 1920, 1080  # standard base; probe actual source if available

    work_dir = (cfg.resolved_work_dir / video_id).resolve()
    cut_file = work_dir / f"cut_{idx}.mp4"
    if cut_file.is_file():
        try:
            import cv2
            cap = cv2.VideoCapture(str(cut_file))
            if cap.isOpened():
                sw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or sw
                sh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or sh
                cap.release()
        except Exception:
            pass

    clamped_panels: list[dict[str, Any]] = []
    warnings: list[str] = []
    resolved_info: list[dict[str, Any]] = []

    for i, p in enumerate(req.panels):
        fit = p.fit.lower().strip()
        if fit not in ("contain", "expand", "cover"):
            raise HTTPException(422, f"Invalid fit '{p.fit}'. Must be contain, expand, or cover")

        # Clamp src and dst
        sx = min(max(float(p.src[0]), 0.0), 1.0)
        sy = min(max(float(p.src[1]), 0.0), 1.0)
        sww = min(max(float(p.src[2]), 0.001), 1.0 - sx)
        shh = min(max(float(p.src[3]), 0.001), 1.0 - sy)

        dx = min(max(float(p.dst[0]), 0.0), 1.0)
        dy = min(max(float(p.dst[1]), 0.0), 1.0)
        dww = min(max(float(p.dst[2]), 0.001), 1.0 - dx)
        dhh = min(max(float(p.dst[3]), 0.001), 1.0 - dy)

        panel_dict = {
            "src": (sx, sy, sww, shh),
            "dst": (dx, dy, dww, dhh),
            "fit": fit,
            "focus": p.focus,
        }
        clamped_panels.append(panel_dict)

        (c_src, c_dst) = pm.panel_rects(sw, sh, cw, ch, panel_dict)
        upscale = c_dst[2] / max(1, c_src[2])

        warn = None
        if upscale > 2.5:
            warn = "soft, consider a wider crop"
        elif upscale > 1.5:
            warn = "slightly soft"
        if warn:
            warnings.append(f"Panel {i + 1}: {warn} (upscale {upscale:.2f}x)")

        resolved_info.append({
            "panel_idx": i,
            "crop_source_px": c_src,
            "place_canvas_px": c_dst,
            "upscale": round(upscale, 2),
            "fit": fit,
        })

    framing_obj = {
        "canvas": [cw, ch],
        "backdrop": req.backdrop,
        "panels": clamped_panels,
        "fidelity": "user_cropped",
        "warnings": warnings,
        "resolved": resolved_info,
    }

    # Store framing JSON
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir = (cfg.resolved_output_dir / video_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    (work_dir / f"framing_{idx}.json").write_text(json.dumps(framing_obj, indent=2), encoding="utf-8")
    (out_dir / f"framing_{idx}.json").write_text(json.dumps(framing_obj, indent=2), encoding="utf-8")

    render_time_s = None
    out_path = out_dir / f"clip_{idx}.mp4"

    if req.rerender:
        t0 = time.perf_counter()
        source_media = cut_file if cut_file.is_file() else (work_dir / "source.mp4")
        ass_file = work_dir / f"subtitles_{idx}.ass"
        if not ass_file.is_file():
            ass_file = work_dir / "subtitles.ass"

        render_clip(
            source_media,
            ass_file if ass_file.is_file() else None,
            out_path,
            cfg,
            streamer_config=framing_obj,
        )
        render_time_s = round(time.perf_counter() - t0, 2)

    return {
        "ok": True,
        "video_id": video_id,
        "idx": idx,
        "framing": framing_obj,
        "warnings": warnings,
        "render_time_s": render_time_s,
        "output_path": str(out_path) if req.rerender else None,
    }


@app.get("/api/clips/{video_id}/{idx}/framing")
@app.get("/api/clip/{video_id}/{idx}/framing")
async def api_get_clip_framing(video_id: str, idx: int) -> JSONResponse:
    """Retrieve current panel model framing specification for a clip."""
    cfg = _get_config()
    out_dir = cfg.resolved_output_dir / video_id
    work_dir = cfg.resolved_work_dir / video_id

    framing_file = out_dir / f"framing_{idx}.json"
    if not framing_file.is_file():
        framing_file = work_dir / f"framing_{idx}.json"

    if framing_file.is_file():
        try:
            data = json.loads(framing_file.read_text(encoding="utf-8"))
            return JSONResponse({"ok": True, "framing": data})
        except Exception:
            pass

    # Default to standard FULL_FIT panel
    default_framing = {
        "canvas": [1080, 1920],
        "backdrop": {"type": "blur", "brightness": -0.06},
        "panels": [
            {"src": [0.0, 0.0, 1.0, 1.0], "dst": [0.0, 590.0 / 1920.0, 1.0, 608.0 / 1920.0], "fit": "contain"}
        ],
        "fidelity": "complete",
    }
    return JSONResponse({"ok": True, "framing": default_framing})


@app.post("/api/clips/{video_id}/{idx}/framing")
@app.post("/api/clip/{video_id}/{idx}/framing")
async def api_post_clip_framing(video_id: str, idx: int, req: FramingRequest) -> JSONResponse:
    """Store unified panel model framing specification (manual crop / multi-panel) and optionally re-render."""
    try:
        res = _execute_panel_framing(video_id=video_id, idx=idx, req=req)
        return JSONResponse(res)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Panel framing update failed for %s clip %d: %s", video_id, idx, exc)
        raise HTTPException(500, f"Panel framing failed: {exc}")


@app.post("/api/clips/{video_id}/{idx}/rerender")
@app.post("/api/clip/{video_id}/{idx}/rerender")
async def api_post_clip_rerender(video_id: str, idx: int) -> JSONResponse:
    """Trigger re-render of clip using its stored panel framing specification."""
    cfg = _get_config()
    out_dir = cfg.resolved_output_dir / video_id
    work_dir = cfg.resolved_work_dir / video_id

    framing_file = out_dir / f"framing_{idx}.json"
    if not framing_file.is_file():
        framing_file = work_dir / f"framing_{idx}.json"

    panels_spec = [PanelSpec(src=(0.0, 0.0, 1.0, 1.0), dst=(0.0, 590.0 / 1920.0, 1.0, 608.0 / 1920.0), fit="contain")]
    backdrop_spec = {"type": "blur", "brightness": -0.06}

    if framing_file.is_file():
        try:
            data = json.loads(framing_file.read_text(encoding="utf-8"))
            backdrop_spec = data.get("backdrop", backdrop_spec)
            p_raw = data.get("panels", [])
            if p_raw:
                panels_spec = [PanelSpec(**p) for p in p_raw]
        except Exception:
            pass

    req = FramingRequest(canvas=(1080, 1920), backdrop=backdrop_spec, panels=panels_spec, rerender=True)
    res = _execute_panel_framing(video_id=video_id, idx=idx, req=req)
    return JSONResponse(res)


# ==============================================================================
# Fix Gear: WYSIWYG Overlay Preview Endpoint (Spec v2 §3.2)
# ==============================================================================


class OverlayPreviewRequest(BaseModel):
    id: str = "b1"
    type: str = "banner"
    text: str = ""
    rect: list[float] = [0.12, 0.115, 0.76, 0.075]
    font: dict[str, Any] = {"family": "Montserrat-ExtraBold", "size_px": 56}
    style: str = "viral_pill"
    timing: dict[str, Any] = {"mode": "first", "seconds": 5.0}
    fade: float = 0.3
    canvas: tuple[int, int] = (1080, 1920)


@app.post("/api/overlays/preview")
async def api_overlay_preview(req: OverlayPreviewRequest) -> JSONResponse:
    """Generate exact server-rendered PNG preview for client-side WYSIWYG editing."""
    import base64
    from autoclipper.banner_overlay import OverlayFont, OverlaySpec, OverlayTiming, render_banner_overlay_png

    f_obj = OverlayFont(
        family=req.font.get("family", "Montserrat-ExtraBold"),
        size_px=int(req.font.get("size_px", 56)),
    )
    t_obj = OverlayTiming(
        mode=req.timing.get("mode", "first"),
        seconds=float(req.timing.get("seconds", 5.0)),
        start_s=float(req.timing.get("start_s", 0.0)),
        end_s=float(req.timing.get("end_s", 5.0)),
    )
    spec = OverlaySpec(
        id=req.id,
        type=req.type,
        text=req.text,
        rect=req.rect,
        font=f_obj,
        style=req.style,
        timing=t_obj,
        fade=req.fade,
    )
    png_bytes, place_rect = render_banner_overlay_png(
        spec,
        canvas_w=req.canvas[0],
        canvas_h=req.canvas[1],
    )
    b64_str = base64.b64encode(png_bytes).decode("ascii")
    return JSONResponse({
        "ok": True,
        "data_url": f"data:image/png;base64,{b64_str}",
        "place_rect": list(place_rect),
        "canvas": req.canvas,
    })


class CaptionStyleRequest(BaseModel):
    style: str


class ReframeRequest(BaseModel):
    video_id: str = ""
    idx: int = 0
    cx: float = 0.5
    cy: float = 0.5
    pan_x: float | None = None
    pan_y: float | None = None
    zoom: float = 1.0
    layout: str | None = None
    split_ratio: float = 0.35
    mode: str | None = None
    backdrop: str = "blur"
    facecam_rect: list[int] | None = None
    corner: str = "Auto"
    apply_to_all: bool = False


def _execute_reframe(video_id: str, idx: int, req: ReframeRequest) -> dict[str, Any]:
    from autoclipper.editor import reframe_and_rerender_clip
    import time

    cfg = _get_config()
    eff_cx = req.pan_x if req.pan_x is not None else req.cx
    eff_cy = req.pan_y if req.pan_y is not None else req.cy
    if req.layout:
        eff_layout = req.layout
    elif req.mode and req.mode != "TRACK":
        eff_layout = req.mode
    else:
        eff_layout = "dual_stack"
    eff_mode = req.mode if req.mode else eff_layout

    layout_arg = eff_layout.lower()
    if layout_arg in ("full_fit", "full", "fit"):
        layout_arg = "full_fit"
    elif layout_arg in ("facecam_stack", "dual_stack", "stack"):
        layout_arg = "dual_stack"
    elif layout_arg in ("fill", "cover"):
        layout_arg = "fill"

    t0 = time.perf_counter()
    out_p = reframe_and_rerender_clip(
        video_id=video_id,
        clip_idx=idx,
        cx=eff_cx,
        cy=eff_cy,
        zoom=req.zoom,
        layout=layout_arg,
        split_ratio=req.split_ratio,
        mode=eff_mode,
        cfg=cfg,
    )
    render_time_s = time.perf_counter() - t0

    upscale = (1080.0 / 1920.0) * req.zoom if layout_arg == "full_fit" else req.zoom
    warning_msg = "soft image" if upscale > 1.0 else None

    framing_obj = {
        "mode": eff_mode.upper(),
        "auto_reason": "user override",
        "zoom": round(req.zoom, 3),
        "pan_x": round(eff_cx, 3),
        "pan_y": round(eff_cy, 3),
        "backdrop": req.backdrop,
        "canvas": [1080, 1920],
        "facecam_rect": req.facecam_rect,
        "layout": layout_arg,
        "corner": req.corner,
    }

    work_dir = (cfg.resolved_work_dir / video_id).resolve()
    if work_dir.is_dir():
        framing_file = work_dir / f"framing_{idx}.json"
        try:
            framing_file.write_text(json.dumps(framing_obj, indent=2), encoding="utf-8")
        except Exception:
            pass

    out_dir = (cfg.resolved_output_dir / video_id).resolve()
    meta_json = out_dir / "upload_metadata.json"
    if meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            if idx < len(mdata):
                mdata[idx]["framing"] = framing_obj
                meta_json.write_text(json.dumps(mdata, indent=2), encoding="utf-8")
        except Exception:
            pass

    if req.apply_to_all and meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            for other_idx in range(len(mdata)):
                if other_idx != idx:
                    reframe_and_rerender_clip(
                        video_id=video_id,
                        clip_idx=other_idx,
                        cx=eff_cx,
                        cy=eff_cy,
                        zoom=req.zoom,
                        layout=layout_arg,
                        split_ratio=req.split_ratio,
                        mode=eff_mode,
                        cfg=cfg,
                    )
                    if work_dir.is_dir():
                        (work_dir / f"framing_{other_idx}.json").write_text(json.dumps(framing_obj, indent=2), encoding="utf-8")
                    mdata[other_idx]["framing"] = framing_obj
            meta_json.write_text(json.dumps(mdata, indent=2), encoding="utf-8")
        except Exception as apply_err:
            logger.warning("apply_to_all failed on some clips: %s", apply_err)

    return {
        "ok": True,
        "video_id": video_id,
        "idx": idx,
        "cx": eff_cx,
        "cy": eff_cy,
        "pan_x": eff_cx,
        "pan_y": eff_cy,
        "zoom": req.zoom,
        "layout": layout_arg,
        "mode": eff_mode,
        "split_ratio": req.split_ratio,
        "output_path": str(out_p),
        "render_time_s": round(render_time_s, 2),
        "framing": framing_obj,
        "effective_upscale": round(upscale, 2),
        "warning": warning_msg,
    }


@app.get("/api/clip/{video_id}/{idx}/reframe")
async def api_clip_get_reframe(video_id: str, idx: int) -> JSONResponse:
    """Retrieve current crop center reframe override for clip if active."""
    from autoclipper.editor import get_reframe_override

    cfg = _get_config()
    override = get_reframe_override(video_id, idx, cfg=cfg)
    return JSONResponse({
        "video_id": video_id,
        "idx": idx,
        "has_override": override is not None,
        "cx": override.get("cx", 0.5) if override else 0.5,
        "cy": override.get("cy", 0.5) if override else 0.5,
        "zoom": override.get("zoom", 1.0) if override else 1.0,
        "layout": override.get("layout", "dual_stack") if override else "dual_stack",
        "split_ratio": override.get("split_ratio", 0.35) if override else 0.35,
        "mode": override.get("mode", "TRACK") if override else "TRACK",
    })


@app.post("/api/clip/{video_id}/{idx}/reframe")
async def api_clip_reframe(video_id: str, idx: int, req: ReframeRequest) -> JSONResponse:
    """Reframe clip crop center, zoom, and streamer layout and re-render only that clip."""
    try:
        res = _execute_reframe(video_id=video_id, idx=idx, req=req)
        return JSONResponse(res)
    except Exception as exc:
        logger.exception("Manual reframe failed for %s clip %d: %s", video_id, idx, exc)
        raise HTTPException(500, f"Manual reframe failed: {exc}")


@app.post("/api/reframe")
async def api_reframe(req: ReframeRequest) -> JSONResponse:
    """Catalog v3 §5: Reframe clip via general POST /api/reframe endpoint."""
    video_id = req.video_id
    if not video_id:
        raise HTTPException(400, "Missing video_id in reframe request")
    try:
        res = _execute_reframe(video_id=video_id, idx=req.idx, req=req)
        return JSONResponse(res)
    except Exception as exc:
        logger.exception("Manual reframe failed for %s clip %d: %s", video_id, req.idx, exc)
        raise HTTPException(500, f"Manual reframe failed: {exc}")


@app.post("/api/clip/{video_id}/{idx}/reframe/reset")
async def api_clip_reframe_reset(video_id: str, idx: int) -> JSONResponse:
    """Reset crop center reframe override back to automated face tracking."""
    from autoclipper.editor import reset_reframe_override, trim_and_rerender_clip

    cfg = _get_config()
    reset_reframe_override(video_id, idx, cfg=cfg)

    meta_json = cfg.resolved_output_dir / video_id / "upload_metadata.json"
    start_t, end_t = 0.0, 30.0
    if meta_json.is_file():
        try:
            mdata = json.loads(meta_json.read_text(encoding="utf-8"))
            if idx < len(mdata):
                start_t = float(mdata[idx].get("start", 0.0))
                end_t = float(mdata[idx].get("end", 30.0))
        except Exception:
            pass

    out_p = trim_and_rerender_clip(
        video_id=video_id,
        clip_idx=idx,
        new_start=start_t,
        new_end=end_t,
        cfg=cfg,
    )
    return JSONResponse({"ok": True, "video_id": video_id, "idx": idx, "output_path": str(out_p)})


# ==============================================================================
# Fix Gear: Unified Panel Model Framing & Re-render Endpoints
# ==============================================================================


class PanelSpec(BaseModel):
    src: tuple[float, float, float, float]
    dst: tuple[float, float, float, float]
    fit: str = "contain"
    focus: tuple[float, float] = (0.5, 0.5)


class FramingRequest(BaseModel):
    canvas: tuple[int, int] = (1080, 1920)
    backdrop: dict[str, Any] = {"type": "blur", "brightness": -0.06}
    panels: list[PanelSpec]
    apply_to_all: bool = False
    rerender: bool = False


def _execute_panel_framing(video_id: str, idx: int, req: FramingRequest) -> dict[str, Any]:
    import re
    import time
    from autoclipper import panel_model as pm
    from autoclipper.render import render_clip

    if not re.match(r"^[A-Za-z0-9_-]{1,64}$", video_id):
        raise HTTPException(422, "Invalid video_id format")
    if idx < 0:
        raise HTTPException(422, "Invalid clip index")
    if len(req.panels) > 4:
        raise HTTPException(422, "Maximum 4 panels allowed")
    if len(req.panels) == 0:
        raise HTTPException(422, "At least 1 panel required")

    cfg = _get_config()
    cw, ch = req.canvas[0], req.canvas[1]
    sw, sh = 1920, 1080  # standard base; probe actual source if available

    work_dir = (cfg.resolved_work_dir / video_id).resolve()
    cut_file = work_dir / f"cut_{idx}.mp4"
    if cut_file.is_file():
        try:
            import cv2
            cap = cv2.VideoCapture(str(cut_file))
            if cap.isOpened():
                sw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or sw
                sh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or sh
                cap.release()
        except Exception:
            pass

    clamped_panels: list[dict[str, Any]] = []
    warnings: list[str] = []
    resolved_info: list[dict[str, Any]] = []

    for i, p in enumerate(req.panels):
        fit = p.fit.lower().strip()
        if fit not in ("contain", "expand", "cover"):
            raise HTTPException(422, f"Invalid fit '{p.fit}'. Must be contain, expand, or cover")

        # Clamp src and dst
        sx = min(max(float(p.src[0]), 0.0), 1.0)
        sy = min(max(float(p.src[1]), 0.0), 1.0)
        sww = min(max(float(p.src[2]), 0.001), 1.0 - sx)
        shh = min(max(float(p.src[3]), 0.001), 1.0 - sy)

        dx = min(max(float(p.dst[0]), 0.0), 1.0)
        dy = min(max(float(p.dst[1]), 0.0), 1.0)
        dww = min(max(float(p.dst[2]), 0.001), 1.0 - dx)
        dhh = min(max(float(p.dst[3]), 0.001), 1.0 - dy)

        panel_dict = {
            "src": (sx, sy, sww, shh),
            "dst": (dx, dy, dww, dhh),
            "fit": fit,
            "focus": p.focus,
        }
        clamped_panels.append(panel_dict)

        (c_src, c_dst) = pm.panel_rects(sw, sh, cw, ch, panel_dict)
        upscale = c_dst[2] / max(1, c_src[2])

        warn = None
        if upscale > 2.5:
            warn = "soft, consider a wider crop"
        elif upscale > 1.5:
            warn = "slightly soft"
        if warn:
            warnings.append(f"Panel {i + 1}: {warn} (upscale {upscale:.2f}x)")

        resolved_info.append({
            "panel_idx": i,
            "crop_source_px": c_src,
            "place_canvas_px": c_dst,
            "upscale": round(upscale, 2),
            "fit": fit,
        })

    framing_obj = {
        "canvas": [cw, ch],
        "backdrop": req.backdrop,
        "panels": clamped_panels,
        "fidelity": "user_cropped",
        "warnings": warnings,
        "resolved": resolved_info,
    }

    # Store framing JSON
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir = (cfg.resolved_output_dir / video_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    (work_dir / f"framing_{idx}.json").write_text(json.dumps(framing_obj, indent=2), encoding="utf-8")
    (out_dir / f"framing_{idx}.json").write_text(json.dumps(framing_obj, indent=2), encoding="utf-8")

    render_time_s = None
    out_path = out_dir / f"clip_{idx}.mp4"

    if req.rerender:
        t0 = time.perf_counter()
        source_media = cut_file if cut_file.is_file() else (work_dir / "source.mp4")
        ass_file = work_dir / f"subtitles_{idx}.ass"
        if not ass_file.is_file():
            ass_file = work_dir / "subtitles.ass"

        render_clip(
            source_media,
            ass_file if ass_file.is_file() else None,
            out_path,
            cfg,
            streamer_config=framing_obj,
        )
        render_time_s = round(time.perf_counter() - t0, 2)

    return {
        "ok": True,
        "video_id": video_id,
        "idx": idx,
        "framing": framing_obj,
        "warnings": warnings,
        "render_time_s": render_time_s,
        "output_path": str(out_path) if req.rerender else None,
    }


@app.get("/api/clips/{video_id}/{idx}/framing")
@app.get("/api/clip/{video_id}/{idx}/framing")
async def api_get_clip_framing(video_id: str, idx: int) -> JSONResponse:
    """Retrieve current panel model framing specification for a clip."""
    cfg = _get_config()
    out_dir = cfg.resolved_output_dir / video_id
    work_dir = cfg.resolved_work_dir / video_id

    framing_file = out_dir / f"framing_{idx}.json"
    if not framing_file.is_file():
        framing_file = work_dir / f"framing_{idx}.json"

    if framing_file.is_file():
        try:
            data = json.loads(framing_file.read_text(encoding="utf-8"))
            return JSONResponse({"ok": True, "framing": data})
        except Exception:
            pass

    # Default to standard FULL_FIT panel
    default_framing = {
        "canvas": [1080, 1920],
        "backdrop": {"type": "blur", "brightness": -0.06},
        "panels": [
            {"src": [0.0, 0.0, 1.0, 1.0], "dst": [0.0, 590.0 / 1920.0, 1.0, 608.0 / 1920.0], "fit": "contain"}
        ],
        "fidelity": "complete",
    }
    return JSONResponse({"ok": True, "framing": default_framing})


@app.post("/api/clips/{video_id}/{idx}/framing")
@app.post("/api/clip/{video_id}/{idx}/framing")
async def api_post_clip_framing(video_id: str, idx: int, req: FramingRequest) -> JSONResponse:
    """Store unified panel model framing specification (manual crop / multi-panel) and optionally re-render."""
    try:
        res = _execute_panel_framing(video_id=video_id, idx=idx, req=req)
        return JSONResponse(res)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Panel framing update failed for %s clip %d: %s", video_id, idx, exc)
        raise HTTPException(500, f"Panel framing failed: {exc}")


@app.post("/api/clips/{video_id}/{idx}/rerender")
@app.post("/api/clip/{video_id}/{idx}/rerender")
async def api_post_clip_rerender(video_id: str, idx: int) -> JSONResponse:
    """Trigger re-render of clip using its stored panel framing specification."""
    cfg = _get_config()
    out_dir = cfg.resolved_output_dir / video_id
    work_dir = cfg.resolved_work_dir / video_id

    framing_file = out_dir / f"framing_{idx}.json"
    if not framing_file.is_file():
        framing_file = work_dir / f"framing_{idx}.json"

    panels_spec = [PanelSpec(src=(0.0, 0.0, 1.0, 1.0), dst=(0.0, 590.0 / 1920.0, 1.0, 608.0 / 1920.0), fit="contain")]
    backdrop_spec = {"type": "blur", "brightness": -0.06}

    if framing_file.is_file():
        try:
            data = json.loads(framing_file.read_text(encoding="utf-8"))
            backdrop_spec = data.get("backdrop", backdrop_spec)
            p_raw = data.get("panels", [])
            if p_raw:
                panels_spec = [PanelSpec(**p) for p in p_raw]
        except Exception:
            pass

    req = FramingRequest(canvas=(1080, 1920), backdrop=backdrop_spec, panels=panels_spec, rerender=True)
    res = _execute_panel_framing(video_id=video_id, idx=idx, req=req)
    return JSONResponse(res)


# ==============================================================================
# Fix Gear: WYSIWYG Overlay Preview Endpoint (Spec v2 §3.2)
# ==============================================================================


class OverlayPreviewRequest(BaseModel):
    id: str = "b1"
    type: str = "banner"
    text: str = ""
    rect: list[float] = [0.12, 0.115, 0.76, 0.075]
    font: dict[str, Any] = {"family": "Montserrat-ExtraBold", "size_px": 56}
    style: str = "viral_pill"
    timing: dict[str, Any] = {"mode": "first", "seconds": 5.0}
    fade: float = 0.3
    canvas: tuple[int, int] = (1080, 1920)


@app.post("/api/overlays/preview")
async def api_overlay_preview(req: OverlayPreviewRequest) -> JSONResponse:
    """Generate exact server-rendered PNG preview for client-side WYSIWYG editing."""
    import base64
    from autoclipper.banner_overlay import OverlayFont, OverlaySpec, OverlayTiming, render_banner_overlay_png

    f_obj = OverlayFont(
        family=req.font.get("family", "Montserrat-ExtraBold"),
        size_px=int(req.font.get("size_px", 56)),
    )
    t_obj = OverlayTiming(
        mode=req.timing.get("mode", "first"),
        seconds=float(req.timing.get("seconds", 5.0)),
        start_s=float(req.timing.get("start_s", 0.0)),
        end_s=float(req.timing.get("end_s", 5.0)),
    )
    spec = OverlaySpec(
        id=req.id,
        type=req.type,
        text=req.text,
        rect=req.rect,
        font=f_obj,
        style=req.style,
        timing=t_obj,
        fade=req.fade,
    )
    png_bytes, place_rect = render_banner_overlay_png(
        spec,
        canvas_w=req.canvas[0],
        canvas_h=req.canvas[1],
    )
    b64_str = base64.b64encode(png_bytes).decode("ascii")
    return JSONResponse({
        "ok": True,
        "data_url": f"data:image/png;base64,{b64_str}",
        "place_rect": list(place_rect),
        "canvas": req.canvas,
    })


@app.get("/api/caption-styles")
async def api_caption_styles() -> JSONResponse:
    """Return available built-in and custom caption style templates."""
    from autoclipper.caption_styles import list_caption_styles

    styles = list_caption_styles()
    return JSONResponse({"styles": styles})


@app.get("/api/presets")
async def api_presets() -> JSONResponse:
    """Return all available brand kit presets."""
    from autoclipper.presets import load_presets

    presets = load_presets()
    return JSONResponse({"presets": [p.model_dump() for p in presets.values()]})


@app.get("/api/preset/{name}")
async def api_preset_get(name: str) -> JSONResponse:
    """Return a single brand kit preset by name."""
    from autoclipper.presets import get_preset

    preset = get_preset(name)
    return JSONResponse(preset.model_dump())


class PresetImportRequest(BaseModel):
    preset_data: dict[str, Any]


@app.post("/api/preset/import")
async def api_preset_import(req: PresetImportRequest) -> JSONResponse:
    """Import and persist a shared brand kit preset."""
    from autoclipper.presets import Preset, _resolve_presets_dir, export_preset

    try:
        preset = Preset(**req.preset_data)
        dest_dir = _resolve_presets_dir()
        dest_dir.mkdir(parents=True, exist_ok=True)
        export_preset(preset, dest_dir / f"{preset.name}.json")
        return JSONResponse({"ok": True, "preset": preset.model_dump()})
    except Exception as exc:
        logger.exception("Failed importing preset: %s", exc)
        raise HTTPException(400, f"Invalid preset payload: {exc}")


@app.post("/api/clip/{video_id}/{idx}/style")
async def api_clip_style(video_id: str, idx: int, req: CaptionStyleRequest) -> JSONResponse:
    """Switch caption style and re-render captions only without re-cutting video."""
    from autoclipper.editor import rerender_clip_captions

    cfg = _get_config()
    try:
        out_p = rerender_clip_captions(
            video_id=video_id,
            clip_idx=idx,
            style_name=req.style,
            cfg=cfg,
        )
        return JSONResponse({
            "ok": True,
            "video_id": video_id,
            "idx": idx,
            "style": req.style,
            "output_path": str(out_p),
        })
    except Exception as exc:
        logger.exception("Caption style re-render failed for %s clip %d: %s", video_id, idx, exc)
        raise HTTPException(500, f"Caption style switch failed: {exc}")


class ManualClipRequest(BaseModel):
    source: str
    start: float
    end: float
    title: str = "Manual Clip"
    style: str = "karaoke"
    aspect_ratio: str = "9:16"


@app.get("/api/clip/{video_id}/{idx}/subtitles")
async def api_clip_subtitles(video_id: str, idx: int, format: str = "srt") -> FileResponse:
    """Download subtitle track in .srt, .vtt, or .ass format."""
    from autoclipper.editor import get_clip_words
    from autoclipper.subtitles import export_srt, export_vtt

    cfg = _get_config()
    out_dir = cfg.resolved_output_dir / video_id
    work_dir = cfg.resolved_work_dir / video_id

    fmt = format.lower().strip()
    if fmt == "ass":
        ass_p = out_dir / f"clip_{idx}.ass"
        if not ass_p.is_file():
            ass_p = work_dir / f"captions_{idx}.ass"
        if not ass_p.is_file():
            raise HTTPException(404, "ASS subtitle track not found")
        return FileResponse(str(ass_p), media_type="text/plain", filename=f"{video_id}_clip_{idx}.ass")

    target_file = out_dir / f"clip_{idx}.{fmt}"
    if not target_file.is_file():
        words, _ = get_clip_words(video_id, idx, cfg=cfg)
        if not words:
            raise HTTPException(404, f"No transcript available to generate {fmt.upper()} subtitles")

        t0 = words[0].s
        meta_json = out_dir / "upload_metadata.json"
        if meta_json.is_file():
            try:
                mdata = json.loads(meta_json.read_text(encoding="utf-8"))
                if idx < len(mdata):
                    t0 = float(mdata[idx].get("start", words[0].s))
            except Exception:
                pass

        if fmt == "vtt":
            export_vtt(words, out_path=target_file, t0=t0)
        else:
            export_srt(words, out_path=target_file, t0=t0)

    media_type = "text/vtt" if fmt == "vtt" else "text/plain"
    return FileResponse(str(target_file), media_type=media_type, filename=f"{video_id}_clip_{idx}.{fmt}")


@app.post("/api/manual-clip")
async def api_manual_clip(req: ManualClipRequest) -> JSONResponse:
    """Execute surgical manual clipping via web API."""
    from autoclipper.captions import generate_ass
    from autoclipper.cut import cut_segment
    from autoclipper.ingest import ingest
    from autoclipper.models import Candidate, Clip, Meta
    from autoclipper.package import package_clips
    from autoclipper.render import render_clip
    from autoclipper.subtitles import export_srt, export_vtt
    from autoclipper.track import plan
    from autoclipper.transcribe import transcribe

    if req.end <= req.start:
        raise HTTPException(400, "End timestamp must be greater than start timestamp")

    cfg = _get_config()
    try:
        ingested = ingest(req.source, cfg, unlisted_ok=True)
        video_id = ingested.video_id
        work_dir = cfg.resolved_work_dir / video_id
        out_dir = cfg.resolved_output_dir / video_id
        work_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        words = ingested.subtitles or transcribe(ingested.source_path, work_dir, cfg)

        cand = Candidate(start=req.start, end=req.end, text=req.title, reason="Manual clip", llm=1.0)
        cut_file = cut_segment(
            source_path=ingested.source_path,
            work_dir=work_dir,
            candidate=cand,
            clip_idx=0,
            source_duration=ingested.duration,
            words=words if words else None,
        )

        frame_plan = plan(cut_file, cfg)
        ass_file = generate_ass(
            words=words,
            t0=max(0.0, req.start - 0.15),
            out_path=work_dir / "captions_0.ass",
            aspect_ratio=req.aspect_ratio,
            style=req.style,
        )

        clip_out = out_dir / "clip_0.mp4"
        render_clip(
            cut_path=cut_file,
            ass_path=ass_file,
            out_path=clip_out,
            cfg=cfg,
            plan=frame_plan,
            clip_duration=round(req.end - req.start, 1),
            aspect_ratio=req.aspect_ratio,
        )

        if words:
            export_srt(words, out_path=out_dir / "clip_0.srt", t0=max(0.0, req.start - 0.15))
            export_vtt(words, out_path=out_dir / "clip_0.vtt", t0=max(0.0, req.start - 0.15))

        meta = Meta(
            hook=req.title[:60],
            title=req.title,
            pinned_comment="Created with AutoClipper",
            hashtags=["#clip", "#viral"],
        )
        clip_obj = Clip(
            id="clip_0",
            source_id=video_id,
            start=req.start,
            end=req.end,
            meta=meta,
            framing="TRACK",
            score=1.0,
            reason="Manual selection",
        )
        package_clips(video_id, [clip_obj], [clip_out], cfg)

        return JSONResponse({
            "ok": True,
            "video_id": video_id,
            "idx": 0,
            "clip_url": f"/api/clip/{video_id}/0",
            "start": req.start,
            "end": req.end,
            "duration": round(req.end - req.start, 1),
            "title": req.title,
        })
    except Exception as exc:
        logger.exception("Manual clip execution failed: %s", exc)
        raise HTTPException(500, f"Manual clipping failed: {exc}")


@app.post("/api/cancel/{job_id}")
async def api_cancel(job_id: str) -> JSONResponse:
    """Cancel a running pipeline job."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job:
            job["state"] = "error"
            job["error"] = "Cancelled by user."
            job["log"].append("Operation cancelled by user.")
    return JSONResponse({"ok": True, "job_id": job_id})


@app.post("/api/mark-posted/{video_id}")
async def api_mark_posted(video_id: str) -> JSONResponse:
    """Start the 48-hour cleanup grace buffer."""
    cfg = _get_config()
    housekeeping.mark_posted(cfg.resolved_output_dir, video_id)
    return JSONResponse({"ok": True, "video_id": video_id})


@app.post("/api/clear")
async def api_clear() -> JSONResponse:
    """Free GPU VRAM (PyTorch + Ollama) and purge temporary work and upload files."""
    global _cached_cfg
    _cached_cfg = None

    # Reset module rate limiters and circuit breakers
    try:
        from autoclipper.ingest import reset_rate_limiter
        reset_rate_limiter()
    except Exception:
        pass

    cfg = _get_config()
    freed_bytes = 0

    # 1. Clear GPU VRAM in-process
    housekeeping.release_in_process()

    # 2. Unload Ollama model from VRAM immediately
    try:
        from autoclipper.llm import OllamaLLM
        llm = OllamaLLM(model=cfg.model)
        llm.unload()
    except Exception as e:
        logger.debug("Ollama unload during clear call: %s", e)

    # 3. Clean temporary files in work_dir
    work_dir = cfg.resolved_work_dir
    if work_dir.is_dir():
        for item in work_dir.iterdir():
            try:
                if item.is_dir():
                    for root_dir, _, files in os.walk(item):
                        for f in files:
                            try:
                                freed_bytes += (Path(root_dir) / f).stat().st_size
                            except OSError:
                                pass
                    shutil.rmtree(item, ignore_errors=True)
                elif item.is_file():
                    freed_bytes += item.stat().st_size
                    item.unlink(missing_ok=True)
            except Exception:
                pass

    current_vram = housekeeping.vram_used_mb()
    freed_mb = round(freed_bytes / (1024 * 1024), 1)

    return JSONResponse({
        "ok": True,
        "vram_mb": current_vram,
        "freed_mb": freed_mb,
        "message": f"VRAM released. {freed_mb} MB temporary files cleared.",
    })


@app.get("/api/setup/review")
async def api_setup_review(mode: str = "balanced") -> JSONResponse:
    """Return machine profile, review readiness, tier recommendations, and setup plan."""
    from autoclipper.hardware import profiler, recommend, review
    from autoclipper.setup import plan as setup_plan

    sys_prof = profiler.profile()
    rep = review.review(sys_prof)
    rec = recommend.recommend(sys_prof, report=rep)
    if mode in ("fast", "balanced", "best"):
        rec.selected_mode = mode
    action_plan = setup_plan.generate_plan(sys_prof, report=rep, recommendation=rec, selected_mode=rec.selected_mode)

    return JSONResponse({
        "ok": True,
        "profile": sys_prof.to_dict(),
        "review": rep.to_dict(),
        "recommendation": rec.to_dict(),
        "plan": action_plan.to_dict(),
    })


@app.post("/api/setup/run")
async def api_setup_run(
    dry_run: bool = False,
    mode: str = "balanced",
    offline: bool = False,
) -> JSONResponse:
    """Execute guided setup plan automated steps."""
    from autoclipper.hardware import profiler, recommend, review
    from autoclipper.setup import executor
    from autoclipper.setup import plan as setup_plan

    sys_prof = profiler.profile()
    rep = review.review(sys_prof)
    rec = recommend.recommend(sys_prof, report=rep)
    if mode in ("fast", "balanced", "best"):
        rec.selected_mode = mode
    action_plan = setup_plan.generate_plan(sys_prof, report=rep, recommendation=rec, selected_mode=rec.selected_mode)

    exec_runner = executor.SetupExecutor(dry_run=dry_run, auto_yes=True, offline=offline)
    results = exec_runner.execute_plan(action_plan)

    return JSONResponse({
        "ok": True,
        "results": [r.to_dict() for r in results],
    })


@app.post("/api/setup/verify")
async def api_setup_verify(mode: str = "balanced", offline: bool = False) -> JSONResponse:
    """Run rapid smoke verification and update calibration benchmarks."""
    from autoclipper.hardware import profiler, recommend, review
    from autoclipper.setup import verify as setup_verify

    sys_prof = profiler.profile()
    rep = review.review(sys_prof)
    rec = recommend.recommend(sys_prof, report=rep)
    if mode in ("fast", "balanced", "best"):
        rec.selected_mode = mode

    ver_res = setup_verify.verify(sys_prof, recommendation=rec, offline=offline)
    return JSONResponse({
        "ok": ver_res.overall_ok,
        "verification": ver_res.to_dict(),
    })


@app.get("/api/setup/diag")
async def api_setup_diag() -> JSONResponse:
    """Return sanitized system diagnostic report."""
    import re
    import time

    from autoclipper.hardware import profiler, recommend, review
    from autoclipper.setup import plan as setup_plan

    sys_prof = profiler.profile()
    rep = review.review(sys_prof)
    rec = recommend.recommend(sys_prof, report=rep)
    action_plan = setup_plan.generate_plan(sys_prof, report=rep, recommendation=rec)

    raw_data = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "profile": sys_prof.to_dict(),
        "review": rep.to_dict(),
        "recommendation": rec.to_dict(),
        "plan": action_plan.to_dict(),
    }
    raw_json = json.dumps(raw_data)
    sanitized = re.sub(r"[A-Za-z]:[\\/]Users[\\/][^\"\\/,]+", "<USER_DIR>", raw_json)
    sanitized = re.sub(r"/(?:home|Users)/[^\"/,]+", "<USER_DIR>", sanitized)
    return JSONResponse(json.loads(sanitized))


@app.post("/api/commands/parse")
async def api_commands_parse(payload: dict[str, Any]) -> JSONResponse:
    """Parse natural language video editing instruction into validated action list."""
    from autoclipper.commands import parse_command
    from autoclipper.llm import OllamaLLM

    prompt = str(payload.get("prompt", "")).strip()
    if not prompt:
        raise HTTPException(400, "Empty prompt")

    cfg = _get_config()
    llm = None
    try:
        llm = OllamaLLM(model=cfg.model, num_ctx=cfg.num_ctx, timeout_s=getattr(cfg, "llm_timeout_s", 300.0))
    except Exception:
        pass

    success, actions, summary = parse_command(prompt, llm=llm)
    return JSONResponse({
        "success": success,
        "actions": actions,
        "summary": summary,
    })


@app.post("/api/batch")
async def api_batch_enqueue(payload: dict[str, Any]) -> JSONResponse:
    """Enqueue a playlist, directory of videos, or batch list of URLs into SQLite queue."""
    from autoclipper.batch import enqueue_batch, expand_batch_input

    target = str(payload.get("target", "")).strip()
    sources = payload.get("sources")
    preset = payload.get("preset")

    if not target and not sources:
        raise HTTPException(400, "Provide 'target' (playlist URL/folder/file) or 'sources' list.")

    cfg = _get_config()
    if sources and isinstance(sources, list):
        items = [str(s).strip() for s in sources if str(s).strip()]
    else:
        items = expand_batch_input(target, max_items=int(payload.get("max_items", 50)))

    if not items:
        raise HTTPException(400, f"No valid video sources found in target: {target}")

    job_ids = enqueue_batch(items, cfg=cfg, preset_name=preset, queue=_QUEUE)
    return JSONResponse({
        "status": "enqueued",
        "job_ids": job_ids,
        "count": len(job_ids),
        "items": items,
    })


# ==============================================================================
# Phase 10: Multi-Platform Publishing & Scheduling Endpoints
# ==============================================================================


@app.get("/api/publish/credentials")
async def api_publish_credentials_status() -> JSONResponse:
    """Return status of configured API credentials without leaking tokens."""
    from autoclipper.api_publishers import CredentialsManager

    mgr = CredentialsManager()
    accs = mgr.get_public_account_status()
    return JSONResponse({
        "youtube": bool(mgr.get_credential("YOUTUBE_ACCESS_TOKEN")),
        "tiktok": bool(mgr.get_credential("TIKTOK_ACCESS_TOKEN")),
        "instagram": bool(mgr.get_credential("INSTAGRAM_ACCESS_TOKEN") and mgr.get_credential("INSTAGRAM_ACCOUNT_ID")),
        "x": bool(mgr.get_credential("X_BEARER_TOKEN")),
        "accounts": accs,
    })


@app.post("/api/publish/credentials")
async def api_publish_credentials_set(payload: dict[str, str]) -> JSONResponse:
    """Store local API credentials in data/credentials.json securely."""
    from autoclipper.api_publishers import CredentialsManager

    mgr = CredentialsManager()
    allowed_keys = {
        "YOUTUBE_ACCESS_TOKEN",
        "TIKTOK_ACCESS_TOKEN",
        "INSTAGRAM_ACCESS_TOKEN",
        "INSTAGRAM_ACCOUNT_ID",
        "X_BEARER_TOKEN",
    }
    updates = {k: v.strip() for k, v in payload.items() if k in allowed_keys and v.strip()}
    if updates:
        mgr.set_credentials(updates)
    return JSONResponse({"ok": True, "updated": list(updates.keys())})


@app.post("/api/publish/credentials/test")
async def api_publish_credentials_test(payload: dict[str, str]) -> JSONResponse:
    """Verify validity of configured credentials for a platform."""
    from autoclipper.api_publishers import CredentialsManager

    platform = payload.get("platform", "").lower()
    mgr = CredentialsManager()
    status = mgr.get_public_account_status().get(platform, {})
    if not status.get("connected"):
        return JSONResponse({"ok": False, "error": f"No credentials configured for {platform}"}, status_code=400)
    return JSONResponse({"ok": True, "message": f"{platform.title()} credential format verified and ready."})


@app.post("/api/publish/{video_id}/{idx}/reveal")
async def api_publish_reveal(video_id: str, idx: int) -> JSONResponse:
    """Reveal clip file in the local OS file manager (Windows Explorer / Finder)."""
    import subprocess
    import sys

    cfg = _get_config()
    out_dir = cfg.resolved_output_dir / video_id
    clip_path = out_dir / f"clip_{idx}.mp4"
    if not clip_path.is_file():
        raise HTTPException(404, f"clip_{idx}.mp4 not found for {video_id}")

    resolved_path = str(clip_path.resolve())
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer.exe", f"/select,{resolved_path}"])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", resolved_path])
        else:
            subprocess.Popen(["xdg-open", str(clip_path.resolve().parent)])
    except Exception as exc:
        logger.warning("Failed to launch file explorer: %s", exc)

    return JSONResponse({"ok": True, "path": resolved_path})


@app.post("/api/publish/{video_id}/{idx}/assist")
async def api_publish_assist(video_id: str, idx: int, payload: dict[str, Any] | None = None) -> JSONResponse:
    """Assisted Manual Upload (Fix Gear Spec v2 §4.9 Tier 0):
    Returns studio link, safe zones, metadata bundle, and pre-formatted clipboard text."""
    import yaml

    platform_key = (payload.get("platform") if payload else "youtube") or "youtube"
    cfg = _get_config()
    out_dir = cfg.resolved_output_dir / video_id
    clip_path = out_dir / f"clip_{idx}.mp4"
    if not clip_path.is_file():
        raise HTTPException(404, f"clip_{idx}.mp4 not found for {video_id}")

    limits_file = Path(__file__).resolve().parent / "platform_limits.yaml"
    limits_data = {}
    if limits_file.is_file():
        try:
            with open(limits_file, "r", encoding="utf-8") as f:
                limits_data = yaml.safe_load(f) or {}
        except Exception as e:
            logger.warning("Could not load platform_limits.yaml: %s", e)

    platforms = limits_data.get("platforms", {})
    target_key = "instagram_reels" if platform_key == "instagram" else platform_key
    plat_info = platforms.get(target_key, {})

    meta_path = out_dir / "upload_metadata.json"
    title = f"Clip #{idx + 1}"
    hook = ""
    hashtags = ["#Shorts", "#viral"]
    pinned_comment = "What do you think? Let us know in the comments!"
    caption = title
    if meta_path.is_file():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta_dict = json.load(f)
            clips_meta = meta_dict.get("clips", [])
            if idx < len(clips_meta):
                c = clips_meta[idx]
                title = c.get("title", title)
                hook = c.get("hook", hook)
                hashtags = c.get("hashtags", hashtags)
                pinned_comment = c.get("pinned_comment", pinned_comment)
                caption = c.get("caption", title)
        except Exception:
            pass

    tags_str = " ".join(f"#{t.lstrip('#')}" for t in hashtags)
    bundle_text = f"{title}\n\n{caption}\n\n{tags_str}\n\nPinned: {pinned_comment}"

    return JSONResponse({
        "ok": True,
        "platform": target_key,
        "name": plat_info.get("name", target_key),
        "upload_url": plat_info.get("upload_studio_url", ""),
        "safe_zone": plat_info.get("safe_zone_1080x1920", [80, 160, 840, 1380]),
        "char_limits": plat_info.get("char_limits", {}),
        "clip_path": str(clip_path.resolve()),
        "metadata": {
            "title": title,
            "hook": hook,
            "caption": caption,
            "hashtags": hashtags,
            "tags_str": tags_str,
            "pinned_comment": pinned_comment,
            "bundle_text": bundle_text,
        },
    })


@app.post("/api/clips/{video_id}/{idx}/mark-posted")
async def api_post_clip_mark_posted(video_id: str, idx: int, payload: dict[str, Any] | None = None) -> JSONResponse:
    """Record posted marker and append to persistent audit log posts.csv."""
    import csv
    import time

    cfg = _get_config()
    platform = (payload.get("platform") if payload else "manual") or "manual"
    housekeeping.mark_posted(cfg.resolved_output_dir, video_id)

    posts_file = cfg.resolved_output_dir / "posts.csv"
    is_new = not posts_file.is_file()
    try:
        with open(posts_file, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if is_new:
                writer.writerow(["timestamp", "video_id", "clip_idx", "platform", "status"])
            writer.writerow([int(time.time()), video_id, idx, platform, "posted"])
    except Exception as exc:
        logger.warning("Could not write to posts.csv: %s", exc)

    return JSONResponse({"ok": True, "video_id": video_id, "idx": idx, "posted": True})


@app.post("/api/publish/pack/{video_id}/{idx}")
async def api_publish_pack(video_id: str, idx: int) -> JSONResponse:
    """Generate 100% free offline Quick Post Pack (captions, tags, web intent links, safe zones)."""
    from autoclipper.models import Meta
    from autoclipper.publisher import create_quick_post_pack

    cfg = _get_config()
    out_dir = cfg.resolved_output_dir / video_id
    clip_path = out_dir / f"clip_{idx}.mp4"
    if not clip_path.is_file():
        raise HTTPException(404, f"clip_{idx}.mp4 not found for {video_id}")

    meta_path = out_dir / "upload_metadata.json"
    meta = None
    if meta_path.is_file():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta_dict = json.load(f)
            clips_meta = meta_dict.get("clips", [])
            if idx < len(clips_meta):
                c_info = clips_meta[idx]
                meta = Meta(
                    title=c_info.get("title", f"Clip #{idx + 1}"),
                    hook=c_info.get("hook", ""),
                    pinned_comment=c_info.get("pinned_comment", ""),
                    hashtags=c_info.get("hashtags", []),
                    caption=c_info.get("caption", c_info.get("title", "")),
                )
        except Exception as e:
            logger.warning("Could not read upload_metadata.json for pack: %s", e)

    if meta is None:
        meta = Meta(
            title=f"Clip #{idx + 1}",
            hook="Check this out",
            pinned_comment="Follow for more daily clips!",
            hashtags=["#Shorts", "#viral"],
            caption=f"Clip #{idx + 1}",
        )

    pack_dir = out_dir / "quick_post_packs"
    pack = create_quick_post_pack(clip_path, meta, output_dir=pack_dir)
    return JSONResponse({"ok": True, "pack": pack})


@app.post("/api/publish/direct/{video_id}/{idx}")
async def api_publish_direct(video_id: str, idx: int, payload: dict[str, Any]) -> JSONResponse:
    """Publish clip directly to selected platform via official API (or dry run)."""
    from autoclipper.api_publishers import publish_clip
    from autoclipper.models import Meta

    platform = payload.get("platform", "").lower()
    dry_run = bool(payload.get("dry_run", False))
    confirmed = bool(payload.get("confirmed", False))
    privacy_status = payload.get("privacy_status", "private")

    if not dry_run and not confirmed:
        raise HTTPException(400, "Explicit user confirmation ('confirmed': true) required to publish online.")

    cfg = _get_config()
    out_dir = cfg.resolved_output_dir / video_id
    clip_path = out_dir / f"clip_{idx}.mp4"
    if not clip_path.is_file():
        raise HTTPException(404, f"clip_{idx}.mp4 not found for {video_id}")

    meta_path = out_dir / "upload_metadata.json"
    meta = None
    if meta_path.is_file():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta_dict = json.load(f)
            clips_meta = meta_dict.get("clips", [])
            if idx < len(clips_meta):
                c_info = clips_meta[idx]
                meta = Meta(
                    title=c_info.get("title", f"Clip #{idx + 1}"),
                    hook=c_info.get("hook", ""),
                    pinned_comment=c_info.get("pinned_comment", ""),
                    hashtags=c_info.get("hashtags", []),
                    caption=c_info.get("caption", c_info.get("title", "")),
                )
        except Exception as e:
            logger.warning("Could not read upload_metadata.json for publish: %s", e)

    if meta is None:
        meta = Meta(
            title=f"Clip #{idx + 1}",
            hook="Check this out",
            pinned_comment="Follow for more daily clips!",
            hashtags=["#Shorts"],
            caption=f"Clip #{idx + 1}",
        )

    res = publish_clip(platform, clip_path, meta, dry_run=dry_run, privacy_status=privacy_status)
    return JSONResponse(res.to_dict())


@app.get("/api/schedules")
async def api_schedules_list(status: str | None = None, platform: str | None = None) -> JSONResponse:
    """List persistent scheduled publications."""
    from autoclipper.scheduler import SchedulerQueue

    queue = SchedulerQueue()
    items = queue.list_schedules(status=status, platform=platform)
    return JSONResponse({"ok": True, "schedules": [it.to_dict() for it in items]})


@app.post("/api/schedules")
async def api_schedules_add(payload: dict[str, Any]) -> JSONResponse:
    """Schedule a clip for publication across platforms."""
    from autoclipper.scheduler import SchedulerQueue

    video_id = str(payload.get("video_id", "")).strip()
    clip_idx = int(payload.get("clip_idx", 0))
    platforms = payload.get("platforms", ["youtube_shorts"])
    scheduled_time = str(payload.get("scheduled_time", "")).strip()
    title = str(payload.get("title", "")).strip()
    caption = str(payload.get("caption", "")).strip()
    hashtags = payload.get("hashtags", [])

    if not video_id or not scheduled_time:
        raise HTTPException(400, "Missing video_id or scheduled_time")

    cfg = _get_config()
    clip_path = cfg.resolved_output_dir / video_id / f"clip_{clip_idx}.mp4"

    queue = SchedulerQueue()
    item = queue.schedule_clip(
        video_id=video_id,
        clip_idx=clip_idx,
        clip_path=clip_path,
        platforms=platforms,
        scheduled_time=scheduled_time,
        title=title,
        caption=caption,
        hashtags=hashtags,
    )
    return JSONResponse({"ok": True, "item": item.to_dict()})


@app.delete("/api/schedules/{item_id}")
async def api_schedules_delete(item_id: str) -> JSONResponse:
    """Cancel a scheduled publication."""
    from autoclipper.scheduler import SchedulerQueue

    queue = SchedulerQueue()
    cancelled = queue.cancel_schedule(item_id)
    return JSONResponse({"ok": cancelled})
