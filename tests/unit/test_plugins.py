"""Unit tests for AutoClipper contributor plugin system (Task 5.1)."""

import textwrap
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from autoclipper.plugins import (
    CaptionStylePlugin,
    EncoderBackend,
    ExporterPlugin,
    LLMBackend,
    PluginRegistry,
    get_registry,
    load_plugins_from_directory,
    register_builtins,
)


def test_registry_registration_and_retrieval():
    """Verify manual registration and case-insensitive retrieval."""
    reg = PluginRegistry()

    class DummyLLM(LLMBackend):
        @property
        def name(self) -> str:
            return "TestLLM"
        def available(self) -> bool:
            return True
        def generate(self, prompt, schema=None):
            return "mocked"

    class DummyEncoder(EncoderBackend):
        @property
        def name(self) -> str:
            return "TestEnc"
        def available(self) -> bool:
            return True
        def ffmpeg_args(self, quality_profile="balanced"):
            return ["-c:v", "test"]

    llm = DummyLLM()
    enc = DummyEncoder()
    assert reg.register(llm) is True
    assert reg.register(enc) is True
    assert reg.register("NotAPlugin") is False

    assert reg.get_llm("testllm") is llm
    assert reg.get_llm("TESTLLM") is llm
    assert reg.get_encoder("testenc") is enc
    assert reg.get_caption_style("nonexistent") is None

    plugins = reg.list_plugins()
    assert "testllm" in plugins["llm"]
    assert "testenc" in plugins["encoder"]


def test_builtins_registration():
    """Verify built-in plugins register properly into a registry."""
    reg = PluginRegistry()
    register_builtins(reg)
    plugins = reg.list_plugins()

    assert "ollama" in plugins["llm"]
    assert "h264_nvenc" in plugins["encoder"]
    assert "libx264" in plugins["encoder"]
    assert "karaoke" in plugins["caption_style"]
    assert "folder" in plugins["exporter"]

    ollama = reg.get_llm("ollama")
    assert ollama is not None
    assert ollama.name == "ollama"

    libx264 = reg.get_encoder("libx264")
    assert libx264 is not None
    assert libx264.available() is True
    assert "-c:v" in libx264.ffmpeg_args("fast")


def test_load_external_plugins_from_directory(tmp_path: Path):
    """Verify loading plugins from an external directory without editing core code."""
    external_plugin_code = textwrap.dedent("""
        from pathlib import Path
        from autoclipper.plugins.interfaces import CaptionStylePlugin, LLMBackend

        class CustomNeonCaptionPlugin(CaptionStylePlugin):
            @property
            def name(self) -> str:
                return "custom_neon"

            def render_ass(self, words, video_width, video_height) -> str:
                return f"[Script Info]\\nTitle: Custom Neon {video_width}x{video_height}"

        class MockLlamaCppPlugin(LLMBackend):
            @property
            def name(self) -> str:
                return "llama_cpp"

            def available(self) -> bool:
                return True

            def generate(self, prompt, schema=None) -> str:
                return '{"status": "ok"}'
    """)

    plugin_file = tmp_path / "my_external_plugin.py"
    plugin_file.write_text(external_plugin_code, encoding="utf-8")

    reg = PluginRegistry()
    count = load_plugins_from_directory(tmp_path, target_registry=reg)

    assert count == 2
    neon = reg.get_caption_style("custom_neon")
    assert neon is not None
    ass_text = neon.render_ass([], 1080, 1920)
    assert "Custom Neon 1080x1920" in ass_text

    llama = reg.get_llm("llama_cpp")
    assert llama is not None
    assert llama.available() is True
    assert llama.generate("hello") == '{"status": "ok"}'


def test_load_plugins_from_invalid_dir():
    """Verify loader gracefully handles missing directories."""
    reg = PluginRegistry()
    count = load_plugins_from_directory(Path("non/existent/dir/path/123"), target_registry=reg)
    assert count == 0
