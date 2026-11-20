"""AutoClipper: Local-only, privacy-first vertical clipping pipeline."""

import os
import sys
from pathlib import Path

__version__ = "0.1.0"


def _register_cuda_dlls() -> None:
    """Register site-packages/nvidia/*/bin directories on Windows for CUDA / CTranslate2."""
    if sys.platform != "win32":
        return
    # Find site-packages directory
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
                    except Exception:
                        pass
                    os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


_register_cuda_dlls()
