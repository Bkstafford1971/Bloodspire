@echo off
chcp 65001 >nul
title BLOODSPIRE Character Sheet Generator
cls

echo.
echo  ================================================================
echo     BLOODSPIRE CHARACTER SHEET GENERATOR
echo  ================================================================
echo.
echo  Builds an HTML character sheet for every warrior in a saves
echo  folder, including the Elite Spire and Soul Spire. Sheets are
echo  written to the "character_sheets" folder inside the saves
echo  folder you choose, in Regular, Elite Spire and Soul Spire
echo  subfolders.
echo.
echo  Tip: you can drag a saves folder onto this .bat file to skip
echo  the folder prompt.
echo.

cd /d "%~dp0"

python character_sheet_generator.py %*
set EXIT_CODE=%errorlevel%

echo.
if %EXIT_CODE%==0 (
    echo  Done.
) else (
    echo  !! The generator stopped with an error ^(exit code %EXIT_CODE%^).
)
echo.
pause
exit /b %EXIT_CODE%
