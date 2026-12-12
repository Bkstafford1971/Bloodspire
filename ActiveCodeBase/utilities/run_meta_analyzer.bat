@echo off
title League Meta-Analyzer
echo Running League Meta-Analysis...
echo.
python "C:\BPClone_ClaudeProdCurrent\league_meta_analyzer.py"
echo.
echo Opening report in browser...
start "" "C:\BloodspirePlaytestArena\league_meta_analysis.html"
echo.
echo Analysis complete.
pause