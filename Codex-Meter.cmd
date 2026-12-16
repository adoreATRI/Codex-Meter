@echo off
setlocal
cd /d "%~dp0"
if not exist "app\runtime\pythonw.exe" (
  echo Please use the Windows x64 ZIP from GitHub Releases, or run python app/launch.py from source.
  pause
  exit /b 1
)
if /i "%~1"=="--silent" (
  "app\runtime\pythonw.exe" -B "app\launch.py" --silent <nul >nul 2>&1
) else (
  "app\runtime\pythonw.exe" -B "app\launch.py" <nul >nul 2>&1
)
