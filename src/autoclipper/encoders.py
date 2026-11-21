"""Video Encoder Abstraction Layer for AutoClipper.

Defines unified interface for hardware-accelerated (NVENC, AMF, QSV, VideoToolbox)
and software (libx264) video encoding with automatic fallback and quality mapping.
Governed by V3_PLAN.md §4.2 and Phase 1B Task 1.8.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import tempfile
import time
from abc import ABC, abstractmethod
from enum import Enum
from pathlib import Path

from autoclipper.safety import run as safe_run

logger = logging.getLogger(__name__)


class EncoderQuality(str, Enum):
    FAST = "fast"
    BALANCED = "balanced"
    BEST = "best"


class BaseVideoEncoder(ABC):
    """Abstract base class for video encoders."""

    name: str = ""
    display_name: str = ""
    is_hardware: bool = False

    @abstractmethod
    def ffmpeg_args(self, quality: str = "balanced") -> list[str]:
        """Return FFmpeg video encoder arguments for the specified quality profile."""
        pass

    def available(self) -> bool:
        """Check if this encoder is available in the local FFmpeg installation."""
        try:
            res = subprocess.run(
                ["ffmpeg", "-nostdin", "-encoders"],
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
            return self.name in res.stdout
        except Exception:
            return False

    def smoke_test(self, timeout: int = 15) -> tuple[bool, str, float]:
        """Render a 1-second synthetic clip to verify encoder functionality and measure fps.

        Returns (success, message, fps).
        """
        with tempfile.TemporaryDirectory() as td:
            out_file = Path(td) / f"_smoke_{self.name}.mp4"
            enc_args = self.ffmpeg_args(quality="fast")
            cmd = [
                "ffmpeg",
                "-nostdin",
                "-f", "lavfi",
                "-i", "color=c=blue:s=1280x720:d=1:r=30",
                *enc_args,
                "-t", "1",
                "-y",
                str(out_file),
            ]
            t0 = time.perf_counter()
            proc = safe_run(cmd, timeout=timeout)
            elapsed = max(0.001, time.perf_counter() - t0)

            if proc.returncode == 0 and out_file.is_file():
                fps = 30.0 / elapsed
                return True, f"Encoder {self.name} operational ({fps:.1f} fps)", fps
            return False, f"Encoder {self.name} failed (exit {proc.returncode}): {proc.stderr[:200]}", 0.0


class NvencEncoder(BaseVideoEncoder):
    """NVIDIA NVENC hardware-accelerated H.264 video encoder."""

    name = "h264_nvenc"
    display_name = "NVIDIA NVENC"
    is_hardware = True

    def ffmpeg_args(self, quality: str = "balanced") -> list[str]:
        preset = "p4"
        if quality == "fast":
            preset = "p2"
        elif quality == "best":
            preset = "p6"

        return [
            "-c:v", "h264_nvenc",
            "-preset", preset,
            "-tune", "hq",
            "-profile:v", "high",
            "-pix_fmt", "yuv420p",
        ]


class AmfEncoder(BaseVideoEncoder):
    """AMD AMF hardware-accelerated H.264 video encoder."""

    name = "h264_amf"
    display_name = "AMD AMF"
    is_hardware = True

    def ffmpeg_args(self, quality: str = "balanced") -> list[str]:
        quality_map = {
            "fast": "speed",
            "balanced": "balanced",
            "best": "quality",
        }
        q_val = quality_map.get(quality, "balanced")
        return [
            "-c:v", "h264_amf",
            "-quality", q_val,
            "-pix_fmt", "nv12",
        ]


class QsvEncoder(BaseVideoEncoder):
    """Intel QuickSync (QSV) hardware-accelerated H.264 video encoder."""

    name = "h264_qsv"
    display_name = "Intel QuickSync"
    is_hardware = True

    def ffmpeg_args(self, quality: str = "balanced") -> list[str]:
        preset_map = {
            "fast": "veryfast",
            "balanced": "medium",
            "best": "slow",
        }
        preset = preset_map.get(quality, "medium")
        return [
            "-c:v", "h264_qsv",
            "-preset", preset,
            "-pix_fmt", "nv12",
        ]


class VideoToolboxEncoder(BaseVideoEncoder):
    """Apple Silicon VideoToolbox hardware-accelerated H.264 video encoder."""

    name = "h264_videotoolbox"
    display_name = "Apple VideoToolbox"
    is_hardware = True

    def ffmpeg_args(self, quality: str = "balanced") -> list[str]:
        bitrate_map = {
            "fast": "4500k",
            "balanced": "6000k",
            "best": "9000k",
        }
        b_val = bitrate_map.get(quality, "6000k")
        return [
            "-c:v", "h264_videotoolbox",
            "-b:v", b_val,
            "-pix_fmt", "yuv420p",
        ]


class Libx264Encoder(BaseVideoEncoder):
    """Software CPU-based H.264 video encoder (universal fallback)."""

    name = "libx264"
    display_name = "Software (libx264)"
    is_hardware = False

    def ffmpeg_args(self, quality: str = "balanced") -> list[str]:
        preset_map = {
            "fast": "ultrafast",
            "balanced": "veryfast",
            "best": "medium",
        }
        crf_map = {
            "fast": "23",
            "balanced": "18",
            "best": "17",
        }
        preset = preset_map.get(quality, "veryfast")
        crf = crf_map.get(quality, "18")
        return [
            "-c:v", "libx264",
            "-preset", preset,
            "-crf", crf,
            "-pix_fmt", "yuv420p",
        ]


ENCODER_CLASSES: dict[str, type[BaseVideoEncoder]] = {
    "h264_nvenc": NvencEncoder,
    "h264_amf": AmfEncoder,
    "h264_qsv": QsvEncoder,
    "h264_videotoolbox": VideoToolboxEncoder,
    "libx264": Libx264Encoder,
}


def get_encoder(name: str | None = None) -> BaseVideoEncoder:
    """Return requested encoder by name, or auto-detect best available hardware encoder.

    Falls back to Libx264Encoder if no hardware encoder is requested or available.
    """
    if name and name in ENCODER_CLASSES:
        return ENCODER_CLASSES[name]()

    # Auto-detection priority: NVENC -> VideoToolbox (Darwin) -> AMF -> QSV -> libx264
    priority_order: list[str] = []
    if sys.platform == "darwin":
        priority_order = ["h264_videotoolbox", "libx264"]
    else:
        priority_order = ["h264_nvenc", "h264_amf", "h264_qsv", "libx264"]

    for enc_name in priority_order:
        enc = ENCODER_CLASSES[enc_name]()
        if enc.available():
            return enc

    return Libx264Encoder()


def list_available_encoders() -> list[BaseVideoEncoder]:
    """Return list of all locally supported encoders."""
    available: list[BaseVideoEncoder] = []
    for cls in ENCODER_CLASSES.values():
        enc = cls()
        if enc.available():
            available.append(enc)
    return available
