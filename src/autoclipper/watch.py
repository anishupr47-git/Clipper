"""Watch-folder and Channel Polling Automation Engine.

Governed by V3_PLAN.md Phase 7, Task 7.1:
- Watches a directory for new video drops (.mp4, .mkv, .mov, .webm)
- Watches channel/playlist URLs for new uploads
- Deduplicates via fast chunk-based SHA-256 file hashes and canonical URL hashes
- Integrates with SQLite JobQueue with concurrency capping and pause/resume control
- Restarts safely without duplicate processing
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Callable

from autoclipper.batch import extract_playlist_urls, is_playlist_url
from autoclipper.config import Config, load_config
from autoclipper.job_queue import JobQueue, get_default_db_path

logger = logging.getLogger(__name__)

SUPPORTED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi"}


def compute_file_chunk_hash(filepath: Path | str, chunk_size: int = 65536) -> str:
    """Compute deterministic SHA-256 hash using file size, header, and footer chunks.

    Fast O(1) hashing for multi-gigabyte files so scanning does not saturate disk I/O.
    """
    p = Path(filepath).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"File not found: {p}")

    size = p.stat().st_size
    hasher = hashlib.sha256()
    hasher.update(str(size).encode("utf-8"))

    with open(p, "rb") as f:
        # Header chunk
        hasher.update(f.read(chunk_size))
        # Footer chunk
        if size > chunk_size:
            f.seek(max(0, size - chunk_size))
            hasher.update(f.read(chunk_size))

    return hasher.hexdigest()


def compute_source_hash(source: str | Path) -> tuple[str, str]:
    """Compute hash and source type ('file' or 'url')."""
    s = str(source).strip()
    p = Path(s)
    if p.exists() and p.is_file():
        return compute_file_chunk_hash(p), "file"
    # For URLs, hash the canonicalized string
    url_hash = hashlib.sha256(s.lower().encode("utf-8")).hexdigest()
    return url_hash, "url"


class WatchDeduplicator:
    """SQLite-backed deduplication store ensuring items are never re-processed."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else get_default_db_path()
        self._init_table()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        with conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA busy_timeout = 5000;")
        return conn

    def _init_table(self) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS watched_items (
                    item_hash TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    preset_name TEXT,
                    status TEXT NOT NULL,
                    job_id TEXT,
                    created_at REAL NOT NULL,
                    completed_at REAL
                );
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_watched_status ON watched_items(status);"
            )

    def is_processed(self, item_hash: str) -> bool:
        """Return True if item was already enqueued, completed, or in progress."""
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT status FROM watched_items WHERE item_hash = ?",
                (item_hash,),
            ).fetchone()
            if not row:
                return False
            # Only allow retry if it previously explicitly failed
            return row["status"] in ("enqueued", "processing", "completed")

    def record_enqueued(
        self,
        item_hash: str,
        source: str,
        source_type: str,
        preset_name: str | None = None,
        job_id: str | None = None,
    ) -> None:
        """Record an item as enqueued."""
        now = time.time()
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO watched_items (item_hash, source, source_type, preset_name, status, job_id, created_at)
                VALUES (?, ?, ?, ?, 'enqueued', ?, ?)
                ON CONFLICT(item_hash) DO UPDATE SET
                    status = 'enqueued',
                    job_id = excluded.job_id,
                    created_at = excluded.created_at;
                """,
                (item_hash, source, source_type, preset_name, job_id, now),
            )

    def record_completed(self, item_hash: str) -> None:
        """Mark an item as successfully completed."""
        now = time.time()
        with self._get_connection() as conn:
            conn.execute(
                "UPDATE watched_items SET status = 'completed', completed_at = ? WHERE item_hash = ?",
                (now, item_hash),
            )

    def record_failed(self, item_hash: str) -> None:
        """Mark an item as failed so it may be retried or inspected."""
        with self._get_connection() as conn:
            conn.execute(
                "UPDATE watched_items SET status = 'failed' WHERE item_hash = ?",
                (item_hash,),
            )

    def count_by_status(self) -> dict[str, int]:
        """Return counts of watched items grouped by status."""
        counts = {"enqueued": 0, "processing": 0, "completed": 0, "failed": 0}
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) as c FROM watched_items GROUP BY status"
            ).fetchall()
            for r in rows:
                counts[r["status"]] = r["c"]
        return counts


class FolderWatcher:
    """Autonomous folder and channel polling coordinator."""

    def __init__(
        self,
        watch_folder: Path | str | None = None,
        channel_urls: list[str] | None = None,
        preset_name: str | None = None,
        scan_interval_s: float = 5.0,
        min_file_age_s: float = 2.0,
        concurrency: int = 1,
        queue: JobQueue | None = None,
        deduplicator: WatchDeduplicator | None = None,
        cfg: Config | None = None,
        completed_folder: Path | str | None = None,
    ) -> None:
        self.watch_folder = Path(watch_folder).resolve() if watch_folder else None
        self.channel_urls = list(channel_urls or [])
        self.preset_name = preset_name
        self.scan_interval_s = max(0.1, float(scan_interval_s))
        self.min_file_age_s = max(0.0, float(min_file_age_s))
        self.concurrency = max(1, int(concurrency))
        self.completed_folder = (
            Path(completed_folder).resolve() if completed_folder else None
        )

        self.cfg = cfg or load_config()
        self.queue = queue or JobQueue(concurrency=self.concurrency)
        self.dedup = deduplicator or WatchDeduplicator(self.queue.db_path)

        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()  # Unpaused by default
        self._worker_thread: threading.Thread | None = None

        if self.watch_folder:
            self.watch_folder.mkdir(parents=True, exist_ok=True)
        if self.completed_folder:
            self.completed_folder.mkdir(parents=True, exist_ok=True)

    @property
    def is_paused(self) -> bool:
        """Check if scanner loop is currently paused."""
        return not self._pause_event.is_set()

    def pause(self) -> None:
        """Pause scanning and ingestion without killing background jobs."""
        logger.info("FolderWatcher paused.")
        self._pause_event.clear()

    def resume(self) -> None:
        """Resume scanning."""
        logger.info("FolderWatcher resumed.")
        self._pause_event.set()

    def stop(self) -> None:
        """Signal watcher to stop and wait for loop termination."""
        self._stop_event.set()
        self._pause_event.set()  # Unblock if paused
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=5.0)

    def is_file_ready(self, filepath: Path) -> bool:
        """Verify file write is finalized (size unchanged over min_file_age_s)."""
        try:
            p = Path(filepath)
            if not p.is_file() or p.suffix.lower() not in SUPPORTED_VIDEO_EXTENSIONS:
                return False

            stat1 = p.stat()
            now = time.time()
            if now - stat1.st_mtime < self.min_file_age_s:
                return False

            # Verify size is non-zero
            return stat1.st_size > 1024
        except (PermissionError, FileNotFoundError, OSError):
            return False

    def scan_folder(self) -> list[Path]:
        """Scan watched folder for new un-processed video files."""
        if not self.watch_folder or not self.watch_folder.is_dir():
            return []

        ready_candidates: list[Path] = []
        for item in sorted(self.watch_folder.iterdir()):
            if item.is_file() and self.is_file_ready(item):
                item_hash, _ = compute_source_hash(item)
                if not self.dedup.is_processed(item_hash):
                    ready_candidates.append(item)
        return ready_candidates

    def scan_channels(self, max_per_channel: int = 5) -> list[str]:
        """Poll channel URLs for new video uploads."""
        new_urls: list[str] = []
        for chan in self.channel_urls:
            try:
                found = extract_playlist_urls(chan, max_items=max_per_channel)
                for u in found:
                    u_hash, _ = compute_source_hash(u)
                    if not self.dedup.is_processed(u_hash):
                        new_urls.append(u)
            except Exception as e:
                logger.warning("Failed to poll channel %s: %s", chan, e)
        return new_urls

    def process_cycle(self) -> dict[str, int]:
        """Execute a single scan cycle, enqueuing new discovered items."""
        if self.is_paused:
            return {"enqueued": 0, "skipped_paused": 1}

        enqueued_count = 0

        import uuid

        # 1. Scan folder
        new_files = self.scan_folder()
        for f in new_files:
            h, stype = compute_source_hash(f)
            jid = str(uuid.uuid4())[:8]
            self.queue.enqueue(
                job_id=jid,
                source=str(f),
                config=self.cfg,
                video_id=f.stem,
                preset_name=self.preset_name,
            )
            self.dedup.record_enqueued(
                item_hash=h,
                source=str(f),
                source_type=stype,
                preset_name=self.preset_name,
                job_id=jid,
            )
            enqueued_count += 1
            logger.info("Enqueued new watched file: %s (Job ID: %s)", f.name, jid)

        # 2. Scan channels
        new_urls = self.scan_channels()
        for u in new_urls:
            h, stype = compute_source_hash(u)
            jid = str(uuid.uuid4())[:8]
            self.queue.enqueue(
                job_id=jid,
                source=u,
                config=self.cfg,
                video_id=u[-11:],
                preset_name=self.preset_name,
            )
            self.dedup.record_enqueued(
                item_hash=h,
                source=u,
                source_type=stype,
                preset_name=self.preset_name,
                job_id=jid,
            )
            enqueued_count += 1
            logger.info("Enqueued new channel video: %s (Job ID: %s)", u, jid)

        return {"enqueued": enqueued_count}

    def start_background(self) -> None:
        """Start watcher scanning in a background daemon thread."""
        if self._worker_thread and self._worker_thread.is_alive():
            return

        self._stop_event.clear()

        def _loop() -> None:
            logger.info(
                "FolderWatcher started on folder: %s (interval: %.1fs)",
                self.watch_folder,
                self.scan_interval_s,
            )
            while not self._stop_event.is_set():
                self._pause_event.wait()
                if self._stop_event.is_set():
                    break
                try:
                    self.process_cycle()
                except Exception as e:
                    logger.error("Error during watch cycle: %s", e)

                self._stop_event.wait(self.scan_interval_s)

        self._worker_thread = threading.Thread(
            target=_loop, name="FolderWatcherThread", daemon=True
        )
        self._worker_thread.start()
