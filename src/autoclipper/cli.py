"""Command Line Interface for AutoClipper.

Governed by PLAN.md §6.15 and EXECUTION.md Phase 1.
"""

from pathlib import Path
from typing import Optional
import typer
from rich.console import Console

from autoclipper.config import load_config
from autoclipper import doctor
from autoclipper import housekeeping
from autoclipper.safety import validate_video_id
from autoclipper.ingest import ingest
from autoclipper.heatmap import peaks
from autoclipper.transcribe import transcribe
from autoclipper.textindex import build_sentences
from autoclipper.llm import OllamaLLM
from autoclipper.candidates import extract_candidates
from autoclipper.cut import cut_segment
from autoclipper.captions import generate_ass
from autoclipper.render import render_clip
from autoclipper.package import package_clips
from autoclipper.models import Clip, Meta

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
    cfg = load_config(config)
    success = doctor.diagnose(cfg)
    if not success:
        raise typer.Exit(code=1)


@app.command()
def run(
    url_or_path: str = typer.Argument(..., help="YouTube URL or local video path"),
    top: int = typer.Option(3, "--top", "-n", help="Number of top clips to produce"),
    source: Optional[str] = typer.Option(None, "--source", "-s", help="Source creator name for local file attribution"),
    unlisted_ok: bool = typer.Option(False, "--unlisted-ok", help="Allow processing unlisted creator content for local testing"),
    debug_zones: bool = typer.Option(False, "--debug-zones", help="Overlay safe zone and face detection bounding boxes"),
    crf: int = typer.Option(18, "--crf", help="FFmpeg constant rate factor"),
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Execute end-to-end pipeline: Ingest -> Transcribe -> Moment Selection -> Framing -> Render."""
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
    finally:
        # Deterministic VRAM unloading before NVENC encoding
        llm.unload()

    selected_cands = candidates[:top]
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

        ass_file = generate_ass(
            words=words,
            t0=max(0.0, cand.start - 0.15),
            out_path=work_dir / f"captions_{idx}.ass",
        )

        out_clip_path = work_dir / f"clip_{idx}.mp4"
        render_clip(cut_file, ass_file, out_clip_path, cfg)
        rendered_clips.append(out_clip_path)

        meta = Meta(
            hook=cand.reason[:60],
            title=f"Viral Moment: {cand.text[:30]}...",
            pinned_comment="Drop your thoughts below!",
            hashtags=["#shorts", "#viral", "#clips"],
        )
        final_clips.append(
            Clip(
                id=f"clip_{idx}",
                source_id=video_id,
                start=cand.start,
                end=cand.end,
                meta=meta,
                framing="TRACK",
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
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Launch interactive Gradio review UI for manual clip inspection and trim adjustments."""
    cfg = load_config(config)
    vid = validate_video_id(video_id)
    console.print(f"[bold green]Launching review UI for video:[/bold green] {vid}")


@app.command()
def posted(
    video_id: str = typer.Argument(..., help="Video ID to mark as posted"),
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Mark video clips as published to start the 48-hour retention grace buffer."""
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
    cfg = load_config(config)
    free = housekeeping.free_gb(cfg.resolved_work_dir)
    console.print(f"[bold cyan]Free Disk Space:[/bold cyan] {free:.1f} GB (Threshold: {cfg.min_free_gb} GB)")


# Aliasing 'doctor' to doctor_cmd
app.command(name="doctor")(doctor_cmd)

if __name__ == "__main__":
    app()
