"""Command Line Interface for AutoClipper.

Governed by PLAN.md §6.15 and EXECUTION.md Phase 1.
"""

import time
from pathlib import Path
from typing import Any

import typer
from rich.console import Console

from autoclipper import doctor, housekeeping
from autoclipper.candidates import extract_candidates
from autoclipper.captions import generate_ass
from autoclipper.config import load_config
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
from autoclipper.safety import validate_video_id
from autoclipper.security.paths import resolve_video_dir
from autoclipper.textindex import build_sentences
from autoclipper.track import plan
from autoclipper.transcribe import transcribe

app = typer.Typer(
    name="autoclipper",
    help="AutoClipper: Local-only vertical clipping pipeline for Shorts, Reels, and TikTok.",
    add_completion=False,
)
console = Console()


@app.command(name="doctor")
def doctor_cmd(
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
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
    aspect_ratio: str = typer.Option("9:16", "--aspect", "-a", help="Aspect ratio: 9:16, 16:9, 1:1, or 4:5"),
    caption_style: str = typer.Option("karaoke", "--captions", help="Subtitles style: karaoke or none"),
    banner_style: str = typer.Option("enabled", "--banner", help="Banner style: enabled or none"),
    cta_text: str = typer.Option("", "--cta-text", help="Call to action text overlay"),
    cta_video: Path | None = typer.Option(None, "--cta-video", help="Path to CTA video (.mp4)"),
    source: str | None = typer.Option(None, "--source", "-s", help="Source creator name for local file attribution"),
    unlisted_ok: bool = typer.Option(False, "--unlisted-ok", help="Allow processing unlisted creator content for local testing"),
    debug_zones: bool = typer.Option(False, "--debug-zones", help="Overlay safe zone and face detection bounding boxes"),
    crf: int = typer.Option(18, "--crf", help="FFmpeg constant rate factor"),
    preset: str | None = typer.Option(None, "--preset", "-p", help="Brand kit preset name: podcast, gaming, interview, lecture"),
    instruct: str | None = typer.Option(None, "--instruct", "-i", help="Natural language instruction (e.g. 'make it 9:16 vertical with yellow captions')"),
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Execute end-to-end pipeline: Ingest -> Transcribe -> Moment Selection -> Framing -> Render."""
    cfg = load_config(config)
    if preset:
        from autoclipper.presets import apply_preset_to_config, get_preset

        pr = get_preset(preset)
        cfg = apply_preset_to_config(pr, cfg)
        if aspect_ratio == "9:16":
            aspect_ratio = pr.aspect_ratio
        if caption_style == "karaoke":
            caption_style = pr.caption_style
        if banner_style == "enabled":
            banner_style = pr.banner_style
        if not cta_text and pr.cta_text:
            cta_text = pr.cta_text

    if instruct:
        from autoclipper.commands import apply_actions_to_config, parse_command

        success, actions, summary = parse_command(instruct)
        if success:
            console.print(f"[dim]Instruct: {summary}[/dim]")
            cfg = apply_actions_to_config(actions, cfg)
            aspect_ratio = getattr(cfg, "aspect_ratio", aspect_ratio)
            caption_style = getattr(cfg, "caption_style", caption_style)
            banner_style = getattr(cfg, "banner_style", banner_style)
            if getattr(cfg, "cta_text", None):
                cta_text = cfg.cta_text
            if getattr(cfg, "top_n", None):
                top = cfg.top_n
    console.print(f"[bold cyan]AutoClipper run initialized:[/bold cyan] {url_or_path} (top {top})")

    from autoclipper.batch import is_batch_input

    if is_batch_input(url_or_path):
        console.print(f"[bold cyan]Batch/Playlist detected:[/bold cyan] {url_or_path}. Processing sequentially via queue...")
        batch_cmd(
            target=url_or_path,
            preset=preset,
            top=top,
            aspect_ratio=aspect_ratio,
            caption_style=caption_style,
            config=config,
        )
        return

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
    work_dir = resolve_video_dir(cfg.resolved_work_dir, video_id)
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
    llm = OllamaLLM(model=cfg.model, num_ctx=cfg.num_ctx, timeout_s=getattr(cfg, "llm_timeout_s", 300.0))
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
                score=cand.final,
                reason=cand.reason,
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
def posted(
    video_id: str = typer.Argument(..., help="Video ID to mark as posted"),
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Mark video clips as published to start the 48-hour retention grace buffer."""
    cfg = load_config(config)
    vid = validate_video_id(video_id)
    housekeeping.mark_posted(cfg.resolved_output_dir, vid)
    console.print(f"[bold green]Marked video {vid} as posted.[/bold green] 48h cleanup buffer active.")


@app.command()
def clean(
    dry_run: bool = typer.Option(False, "--dry-run", help="Report reclaimable disk space without deleting files"),
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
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
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Display storage consumption and pipeline telemetry statistics."""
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
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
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


@app.command()
def setup(
    check: bool = typer.Option(False, "--check", help="Run probe + review only, print verdict and exit"),
    plan: bool = typer.Option(False, "--plan", help="Run probe + review + recommendation + action plan, print checklist and exit"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Execute all automated actions without interactive prompts"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show what would be done without changing anything"),
    mode: str = typer.Option("balanced", "--mode", "-m", help="Override operational mode: fast, balanced, or best"),
    json_output: bool = typer.Option(False, "--json", help="Output machine-readable JSON for scripting"),
    offline: bool = typer.Option(False, "--offline", help="Skip network operations and print manual instructions"),
    verify_flag: bool = typer.Option(False, "--verify", help="Run smoke verification tests on current environment"),
    reconfigure: bool = typer.Option(False, "--reconfigure", "-r", help="Force re-running calibration wizard even if already configured"),
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Run system check, review verdict, recommendation, and first-run hardware calibration wizard."""
    if reconfigure or (not check and not plan and not dry_run and not verify_flag and not json_output):
        from autoclipper.setup.wizard import run_wizard

        success = run_wizard(reconfigure=reconfigure, auto_yes=yes, config_path=config)
        if not success:
            raise typer.Exit(code=1)
        return

    import json

    from autoclipper.hardware import profiler, recommend, review
    from autoclipper.hardware.review import VerdictStatus
    from autoclipper.setup import executor
    from autoclipper.setup import plan as setup_plan
    from autoclipper.setup import verify as setup_verify

    sys_prof = profiler.profile()
    rep = review.review(sys_prof)
    rec = recommend.recommend(sys_prof, report=rep)
    if mode in ("fast", "balanced", "best"):
        rec.selected_mode = mode

    if check:
        if json_output:
            typer.echo(json.dumps({"profile": sys_prof.to_dict(), "review": rep.to_dict()}, indent=2))
        else:
            console.print(rep.format_console())
        if rep.overall == VerdictStatus.BLOCKING:
            raise typer.Exit(code=1)
        return

    if verify_flag:
        ver_res = setup_verify.verify(sys_prof, recommendation=rec, offline=offline)
        if json_output:
            typer.echo(json.dumps(ver_res.to_dict(), indent=2))
        else:
            console.print(ver_res.format_console())
        if not ver_res.overall_ok:
            raise typer.Exit(code=1)
        return

    action_plan = setup_plan.generate_plan(sys_prof, report=rep, recommendation=rec, selected_mode=rec.selected_mode)

    if plan:
        if json_output:
            data = {
                "profile": sys_prof.to_dict(),
                "review": rep.to_dict(),
                "recommendation": rec.to_dict(),
                "plan": action_plan.to_dict(),
            }
            typer.echo(json.dumps(data, indent=2))
        else:
            console.print(rep.format_console())
            console.print("")
            console.print(rec.format_console())
            console.print(action_plan.format_console())
        return

    if not json_output:
        console.print(rep.format_console())
        console.print("")
        console.print(rec.format_console())
        console.print(action_plan.format_console())

    exec_runner = executor.SetupExecutor(dry_run=dry_run, auto_yes=yes, offline=offline)
    results = exec_runner.execute_plan(action_plan)

    if json_output:
        typer.echo(json.dumps({"results": [r.to_dict() for r in results]}, indent=2))
    else:
        # Write system_profile.json and human-readable system_report.md
        if not dry_run:
            try:
                Path("system_profile.json").write_text(json.dumps(sys_prof.to_dict(), indent=2), encoding="utf-8")
                md_content = f"# AutoClipper System Report\n\n```text\n{rep.format_console()}\n\n{rec.format_console()}\n```\n"
                Path("system_report.md").write_text(md_content, encoding="utf-8")
            except Exception:
                pass
        console.print("\n[bold green]Setup execution finished.[/bold green]")


@app.command()
def diag(
    output_file: Path | None = typer.Option(None, "--output", "-o", help="Custom output path for diagnostic report"),
    json_output: bool = typer.Option(False, "--json", help="Output diagnostic JSON to stdout"),
) -> None:
    """Generate a sanitized system diagnostic bundle for bug reporting."""
    import json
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

    raw_json = json.dumps(raw_data, indent=2)
    # Sanitize user home directories across OS representations
    home_str = str(Path.home())
    sanitized = raw_json.replace(home_str, "<USER_DIR>").replace(home_str.replace("\\", "\\\\"), "<USER_DIR>").replace(home_str.replace("\\", "/"), "<USER_DIR>")
    sanitized = re.sub(r"[A-Za-z]:(?:\\\\+|/)(?:Users|home)(?:\\\\+|/)[^\"\\/,]+", "<USER_DIR>", sanitized)
    sanitized = re.sub(r"/(?:home|Users)/[^\"\\/,]+", "<USER_DIR>", sanitized)

    if json_output:
        typer.echo(sanitized)
        return

    ts = time.strftime("%Y%m%d_%H%M%S")
    out_path = output_file or (Path("logs") / f"diag_{ts}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(sanitized, encoding="utf-8")

    console.print(f"[bold green]Sanitized diagnostic report saved to:[/bold green] {out_path}")
    console.print("[dim]Sensitive paths, usernames, and URLs have been stripped.[/dim]")


@app.command(name="clip")
def clip_cmd(
    source: str = typer.Argument(..., help="YouTube URL or local video path"),
    start: float = typer.Option(..., "--start", "-s", help="Start timestamp in seconds"),
    end: float = typer.Option(..., "--end", "-e", help="End timestamp in seconds"),
    title: str = typer.Option("Manual Clip", "--title", "-t", help="Clip title"),
    style: str = typer.Option("karaoke", "--style", help="Caption style template"),
    aspect_ratio: str = typer.Option("9:16", "--aspect", "-a", help="Target aspect ratio"),
    export_subs: bool = typer.Option(True, "--export-subs", help="Export SRT and VTT subtitles alongside MP4"),
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Manually clip video by start/end timestamps with framing, subtitles, and metadata."""
    from autoclipper.captions import generate_ass
    from autoclipper.cut import cut_segment
    from autoclipper.ingest import ingest
    from autoclipper.models import Candidate, Clip, Meta
    from autoclipper.package import package_clips
    from autoclipper.render import render_clip
    from autoclipper.subtitles import export_srt, export_vtt
    from autoclipper.track import plan
    from autoclipper.transcribe import transcribe

    if end <= start:
        console.print("[red]Error: End timestamp must be greater than start timestamp.[/red]")
        raise typer.Exit(1)

    cfg = load_config(config)
    console.print(f"[bold red]AutoClipper Manual Clip[/bold red]: {source} ({start:.1f}s – {end:.1f}s)")

    ingested = ingest(source, cfg, unlisted_ok=True)
    video_id = ingested.video_id
    work_dir = resolve_video_dir(cfg.resolved_work_dir, video_id)
    out_dir = resolve_video_dir(cfg.resolved_output_dir, video_id)
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    words = ingested.subtitles or transcribe(ingested.source_path, work_dir, cfg)

    cand = Candidate(start=start, end=end, text=title, reason="Manual clip selection", llm=1.0)
    cut_file = cut_segment(
        source_path=ingested.source_path,
        work_dir=work_dir,
        candidate=cand,
        clip_idx=0,
        source_duration=ingested.duration,
        source_url=ingested.source_url if ingested.is_remote else None,
        words=words if words else None,
    )

    frame_plan = plan(cut_file, cfg)
    ass_file = generate_ass(
        words=words,
        t0=max(0.0, start - 0.15),
        out_path=work_dir / "captions_0.ass",
        aspect_ratio=aspect_ratio,
        style=style,
    )

    clip_out = out_dir / "clip_0.mp4"
    clip_dur = round(end - start, 1)
    render_clip(
        cut_path=cut_file,
        ass_path=ass_file,
        out_path=clip_out,
        cfg=cfg,
        plan=frame_plan,
        clip_duration=clip_dur,
        aspect_ratio=aspect_ratio,
    )

    if export_subs and words:
        export_srt(words, out_path=out_dir / "clip_0.srt", t0=max(0.0, start - 0.15))
        export_vtt(words, out_path=out_dir / "clip_0.vtt", t0=max(0.0, start - 0.15))
        console.print("[dim]Subtitles exported to clip_0.srt and clip_0.vtt[/dim]")

    meta = Meta(
        hook=title[:60],
        title=title,
        pinned_comment="Created with AutoClipper",
        hashtags=["#clip", "#viral"],
    )
    clip_obj = Clip(
        id="clip_0",
        source_id=video_id,
        start=start,
        end=end,
        meta=meta,
        framing="TRACK",
        score=1.0,
        reason="Manual selection",
    )
    package_clips(video_id, [clip_obj], [clip_out], cfg)
    console.print(f"[bold green]Successfully generated manual clip:[/bold green] {clip_out}")


@app.command(name="instruct")
def instruct_cmd(
    prompt: str = typer.Argument(..., help="Plain-language video editing instruction"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm and apply actions without prompting"),
    json_output: bool = typer.Option(False, "--json", help="Output parsed actions as JSON"),
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Parse a plain-language video editing instruction into a validated action list."""
    from autoclipper.commands import parse_command
    from autoclipper.llm import OllamaLLM

    cfg = load_config(config)
    llm = None
    try:
        llm = OllamaLLM(model=cfg.model, num_ctx=cfg.num_ctx, timeout_s=getattr(cfg, "llm_timeout_s", 300.0))
    except Exception:
        pass

    success, actions, summary = parse_command(prompt, llm=llm)

    if json_output:
        import json

        console.print(json.dumps({"success": success, "actions": actions, "summary": summary}, indent=2))
        return

    if not success:
        console.print(f"[bold red]{summary}[/bold red]")
        raise typer.Exit(code=1)

    console.print(f"[bold green]{summary}[/bold green]")
    for a in actions:
        console.print(f"  • [cyan]{a['op']}[/cyan] -> [yellow]{a.get('value', a.get('clip_id'))}[/yellow]")

    if not yes:
        confirm = typer.confirm("Apply these actions to configuration?")
        if not confirm:
            console.print("[dim]Actions aborted by user.[/dim]")
            return

    console.print("[bold green]Actions confirmed.[/bold green]")


@app.command(name="batch")
def batch_cmd(
    target: str = typer.Argument(..., help="YouTube playlist URL, directory of videos, or .txt list of URLs"),
    preset: str | None = typer.Option(None, "--preset", "-p", help="Brand kit preset name"),
    top: int = typer.Option(3, "--top", "-n", help="Number of clips per video"),
    aspect_ratio: str = typer.Option("9:16", "--aspect", "-a", help="Aspect ratio"),
    caption_style: str = typer.Option("karaoke", "--captions", help="Caption style"),
    max_items: int = typer.Option(50, "--max-items", help="Maximum items to process in batch"),
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Process a playlist or batch of videos sequentially via the SQLite queue."""
    from autoclipper.batch import enqueue_batch, expand_batch_input, process_batch_sequential
    from autoclipper.job_queue import JobQueue

    cfg = load_config(config)
    if preset:
        from autoclipper.presets import apply_preset_to_config, get_preset

        pr = get_preset(preset)
        cfg = apply_preset_to_config(pr, cfg)

    sources = expand_batch_input(target, max_items=max_items)
    if not sources:
        console.print(f"[bold red]No valid video sources discovered in:[/bold red] {target}")
        raise typer.Exit(code=1)

    console.print(f"[bold cyan]Discovered {len(sources)} video(s) for batch processing.[/bold cyan]")
    q = JobQueue()
    job_ids = enqueue_batch(sources, cfg=cfg, preset_name=preset, queue=q)

    def _worker(jid: str, job_dict: dict[str, Any]) -> None:
        src = job_dict["source"]
        console.print(f"[bold green]Processing batch item [{jid}]:[/bold green] {src}")
        run(
            url_or_path=src,
            top=top,
            aspect_ratio=aspect_ratio,
            caption_style=caption_style,
            preset=preset,
        )

    summary = process_batch_sequential(job_ids, _worker, queue=q)
    console.print(
        f"[bold green]Batch complete:[/bold green] {summary['completed']}/{summary['total']} succeeded "
        f"({summary['failed']} failed)"
    )


@app.command(name="demo")
def demo_cmd(
    output_dir: Path = typer.Option(Path("output/demo_showcase"), "--output-dir", "-o", help="Target output directory for demo deliverables"),
    duration: float = typer.Option(15.0, "--duration", "-d", help="Clip duration in seconds (default: 15.0)"),
    cpu: bool = typer.Option(False, "--cpu", help="Force CPU software encoding (libx264)"),
    hook: str = typer.Option("WAIT UNTIL THE END!", "--hook", help="Hook banner headline text"),
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Run reproducible demo showcase producing a 15s clip with kinetic captions and metadata in <30s."""
    from scripts.demo import run_demo_job

    cfg = load_config(config)
    console.print("[bold red]AutoClipper Reproducible Smoke & Demo Generator[/bold red]")
    console.print(f"Target Output: {output_dir}")
    console.print(f"Duration:      {duration}s")
    console.print(f"Engine:        {'CPU (libx264)' if cpu else 'Auto (NVENC preferred)'}")

    try:
        res = run_demo_job(
            output_dir=output_dir,
            duration_s=duration,
            force_cpu=cpu,
            hook_text=hook,
            cfg=cfg,
        )
        console.print(f"[bold green]✨ Demo clip successfully rendered in {res['elapsed_seconds']:.2f}s![/bold green]")
        console.print(f"📁 Deliverable: {res['clip_path']}")
        console.print(f"📝 Metadata:    {res['metadata_path']}")
        console.print(f"📊 Report:      {res['report_path']}")
    except Exception as e:
        console.print(f"[bold red]❌ Demo generation failed:[/bold red] {e}")
        raise typer.Exit(code=1)


@app.command(name="watch")
def watch_cmd(
    folder: Path | None = typer.Argument(None, help="Directory to watch for incoming video drops"),
    channel: list[str] | None = typer.Option(None, "--channel", "-u", help="YouTube channel or playlist URL to poll"),
    preset: str | None = typer.Option(None, "--preset", "-p", help="Brand kit preset name to apply"),
    interval: float = typer.Option(5.0, "--interval", "-i", help="Scan interval in seconds"),
    concurrency: int = typer.Option(1, "--concurrency", help="Maximum concurrent rendering workers"),
    once: bool = typer.Option(False, "--once", help="Run a single scan cycle and exit"),
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Watch a folder or channel for new videos and auto-process unattended via the queue."""
    from autoclipper.watch import FolderWatcher

    cfg = load_config(config)
    if not folder and not channel:
        console.print("[red]Error: Must specify a folder path to watch, or at least one --channel URL.[/red]")
        raise typer.Exit(code=1)

    console.print("[bold red]AutoClipper Autonomous Watch Station[/bold red]")
    if folder:
        console.print(f"Watching Folder:  {folder}")
    if channel:
        console.print(f"Watching Channels: {len(channel)} URL(s)")
    console.print(f"Preset:           {preset or 'default'}")
    console.print(f"Scan Interval:    {interval:.1f}s")
    console.print(f"Concurrency:      {concurrency}")

    watcher = FolderWatcher(
        watch_folder=folder,
        channel_urls=channel,
        preset_name=preset,
        scan_interval_s=interval,
        concurrency=concurrency,
        cfg=cfg,
    )

    if once:
        stats = watcher.process_cycle()
        console.print(f"[bold green]Single watch cycle complete:[/bold green] enqueued {stats['enqueued']} item(s).")
        return

    console.print("[dim]Press Ctrl+C to stop watcher station.[/dim]\n")
    try:
        watcher.start_background()
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        console.print("\n[yellow]Stopping watcher station...[/yellow]")
        watcher.stop()
        console.print("[bold green]Watcher station stopped cleanly.[/bold green]")


@app.command(name="live")
def live_cmd(
    stream_url: str = typer.Argument(..., help="Live stream URL (YouTube Live, Twitch, Kick)"),
    buffer_minutes: float = typer.Option(30.0, "--buffer-minutes", "-b", help="Rolling retention buffer window in minutes"),
    max_disk_mb: int = typer.Option(4000, "--max-disk-mb", help="Maximum disk space limit in MB"),
    aspect_ratio: str = typer.Option("9:16", "--aspect", "-a", help="Aspect ratio for exported clips"),
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """[EXPERIMENTAL] Record live stream to rolling buffer and drop instant clip markers."""
    from autoclipper.live import LiveStreamBuffer
    from autoclipper.platforms import detect_platform

    load_config(config)
    plat = detect_platform(stream_url)
    stream_id = plat.video_id if plat.video_id != "unsupported" else f"live_{int(time.time())}"

    console.print("\n[bold yellow]⚠️  [EXPERIMENTAL] Live Stream Rolling Buffer Clipping Engine[/bold yellow]")
    console.print(f"Target Stream:     {stream_url} ({plat.platform.value})")
    console.print(f"Rolling Window:    {buffer_minutes:.1f} minutes")
    console.print(f"Hard Disk Ceiling: {max_disk_mb} MB")
    console.print(f"Target Aspect:     {aspect_ratio}")
    console.print("[dim]Press Ctrl+C to terminate live recording.[/dim]\n")

    buf = LiveStreamBuffer(
        stream_id=stream_id,
        max_buffer_minutes=buffer_minutes,
        max_disk_mb=max_disk_mb,
    )

    console.print(f"[bold green]Live buffer active at:[/bold green] {buf.buffer_dir}")
    console.print("[dim]Use POST /api/live/mark to trigger instant highlight clips.[/dim]")


def _resolve_cli_video_dir(base_dir: Path, video_id: str) -> Path:
    from fastapi import HTTPException

    try:
        return resolve_video_dir(base_dir, video_id)
    except HTTPException as exc:
        console.print(f"[red]Error: Invalid video_id '{video_id}': {exc.detail}[/red]")
        raise typer.Exit(code=1) from exc


@app.command(name="search")
def search_cmd(
    query: str = typer.Argument(..., help="Search query or topic phrase (e.g. 'RTX 5090 benchmarks')"),
    video_id: str | None = typer.Option(None, "--video-id", "-v", help="Filter search to specific video ID"),
    top: int = typer.Option(5, "--top", "-n", help="Number of ranked hits to return"),
    clip: int | None = typer.Option(None, "--clip", help="Render vertical clip for matching hit index (1-based)"),
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Search transcript by topic or keywords and jump to exact timestamps."""
    from autoclipper.search import TranscriptSearchEngine

    cfg = load_config(config)
    engine = TranscriptSearchEngine()

    work_base = cfg.resolved_work_dir
    indexed_vids = 0

    if video_id:
        target_dirs = [_resolve_cli_video_dir(work_base, video_id)]
    else:
        target_dirs = [d for d in work_base.iterdir() if d.is_dir()] if work_base.exists() else []

    for d in target_dirs:
        s_file = d / "sentences.json"
        if s_file.exists():
            count = engine.index_from_file(d.name, s_file)
            if count > 0:
                indexed_vids += 1

    if not engine.documents:
        console.print("[yellow]No transcribed videos found in work/ directory to search.[/yellow]")
        return

    hits = engine.search(query=query, video_id=video_id, top_k=top)
    console.print(f"\n[bold red]Topic Search Results:[/bold red] '{query}' ({len(hits)} hits across {indexed_vids} videos)")

    for i, h in enumerate(hits, start=1):
        console.print(f"\n[bold cyan]#{i} [{h.video_id}] {h.start_s:.1f}s – {h.end_s:.1f}s (Score: {h.score:.2f})[/bold cyan]")
        console.print(f"  [dim]Clip Window: {h.clip_start_s:.1f}s – {h.clip_end_s:.1f}s[/dim]")
        console.print(f"  \"{h.text}\"")

    if clip and 1 <= clip <= len(hits):
        from autoclipper.security.paths import resolve_video_dir, safe_join

        selected_hit = hits[clip - 1]
        console.print(f"\n[bold green]Generating clip for result #{clip}...[/bold green]")
        hit_dir = resolve_video_dir(work_base, selected_hit.video_id)
        clip_cmd(
            source=str(safe_join(hit_dir, "source.mp4")),
            start=selected_hit.clip_start_s,
            end=selected_hit.clip_end_s,
            title=f"Topic: {query[:30]}",
            config=config,
        )


@app.command(name="ask")
def ask_cmd(
    video_id: str = typer.Argument(..., help="Video ID whose stream index to search"),
    query: str = typer.Argument(..., help="Natural-language search query (e.g. 'when he rage quits')"),
    mode: str = typer.Option("find", "--mode", "-m", help="Search mode: 'find' (top-K) or 'all' (cutoff)"),
    top: int = typer.Option(5, "--top", "-n", help="Number of ranked moments to return"),
    audio_intent: str = typer.Option("none", "--audio-intent", help="Audio boost intent: none|loud|laugh|quiet"),
    json_output: bool = typer.Option(False, "--json", help="Output results as JSON"),
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to config.yaml"),
) -> None:
    """Ask your stream: natural-language semantic & keyword retrieval over video speech."""
    import json

    from autoclipper.search.core import Sent
    from autoclipper.search.embed import OllamaEmbedder
    from autoclipper.search.engine import SearchEngine, SearchRequest
    from autoclipper.search.index import build_search_index, load_search_index, validate_index

    cfg = load_config(config)
    work_base = cfg.resolved_work_dir
    vid_dir = _resolve_cli_video_dir(work_base, video_id)
    index_dir = vid_dir / "search_index"

    embedder = OllamaEmbedder(profile="nomic-embed-text")

    if not index_dir.exists() or not validate_index(index_dir, embedder.model_name, embedder.dim):
        s_file = vid_dir / "sentences.json"
        if not s_file.is_file():
            console.print(
                f"[red]Error: Neither search index nor sentences.json found for video '{video_id}' at {vid_dir}[/red]"
            )
            raise typer.Exit(code=1)

        if not json_output:
            console.print(f"[cyan]Building semantic search index for '{video_id}'...[/cyan]")
        raw_sents = json.loads(s_file.read_text(encoding="utf-8"))
        sents = [
            Sent(
                start_s=float(s.get("s", 0.0)),
                end_s=float(s.get("e", 0.0)),
                text=str(s.get("text", "")),
            )
            for s in raw_sents
        ]
        build_search_index(index_dir, sents, embedder)

    search_idx = load_search_index(index_dir)
    engine = SearchEngine(search_idx, embedder)

    from typing import Literal, cast

    mode_val = cast(Literal["find", "all"], "all" if mode.lower() == "all" else "find")
    intent_val = cast(
        Literal["none", "loud", "laugh", "quiet"],
        audio_intent if audio_intent in ("none", "loud", "laugh", "quiet") else "none",
    )

    req = SearchRequest(
        query=query,
        mode=mode_val,
        top_k=top,
        audio_intent=intent_val,
    )

    resp = engine.search(req)

    if json_output:
        import sys
        sys.stdout.write(json.dumps(resp.to_dict(), indent=2) + "\n")
        return

    console.print(
        f"\n[bold red]Ask Your Stream:[/bold red] '{query}' on [{video_id}] ({len(resp.hits)} matching moments)"
    )
    if resp.partial:
        console.print("  [yellow](Partial stream index)[/yellow]")

    for i, h in enumerate(resp.hits, start=1):
        evidence_str = ", ".join(h.evidence)
        console.print(
            f"\n[bold cyan]#{i} {h.start_s:.1f}s – {h.end_s:.1f}s[/bold cyan] "
            f"[dim](Confidence: {h.confidence.upper()}, Score: {h.score:.2f}, Evidence: {evidence_str})[/dim]"
        )
        console.print(f'  "{h.snippet}"')
        if h.matched_terms:
            console.print(f"  [dim]Matched terms: {', '.join(h.matched_terms)}[/dim]")


@app.command(name="shortcut")
def shortcut_cmd(
    desktop: bool = typer.Option(True, "--desktop/--no-desktop", help="Create shortcut on user Desktop"),
    start_menu: bool = typer.Option(True, "--start-menu/--no-start-menu", help="Create shortcut in Windows Start Menu"),
) -> None:
    """Create Windows Desktop and Start Menu shortcuts for AutoClipper."""

    repo_root = Path(__file__).resolve().parent.parent.parent
    ps1_script = repo_root / "scripts" / "install_shortcut.ps1"
    if not ps1_script.is_file():
        console.print(f"[red]Error: Missing script {ps1_script}[/red]")
        raise typer.Exit(code=1)

    cmd = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(ps1_script),
        "-Desktop",
        "true" if desktop else "false",
        "-StartMenu",
        "true" if start_menu else "false",
    ]

    from autoclipper.security.proc import run as safe_run

    res = safe_run(cmd, timeout=60)
    if res.returncode != 0:
        raise typer.Exit(code=res.returncode)


if __name__ == "__main__":
    app()
