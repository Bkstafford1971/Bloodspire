"""sd_library.py - the scout report library (no UI).

Scout Desk saves every report here; the Scout Dossier builder reads them back. Each report is one small JSON file:

    <library>/<Manager>/<YYYYMMDD-HHMMSS-mmm>_<team id>_<WARRIOR>.json

holding the report text plus who was scouted, on which team, in which arena, on which turn, and by which scout.
The library lives outside the game saves; nothing here touches the saves folder or the game files.

    import sd_library as L
    path = L.save_report(library_dir, meta, text)
    reports = L.load_reports(library_dir)      # newest first
"""
import json
import os
import re
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DIR = os.path.join(HERE, "scout_library")
VERSION = 1


def library_dir(settings):
    """The library folder from settings, or the default next to this file."""
    d = (settings or {}).get("scout_library_dir")
    # a path from another PC (its parent folder is missing here) falls back to the default
    if d and os.path.isdir(os.path.dirname(os.path.normpath(d))):
        return d
    return DEFAULT_DIR


def safe(s, limit=60):
    s = re.sub(r"[^A-Za-z0-9 _-]+", "_", str(s or "")).strip(" _") or "unknown"
    return s[:limit]


def save_report(lib, meta, text):
    """Write one report; returns its path. meta: manager, team, team_id, warrior, race, arena, status, wins, losses,
    kills, fights, turn, fight_label, fight_turn, scout_name, scout_type, mistakes, default_row, has_log."""
    now = time.time()
    rec = dict(meta)
    rec.update({"version": VERSION, "text": text,
                "created": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))})
    folder = os.path.join(lib, safe(rec.get("manager")))
    os.makedirs(folder, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-%03d" % int((now % 1) * 1000)
    base = "%s_%s_%s" % (stamp, rec.get("team_id", "x"), safe(rec.get("warrior"), 40))
    path = os.path.join(folder, base + ".json")
    n = 1
    while os.path.exists(path):          # several reports in the same millisecond (Scout whole team)
        n += 1
        path = os.path.join(folder, "%s_%d.json" % (base, n))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=2, ensure_ascii=False)
    return path


def load_reports(lib):
    """Every report in the library, newest first. Files that cannot be read are skipped."""
    out = []
    if not lib or not os.path.isdir(lib):
        return out
    for root, dirs, files in os.walk(lib):
        dirs[:] = [d for d in dirs if d != "dossiers"]
        for fn in files:
            if not fn.endswith(".json"):
                continue
            path = os.path.join(root, fn)
            try:
                with open(path, encoding="utf-8") as f:
                    rec = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(rec, dict) and rec.get("text") and rec.get("warrior"):
                rec["_path"] = path
                out.append(rec)
    out.sort(key=lambda r: (r.get("created", ""), r.get("_path", "")), reverse=True)
    return out


def title(rec):
    """One-line label for a saved report."""
    return "%s  %s (%s)" % (rec.get("created", "")[:16], rec.get("warrior", "?"), rec.get("team", "?"))
