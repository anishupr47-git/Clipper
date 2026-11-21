"""Interactive review interface for AutoClipper clips and metadata.

Governed by PLAN.md §6.15, EXECUTION.md Phase 3, and GROWTH_LOOP.md.
"""

from pathlib import Path
import json
import logging
from typing import Any, List, Optional
from rich.console import Console
from rich.table import Table

from autoclipper.config import Config
from autoclipper import housekeeping

logger = logging.getLogger(__name__)
console = Console()


def load_clip_metadata(output_dir: Path) -> List[dict]:
    """Load metadata package from output/<video_id>/upload_metadata.json."""
    meta_path = output_dir / "upload_metadata.json"
    if not meta_path.is_file():
        return []

    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning("Failed to parse metadata file %s: %s", meta_path, e)
        return []


def save_clip_metadata(output_dir: Path, data: List[dict]) -> None:
    """Save updated clip metadata to output/<video_id>/upload_metadata.json."""
    meta_path = output_dir / "upload_metadata.json"
    meta_path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def build_review_blocks(video_id: str, output_dir: Path, cfg: Config) -> Optional[Any]:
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
            clip_id = c.get("id", f"clip_{idx}")
            clip_path = output_dir / f"{clip_id}.mp4"
            meta = c.get("meta", {})

            with gr.Tab(f"Clip {idx + 1}: {clip_id}"):
                with gr.Row():
                    with gr.Column(scale=1):
                        if clip_path.is_file():
                            gr.Video(str(clip_path), label="Rendered Video (1080x1920)")
                        else:
                            gr.Markdown(f"*Video file not found at: {clip_path}*")

                    with gr.Column(scale=1):
                        hook_box = gr.Textbox(value=meta.get("hook", ""), label="Hook Banner (ALL CAPS)")
                        title_box = gr.Textbox(value=meta.get("title", ""), label="Upload Title")
                        comment_box = gr.Textbox(value=meta.get("pinned_comment", ""), label="Pinned Comment")
                        tags_box = gr.Textbox(value=" ".join(meta.get("hashtags", [])), label="Hashtags")

                        save_btn = gr.Button("Save Metadata Updates", variant="primary")

                        def make_save_fn(c_idx: int):
                            def _save(h: str, t: str, cm: str, tg: str) -> str:
                                current_clips = load_clip_metadata(output_dir)
                                if c_idx < len(current_clips):
                                    current_clips[c_idx]["meta"]["hook"] = h.upper().strip()
                                    current_clips[c_idx]["meta"]["title"] = t.strip()
                                    current_clips[c_idx]["meta"]["pinned_comment"] = cm.strip()
                                    current_clips[c_idx]["meta"]["hashtags"] = tg.strip().split()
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

        for c in clips:
            meta = c.get("meta", {})
            clip_id = c.get("id", "unknown")
            file_path = str(output_dir / f"{clip_id}.mp4")
            table.add_row(
                clip_id,
                meta.get("hook", ""),
                meta.get("title", ""),
                " ".join(meta.get("hashtags", [])),
                file_path,
            )

        console.print(table)
        console.print("\n[dim]Note: Install `gradio` to enable the full web player review interface.[/dim]")
