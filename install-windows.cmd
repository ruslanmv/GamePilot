@echo off
rem GamePilot Guide - one-time install on Windows. Double-click this file.
setlocal
cd /d "%~dp0"
echo.
echo  GamePilot Guide - installing (this takes a few minutes the first time)
echo.
set "PY="
for %%V in (3.12 3.11 3.10) do (
  if not defined PY (
    py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
  )
)
if not defined PY (
  python -c "import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 12) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo  Python 3.10, 3.11 or 3.12 was not found.
  echo  Install Python 3.12 from https://www.python.org/downloads/ and tick "Add python.exe to PATH",
  echo  then double-click install-windows.cmd again.
  goto :fail
)
echo  Using %PY%
if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv || goto :fail
)
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -e ".[guide]" || goto :fail
echo.
echo  Creating the "GamePilot Guide" shortcut on your desktop...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath(Desktop)+\GamePilot Guide.lnk); $s.TargetPath=%~dp0GamePilot.cmd; $s.WorkingDirectory=%~dp0; $s.Save()"
echo.
echo  Done. Double-click "GamePilot Guide" on your desktop (or GamePilot.cmd here) to start.
echo.
pause
exit /b 0
:fail
echo.
echo  Install did not finish. Read the message above, fix it, and run install-windows.cmd again.
pause
exit /b 1
