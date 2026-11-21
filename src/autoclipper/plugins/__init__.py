"""AutoClipper contributor plugin system."""

from autoclipper.plugins.builtins import (
    KaraokeCaptionPlugin,
    Libx264EncoderPlugin,
    NvencEncoderPlugin,
    OllamaLLMPlugin,
    StandardFolderExporterPlugin,
    register_builtins,
)
from autoclipper.plugins.interfaces import (
    CaptionStylePlugin,
    EncoderBackend,
    ExporterPlugin,
    LLMBackend,
)
from autoclipper.plugins.loader import (
    PluginRegistry,
    get_registry,
    load_plugins_from_directory,
)

__all__ = [
    "LLMBackend",
    "EncoderBackend",
    "CaptionStylePlugin",
    "ExporterPlugin",
    "PluginRegistry",
    "get_registry",
    "load_plugins_from_directory",
    "register_builtins",
    "OllamaLLMPlugin",
    "NvencEncoderPlugin",
    "Libx264EncoderPlugin",
    "KaraokeCaptionPlugin",
    "StandardFolderExporterPlugin",
]
