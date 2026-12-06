"""rb_data.py - read finished and living warriors from a Bloodspire saves folder (no UI, standard library only).

A warrior record keeps `initial_stats`: the six attributes at the moment the warrior was created, AFTER the 16 extra
points were spent. (The raw 55-point roll itself is not stored.) The record also keeps wins, losses, kills, total
fights, and how the career ended, which is what we learn from.
"""
import glob
import json
import os

ATTRS = ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]
SHORT = {"strength": "STR", "dexterity": "DEX", "constitution": "CON", "intelligence": "INT", "presence": "PRE", "size": "SIZ"}
RACES = ["Human", "Dwarf", "Elf", "Half-Elf", "Half-Orc", "Halfling", "Gnome", "Goblin", "Lizardfolk", "Tabaxi"]

ROLL_TOTAL = 55          # the random roll
EXTRA_POINTS = 16        # points the manager adds
FINAL_TOTAL = ROLL_TOTAL + EXTRA_POINTS
ROLL_MIN, ROLL_MAX = 3, 21
MAX_ADD = 7              # most points one stat may receive
STAT_CEILING = 25

TEAM_GLOBS = ["teams/team_*.json", "elite/teams/team_*.json", "veteran/teams/team_*.json", "team_*.json"]


def find_team_files(saves_dir):
    out = []
    for g in TEAM_GLOBS:
        out.extend(sorted(glob.glob(os.path.join(saves_dir, *g.split("/")))))
    return out


def _norm(name):
    """Manager names compared without case, spaces or punctuation: "Grey Phantom", "GreyPhantom" and "grey_phantom" match."""
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


def empty_slots(saves_dir, names, extra_dirs=()):
    """Slots of the named managers that need a replacement: a warrior there is dead or retired.
    -> [{"team", "arena", "replaces", "race"}]. Reads the team files of the saves folder and of any extra folders (your own
    manager folders), listing each slot once."""
    want = {_norm(n) for n in names if _norm(n)}
    out, seen = [], set()
    paths = []
    for d in [saves_dir] + [x for x in extra_dirs if x]:
        if d and os.path.isdir(d):
            paths += find_team_files(d)
    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                t = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(t, dict) or _norm(t.get("manager_name", "")) not in want:
            continue
        low = path.replace("\\", "/").lower()
        arena = "Elite Spire" if "/elite/" in low else "Soul Spire" if "/veteran/" in low else "Regular arena"
        for w in t.get("warriors") or []:
            if isinstance(w, dict) and w.get("name") and (w.get("is_dead") or w.get("is_retired")):
                key = (_norm(t.get("team_name") or t.get("team_id")), arena, w["name"])
                if key in seen:
                    continue
                seen.add(key)
                out.append({"team": str(t.get("team_name") or t.get("team_id") or "?"), "arena": arena,
                            "replaces": w["name"], "race": w.get("race") or ""})
    return out


def check_saves_dir(path):
    """Return (ok, message). A usable folder has at least one team file."""
    if not path or not os.path.isdir(path):
        return False, "That folder does not exist."
    n = len(find_team_files(path))
    if n == 0:
        return False, "No team files found. Pick the saves folder that contains a 'teams' folder."
    return True, "%d team files found." % n


def _status(w, bucket):
    if bucket == "fallen_warriors" or w.get("is_dead"):
        return "Died"
    if bucket == "archived_warriors":
        if w.get("is_retired") or w.get("archived_retired"):
            return "Retired"
        if w.get("is_promoted") or w.get("archived_promoted"):
            return "Promoted"
        return "Archived"
    return "Active"


def creation_build(w):
    """The warrior's stats as created (after the 16 points). Returns (stats, source) or (None, reason).

    Newer records store `initial_stats`. Older ones do not, but keep `attribute_gains` (training gains since creation), and
    final stats minus gains gives the creation build back (checked: it matches the saved value for 98% of warriors that
    have both, and reconstructs to exactly 71 points for nearly all that have only gains).
    """
    ini = w.get("initial_stats")
    if isinstance(ini, dict) and all(isinstance(ini.get(a), (int, float)) for a in ATTRS):
        stats, src = {a: int(ini[a]) for a in ATTRS}, "saved"
    else:
        gains = w.get("attribute_gains")
        if not isinstance(gains, dict) or not all(isinstance(w.get(a), (int, float)) for a in ATTRS):
            return None, "no_stats"
        stats = {a: int(w[a]) - int(gains.get(a) or 0) for a in ATTRS}
        src = "reconstructed"
    if sum(stats.values()) != FINAL_TOTAL or any(v < ROLL_MIN or v > STAT_CEILING for v in stats.values()):
        return None, "other_total"
    return stats, src


def load_builds(folders):
    """Every warrior with a usable creation build, from one folder or a list of folders (first folder wins on duplicates).

    Returns (builds, info). `info` counts what was found and what was left out, so the window can explain coverage.
    """
    if isinstance(folders, str):
        folders = [folders]
    builds, seen = [], set()
    info = {"files": 0, "warriors": 0, "used": 0, "saved": 0, "reconstructed": 0, "no_stats": 0, "other_total": 0,
            "duplicates": 0, "by_status": {}, "by_folder": {}}
    for folder in folders:
        if not folder:
            continue
        files = find_team_files(folder)
        info["files"] += len(files)
        info["by_folder"][folder] = 0
        for fp in files:
            try:
                with open(fp, encoding="utf-8") as f:
                    team = json.load(f)
            except (OSError, ValueError):
                continue
            mgr = str(team.get("manager_name") or "")
            for bucket in ("warriors", "archived_warriors", "fallen_warriors"):
                for w in team.get(bucket) or []:
                    if not isinstance(w, dict):
                        continue
                    status = _status(w, bucket)
                    info["warriors"] += 1
                    stats, src = creation_build(w)
                    if stats is None:
                        info[src] += 1
                        continue
                    key = (w.get("warrior_id"), w.get("name"), mgr)
                    if key in seen:
                        info["duplicates"] += 1
                        continue
                    seen.add(key)
                    wins, losses = int(w.get("wins") or 0), int(w.get("losses") or 0)
                    fights = max(wins + losses, int(w.get("total_fights") or 0))
                    builds.append({
                        "name": str(w.get("name") or "?"), "manager": mgr, "team": str(team.get("team_name") or ""),
                        "race": str(w.get("race") or ""), "stats": stats, "wins": wins, "losses": losses,
                        "kills": int(w.get("kills") or 0), "fights": fights, "status": status,
                        "weapon": str(w.get("primary_weapon") or ""), "style": str(w.get("armor") or ""), "helm": str(w.get("helm") or ""),
                        "bucket": bucket, "source": src,
                    })
                    info["used"] += 1
                    info[src] += 1
                    info["by_status"][status] = info["by_status"].get(status, 0) + 1
                    info["by_folder"][folder] += 1
    info["builds"] = info["used"]
    return builds, info
