@echo off
rem Job Tracker - run from source without PyInstaller (Windows).
rem Creates a local .venv, installs the runtime dependencies (PyMuPDF, certifi),
rem then starts the app. Double-click this file; no build step needed.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    py -m venv .venv || python -m venv .venv
    if errorlevel 1 (
        echo.
        echo ERROR: could not create .venv. Install Python 3.11+ from python.org
        echo ^(tick "Add python.exe to PATH"^) and try again.
        pause
        exit /b 1
    )
)

echo Installing/checking dependencies...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo ERROR: dependency install failed. Check your internet connection and try again.
    pause
    exit /b 1
)

set "PYTHONPATH=%~dp0src"
".venv\Scripts\python.exe" -m job_tracker_app
if errorlevel 1 (
    echo.
    echo Job Tracker exited with an error ^(see above^).
    pause
)
endlocal
