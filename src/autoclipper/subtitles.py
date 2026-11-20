"""YouTube and WebVTT subtitle parser for AutoClipper.

Extracts word-level timestamps from YouTube json3 timedtext or WebVTT files,
enabling instant 0-second transcript ingestion for long streams.
Governed by PLAN.md §6.4 and MODULES.md §2.8.
"""

import json
import logging
import re
from typing import Any
import urllib.request

from autoclipper.models import Word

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
            offset_ms = s.get("tOffsetMs", 0)
            token_s = base_s + (float(offset_ms) / 1000.0)
            # A segment might contain multiple space-separated words
            sub_words = clean_text.split()
            for sw in sub_words:
                seg_tokens.append((sw, token_s))

        if not seg_tokens:
            continue

        # Assign end timestamps to each token
        num_tokens = len(seg_tokens)
        for i, (w_text, w_start) in enumerate(seg_tokens):
            if i + 1 < num_tokens:
                next_start = seg_tokens[i + 1][1]
                w_end = next_start if next_start > w_start else w_start + 0.25
            else:
                w_end = max(w_start + 0.25, event_end_s)

            # Clean word: ignore pure punctuation / sound effects like [music]
            if w_text.startswith("(") and w_text.endswith(")"):
                continue
            if w_text.startswith("[") and w_text.endswith("]"):
                continue

            words.append(Word(w=w_text, s=round(w_start, 3), e=round(w_end, 3)))

    return words


def parse_vtt_timestamps(vtt_text: str) -> list[Word]:
    """Parse WebVTT subtitle text into a list of Word tokens with interpolated timing."""
    words: list[Word] = []
    # Match timecodes: 00:01:23.456 --> 00:01:26.789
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
                # Strip VTT formatting tags like <c> </c>
                clean_line = re.sub(r"<[^>]+>", "", lines[i].strip())
                if clean_line and not clean_line.startswith("WEBVTT") and not clean_line.startswith("NOTE"):
                    text_lines.append(clean_line)
                i += 1

            full_text = " ".join(text_lines).strip()
            # Clean sound annotations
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

    # Prefer manual English, fallback to automatic English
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
            req = urllib.request.Request(
                json3_entry["url"],
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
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
            req = urllib.request.Request(
                vtt_entry["url"],
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                vtt_text = resp.read().decode("utf-8", errors="replace")
                words = parse_vtt_timestamps(vtt_text)
                if words:
                    logger.info("Successfully parsed %d words from YouTube WebVTT subtitles", len(words))
                    return words
        except Exception as exc:
            logger.warning("Failed to fetch/parse WebVTT subtitles: %s", exc)

    return None
