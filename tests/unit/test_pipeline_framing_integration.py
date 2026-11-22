from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from autoclipper.ingest import Ingested
from autoclipper.models import Candidate
from autoclipper.streamer_framing import StreamerLayout
from autoclipper.webapp import _run_pipeline


@patch("autoclipper.ingest.ingest")
@patch("autoclipper.transcribe.transcribe")
@patch("autoclipper.cut.cut_segment")
@patch("autoclipper.track.plan")
@patch("autoclipper.captions.generate_ass")
@patch("autoclipper.render.render_clip")
@patch("autoclipper.package.package_clips")
@patch("autoclipper.fidelity.create_provenance")
@patch("autoclipper.fidelity.verify_fidelity")
@patch("autoclipper.candidates.extract_candidates")
@patch("autoclipper.rerank.rerank")
def test_pipeline_wires_auto_framing_and_fidelity(
    mock_rerank,
    mock_extract,
    mock_fidelity,
    mock_prov,
    mock_pkg,
    mock_render,
    mock_ass,
    mock_plan,
    mock_cut,
    mock_transcribe,
    mock_ingest,
    tmp_path: Path,
):
    # Setup mocks
    mock_ing = MagicMock()
    mock_ing.video_id = "stream_123"
    mock_ing.source_path = tmp_path / "source.mp4"
    mock_ing.duration = 120.0
    mock_ing.is_remote = False
    mock_ing.channel_title = "Kai Cenat"
    mock_ing.channel_id = "kai_cenat"
    mock_ing.source_url = ""
    mock_ingest.return_value = mock_ing
    mock_transcribe.return_value = ([], "text")
    cand = Candidate(start=10.0, end=30.0, score=0.92, final=0.92, reason="Wild GTA 6 IRL moment", text="look at this car", llm=0.9)
    mock_extract.return_value = [cand]
    mock_rerank.return_value = [cand]

    mock_cut.return_value = tmp_path / "cut_0.mp4"
    mock_plan.return_value = MagicMock(cx=[0.5], mode=["TRACK"])
    mock_pkg.return_value = tmp_path / "output"
    mock_fidelity.return_value = MagicMock(ok=True, errors=[])
    mock_prov.return_value = {"clip_name": "clip_0.mp4"}

    # Run pipeline with aspect_ratio="9:16" and framing_pref="auto"
    _run_pipeline(
        job_id="test_job",
        source=str(tmp_path / "source.mp4"),
        channel_id="kai_cenat",
        top_n=1,
        note="",
        local_path=tmp_path / "source.mp4",
        aspect_ratio="9:16",
        framing_pref="auto",
    )

    # Verify render_clip was called with streamer_config set to FULL_FIT (preventing center crop!)
    assert mock_render.called
    _, render_kwargs = mock_render.call_args
    streamer_cfg = render_kwargs.get("streamer_config")
    assert streamer_cfg is not None
    assert streamer_cfg.layout == StreamerLayout.FULL_FIT
    assert streamer_cfg.zoom == 1.0
    assert streamer_cfg.pan_y == 0.45

    # Verify provenance and fidelity checks were run
    assert mock_prov.called
    assert mock_fidelity.called
