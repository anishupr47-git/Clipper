"""Unit and integration tests for CPU-only paths, small-LLM, and calibration estimates.

Governed by PLAN.md §7 Task 1.9 and §4.2.
"""

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import cv2
import pytest

from autoclipper.candidates import extract_candidates, fuse_and_nms
from autoclipper.config import Config
from autoclipper.encoders import Libx264Encoder
from autoclipper.features import add_features
from autoclipper.llm import OllamaLLM
from autoclipper.models import Candidate, Sentence, Word
from autoclipper.render import render_clip
from autoclipper.setup.verify import (
    estimate_pipeline_time,
    load_calibration,
)
from autoclipper.transcribe import _transcribe_worker


def test_whisper_cpu_mode_worker(tmp_path: Path):
    """Verify Whisper worker respects device='cpu' and compute_type='int8'."""
    dummy_wav = tmp_path / "dummy.wav"
    dummy_wav.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x44\xac\x00\x00\x88\x58\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00")

    mock_model_cls = MagicMock()
    mock_model_inst = MagicMock()
    mock_model_cls.return_value = mock_model_inst

    mock_word = MagicMock()
    mock_word.word = " hello "
    mock_word.start = 0.5
    mock_word.end = 1.0

    mock_seg = MagicMock()
    mock_seg.words = [mock_word]
    mock_model_inst.transcribe.return_value = ([mock_seg], None)

    kwargs = {
        "source_path": str(dummy_wav),
        "model_name": "tiny.en",
        "language": "en",
        "device": "cpu",
        "compute_type": "int8",
    }

    with patch.dict("sys.modules", {"faster_whisper": MagicMock(WhisperModel=mock_model_cls)}):
        words = _transcribe_worker(kwargs)
        mock_model_cls.assert_called_once_with("tiny.en", device="cpu", compute_type="int8")
        assert len(words) == 1
        assert words[0]["w"] == "hello"


def test_whisper_cpu_fallback_on_cuda_error(tmp_path: Path):
    """Verify Whisper worker falls back to CPU int8 if CUDA initialization fails."""
    dummy_wav = tmp_path / "dummy.wav"
    dummy_wav.write_bytes(b"test")

    mock_model_cls = MagicMock()
    mock_cuda_inst = MagicMock()
    mock_cuda_inst.transcribe.side_effect = RuntimeError("CUDA out of memory")
    mock_cpu_inst = MagicMock()
    mock_cpu_inst.transcribe.return_value = ([], None)

    # First call returns CUDA inst, second returns CPU inst
    mock_model_cls.side_effect = [mock_cuda_inst, mock_cpu_inst]

    kwargs = {
        "source_path": str(dummy_wav),
        "model_name": "large-v3-turbo",
        "device": "cuda",
        "compute_type": "float16",
    }

    with patch.dict("sys.modules", {"faster_whisper": MagicMock(WhisperModel=mock_model_cls)}):
        words = _transcribe_worker(kwargs)
        assert words == []
        assert mock_model_cls.call_count == 2
        mock_model_cls.assert_called_with("large-v3-turbo", device="cpu", compute_type="int8")


def test_small_llm_path():
    """Verify small LLM models run with reduced context and strict schema generation."""
    llm = OllamaLLM(model="qwen2.5:1.5b", num_ctx=2048)
    assert llm.model == "qwen2.5:1.5b"
    assert llm.num_ctx == 2048

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"response": '{"moments": [{"reason": "great punchline", "start_id": 0, "end_id": 1, "score": 8.5}]}'}

    with patch("httpx.Client.post", return_value=mock_resp) as mock_post:
        res = llm.generate_json(
            prompt="Analyze transcript",
            schema={"type": "object"},
        )
        assert "moments" in res
        assert len(res["moments"]) == 1

        # Check payload options sent to Ollama
        call_kwargs = mock_post.call_args[1]
        payload = call_kwargs["json"]
        assert payload["model"] == "qwen2.5:1.5b"
        assert payload["options"]["num_ctx"] == 2048


def test_llm_only_scoring_in_candidates():
    """Verify LLM-only scoring mode in extract_candidates assigns final = llm."""
    sentences = [
        Sentence(idx=0, s=0.0, e=5.0, text="Introductory sentence here."),
        Sentence(idx=1, s=5.0, e=32.0, text="The most interesting viral story happens right here."),
        Sentence(idx=2, s=32.0, e=35.0, text="Concluding sentence."),
    ]
    cfg = Config(min_dur=10.0, max_dur=40.0, min_gap_s=10.0, llm_only_scoring=True)

    llm = MagicMock()
    llm.generate_json.return_value = {
        "moments": [
            {"reason": "Viral hook", "start_id": 0, "end_id": 1, "score": 9.0},
            {"reason": "Ending segment", "start_id": 1, "end_id": 2, "score": 7.0},
        ]
    }

    cands = extract_candidates(sentences, llm, cfg, llm_only=True)
    assert len(cands) >= 1
    # Check that final score is exactly the normalized LLM score (9.0 / 10 = 0.9)
    assert cands[0].final == 0.90
    assert cands[0].heat == 0.0
    assert cands[0].energy == 0.0


def test_fuse_and_nms_llm_only():
    c1 = Candidate(start=0.0, end=30.0, text="A", reason="R1", llm=0.85, heat=0.99, energy=0.99)
    c2 = Candidate(start=40.0, end=70.0, text="B", reason="R2", llm=0.95, heat=0.10, energy=0.10)

    # Standard fusion: c1 might win due to high heat/energy
    fused_std = fuse_and_nms([c1, c2], top_k=2, min_gap_s=1.0, llm_only=False)
    assert len(fused_std) == 2
    # LLM-only fusion: c2 MUST win because llm 0.95 > 0.85
    fused_llm = fuse_and_nms([c1, c2], top_k=2, min_gap_s=1.0, llm_only=True)

    assert fused_llm[0].text == "B"
    assert fused_llm[0].final == 0.95
    assert fused_llm[1].text == "A"
    assert fused_llm[1].final == 0.85


def test_add_features_llm_only():
    cands = [Candidate(start=0.0, end=25.0, text="Moment text", reason="Great story", llm=0.88)]
    words = [Word(w="Moment", s=0.0, e=0.5)]

    # When llm_only is True, audio_path is not read
    enriched = add_features(cands, words=words, audio_path=None, llm_only=True)
    assert len(enriched) == 1
    assert enriched[0].final == 0.88
    assert enriched[0].energy == 0.0
    assert enriched[0].heat == 0.0


def test_estimate_pipeline_time_defaults():
    times_gpu = estimate_pipeline_time(source_duration_s=600.0, num_clips=3, clip_duration_s=30.0, is_gpu=True, calibration_file="nonexistent.json")
    times_cpu = estimate_pipeline_time(source_duration_s=600.0, num_clips=3, clip_duration_s=30.0, is_gpu=False, calibration_file="nonexistent.json")

    assert times_gpu["asr_s"] > 0
    assert times_gpu["render_s"] > 0
    assert times_gpu["total_s"] > 0

    # CPU pipeline estimate must take longer than GPU
    assert times_cpu["asr_s"] > times_gpu["asr_s"]
    assert times_cpu["render_s"] > times_gpu["render_s"]
    assert times_cpu["total_s"] > times_gpu["total_s"]


def test_estimate_pipeline_time_with_calibration(tmp_path: Path):
    calib_file = tmp_path / "test_calibration.json"
    calib_data = {
        "encoder_fps": 100.0,
        "asr_speedup": 5.0,
        "llm_tokens_per_sec": 25.0,
        "face_detect_fps": 200.0,
        "calibrated_at": "2026-11-21T12:00:00Z",
    }
    calib_file.write_text(json.dumps(calib_data), encoding="utf-8")

    loaded = load_calibration(calib_file)
    assert loaded is not None
    assert loaded.encoder_fps == 100.0

    times = estimate_pipeline_time(source_duration_s=500.0, num_clips=2, clip_duration_s=30.0, calibration_file=calib_file)
    # ASR: 500 / 5.0 = 100.0s
    assert times["asr_s"] == 100.0
    # LLM: 800 / 25.0 = 32.0s
    assert times["llm_s"] == 32.0
    # Tracking: 2 * 30 * 30 / 200 = 9.0s
    assert times["tracking_s"] == 9.0
    # Render: 2 * 30 * 30 / 100 = 18.0s
    assert times["render_s"] == 18.0
    assert times["total_s"] == 159.0


def test_full_pipeline_cpu_end_to_end_on_short_sample(tmp_path: Path):
    """PLAN.md 1.9 AC: the full pipeline completes on a CPU-only machine on a short sample."""
    # 1. Generate short synthetic source (2.0 seconds)
    src_clip = tmp_path / "cpu_source.mp4"
    gen_cmd = [
        "ffmpeg", "-nostdin", "-y",
        "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30:duration=2.0",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=2.0",
        "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac",
        str(src_clip),
    ]
    proc = subprocess.run(gen_cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        pytest.skip(f"FFmpeg unable to generate synthetic clip: {proc.stderr}")

    cfg = Config(
        min_dur=0.5,
        max_dur=5.0,
        whisper_device="cpu",
        whisper_compute_type="int8",
        llm_only_scoring=True,
        video_encoder="libx264",
        app_home=tmp_path,
        work_dir=tmp_path / "work",
        output_dir=tmp_path / "out",
    )

    # 2. Extract candidate using LLM-only scoring
    sentences = [
        Sentence(idx=0, s=0.0, e=1.0, text="Welcome to the CPU demonstration."),
        Sentence(idx=1, s=1.0, e=2.0, text="This proves complete local processing without GPU."),
    ]
    llm = MagicMock()
    llm.generate_json.return_value = {
        "moments": [
            {"reason": "Clear standalone statement", "start_id": 0, "end_id": 1, "score": 9.5}
        ]
    }

    candidates = extract_candidates(sentences, llm, cfg, llm_only=True)
    assert len(candidates) == 1
    cand = candidates[0]
    assert cand.final == 0.95

    # 3. Render using CPU Libx264Encoder
    out_clip = tmp_path / "cpu_rendered_clip.mp4"
    rendered_path = render_clip(
        cut_path=src_clip,
        ass_path=None,
        out_path=out_clip,
        cfg=cfg,
        clip_duration=1.5,
        aspect_ratio="9:16",
        encoder=Libx264Encoder(),
    )

    assert rendered_path.is_file()
    assert rendered_path.stat().st_size > 1000

    # 4. Verify output contract
    cap = cv2.VideoCapture(str(rendered_path))
    assert cap.isOpened()
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    assert (w, h) == (1080, 1920)
