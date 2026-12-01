@echo off
rem Registers start.bat to run (minimized) whenever you log in to Windows.
set "TARGET=%~dp0start.bat"
set "LINK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\lpmon-start.bat"
> "%LINK%" echo @start "LPMON" /min cmd /c ""%TARGET%""
echo [LPMON] Registered. The dashboard will start automatically when you log in.
echo [LPMON] To unregister, delete: "%LINK%"
pause
