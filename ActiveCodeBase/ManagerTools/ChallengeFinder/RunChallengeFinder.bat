@echo off
cd /d "%~dp0"
python challenge_finder.py
if errorlevel 1 pause
