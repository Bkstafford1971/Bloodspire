"""sd_scout.py - make a scouting report on any warrior without running a turn (no UI).

Uses the game's own generator (scout_report.generate_scout_report), so the wording and structure match a real turn report.
Nothing here writes to the saves folder or edits the game files.

    import sd_scout as S
    scout = S.load_scout_module(game_folder)
    rows = S.warrior_rows(oi_profiles.load_world(saves))
    text = S.make_report(scout, row, fight_index, "veteran", "Old Corwin", accurate=False, saves=saves)
"""
import copy
import glob
import json
import os
import sys

ARENA_NAME = {"normal": "Regular arena", "elite": "Elite Spire", "veteran": "Soul Spire"}
PERSONAS = ("veteran", "academic", "street", "rookie")


class ScoutError(Exception):
    pass


def load_scout_module(engine_dir):
    """Import scout_report.py from the game folder."""
    path = os.path.join(engine_dir or "", "scout_report.py")
    if not engine_dir or not os.path.isfile(path):
        raise ScoutError("scout_report.py was not found in the game folder. Set the game folder (the one with combat.py).")
    if engine_dir not in sys.path:
        sys.path.insert(0, engine_dir)
    import importlib
    mod = importlib.import_module("scout_report")
    if not hasattr(mod, "generate_scout_report"):
        raise ScoutError("That scout_report.py has no generate_scout_report().")
    return mod


# ---------------------------------------------------------------------------------------- the picker list
def warrior_rows(world, include_past=False):
    """One row per warrior: {"name","race","team","team_id","manager","arena","wins","losses","kills","fights","status","raw"}."""
    rows = []
    for t in world["teams"]:
        for w in t.warriors:
            rows.append(_row(w.raw, t, w.arena, "living"))
        if include_past:
            for raw in t.archive:
                rows.append(_row(raw, t, raw.get("current_arena") or "normal", _past(raw)))
    return rows


def _past(raw):
    return "dead" if raw.get("is_dead") else "retired" if raw.get("is_retired") else "archived"


def _row(raw, team, arena, status):
    return {"name": raw.get("name", "?"), "race": raw.get("race", "?"), "team": team.team_name, "team_id": team.team_id,
            "manager": team.manager, "arena": arena, "wins": raw.get("wins", 0) or 0, "losses": raw.get("losses", 0) or 0,
            "kills": raw.get("kills", 0) or 0, "fights": raw.get("total_fights", 0) or 0, "status": status, "raw": raw}


def fight_label(f):
    r = str(f.get("result", "?")).upper()
    extra = " (killed them)" if f.get("opponent_slain") else " (was slain)" if f.get("warrior_slain") else ""
    return "turn %s: %s vs %s (%s)%s" % (f.get("turn", "?"), r, f.get("opponent_name", "?"), f.get("opponent_race", "?"), extra)


# ---------------------------------------------------------------------------------------- the fight log
def _strip_strategy_table(narrative):
    hdr = f"{'TRIGGER':<42}{'FIGHTING STYLE':<20}{'LEVEL':>5}  {'AIMING POINT':<16}{'DEFENSE POINT'}"
    if hdr not in narrative:
        return narrative
    hdr_idx = narrative.find(hdr)
    sep_start = narrative.rfind("\n\n", 0, hdr_idx)
    if sep_start < 0:
        sep_start = narrative.rfind("\n", 0, hdr_idx)
        sep_start = 0 if sep_start < 0 else sep_start + 1
    else:
        sep_start += 2
    strat_end = narrative.find("\n\n", hdr_idx)
    if strat_end < 0:
        strat_end = len(narrative)
    return narrative[:sep_start] + narrative[strat_end:]


def _strip_training_block(narrative):
    idx = narrative.find(" has trained in")
    if idx < 0:
        return narrative
    line_start = narrative.rfind("\n", 0, idx)
    line_start = 0 if line_start < 0 else line_start + 1
    sep_start = narrative.rfind("\n\n", 0, line_start)
    cut = sep_start if sep_start >= 0 else line_start
    return narrative[:cut].rstrip("\n")


_RESULT_CACHE = {}   # result file path -> (modified time, parsed JSON); bulk scouting reads each file once


def _read_result(path):
    try:
        mtime = os.path.getmtime(path)
        hit = _RESULT_CACHE.get(path)
        if hit and hit[0] == mtime:
            return hit[1]
        with open(path, encoding="utf-8") as f:
            rd = json.load(f)
    except (OSError, ValueError):
        return None
    _RESULT_CACHE[path] = (mtime, rd)
    return rd


def clear_cache():
    _RESULT_CACHE.clear()


def find_fight_log(saves, arena, warrior_name, fight):
    """The play-by-play of that fight if a saved result file still has it, else "". Strategy tables and training are removed,
    as the game does for scouts."""
    if not fight or not fight.get("turn"):
        return ""
    base = saves if arena == "normal" or arena not in ("elite", "veteran") else os.path.join(saves, arena)
    folder = os.path.join(base, "league" if arena == "normal" or arena not in ("elite", "veteran") else "",
                          "turn_%04d" % int(fight["turn"]))
    fid = str(fight.get("fight_id", ""))
    for path in sorted(glob.glob(os.path.join(folder, "result_*.json"))):
        rd = _read_result(path)
        if rd is None:
            continue
        logs = rd.get("fight_logs") or {}
        for b in rd.get("bouts") or []:
            if str(b.get("warrior_name", "")).upper() == warrior_name.upper() and (not fid or str(b.get("fight_id", "")) == fid):
                text = logs.get(str(b.get("fight_id", "")))
                if text:
                    return _strip_training_block(_strip_strategy_table(text))
    return ""


# ---------------------------------------------------------------------------------------- your own scout
def my_scout(folders, manager=None):
    """(name, type) of the scout on the newest scout report found in the given folders' result files, or (None, None).
    Works with a server saves folder (league/turn_*/result_*.json, filtered to `manager`) and with a manager-files folder
    (results/team_*_turn_*.json, which are all yours)."""
    best = (-1, None, None)
    paths = []
    for d in folders:
        if d and os.path.isdir(d):
            paths += sorted(glob.glob(os.path.join(d, "league", "turn_*", "result_*.json")))[-80:]
            paths += sorted(glob.glob(os.path.join(d, "results", "team_*_turn_*.json")))[-80:]
    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                rd = json.load(f)
        except (OSError, ValueError):
            continue
        if "results" not in path.replace("\\", "/") and str(rd.get("manager_name", "")).strip().lower() != str(manager or "").strip().lower():
            continue
        turn = int(rd.get("turn") or 0)
        for r in rd.get("scout_reports") or []:
            if r.get("scout_name") and r.get("scout_type") and turn >= best[0]:
                best = (turn, r["scout_name"], r["scout_type"])
    return best[1], best[2]


# ---------------------------------------------------------------------------------------- the report
def make_report(scout, row, fight_index, persona, scout_name, accurate=True, saves=None, with_log=True, default_row=False):
    """Returns (text, note). fight_index: index into the warrior's fight_history, or None for 'no fight'.
    accurate=True keeps the game's scout mistakes; False turns them off for this one report.
    The game's writer describes the FIRST row of the strategy table (slot 1). default_row=True moves the "Always (Default Loop)"
    row to the front of this copy, so the style, activity and aim lines describe the row that fires most fights."""
    raw = copy.deepcopy(row["raw"])
    if default_row:
        rows = [r for r in (raw.get("strategies") or []) if isinstance(r, dict)]
        dflt = next((r for r in reversed(rows) if str(r.get("trigger", "")).startswith("Always")), None)
        if dflt is not None:
            raw["strategies"] = [dflt] + [r for r in rows if r is not dflt]
    history = [f for f in (raw.get("fight_history") or []) if isinstance(f, dict)]
    fight = history[fight_index] if fight_index is not None and 0 <= fight_index < len(history) else None
    narrative, note = "", ""
    if fight and with_log and saves:
        narrative = find_fight_log(saves, row["arena"], row["name"], fight)
        if not narrative:
            note = "The play-by-play of that fight is not in the saves, so the report has no full fight log."
    persona = persona if persona in scout.PERSONA_TYPES else "veteran"
    saved_rates, saved_stat = copy.deepcopy(scout._ERROR_RATES), scout._get_observed_stat
    try:
        if not accurate:
            for p in scout._ERROR_RATES.values():
                for k in p:
                    p[k] = 0.0
            scout._get_observed_stat = lambda value, min_val=1, max_val=25: max(min_val, min(max_val, value))
        text = scout.generate_scout_report(
            raw, fight, row["team"], scout_name=scout_name or None, scout_type=persona, fight_narrative=narrative or None,
            is_debut_fight=(len(history) == 1), arena=row["arena"])
    finally:
        scout._ERROR_RATES.clear()
        scout._ERROR_RATES.update(saved_rates)
        scout._get_observed_stat = saved_stat
    if default_row:
        text = "[Scout Desk: the style, activity and aim below describe the warrior's default (Always) row, not strategy slot 1 as a turn report would.]\n" + text
    return text, note
