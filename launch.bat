@echo off
setlocal enabledelayedexpansion
title AutoClipper Studio Launcher

echo ===================================================
echo             AutoClipper Local Studio               
echo ===================================================
echo [1/4] Checking Python environment...

set "PYTHON_EXE="
if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
    echo [OK] Using virtual environment Python (.venv)
) else (
    where python >nul 2>nul
    if %errorlevel% neq 0 (
        echo [ERROR] Python 3.10+ is not installed or not in PATH!
        echo Please install Python from https://www.python.org/downloads/
        pause
        exit /b 1
    )
    set "PYTHON_EXE=python"
    echo [WARN] No .venv found; creating one now...
    python -m venv .venv
    if exist ".venv\Scripts\python.exe" (
        set "PYTHON_EXE=.venv\Scripts\python.exe"
        echo [OK] Created .venv; installing AutoClipper in editable mode...
        .venv\Scripts\pip install -e .
    )
)

echo.
echo [2/4] Verifying Ollama service...
curl -s http://127.0.0.1:11434/api/tags >nul 2>nul
if %errorlevel% neq 0 (
    echo [INFO] Ollama is not responding on port 11434. Starting Ollama...
    where ollama >nul 2>nul
    if %errorlevel% equ 0 (
        start "" /b ollama serve
        timeout /t 3 /nobreak >nul
    ) else (
        echo [WARN] Ollama executable not found in PATH.
        echo If running on a remote host, configure AUTOCLIPPER_OLLAMA_HOST.
    )
) else (
    echo [OK] Ollama is running and responding.
)

echo.
echo [3/4] Running pre-flight system doctor...
%PYTHON_EXE% -m autoclipper.cli doctor
if %errorlevel% neq 0 (
    echo [WARN] Doctor reported issues. Launching Web Studio anyway...
)

echo.
echo [4/4] Starting AutoClipper Web Studio on http://127.0.0.1:8000 ...
start http://127.0.0.1:8000
%PYTHON_EXE% -m uvicorn autoclipper.webapp:app --host 127.0.0.1 --port 8000

if %errorlevel% neq 0 (
    echo.
    echo [ERROR] AutoClipper server terminated unexpectedly.
    pause
)
