@echo off
rem LP notice dashboard - double-click to run. First run installs packages (a few minutes).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [LPMON] First run: creating Python environment and installing packages...
  python -m venv .venv || goto nopython
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto pipfail
)
if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo [LPMON] Created .env - open it in Notepad and set LPMON_ALLOWED_IPS etc., then run this file again.
  notepad ".env"
  pause
  exit /b 0
)
echo [LPMON] Dashboard starting... open http://127.0.0.1:8000 (keep this window open)
".venv\Scripts\python.exe" run.py
pause
exit /b 0

:nopython
echo [LPMON] Python not found. Install Python 3.11+ from python.org and check "Add python.exe to PATH".
pause
exit /b 1

:pipfail
echo [LPMON] Package install failed. Check internet / company proxy settings.
pause
exit /b 1
