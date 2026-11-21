"""Output packaging module for AutoClipper.

Organizes upload-ready MP4 clips, structured upload_metadata.json,
contact sheet visual summaries, audit reports, and tracking entries in posts.csv.
Governed by PLAN.md §6.14, MODULES.md §2.21, and GROWTH_LOOP.md §8.
"""

import csv
import json
import logging
import shutil
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from autoclipper.config import Config
from autoclipper.models import Clip

logger = logging.getLogger(__name__)

POSTS_CSV_HEADER = [
    "video_id",
    "clip_id",
    "title",
    "scheduled_date",
    "posted_date",
    "views_24h",
    "views_7d",
    "retention_pct",
    "likes",
    "shares",
    "hook_type",
    "status",
]


def update_posts_csv(csv_path: Path | str, video_id: str, clips: list[Clip]) -> None:
    """Append newly generated clips to posts.csv tracking spreadsheet."""
    target_path = Path(csv_path).resolve()
    target_path.parent.mkdir(parents=True, exist_ok=True)

    existing_keys: set[tuple[str, str]] = set()
    if target_path.is_file():
        with open(target_path, "r", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            _ = next(reader, None)
            for row in reader:
                if len(row) >= 2:
                    existing_keys.add((row[0], row[1]))

    write_header = not target_path.is_file() or target_path.stat().st_size == 0

    with open(target_path, "a", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        if write_header:
            writer.writerow(POSTS_CSV_HEADER)

        for clip in clips:
            if (video_id, clip.id) in existing_keys:
                continue
            writer.writerow([
                video_id,
                clip.id,
                clip.meta.title,
                "",  # scheduled_date
                "",  # posted_date
                "0",  # views_24h
                "0",  # views_7d
                "0.0",  # retention_pct
                "0",  # likes
                "0",  # shares
                "statement",  # hook_type
                "ready",  # status
            ])


def generate_report_markdown(video_id: str, clips: list[Clip], credit_line: str = "") -> str:
    """Generate Markdown production audit report."""
    lines = [
        f"# AutoClipper Production Report: {video_id}",
        "",
        f"**Source Video:** `{video_id}`  ",
        f"**Attribution:** `{credit_line}`  ",
        f"**Clips Generated:** {len(clips)}",
        "",
        "## Generated Clips Summary",
        "",
        "| Clip ID | Title | Start | End | Duration | Framing |",
        "|---|---|---|---|---|---|",
    ]

    for c in clips:
        dur = c.end - c.start
        lines.append(
            f"| `{c.id}` | {c.meta.title} | {c.start:.1f}s | {c.end:.1f}s | {dur:.1f}s | `{c.framing}` |"
        )

    lines.extend([
        "",
        "## Upload Metadata & Descriptions",
        "",
    ])

    for c in clips:
        lines.extend([
            f"### `{c.id}`: {c.meta.title}",
            f"- **Hook:** {c.meta.hook}",
            f"- **Caption:** {c.meta.caption or c.meta.title}",
            f"- **Pinned Comment:** {c.meta.pinned_comment}",
            f"- **Hashtags:** `{' '.join(c.meta.hashtags)}`",
            "",
            "```text",
            f"{c.meta.caption or c.meta.title}",
            "",
            f"{credit_line}",
            "",
            f"{' '.join(c.meta.hashtags)}",
            "```",
            "",
        ])

    return "\n".join(lines)


def generate_contact_sheet(
    video_path: Path | str,
    out_path: Path | str,
    grid: tuple[int, int] = (3, 3),
) -> None:
    """Extract sample frames and composite a 3x3 contact sheet JPG."""
    vp = Path(video_path).resolve()
    target = Path(out_path).resolve()

    cap = cv2.VideoCapture(str(vp))
    if not cap.isOpened():
        return

    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    rows, cols = grid
    num_samples = rows * cols

    if total_frames <= 0 or num_samples <= 0:
        cap.release()
        return

    step = max(1, total_frames // (num_samples + 1))
    sample_indices = [step * (i + 1) for i in range(num_samples)]

    thumb_w, thumb_h = 240, 426
    sheet = np.zeros((rows * thumb_h, cols * thumb_w, 3), dtype=np.uint8)

    for idx, frame_idx in enumerate(sample_indices):
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ret, frame = cap.read()
        if not ret:
            break
        resized = cv2.resize(frame, (thumb_w, thumb_h), interpolation=cv2.INTER_AREA)
        r = idx // cols
        c = idx % cols
        sheet[r * thumb_h : (r + 1) * thumb_h, c * thumb_w : (c + 1) * thumb_w] = resized

    cap.release()
    target.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(target), sheet)


def package_clips(
    video_id: str,
    clips: list[Clip],
    rendered_paths: list[Path],
    cfg: Config,
    credit_line: str = "",
) -> Path:
    """Package rendered clips and generate upload metadata, contact sheets, and reports."""
    out_dir = cfg.resolved_output_dir / video_id
    out_dir.mkdir(parents=True, exist_ok=True)

    metadata_list: list[dict[str, Any]] = []

    for i, clip in enumerate(clips):
        dest_clip = out_dir / f"clip_{i}.mp4"
        if i < len(rendered_paths):
            src_path = Path(rendered_paths[i]).resolve()
            if src_path.is_file() and src_path != dest_clip:
                shutil.copy2(src_path, dest_clip)

        description_text = (
            f"{clip.meta.title}\n\n"
            f"{credit_line}\n\n"
            f"{' '.join(clip.meta.hashtags)}"
        ).strip()

        metadata_list.append({
            "clip_id": f"clip_{i}",
            "title": clip.meta.title,
            "caption": clip.meta.caption or description_text,
            "description": description_text,
            "hook": clip.meta.hook,
            "pinned_comment": clip.meta.pinned_comment,
            "hashtags": clip.meta.hashtags,
            "start": clip.start,
            "end": clip.end,
            "framing": clip.framing,
            "score": round(clip.score, 4),
            "reason": clip.reason,
        })

    # 1. upload_metadata.json
    with open(out_dir / "upload_metadata.json", "w", encoding="utf-8") as f:
        json.dump(metadata_list, f, indent=2)

    # 2. report.md
    report_text = generate_report_markdown(video_id, clips, credit_line=credit_line)
    (out_dir / "report.md").write_text(report_text, encoding="utf-8")

    # 3. contact_sheet.jpg
    first_clip_file = out_dir / "clip_0.mp4"
    if first_clip_file.is_file():
        generate_contact_sheet(first_clip_file, out_dir / "contact_sheet.jpg")

    # 4. posts.csv
    update_posts_csv(cfg.resolved_output_dir / "posts.csv", video_id, clips)

    return out_dir
