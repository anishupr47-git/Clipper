"""Subtitle export module for AutoClipper.

Generates standard subtitle tracks in SubRip (.srt), WebVTT (.vtt), and
Advanced SubStation Alpha (.ass) formats from word timestamps.

Governed by PLAN.md §4.3 and Phase 3 Task 3.4.
"""

from __future__ import annotations

import logging
from pathlib import Path

from autoclipper.captions import generate_ass
from autoclipper.models import Word

logger = logging.getLogger(__name__)


def format_srt_time(seconds: float) -> str:
    """Format floating seconds into SRT timestamp format: HH:MM:SS,mmm."""
    sec = max(0.0, float(seconds))
    hours = int(sec // 3600)
    minutes = int((sec % 3600) // 60)
    secs = int(sec % 60)
    millis = int(round((sec - int(sec)) * 1000)) % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def format_vtt_time(seconds: float) -> str:
    """Format floating seconds into WebVTT timestamp format: HH:MM:SS.mmm."""
    sec = max(0.0, float(seconds))
    hours = int(sec // 3600)
    minutes = int((sec % 3600) // 60)
    secs = int(sec % 60)
    millis = int(round((sec - int(sec)) * 1000)) % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"


def group_words_into_sentences(words: list[Word], max_words: int = 7) -> list[list[Word]]:
    """Group sequential words into natural caption sentences/chunks."""
    chunks: list[list[Word]] = []
    current: list[Word] = []

    for w in words:
        current.append(w)
        if len(current) >= max_words or w.w.endswith((".", "!", "?", "\n")):
            chunks.append(current)
            current = []

    if current:
        chunks.append(current)
    return chunks


def export_srt(
    words: list[Word],
    out_path: Path | str,
    t0: float = 0.0,
    max_words_per_cue: int = 7,
) -> Path:
    """Export word timestamps as a standard SubRip (.srt) subtitle file."""
    p = Path(out_path).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)

    rel_words = [w for w in words if w.e > t0]
    chunks = group_words_into_sentences(rel_words, max_words=max_words_per_cue)

    cues: list[str] = []
    cue_idx = 1

    for chunk in chunks:
        c_start = max(0.0, chunk[0].s - t0)
        c_end = max(c_start + 0.2, chunk[-1].e - t0)
        text = " ".join(w.w for w in chunk).strip()
        if not text:
            continue

        cue_block = (
            f"{cue_idx}\n"
            f"{format_srt_time(c_start)} --> {format_srt_time(c_end)}\n"
            f"{text}\n"
        )
        cues.append(cue_block)
        cue_idx += 1

    p.write_text("\n".join(cues) + "\n", encoding="utf-8")
    return p


def export_vtt(
    words: list[Word],
    out_path: Path | str,
    t0: float = 0.0,
    max_words_per_cue: int = 7,
) -> Path:
    """Export word timestamps as a standard WebVTT (.vtt) subtitle file."""
    p = Path(out_path).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)

    rel_words = [w for w in words if w.e > t0]
    chunks = group_words_into_sentences(rel_words, max_words=max_words_per_cue)

    lines: list[str] = ["WEBVTT", ""]

    for idx, chunk in enumerate(chunks, start=1):
        c_start = max(0.0, chunk[0].s - t0)
        c_end = max(c_start + 0.2, chunk[-1].e - t0)
        text = " ".join(w.w for w in chunk).strip()
        if not text:
            continue

        cue_block = (
            f"{idx}\n"
            f"{format_vtt_time(c_start)} --> {format_vtt_time(c_end)}\n"
            f"{text}\n"
        )
        lines.append(cue_block)

    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def export_all_subtitles(
    words: list[Word],
    base_path_without_ext: Path | str,
    t0: float = 0.0,
    style: str | None = None,
    aspect_ratio: str = "9:16",
) -> dict[str, Path]:
    """Export .ass, .srt, and .vtt subtitle packages to disk."""
    base_p = Path(base_path_without_ext).resolve()
    ass_p = base_p.with_suffix(".ass")
    srt_p = base_p.with_suffix(".srt")
    vtt_p = base_p.with_suffix(".vtt")

    generate_ass(words, t0=t0, out_path=ass_p, aspect_ratio=aspect_ratio, style=style)
    export_srt(words, out_path=srt_p, t0=t0)
    export_vtt(words, out_path=vtt_p, t0=t0)

    return {
        "ass": ass_p,
        "srt": srt_p,
        "vtt": vtt_p,
    }
