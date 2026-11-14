@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  py -3 -m venv .venv
) else (
  python -m venv .venv
)
if %ERRORLEVEL% NEQ 0 (echo Python 3 is required.& pause& exit /b 1)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python app.py init
if %ERRORLEVEL% NEQ 0 (echo Setup failed.& pause& exit /b 1)
echo.
echo Create the private Owner account once. Choose a strong owner password and code.
python app.py create-owner
echo.
echo Setup finished. To start CarryCart later, run run_windows.bat.
pause
