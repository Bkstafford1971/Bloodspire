@echo off
rem Rebuilds the interactive report from GUIDE.md and ARCHITECTURE.md.
rem   build_report.bat          rebuild only (fast)
rem   build_report.bat shots    re-take the app screenshots first, then rebuild
cd /d "%~dp0"
if /i "%1"=="shots" (
  echo Capturing screenshots...
  python capture_screens.py
  if errorlevel 1 (echo Screenshot capture failed. & pause & exit /b 1)
)
python build_report.py
if errorlevel 1 (echo Build failed. & pause & exit /b 1)
echo.
echo Done: %~dp0Bloodspire_Optimizer_Report.html
start "" "%~dp0Bloodspire_Optimizer_Report.html"
timeout /t 3 >nul
