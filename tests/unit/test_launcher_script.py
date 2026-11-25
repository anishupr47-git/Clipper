from pathlib import Path


def test_launch_bat_exists_and_anchors_directory():
    """Verify launch.bat exists and anchors directory on first line to prevent wrong %CD%."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    bat_path = repo_root / "launch.bat"
    assert bat_path.is_file(), f"Missing launch.bat at {bat_path}"

    lines = [line.strip() for line in bat_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lines[0] == "@echo off"
    assert lines[1] == 'cd /d "%~dp0"', "launch.bat must anchor current directory to prevent Desktop/System32 failures"


def test_launch_bat_security_explicit_host_binding():
    """Verify uvicorn explicitly binds 127.0.0.1 to enforce local security and block remote LAN exposure."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    content = (repo_root / "launch.bat").read_text(encoding="utf-8")

    assert "--host 127.0.0.1" in content, "uvicorn must explicitly bind to 127.0.0.1 per FIX_GEAR_SPEC_v2 security law"
    assert "0.0.0.0" not in content, "launch.bat must never bind to 0.0.0.0"


def test_launch_bat_readiness_poller_and_foreground_server():
    """Verify background readiness poller waits for HTTP 200 before opening browser."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    content = (repo_root / "launch.bat").read_text(encoding="utf-8")

    # Readiness poller present (reads & deletes one-time OTP, opens #otp= fragment)
    assert "Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/health'" in content
    assert "data\\.launch_otp" in content
    assert "http://127.0.0.1:8000/#otp=" in content
    assert "Start-Process" in content

    # Foreground uvicorn execution at end of script
    lines = content.splitlines()
    uvicorn_idx = None
    for i, line in enumerate(lines):
        if "uvicorn autoclipper.webapp:app" in line:
            uvicorn_idx = i
            break

    assert uvicorn_idx is not None, "uvicorn command missing in launch.bat"
    # Ensure uvicorn is not prefixed with 'start "" /B' (must run in foreground of console)
    assert not lines[uvicorn_idx].strip().startswith("start"), "uvicorn must run in foreground so closing window halts server"


def test_launch_bat_ollama_and_setup_wizard_wiring():
    """Verify launch.bat auto-starts Ollama daemon and runs First-Run setup wizard."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    content = (repo_root / "launch.bat").read_text(encoding="utf-8")

    assert "ollama serve" in content
    assert "http://127.0.0.1:11434/api/tags" in content
    assert "autoclipper.cli setup" in content, "launch.bat must invoke autoclipper.cli setup before webapp"


def test_launch_bat_port_collision_guard():
    """Verify port 8000 check opens browser immediately if AutoClipper is already running."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    content = (repo_root / "launch.bat").read_text(encoding="utf-8")

    assert "HEALTH_STATUS" in content
    assert 'if "!HEALTH_STATUS!"=="200"' in content
    assert "AutoClipper instance is already running on port 8000" in content
