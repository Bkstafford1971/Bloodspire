@echo off
title Bloodspire Manager Tools
cd /d "%~dp0app"
"%~dp0runtime\python.exe" app.py
if errorlevel 1 (
  echo.
  echo The app stopped with an error. Please copy the text above.
  pause
)
