"""Unified End-to-End Pipeline Runner for AutoClipper (Phase 6 Consolidation).

Shared by both CLI (`cli.py`) and Web Studio (`webapp.py`):
- Ingest -> Heatmap -> Subtitles Fast-Path / Whisper ASR -> Sentence Index ->
  LLM Candidates -> Multi-Modal Features -> Rerank -> Hooks -> Cut/Frame/Render -> Package -> Cleanup.
- Preserves Phase 5 JobQueue stage checkpoints & artifact tracking when a queue is provided.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from autoclipper import housekeeping
from autoclipper.candidates import build_heuristic_candidate_fallback, extract_candidates
from autoclipper.captions import generate_ass
from autoclipper.config import Config
from autoclipper.cut import cut_segment
from autoclipper.features import add_features
from autoclipper.framing_engine import (
    StreamerFramingConfig,
    StreamerLayout,
    auto_select_framing,
    get_framing_metadata,
    plan,
)
from autoclipper.heatmap import peaks, slice_words_around_peaks
from autoclipper.hooks import make_meta
from autoclipper.ingest import ingest
from autoclipper.llm import OllamaLLM
from autoclipper.models import Clip, Meta, Word
from autoclipper.package import package_clips
from autoclipper.render import render_clip
from autoclipper.rerank import rerank
from autoclipper.security.paths import resolve_video_dir
from autoclipper.textindex import build_sentences
from autoclipper.transcribe import transcribe

logger = logging.getLogger(__name__)


@dataclass
class PipelineOptions:
    source: str
    cfg: Config
    top_n: int = 3
    channel_id: str | None = None
    unlisted_ok: bool = False
    aspect_ratio: str = "9:16"
    caption_style: str = "karaoke"
    banner_style: str = "enabled"
    banner_visibility: str = "hook"
    custom_banner_text: str = ""
    cta_text: str = ""
    cta_visibility: str = "end"
    cta_image_path: Path | None = None
    cta_video_path: Path | None = None
    cta_video_mode: str = "stacked_below"
    cta_audio_mode: str = "mute"
    framing_pref: str = "auto"
    crf: int = 18
    use_heuristic_fallback: bool = False
    use_peak_slicing: bool = False
    verify_fidelity_checks: bool = False
    persist_cta_meta: bool = False
    render_banners: bool = False
    auto_select_frame_layout: bool = False
    pass_words_to_extract: bool = False
    pass_source_url_to_cut: bool = False
    keep_cuts: bool | None = None


@dataclass
class PipelineHooks:
    """Injectable stage callables (allows CLI/test patching without duplicating pipeline logic)."""

    sweep_fn: Callable[..., Any] = field(default=lambda: housekeeping.sweep)
    cleanup_fn: Callable[..., Any] = field(default=lambda: housekeeping.cleanup_after_render)
    ingest_fn: Callable[..., Any] = field(default=lambda: ingest)
    transcribe_fn: Callable[..., Any] = field(default=lambda: transcribe)
    build_sentences_fn: Callable[..., Any] = field(default=lambda: build_sentences)
    extract_candidates_fn: Callable[..., Any] = field(default=lambda: extract_candidates)
    add_features_fn: Callable[..., Any] = field(default=lambda: add_features)
    rerank_fn: Callable[..., Any] = field(default=lambda: rerank)
    make_meta_fn: Callable[..., Any] = field(default=lambda: make_meta)
    cut_segment_fn: Callable[..., Any] = field(default=lambda: cut_segment)
    plan_fn: Callable[..., Any] = field(default=lambda: plan)
    generate_ass_fn: Callable[..., Any] = field(default=lambda: generate_ass)
    render_clip_fn: Callable[..., Any] = field(default=lambda: render_clip)
    package_clips_fn: Callable[..., Any] = field(default=lambda: package_clips)
    llm_cls: type[OllamaLLM] = OllamaLLM


@dataclass
class PipelineResult:
    video_id: str
    work_dir: Path
    out_dir: Path
    ingested: Any
    clips: list[Clip]
    rendered_paths: list[Path]


def _default_hooks() -> PipelineHooks:
    import autoclipper.candidates as _cand_mod
    import autoclipper.captions as _cap_mod
    import autoclipper.cut as _cut_mod
    import autoclipper.features as _feat_mod
    import autoclipper.framing_engine as _frame_mod
    import autoclipper.hooks as _hooks_mod
    import autoclipper.ingest as _ingest_mod
    import autoclipper.package as _pkg_mod
    import autoclipper.render as _render_mod
    import autoclipper.rerank as _rerank_mod
    import autoclipper.textindex as _ti_mod
    import autoclipper.transcribe as _tr_mod

    return PipelineHooks(
        sweep_fn=lambda *a, **kw: housekeeping.sweep(*a, **kw),
        cleanup_fn=lambda *a, **kw: housekeeping.cleanup_after_render(*a, **kw),
        ingest_fn=lambda *a, **kw: _ingest_mod.ingest(*a, **kw),
        transcribe_fn=lambda *a, **kw: _tr_mod.transcribe(*a, **kw),
        build_sentences_fn=lambda *a, **kw: _ti_mod.build_sentences(*a, **kw),
        extract_candidates_fn=lambda *a, **kw: _cand_mod.extract_candidates(*a, **kw),
        add_features_fn=lambda *a, **kw: _feat_mod.add_features(*a, **kw),
        rerank_fn=lambda *a, **kw: _rerank_mod.rerank(*a, **kw),
        make_meta_fn=lambda *a, **kw: _hooks_mod.make_meta(*a, **kw),
        cut_segment_fn=lambda *a, **kw: _cut_mod.cut_segment(*a, **kw),
        plan_fn=lambda *a, **kw: _frame_mod.plan(*a, **kw),
        generate_ass_fn=lambda *a, **kw: _cap_mod.generate_ass(*a, **kw),
        render_clip_fn=lambda *a, **kw: _render_mod.render_clip(*a, **kw),
        package_clips_fn=lambda *a, **kw: _pkg_mod.package_clips(*a, **kw),
        llm_cls=OllamaLLM,
    )


def resolve_transcript_words(
    ingested: Any,
    work_dir: Path,
    cfg: Config,
    *,
    transcribe_fn: Callable[..., list[Word]] = transcribe,
    log_fn: Callable[[str], None] | None = None,
) -> tuple[list[Word], Path]:
    """Shared subtitle fast-path: reuse downloaded YouTube subtitles or cached JSON before Whisper ASR."""
    words_file = work_dir / "transcribe.json"
    if getattr(ingested, "subtitles", None):
        words = list(ingested.subtitles)
        if log_fn:
            log_fn("Reading the script...")
        try:
            words_data = [{"w": w.w, "s": w.s, "e": w.e} for w in words]
            words_file.write_text(json.dumps(words_data), encoding="utf-8")
        except Exception as exc:
            logger.debug("Failed to cache subtitles to %s: %s", words_file, exc)
        return words, words_file

    if words_file.is_file() and words_file.stat().st_size > 0:
        if log_fn:
            log_fn("Reading the script...")
        from autoclipper.editor import load_transcribed_words

        return load_transcribed_words(work_dir), words_file

    if log_fn:
        log_fn("Listening closely...")
    words = transcribe_fn(ingested.source_path, work_dir, cfg)
    return words, words_file


def _record_stage(queue: Any | None, method: str, *args: Any, **kwargs: Any) -> None:
    if queue is None:
        return
    try:
        getattr(queue, method)(*args, **kwargs)
    except Exception as exc:
        logger.debug("JobQueue %s failed: %s", method, exc)


def run_pipeline(
    opts: PipelineOptions,
    *,
    hooks: PipelineHooks | None = None,
    queue: Any | None = None,
    job_id: str | None = None,
    log_fn: Callable[[str], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
    stage_hash_fn: Callable[[str, dict[str, Any]], str] | None = None,
) -> PipelineResult | None:
    """Execute the end-to-end AutoClipper pipeline."""
    h = hooks or _default_hooks()
    cfg = opts.cfg

    def _log(msg: str) -> None:
        if log_fn:
            log_fn(msg)

    def _cancelled() -> bool:
        return bool(is_cancelled and is_cancelled())

    # Step 0: Startup sweep
    if _cancelled():
        return None
    _log("Warming up studio...")
    if queue and job_id:
        _record_stage(queue, "record_stage_start", job_id, "sweep", "")
    sweep_kwargs: dict[str, Any] = {
        "work_root": cfg.resolved_work_dir,
        "output_dir": cfg.resolved_output_dir,
        "min_free_gb": cfg.min_free_gb,
        "grace_hours": cfg.posted_grace_hours,
    }
    if queue is not None:
        sweep_kwargs["queue"] = queue
    h.sweep_fn(**sweep_kwargs)
    if queue and job_id:
        _record_stage(queue, "record_stage_complete", job_id, "sweep")

    # Step 1: Ingestion
    if _cancelled():
        return None
    _log("Fetching media...")
    ing_hash = (
        stage_hash_fn("ingest", {"source": opts.source, "channel": opts.channel_id or ""})
        if stage_hash_fn
        else ""
    )
    if queue and job_id:
        _record_stage(queue, "record_stage_start", job_id, "ingest", ing_hash)
    ingested = h.ingest_fn(
        opts.source,
        cfg,
        source_name=opts.channel_id or None,
        unlisted_ok=opts.unlisted_ok,
    )
    video_id = ingested.video_id
    work_dir = resolve_video_dir(cfg.resolved_work_dir, video_id)
    work_dir.mkdir(parents=True, exist_ok=True)
    if queue and job_id:
        _record_stage(queue, "record_stage_complete", job_id, "ingest", output_hash=str(ingested.source_path))
        _record_stage(queue, "record_artifact", job_id, "ingest", "source", ingested.source_path)

    # Step 2: Heatmap peaks
    if _cancelled():
        return None
    _log("Sensing the room...")
    heatmap_peaks = peaks(ingested.heatmap, duration=ingested.duration) if ingested.heatmap else None

    # Step 3: Subtitles fast-path or Whisper ASR
    if _cancelled():
        return None
    tr_hash = (
        stage_hash_fn(
            "transcribe",
            {"source_path": str(ingested.source_path), "whisper_model": getattr(cfg, "whisper_model", "large-v3-turbo")},
        )
        if stage_hash_fn
        else ""
    )
    if queue and job_id:
        _record_stage(queue, "record_stage_start", job_id, "transcribe", tr_hash)
    words, words_file = resolve_transcript_words(
        ingested,
        work_dir,
        cfg,
        transcribe_fn=h.transcribe_fn,
        log_fn=_log,
    )
    if queue and job_id:
        _record_stage(queue, "record_stage_complete", job_id, "transcribe", output_hash=str(words_file))
        if words_file.is_file():
            _record_stage(queue, "record_artifact", job_id, "transcribe", "transcript", words_file)

    # Step 4: Sentence Index
    if _cancelled():
        return None
    if opts.use_peak_slicing and heatmap_peaks and ingested.duration > 300.0:
        words_for_llm = slice_words_around_peaks(words, heatmap_peaks)
        _log("Distilling key moments...")
    else:
        words_for_llm = words
    _log("Composing story beats...")
    sentences = h.build_sentences_fn(words_for_llm)

    # Step 5: LLM moment selection + fusion + rerank
    if _cancelled():
        return None
    _log("Cooking up highlights...")
    llm = h.llm_cls(
        model=cfg.model,
        num_ctx=cfg.num_ctx,
        timeout_s=getattr(cfg, "llm_timeout_s", 300.0),
        expected_digest=getattr(cfg, "ollama_model_digest", None),
        require_digest=getattr(cfg, "require_ollama_digest", False),
    )
    try:
        extract_kwargs: dict[str, Any] = {"heatmap_peaks": heatmap_peaks}
        if opts.pass_words_to_extract:
            extract_kwargs["words"] = words
        candidates = h.extract_candidates_fn(sentences, llm, cfg, **extract_kwargs)
        if _cancelled():
            return None
        enriched_cands = h.add_features_fn(
            candidates,
            words=words,
            audio_path=ingested.source_path,
            heat=heatmap_peaks,
            weights=getattr(cfg, "scoring_weights", None),
        )
        if _cancelled():
            return None
        selected_cands = h.rerank_fn(enriched_cands, llm, top_n=opts.top_n)
        if _cancelled():
            return None
        if opts.use_heuristic_fallback and not selected_cands and sentences:
            _log("Refining the best takes...")
            fallback_cands = build_heuristic_candidate_fallback(sentences, cfg, words=words, min_clips=opts.top_n)
            selected_cands = fallback_cands[: opts.top_n]
        clip_metas = [h.make_meta_fn(cand, llm) for cand in selected_cands]
    finally:
        llm.unload()
        _log("Clearing the stage...")

    if not selected_cands:
        return PipelineResult(
            video_id=video_id,
            work_dir=work_dir,
            out_dir=cfg.resolved_output_dir,
            ingested=ingested,
            clips=[],
            rendered_paths=[],
        )

    # Step 6-8: Cut, Frame, Caption, Render
    rendered_clips: list[Path] = []
    final_clips: list[Clip] = []
    burn_captions = opts.caption_style != "none"

    for idx, cand in enumerate(selected_cands):
        if _cancelled():
            return None
        _log(f"Crafting clip {idx + 1} of {len(selected_cands)}...")
        cut_kwargs: dict[str, Any] = {
            "source_path": ingested.source_path,
            "work_dir": work_dir,
            "candidate": cand,
            "clip_idx": idx,
            "source_duration": ingested.duration,
        }
        if opts.pass_source_url_to_cut:
            cut_kwargs["source_url"] = ingested.source_url if getattr(ingested, "is_remote", False) else None
        else:
            cut_kwargs["crf"] = opts.crf

        cut_file = h.cut_segment_fn(**cut_kwargs)
        frame_plan = h.plan_fn(cut_file, cfg)

        chosen_mode = frame_plan.mode[0] if frame_plan and frame_plan.mode else "TRACK"
        streamer_cfg = None
        sw, sh = 1920, 1080

        if opts.auto_select_frame_layout:
            import cv2

            probe_cap = cv2.VideoCapture(str(cut_file))
            if probe_cap.isOpened():
                sw = int(probe_cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 1920
                sh = int(probe_cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 1080
                probe_cap.release()

            chosen_mode, _reason, _conf, cam_rect = auto_select_framing(
                sw=sw,
                sh=sh,
                channel_id=opts.channel_id or video_id,
                content_profile="gaming",
                aspect_ratio=opts.aspect_ratio,
                pref_mode=opts.framing_pref,
            )
            if opts.aspect_ratio == "9:16":
                if chosen_mode == "FACECAM_STACK":
                    cam_tuple = cam_rect.to_tuple() if (cam_rect and hasattr(cam_rect, "to_tuple")) else cam_rect
                    streamer_cfg = StreamerFramingConfig(
                        layout=StreamerLayout.DUAL_STACK,
                        split_ratio=0.35,
                        zoom=1.0,
                        pan_x=0.5,
                        pan_y=0.5,
                        facecam_roi=(
                            (cam_tuple[0] / sw, cam_tuple[1] / sh, cam_tuple[2] / sw, cam_tuple[3] / sh)
                            if cam_tuple
                            else None
                        ),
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
            opts.cta_video_path
            and Path(opts.cta_video_path).is_file()
            and opts.cta_video_mode in ("stacked_below", "stacked")
            and opts.aspect_ratio in ("9:16", "4:5")
        )
        ass_kwargs: dict[str, Any] = {
            "words": words,
            "t0": max(0.0, cand.start - 0.15),
            "out_path": work_dir / f"captions_{idx}.ass",
            "font_name": getattr(cfg, "caption_font", "Montserrat ExtraBold"),
            "font_size": getattr(cfg, "caption_size", None),
            "aspect_ratio": opts.aspect_ratio,
        }
        if opts.auto_select_frame_layout:
            ass_kwargs["is_stacked"] = is_stacked

        ass_file = h.generate_ass_fn(**ass_kwargs) if burn_captions else None
        out_clip_path = work_dir / f"clip_{idx}.mp4"
        meta = (
            clip_metas[idx]
            if idx < len(clip_metas)
            else Meta(
                hook=cand.reason[:60],
                title=f"Viral Moment: {cand.text[:30]}...",
                pinned_comment="Drop your thoughts below!",
                hashtags=["#shorts", "#viral", "#clips"],
            )
        )

        banner_png_path: Path | None = None
        cta_png_path: Path | None = None
        if opts.render_banners:
            if opts.banner_style != "none" and opts.banner_visibility != "none":
                try:
                    from PIL import Image

                    from autoclipper.banner_renderer import render_banner_pill

                    banner_txt = (
                        opts.custom_banner_text.strip()
                        if opts.custom_banner_text.strip()
                        else (meta.hook or cand.reason[:60])
                    )
                    pill_rgba, _ = render_banner_pill(banner_txt, aspect_ratio=opts.aspect_ratio)
                    banner_png_path = work_dir / f"banner_{idx}.png"
                    Image.fromarray(pill_rgba).save(banner_png_path)
                except Exception as b_err:
                    logger.warning("Failed to render banner pill: %s", b_err)

            if opts.cta_visibility != "none" and (opts.cta_text.strip() or opts.cta_image_path):
                try:
                    from PIL import Image

                    from autoclipper.banner_renderer import render_cta_overlay

                    cta_rgba, _ = render_cta_overlay(
                        text=opts.cta_text.strip(),
                        image_path=opts.cta_image_path,
                        aspect_ratio=opts.aspect_ratio,
                    )
                    cta_png_path = work_dir / f"cta_{idx}.png"
                    Image.fromarray(cta_rgba).save(cta_png_path)
                except Exception as c_err:
                    logger.warning("Failed to render CTA overlay: %s", c_err)

        if opts.persist_cta_meta:
            cta_meta_payload = {
                "cta_video_path": str(opts.cta_video_path) if opts.cta_video_path and Path(opts.cta_video_path).is_file() else None,
                "cta_video_mode": opts.cta_video_mode,
                "cta_audio_mode": opts.cta_audio_mode,
                "cta_visibility": opts.cta_visibility,
                "cta_rgba_path": str(cta_png_path) if cta_png_path and cta_png_path.is_file() else None,
                "banner_visibility": opts.banner_visibility if opts.banner_style != "none" else "none",
                "banner_rgba_path": str(banner_png_path) if banner_png_path and banner_png_path.is_file() else None,
            }
            try:
                (work_dir / f"cta_meta_{idx}.json").write_text(
                    json.dumps(cta_meta_payload, indent=2),
                    encoding="utf-8",
                )
            except Exception as exc:
                logger.debug("Failed to persist cta_meta_%d.json: %s", idx, exc)

        render_kwargs: dict[str, Any] = {
            "plan": frame_plan,
            "banner_rgba": banner_png_path,
            "banner_visibility": opts.banner_visibility if opts.banner_style != "none" else "none",
            "cta_rgba": cta_png_path,
            "cta_visibility": opts.cta_visibility if (opts.cta_text or opts.render_banners) else "none",
            "clip_duration": round(cand.end - cand.start, 1),
            "cta_video_path": opts.cta_video_path,
            "aspect_ratio": opts.aspect_ratio,
        }
        if opts.auto_select_frame_layout:
            render_kwargs["cta_video_mode"] = opts.cta_video_mode
            render_kwargs["cta_audio_mode"] = opts.cta_audio_mode
            render_kwargs["streamer_config"] = streamer_cfg

        h.render_clip_fn(cut_file, ass_file, out_clip_path, cfg, **render_kwargs)

        if opts.verify_fidelity_checks:
            try:
                from autoclipper.fidelity import create_provenance, verify_fidelity

                f_meta = get_framing_metadata(mode=chosen_mode, sw=sw, sh=sh, cw=1080, ch=1920)
                prov = create_provenance(
                    clip_path=out_clip_path,
                    source_path=cut_file,
                    start=cand.start,
                    end=cand.end,
                    mode=chosen_mode,
                    framing_rects=f_meta,
                    ffmpeg_cmd="autoclipper.render.render_clip",
                )
                fid_res = verify_fidelity(
                    clip_path=out_clip_path,
                    source_path=cut_file,
                    provenance=prov,
                    expected_duration=cand.end - cand.start,
                    check_ssim=(chosen_mode in ("FULL_FIT", "FACECAM_STACK")),
                )
                if not fid_res.ok:
                    logger.warning("Fidelity checks for clip %d: %s", idx + 1, fid_res.errors)
            except Exception as fid_err:
                logger.warning("Fidelity verification skipped for clip %d: %s", idx + 1, fid_err)

        rendered_clips.append(out_clip_path)
        final_clips.append(
            Clip(
                id=f"clip_{idx}",
                source_id=video_id,
                start=cand.start,
                end=cand.end,
                meta=meta,
                framing=chosen_mode,
                path=str(out_clip_path),
                score=cand.final,
                reason=cand.reason,
            )
        )

    # Step 9: Package
    _log("Packaging deliverables...")
    if queue and job_id:
        _record_stage(queue, "record_stage_start", job_id, "package", "")
    credit_line = f"Source: {ingested.channel_title or video_id}"
    out_dir = h.package_clips_fn(
        video_id=video_id,
        clips=final_clips,
        rendered_paths=rendered_clips,
        cfg=cfg,
        credit_line=credit_line,
    )
    if queue and job_id:
        _record_stage(queue, "record_stage_complete", job_id, "package", output_hash=str(out_dir))
        _record_stage(queue, "record_artifact", job_id, "package", "output_dir", out_dir)

    # Step 10: Cleanup
    cleanup_kwargs: dict[str, Any] = {
        "work_dir": work_dir,
        "roots": [cfg.resolved_work_dir],
        "keep_source": cfg.keep_source,
    }
    if opts.keep_cuts is not None:
        cleanup_kwargs["keep_cuts"] = opts.keep_cuts
    h.cleanup_fn(**cleanup_kwargs)

    return PipelineResult(
        video_id=video_id,
        work_dir=work_dir,
        out_dir=out_dir,
        ingested=ingested,
        clips=final_clips,
        rendered_paths=rendered_clips,
    )
