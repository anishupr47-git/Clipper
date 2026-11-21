"""Interactive review interface for AutoClipper clips and metadata.

Governed by PLAN.md §6.15, EXECUTION.md Phase 3, and GROWTH_LOOP.md.
"""

import json
import logging
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from autoclipper import housekeeping
from autoclipper.config import Config

logger = logging.getLogger(__name__)
console = Console()


def _get_meta_and_id(c: dict[str, Any], idx: int) -> tuple[str, dict[str, Any]]:
    """Extract clip_id and metadata dict supporting both flat and nested schemas."""
    clip_id = c.get("clip_id") or c.get("id") or f"clip_{idx}"
    meta = c.get("meta") if isinstance(c.get("meta"), dict) else c
    return str(clip_id), meta


def load_clip_metadata(output_dir: Path) -> list[dict[str, Any]]:
    """Load metadata package from output/<video_id>/upload_metadata.json."""
    meta_path = output_dir / "upload_metadata.json"
    if not meta_path.is_file():
        return []

    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("Failed to parse metadata file %s: %s", meta_path, e)
        return []


def save_clip_metadata(output_dir: Path, data: list[dict[str, Any]]) -> None:
    """Save updated clip metadata to output/<video_id>/upload_metadata.json."""
    meta_path = output_dir / "upload_metadata.json"
    meta_path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def build_review_blocks(video_id: str, output_dir: Path, cfg: Config) -> Any | None:
    """Construct Gradio review UI blocks for previewing clips and tuning hooks."""
    try:
        import gradio as gr
    except (ImportError, TypeError):
        return None

    clips = load_clip_metadata(output_dir)

    with gr.Blocks(title=f"AutoClipper Review - {video_id}") as demo:
        gr.Markdown(f"# AutoClipper Review: `{video_id}`")
        gr.Markdown("Review generated 9:16 clips, adjust hooks/titles, and finalize for upload.")

        contact_sheet = output_dir / "contact_sheet.jpg"
        if contact_sheet.is_file():
            gr.Image(str(contact_sheet), label="Contact Sheet Preview")

        for idx, c in enumerate(clips):
            clip_id, meta = _get_meta_and_id(c, idx)
            clip_path = output_dir / f"{clip_id}.mp4"

            with gr.Tab(f"Clip {idx + 1}: {clip_id}"), gr.Row():
                with gr.Column(scale=1):
                    if clip_path.is_file():
                        gr.Video(str(clip_path), label="Rendered Video (1080x1920)")
                    else:
                        gr.Markdown(f"*Video file not found at: {clip_path}*")

                with gr.Column(scale=1):
                    hook_box = gr.Textbox(value=str(meta.get("hook", "")), label="Hook Banner (ALL CAPS)")
                    title_box = gr.Textbox(value=str(meta.get("title", "")), label="Upload Title")
                    comment_box = gr.Textbox(value=str(meta.get("pinned_comment", "")), label="Pinned Comment")
                    raw_tags = meta.get("hashtags", [])
                    tags_str = " ".join(raw_tags) if isinstance(raw_tags, list) else str(raw_tags)
                    tags_box = gr.Textbox(value=tags_str, label="Hashtags")

                    save_btn = gr.Button("Save Metadata Updates", variant="primary")

                    def make_save_fn(c_idx: int):
                        def _save(h: str, t: str, cm: str, tg: str) -> str:
                            current_clips = load_clip_metadata(output_dir)
                            if c_idx < len(current_clips):
                                entry = current_clips[c_idx]
                                target = entry["meta"] if ("meta" in entry and isinstance(entry["meta"], dict)) else entry
                                target["hook"] = h.upper().strip()
                                target["title"] = t.strip()
                                target["pinned_comment"] = cm.strip()
                                target["hashtags"] = tg.strip().split()
                                save_clip_metadata(output_dir, current_clips)
                                return "Changes saved successfully!"
                            return "Save error: index out of range"
                        return _save

                    status_msg = gr.Markdown("")
                    save_btn.click(
                        fn=make_save_fn(idx),
                        inputs=[hook_box, title_box, comment_box, tags_box],
                        outputs=[status_msg],
                    )

        mark_posted_btn = gr.Button("Mark Video as Posted (Start 48h Cleanup Buffer)", variant="secondary")
        posted_status = gr.Markdown("")

        def _on_mark_posted() -> str:
            try:
                housekeeping.mark_posted(cfg.resolved_output_dir, video_id)
                return f"Successfully marked {video_id} as posted. 48h cleanup buffer active."
            except Exception as e:
                logger.error("Failed to mark %s as posted: %s", video_id, e)
                return f"Failed to mark as posted: {e}"

        mark_posted_btn.click(fn=_on_mark_posted, outputs=[posted_status])

    return demo


def launch_review_ui(video_id: str, cfg: Config, port: int = 7860) -> None:
    """Launch interactive review web server or display rich console inspection."""
    output_dir = cfg.resolved_output_dir / video_id
    if not output_dir.is_dir():
        console.print(f"[bold red]Output directory not found:[/bold red] {output_dir}")
        return

    clips = load_clip_metadata(output_dir)

    demo = build_review_blocks(video_id, output_dir, cfg)
    if demo is not None:
        console.print(f"[bold green]Launching AutoClipper Review UI for {video_id} on port {port}...[/bold green]")
        demo.launch(server_name="127.0.0.1", server_port=port, inbrowser=False, quiet=True)
    else:
        # Fallback console inspector if gradio is not installed
        console.print(f"\n[bold cyan]AutoClipper Clip Review: {video_id}[/bold cyan]")
        table = Table(title=f"Generated Clips for {video_id}")
        table.add_column("Clip ID", style="bold cyan")
        table.add_column("Hook Banner", style="bold yellow")
        table.add_column("Title", style="white")
        table.add_column("Hashtags", style="dim")
        table.add_column("File Path", style="dim green")

        for idx, c in enumerate(clips):
            clip_id, meta = _get_meta_and_id(c, idx)
            file_path = str(output_dir / f"{clip_id}.mp4")
            raw_tags = meta.get("hashtags", [])
            tags_str = " ".join(raw_tags) if isinstance(raw_tags, list) else str(raw_tags)
            table.add_row(
                clip_id,
                str(meta.get("hook", "")),
                str(meta.get("title", "")),
                tags_str,
                file_path,
            )

        console.print(table)
        console.print("\n[dim]Note: Install `gradio` to enable the full web player review interface.[/dim]")
