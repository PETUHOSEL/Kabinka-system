@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv || goto failed
)
set "PY=.venv\Scripts\python.exe"
"%PY%" -c "import flask, serial, tzdata" >nul 2>&1
if errorlevel 1 (
    "%PY%" -m pip install -r requirements.txt || goto failed
)
"%PY%" app.py --open --reader "%~1"
if not errorlevel 1 exit /b 0
:failed
pause
exit /b 1
