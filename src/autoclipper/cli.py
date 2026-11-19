"""Command Line Interface for AutoClipper.

Governed by PLAN.md §6.15 and EXECUTION.md Step 0.7.
"""

from pathlib import Path
from typing import Optional
import typer
from rich.console import Console

from autoclipper.config import load_config
from autoclipper import doctor
from autoclipper import housekeeping
from autoclipper.safety import validate_video_id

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
    # Pipeline stages will be wired in Phase 1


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
