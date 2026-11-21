"""Built-in plugin implementations for AutoClipper core capabilities."""

from pathlib import Path
from typing import Any

from autoclipper.plugins.interfaces import (
    CaptionStylePlugin,
    EncoderBackend,
    ExporterPlugin,
    LLMBackend,
)
from autoclipper.plugins.loader import PluginRegistry, get_registry


class OllamaLLMPlugin(LLMBackend):
    """Default local LLM backend powered by Ollama."""

    def __init__(self, host: str = "http://127.0.0.1:11434", model: str = "qwen2.5:14b", timeout_s: float = 300.0) -> None:
        self._host = host
        self._model = model
        self._timeout_s = timeout_s

    @property
    def name(self) -> str:
        return "ollama"

    def available(self) -> bool:
        import httpx
        try:
            r = httpx.get(f"{self._host}/api/tags", timeout=3.0)
            return r.status_code == 200
        except Exception:
            return False

    def generate(self, prompt: str, schema: dict[str, Any] | None = None) -> str:
        from autoclipper.llm import OllamaLLM
        client = OllamaLLM(host=self._host, model=self._model, timeout_s=self._timeout_s)
        return client.generate(prompt=prompt, json_schema=schema)


class NvencEncoderPlugin(EncoderBackend):
    """Hardware-accelerated NVIDIA NVENC video encoder."""

    @property
    def name(self) -> str:
        return "h264_nvenc"

    def available(self) -> bool:
        import subprocess
        try:
            res = subprocess.run(
                ["ffmpeg", "-hide_banner", "-encoders"],
                capture_output=True,
                text=True,
                timeout=5.0,
            )
            return "h264_nvenc" in res.stdout
        except Exception:
            return False

    def ffmpeg_args(self, quality_profile: str = "balanced") -> list[str]:
        preset = "p4" if quality_profile == "fast" else "p6"
        return [
            "-c:v", "h264_nvenc",
            "-preset", preset,
            "-tune", "hq",
            "-rc", "vbr",
            "-cq", "23",
            "-b:v", "0",
        ]


class Libx264EncoderPlugin(EncoderBackend):
    """Software CPU video encoder fallback."""

    @property
    def name(self) -> str:
        return "libx264"

    def available(self) -> bool:
        return True

    def ffmpeg_args(self, quality_profile: str = "balanced") -> list[str]:
        preset = "veryfast" if quality_profile == "fast" else "medium"
        return [
            "-c:v", "libx264",
            "-preset", preset,
            "-crf", "22",
            "-pix_fmt", "yuv420p",
        ]


class KaraokeCaptionPlugin(CaptionStylePlugin):
    """Word-by-word karaoke highlight subtitle style."""

    @property
    def name(self) -> str:
        return "karaoke"

    def render_ass(
        self,
        words: list[dict[str, Any]],
        video_width: int,
        video_height: int,
    ) -> str:
        from autoclipper.subtitles import generate_karaoke_ass
        return generate_karaoke_ass(
            timed_words=words,
            video_width=video_width,
            video_height=video_height,
        )


class StandardFolderExporterPlugin(ExporterPlugin):
    """Standard filesystem package exporter."""

    @property
    def name(self) -> str:
        return "folder"

    def export(
        self,
        clip_path: Path,
        metadata: dict[str, Any],
        output_dir: Path,
    ) -> dict[str, Any]:
        output_dir.mkdir(parents=True, exist_ok=True)
        return {
            "status": "exported",
            "destination": str(output_dir),
            "clip": str(clip_path),
            "metadata_keys": list(metadata.keys()),
        }


def register_builtins(registry: PluginRegistry | None = None) -> None:
    """Register all built-in plugins into the target registry."""
    reg = registry or get_registry()
    reg.register(OllamaLLMPlugin())
    reg.register(NvencEncoderPlugin())
    reg.register(Libx264EncoderPlugin())
    reg.register(KaraokeCaptionPlugin())
    reg.register(StandardFolderExporterPlugin())
