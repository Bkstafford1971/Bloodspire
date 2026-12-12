@echo off
REM =============================================================================
REM BLOODSPIRE Admin Utility Suite - Quick Launch
REM =============================================================================
REM Run this batch file to launch the admin utility suite

cd /d "%~dp0\.."
python utilities/admin_utility_launcher.py
if errorlevel 1 (
    echo Error: Failed to launch admin suite
    echo Make sure Python 3.7+ is installed and in your PATH
    pause
)
