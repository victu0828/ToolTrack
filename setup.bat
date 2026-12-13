@echo off
rem Create the virtual environment (.venv) and install everything needed
rem to run, test and package ToolTrack. Safe to run again at any time.
setlocal
cd /d "%~dp0"

set "PY=python"
where python >nul 2>nul || set "PY=py -3"

if not exist ".venv\Scripts\python.exe" (
    echo [setup] Creating virtual environment in .venv ...
    %PY% -m venv .venv || goto :fail
)

echo [setup] Installing packages ...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements-dev.txt || goto :fail

echo [setup] Done.
if /i not "%~1"=="nopause" pause
exit /b 0

:fail
echo.
echo [setup] FAILED. Check that Python 3.10 or newer is installed and that pip can reach the internet.
if /i not "%~1"=="nopause" pause
exit /b 1
