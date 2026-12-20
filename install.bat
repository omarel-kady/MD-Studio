@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
title MD Studio - install

echo.
echo   MD Studio - installer
echo   =====================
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
  echo   Creating the private environment...
  %PY% -m venv .venv
  if errorlevel 1 goto fail
)

echo   Installing libraries (first time only, needs internet)...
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

echo   Preparing the icon...
if not exist "assets\mdstudio.ico" (
  ".venv\Scripts\python.exe" make_icon.py
)

if not exist ".ocr-ready" (
  echo   Setting up OCR ^(Arabic + English, one time^)...
  ".venv\Scripts\python.exe" setup_ocr.py
)

echo   Adding shortcuts ^(Desktop, Start Menu, Startup^)...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$here = (Get-Location).Path;" ^
  "$ws = New-Object -ComObject WScript.Shell;" ^
  "$target = Join-Path $here 'start_md_studio.vbs';" ^
  "$icon = Join-Path $here 'assets\mdstudio.ico';" ^
  "function Make($path) { $lnk = $ws.CreateShortcut($path); $lnk.TargetPath = $target; $lnk.WorkingDirectory = $here; $lnk.IconLocation = $icon; $lnk.Description = 'MD Studio - files to Markdown'; $lnk.WindowStyle = 7; $lnk.Save() };" ^
  "$desktop = [Environment]::GetFolderPath('Desktop'); Make (Join-Path $desktop 'MD Studio.lnk');" ^
  "$startup = [Environment]::GetFolderPath('Startup'); Make (Join-Path $startup 'MD Studio.lnk');" ^
  "$programs = [Environment]::GetFolderPath('Programs'); $folder = Join-Path $programs 'MD Studio'; New-Item -ItemType Directory -Force -Path $folder | Out-Null; Make (Join-Path $folder 'MD Studio.lnk');" ^
  "Write-Host '  Shortcuts created on the Desktop, in the Start Menu and in Startup.'"
if errorlevel 1 (
  echo   Could not create all shortcuts. You can still start the app with start_md_studio.vbs.
)

echo.
echo   Starting MD Studio...
start "" wscript.exe "start_md_studio.vbs"

echo   Waiting for the local server to answer ^(up to 60 seconds^)...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$deadline = (Get-Date).AddSeconds(60);" ^
  "while ((Get-Date) -lt $deadline) {" ^
  "  try { $r = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8765/api/health' -TimeoutSec 2;" ^
  "        if ($r.StatusCode -eq 200) { Write-Host '  MD Studio is running. Opening it now.'; Start-Process 'http://127.0.0.1:8765/'; exit 0 } } catch {};" ^
  "  Start-Sleep -Milliseconds 700 };" ^
  "Write-Host '  MD Studio did not answer within 60 seconds.';" ^
  "if (Test-Path 'md-studio.log') { Write-Host '  Last lines of md-studio.log:'; Get-Content 'md-studio.log' -Tail 25 } else { Write-Host '  No md-studio.log was written.' };" ^
  "Write-Host '  Run diagnose.bat and send what it prints.'; exit 1"

echo.
echo   MD Studio is installed. It starts with Windows and sits in the tray;
echo   if the tray icon is hidden, click the ^^ arrow in the taskbar to find it.
echo   Desktop and Start Menu shortcuts were added.
echo.
pause
exit /b 0

:fail
echo.
echo   Installation failed. Check the messages above.
echo.
pause
exit /b 1
