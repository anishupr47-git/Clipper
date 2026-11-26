"""Shared audio window extraction and per-source caching (Phase 5.3)."""
from __future__ import annotations

import logging
import threading
from pathlib import Path

import numpy as np

from autoclipper.security.proc import run as safe_run

logger = logging.getLogger(__name__)

_CACHE_LOCK = threading.Lock()
_AUDIO_WINDOW_CACHE: dict[tuple[str, float, float, int], np.ndarray] = {}
_MAX_CACHE_ENTRIES = 256


def clear_audio_cache() -> None:
    """Clear the in-memory decoded audio window cache."""
    with _CACHE_LOCK:
        _AUDIO_WINDOW_CACHE.clear()


def extract_audio_window(
    source: Path,
    start_s: float,
    end_s: float,
    sample_rate: int = 16000,
) -> np.ndarray:
    """Decode [start_s, end_s] mono PCM float64 samples via ffmpeg once per window."""
    resolved = str(Path(source).resolve())
    s_key = round(float(start_s), 3)
    e_key = round(float(end_s), 3)
    sr = int(sample_rate)
    cache_key = (resolved, s_key, e_key, sr)

    with _CACHE_LOCK:
        cached = _AUDIO_WINDOW_CACHE.get(cache_key)
        if cached is not None:
            return cached

    dur = max(0.1, float(end_s) - float(start_s))
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-ss", f"{float(start_s):.2f}",
        "-i", str(source),
        "-t", f"{dur:.2f}",
        "-f", "s16le",
        "-ac", "1",
        "-ar", str(sr),
        "-",
    ]
    data = np.array([], dtype=np.float64)
    try:
        res = safe_run(cmd, timeout=30, text=False)
        if res.returncode == 0 and res.stdout:
            data = np.frombuffer(res.stdout, dtype=np.int16).astype(np.float64)
    except Exception as exc:
        logger.debug("Audio window extraction failed for %s: %s", source, exc)

    with _CACHE_LOCK:
        if len(_AUDIO_WINDOW_CACHE) >= _MAX_CACHE_ENTRIES:
            _AUDIO_WINDOW_CACHE.clear()
        _AUDIO_WINDOW_CACHE[cache_key] = data

    return data

