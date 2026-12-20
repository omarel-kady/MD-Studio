@echo off
setlocal
cd /d "%~dp0"
title MD Studio - files to Markdown

echo.
echo   MD Studio - markitdown file to Markdown
echo   --------------------------------------
echo.

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo   Python is not installed.
  echo   Install it from https://www.python.org/downloads/windows/
  echo   During setup, tick "Add python.exe to PATH", then run this file again.
  echo.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo   First run: creating the private environment ^(one minute^)...
  %PY% -m venv .venv
  if errorlevel 1 goto fail
)

if not exist ".venv\.installed" (
  echo   Installing markitdown and the web server ^(first run only, needs internet^)...
  ".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto fail
  echo installed> ".venv\.installed"

echo   Adding the Windows OCR binding ^(optional^)...
".venv\Scripts\python.exe" -m pip install --only-binary=:all: -r requirements-ocr-windows.txt
if errorlevel 1 (
  echo.
  echo   Windows OCR could not be added on this machine. That is fine:
  echo   MD Studio will use Tesseract for OCR instead.
  echo.
) else (
  echo   Windows OCR binding installed.
)

)

if not exist ".ocr-ready" (
  echo   Setting up OCR ^(Arabic + English, one time^)...
  ".venv\Scripts\python.exe" setup_ocr.py
)

echo   Starting... your browser will open in a moment.
echo   Leave this window open while you use the app.
echo.
".venv\Scripts\python.exe" app.py
goto end

:fail
echo.
echo   Setup failed. Check the messages above.
echo   If it was a download problem, connect to the internet and run this file again.
echo.
pause
:end
endlocal
