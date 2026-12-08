@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
  if errorlevel 1 exit /b 1
)
if not exist ".venv\installed-0.1.0" (
  .venv\Scripts\python.exe -m pip install -r requirements.txt
  if errorlevel 1 exit /b 1
  type nul > ".venv\installed-0.1.0"
)
.venv\Scripts\python.exe -m roilook.app
