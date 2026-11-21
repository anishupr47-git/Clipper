"""Command Line Interface for AutoClipper.

Governed by PLAN.md §6.15 and EXECUTION.md Phase 1.
"""

import importlib
from pathlib import Path
from typing import Optional, Any
import typer
from rich.console import Console

from autoclipper.config import load_config

# Lazy-loaded module registry for instant CLI startup (eliminates heavy ML imports on --help/doctor/stats)
_LAZY_IMPORTS: dict[str, str] = {
    "doctor": "autoclipper.doctor",
    "housekeeping": "autoclipper.housekeeping",
    "validate_video_id": "autoclipper.safety",
    "ingest": "autoclipper.ingest",
    "peaks": "autoclipper.heatmap",
    "transcribe": "autoclipper.transcribe",
    "build_sentences": "autoclipper.textindex",
    "OllamaLLM": "autoclipper.llm",
    "extract_candidates": "autoclipper.candidates",
    "add_features": "autoclipper.features",
    "rerank": "autoclipper.rerank",
    "make_meta": "autoclipper.hooks",
    "plan": "autoclipper.track",
    "render_banner_pill": "autoclipper.banner",
    "cut_segment": "autoclipper.cut",
    "generate_ass": "autoclipper.captions",
    "render_clip": "autoclipper.render",
    "package_clips": "autoclipper.package",
    "Clip": "autoclipper.models",
    "Meta": "autoclipper.models",
    "FramePlan": "autoclipper.models",
}


def __getattr__(name: str) -> Any:
    """Dynamically import heavy pipeline symbols on first access (PEP 562)."""
    if name in _LAZY_IMPORTS:
        mod_name = _LAZY_IMPORTS[name]
        mod = importlib.import_module(mod_name)
        val = getattr(mod, name) if hasattr(mod, name) else mod
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _ensure_imported(*names: str) -> None:
    """Ensure lazy symbols are populated in module globals for direct function scope access."""
    for name in names:
        if name not in globals():
            __getattr__(name)


app = typer.Typer(
    name="autoclipper",
    help="AutoClipper: Local-only vertical clipping pipeline for Shorts, Reels, and TikTok.",
    add_completion=False,
)
console = Console()


@app.command()
def doctor_cmd(
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Run pre-flight environment diagnostics."""
    _ensure_imported("doctor")
    cfg = load_config(config)
    success = doctor.diagnose(cfg)
    if not success:
        raise typer.Exit(code=1)


@app.command()
def run(
    url_or_path: str = typer.Argument(..., help="YouTube URL or local video path"),
    top: int = typer.Option(3, "--top", "-n", help="Number of top clips to produce"),
    aspect_ratio: str = typer.Option("9:16", "--aspect", "-a", help="Aspect ratio: 9:16, 16:9, 1:1, or 4:5"),
    caption_style: str = typer.Option("karaoke", "--captions", help="Subtitles style: karaoke or none"),
    banner_style: str = typer.Option("enabled", "--banner", help="Banner style: enabled or none"),
    cta_text: str = typer.Option("", "--cta-text", help="Call to action text overlay"),
    cta_video: Optional[Path] = typer.Option(None, "--cta-video", help="Path to CTA video (.mp4)"),
    source: Optional[str] = typer.Option(None, "--source", "-s", help="Source creator name for local file attribution"),
    unlisted_ok: bool = typer.Option(False, "--unlisted-ok", help="Allow processing unlisted creator content for local testing"),
    debug_zones: bool = typer.Option(False, "--debug-zones", help="Overlay safe zone and face detection bounding boxes"),
    crf: int = typer.Option(18, "--crf", help="FFmpeg constant rate factor"),
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Execute end-to-end pipeline: Ingest -> Transcribe -> Moment Selection -> Framing -> Render."""
    _ensure_imported(
        "housekeeping",
        "ingest",
        "peaks",
        "transcribe",
        "build_sentences",
        "OllamaLLM",
        "extract_candidates",
        "add_features",
        "rerank",
        "make_meta",
        "plan",
        "cut_segment",
        "generate_ass",
        "render_clip",
        "package_clips",
        "Clip",
        "Meta",
        "FramePlan",
    )
    cfg = load_config(config)
    console.print(f"[bold cyan]AutoClipper run initialized:[/bold cyan] {url_or_path} (top {top})")

    # Step 0: Startup sweep
    housekeeping.sweep(
        work_root=cfg.resolved_work_dir,
        output_dir=cfg.resolved_output_dir,
        min_free_gb=cfg.min_free_gb,
        grace_hours=cfg.posted_grace_hours,
    )

    # Step 1: Ingestion
    console.print("[dim]Step 1: Ingesting video source...[/dim]")
    ingested = ingest(url_or_path, cfg, source_name=source, unlisted_ok=unlisted_ok)
    video_id = ingested.video_id
    work_dir = cfg.resolved_work_dir / video_id
    work_dir.mkdir(parents=True, exist_ok=True)

    # Step 2: Heatmap peaks
    console.print("[dim]Step 2: Checking engagement heatmaps...[/dim]")
    heatmap_peaks = peaks(ingested.heatmap, duration=ingested.duration) if ingested.heatmap else None

    # Step 3: Isolated Faster-Whisper ASR
    console.print("[dim]Step 3: Transcribing audio with Faster-Whisper...[/dim]")
    words = transcribe(ingested.source_path, work_dir, cfg)

    # Step 4: Text Index & Sentence Chunking
    console.print("[dim]Step 4: Indexing sentences...[/dim]")
    sentences = build_sentences(words)

    # Step 5: Moment candidate extraction & multi-modal fusion
    console.print(f"[dim]Step 5: Extracting moments via {cfg.model}...[/dim]")
    llm = OllamaLLM(model=cfg.model, num_ctx=cfg.num_ctx)
    try:
        candidates = extract_candidates(sentences, llm, cfg, heatmap_peaks=heatmap_peaks)
        # Stage 4.5: Multi-modal signal fusion
        enriched_cands = add_features(
            candidates,
            words=words,
            audio_path=ingested.source_path,
            heat=heatmap_peaks,
        )
        # Stage 5: Listwise LLM judge
        selected_cands = rerank(enriched_cands, llm, top_n=top)
        # Stage 5.5: 8-style hooks + adversarial fidelity verification
        clip_metas = [make_meta(cand, llm) for cand in selected_cands]
    finally:
        # Deterministic VRAM unloading before NVENC encoding
        llm.unload()

    if not selected_cands:
        console.print("[bold red]No candidate moments identified meeting retention criteria.[/bold red]")
        return

    # Step 6, 7, 8: Cut, Subtitles, Render
    rendered_clips: list[Path] = []
    final_clips: list[Clip] = []

    for idx, cand in enumerate(selected_cands):
        console.print(f"[dim]Processing clip {idx+1}/{len(selected_cands)}: {cand.start:.1f}s - {cand.end:.1f}s[/dim]")
        cut_file = cut_segment(
            source_path=ingested.source_path,
            work_dir=work_dir,
            candidate=cand,
            clip_idx=idx,
            source_duration=ingested.duration,
            crf=crf,
        )

        frame_plan = plan(cut_file, cfg)

        ass_file = (
            generate_ass(
                words=words,
                t0=max(0.0, cand.start - 0.15),
                out_path=work_dir / f"captions_{idx}.ass",
                font_name=getattr(cfg, "caption_font", "Montserrat ExtraBold"),
                font_size=getattr(cfg, "caption_size", None),
                aspect_ratio=aspect_ratio,
            )
            if caption_style != "none"
            else None
        )

        out_clip_path = work_dir / f"clip_{idx}.mp4"
        meta = clip_metas[idx] if idx < len(clip_metas) else Meta(
            hook=cand.reason[:60],
            title=f"Viral Moment: {cand.text[:30]}...",
            pinned_comment="Drop your thoughts below!",
            hashtags=["#shorts", "#viral", "#clips"],
        )

        render_clip(
            cut_file,
            ass_file,
            out_clip_path,
            cfg,
            plan=frame_plan,
            banner_rgba=None,
            banner_visibility="hook" if banner_style != "none" else "none",
            cta_rgba=None,
            cta_visibility="end" if cta_text else "none",
            clip_duration=round(cand.end - cand.start, 1),
            cta_video_path=cta_video,
            aspect_ratio=aspect_ratio,
        )
        rendered_clips.append(out_clip_path)

        final_clips.append(
            Clip(
                id=f"clip_{idx}",
                source_id=video_id,
                start=cand.start,
                end=cand.end,
                meta=meta,
                framing=frame_plan.mode[0] if frame_plan and frame_plan.mode else "TRACK",
                path=str(out_clip_path),
            )
        )

    # Step 9: Output packaging
    console.print("[dim]Step 9: Packaging upload-ready clips and metadata...[/dim]")
    credit_line = f"Source: {ingested.channel_title or video_id}"
    out_dir = package_clips(
        video_id=video_id,
        clips=final_clips,
        rendered_paths=rendered_clips,
        cfg=cfg,
        credit_line=credit_line,
    )

    # Step 10: Post-cleanup
    housekeeping.cleanup_after_render(
        work_dir=work_dir,
        roots=[cfg.resolved_work_dir],
        keep_source=cfg.keep_source,
    )

    console.print(f"[bold green]AutoClipper run finished successfully![/bold green] Output available at: {out_dir}")


@app.command()
def review(
    video_id: str = typer.Argument(..., help="Video ID to inspect in review UI"),
    port: int = typer.Option(7860, "--port", "-p", help="Port to serve review UI"),
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Launch interactive Gradio review UI for manual clip inspection and trim adjustments."""
    _ensure_imported("validate_video_id")
    cfg = load_config(config)
    vid = validate_video_id(video_id)
    from autoclipper.review import launch_review_ui
    launch_review_ui(vid, cfg, port=port)


@app.command()
def posted(
    video_id: str = typer.Argument(..., help="Video ID to mark as posted"),
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Mark video clips as published to start the 48-hour retention grace buffer."""
    _ensure_imported("validate_video_id", "housekeeping")
    cfg = load_config(config)
    vid = validate_video_id(video_id)
    housekeeping.mark_posted(cfg.resolved_output_dir, vid)
    console.print(f"[bold green]Marked video {vid} as posted.[/bold green] 48h cleanup buffer active.")


@app.command()
def clean(
    dry_run: bool = typer.Option(False, "--dry-run", help="Report reclaimable disk space without deleting files"),
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Sweep workspace and output directories to enforce minimum free disk headroom."""
    _ensure_imported("housekeeping")
    cfg = load_config(config)
    freed = housekeeping.sweep(
        work_root=cfg.resolved_work_dir,
        output_dir=cfg.resolved_output_dir,
        min_free_gb=cfg.min_free_gb,
        grace_hours=cfg.posted_grace_hours,
        dry_run=dry_run,
    )
    action = "Would reclaim" if dry_run else "Reclaimed"
    console.print(f"{action} [bold yellow]{freed / (1024 ** 2):.1f} MB[/bold yellow] of disk storage.")


@app.command()
def stats(
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Display storage consumption and pipeline telemetry statistics."""
    _ensure_imported("housekeeping")
    cfg = load_config(config)
    free = housekeeping.free_gb(cfg.resolved_work_dir)
    posts_csv = cfg.resolved_output_dir / "posts.csv"

    from rich.table import Table
    table = Table(title="AutoClipper Pipeline Telemetry & Storage")
    table.add_column("Metric", style="bold cyan")
    table.add_column("Value", style="bold yellow")

    table.add_row("Free Disk Headroom", f"{free:.1f} GB (Min Required: {cfg.min_free_gb:.1f} GB)")
    table.add_row("Work Directory", str(cfg.resolved_work_dir))
    table.add_row("Output Directory", str(cfg.resolved_output_dir))

    posted_count = 0
    if posts_csv.is_file():
        import csv
        try:
            with open(posts_csv, "r", encoding="utf-8") as f:
                reader = csv.reader(f)
                rows = list(reader)
                posted_count = max(0, len(rows) - 1)
        except Exception:
            pass
    table.add_row("Total Clips Tracked in posts.csv", str(posted_count))

    console.print(table)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind address"),
    port: int = typer.Option(8000, "--port", "-p", help="Port for the web UI"),
    reload: bool = typer.Option(False, "--reload", help="Hot-reload on code changes (dev mode)"),
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Launch the AutoClipper web UI on http://localhost:8000."""
    try:
        import uvicorn
    except ImportError:
        console.print("[bold red]uvicorn not installed.[/bold red] Run: pip install 'autoclipper[ui]'")
        raise typer.Exit(code=1)

    console.print(f"[bold green]AutoClipper UI[/bold green] starting at [bold]http://{host}:{port}[/bold]")
    uvicorn.run(
        "autoclipper.webapp:app",
        host=host,
        port=port,
        reload=reload,
        log_level="info",
    )


# Aliasing 'doctor' to doctor_cmd
app.command(name="doctor")(doctor_cmd)

if __name__ == "__main__":
    app()
