@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The existing local environment is missing. Read top5\README.txt.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" "top5.py" studio
