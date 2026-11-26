"""Unit tests for autoclipper.housekeeping module.

Catalogued in TESTS.md §2.5 (21 cases, 46-66).
"""

import time
from pathlib import Path
from unittest.mock import patch

import pytest

from autoclipper.housekeeping import (
    cleanup_after_render,
    cleanup_posted,
    ensure_free,
    evict_oldest_work,
    mark_posted,
    run_isolated,
    safe_rm,
    sweep,
    vram_used_mb,
    wait_vram_below,
)


# Top-level helper function for multiprocessing pickling test
def _sample_worker(val: int) -> int:
    return val * 2


def test_safe_rm_inside_root(tmp_path: Path):
    root = tmp_path / "work"
    root.mkdir()
    target_file = root / "temp.txt"
    target_file.write_bytes(b"12345")

    freed = safe_rm(target_file, roots=[root])
    assert freed == 5
    assert not target_file.exists()


def test_safe_rm_traversal_blocked(tmp_path: Path):
    root = tmp_path / "work"
    root.mkdir()
    outside_file = tmp_path / "other.txt"
    outside_file.write_bytes(b"outside")

    with pytest.raises(ValueError):
        safe_rm(outside_file, roots=[root])


def test_safe_rm_refuses_root(tmp_path: Path):
    root = tmp_path / "work"
    root.mkdir()
    with pytest.raises(ValueError):
        safe_rm(root, roots=[root])


def test_safe_rm_dry_run(tmp_path: Path):
    root = tmp_path / "work"
    root.mkdir()
    target = root / "file.txt"
    target.write_bytes(b"hello")

    freed = safe_rm(target, roots=[root], dry_run=True)
    assert freed == 5
    assert target.exists()  # still on disk


def test_cleanup_after_render_keep_true(tmp_path: Path):
    work_dir = tmp_path / "work" / "vid1"
    work_dir.mkdir(parents=True)
    source = work_dir / "source.mkv"
    source.write_bytes(b"source data")
    cut = work_dir / "cut_0.mp4"
    cut.write_bytes(b"cut data")
    raw = work_dir / "frame.raw"
    raw.write_bytes(b"raw data")
    json_cache = work_dir / "words.json"
    json_cache.write_bytes(b"{}")

    freed = cleanup_after_render(work_dir, roots=[tmp_path], keep_source=True)
    assert freed == len(b"cut data") + len(b"raw data")
    assert source.exists()
    assert json_cache.exists()
    assert not cut.exists()
    assert not raw.exists()


def test_cleanup_after_render_keep_false(tmp_path: Path):
    work_dir = tmp_path / "work" / "vid2"
    work_dir.mkdir(parents=True)
    source = work_dir / "source.mp4"
    source.write_bytes(b"source data")
    cut = work_dir / "cut_0.mp4"
    cut.write_bytes(b"cut data")

    freed = cleanup_after_render(work_dir, roots=[tmp_path], keep_source=False)
    assert freed == len(b"source data") + len(b"cut data")
    assert not source.exists()
    assert not cut.exists()


def test_cleanup_after_render_keeps_clips(tmp_path: Path):
    work_dir = tmp_path / "work" / "vid3"
    work_dir.mkdir(parents=True)
    clip = work_dir / "clip_0.mp4"
    clip.write_bytes(b"clip data")
    cut = work_dir / "cut_0.mp4"
    cut.write_bytes(b"cut data")

    cleanup_after_render(work_dir, roots=[tmp_path], keep_source=True)
    assert clip.exists()  # Kept for Stage 8 cache validity
    assert not cut.exists()


def test_cleanup_posted_ignores_unposted(tmp_path: Path):
    out_dir = tmp_path / "output"
    vid_dir = out_dir / "vid1"
    vid_dir.mkdir(parents=True)
    clip = vid_dir / "clip_0.mp4"
    clip.write_bytes(b"data")

    freed = cleanup_posted(out_dir, roots=[tmp_path], grace_hours=48.0)
    assert freed == 0
    assert clip.exists()


def test_cleanup_posted_handles_corrupted(tmp_path: Path):
    out_dir = tmp_path / "output"
    vid_dir = out_dir / "vid2"
    vid_dir.mkdir(parents=True)
    (vid_dir / "posted.json").write_text("invalid json{{{", encoding="utf-8")
    clip = vid_dir / "clip_0.mp4"
    clip.write_bytes(b"data")

    freed = cleanup_posted(out_dir, roots=[tmp_path], grace_hours=48.0)
    assert freed == 0
    assert clip.exists()


def test_cleanup_posted_grace_active(tmp_path: Path):
    out_dir = tmp_path / "output"
    vid_dir = out_dir / "vid3"
    vid_dir.mkdir(parents=True)
    posted_json = vid_dir / "posted.json"
    # Posted 24 hours ago (grace is 48h)
    posted_json.write_text(f'{{"posted_at": {time.time() - 24 * 3600}}}', encoding="utf-8")
    clip = vid_dir / "clip_0.mp4"
    clip.write_bytes(b"data")

    freed = cleanup_posted(out_dir, roots=[tmp_path], grace_hours=48.0)
    assert freed == 0
    assert clip.exists()


def test_cleanup_posted_expired(tmp_path: Path):
    out_dir = tmp_path / "output"
    vid_dir = out_dir / "vid4"
    vid_dir.mkdir(parents=True)
    posted_json = vid_dir / "posted.json"
    # Posted 72 hours ago (> 48h grace)
    posted_json.write_text(f'{{"posted_at": {time.time() - 72 * 3600}}}', encoding="utf-8")
    clip = vid_dir / "clip_0.mp4"
    clip.write_bytes(b"data")
    report = vid_dir / "report.md"
    report.write_text("# Report", encoding="utf-8")

    freed = cleanup_posted(out_dir, roots=[tmp_path], grace_hours=48.0)
    assert freed == 4
    assert not clip.exists()
    assert report.exists()  # Retains metadata & report


def test_evict_oldest_work_order(tmp_path: Path):
    work_root = tmp_path / "work"
    work_root.mkdir()
    folder_a = work_root / "vid_old"
    folder_a.mkdir()
    (folder_a / "test.txt").write_bytes(b"old")

    folder_b = work_root / "vid_new"
    folder_b.mkdir()
    (folder_b / "test.txt").write_bytes(b"new")

    # Set mtime on folder_a to older
    old_time = time.time() - 1000
    import os
    os.utime(folder_a, (old_time, old_time))

    with patch("autoclipper.housekeeping.free_gb", side_effect=[10.0, 16.0]):
        freed = evict_oldest_work(work_root, roots=[tmp_path], min_free_gb=15.0)
        assert freed > 0
        assert not folder_a.exists()
        assert folder_b.exists()


def test_evict_oldest_work_threshold(tmp_path: Path):
    work_root = tmp_path / "work"
    work_root.mkdir()
    with patch("autoclipper.housekeeping.free_gb", return_value=20.0):
        freed = evict_oldest_work(work_root, roots=[tmp_path], min_free_gb=15.0)
        assert freed == 0


def test_run_isolated_top_level_worker():
    res = run_isolated(_sample_worker, 21)
    assert res == 42


def test_run_isolated_unpicklable():
    with pytest.raises(Exception):
        run_isolated(lambda x: x + 1, 5)


def test_vram_used_mb_missing_smi():
    with patch("autoclipper.security.proc.run", side_effect=FileNotFoundError):
        assert vram_used_mb() is None


def test_wait_vram_below_timeout():
    with patch("autoclipper.housekeeping.vram_used_mb", return_value=4000):
        ok = wait_vram_below(limit_mb=1500, timeout_s=0.2, poll_s=0.05)
        assert ok is False


def test_ensure_free_sufficient(tmp_path: Path):
    with patch("autoclipper.housekeeping.free_gb", return_value=20.0):
        ensure_free(tmp_path, need_gb=5.0)  # does not raise


def test_ensure_free_insufficient(tmp_path: Path):
    with patch("autoclipper.housekeeping.free_gb", return_value=10.0):
        with pytest.raises(RuntimeError):
            ensure_free(tmp_path, need_gb=50.0)


def test_mark_posted_writes_json(tmp_path: Path):
    out_dir = tmp_path / "output"
    mark_posted(out_dir, "test_vid")
    posted_json = out_dir / "test_vid" / "posted.json"
    assert posted_json.is_file()


def test_sweep_integration(tmp_path: Path):
    work_root = tmp_path / "work"
    work_root.mkdir()
    out_dir = tmp_path / "output"
    out_dir.mkdir()

    with patch("autoclipper.housekeeping.cleanup_posted", return_value=100) as mock_cp, \
         patch("autoclipper.housekeeping.evict_oldest_work", return_value=200) as mock_ew:
        freed = sweep(work_root, out_dir, min_free_gb=15.0, grace_hours=48.0)
        assert freed == 300
        mock_cp.assert_called_once()
        mock_ew.assert_called_once()
