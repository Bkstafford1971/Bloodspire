@echo off
setlocal
title Install Bloodspire Manager Tools
set "DEST=%LOCALAPPDATA%\BloodspireManagerTools"
echo Installing to %DEST% ...
if not exist "%DEST%" mkdir "%DEST%"
robocopy "%~dp0." "%DEST%" /E /XF Install.bat >nul
if errorlevel 8 (
  echo Copy failed.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
 "$s=(New-Object -ComObject WScript.Shell);" ^
 "foreach($p in @([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'))){" ^
 "$l=$s.CreateShortcut((Join-Path $p 'Bloodspire Manager Tools.lnk'));" ^
 "$l.TargetPath='%DEST%\Start Manager Tools.bat';$l.WorkingDirectory='%DEST%';" ^
 "$l.IconLocation='%DEST%\app\assets\icon.ico';$l.Save()}"
echo.
echo Done. Use the "Bloodspire Manager Tools" shortcut on your Desktop.
echo (To uninstall, delete the folder %DEST% and the shortcuts.)
pause
