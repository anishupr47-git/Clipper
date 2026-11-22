"""Live-stream recording and rolling buffer clipping engine (Experimental).

Governed by V3_PLAN.md Phase 7, Task 7.3:
- Records live broadcasts (YouTube Live, Twitch, Kick) to a rolling ring buffer
- Enforces strict disk space ceiling and rolling time window (no unbounded growth)
- Supports on-the-fly moment markers (hotkey / API) to clip recent gameplay/reactions
- Exports finalized vertical clips directly from rolling buffer
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from typing import Any, Callable

from autoclipper.config import Config, load_config
from autoclipper.render import render_clip

logger = logging.getLogger(__name__)


@dataclass
class LiveChunk:
    """Metadata for an individual segment in the rolling buffer."""

    index: int
    path: Path
    timestamp: float
    duration: float = 10.0
    size_bytes: int = 0


@dataclass
class LiveMarker:
    """A moment marker placed by the user or an auto-suggestion trigger."""

    marker_id: str
    stream_time: float
    lookback_s: float = 45.0
    label: str = "Live Highlight"
    created_at: float = field(default_factory=time.time)

    @property
    def start_time(self) -> float:
        return max(0.0, self.stream_time - self.lookback_s)

    @property
    def end_time(self) -> float:
        return self.stream_time


class LiveStreamBuffer:
    """Rolling ring buffer managing segmented chunks and bounded disk storage."""

    def __init__(
        self,
        stream_id: str,
        buffer_dir: Path | str | None = None,
        max_buffer_minutes: float = 30.0,
        max_disk_mb: int = 4000,
        chunk_duration_s: float = 10.0,
    ) -> None:
        self.stream_id = stream_id
        base_dir = Path(buffer_dir) if buffer_dir else Path("work") / "live"
        self.buffer_dir = (base_dir / stream_id).resolve()
        self.buffer_dir.mkdir(parents=True, exist_ok=True)

        self.max_buffer_minutes = max(1.0, float(max_buffer_minutes))
        self.max_disk_mb = max(100, int(max_disk_mb))
        self.chunk_duration_s = max(2.0, float(chunk_duration_s))

        self.chunks: list[LiveChunk] = []
        self.markers: list[LiveMarker] = []
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._ffmpeg_process: subprocess.Popen[str] | None = None
        self._monitor_thread: threading.Thread | None = None
        self._start_wall_time = time.time()

    @property
    def elapsed_stream_seconds(self) -> float:
        """Estimated elapsed live stream duration."""
        return max(0.0, time.time() - self._start_wall_time)

    def add_chunk(self, chunk_path: Path, index: int, stream_timestamp: float) -> None:
        """Register a newly completed chunk and enforce disk / time ceilings."""
        p = Path(chunk_path).resolve()
        size = p.stat().st_size if p.exists() else 0
        chunk = LiveChunk(
            index=index,
            path=p,
            timestamp=stream_timestamp,
            duration=self.chunk_duration_s,
            size_bytes=size,
        )

        with self._lock:
            self.chunks.append(chunk)
            self._purge_stale_chunks()

    def _purge_stale_chunks(self) -> int:
        """Purge chunks outside the rolling window or exceeding disk capacity."""
        if not self.chunks:
            return 0

        purged_count = 0
        now_ts = self.chunks[-1].timestamp
        retention_window = self.max_buffer_minutes * 60.0

        # 1. Purge by time window
        remaining: list[LiveChunk] = []
        for c in self.chunks:
            if now_ts - c.timestamp > retention_window:
                try:
                    if c.path.exists():
                        c.path.unlink()
                    purged_count += 1
                except OSError as e:
                    logger.warning("Failed to remove stale chunk %s: %s", c.path, e)
            else:
                remaining.append(c)
        self.chunks = remaining

        # 2. Purge by disk capacity
        total_bytes = sum(c.size_bytes for c in self.chunks)
        max_bytes = self.max_disk_mb * 1024 * 1024

        while total_bytes > max_bytes and len(self.chunks) > 3:
            oldest = self.chunks.pop(0)
            try:
                if oldest.path.exists():
                    oldest.path.unlink()
                total_bytes -= oldest.size_bytes
                purged_count += 1
            except OSError:
                pass

        return purged_count

    def mark_moment(
        self,
        label: str = "Live Highlight",
        lookback_s: float = 45.0,
    ) -> LiveMarker:
        """Drop an instantaneous highlight marker covering the preceding N seconds."""
        current_time = self.elapsed_stream_seconds
        marker_id = f"mark_{int(time.time() * 1000) % 1000000}"
        marker = LiveMarker(
            marker_id=marker_id,
            stream_time=current_time,
            lookback_s=lookback_s,
            label=label,
        )
        with self._lock:
            self.markers.append(marker)
        logger.info(
            "Live marker created [%s]: %.1fs to %.1fs (%s)",
            marker_id,
            marker.start_time,
            marker.end_time,
            label,
        )
        return marker

    def get_overlapping_chunks(self, start_s: float, end_s: float) -> list[LiveChunk]:
        """Return all contiguous chunks that intersect the requested interval."""
        with self._lock:
            overlapping: list[LiveChunk] = []
            for c in self.chunks:
                chunk_start = c.timestamp
                chunk_end = c.timestamp + c.duration
                if chunk_end > start_s and chunk_start < end_s:
                    if c.path.exists():
                        overlapping.append(c)
            return overlapping

    def export_clip(
        self,
        marker: LiveMarker,
        out_path: Path | str,
        cfg: Config | None = None,
        aspect_ratio: str = "9:16",
    ) -> Path:
        """Stitch overlapping chunks and render finalized vertical clip."""
        out_p = Path(out_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        config = cfg or load_config()

        chunks = self.get_overlapping_chunks(marker.start_time, marker.end_time)
        if not chunks:
            raise RuntimeError(
                f"No available buffer chunks found for interval {marker.start_time:.1f}s - {marker.end_time:.1f}s"
            )

        # Build concat demuxer list
        concat_list_file = self.buffer_dir / f"concat_{marker.marker_id}.txt"
        lines = [f"file '{c.path.as_posix()}'" for c in chunks]
        concat_list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        # First chunk offset
        first_chunk_ts = chunks[0].timestamp
        relative_start = max(0.0, marker.start_time - first_chunk_ts)
        clip_duration = min(marker.lookback_s, marker.end_time - marker.start_time)

        stitched_cut = self.buffer_dir / f"raw_cut_{marker.marker_id}.mp4"

        # Surgical cut from concat demuxer
        ffmpeg_cmd = [
            "ffmpeg",
            "-y",
            "-nostdin",
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_list_file),
            "-ss", f"{relative_start:.3f}",
            "-t", f"{clip_duration:.3f}",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-c:a", "aac",
            "-ar", "48000",
            str(stitched_cut),
        ]

        res = subprocess.run(ffmpeg_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"FFmpeg concat/cut failed: {res.stderr[-400:]}")

        # Render with target aspect ratio and audio normalization
        rendered = render_clip(
            cut_path=stitched_cut,
            ass_path=None,
            out_path=out_p,
            cfg=config,
            clip_duration=clip_duration,
            aspect_ratio=aspect_ratio,
        )

        return rendered

    def cleanup(self) -> None:
        """Stop processes and delete the buffer directory."""
        self._stop_event.set()
        if self._ffmpeg_process and self._ffmpeg_process.poll() is None:
            try:
                self._ffmpeg_process.terminate()
            except Exception:
                pass
        try:
            if self.buffer_dir.exists():
                shutil.rmtree(self.buffer_dir)
        except Exception as e:
            logger.warning("Error cleaning live buffer dir: %s", e)
