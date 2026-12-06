@echo off
cd /d "%~dp0"
python scout_dossiers.py %*
if errorlevel 1 pause
