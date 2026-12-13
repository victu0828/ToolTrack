@echo off
rem Package ToolTrack into dist\ToolTrack\ToolTrack.exe (no Python needed on the target PC).
rem Double-click this file. The first run downloads packages and takes a few minutes.
setlocal
cd /d "%~dp0"

call setup.bat nopause || goto :fail

echo [build] Packaging with PyInstaller ...
if exist build rmdir /s /q build
if exist "dist\ToolTrack" rmdir /s /q "dist\ToolTrack"
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean tooltrack.spec || goto :fail

if not exist "dist\ToolTrack\ToolTrack.exe" goto :fail

echo [build] Self-check: starting the packaged program once with a temporary database ...
set "TOOLTRACK_HOME=%TEMP%\ToolTrack_selfcheck_%RANDOM%"
start "" /wait "dist\ToolTrack\ToolTrack.exe" --smoke-test
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" (
    echo [build] Self-check FAILED with exit code %RESULT%.
    echo [build] See the log file: %TOOLTRACK_HOME%\tooltrack.log
    set "TOOLTRACK_HOME="
    goto :fail
)
rmdir /s /q "%TOOLTRACK_HOME%" >nul 2>nul
set "TOOLTRACK_HOME="

echo.
echo [build] DONE.
echo [build] Program : %CD%\dist\ToolTrack\ToolTrack.exe
echo [build] To use it on another PC, copy the whole dist\ToolTrack folder.
pause
exit /b 0

:fail
echo.
echo [build] FAILED. Scroll up to see the first error message.
pause
exit /b 1
