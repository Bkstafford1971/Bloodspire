"""deploy_tools.py - copy the ManagerTools folder to another PC (for example the prod game folder).

    python deploy_tools.py TARGET [--dry-run] [--owner-data] [--no-refresh] [--force-settings]

TARGET is the game folder on the other machine (the tools go to TARGET\\ManagerTools), or any folder
whose name ends in "ManagerTools". Only changed files are copied, so running it again is cheap.

Always left behind (machine-specific, generated, or large):
  settings.json / hub_settings.json / app_config.json   each PC keeps its own paths and manager names
  ChallengeFinder/server_data and server_data.prev       the downloaded league snapshot
  PlayerTools/cache, PlayerTools/output                  caches and generated reports
  PlayerTools_Package, _backups, __pycache__, *.pyc, *.lnk, *.log, *.bak*, *.orig*
  ChallengeFinder/report/Bloodspire_Optimizer_Report.html and report/screens

Left behind unless --owner-data is given (your personal history):
  ReplacementBuilder/picks.json, ChallengeFinder/builds.json, OpponentIntel/scout_library

A settings.json that does not exist yet on the target is created with the path and personal keys left
out, so every tool detects the game and saves folders there by itself.
Before copying, game_snapshot.json is re-exported from the game code (skip with --no-refresh).
Nothing in the source folder is deleted or moved. Standard library only.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
GAME = os.path.dirname(TOOLS)

SKIP_DIRS = {"__pycache__", "_backups", "PlayerTools_Package", "server_data", "server_data.prev",
             "cache", "output", "screens"}
SKIP_SUFFIX = (".pyc", ".lnk", ".log", ".part", ".tmp")
SKIP_SUBSTR = (".bak", ".orig")
SKIP_NAMES = {"Bloodspire_Optimizer_Report.html"}
SETTINGS_FILES = {"settings.json", "hub_settings.json", "app_config.json"}
OWNER_DATA = {("ReplacementBuilder", "picks.json"), ("ChallengeFinder", "builds.json")}
OWNER_DIRS = {("OpponentIntel", "scout_library")}
# Keys dropped from a new machine's settings: folders and personal names.
PERSONAL_KEYS = {"saves_dir", "engine_dir", "templates_dir", "scout_library_dir", "extra_dirs", "manager_files",
                 "planner_manager", "planner_exclude", "my_manager", "my_names", "manager", "folder"}


def _skip(rel_parts, name, is_dir, owner_data):
    if name in SKIP_DIRS and is_dir:
        return True
    if is_dir and tuple(rel_parts[:1] + [name])[-2:] in OWNER_DIRS and not owner_data:
        return True
    if is_dir:
        return False
    if name in SETTINGS_FILES or name in SKIP_NAMES:
        return True
    if name.endswith(SKIP_SUFFIX) or any(s in name for s in SKIP_SUBSTR):
        return True
    if len(rel_parts) >= 1 and (rel_parts[0], name) in OWNER_DATA and not owner_data:
        return True
    return False


def plan(owner_data):
    """Yield (source path, relative path) for every file to ship."""
    for root, dirs, files in os.walk(TOOLS):
        rel = os.path.relpath(root, TOOLS)
        parts = [] if rel == "." else rel.split(os.sep)
        dirs[:] = [d for d in dirs if not _skip(parts, d, True, owner_data)
                   and not (len(parts) == 1 and (parts[0], d) in OWNER_DIRS and not owner_data)]
        for f in files:
            if _skip(parts, f, False, owner_data):
                continue
            if len(parts) >= 1 and parts[0] == "." :
                continue
            yield os.path.join(root, f), os.path.join(*(parts + [f]))


def _same(a, b):
    try:
        sa, sb = os.stat(a), os.stat(b)
    except OSError:
        return False
    return sa.st_size == sb.st_size and int(sa.st_mtime) == int(sb.st_mtime)


def _template(src):
    try:
        with open(src, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    return {k: v for k, v in d.items() if k not in PERSONAL_KEYS}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Copy ManagerTools to another PC.")
    ap.add_argument("target")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--owner-data", action="store_true", help="also copy picks.json, builds.json, scout_library")
    ap.add_argument("--no-refresh", action="store_true", help="do not re-export game_snapshot.json first")
    ap.add_argument("--force-settings", action="store_true", help="replace settings.json files that already exist")
    a = ap.parse_args(argv)

    target = os.path.abspath(a.target)
    if os.path.basename(target).lower() != "managertools":
        target = os.path.join(target, "ManagerTools")
    if os.path.normcase(target) == os.path.normcase(TOOLS):
        print("The target is this same folder. Nothing to do.")
        return 1

    if not a.no_refresh and not a.dry_run:
        snap = os.path.join(TOOLS, "ReplacementBuilder", "rb_game.py")
        if os.path.isfile(snap):
            r = subprocess.run([sys.executable, snap, "--snapshot", GAME], capture_output=True, text=True)
            print("snapshot:", (r.stdout or r.stderr).strip().splitlines()[-1:] or "no output")

    copied = same = total = 0
    for src, rel in plan(a.owner_data):
        dst = os.path.join(target, rel)
        total += os.path.getsize(src)
        if _same(src, dst):
            same += 1
            continue
        copied += 1
        if a.dry_run:
            print("would copy", rel)
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)

    made = 0
    for root, _d, files in os.walk(TOOLS):
        if any(p in SKIP_DIRS for p in os.path.relpath(root, TOOLS).split(os.sep)):
            continue
        for f in files:
            if f not in SETTINGS_FILES or f == "app_config.json":
                continue
            src = os.path.join(root, f)
            rel = os.path.relpath(src, TOOLS)
            dst = os.path.join(target, rel)
            if os.path.exists(dst) and not a.force_settings:
                continue
            tpl = _template(src)
            if tpl is None:
                continue
            made += 1
            if a.dry_run:
                print("would create settings", rel)
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "w", encoding="utf-8") as fh:
                json.dump(tpl, fh, indent=2)

    print("%s: %d files %s, %d already up to date, %d new settings files, %.1f MB shipped"
          % (target, copied, "would be copied" if a.dry_run else "copied", same, made, total / 1e6))
    return 0


if __name__ == "__main__":
    sys.exit(main())
