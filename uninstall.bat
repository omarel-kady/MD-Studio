@echo off
setlocal
cd /d "%~dp0"
title MD Studio - uninstall

echo.
echo   MD Studio - uninstall
echo   =====================
echo.
echo   This removes the Startup entry and stops the app.
echo   Your vault, your settings.json and your converted files are kept.
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$startup = [Environment]::GetFolderPath('Startup');" ^
  "$lnk = Join-Path $startup 'MD Studio.lnk';" ^
  "if (Test-Path $lnk) { Remove-Item $lnk -Force; Write-Host '  Startup shortcut removed.' }" ^
  "else { Write-Host '  No Startup shortcut found.' }"

echo   Stopping MD Studio if it is running...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*launcher.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

echo.
set /p ANSWER=  Also delete the private environment (.venv)? It is rebuilt by install.bat. [y/N] 
if /i "%ANSWER%"=="y" (
  if exist ".venv" (
    rmdir /s /q ".venv"
    echo   Environment deleted.
  )
  if exist ".ocr-ready" del /q ".ocr-ready"
  if exist "tesseract" rmdir /s /q "tesseract"
)

echo.
echo   Done. settings.json, tessdata and your vault were left untouched.
echo.
pause
endlocal
