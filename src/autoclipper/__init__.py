"""AutoClipper: Local-only, privacy-first vertical clipping pipeline."""

import os
import sys
from pathlib import Path

__version__ = "1.0.0-rc1"


def _register_cuda_dlls() -> None:
    """Register site-packages/nvidia/*/bin directories on Windows for CUDA / CTranslate2."""
    if sys.platform != "win32":
        return
    candidates = [
        Path(sys.executable).parent.parent / "Lib" / "site-packages",
        Path(sys.executable).parent / "Lib" / "site-packages",
    ]
    for sp in candidates:
        nvidia_dir = sp / "nvidia"
        if nvidia_dir.is_dir():
            for bin_dir in nvidia_dir.glob("*/bin"):
                if bin_dir.is_dir():
                    try:
                        os.add_dll_directory(str(bin_dir))
                    except OSError:
                        pass
                    b_str = str(bin_dir)
                    cur_path = os.environ.get("PATH", "")
                    if b_str not in cur_path.split(os.pathsep):
                        os.environ["PATH"] = f"{b_str}{os.pathsep}{cur_path}" if cur_path else b_str


_register_cuda_dlls()


def __getattr__(name: str):
    """Lazily resolve autoclipper submodules as package attributes (PEP 562)."""
    import importlib

    try:
        mod = importlib.import_module(f"{__name__}.{name}")
    except ModuleNotFoundError as exc:
        if exc.name == f"{__name__}.{name}":
            raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from exc
        raise
    globals()[name] = mod
    return mod
