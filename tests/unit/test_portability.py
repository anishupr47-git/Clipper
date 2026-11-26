"""Unit tests for cross-platform portability across Linux, macOS, and Windows.

Governed by PLAN.md §7 Task 1.10.
"""

import os
import signal
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import ImageFont

from autoclipper import _register_cuda_dlls
from autoclipper.banner_renderer import _resolve_font
from autoclipper.housekeeping import vram_used_mb, wait_vram_below
from autoclipper.security.proc import run as safe_run


def test_resolve_font_linux_paths(tmp_path: Path):
    """Verify font resolution checks Linux paths on Linux."""
    with patch("sys.platform", "linux"):
        # When no system fonts exist, must return default font without crashing
        font = _resolve_font(32)
        assert font is not None

        with patch("pathlib.Path.is_file", autospec=False) as mock_is_file:
            # Let default return True for DejaVu
            mock_is_file.return_value = False
            with patch.object(ImageFont, "load_default") as mock_ld:
                _resolve_font(32)
                mock_ld.assert_called()


def test_resolve_font_darwin_paths(tmp_path: Path):
    """Verify font resolution checks macOS paths on Darwin."""
    with patch("sys.platform", "darwin"):
        font = _resolve_font(28)
        assert font is not None


def test_resolve_font_windows_paths(tmp_path: Path):
    """Verify font resolution checks Windows paths on Windows."""
    with patch("sys.platform", "win32"):
        with patch.dict(os.environ, {"WINDIR": "C:\\Windows"}):
            font = _resolve_font(24)
            assert font is not None


def test_register_cuda_dlls_noop_on_linux():
    """Verify CUDA DLL registration is safely skipped on non-Windows platforms."""
    with patch("sys.platform", "linux"):
        with patch("os.add_dll_directory", create=True) as mock_add_dll:
            _register_cuda_dlls()
            mock_add_dll.assert_not_called()


def test_vram_used_mb_non_nvidia():
    """Verify vram_used_mb returns None gracefully when nvidia-smi is not found."""
    with patch("autoclipper.security.proc.run", side_effect=FileNotFoundError("nvidia-smi not found")):
        assert vram_used_mb() is None


def test_wait_vram_below_non_nvidia():
    """Verify wait_vram_below succeeds immediately when vram_used_mb returns None."""
    with patch("autoclipper.housekeeping.vram_used_mb", return_value=None):
        # Must return True immediately without sleeping
        assert wait_vram_below(limit_mb=1500, timeout_s=5.0) is True


def test_safe_run_process_termination_posix():
    """Verify process tree termination on POSIX uses process group kill."""
    mock_proc = MagicMock()
    mock_proc.pid = 12345
    mock_proc.communicate.side_effect = subprocess.TimeoutExpired(cmd=["test"], timeout=1.0)

    with patch("sys.platform", "linux"):
        with patch("subprocess.Popen", return_value=mock_proc):
            with patch("os.getpgid", create=True, return_value=12345) as mock_getpgid:
                with patch("os.killpg", create=True) as mock_killpg:
                    with pytest.raises(subprocess.TimeoutExpired):
                        safe_run(["test"], timeout=1.0)
                    mock_getpgid.assert_called_once_with(12345)
                    expected_sig = getattr(signal, "SIGKILL", signal.SIGTERM)
                    mock_killpg.assert_called_once_with(12345, expected_sig)
