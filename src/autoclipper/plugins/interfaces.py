"""Plugin interfaces for AutoClipper contributor architecture.

Defines the pluggable extension points:
- LLMBackend: Alternative local LLM runners (Ollama, llama.cpp, LM Studio, etc.)
- EncoderBackend: Video encoders (NVENC, AMF, QSV, VideoToolbox, libx264)
- CaptionStylePlugin: Custom subtitle ASS generators
- ExporterPlugin: Custom post-processing and publishing targets
"""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class LLMBackend(ABC):
    """Abstract interface for local LLM inference engines."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique identifier for this LLM backend."""
        ...

    @abstractmethod
    def available(self) -> bool:
        """Check if backend runtime and service are reachable."""
        ...

    @abstractmethod
    def generate(self, prompt: str, schema: dict[str, Any] | None = None) -> str:
        """Generate response text, optionally structured by a JSON schema."""
        ...


class EncoderBackend(ABC):
    """Abstract interface for video encoding backends."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique identifier for this encoder (e.g. 'nvenc', 'libx264')."""
        ...

    @abstractmethod
    def available(self) -> bool:
        """Check if this encoder is supported and detected on the host system."""
        ...

    @abstractmethod
    def ffmpeg_args(self, quality_profile: str = "balanced") -> list[str]:
        """Return FFmpeg CLI encoding argument list for the given quality profile."""
        ...


class CaptionStylePlugin(ABC):
    """Abstract interface for custom subtitle styling plugins."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique identifier for this caption style."""
        ...

    @abstractmethod
    def render_ass(
        self,
        words: list[dict[str, Any]],
        video_width: int,
        video_height: int,
    ) -> str:
        """Generate complete ASS subtitle script content for the provided words."""
        ...


class ExporterPlugin(ABC):
    """Abstract interface for packaging and export targets."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique identifier for this export plugin."""
        ...

    @abstractmethod
    def export(
        self,
        clip_path: Path,
        metadata: dict[str, Any],
        output_dir: Path,
    ) -> dict[str, Any]:
        """Execute packaging/export step and return result dictionary."""
        ...
