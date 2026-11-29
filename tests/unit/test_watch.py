"""Unit tests for the watch-folder and channel polling automation engine.

Governed by V3_PLAN.md Phase 7, Task 7.1.
"""

import time
from pathlib import Path

from typer.testing import CliRunner

from autoclipper.cli import app
from autoclipper.job_queue import JobQueue
from autoclipper.watch import (
    FolderWatcher,
    WatchDeduplicator,
    compute_file_chunk_hash,
)

runner = CliRunner()


def test_compute_file_chunk_hash(tmp_path: Path):
    """Verify deterministic fast chunk hashing for media files."""
    dummy_video = tmp_path / "sample_stream.mp4"
    dummy_video.write_bytes(b"A" * 100000 + b"B" * 100000)

    hash1 = compute_file_chunk_hash(dummy_video)
    hash2 = compute_file_chunk_hash(dummy_video)
    assert hash1 == hash2
    assert len(hash1) == 64

    # Different content produces different hash
    dummy_video2 = tmp_path / "sample_stream2.mp4"
    dummy_video2.write_bytes(b"C" * 200000)
    hash3 = compute_file_chunk_hash(dummy_video2)
    assert hash1 != hash3


def test_watch_deduplicator(tmp_path: Path):
    """Verify SQLite-backed deduplication records status transitions."""
    db_path = tmp_path / "test_jobs.db"
    dedup = WatchDeduplicator(db_path=db_path)

    test_hash = "abc123def456"
    assert dedup.is_processed(test_hash) is False

    # Enqueue item
    dedup.record_enqueued(
        item_hash=test_hash,
        source="C:/videos/stream.mp4",
        source_type="file",
        preset_name="gaming_streamer",
        job_id="job_001",
    )
    assert dedup.is_processed(test_hash) is True

    # Complete item
    dedup.record_completed(test_hash)
    assert dedup.is_processed(test_hash) is True

    counts = dedup.count_by_status()
    assert counts["completed"] == 1
    assert counts["enqueued"] == 0


def test_folder_watcher_file_readiness(tmp_path: Path):
    """Verify is_file_ready rejects incomplete/ignored files and accepts ready media."""
    watcher = FolderWatcher(watch_folder=tmp_path, min_file_age_s=0.2)

    # 1. Non-video file
    txt_file = tmp_path / "notes.txt"
    txt_file.write_text("not a video", encoding="utf-8")
    assert watcher.is_file_ready(txt_file) is False

    # 2. Zero-byte video
    empty_vid = tmp_path / "empty.mp4"
    empty_vid.write_bytes(b"")
    assert watcher.is_file_ready(empty_vid) is False

    # 3. Ready video (older than min_file_age_s)
    good_vid = tmp_path / "good.mp4"
    good_vid.write_bytes(b"RIFF" + b"\x00" * 2048)
    # Wait to surpass age threshold
    time.sleep(0.3)
    assert watcher.is_file_ready(good_vid) is True


def test_folder_watcher_scan_and_deduplicate(tmp_path: Path):
    """Verify scanning enqueues new files once and ignores already processed files."""
    watch_dir = tmp_path / "inbox"
    watch_dir.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "queue.db"

    queue = JobQueue(db_path=db_path)
    dedup = WatchDeduplicator(db_path=db_path)

    watcher = FolderWatcher(
        watch_folder=watch_dir,
        min_file_age_s=0.1,
        queue=queue,
        deduplicator=dedup,
        preset_name="podcast",
    )

    # Add 2 ready video files
    v1 = watch_dir / "stream1.mp4"
    v2 = watch_dir / "stream2.mkv"
    v1.write_bytes(b"V1_DATA_" * 500)
    v2.write_bytes(b"V2_DATA_" * 500)
    time.sleep(0.2)

    # First cycle should discover and enqueue both
    res1 = watcher.process_cycle()
    assert res1["enqueued"] == 2

    # Verify both jobs are in SQLite queue
    jobs = queue.list_jobs()
    assert len(jobs) == 2
    sources = [j["source"] for j in jobs]
    assert str(v1) in sources
    assert str(v2) in sources

    # Second cycle with same files should enqueue 0 (deduplicated)
    res2 = watcher.process_cycle()
    assert res2["enqueued"] == 0


def test_folder_watcher_pause_resume(tmp_path: Path):
    """Verify pause switch halts scanning without losing configuration."""
    watch_dir = tmp_path / "inbox_pause"
    watch_dir.mkdir(parents=True, exist_ok=True)

    db_path = tmp_path / "pause.db"
    queue = JobQueue(db_path=db_path)
    dedup = WatchDeduplicator(db_path=db_path)
    watcher = FolderWatcher(
        watch_folder=watch_dir,
        min_file_age_s=0.1,
        queue=queue,
        deduplicator=dedup,
    )

    v1 = watch_dir / "video.mp4"
    v1.write_bytes(b"TEST_VIDEO_BYTES" * 300)
    time.sleep(0.2)

    # Pause watcher
    watcher.pause()
    assert watcher.is_paused is True
    res_paused = watcher.process_cycle()
    assert res_paused.get("enqueued") == 0
    assert res_paused.get("skipped_paused") == 1

    # Resume watcher
    watcher.resume()
    assert watcher.is_paused is False
    res_resumed = watcher.process_cycle()
    assert res_resumed.get("enqueued") == 1


def test_watch_cli_help():
    """Verify CLI help for autoclipper watch lists options."""
    import re

    res = runner.invoke(app, ["watch", "--help"], env={"COLUMNS": "200", "NO_COLOR": "1", "TERM": "dumb"})
    assert res.exit_code == 0
    clean = re.sub(r"\x1b\[[0-9;]*m", "", res.stdout)
    assert "--channel" in clean or "-u" in clean
    assert "--preset" in clean or "-p" in clean
    assert "--interval" in clean or "-i" in clean
    assert "--concurrency" in clean
    assert "--once" in clean
