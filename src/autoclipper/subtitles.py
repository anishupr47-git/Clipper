"""YouTube, WebVTT subtitle parser, and subtitle multi-format exporter for AutoClipper.

Extracts word-level timestamps from YouTube json3 timedtext or WebVTT files,
and exports subtitle tracks in SubRip (.srt), WebVTT (.vtt), and ASS (.ass) formats.

Governed by PLAN.md §6.4, MODULES.md §2.8, and Phase 3 Task 3.4.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from autoclipper.captions import generate_ass
from autoclipper.models import Word
from autoclipper.security.http_client import SUBTITLE_CDN_HOSTS, http_client

logger = logging.getLogger(__name__)


def parse_json3_timedtext(data: dict[str, Any]) -> list[Word]:
    """Parse YouTube timedtext json3 format into a list of Word tokens."""
    words: list[Word] = []
    events = data.get("events", [])

    for ev in events:
        t_start_ms = ev.get("tStartMs")
        if t_start_ms is None:
            continue
        d_dur_ms = ev.get("dDurationMs", 0)
        base_s = float(t_start_ms) / 1000.0
        dur_s = float(d_dur_ms) / 1000.0
        event_end_s = base_s + max(0.2, dur_s)

        segs = ev.get("segs", [])
        if not segs:
            continue

        # Extract tokens from segs
        seg_tokens: list[tuple[str, float]] = []
        for s in segs:
            raw_text = s.get("utf8", "")
            # Filter zero-width, non-breaking spaces and newline markers
            clean_text = raw_text.replace("\u200b", "").replace("\n", " ").strip()
            if not clean_text:
                continue

            t_offset_ms = s.get("tOffsetMs", 0)
            token_s = base_s + (float(t_offset_ms) / 1000.0)
            seg_tokens.append((clean_text, token_s))

        if not seg_tokens:
            continue

        # Distribute token end timestamps
        for idx, (tok_text, tok_start) in enumerate(seg_tokens):
            if idx + 1 < len(seg_tokens):
                tok_end = seg_tokens[idx + 1][1]
            else:
                tok_end = event_end_s

            # Guard duration sanity
            dur = max(0.05, tok_end - tok_start)
            tok_end = tok_start + min(dur, 2.5)

            words.append(Word(w=tok_text, s=round(tok_start, 3), e=round(tok_end, 3)))

    return words


def parse_vtt_timestamps(vtt_text: str) -> list[Word]:
    """Parse WebVTT file cues into word-level tokens using linear interpolation."""
    words: list[Word] = []
    timecode_pattern = re.compile(
        r"(?:(\d{1,2}):)?(\d{2}):(\d{2})\.(\d{3})\s*-->\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})\.(\d{3})"
    )

    lines = vtt_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        m = timecode_pattern.search(line)
        if m:
            # Parse start and end seconds
            h1, m1, s1, ms1 = m.group(1), m.group(2), m.group(3), m.group(4)
            h2, m2, s2, ms2 = m.group(5), m.group(6), m.group(7), m.group(8)

            t0 = (int(h1 or 0) * 3600) + (int(m1) * 60) + int(s1) + (int(ms1) / 1000.0)
            t1 = (int(h2 or 0) * 3600) + (int(m2) * 60) + int(s2) + (int(ms2) / 1000.0)

            # Read text lines until empty line
            text_lines = []
            i += 1
            while i < len(lines) and lines[i].strip() and not timecode_pattern.search(lines[i]):
                clean_line = re.sub(r"<[^>]+>", "", lines[i].strip())
                if clean_line and not clean_line.startswith("WEBVTT") and not clean_line.startswith("NOTE"):
                    text_lines.append(clean_line)
                i += 1

            full_text = " ".join(text_lines).strip()
            full_text = re.sub(r"\[[^\]]*\]|\([^\)]*\)", "", full_text).strip()
            sub_words = full_text.split()
            if sub_words and t1 > t0:
                step = (t1 - t0) / len(sub_words)
                for idx, sw in enumerate(sub_words):
                    ws = t0 + (idx * step)
                    we = ws + step
                    words.append(Word(w=sw, s=round(ws, 3), e=round(we, 3)))
            continue
        i += 1

    return words


def fetch_subtitles_from_info(info: dict[str, Any]) -> list[Word] | None:
    """Attempt to extract and parse English subtitles directly from yt-dlp info metadata."""
    sub_dict = info.get("subtitles") or {}
    auto_dict = info.get("automatic_captions") or {}

    en_candidates = (
        sub_dict.get("en")
        or sub_dict.get("en-US")
        or auto_dict.get("en")
        or auto_dict.get("en-US")
        or []
    )

    if not en_candidates:
        return None

    # Priority 1: json3 format (has segment-level offsets)
    json3_entry = next((s for s in en_candidates if s.get("ext") == "json3"), None)
    if json3_entry and json3_entry.get("url"):
        try:
            status, _, body = http_client.request(
                "GET",
                json3_entry["url"],
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                timeout_s=15.0,
                max_bytes=1024 * 1024,
                max_redirects=0,
                extra_allowed_hosts=SUBTITLE_CDN_HOSTS,
            )
            if status == 200:
                data = json.loads(body.decode("utf-8"))
                words = parse_json3_timedtext(data)
                if words:
                    logger.info("Successfully parsed %d words from YouTube json3 subtitles", len(words))
                    return words
        except Exception as exc:
            logger.warning("Failed to fetch/parse json3 subtitles: %s", exc)

    # Priority 2: vtt format
    vtt_entry = next((s for s in en_candidates if s.get("ext") == "vtt"), None)
    if vtt_entry and vtt_entry.get("url"):
        try:
            status, _, body = http_client.request(
                "GET",
                vtt_entry["url"],
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                timeout_s=15.0,
                max_bytes=1024 * 1024,
                max_redirects=0,
                extra_allowed_hosts=SUBTITLE_CDN_HOSTS,
            )
            if status == 200:
                words = parse_vtt_timestamps(body.decode("utf-8", errors="replace"))
                if words:
                    logger.info("Successfully parsed %d words from YouTube WebVTT subtitles", len(words))
                    return words
        except Exception as exc:
            logger.warning("Failed to fetch/parse WebVTT subtitles: %s", exc)

    return None


# ── Exporters (Task 3.4) ────────────────────────────────────────────────────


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
