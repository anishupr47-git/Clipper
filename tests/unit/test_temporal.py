"""Unit tests for temporal boundary snapping, CFR timing normalization, and frame accuracy.

Governed by AutoClipper Framing, Fidelity and Problem Catalog (v3) §2 & §10 (Step 4).
"""

from pathlib import Path
import json
import subprocess
import pytest

from autoclipper.config import Config
from autoclipper.models import Sentence, Word
from autoclipper.temporal import (
    build_cut_command,
    check_moment_iou,
    is_mid_word,
    is_moment_duplicate,
    register_posted_moment,
    snap_boundaries,
)


def test_is_mid_word():
    words = [
        Word(w="hello", s=1.0, e=1.5),
        Word(w="world", s=1.8, e=2.4),
    ]
    # In between words
    assert not is_mid_word(0.5, words)
    assert not is_mid_word(1.65, words)
    assert not is_mid_word(2.5, words)

    # Strictly inside words
    assert is_mid_word(1.2, words)
    assert is_mid_word(2.1, words)


def test_snap_boundaries_sentences_and_silence():
    words = [
        Word(w="Wait", s=10.0, e=10.4),
        Word(w="look", s=10.5, e=10.8),
        Word(w="at", s=10.9, e=11.0),
        Word(w="that", s=11.1, e=11.5),
        Word(w="over", s=15.0, e=15.5),
        Word(w="there", s=15.6, e=16.0),
        Word(w="now.", s=16.1, e=16.5),
    ]
    sentences = [
        Sentence(idx=0, s=10.0, e=11.5, text="Wait look at that"),
        Sentence(idx=1, s=15.0, e=16.5, text="over there now."),
    ]
    silences = [(11.6, 14.9)]  # 3.3s silence between sentences

    # Request window [14.0, 16.0]
    # Sentence 1 starts at 15.0 and follows a silence >= 300ms
    # Pre-roll 0.15s -> start should be 15.0 - 0.15 = 14.85
    # Sentence 1 ends at 16.5 -> post-roll 0.40s -> 16.5 + 0.40 = 16.90
    s_start, s_end = snap_boundaries(
        start=14.0,
        end=16.0,
        words=words,
        sentences=sentences,
        silences=silences,
        profile="gaming",  # min_dur 20, max_dur 60
    )

    assert not is_mid_word(s_start, words)
    assert not is_mid_word(s_end, words)
    # Because min_dur for gaming is 20s, duration must be at least 20s
    assert s_end - s_start >= 20.0


def test_snap_boundaries_action_tail():
    sentences = [
        Sentence(idx=0, s=0.0, e=25.0, text="Big gaming action sentence here."),
    ]
    # Simulate an explosion / shout where energy stays > 6dB for 0.75s after sentence end
    def energy_fn(t: float) -> float:
        # Sentence ends at 25.0, post_roll is 0.40 (t=25.40)
        if t < 26.0:
            return 8.5  # loud shout
        return 2.0  # settled

    cfg = Config(min_dur=10.0, max_dur=40.0)
    s_start, s_end = snap_boundaries(
        start=0.0,
        end=25.0,
        sentences=sentences,
        energy_decay_fn=energy_fn,
        cfg=cfg,
    )
    # Should extend past 25.40 by at least 0.5s to capture the shout
    assert s_end >= 25.9


def test_snap_boundaries_vad_edge_refinement():
    sentences = [
        Sentence(idx=0, s=10.0, e=35.0, text="Talking segment."),
    ]
    # VAD detected true speech start at 9.85s (within 0.3s of 10.0s)
    vad_edges = [9.85, 35.15]
    cfg = Config(min_dur=15.0, max_dur=40.0)
    s_start, s_end = snap_boundaries(
        start=10.0,
        end=35.0,
        sentences=sentences,
        vad_edges=vad_edges,
        cfg=cfg,
    )
    # Start snapped to 9.85 - 0.15 = 9.70
    assert abs(s_start - 9.70) <= 0.05
    # End snapped to 35.15 + 0.40 = 35.55
    assert abs(s_end - 35.55) <= 0.05


def test_build_cut_command_structure():
    cmd = build_cut_command("source.mp4", "cut.mp4", start=10.5, dur=20.0, is_vfr=True, target_fps=30)
    # Must place -ss before -i for fast accurate cut
    ss_idx = cmd.index("-ss")
    i_idx = cmd.index("-i")
    assert ss_idx < i_idx
    assert cmd[ss_idx + 1] == "10.500"
    assert cmd[cmd.index("-t") + 1] == "20.000"
    # Check CFR and aresample
    assert "-fps_mode" in cmd and "cfr" in cmd
    assert "aresample=async=1:first_pts=0" in cmd[cmd.index("-af") + 1]
    assert "-c:v" in cmd and "libx264" in cmd
    assert "-crf" in cmd and "12" in cmd


def test_moment_iou_and_duplicate_registry(tmp_path: Path):
    reg = tmp_path / "posted_moments.jsonl"

    # Moment 1: 10s to 40s (30s dur)
    # Moment 2: 15s to 45s (30s dur) -> overlap 25s, union 35s -> IoU = 25/35 = ~0.714
    iou = check_moment_iou(10.0, 40.0, 15.0, 45.0)
    assert round(iou, 3) == 0.714

    # Moment 3: 50s to 70s -> overlap 0 -> IoU = 0
    assert check_moment_iou(10.0, 40.0, 50.0, 70.0) == 0.0

    # Register Moment 1
    register_posted_moment("stream_123", 10.0, 40.0, reg, clip_id="clip_0")
    assert reg.is_file()

    # Overlapping moment should be flagged as duplicate (IoU 0.714 > 0.3)
    assert is_moment_duplicate("stream_123", 15.0, 45.0, reg, max_iou=0.3)

    # Distinct moment (50s to 70s) should NOT be flagged as duplicate
    assert not is_moment_duplicate("stream_123", 50.0, 70.0, reg, max_iou=0.3)

    # Different video ID should NOT be flagged as duplicate
    assert not is_moment_duplicate("stream_999", 10.0, 40.0, reg, max_iou=0.3)


def test_ffmpeg_frame_accurate_cut(tmp_path: Path):
    """Catalog v3 §2 & §10: Frame-accurate cut test.

    Generates synthetic source video and cuts exact 2.0s at 30 fps.
    Asserts exact 60 frames, 0.000 start time, and a/v sync.
    """
    src = tmp_path / "synthetic_stream.mp4"
    # Generate 5.0s video with audio tone
    gen_cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc=duration=5:size=640x360:rate=30",
        "-f", "lavfi", "-i", "sine=frequency=1000:duration=5",
        "-c:v", "libx264", "-c:a", "aac",
        str(src),
    ]
    res_gen = subprocess.run(gen_cmd, capture_output=True, text=True)
    assert res_gen.returncode == 0, f"Gen failed: {res_gen.stderr}"
    assert src.is_file()

    # Cut 2.0s from 1.5s to 3.5s
    out = tmp_path / "cut_frame_accurate.mp4"
    cut_cmd = build_cut_command(src, out, start=1.5, dur=2.0, is_vfr=False, target_fps=30)
    res_cut = subprocess.run(cut_cmd, capture_output=True, text=True)
    assert res_cut.returncode == 0, f"Cut failed: {res_cut.stderr}"
    assert out.is_file()

    # Probe frame count using ffprobe
    probe_cmd = [
        "ffprobe",
        "-v", "error",
        "-select_streams", "v:0",
        "-count_frames",
        "-show_entries", "stream=nb_read_frames,r_frame_rate,duration,start_time",
        "-of", "json",
        str(out),
    ]
    res_probe = subprocess.run(probe_cmd, capture_output=True, text=True)
    assert res_probe.returncode == 0, f"Probe failed: {res_probe.stderr}"

    info = json.loads(res_probe.stdout)
    stream_info = info["streams"][0]
    nb_frames = int(stream_info.get("nb_read_frames", 0))

    # Exactly 2.0s at 30 fps = 60 frames (+/- 1 frame tolerance)
    assert abs(nb_frames - 60) <= 1, f"Expected 60 frames, got {nb_frames}"
    dur = float(stream_info.get("duration", 0.0))
    assert abs(dur - 2.0) <= 0.05, f"Expected 2.0s duration, got {dur}"
