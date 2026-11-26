#!/usr/bin/env python3
"""AutoClipper Reproducible Smoke & Demo Generator.

Generates a standalone, reproducible 15-second showcase clip with kinetic
karaoke subtitles, hook banner pill, and viral metadata in under 30 seconds.
Requires no network or external video downloads.

Governed by V3_PLAN.md Phase 6, Task 6.5.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

from autoclipper.banner_renderer import render_banner_pill
from autoclipper.captions import generate_ass
from autoclipper.config import Config, load_config
from autoclipper.models import Word
from autoclipper.render import render_clip, verify_output


def generate_synthetic_source(output_path: Path, duration_s: float = 15.0) -> Path:
    """Generate a synthetic 1080p 30fps video with stereo audio using FFmpeg."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        "ffmpeg",
        "-y",
        "-nostdin",
        "-f", "lavfi",
        "-i", f"testsrc=duration={duration_s}:size=1920x1080:rate=30",
        "-f", "lavfi",
        "-i", f"sine=frequency=440:duration={duration_s}",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-ar", "48000",
        str(output_path),
    ]

    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg synthetic media generation failed: {res.stderr[-400:]}")

    return output_path


def run_demo_job(
    output_dir: Path | str = "output/demo_showcase",
    duration_s: float = 15.0,
    force_cpu: bool = False,
    hook_text: str = "WAIT UNTIL THE END!",
    cfg: Config | None = None,
) -> dict[str, Any]:
    """Execute complete reproducible demo job producing vertical clip, captions, and metadata."""
    t_start = time.perf_counter()
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = out_dir / "work"
    work_dir.mkdir(parents=True, exist_ok=True)

    if cfg is None:
        cfg = load_config()

    if force_cpu:
        cfg.video_encoder = "cpu"

    # 1. Create synthetic source video
    raw_source = work_dir / "demo_source.mp4"
    if not raw_source.exists() or raw_source.stat().st_size == 0:
        generate_synthetic_source(raw_source, duration_s=duration_s)

    # 2. Build synthetic word tokens for kinetic subtitles
    words = [
        Word(w="Wait", s=0.5, e=1.2),
        Word(w="until", s=1.2, e=1.8),
        Word(w="you", s=1.8, e=2.3),
        Word(w="see", s=2.3, e=3.0),
        Word(w="what", s=3.2, e=3.8),
        Word(w="happens", s=3.8, e=4.6),
        Word(w="next!", s=4.6, e=5.5),
        Word(w="AutoClipper", s=6.0, e=7.2),
        Word(w="runs", s=7.2, e=7.8),
        Word(w="100%", s=7.8, e=8.6),
        Word(w="offline", s=8.6, e=9.5),
        Word(w="and", s=9.5, e=10.0),
        Word(w="local.", s=10.0, e=11.2),
        Word(w="Follow", s=11.8, e=12.6),
        Word(w="for", s=12.6, e=13.0),
        Word(w="more!", s=13.0, e=14.2),
    ]

    # 3. Generate kinetic ASS subtitle file
    ass_path = work_dir / "demo_captions.ass"
    generate_ass(
        words=words,
        t0=0.0,
        out_path=ass_path,
        font_name=cfg.caption_font if cfg else None,
        font_size=cfg.caption_size if cfg else None,
        aspect_ratio="9:16",
    )

    # 4. Generate hook pill banner
    banner_path = work_dir / "demo_banner.png"
    pill_rgba, _ = render_banner_pill(
        text=hook_text,
        frame_w=1080,
    )
    from PIL import Image
    Image.fromarray(pill_rgba).save(banner_path)

    # 5. Render finalized vertical 9:16 clip
    final_clip = out_dir / "clip_0.mp4"
    rendered_path = render_clip(
        cut_path=raw_source,
        ass_path=ass_path,
        out_path=final_clip,
        cfg=cfg,
        banner_rgba=banner_path,
        banner_visibility="hook",
        clip_duration=duration_s,
        aspect_ratio="9:16",
        encoder="cpu" if force_cpu else None,
    )

    # 6. Verify rendered clip integrity
    verification = verify_output(rendered_path)
    if not verification.ok:
        raise RuntimeError(f"Demo clip verification failed: {verification.errors}")

    # 7. Package upload_metadata.json
    metadata = [
        {
            "clip_id": "clip_0",
            "title": "Why Everyone Is Switching To Local AI Video Editing",
            "hook": hook_text,
            "caption": (
                "Wait until you see what happens next! AutoClipper runs 100% offline "
                "with zero cloud subscriptions. Drop your thoughts below! 👇\n\n"
                "#LocalAI #AutoClipper #VideoEditing #Shorts #TikTok"
            ),
            "pinned_comment": "Would you switch from cloud clippers to a 100% local GPU workflow?",
            "hashtags": ["#LocalAI", "#AutoClipper", "#VideoEditing", "#Shorts", "#TikTok"],
            "start": 0.0,
            "end": duration_s,
            "aspect_ratio": "9:16",
        }
    ]
    meta_path = out_dir / "upload_metadata.json"
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)

    # 8. Package report.md audit log
    elapsed = time.perf_counter() - t_start
    report_content = (
        f"# AutoClipper Demo Showcase Report\n\n"
        f"- **Status**: Complete & Verified\n"
        f"- **Output Clip**: `{final_clip.name}` ({duration_s:.1f}s, 1080x1920)\n"
        f"- **Render Time**: {elapsed:.2f} seconds\n"
        f"- **Privacy**: 100% Local / Zero Cloud APIs\n"
        f"- **Audio & Video Check**: Validated (Faststart OK, Streams OK)\n"
    )
    report_path = out_dir / "report.md"
    report_path.write_text(report_content, encoding="utf-8")

    return {
        "ok": True,
        "clip_path": str(final_clip),
        "metadata_path": str(meta_path),
        "report_path": str(report_path),
        "elapsed_seconds": elapsed,
        "duration_seconds": duration_s,
    }


def main() -> int:
    """CLI entrypoint for standalone execution."""
    parser = argparse.ArgumentParser(description="AutoClipper Demo Generator")
    parser.add_argument(
        "--output-dir",
        "-o",
        default="output/demo_showcase",
        help="Target output directory for demo deliverables",
    )
    parser.add_argument(
        "--duration",
        "-d",
        type=float,
        default=15.0,
        help="Clip duration in seconds (default: 15.0)",
    )
    parser.add_argument(
        "--cpu",
        action="store_true",
        help="Force CPU software encoding (libx264)",
    )
    parser.add_argument(
        "--hook",
        default="WAIT UNTIL THE END!",
        help="Hook banner headline text",
    )

    args = parser.parse_args()

    print("\n🎬 AutoClipper Reproducible Smoke & Demo Generator")
    print(f"Target Output: {args.output_dir}")
    print(f"Duration:      {args.duration}s")
    print(f"Engine:        {'CPU (libx264)' if args.cpu else 'Auto (NVENC preferred)'}")
    print("--------------------------------------------------")

    try:
        res = run_demo_job(
            output_dir=args.output_dir,
            duration_s=args.duration,
            force_cpu=args.cpu,
            hook_text=args.hook,
        )
        print(f"\n✨ Demo clip successfully rendered in {res['elapsed_seconds']:.2f}s!")
        print(f"📁 Deliverable: {res['clip_path']}")
        print(f"📝 Metadata:    {res['metadata_path']}")
        print(f"📊 Report:      {res['report_path']}")
        return 0
    except Exception as e:
        print(f"\n❌ Demo generation failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
