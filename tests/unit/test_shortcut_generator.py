import subprocess
from pathlib import Path

from typer.testing import CliRunner

from autoclipper.cli import app

runner = CliRunner()


def test_powershell_shortcut_script_syntax():
    """Verify scripts/install_shortcut.ps1 parses without syntax errors using PowerShell AST."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    ps_script = repo_root / "scripts" / "install_shortcut.ps1"
    assert ps_script.is_file(), f"Missing shortcut script at {ps_script}"

    # Use PowerShell parser to assert 0 syntax errors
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

    # Run script with custom target and custom output dir (to avoid touching user desktop)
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
    res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
    assert res.returncode == 0, f"Script failed:\n{res.stderr}\n{res.stdout}"
    assert "AutoClipper Shortcut Installer" in res.stdout

    # Assert .lnk file was generated in custom dir
    created_lnk = tmp_path / "AutoClipper.lnk"
    assert created_lnk.is_file(), f"Shortcut file not created at {created_lnk}"
    assert created_lnk.stat().st_size > 100, "Shortcut file is too small"


def test_cli_shortcut_command_help():
    """Verify autoclipper shortcut CLI options."""
    res = runner.invoke(app, ["shortcut", "--help"])
    assert res.exit_code == 0
    assert "--desktop" in res.stdout
    assert "--start-menu" in res.stdout


def test_cli_setup_command_help():
    """Verify autoclipper setup CLI options."""
    res = runner.invoke(app, ["setup", "--help"])
    assert res.exit_code == 0
    assert "--reconfigure" in res.stdout
    assert "--yes" in res.stdout
