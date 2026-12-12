@echo off
rem Check the capture card on its own (no AI, no network). Double-click this file.
cd /d "%~dp0"
if not exist ".venv\Scripts\gamepilot.exe" (
  echo  GamePilot is not installed yet. Double-click install-windows.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\gamepilot.exe" guide --check
echo.
pause
