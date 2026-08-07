@echo off
REM ============================================================
REM  TaskMate - run without building an executable
REM
REM  Double-click this to install dependencies (first run only)
REM  and start the program. Use build_windows.bat when you want
REM  a standalone .exe instead.
REM
REM  ASCII-only on purpose: see the note in build_windows.bat.
REM ============================================================
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv
if not exist ".venv\Scripts\python.exe" python -m venv .venv
if not exist ".venv\Scripts\python.exe" goto :nopython
set "PY=%CD%\.venv\Scripts\pythonw.exe"
set "PYC=%CD%\.venv\Scripts\python.exe"

REM Install only when PySide6 is missing, so later runs start instantly.
"%PYC%" -c "import PySide6" 2>nul
if errorlevel 1 (
    echo Installing dependencies, this happens only once...
    "%PYC%" -m pip install --upgrade pip
    "%PYC%" -m pip install -r requirements.txt
    if errorlevel 1 goto :fail
)

echo Starting TaskMate...
start "" "%PY%" run.py
exit /b 0

:nopython
echo.
echo   *** Python was not found ***
echo   Install Python 3.12 from https://www.python.org/downloads/
echo   and be sure to tick "Add python.exe to PATH" during setup.
pause
exit /b 1

:fail
echo.
echo   *** Failed to install dependencies - see the message above ***
pause
exit /b 1
