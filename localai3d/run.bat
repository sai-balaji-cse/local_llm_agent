@echo off
setlocal enabledelayedexpansion
title Lumen - AI Personal Assistant

cd /d "%~dp0"

echo ==================================================
echo   Lumen - Local AI Personal Assistant (Windows)
echo ==================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3 is not installed or not on PATH.
    echo Install Python 3.10+ from https://www.python.org/downloads/
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

echo [2/3] Checking dependencies...
".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install Python dependencies.
    pause
    exit /b 1
)

if not exist ".env" (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo [INFO] Created .env from .env.example.
    )
)

echo [3/3] Starting Lumen at http://127.0.0.1:5000 ...
echo Press Ctrl+C to stop the server.
echo.
start "" http://127.0.0.1:5000
".venv\Scripts\python.exe" app.py

pause
