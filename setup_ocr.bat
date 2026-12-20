@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" setup_ocr.py
) else (
  python setup_ocr.py
)
echo.
pause
