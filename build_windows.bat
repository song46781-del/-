@echo off
REM ============================================================
REM  TaskMate - Windows executable build script
REM
REM  Usage: double-click this file, or run it from a terminal.
REM
REM  NOTE: this script is intentionally ASCII-only. cmd.exe reads
REM  .bat files using the system code page (CP949 on Korean
REM  Windows), so UTF-8 Korean text inside a batch file gets
REM  mangled and breaks command parsing.
REM ============================================================
setlocal
cd /d "%~dp0"

echo ============================================================
echo   TaskMate build
echo   Working directory: %CD%
echo ============================================================
echo.

echo [1/5] Preparing virtual environment
if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv
if not exist ".venv\Scripts\python.exe" python -m venv .venv
if not exist ".venv\Scripts\python.exe" goto :nopython
set "PY=%CD%\.venv\Scripts\python.exe"

echo [2/5] Installing dependencies (may take several minutes)
"%PY%" -m pip install --upgrade pip
if errorlevel 1 goto :fail
"%PY%" -m pip install -r requirements-dev.txt
if errorlevel 1 goto :fail

echo.
echo [3/5] Running tests
"%PY%" -m pytest tests -q
if errorlevel 1 (
    echo.
    echo   WARNING: some tests failed.
    echo   Continuing with the build so you still get a runnable app,
    echo   but please report the failures above.
    echo.
)

echo [4/5] Generating application icon
"%PY%" tools\make_icon.py
if errorlevel 1 goto :fail

echo [5/5] Building executable
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
"%PY%" -m PyInstaller taskmate.spec --noconfirm
if errorlevel 1 goto :fail

echo.
echo ============================================================
echo   BUILD COMPLETE
echo ============================================================
echo   Output folder:
dir /b dist
echo.
echo   Open the folder above and run the .exe inside it.
echo   Copy the whole folder if you want to move the program.
echo ============================================================
pause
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
echo   *** BUILD FAILED - see the message above ***
pause
exit /b 1
