@echo off
cd /d "%~dp0"
title MD Studio - diagnose
echo.
echo   MD Studio diagnose
echo   ==================
echo   This runs the app in a console window so any error is visible.
echo   Copy everything in this window and send it if something fails.
echo.

if not exist ".venv\Scripts\python.exe" (
  echo   .venv is missing. Run install.bat first.
  echo.
  pause
  exit /b 1
)

echo   --- environment ---------------------------------------------
".venv\Scripts\python.exe" -c "import sys, platform; print('python', sys.version.split()[0]); print('platform', platform.platform())"
echo   --- packages -------------------------------------------------
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, markitdown; print('fastapi', fastapi.__version__); print('uvicorn', uvicorn.__version__); print('markitdown ok')"
echo   --- OCR ------------------------------------------------------
".venv\Scripts\python.exe" setup_ocr.py
echo   --- starting the app in this window --------------------------
echo   (close this window or press Ctrl+C to stop it)
echo.
".venv\Scripts\python.exe" launcher.py --no-tray --open

echo.
echo   --- last lines of md-studio.log -----------------------------
if exist "md-studio.log" (powershell -NoProfile -Command "Get-Content 'md-studio.log' -Tail 30") else (echo   no log file)
echo.
pause
