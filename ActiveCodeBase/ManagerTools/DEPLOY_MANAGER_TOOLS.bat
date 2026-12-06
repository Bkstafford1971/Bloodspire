@echo off
rem Copies the ManagerTools folder to another PC (for example the prod game folder).
rem Usage:  DEPLOY_MANAGER_TOOLS.bat "E:\Bloodspire"  [--dry-run] [--owner-data]
cd /d "%~dp0"
if "%~1"=="" (
  echo Give the target game folder, for example:  DEPLOY_MANAGER_TOOLS.bat "E:\Bloodspire" --dry-run
  pause
  exit /b 1
)
python deploy_tools.py %*
pause
