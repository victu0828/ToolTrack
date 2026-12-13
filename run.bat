@echo off
rem Run ToolTrack from source (no packaging needed).
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    call setup.bat nopause || exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" run_tooltrack.py
exit /b 0
