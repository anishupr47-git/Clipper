"""Phase 6 baseline integration tests written BEFORE module consolidation."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

from autoclipper.banner_renderer import (
    OverlaySpec,
    OverlayTiming,
    build_banner_ffmpeg_filter,
    overlay_banner,
    render_banner_overlay_image,
    render_banner_pill,
)
from autoclipper.config import Config, ScoringWeights
from autoclipper.diagnostics import (
    DiagnosticsReport,
    check_python_version,
    estimate_pipeline_time,
    profile,
    run_diagnostics,
)
from autoclipper.features import add_features
from autoclipper.models import Candidate, Word


def test_baseline_banner_overlay_rendering() -> None:
    """Banner pill and WYSIWYG overlay render RGBA arrays and valid FFmpeg filter strings."""
    pill_rgba, (x, y, w, h) = render_banner_pill("WATCH THIS NOW", aspect_ratio="9:16")
    assert pill_rgba.ndim == 3 and pill_rgba.shape[2] == 4
    assert w > 0 and h > 0 and x >= 0 and y >= 20

    frame = np.zeros((1920, 1080, 3), dtype=np.uint8)
    blended = overlay_banner(frame, pill_rgba, x, y, alpha=1.0)
    assert blended.shape == (1920, 1080, 3)
    assert int(blended.sum()) > 0

    spec = OverlaySpec(text="INSANE MOMENT", timing=OverlayTiming(mode="first", seconds=4.0))
    img, rect = render_banner_overlay_image(spec, canvas_w=1080, canvas_h=1920)
    assert img.size == (rect[2], rect[3])
    filt, _ = build_banner_ffmpeg_filter(spec, banner_input_idx=1, clip_duration=15.0)
    assert "fade=t=in" in filt and "between(t\\,0.00\\,4.00)" in filt


def test_baseline_diagnostics_and_profiler() -> None:
    """Unified diagnostics and hardware profiler return structured results."""
    ok, msg = check_python_version()
    assert isinstance(ok, bool)
    assert "Python" in msg

    prof = profile(".")
    assert prof.cpu.cores_logical >= 1
    assert prof.ram.total_gb >= 0.0

    report = run_diagnostics(Config())
    assert isinstance(report, DiagnosticsReport)
    assert "python" in report.checks
    assert report.profile.cpu.cores_logical >= 1

    est = estimate_pipeline_time(60.0, num_clips=2, is_gpu=False)
    assert est["total_s"] > 0.0


def test_baseline_scoring_weights_in_config_and_features() -> None:
    """Config scoring_weights (ScoringWeights) drives multi-modal candidate fusion and forbids extras."""
    import pydantic

    cfg = Config()
    assert isinstance(cfg.scoring_weights, ScoringWeights)
    assert "llm" in cfg.scoring_weights
    assert "silence_penalty" in cfg.scoring_weights

    with __import__("pytest").raises(pydantic.ValidationError):
        ScoringWeights.model_validate({"unknown_weight": 1.0})

    cands = [
        Candidate(start=0.0, end=15.0, text="Why did 100 people do this?", reason="strong hook", llm=0.8),
    ]
    words = [Word(w="Why", s=0.1, e=0.3), Word(w="did", s=0.4, e=0.6)]
    out = add_features(cands, words=words, weights=cfg.scoring_weights)
    assert len(out) == 1
    assert 0.0 <= out[0].final <= 1.0


def test_baseline_cli_pipeline_execution(tmp_path: Path) -> None:
    """CLI run executes end-to-end pipeline stages cleanly with mocked heavy I/O."""
    from typer.testing import CliRunner

    from autoclipper.cli import app
    from autoclipper.ingest import Ingested
    from autoclipper.models import FramePlan, Meta

    runner = CliRunner()
    fake_video = tmp_path / "src.mp4"
    fake_video.write_bytes(b"00")
    fake_cut = tmp_path / "cut_0.mp4"
    fake_cut.write_bytes(b"00")

    ing_res = Ingested(
        video_id="dQw4w9WgXcQ",
        source_path=fake_video,
        duration=60.0,
        channel_title="TestChannel",
        info={},
        heatmap=None,
        subtitles=[],
    )
    cand = Candidate(start=0.0, end=25.0, text="Hello world", reason="good", llm=0.9, final=0.9)
    words = [Word(w="Hello", s=0.1, e=0.5), Word(w="world", s=0.6, e=1.0)]

    with (
        patch("autoclipper.cli.housekeeping.sweep"),
        patch("autoclipper.cli.housekeeping.cleanup_after_render"),
        patch("autoclipper.cli.ingest", return_value=ing_res),
        patch("autoclipper.cli.transcribe", return_value=words),
        patch("autoclipper.cli.extract_candidates", return_value=[cand]),
        patch("autoclipper.cli.rerank", return_value=[cand]),
        patch("autoclipper.cli.make_meta", return_value=Meta(hook="H", title="T", pinned_comment="P", hashtags=["#s"])),
        patch("autoclipper.cli.cut_segment", return_value=fake_cut),
        patch("autoclipper.cli.plan", return_value=FramePlan(fps=30.0, mode=["BLUR"], cx=[0.5], faces=[[]])),
        patch("autoclipper.cli.render_clip"),
        patch("autoclipper.cli.package_clips", return_value=tmp_path / "out"),
        patch("autoclipper.cli.OllamaLLM") as mock_llm_cls,
    ):
        mock_llm_cls.return_value = MagicMock()
        res = runner.invoke(app, ["run", str(fake_video), "--top", "1"])
        assert res.exit_code == 0, res.output


def test_cli_reuses_youtube_subtitles_fast_path(tmp_path: Path) -> None:
    """CLI run skips redundant Whisper ASR when ingested.subtitles is populated."""
    from typer.testing import CliRunner

    from autoclipper.cli import app
    from autoclipper.ingest import Ingested
    from autoclipper.models import FramePlan, Meta

    runner = CliRunner()
    fake_video = tmp_path / "src.mp4"
    fake_video.write_bytes(b"00")
    fake_cut = tmp_path / "cut_0.mp4"
    fake_cut.write_bytes(b"00")

    sub_words = [Word(w="Subtitled", s=0.1, e=0.5), Word(w="fast", s=0.6, e=1.0)]
    ing_res = Ingested(
        video_id="dQw4w9WgXcQ",
        source_path=fake_video,
        duration=60.0,
        channel_title="TestChannel",
        info={},
        heatmap=None,
        subtitles=sub_words,
    )
    cand = Candidate(start=0.0, end=25.0, text="Subtitled fast", reason="good", llm=0.9, final=0.9)

    with (
        patch("autoclipper.cli.housekeeping.sweep"),
        patch("autoclipper.cli.housekeeping.cleanup_after_render"),
        patch("autoclipper.cli.ingest", return_value=ing_res),
        patch("autoclipper.cli.transcribe") as mock_transcribe,
        patch("autoclipper.cli.extract_candidates", return_value=[cand]),
        patch("autoclipper.cli.rerank", return_value=[cand]),
        patch("autoclipper.cli.make_meta", return_value=Meta(hook="H", title="T", pinned_comment="P", hashtags=["#s"])),
        patch("autoclipper.cli.cut_segment", return_value=fake_cut),
        patch("autoclipper.cli.plan", return_value=FramePlan(fps=30.0, mode=["BLUR"], cx=[0.5], faces=[[]])),
        patch("autoclipper.cli.render_clip"),
        patch("autoclipper.cli.package_clips", return_value=tmp_path / "out"),
        patch("autoclipper.cli.OllamaLLM") as mock_llm_cls,
    ):
        mock_llm_cls.return_value = MagicMock()
        res = runner.invoke(app, ["run", str(fake_video), "--top", "1"])
        assert res.exit_code == 0, res.output
        mock_transcribe.assert_not_called()
