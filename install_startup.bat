@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
for /f "delims=" %%I in ('where pythonw.exe 2^>nul') do (
  set "PYTHONW=%%I"
  goto :found
)
echo Could not find pythonw.exe on PATH. Please install Python 3.10+ and check "Add to PATH".
pause
exit /b 1

:found
powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut('%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Darkwatch HUD.lnk'); $s.TargetPath = '%PYTHONW%'; $s.Arguments = 'darkwatch_hud.py'; $s.WorkingDirectory = '%SCRIPT_DIR:~0,-1%'; $s.IconLocation = '%SCRIPT_DIR%assets\anubis.ico,0'; $s.Description = 'Darkwatch HUD — 3.5-inch IPS Smart Screen Studio'; $s.Save()"
echo Added Darkwatch HUD to Windows Startup!
pause
