@echo off
rem Commit the current files as a release and tag it with the version in version.py.
rem Usage: release.bat [--push] [--skip-tests]
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    call setup.bat nopause || exit /b 1
)

set "QT_QPA_PLATFORM=offscreen"
".venv\Scripts\python.exe" release.py %*
set "RESULT=%ERRORLEVEL%"
echo.
if "%RESULT%"=="0" (echo [release] DONE) else (echo [release] NOT RELEASED)
pause
exit /b %RESULT%
