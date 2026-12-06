#!/usr/bin/env python3
"""
build_package.py - DEV-ONLY. Builds a self-contained Windows package of the Manager Tools that runs on a computer
with NO Python installed: a trimmed copy of this machine's Python runtime + the app, with an installer script.

    python build_package.py            ->  ..\\PlayerTools_Package\\BloodspireManagerTools.zip (and the unzipped folder)

The package contains game source (engine/). Keep it private.
"""
import os
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_ROOT = os.path.join(os.path.dirname(HERE), "PlayerTools_Package")
PKG = os.path.join(OUT_ROOT, "BloodspireManagerTools")
PY = os.path.dirname(os.path.abspath(sys.executable))

APP_FILES = ["app.py", "rules_data.json", "style_skills.json", "skill_values.json", "README.md", "RULES_KNOWLEDGE.md"]
APP_DIRS = ["bsdata", "engine", "report", "tools"]
SKIP_DIRS = {"__pycache__"}


def ignore(_d, names):
    return [n for n in names if n in SKIP_DIRS or n.endswith(".pyc")]


def copy_runtime(dst):
    os.makedirs(dst)
    for f in os.listdir(PY):
        p = os.path.join(PY, f)
        if os.path.isfile(p) and (f.lower().endswith(".dll") or f.lower() in ("python.exe", "pythonw.exe", "license.txt")):
            shutil.copy2(p, dst)
    shutil.copytree(os.path.join(PY, "DLLs"), os.path.join(dst, "DLLs"), ignore=ignore)
    shutil.copytree(os.path.join(PY, "tcl"), os.path.join(dst, "tcl"), ignore=ignore)
    skip_lib = {"site-packages", "test", "tests", "idlelib", "turtledemo", "ensurepip", "__pycache__", "lib2to3"}
    shutil.copytree(os.path.join(PY, "Lib"), os.path.join(dst, "Lib"),
                    ignore=lambda d, names: [n for n in names if n in skip_lib or n.endswith(".pyc")])
    os.makedirs(os.path.join(dst, "Lib", "site-packages"), exist_ok=True)


START_BAT = r'''@echo off
title Bloodspire Manager Tools
cd /d "%~dp0app"
"%~dp0runtime\python.exe" app.py
if errorlevel 1 (
  echo.
  echo The app stopped with an error. Please copy the text above.
  pause
)
'''

INSTALL_BAT = r'''@echo off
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
'''

README_TXT = """BLOODSPIRE MANAGER TOOLS  (private - do not share with players)
================================================================

WHAT IT IS
  Analysis tools for your team: promotion tracking, training planner, fight and strategy analysis,
  opponent intel and a what-if combat simulator. It reads the save folder of your Bloodspire client.

INSTALL
  1. Unzip this folder anywhere.
  2. Double-click  Install.bat  (puts it in %LOCALAPPDATA%\\BloodspireManagerTools and adds a Desktop shortcut).
     Or skip installing and just double-click  Start Manager Tools.bat  from this folder.
  Nothing else is needed: Python is included. Windows 10/11 64-bit.

USE
  1. Start it, click Select..., and pick the Bloodspire save folder (the one that contains 'teams' and 'results').
  2. Click Analyze. The report opens in your browser at a local address (127.0.0.1).
  3. Keep the app window open while you use the report: the Simulator tab and the "Refresh data" button need it.

NOTES
  - The game rules inside are a snapshot (see the Overview tab for the version). If the game is rebalanced, you need
    a newer package.
  - Your data stays on this computer. Nothing is uploaded.
  - Reports are written to the 'app\\output' folder next to the program.
"""


def main():
    if os.path.isdir(OUT_ROOT):
        shutil.rmtree(OUT_ROOT)
    os.makedirs(PKG)
    print("Copying Python runtime ...")
    copy_runtime(os.path.join(PKG, "runtime"))
    print("Copying app ...")
    app = os.path.join(PKG, "app")
    os.makedirs(app)
    for f in APP_FILES:
        shutil.copy2(os.path.join(HERE, f), app)
    for d in APP_DIRS:
        shutil.copytree(os.path.join(HERE, d), os.path.join(app, d), ignore=ignore)
    ico = os.path.join(os.path.dirname(os.path.dirname(HERE)), "BloodspireIcon.ico")
    if os.path.exists(ico):
        os.makedirs(os.path.join(app, "assets"))
        shutil.copy2(ico, os.path.join(app, "assets", "icon.ico"))
    for name, text in (("Start Manager Tools.bat", START_BAT), ("Install.bat", INSTALL_BAT), ("README_FIRST.txt", README_TXT)):
        with open(os.path.join(PKG, name), "w", encoding="utf-8", newline="\r\n") as f:
            f.write(text)
    zp = os.path.join(OUT_ROOT, "BloodspireManagerTools.zip")
    print("Zipping ...")
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for r, _d, files in os.walk(PKG):
            for fn in files:
                p = os.path.join(r, fn)
                z.write(p, os.path.join("BloodspireManagerTools", os.path.relpath(p, PKG)))
    print("Done:", zp, f"({os.path.getsize(zp) / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
