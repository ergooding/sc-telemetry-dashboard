@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Please run setup.bat first.
  pause
  exit /b 1
)
start "" http://127.0.0.1:8650/
.venv\Scripts\python.exe collector.py
pause
