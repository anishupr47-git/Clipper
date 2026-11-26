"""High-signal behavioral, edge-case, and negative tests for Phase 6 >= 82% coverage."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from autoclipper.config import Config
from autoclipper.ingest import Ingested
from autoclipper.models import Word
from autoclipper.pipeline import PipelineOptions, resolve_transcript_words, run_pipeline
from autoclipper.startup_check import StartupCheckError, run_startup_checks, verify_bundled_binaries
from autoclipper.subtitles import fetch_subtitles_from_info, parse_json3_timedtext, parse_vtt_timestamps
from autoclipper.watch import FolderWatcher

# ---------------------------------------------------------------------------
# startup_check.py
# ---------------------------------------------------------------------------


def test_verify_bundled_binaries_manifest_and_fail_closed(tmp_path: Path) -> None:
    """Bundled binaries require a matching SHA-256 manifest and fail closed on tampering or escape."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "tool.exe"
    exe.write_bytes(b"binary-payload")
    sha = hashlib.sha256(b"binary-payload").hexdigest()

    missing_manifest = tmp_path / "data" / "binary_hashes.json"
    with pytest.raises(StartupCheckError, match="manifest"):
        verify_bundled_binaries(repo_root=tmp_path, manifest_path=missing_manifest)

    missing_manifest.parent.mkdir(parents=True, exist_ok=True)
    missing_manifest.write_text(json.dumps({"bin/tool.exe": sha}), encoding="utf-8")
    verify_bundled_binaries(repo_root=tmp_path, manifest_path=missing_manifest)

    # Tampered binary fails closed
    exe.write_bytes(b"tampered")
    with pytest.raises(StartupCheckError, match="SHA-256 mismatch"):
        verify_bundled_binaries(repo_root=tmp_path, manifest_path=missing_manifest)

    # Path escape fails closed
    missing_manifest.write_text(json.dumps({"../outside.exe": sha}), encoding="utf-8")
    with pytest.raises(StartupCheckError, match="escapes repository root"):
        verify_bundled_binaries(repo_root=tmp_path, manifest_path=missing_manifest)

    # Missing binary fails closed
    missing_manifest.write_text(json.dumps({"bin/missing.exe": sha}), encoding="utf-8")
    with pytest.raises(StartupCheckError, match="missing"):
        verify_bundled_binaries(repo_root=tmp_path, manifest_path=missing_manifest)


def test_run_startup_checks_enforces_invariants(tmp_path: Path) -> None:
    """run_startup_checks rejects non-loopback hosts, debug=True, and legacy credentials.json."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db_file = data_dir / "test.db"
    manifest = data_dir / "binary_hashes.json"
    manifest.write_text("{}", encoding="utf-8")

    with pytest.raises(StartupCheckError, match="non-loopback"):
        run_startup_checks(host="0.0.0.0", data_dir=data_dir, db_path=db_file, manifest_path=manifest)

    with pytest.raises(StartupCheckError, match="debug=True"):
        run_startup_checks(debug=True, data_dir=data_dir, db_path=db_file, manifest_path=manifest)

    legacy = data_dir / "credentials.json"
    legacy.write_text("{}", encoding="utf-8")
    with pytest.raises(StartupCheckError, match="credentials.json"):
        run_startup_checks(data_dir=data_dir, db_path=db_file, manifest_path=manifest)
    legacy.unlink()

    checks = run_startup_checks(data_dir=data_dir, db_path=db_file, manifest_path=manifest)
    assert "audit_chain_intact" in checks
    assert "bundled_binaries_ok" in checks


# ---------------------------------------------------------------------------
# subtitles.py
# ---------------------------------------------------------------------------


def test_parse_json3_timedtext_and_vtt() -> None:
    """json3 and WebVTT parsers extract clean Word tokens with bounded timestamps."""
    json3 = {
        "events": [
            {"tStartMs": None},
            {"tStartMs": 1000, "dDurationMs": 2000, "segs": []},
            {
                "tStartMs": 2000,
                "dDurationMs": 1500,
                "segs": [
                    {"utf8": "\u200bHello\n", "tOffsetMs": 0},
                    {"utf8": "   ", "tOffsetMs": 300},
                    {"utf8": "world", "tOffsetMs": 500},
                ],
            },
        ]
    }
    words = parse_json3_timedtext(json3)
    assert [w.w for w in words] == ["Hello", "world"]
    assert words[0].s == 2.0
    assert words[1].s == 2.5

    vtt = (
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:03.000\n"
        "<c>First</c> [applause] line\n\n"
        "00:00:04.000 --> 00:00:05.000\n"
        "NOTE comment\n"
        "Second\n"
    )
    vtt_words = parse_vtt_timestamps(vtt)
    assert [w.w for w in vtt_words] == ["First", "line", "Second"]
    assert vtt_words[0].s == 1.0
    assert vtt_words[1].e == 3.0


def test_fetch_subtitles_from_info_json3_and_vtt_fallback() -> None:
    """fetch_subtitles_from_info prefers json3 and falls back to vtt on failure."""
    assert fetch_subtitles_from_info({}) is None

    info_json3 = {
        "subtitles": {
            "en": [
                {"ext": "json3", "url": "https://www.youtube.com/api/timedtext?fmt=json3"},
            ]
        }
    }
    payload = json.dumps({"events": [{"tStartMs": 500, "dDurationMs": 1000, "segs": [{"utf8": "Hi"}]}]}).encode()
    with patch("autoclipper.subtitles.http_client.request", return_value=(200, {}, payload)):
        res = fetch_subtitles_from_info(info_json3)
        assert res is not None and len(res) == 1 and res[0].w == "Hi"

    info_vtt = {
        "automatic_captions": {
            "en-US": [
                {"ext": "json3", "url": "https://www.youtube.com/api/timedtext?fmt=json3"},
                {"ext": "vtt", "url": "https://www.youtube.com/api/timedtext?fmt=vtt"},
            ]
        }
    }
    vtt_bytes = b"WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nFallback words\n"
    with patch(
        "autoclipper.subtitles.http_client.request",
        side_effect=[(500, {}, b""), (200, {}, vtt_bytes)],
    ):
        res_vtt = fetch_subtitles_from_info(info_vtt)
        assert res_vtt is not None and [w.w for w in res_vtt] == ["Fallback", "words"]


# ---------------------------------------------------------------------------
# watch.py & pipeline.py
# ---------------------------------------------------------------------------


def test_folder_watcher_pause_ready_and_dedup(tmp_path: Path) -> None:
    """FolderWatcher checks file readiness, pauses cleanly, and deduplicates processed files."""
    watch_dir = tmp_path / "watch"
    watch_dir.mkdir()
    txt_file = watch_dir / "notes.txt"
    txt_file.write_bytes(b"x" * 2048)
    vid_file = watch_dir / "clip.mp4"
    vid_file.write_bytes(b"v" * 4096)
    small_vid = watch_dir / "tiny.mp4"
    small_vid.write_bytes(b"v" * 100)

    from autoclipper.job_queue import JobQueue

    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "out")
    watcher = FolderWatcher(
        watch_folder=watch_dir,
        min_file_age_s=0.0,
        cfg=cfg,
        queue=JobQueue(db_path=tmp_path / "watch.db", concurrency=1),
    )
    assert watcher.is_file_ready(txt_file) is False
    assert watcher.is_file_ready(small_vid) is False
    assert watcher.is_file_ready(vid_file) is True

    watcher.pause()
    assert watcher.is_paused is True
    assert watcher.process_cycle()["skipped_paused"] == 1

    watcher.resume()
    assert watcher.is_paused is False
    with patch.object(watcher.queue, "enqueue") as mock_enq:
        res1 = watcher.process_cycle()
        assert res1["enqueued"] == 1
        mock_enq.assert_called_once()
        # Second cycle skips already-enqueued file
        res2 = watcher.process_cycle()
        assert res2["enqueued"] == 0


def test_pipeline_cached_transcript_and_cancellation(tmp_path: Path) -> None:
    """resolve_transcript_words reuses cached transcribe.json and run_pipeline respects cancellation."""
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    cached = work_dir / "transcribe.json"
    cached.write_text(json.dumps([{"w": "Cached", "s": 0.0, "e": 0.5}]), encoding="utf-8")

    ing = Ingested(
        video_id="dQw4w9WgXcQ",
        source_path=tmp_path / "src.mp4",
        duration=30.0,
        channel_title="Chan",
        info={},
        heatmap=None,
        subtitles=None,
    )
    mock_transcribe = MagicMock()
    words, wf = resolve_transcript_words(ing, work_dir, Config(), transcribe_fn=mock_transcribe)
    assert wf == cached
    assert len(words) == 1 and words[0].w == "Cached"
    mock_transcribe.assert_not_called()

    opts = PipelineOptions(source=str(tmp_path / "src.mp4"), cfg=Config(app_home=tmp_path))
    assert run_pipeline(opts, is_cancelled=lambda: True) is None


# ---------------------------------------------------------------------------
# heatmap.py & banner_renderer.py
# ---------------------------------------------------------------------------


def test_heatmap_peaks_and_word_slicing() -> None:
    """heatmap.peaks extracts high-intensity windows and slices transcript words around them."""
    from autoclipper.heatmap import peaks, slice_words_around_peaks

    heat = [
        {"start_time": float(i * 10), "end_time": float((i + 1) * 10), "value": 0.95 if i == 15 else 0.2}
        for i in range(30)
    ]
    found = peaks(heat, duration=300.0, top_k=2)
    assert len(found) >= 1
    assert any(p[0] <= 155.0 <= p[1] for p in found)

    words = [Word(w="early", s=1.0, e=2.0), Word(w="peak", s=154.0, e=155.0)]
    sliced = slice_words_around_peaks(words, found)
    assert any(w.w == "peak" for w in sliced)


def test_banner_renderer_unified_entrypoint_and_styles() -> None:
    """render_banner_overlay handles both text pills and OverlaySpec PNG bytes."""
    from autoclipper.banner_renderer import OverlaySpec, OverlayTiming, render_banner_overlay

    arr, rect = render_banner_overlay("BREAKING NEWS", aspect_ratio="16:9")
    assert arr.shape[2] == 4 and rect[2] > 0

    spec = OverlaySpec(text="VIRAL", style="cyber_glow", timing=OverlayTiming(mode="last", seconds=3.0))
    png_bytes, png_rect = render_banner_overlay(spec, as_png=True)
    assert png_bytes.startswith(b"\x89PNG")
    assert png_rect[2] > 0
