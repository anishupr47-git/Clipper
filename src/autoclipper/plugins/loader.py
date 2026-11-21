"""Dynamic plugin loader and registry for AutoClipper contributor extensions."""

import importlib.util
import inspect
import logging
from pathlib import Path
from typing import Any

from autoclipper.plugins.interfaces import (
    CaptionStylePlugin,
    EncoderBackend,
    ExporterPlugin,
    LLMBackend,
)

logger = logging.getLogger(__name__)


class PluginRegistry:
    """Central registry for all active AutoClipper plugins."""

    def __init__(self) -> None:
        self._llms: dict[str, LLMBackend] = {}
        self._encoders: dict[str, EncoderBackend] = {}
        self._caption_styles: dict[str, CaptionStylePlugin] = {}
        self._exporters: dict[str, ExporterPlugin] = {}

    def register(self, plugin: Any) -> bool:
        """Register a plugin instance based on the interface it implements."""
        registered = False
        if isinstance(plugin, LLMBackend):
            self._llms[plugin.name.lower()] = plugin
            registered = True
        if isinstance(plugin, EncoderBackend):
            self._encoders[plugin.name.lower()] = plugin
            registered = True
        if isinstance(plugin, CaptionStylePlugin):
            self._caption_styles[plugin.name.lower()] = plugin
            registered = True
        if isinstance(plugin, ExporterPlugin):
            self._exporters[plugin.name.lower()] = plugin
            registered = True
        return registered

    def get_llm(self, name: str) -> LLMBackend | None:
        """Retrieve registered LLM backend by name."""
        return self._llms.get(name.lower())

    def get_encoder(self, name: str) -> EncoderBackend | None:
        """Retrieve registered video encoder backend by name."""
        return self._encoders.get(name.lower())

    def get_caption_style(self, name: str) -> CaptionStylePlugin | None:
        """Retrieve registered caption style by name."""
        return self._caption_styles.get(name.lower())

    def get_exporter(self, name: str) -> ExporterPlugin | None:
        """Retrieve registered exporter plugin by name."""
        return self._exporters.get(name.lower())

    def list_plugins(self) -> dict[str, list[str]]:
        """List names of all registered plugins categorized by interface."""
        return {
            "llm": sorted(self._llms.keys()),
            "encoder": sorted(self._encoders.keys()),
            "caption_style": sorted(self._caption_styles.keys()),
            "exporter": sorted(self._exporters.keys()),
        }

    def clear(self) -> None:
        """Clear all registered plugins (primarily for test isolation)."""
        self._llms.clear()
        self._encoders.clear()
        self._caption_styles.clear()
        self._exporters.clear()


# Default global registry instance
_GLOBAL_REGISTRY = PluginRegistry()


def get_registry() -> PluginRegistry:
    """Return the global PluginRegistry singleton."""
    return _GLOBAL_REGISTRY


def load_plugins_from_directory(
    directory: Path | str,
    target_registry: PluginRegistry | None = None,
) -> int:
    """Discover and load external plugins from a directory without modifying core code.

    Scans the given directory for .py files, imports them dynamically,
    finds any concrete subclasses of the plugin interfaces, instantiates
    them, and registers them.

    Returns:
        Number of successfully registered plugins.
    """
    reg = target_registry or _GLOBAL_REGISTRY
    dir_path = Path(directory)
    if not dir_path.is_dir():
        logger.debug("Plugin directory %s does not exist; skipping scan", dir_path)
        return 0

    registered_count = 0
    plugin_interfaces = (LLMBackend, EncoderBackend, CaptionStylePlugin, ExporterPlugin)

    for py_file in sorted(dir_path.glob("*.py")):
        if py_file.name.startswith("__"):
            continue

        mod_name = f"autoclipper_plugin_{py_file.stem}"
        try:
            spec = importlib.util.spec_from_file_location(mod_name, py_file)
            if not spec or not spec.loader:
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            for _, obj in inspect.getmembers(module, inspect.isclass):
                # Ensure it's a subclass of an interface, but not the abstract interface itself
                if any(
                    issubclass(obj, iface) and obj is not iface
                    for iface in plugin_interfaces
                ):
                    try:
                        instance = obj()
                        if reg.register(instance):
                            registered_count += 1
                            logger.info("Loaded external plugin %s from %s", getattr(instance, "name", obj.__name__), py_file.name)
                    except Exception as e:
                        logger.warning("Failed to instantiate plugin class %s in %s: %s", obj.__name__, py_file.name, e)
        except Exception as err:
            logger.warning("Failed to load plugin module %s: %s", py_file, err)

    return registered_count
