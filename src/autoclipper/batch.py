"""Playlist and Batch Input Queue Processing.

Governed by PLAN.md §7 Task 4.5:
Supports YouTube playlists, directories of video files, and batch URL lists.
Processes items sequentially via the SQLite job queue.
"""

import logging
from pathlib import Path
from typing import Any, Callable

from autoclipper.config import Config
from autoclipper.job_queue import JobQueue

logger = logging.getLogger(__name__)

VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}


def is_playlist_url(url: str) -> bool:
    """Detect if a URL points to a YouTube playlist."""
    clean = str(url).strip()
    return "list=" in clean or "youtube.com/playlist" in clean


def is_batch_input(target: str | Path) -> bool:
    """Check if target represents a playlist URL, directory, or batch list file."""
    s = str(target).strip()
    if is_playlist_url(s):
        return True

    p = Path(s)
    if p.is_dir():
        return True
    if p.is_file() and p.suffix.lower() in (".txt", ".csv"):
        return True
    return False


def extract_playlist_urls(playlist_url: str, max_items: int = 50) -> list[str]:
    """Extract individual video URLs from a YouTube playlist without downloading media."""
    import json
    import re
    import sys
    from urllib.parse import parse_qs, urlparse

    from autoclipper.security.proc import run as safe_run

    clean_url = playlist_url.strip()
    parsed = urlparse(clean_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() != "https" or host not in ("youtube.com", "www.youtube.com", "m.youtube.com"):
        return []
    list_ids = parse_qs(parsed.query).get("list")
    if not list_ids or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", list_ids[0]):
        return []
    canonical_playlist = f"https://www.youtube.com/playlist?list={list_ids[0]}"

    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--ignore-config",
        "--flat-playlist",
        "--dump-single-json",
        "--restrict-filenames",
        "--no-exec",
        "--no-plugin-dirs",
        "--downloader",
        "dash,m3u8:native",
        "--use-extractors",
        "youtube,-generic",
        "--",
        canonical_playlist,
    ]
    video_urls: list[str] = []
    try:
        proc = safe_run(cmd, timeout=60)
        if proc.returncode != 0:
            return []
        info = json.loads(proc.stdout)
        if info and "entries" in info:
            for entry in info["entries"]:
                if not entry:
                    continue
                vid_id = entry.get("id")
                url = entry.get("url") or (f"https://www.youtube.com/watch?v={vid_id}" if vid_id else None)
                if url:
                    video_urls.append(url)
                if len(video_urls) >= max_items:
                    break
    except Exception as exc:
        logger.warning("Failed to extract playlist entries from %s: %s", playlist_url, exc)
    return video_urls


def expand_batch_input(target: str | Path, max_items: int = 50) -> list[str]:
    """Expand playlist URL, folder, or text file into a flat list of video sources."""
    s = str(target).strip()
    if is_playlist_url(s):
        return extract_playlist_urls(s, max_items=max_items)

    p = Path(s)
    if p.is_dir():
        found = [
            str(f.resolve())
            for f in sorted(p.iterdir())
            if f.is_file() and f.suffix.lower() in VIDEO_EXTENSIONS
        ]
        return found[:max_items]

    if p.is_file() and p.suffix.lower() in (".txt", ".csv"):
        lines: list[str] = []
        with open(p, "r", encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if stripped and not stripped.startswith("#"):
                    lines.append(stripped)
                if len(lines) >= max_items:
                    break
        return lines

    # Single video file or URL fallback
    return [s]


def enqueue_batch(
    sources: list[str],
    cfg: Config,
    preset_name: str | None = None,
    queue: JobQueue | None = None,
) -> list[str]:
    """Enqueue a batch of video sources into the SQLite JobQueue."""
    import uuid

    jq = queue or JobQueue()
    job_ids: list[str] = []

    for src in sources:
        jid = str(uuid.uuid4())[:8]
        preliminary_id = Path(src).stem if Path(src).is_file() else src[-11:]
        jq.enqueue(
            job_id=jid,
            source=src,
            config=cfg,
            video_id=preliminary_id,
            preset_name=preset_name,
        )
        job_ids.append(jid)

    logger.info("Enqueued batch of %d jobs into queue", len(job_ids))
    return job_ids


def process_batch_sequential(
    job_ids: list[str],
    pipeline_fn: Callable[[str, dict[str, Any]], None],
    queue: JobQueue,
) -> dict[str, Any]:
    """Execute batch jobs sequentially in order, isolating failures per item."""
    results: dict[str, str] = {}

    for jid in job_ids:
        job = queue.get_job(jid)
        if not job:
            results[jid] = "not_found"
            continue

        queue.update_job_status(jid, "running")
        try:
            pipeline_fn(jid, job)
            queue.update_job_status(jid, "done")
            results[jid] = "done"
        except Exception as exc:
            logger.exception("Batch item %s failed: %s", jid, exc)
            queue.update_job_status(jid, "error", error_msg=str(exc))
            results[jid] = f"error: {exc}"

    return {
        "total": len(job_ids),
        "results": results,
        "completed": sum(1 for v in results.values() if v == "done"),
        "failed": sum(1 for v in results.values() if v != "done"),
    }
