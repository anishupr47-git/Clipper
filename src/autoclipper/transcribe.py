"""Transcribe module for AutoClipper.

Performs batched Faster-Whisper ASR with word-level timestamps.
Executes in an isolated spawned child process for 100% deterministic VRAM release.
Governed by PLAN.md §6.5, MODULES.md §2.9, and FIX.md A1.
"""

import logging
from pathlib import Path
from typing import Any

from autoclipper.cache import compute_cache_key, get_cache, set_cache
from autoclipper.config import Config
from autoclipper.housekeeping import run_isolated
from autoclipper.models import Word

logger = logging.getLogger(__name__)

# PyAV >= 14 compatibility shim for faster-whisper (removes metadata_errors kwarg)
try:
    import av
    if hasattr(av, "open"):
        _orig_av_open = av.open

        def _safe_av_open(*a: Any, **kw: Any) -> Any:
            kw.pop("metadata_errors", None)
            return _orig_av_open(*a, **kw)

        av.open = _safe_av_open
except ImportError:
    pass


def merge_ranges(ranges: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Merge overlapping or adjacent time ranges."""
    if not ranges:
        return []

    sorted_ranges = sorted(ranges, key=lambda r: r[0])
    merged: list[tuple[float, float]] = [sorted_ranges[0]]

    for current in sorted_ranges[1:]:
        prev_start, prev_end = merged[-1]
        cur_start, cur_end = current
        if cur_start <= prev_end:
            # Overlap or contiguous: merge
            merged[-1] = (prev_start, max(prev_end, cur_end))
        else:
            merged.append(current)

    return merged


def clean_words(raw_words: list[dict[str, Any]], offset_s: float = 0.0) -> list[Word]:
    """Sort words chronologically, clamp zero/negative durations, and add range offset."""
    cleaned: list[Word] = []
    for item in raw_words:
        w = str(item.get("w", "")).strip()
        if not w:
            continue
        s = float(item.get("s", 0.0)) + offset_s
        e = float(item.get("e", 0.0)) + offset_s
        if e < s:
            e = s  # clamp zero duration
        cleaned.append(Word(w=w, s=s, e=e))

    # Enforce strictly monotonic ordering by start time
    cleaned.sort(key=lambda item: item.s)
    return cleaned


def _transcribe_worker(kwargs: dict[str, Any]) -> list[dict[str, Any]]:
    """Top-level picklable worker function executed inside spawned child process."""
    try:
        import av
        if hasattr(av, "open"):
            _orig = av.open

            def _patched_open(*a: Any, **kw: Any) -> Any:
                kw.pop("metadata_errors", None)
                return _orig(*a, **kw)

            av.open = _patched_open
    except ImportError:
        pass

    import autoclipper
    if hasattr(autoclipper, "_register_cuda_dlls"):
        autoclipper._register_cuda_dlls()

    import ctranslate2
    from faster_whisper import WhisperModel

    source_path = kwargs["source_path"]
    model_name = kwargs.get("model_name", "large-v3-turbo")
    language = kwargs.get("language", "en")
    ranges = kwargs.get("ranges")

    req_device = kwargs.get("device", "auto")
    if req_device in ("cuda", "cpu"):
        device = req_device
    else:
        cuda_count = ctranslate2.get_cuda_device_count()
        device = "cuda" if cuda_count > 0 else "cpu"

    req_compute = kwargs.get("compute_type", "auto")
    if req_compute and req_compute != "auto":
        compute_type = req_compute
    else:
        compute_type = "float16" if device == "cuda" else "int8"

    def _run_model(target_media: str) -> list[Any]:
        try:
            model = WhisperModel(model_name, device=device, compute_type=compute_type)
            segs, _ = model.transcribe(
                target_media,
                language=language,
                word_timestamps=True,
                vad_filter=True,
            )
            return list(segs)
        except Exception as exc:
            if device == "cuda":
                logger.warning("CUDA transcription failed (%s), falling back to CPU int8", exc)
                model = WhisperModel(model_name, device="cpu", compute_type="int8")
                segs, _ = model.transcribe(
                    target_media,
                    language=language,
                    word_timestamps=True,
                    vad_filter=True,
                )
                return list(segs)
            raise

    extracted_words: list[dict[str, Any]] = []
    if ranges:
        import tempfile

        from autoclipper.security.proc import run as safe_run

        with tempfile.TemporaryDirectory(prefix="clipper_tr_") as tmpdir:
            for idx, (r_start, r_end) in enumerate(ranges):
                dur = max(0.1, float(r_end) - float(r_start))
                wav_path = Path(tmpdir) / f"slice_{idx}.wav"
                cmd = [
                    "ffmpeg",
                    "-y",
                    "-ss", f"{float(r_start):.3f}",
                    "-i", str(source_path),
                    "-t", f"{dur:.3f}",
                    "-vn",
                    "-ac", "1",
                    "-ar", "16000",
                    str(wav_path),
                ]
                res = safe_run(cmd, timeout=300)
                if res.returncode != 0 or not wav_path.is_file():
                    continue
                for seg in _run_model(str(wav_path)):
                    if seg.words:
                        for w in seg.words:
                            extracted_words.append({
                                "w": w.word.strip(),
                                "s": float(w.start) + float(r_start),
                                "e": float(w.end) + float(r_start),
                            })
    else:
        for seg in _run_model(str(source_path)):
            if seg.words:
                for w in seg.words:
                    extracted_words.append({
                        "w": w.word.strip(),
                        "s": float(w.start),
                        "e": float(w.end),
                    })

    return extracted_words


def transcribe(
    source_path: Path,
    work_dir: Path,
    cfg: Config,
    ranges: list[tuple[float, float]] | None = None,
) -> list[Word]:
    """Transcribe video audio to word timestamps using isolated faster-whisper worker."""
    source_p = Path(source_path).resolve()
    work_p = Path(work_dir).resolve()

    # Merkle cache key
    merged_ranges = merge_ranges(ranges) if ranges else None
    cache_key = compute_cache_key(
        stage_name="transcribe",
        stage_version="1.0",
        schema_version=cfg.SCHEMA_VERSION,
        upstream_keys=[source_p.name],
        config_subset={
            "model": cfg.whisper_model,
            "language": cfg.language,
            "ranges": merged_ranges,
        },
    )

    cached_data = get_cache(work_p, "transcribe", cache_key)
    if cached_data is not None and "words" in cached_data:
        return [Word(**w) for w in cached_data["words"]]

    # Run in isolated spawned process
    worker_args = {
        "source_path": str(source_p),
        "model_name": cfg.whisper_model,
        "language": cfg.language,
        "ranges": merged_ranges,
        "device": getattr(cfg, "whisper_device", "auto"),
        "compute_type": getattr(cfg, "whisper_compute_type", "auto"),
    }

    raw_words = run_isolated(_transcribe_worker, worker_args)

    # Offsets are already mapped back to source timeline inside _transcribe_worker
    words = clean_words(raw_words, offset_s=0.0)

    # Cache output
    set_cache(
        work_p,
        "transcribe",
        cache_key,
        {"words": [w.model_dump() for w in words]},
    )

    return words
