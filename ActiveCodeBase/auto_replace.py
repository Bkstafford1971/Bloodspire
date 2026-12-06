# =============================================================================
# auto_replace.py - fills the empty slots of AI-autopilot teams by itself
# =============================================================================
# An autopilot team whose warrior died, retired, was promoted or went to a Spire has an empty slot.
# Until now the owner built the replacement by hand (roll, race, stat spend, name). With
# "auto_replace" switched on in saves/league/autopilot.json this module does it right after the turn:
#
#   1. takes the slot's server-issued replacement roll (same rules and same roll registry as a player)
#   2. asks the Replacement Builder (ManagerTools/ReplacementBuilder/rb_suggest.py, run as its own
#      process) for the best race and stat spend; if that is unavailable, spends the points itself
#   3. picks a gender and a unique, clean fantasy name (ai_names.NameGenerator.replacement_name)
#   4. checks everything with the server's own _check_new_warrior and fills the slot with
#      _replace_warrior, exactly like the player endpoint
#
# Loadout is left blank on purpose: the next turn's autopilot.run sees a default-setup warrior and
# chooses strategies, training and the whole loadout (autopilot.setup_new_warrior).
#
# Safety: honours autopilot "enabled", "dry_run" (log only, nothing is touched), per-manager "hold",
# "hold_teams" and "teams". Every failure is logged and skipped; nothing here can fail a turn.
# =============================================================================

import json
import os
import random
import subprocess
import sys
import time
from typing import Callable, Dict, List, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SUGGEST_SCRIPT = os.path.join(BASE_DIR, "ManagerTools", "ReplacementBuilder", "rb_suggest.py")
SUGGEST_TIMEOUT = 120          # seconds; a normal call takes a few seconds
ATTRS = ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]
_PRIORITY = ["strength", "constitution", "dexterity", "intelligence", "presence", "size"]


def needs_replacing(w) -> bool:
    """Same test the server uses before it will replace a warrior."""
    if w is None:
        return True
    return bool(getattr(w, "is_dead", False) or getattr(w, "is_retired", False)
                or getattr(w, "ascended_to_monster", False) or getattr(w, "is_promoted", False)
                or getattr(w, "current_arena", "normal") in ("elite", "veteran"))


def suggest_build(base: Dict[str, int], saves_dir: str = None) -> dict:
    """Ask the Replacement Builder for a race and stat spend. Returns its JSON dict, or
    {"ok": False, "error": ...} when the tool is missing, slow or has too little history."""
    if not os.path.isfile(SUGGEST_SCRIPT):
        return {"ok": False, "error": "ManagerTools/ReplacementBuilder/rb_suggest.py is not installed"}
    cmd = [sys.executable, SUGGEST_SCRIPT, "--roll", ",".join(str(int(base[a])) for a in ATTRS)]
    if saves_dir:
        cmd += ["--saves", saves_dir]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=SUGGEST_TIMEOUT, cwd=BASE_DIR)
        line = (r.stdout or "").strip().splitlines()[-1:]
        return json.loads(line[0]) if line else {"ok": False, "error": (r.stderr or "no output").strip()[-200:]}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "suggestion timed out"}
    except Exception as e:
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}


def fallback_build(base: Dict[str, int], rr) -> Dict[str, int]:
    """A legal spend of the rollup points when no suggestion is available: keep raising the lowest
    attribute that still has room, ties going to strength, constitution, dexterity first."""
    final = {a: int(base[a]) for a in ATTRS}
    for _ in range(rr.ROLLUP_POINTS):
        room = [a for a in ATTRS if (final[a] - int(base[a])) < rr.max_addable(base, a)
                and final[a] < rr.STAT_MAX]
        if not room:
            break
        a = min(room, key=lambda x: (final[x], _PRIORITY.index(x)))
        final[a] += 1
    return final


def run(turn_num: int, live_teams: dict, managers: dict, *, check_new_warrior: Callable,
        replace_warrior: Callable, roll_registry: Callable, log_activity: Callable = None) -> Tuple[List[str], List[int]]:
    """Fill the empty slots of every autopilot team. `live_teams` maps team id -> Team object (as of
    the end of the turn; the teams are already saved). Returns (summary lines, team ids changed)."""
    import autopilot
    from ai_names import NameGenerator, make_registry
    from races import list_playable_races
    from team import TEAM_SIZE

    cfg = autopilot.load_config()
    if not cfg.get("enabled") or not cfg.get("auto_replace", False):
        return [], []
    dry = bool(cfg.get("dry_run", True))
    summary, changed = [], []
    rr = None
    registry = None
    playable = list(list_playable_races())

    for mid, mcfg in (cfg.get("managers") or {}).items():
        mid = str(mid)
        if mcfg.get("auto_replace", True) is False or mid not in managers:
            continue
        for tid_raw in managers[mid].get("team_ids", []):
            try:
                tid = int(tid_raw)
            except (TypeError, ValueError):
                continue
            team = live_teams.get(tid)
            if team is None or not autopilot._team_enabled(mcfg, tid):
                continue
            slots = []
            for slot in range(TEAM_SIZE):
                w = team.warriors[slot] if slot < len(team.warriors) else None
                if needs_replacing(w):
                    slots.append((slot, getattr(w, "name", "(empty)")))
            for slot, old_name in slots:
                tag = "%s slot %d (%s)" % (getattr(team, "team_name", tid), slot, old_name)
                entry = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "turn": turn_num, "manager": mid,
                         "team_id": tid, "slot": slot, "warrior": old_name, "dry_run": dry}
                if dry:
                    autopilot._log(dict(entry, change="auto_replace: WOULD replace this slot"))
                    summary.append("[dry run] would replace " + tag)
                    continue
                try:
                    rr = rr or roll_registry()
                    registry = registry if registry is not None else make_registry()
                    roll = rr.get_replacement_roll(mid, tid, slot)
                    base = roll["base"]
                    rng = random.Random("autoreplace:%s:%s:%s:%s" % (turn_num, mid, tid, slot))
                    gender = rng.choice(["Male", "Female"])
                    sug = suggest_build(base)
                    source = "Replacement Builder"
                    if sug.get("ok") and sug.get("race") in playable:
                        race, final = sug["race"], {a: int(sug["final"][a]) for a in ATTRS}
                    else:
                        race, final = "Human", fallback_build(base, rr)
                        source = "fallback (%s)" % (sug.get("error") or "no suggestion")
                    gen = NameGenerator(seed="autoreplace-name:%s:%s:%s:%s" % (turn_num, mid, tid, slot),
                                        shared=registry, load_existing=False)
                    name = gen.replacement_name(gender)
                    wd = dict(final, name=name, race=race, gender=gender, roll_id=roll["roll_id"])
                    ok, res = check_new_warrior(wd, lambda rid: rr.find_replacement_roll(mid, tid, slot, rid), rr)
                    if not ok and source == "Replacement Builder":      # suggestion was not legal: spend it ourselves
                        wd.update(fallback_build(base, rr))
                        source = "fallback (suggestion rejected: %s)" % res
                        ok, res = check_new_warrior(wd, lambda rid: rr.find_replacement_roll(mid, tid, slot, rid), rr)
                    if not ok:
                        raise ValueError(res)
                    ok2, w, old = replace_warrior(tid, slot, res, rr, mid, team=team)
                    if not ok2:
                        raise ValueError(w)
                except Exception as e:
                    autopilot._log(dict(entry, error="auto_replace failed: %s" % e))
                    print("  [AUTO-REPLACE] %s: skipped (%s)" % (tag, e))
                    continue
                changed.append(tid)
                detail = "%s: %s the %s replaces %s via %s" % (tag, name, race, old_name, source)
                autopilot._log(dict(entry, change="auto_replace: " + detail, race=race, stats=final, name=name))
                summary.append(detail)
                print("  [AUTO-REPLACE] " + detail)
                if log_activity:
                    try:
                        log_activity("warrior_replaced", mid, managers[mid].get("manager_name", ""),
                                     "AUTO: Team %s slot %s: %s replaces %s" % (tid, slot, name, old_name))
                    except Exception:
                        pass
    return summary, sorted(set(changed))
