@echo off
setlocal
cd /d "%~dp0"
title GTA 6 Studio

if not exist ".venv\Scripts\python.exe" (
  echo.
  echo   Python environment not found at .venv\Scripts\python.exe
  echo   Run the project setup first, then start Studio again.
  echo.
  pause
  exit /b 1
)

echo.
echo   GTA 6 Studio is starting at http://127.0.0.1:8765/
echo   Close this window or press Ctrl+C to stop it.
echo.

".venv\Scripts\python.exe" -m studio --port 8765
echo.
echo   Studio stopped.
pause
