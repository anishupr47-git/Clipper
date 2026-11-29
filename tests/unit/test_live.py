"""Unit tests for the live-stream rolling buffer and instant clipping engine.

Governed by V3_PLAN.md Phase 7, Task 7.3.
"""

import time
from pathlib import Path

from typer.testing import CliRunner

from autoclipper.cli import app
from autoclipper.live import LiveChunk, LiveStreamBuffer

runner = CliRunner()


def test_live_marker_interval():
    """Verify live marker computes correct lookback start and end timestamps."""
    buf = LiveStreamBuffer(stream_id="test_stream", max_buffer_minutes=30.0)

    # Force elapsed stream time
    buf._start_wall_time = time.time() - 120.0  # 120s elapsed

    marker = buf.mark_moment(label="Sick Headshot", lookback_s=45.0)
    assert marker.label == "Sick Headshot"
    assert marker.lookback_s == 45.0
    assert 118.0 <= marker.stream_time <= 122.0
    assert 73.0 <= marker.start_time <= 77.0
    assert marker.end_time == marker.stream_time


def test_live_buffer_retention_window(tmp_path: Path):
    """Verify older chunks beyond the rolling time window are automatically purged."""
    buf = LiveStreamBuffer(
        stream_id="stream_purge",
        buffer_dir=tmp_path,
        max_buffer_minutes=0.5,  # 30 seconds retention
        chunk_duration_s=10.0,
    )

    # Add 5 chunks spanning 50 seconds (ts: 0, 10, 20, 30, 40)
    for i in range(5):
        chunk_file = buf.buffer_dir / f"chunk_{i:04d}.mp4"
        chunk_file.write_bytes(b"CHUNK_DATA_" * 100)
        buf.add_chunk(chunk_file, index=i, stream_timestamp=float(i * 10.0))

    # At ts=40s with 30s window, chunks older than 10s (ts=0) should be purged
    remaining_indices = [c.index for c in buf.chunks]
    assert 0 not in remaining_indices
    assert 3 in remaining_indices
    assert 4 in remaining_indices
    assert not (buf.buffer_dir / "chunk_0000.mp4").exists()


def test_live_buffer_disk_ceiling(tmp_path: Path):
    """Verify disk capacity limit purges oldest chunks to prevent unbounded disk growth."""
    # 50 KB disk limit
    buf = LiveStreamBuffer(
        stream_id="stream_disk",
        buffer_dir=tmp_path,
        max_buffer_minutes=60.0,
        max_disk_mb=1,  # 1 MB
        chunk_duration_s=10.0,
    )

    # Create 6 chunks of 250 KB each (total 1.5 MB > 1 MB ceiling)
    for i in range(6):
        chunk_file = buf.buffer_dir / f"chunk_{i:04d}.mp4"
        chunk_file.write_bytes(b"X" * 250000)
        buf.add_chunk(chunk_file, index=i, stream_timestamp=float(i * 10.0))

    total_bytes = sum(c.size_bytes for c in buf.chunks)
    assert total_bytes <= 1 * 1024 * 1024
    assert len(buf.chunks) < 6


def test_get_overlapping_chunks(tmp_path: Path):
    """Verify overlapping chunk selection correctly retrieves segments intersecting query interval."""
    buf = LiveStreamBuffer(stream_id="stream_overlap", buffer_dir=tmp_path)

    for i in range(4):
        chunk_file = buf.buffer_dir / f"c_{i}.mp4"
        chunk_file.write_bytes(b"DATA")
        buf.chunks.append(
            LiveChunk(
                index=i,
                path=chunk_file,
                timestamp=float(i * 10.0),
                duration=10.0,
                size_bytes=4,
            )
        )

    # Query 15.0s to 35.0s -> chunks 1 (10-20), 2 (20-30), 3 (30-40)
    overlapping = buf.get_overlapping_chunks(15.0, 35.0)
    indices = [c.index for c in overlapping]
    assert indices == [1, 2, 3]


def test_live_cli_help():
    """Verify autoclipper live help displays flags and experimental status."""
    import re

    res = runner.invoke(app, ["live", "--help"], env={"COLUMNS": "200", "NO_COLOR": "1", "TERM": "dumb"})
    assert res.exit_code == 0
    clean = re.sub(r"\x1b\[[0-9;]*m", "", res.stdout)
    assert "[EXPERIMENTAL]" in clean
    assert "--buffer-minutes" in clean or "-b" in clean
    assert "--max-disk-mb" in clean
    assert "--aspect" in clean or "-a" in clean
