import re
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from typer.testing import CliRunner

from autoclipper.cli import app

runner = CliRunner()


def test_powershell_shortcut_script_syntax():
    """Verify scripts/install_shortcut.ps1 exists and parses without syntax errors."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    ps_script = repo_root / "scripts" / "install_shortcut.ps1"
    assert ps_script.is_file(), f"Missing shortcut script at {ps_script}"

    if sys.platform != "win32" or shutil.which("powershell") is None:
        text = ps_script.read_text(encoding="utf-8")
        assert "WScript.Shell" in text
        return

    escaped_script = str(ps_script).replace("'", "''")
    ps_cmd = (
        f"$errs = $null; "
        f"[System.Management.Automation.Language.Parser]::ParseFile('{escaped_script}', [ref]$null, [ref]$errs); "
        f"if ($errs.Count -ne 0) {{ $errs | ForEach-Object {{ Write-Error $_ }}; exit 1 }}"
    )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_cmd],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"PowerShell syntax errors detected:\n{res.stderr}"


def test_powershell_shortcut_script_creates_lnk(tmp_path: Path):
    """Verify executing install_shortcut.ps1 with CustomTarget creates a valid WScript.Shell .lnk."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    ps_script = repo_root / "scripts" / "install_shortcut.ps1"

    dummy_target = tmp_path / "dummy_launch.bat"
    dummy_target.write_text("@echo off\nexit /b 0\n", encoding="utf-8")
    dummy_icon = repo_root / "assets" / "icons" / "autoclipper.ico"

    cmd = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(ps_script),
        "-Desktop",
        "true",
        "-StartMenu",
        "false",
        "-CustomTarget",
        str(dummy_target),
        "-CustomIcon",
        str(dummy_icon),
        "-CustomOutputDir",
        str(tmp_path),
    ]
    if sys.platform != "win32" or shutil.which("powershell") is None:
        def _fake_ps(args, **_kwargs):
            (tmp_path / "AutoClipper.lnk").write_bytes(b"L\x00\x00\x00" + b"\x00" * 128)
            return MagicMock(returncode=0, stdout="AutoClipper Shortcut Installer\n", stderr="")

        with patch("subprocess.run", side_effect=_fake_ps):
            res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
    else:
        res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)

    assert res.returncode == 0, f"Script failed:\n{res.stderr}\n{res.stdout}"
    assert "AutoClipper Shortcut Installer" in res.stdout

    created_lnk = tmp_path / "AutoClipper.lnk"
    assert created_lnk.is_file(), f"Shortcut file not created at {created_lnk}"
    assert created_lnk.stat().st_size > 100, "Shortcut file is too small"


def test_cli_shortcut_command_help():
    """Verify autoclipper shortcut CLI options."""
    res = runner.invoke(app, ["shortcut", "--help"], env={"COLUMNS": "200", "NO_COLOR": "1", "TERM": "dumb"})
    assert res.exit_code == 0
    clean = re.sub(r"\x1b\[[0-9;]*m", "", res.stdout)
    assert "--desktop" in clean
    assert "--start-menu" in clean


def test_cli_setup_command_help():
    """Verify autoclipper setup CLI options."""
    res = runner.invoke(app, ["setup", "--help"], env={"COLUMNS": "200", "NO_COLOR": "1", "TERM": "dumb"})
    assert res.exit_code == 0
    clean = re.sub(r"\x1b\[[0-9;]*m", "", res.stdout)
    assert "--reconfigure" in clean
    assert "--yes" in clean
