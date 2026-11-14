@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup_windows.bat first.
  pause
  exit /b 1
)
start "" "http://127.0.0.1:8000"
.venv\Scripts\python.exe app.py run --host 127.0.0.1 --port 8000
pause
