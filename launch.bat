@echo off
cd /d "%~dp0"
setlocal enabledelayedexpansion
title AutoClipper — Sovereign Studio

echo ==================================================================
echo             AUTOCLIPPER — SOVEREIGN STUDIO LAUNCHER                
echo ==================================================================

:: ---------------------------------------------------------------------
:: 1. Virtual Environment & Python Detection
:: ---------------------------------------------------------------------
echo [1/4] Checking Python environment...

set "PYTHON_EXE="
if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
    echo   [OK] Active virtual environment detected (.venv)
) else (
    where py >nul 2>nul
    if !errorlevel! equ 0 (
        set "SYSTEM_PY=py -3.12"
    ) else (
        where python >nul 2>nul
        if !errorlevel! equ 0 (
            set "SYSTEM_PY=python"
        ) else (
            echo   [ERROR] Python is not installed or not in PATH!
            echo   Would you like to install Python 3.12 automatically via winget?
            set /p INSTALL_PY="  Install Python 3.12 now? [Y/n]: "
            if /i "!INSTALL_PY!"=="n" (
                echo   Please install Python 3.11 or 3.12 from https://www.python.org/downloads/
                pause
                exit /b 1
            )
            winget install -e --id Python.Python.3.12 --scope currentuser
            set "SYSTEM_PY=python"
        )
    )

    echo   [WARN] No .venv found; bootstrapping fresh virtual environment...
    !SYSTEM_PY! -m venv .venv
    if not exist ".venv\Scripts\python.exe" (
        echo   [ERROR] Failed to create .venv virtual environment.
        pause
        exit /b 1
    )
    set "PYTHON_EXE=.venv\Scripts\python.exe"
    echo   [OK] Installing AutoClipper package into .venv...
    .venv\Scripts\pip install -e . --quiet
)

:: ---------------------------------------------------------------------
:: 2. Ollama Service Verification & Daemon Auto-Start
:: ---------------------------------------------------------------------
echo.
echo [2/4] Verifying Ollama service...

curl -s http://127.0.0.1:11434/api/tags >nul 2>nul
if %errorlevel% neq 0 (
    echo   [INFO] Ollama is not responding on 127.0.0.1:11434. Checking executable...
    where ollama >nul 2>nul
    if %errorlevel% neq 0 (
        if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" (
            set "PATH=%LOCALAPPDATA%\Programs\Ollama;%PATH%"
        ) else (
            echo   [WARN] Ollama executable not found on system!
            set /p INSTALL_OLLAMA="  Install Ollama now via winget? [Y/n]: "
            if /i not "!INSTALL_OLLAMA!"=="n" (
                winget install -e --id Ollama.Ollama
                if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" (
                    set "PATH=%LOCALAPPDATA%\Programs\Ollama;%PATH%"
                )
            )
        )
    )

    where ollama >nul 2>nul
    if %errorlevel% equ 0 (
        echo   [INFO] Starting background Ollama daemon...
        start "" /B ollama serve
        for /l %%i in (1,1,10) do (
            timeout /t 1 /nobreak >nul
            curl -s http://127.0.0.1:11434/api/tags >nul 2>nul
            if !errorlevel! equ 0 (
                echo   [OK] Ollama service connected successfully.
                goto ollama_ready
            )
        )
        echo   [WARN] Ollama daemon started but not yet responding. Proceeding...
    ) else (
        echo   [WARN] Ollama not available. AutoClipper will start, but LLM features will require Ollama.
    )
) else (
    echo   [OK] Ollama is running and responding.
)
:ollama_ready

:: ---------------------------------------------------------------------
:: 3. First-Run Diagnostic Wizard & Hardware Calibration
:: ---------------------------------------------------------------------
echo.
echo [3/4] Running system pre-flight doctor and calibration check...
"%PYTHON_EXE%" -m autoclipper.cli doctor
"%PYTHON_EXE%" -m autoclipper.cli setup
if %errorlevel% neq 0 (
    echo   [WARN] Setup reported a warning or manual skip. Proceeding to launch...
)

:: ---------------------------------------------------------------------
:: 4. Port 8000 Collision Guard & Web Studio Launch
:: ---------------------------------------------------------------------
echo.
echo [4/4] Starting AutoClipper Web Studio...

:: Check if AutoClipper is already running on port 8000
for /f "tokens=*" %%a in ('powershell -NoProfile -Command "try { (Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/health' -UseBasicParsing -TimeoutSec 1).StatusCode } catch { 0 }"') do set "HEALTH_STATUS=%%a"

if "!HEALTH_STATUS!"=="200" (
    echo   [OK] AutoClipper instance is already running on port 8000.
    echo   Opening studio in default browser...
    start http://127.0.0.1:8000
    exit /b 0
)

:: Spawn background readiness poller to launch browser once HTTP 200 is live
start "" /B powershell -NoProfile -Command "for ($i=0; $i -lt 40; $i++) { try { $res = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/health' -UseBasicParsing -TimeoutSec 1; if ($res.StatusCode -eq 200) { Start-Process 'http://127.0.0.1:8000'; break } } catch {}; Start-Sleep -Milliseconds 500 }"

echo   AutoClipper studio running on http://127.0.0.1:8000 (Close this window to stop server)
echo.

:: Foreground uvicorn execution with explicit --host 127.0.0.1 binding
"%PYTHON_EXE%" -m uvicorn autoclipper.webapp:app --host 127.0.0.1 --port 8000

if %errorlevel% neq 0 (
    echo.
    echo [ERROR] AutoClipper server terminated unexpectedly.
    pause
)
