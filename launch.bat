@echo off
cd /d "%~dp0"
setlocal enabledelayedexpansion
title AutoClipper - Sovereign Studio

if exist ".git" (
    where git >nul 2>nul
    if !errorlevel! equ 0 git config core.hooksPath .githooks >nul 2>nul
)

echo ==================================================================
echo             AUTOCLIPPER - SOVEREIGN STUDIO LAUNCHER
echo ==================================================================

:: ---------------------------------------------------------------------
:: 1. Virtual Environment & Python Detection
:: ---------------------------------------------------------------------
echo [1/4] Checking Python environment...

set "PYTHON_EXE="
if exist ".venv\Scripts\python.exe" goto py_venv_ready

where py >nul 2>nul
if !errorlevel! equ 0 goto py_found_launcher

where python >nul 2>nul
if !errorlevel! equ 0 goto py_found_python

echo   [ERROR] Python is not installed or not in PATH!
echo   Would you like to install Python 3.12 automatically via winget?
set /p INSTALL_PY="  Install Python 3.12 now? [Y/n]: "
if /i "!INSTALL_PY!"=="n" goto py_missing_exit
winget install -e --id Python.Python.3.12 --scope currentuser
set "SYSTEM_PY=python"
goto py_create_venv

:py_missing_exit
echo   Please install Python 3.11 or 3.12 from https://www.python.org/downloads/
pause
exit /b 1

:py_found_launcher
set "SYSTEM_PY=py -3.12"
goto py_create_venv

:py_found_python
set "SYSTEM_PY=python"
goto py_create_venv

:py_create_venv
echo   [WARN] No .venv found; bootstrapping fresh virtual environment...
!SYSTEM_PY! -m venv .venv
if not exist ".venv\Scripts\python.exe" goto py_venv_failed
set "PYTHON_EXE=.venv\Scripts\python.exe"
echo   [OK] Installing AutoClipper package into .venv...
.venv\Scripts\pip install -e . --quiet
goto py_done

:py_venv_failed
echo   [ERROR] Failed to create .venv virtual environment.
pause
exit /b 1

:py_venv_ready
set "PYTHON_EXE=.venv\Scripts\python.exe"
echo   [OK] Active virtual environment detected (.venv)

:py_done

:: ---------------------------------------------------------------------
:: 2. Ollama Service Verification & Daemon Auto-Start
:: ---------------------------------------------------------------------
echo.
echo [2/4] Verifying Ollama service...

curl -s http://127.0.0.1:11434/api/tags >nul 2>nul
if !errorlevel! equ 0 goto ollama_already_running

echo   [INFO] Ollama is not responding on 127.0.0.1:11434. Checking executable...
where ollama >nul 2>nul
if !errorlevel! equ 0 goto ollama_start_daemon

if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" goto ollama_add_path

echo   [WARN] Ollama executable not found on system!
set /p INSTALL_OLLAMA="  Install Ollama now via winget? [Y/n]: "
if /i "!INSTALL_OLLAMA!"=="n" goto ollama_check_start
winget install -e --id Ollama.Ollama
if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "PATH=%LOCALAPPDATA%\Programs\Ollama;%PATH%"
goto ollama_check_start

:ollama_add_path
set "PATH=%LOCALAPPDATA%\Programs\Ollama;%PATH%"

:ollama_check_start
where ollama >nul 2>nul
if !errorlevel! neq 0 goto ollama_not_available

:ollama_start_daemon
echo   [INFO] Starting background Ollama daemon...
start "" /B ollama serve
for /l %%i in (1,1,10) do (
    timeout /t 1 /nobreak >nul
    curl -s http://127.0.0.1:11434/api/tags >nul 2>nul
    if !errorlevel! equ 0 goto ollama_connected
)
echo   [WARN] Ollama daemon started but not yet responding. Proceeding...
goto ollama_ready

:ollama_connected
echo   [OK] Ollama service connected successfully.
goto ollama_ready

:ollama_not_available
echo   [WARN] Ollama not available. AutoClipper will start, but LLM features will require Ollama.
goto ollama_ready

:ollama_already_running
echo   [OK] Ollama is running and responding.

:ollama_ready

:: ---------------------------------------------------------------------
:: 3. First-Run Diagnostic Wizard & Hardware Calibration
:: ---------------------------------------------------------------------
echo.
echo [3/4] Running system pre-flight doctor and calibration check...
"%PYTHON_EXE%" -m autoclipper.cli doctor
"%PYTHON_EXE%" -m autoclipper.cli setup
if !errorlevel! neq 0 echo   [WARN] Setup reported a warning or manual skip. Proceeding to launch...

:: ---------------------------------------------------------------------
:: 4. Port 8000 Collision Guard & Web Studio Launch
:: ---------------------------------------------------------------------
echo.
echo [4/4] Starting AutoClipper Web Studio...

:: Check if AutoClipper is already running on port 8000
for /f "tokens=*" %%a in ('powershell -NoProfile -Command "try { (Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/health' -UseBasicParsing -TimeoutSec 1).StatusCode } catch { 0 }"') do set "HEALTH_STATUS=%%a"

if "!HEALTH_STATUS!"=="200" goto studio_already_running

:: Spawn background readiness poller to launch browser once HTTP 200 is live, read & delete one-time OTP
start "" /B powershell -NoProfile -Command "for ($i=0; $i -lt 40; $i++) { try { $res = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/health' -UseBasicParsing -TimeoutSec 1; if ($res.StatusCode -eq 200) { $otp = ''; if (Test-Path 'data\.launch_otp') { $otp = (Get-Content -Raw 'data\.launch_otp').Trim(); Remove-Item -Force 'data\.launch_otp' }; $target = if ($otp) { 'http://127.0.0.1:8000/#otp=' + $otp } else { 'http://127.0.0.1:8000/' }; Start-Process $target; break } } catch {}; Start-Sleep -Milliseconds 500 }"

echo   AutoClipper studio running on http://127.0.0.1:8000 (Close this window to stop server)
echo.

:: Foreground uvicorn execution with explicit --host 127.0.0.1 binding
"%PYTHON_EXE%" -m uvicorn autoclipper.webapp:app --host 127.0.0.1 --port 8000

if !errorlevel! equ 0 goto studio_exit
echo.
echo [ERROR] AutoClipper server terminated unexpectedly.
pause
goto studio_exit

:studio_already_running
echo   [OK] AutoClipper instance is already running on port 8000.
echo   Opening studio in default browser...
set "OTP="
if exist "data\.launch_otp" (
    set /p OTP=<"data\.launch_otp"
    del /f /q "data\.launch_otp"
)
if defined OTP (
    start "" "http://127.0.0.1:8000/#otp=!OTP!"
) else (
    start "" "http://127.0.0.1:8000/"
)
exit /b 0

:studio_exit
