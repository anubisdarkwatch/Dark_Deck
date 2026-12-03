@echo off
cd /d "%~dp0"
echo Building standalone DarkwatchHUD.exe with PyInstaller...
pip install pyinstaller >nul
pyinstaller --noconfirm --onefile --windowed ^
  --name DarkwatchHUD ^
  --icon assets\anubis.ico ^
  --add-data "assets;assets" ^
  --add-data "web;web" ^
  --add-data "config.example.json;." ^
  darkwatch_hud.py
echo Done! Output in dist\DarkwatchHUD.exe
pause
