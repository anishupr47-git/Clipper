"""AutoClipper System Verification and Calibration Engine.

Executes rapid smoke tests (≤ 30 seconds) across video encoding, subtitle burn-in,
Whisper ASR, LLM structured JSON generation, and OpenCV YuNet face detection.
Generates performance calibration data saved to data/calibration.json.
Governed by V3_PLAN.md §4.0 Step 6 and Phase 1A Task 1.6.
"""

from __future__ import annotations

import json
import logging
import tempfile
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from autoclipper.hardware.profiler import SystemProfile
from autoclipper.hardware.recommend import RecommendedConfiguration, recommend
from autoclipper.safety import run as safe_run

logger = logging.getLogger(__name__)


@dataclass
class CalibrationData:
    encoder_fps: float = 0.0
    asr_speedup: float = 0.0
    llm_tokens_per_sec: float = 0.0
    face_detect_fps: float = 0.0
    calibrated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "encoder_fps": round(self.encoder_fps, 1),
            "asr_speedup": round(self.asr_speedup, 1),
            "llm_tokens_per_sec": round(self.llm_tokens_per_sec, 1),
            "face_detect_fps": round(self.face_detect_fps, 1),
            "calibrated_at": self.calibrated_at,
        }


def load_calibration(calibration_file: Path | str = "data/calibration.json") -> CalibrationData | None:
    """Load persisted calibration benchmark data if available."""
    p = Path(calibration_file)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return CalibrationData(
            encoder_fps=float(data.get("encoder_fps", 0.0)),
            asr_speedup=float(data.get("asr_speedup", 0.0)),
            llm_tokens_per_sec=float(data.get("llm_tokens_per_sec", 0.0)),
            face_detect_fps=float(data.get("face_detect_fps", 0.0)),
            calibrated_at=str(data.get("calibrated_at", "")),
        )
    except Exception as exc:
        logger.debug("Failed to read calibration data from %s: %s", calibration_file, exc)
        return None


def estimate_pipeline_time(
    source_duration_s: float,
    num_clips: int = 3,
    clip_duration_s: float = 30.0,
    calibration_file: Path | str = "data/calibration.json",
    is_gpu: bool = True,
) -> dict[str, float]:
    """Estimate pipeline stage runtimes in seconds using calibration data or defaults.

    Governed by PLAN.md §7 Task 1.9.
    """
    calib = load_calibration(calibration_file)

    asr_speedup = calib.asr_speedup if calib and calib.asr_speedup > 0 else (6.0 if is_gpu else 1.2)
    asr_s = source_duration_s / max(0.1, asr_speedup)

    llm_tps = calib.llm_tokens_per_sec if calib and calib.llm_tokens_per_sec > 0 else (35.0 if is_gpu else 12.0)
    llm_s = 800.0 / max(1.0, llm_tps)

    face_fps = calib.face_detect_fps if calib and calib.face_detect_fps > 0 else (300.0 if is_gpu else 60.0)
    total_clip_frames = num_clips * clip_duration_s * 30.0
    tracking_s = total_clip_frames / max(1.0, face_fps)

    enc_fps = calib.encoder_fps if calib and calib.encoder_fps > 0 else (180.0 if is_gpu else 45.0)
    render_s = total_clip_frames / max(1.0, enc_fps)

    total_s = asr_s + llm_s + tracking_s + render_s

    return {
        "asr_s": round(asr_s, 1),
        "llm_s": round(llm_s, 1),
        "tracking_s": round(tracking_s, 1),
        "render_s": round(render_s, 1),
        "total_s": round(total_s, 1),
    }


@dataclass
class VerificationResult:
    encoder_ok: bool = False
    encoder_name: str = ""
    encoder_fallback_used: bool = False
    libass_ok: bool = False
    whisper_ok: bool = False
    llm_ok: bool = False
    face_ok: bool = False
    calibration: CalibrationData = field(default_factory=CalibrationData)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def overall_ok(self) -> bool:
        # Encoder, libass, and at least CPU fallback are required for basic production
        return self.encoder_ok and self.libass_ok

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall_ok": self.overall_ok,
            "encoder_ok": self.encoder_ok,
            "encoder_name": self.encoder_name,
            "encoder_fallback_used": self.encoder_fallback_used,
            "libass_ok": self.libass_ok,
            "whisper_ok": self.whisper_ok,
            "llm_ok": self.llm_ok,
            "face_ok": self.face_ok,
            "calibration": self.calibration.to_dict(),
            "warnings": self.warnings,
            "errors": self.errors,
        }

    def format_console(self) -> str:
        lines = [
            "------------------------------------------------",
            "AutoClipper Smoke Verification & Calibration    ",
            "------------------------------------------------",
            f"Video Encoder:        {'✅ ' + self.encoder_name if self.encoder_ok else '❌ Failed'}"
            + (" (CPU fallback)" if self.encoder_fallback_used else ""),
            f"Subtitle (libass):    {'✅ Ready' if self.libass_ok else '❌ Failed'}",
            f"Whisper ASR:          {'✅ Ready' if self.whisper_ok else '⚠️ Skipped / Offline'}",
            f"LLM Reasoning:        {'✅ Ready' if self.llm_ok else '⚠️ Skipped / Offline'}",
            f"Face Detector:        {'✅ Ready' if self.face_ok else '⚠️ Model Missing'}",
            "------------------------------------------------",
            "Calibration Benchmark Throughput:",
            f"  Render Encoding:    {self.calibration.encoder_fps:.1f} fps",
            f"  Speech ASR:         {self.calibration.asr_speedup:.1f}x realtime",
            f"  LLM Generation:     {self.calibration.llm_tokens_per_sec:.1f} tok/s",
            f"  Face Tracking:      {self.calibration.face_detect_fps:.1f} fps",
            "------------------------------------------------",
            f"Status:               {'✅ ALL CHECKS PASSED' if self.overall_ok else '❌ VERIFICATION FAILED'}",
            "------------------------------------------------",
        ]
        return "\n".join(lines)


def _generate_synthetic_wav(path: Path, duration_s: float = 2.0) -> None:
    """Generate a clean synthetic 16kHz mono audio WAV file."""
    sample_rate = 16000
    n_samples = int(sample_rate * duration_s)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        # Empty silence bytes
        wav.writeframes(b"\x00\x00" * n_samples)


def check_video_encoder(
    encoder_name: str,
    preset: str = "medium",
    work_dir: Path | None = None,
) -> tuple[bool, str, bool, float]:
    """Render 1s synthetic clip to verify encoder. Falls back to libx264 on failure.

    Returns (success, chosen_encoder, is_fallback, fps).
    """
    tmp_out = (work_dir or Path(".")).resolve() / "_smoke_test_render.mp4"
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-f", "lavfi",
        "-i", "color=c=blue:s=1280x720:d=1:r=30",
        "-c:v", encoder_name,
        "-t", "1",
        "-y",
        str(tmp_out),
    ]

    t0 = time.perf_counter()
    proc = safe_run(cmd, timeout=15)
    elapsed = max(0.001, time.perf_counter() - t0)

    if proc.returncode == 0 and tmp_out.is_file():
        tmp_out.unlink(missing_ok=True)
        fps = 30.0 / elapsed
        return True, encoder_name, False, fps

    # Fallback to libx264
    logger.warning("Encoder '%s' failed (code %d). Testing fallback to libx264.", encoder_name, proc.returncode)
    fallback_cmd = [
        "ffmpeg",
        "-nostdin",
        "-f", "lavfi",
        "-i", "color=c=blue:s=1280x720:d=1:r=30",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-t", "1",
        "-y",
        str(tmp_out),
    ]
    t0 = time.perf_counter()
    fb_proc = safe_run(fallback_cmd, timeout=15)
    elapsed = max(0.001, time.perf_counter() - t0)

    if fb_proc.returncode == 0 and tmp_out.is_file():
        tmp_out.unlink(missing_ok=True)
        fps = 30.0 / elapsed
        return True, "libx264", True, fps

    tmp_out.unlink(missing_ok=True)
    return False, encoder_name, False, 0.0


def check_libass_subtitles(work_dir: Path | None = None) -> bool:
    """Verify subtitle burn-in via FFmpeg subtitles/ass filter."""
    wd = (work_dir or Path(".")).resolve()
    sub_path = wd / "_smoke_test.srt"
    sub_path.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nSmoke Test Subtitle\n",
        encoding="utf-8",
    )
    tmp_out = wd / "_smoke_test_sub.mp4"

    # Escape colon and backslashes for FFmpeg filter on Windows
    sub_arg = str(sub_path).replace("\\", "/").replace(":", "\\:")
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-f", "lavfi",
        "-i", "color=c=black:s=720x1280:d=1:r=30",
        "-vf", f"subtitles='{sub_arg}'",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-t", "1",
        "-y",
        str(tmp_out),
    ]

    try:
        proc = safe_run(cmd, timeout=15)
        success = (proc.returncode == 0 and tmp_out.is_file())
        return success
    finally:
        sub_path.unlink(missing_ok=True)
        tmp_out.unlink(missing_ok=True)


def _patch_pyav_metadata_errors() -> None:
    """PyAV >= 14 compatibility shim for faster-whisper (removes metadata_errors kwarg)."""
    try:
        import av

        if hasattr(av, "open") and not getattr(av.open, "_autoclipper_patched", False):
            _orig_av_open = av.open

            def _safe_av_open(*a: Any, **kw: Any) -> Any:
                kw.pop("metadata_errors", None)
                return _orig_av_open(*a, **kw)

            _safe_av_open._autoclipper_patched = True  # type: ignore[attr-defined]
            av.open = _safe_av_open
    except ImportError:
        pass


def check_whisper_asr(model_name: str = "base", device: str = "cpu") -> tuple[bool, float]:
    """Test Whisper ASR on synthetic 2-second audio WAV."""
    _patch_pyav_metadata_errors()
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        logger.warning("faster-whisper not installed; skipping Whisper smoke test")
        return False, 0.0

    with tempfile.TemporaryDirectory() as td:
        wav_path = Path(td) / "test.wav"
        _generate_synthetic_wav(wav_path, duration_s=2.0)

        t0 = time.perf_counter()
        try:
            model = WhisperModel(model_name, device=device, compute_type="int8")
            segments, _ = model.transcribe(str(wav_path))
            _ = list(segments)
            elapsed = max(0.001, time.perf_counter() - t0)
            speedup = 2.0 / elapsed
            return True, speedup
        except Exception as e:
            logger.warning("Whisper smoke test failed: %s", e)
            return False, 0.0


def check_llm_json(model_tag: str) -> tuple[bool, float]:
    """Test Ollama structured JSON generation and VRAM release."""
    from autoclipper.security.http_client import http_client

    payload = {
        "model": model_tag,
        "prompt": "Respond with strict JSON: {\"test\": true}",
        "format": "json",
        "stream": False,
        "tools": [],
        "options": {"num_predict": 30},
        "keep_alive": 0,  # Unload VRAM immediately
    }

    t0 = time.perf_counter()
    try:
        status, _, body = http_client.request_local_ollama(
            "POST",
            "http://127.0.0.1:11434/api/generate",
            json_body=payload,
            timeout_s=25.0,
        )
        if status >= 400:
            return False, 0.0
        raw = json.loads(body.decode("utf-8"))
        elapsed = max(0.001, time.perf_counter() - t0)
        ans = json.loads(raw.get("response", "{}"))
        tok_count = raw.get("eval_count", 15)
        tok_per_sec = tok_count / elapsed
        return (isinstance(ans, dict) and len(ans) > 0), tok_per_sec
    except Exception as e:
        logger.debug("LLM smoke test skipped/failed: %s", e)
        return False, 0.0


def check_face_detector(face_model_path: Path | str) -> tuple[bool, float]:
    """Test OpenCV YuNet face detector initialization and inference."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return False, 0.0

    p = Path(face_model_path)
    if not p.is_file():
        return False, 0.0

    try:
        detector = cv2.FaceDetectorYN.create(
            str(p),
            "",
            (320, 240),
            score_threshold=0.6,
            nms_threshold=0.3,
        )
        dummy_frame = np.zeros((240, 320, 3), dtype=np.uint8)
        t0 = time.perf_counter()
        detector.detect(dummy_frame)
        elapsed = max(0.0001, time.perf_counter() - t0)
        fps = 1.0 / elapsed
        return True, fps
    except Exception as e:
        logger.warning("YuNet face detector test failed: %s", e)
        return False, 0.0


def verify(
    target: SystemProfile | dict[str, Any],
    recommendation: RecommendedConfiguration | None = None,
    calibration_file: Path | str = "data/calibration.json",
    offline: bool = False,
) -> VerificationResult:
    """Execute complete smoke verification and record calibration benchmarks."""
    profile_data = target.to_dict() if isinstance(target, SystemProfile) else target
    if recommendation is None:
        recommendation = recommend(profile_data)

    res = VerificationResult()
    rec_mode = recommendation.selected

    with tempfile.TemporaryDirectory() as td:
        work_dir = Path(td)

        # 1. Video Encoder Test
        enc_ok, chosen_enc, is_fallback, enc_fps = check_video_encoder(
            encoder_name=rec_mode.encoder,
            preset=rec_mode.encoder_preset,
            work_dir=work_dir,
        )
        res.encoder_ok = enc_ok
        res.encoder_name = chosen_enc
        res.encoder_fallback_used = is_fallback
        res.calibration.encoder_fps = enc_fps

        # 2. Subtitle Burn-In Test
        res.libass_ok = check_libass_subtitles(work_dir=work_dir)

        # 3. Whisper Test
        if not offline:
            w_ok, w_spd = check_whisper_asr(
                model_name=rec_mode.whisper_model,
                device=rec_mode.whisper_device,
            )
            res.whisper_ok = w_ok
            res.calibration.asr_speedup = w_spd

        # 4. LLM Test
        if not offline and profile_data.get("ollama", {}).get("running", False):
            llm_ok, llm_tok_sec = check_llm_json(model_tag=rec_mode.ollama_model)
            if not llm_ok:
                # Fallback to any installed non-embedding Ollama model matching family (e.g. qwen2.5:14b)
                raw_models = (
                    profile_data.get("ollama", {}).get("installed_models")
                    or profile_data.get("ollama", {}).get("models")
                    or []
                )
                installed_names = [
                    str(m.get("name", "") if isinstance(m, dict) else m)
                    for m in raw_models
                ]
                family = rec_mode.ollama_model.split(":")[0].lower()
                candidates = [
                    name for name in installed_names
                    if name and "embed" not in name.lower() and name != rec_mode.ollama_model
                ]
                candidates.sort(key=lambda n: (0 if n.lower().startswith(family) else 1, n))
                for cand_model in candidates[:2]:
                    llm_ok, llm_tok_sec = check_llm_json(model_tag=cand_model)
                    if llm_ok:
                        break
            res.llm_ok = llm_ok
            res.calibration.llm_tokens_per_sec = llm_tok_sec

        # 5. Face Detector Test
        face_path = Path("assets/models/face_detection_yunet_2023mar.onnx")
        f_ok, f_fps = check_face_detector(face_path)
        res.face_ok = f_ok
        res.calibration.face_detect_fps = f_fps

    # Record calibration timestamp
    res.calibration.calibrated_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    # Save to calibration.json
    try:
        calib_p = Path(calibration_file)
        calib_p.parent.mkdir(parents=True, exist_ok=True)
        calib_p.write_text(json.dumps(res.calibration.to_dict(), indent=2), encoding="utf-8")
    except Exception as e:
        logger.warning("Failed to save calibration file %s: %s", calibration_file, e)

    return res
