@echo off
cd /d "%~dp0"
echo Building TastyPlanetESP.exe (1-3 minutes)...
python -m PyInstaller --noconfirm --clean --onefile --noconsole --name TastyPlanetESP esp_mem.py
if errorlevel 1 (
  echo.
  echo BUILD ERROR. Send me the text above.
  pause
  exit /b 1
)
echo.
echo Done: dist\TastyPlanetESP.exe
start "" explorer "%~dp0dist"
pause
