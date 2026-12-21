@echo off
setlocal
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -B -c "from importlib.util import find_spec;assert all(find_spec(x) for x in 'pandas numpy matplotlib flask openpyxl pyarrow'.split())" >nul 2>&1
if errorlevel 1 (
  echo Python or dependencies missing. See README.md
  echo   python -m venv .venv
  echo   .venv\Scripts\python -m pip install -r requirements.txt
  pause
  exit /b 1
)
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" -B "panel\server.py"
) else (
  start "" pythonw.exe -B "panel\server.py"
)
