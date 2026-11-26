"""Phase 5.3, 5.4, 5.5 regression & cold-restart tests."""
from __future__ import annotations

import ast
import json
import pathlib
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from autoclipper.models import Candidate, Sentence, Word


def test_shared_audio_extraction_invokes_ffmpeg_once_per_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """5.3: features + signals must decode each [start_s, end_s] audio window once via audio_utils."""
    from autoclipper import audio_utils, features, signals

    audio_utils.clear_audio_cache()
    src = tmp_path / "source.mp4"
    src.write_bytes(b"fake")

    call_count = 0
    pcm = (np.ones(16000 * 2, dtype=np.int16) * 500).tobytes()

    def _fake_run(cmd, **kwargs):
        nonlocal call_count
        call_count += 1
        return SimpleNamespace(returncode=0, stdout=pcm, stderr=b"")

    monkeypatch.setattr(audio_utils, "safe_run", _fake_run)
    monkeypatch.setattr(signals, "compute_scene_change_density", lambda *a, **k: 0.1)
    monkeypatch.setattr(signals, "compute_silence_ratio", lambda *a, **k: 0.05)

    cand = Candidate(start=10.0, end=12.0, text="ha ha lol", reason="laugh", llm=0.8)
    words = [Word(w="ha", s=10.0, e=10.5), Word(w="lol", s=11.0, e=11.5)]
    features.add_features([cand], source_path=src, words=words)
    assert call_count == 1, f"Expected 1 ffmpeg audio extraction, got {call_count}"


def test_hooks_batched_llm_at_most_one_verification_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """5.3: hooks.py must batch hook verification into 1 LLM call (not up to 27 sequential calls)."""
    from autoclipper import hooks

    llm_calls = 0

    class _FakeLLM:
        def generate_json(self, prompt: str, **kwargs):
            nonlocal llm_calls
            llm_calls += 1
            if "hooks" in kwargs.get("schema", {}).get("properties", {}) or llm_calls == 1:
                return {
                    "hooks": {
                        "curiosity_gap": "You won't believe this play",
                        "warning": "Never do this in ranked",
                        "contradiction": "Actually this works",
                    },
                    "title": "Insane Play",
                    "pinned_comment": "Watch till end!",
                    "hashtags": ["#gaming"],
                    "caption": "Insane play #gaming",
                }
            return {"verdicts": [{"hook": "You won't believe this play", "supported": True}]}

    cand = Candidate(start=0.0, end=20.0, text="I made an insane play in ranked today.", reason="play", llm=0.9)
    meta = hooks.make_meta(cand, _FakeLLM())
    assert meta.hook
    # 1 generation call + 1 batched verification call = 2 total (<= 3)
    assert llm_calls <= 2, f"Expected <= 2 LLM calls (1 gen + 1 batched verify), got {llm_calls}"


def test_api_publishers_no_full_file_read_in_upload() -> None:
    """5.3: api_publishers.py must stream video chunks via iter_file_chunks, never video_f.read()."""
    src = pathlib.Path("src/autoclipper/api_publishers.py").read_text(encoding="utf-8")
    assert "video_f.read()" not in src
    assert "iter_file_chunks" in src


def test_candidates_sliding_window_covers_long_transcript() -> None:
    """5.4: candidates.py must slide across long transcripts using window_s/overlap_s without dropping late moments."""
    from autoclipper import candidates
    from autoclipper.config import Config

    sents = [
        Sentence(idx=i, s=float(i * 10), e=float(i * 10 + 9), text=f"Sentence {i} content.")
        for i in range(60)  # 600s transcript
    ]
    cfg = Config(window_s=200.0, overlap_s=50.0)
    seen_windows: list[tuple[float, float]] = []

    class _FakeLLM:
        def generate_json(self, prompt: str, **kwargs):
            # Track which sentence IDs appear in prompt
            ids = [int(x) for x in __import__("re").findall(r"\[(\d+)\]", prompt)]
            if ids:
                seen_windows.append((sents[min(ids)].s, sents[max(ids)].e))
            mid = ids[len(ids) // 2] if ids else 0
            return {
                "moments": [
                    {
                        "reason": "good moment",
                        "start_id": mid,
                        "end_id": min(mid + 2, max(ids) if ids else mid),
                        "score": 0.85,
                    }
                ]
            }

    cands = candidates.extract_candidates(sents, _FakeLLM(), cfg)
    assert len(seen_windows) >= 2, f"Expected multiple sliding windows, got {seen_windows}"
    assert max(c.end for c in cands) >= 400.0, "Late candidates (>400s) were dropped!"


def test_rerank_seed_changes_presentation_order() -> None:
    """5.4: rerank.py must actually shuffle candidate order based on seed."""
    from autoclipper.rerank import build_rerank_prompt

    cands = [
        Candidate(start=float(i * 10), end=float(i * 10 + 5), text=f"Candidate {i}", reason=f"r{i}", llm=0.8)
        for i in range(6)
    ]
    p1, m1 = build_rerank_prompt(cands, seed=1)
    p2, m2 = build_rerank_prompt(cands, seed=99)
    assert m1 != m2 or p1 != p2, "Different seeds produced identical presentation order!"
    # Same seed must be deterministic
    p1_repeat, m1_repeat = build_rerank_prompt(cands, seed=1)
    assert p1 == p1_repeat and m1 == m1_repeat


def test_editor_reads_aspect_ratio_from_meta_json_across_cold_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """5.4: editor.py must read aspect_ratio from canonical meta.json instead of hardcoding 9:16."""
    from autoclipper import editor
    from autoclipper.config import Config
    from autoclipper.models import FramePlan

    cfg = Config(app_home=tmp_path, work_dir=tmp_path / "work", output_dir=tmp_path / "output")
    vid_dir = cfg.resolved_work_dir / "vid123"
    vid_dir.mkdir(parents=True, exist_ok=True)
    (vid_dir / "cut_0.mp4").write_bytes(b"mp4")
    (vid_dir / "transcribe.json").write_text(
        json.dumps([{"w": "hello", "s": 1.0, "e": 1.5}]), encoding="utf-8"
    )
    meta_path = vid_dir / "meta.json"
    meta_path.write_text(
        json.dumps({
            "aspect_ratio": "16:9",
            "banner": {"text": "Custom Banner", "style": "enabled"},
            "cta": {"text": "Follow"},
            "reframe_overrides": {"0": {"center_x": 0.3}},
            "job_flags": {"caption_style": "minimal"},
        }),
        encoding="utf-8",
    )

    captured_aspect: list[str] = []

    def _fake_render_clip(*args, **kwargs):
        captured_aspect.append(kwargs.get("aspect_ratio", ""))
        out = Path(kwargs["out_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"rendered")
        return out

    monkeypatch.setattr(editor, "render_clip", _fake_render_clip)
    monkeypatch.setattr(editor, "plan", lambda *a, **k: FramePlan(fps=30.0, mode=["center"], cx=[0.5], faces=[]))
    out_dir = cfg.resolved_output_dir / "vid123"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "upload_metadata.json").write_text(
        json.dumps([{"start": 0.0, "end": 5.0, "title": "T", "hook": "H"}]),
        encoding="utf-8",
    )

    editor.rerender_clip_captions("vid123", 0, "minimal", cfg=cfg)
    assert captured_aspect == ["16:9"], f"Expected 16:9 from meta.json, got {captured_aspect}"


def test_cta_cache_key_changes_when_cta_content_changes(tmp_path: Path) -> None:
    """5.4: Normalized CTA cache path must include content SHA-256 prefix."""
    from autoclipper.render import cta_cache_path

    cta_a = tmp_path / "cta.mp4"
    cta_a.write_bytes(b"cta-version-1")
    p1 = cta_cache_path(tmp_path, cta_a, 1080, 1920)
    cta_a.write_bytes(b"cta-version-2")
    p2 = cta_cache_path(tmp_path, cta_a, 1080, 1920)
    assert p1 != p2
    assert "normalized_cta_" in p1.name


def test_scheduler_aware_utc_parsing_for_z_and_offset(tmp_path: Path) -> None:
    """5.4: SchedulerQueue.get_due_items must parse 'Z' and '+00:00' aware UTC timestamps accurately."""
    from autoclipper.scheduler import SchedulerQueue

    sq = SchedulerQueue(storage_path=tmp_path / "sched.db")
    sq.schedule_clip("v1", 0, "c0.mp4", ["youtube"], "2020-01-01T00:00:00Z")
    sq.schedule_clip("v1", 1, "c1.mp4", ["youtube"], "2020-01-01T01:00:00+02:00")
    sq.schedule_clip("v1", 2, "c2.mp4", ["youtube"], "2099-01-01T00:00:00Z")

    due = sq.get_due_items(current_time=datetime(2025, 1, 1, tzinfo=timezone.utc))
    assert [d.clip_idx for d in due] == [0, 1]
    sq._conn.close()


def test_zero_raw_video_id_path_joins() -> None:
    """5.5: Zero raw `Path / video_id` joins in src/autoclipper/."""
    hits = [
        f"{f}:{n.lineno}"
        for f in pathlib.Path("src/autoclipper").rglob("*.py")
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8")))
        if isinstance(n, ast.BinOp)
        and isinstance(n.op, ast.Div)
        and isinstance(n.right, ast.Name)
        and n.right.id == "video_id"
    ]
    assert not hits, f"Raw video_id path joins found: {hits}"
