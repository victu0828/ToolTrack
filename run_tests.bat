@echo off
rem Run all automated tests.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    call setup.bat nopause || exit /b 1
)

set "QT_QPA_PLATFORM=offscreen"
".venv\Scripts\python.exe" -m pytest
set "RESULT=%ERRORLEVEL%"
echo.
if "%RESULT%"=="0" (echo [tests] ALL PASSED) else (echo [tests] FAILED)
pause
exit /b %RESULT%
