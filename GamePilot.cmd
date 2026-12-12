@echo off
rem GamePilot Guide - start it and open it in your browser. Close this window to stop.
cd /d "%~dp0"
if not exist ".venv\Scripts\gamepilot.exe" (
  echo  GamePilot is not installed yet. Double-click install-windows.cmd first.
  pause
  exit /b 1
)
echo  Starting GamePilot Guide at http://127.0.0.1:8000/app#guide
echo  Keep this window open while you play. Close it to stop the Guide.
".venv\Scripts\gamepilot.exe" guide
if errorlevel 1 (
  echo.
  echo  GamePilot stopped with an error. If port 8000 is in use, close the other app or run:
  echo  .venv\Scripts\gamepilot.exe guide --port 8010
  pause
)
