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
# Two passes use the same rules (_fill_slot):
#   * run()               after the fights: fills slots opened DURING the turn (deaths, promotions).
#   * fill_before_turn()  before the fights: fills slots that were ALREADY open when the turn started
#                         (a team with an open slot has no auto-carry upload and, with fewer than 5 active
#                         warriors, would be skipped by the server and never reached by run()). It also
#                         creates or patches the team's upload so the team plays this same turn.
#                         A team with "Run Next Turn" off is filled too but stays paused (no upload made).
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


def _dict_needs_replacing(w) -> bool:
    """needs_replacing() for a warrior as it sits in an upload (a dict)."""
    if not w:
        return True
    return bool(w.get("is_dead") or w.get("is_retired") or w.get("ascended_to_monster") or w.get("is_promoted")
                or (w.get("current_arena") or "normal") in ("elite", "veteran"))


def _fill_slot(turn_num, mid, tid, slot, team, old_name, *, check_new_warrior, replace_warrior, rr, registry,
               playable):
    """Roll, build, name, validate and place one replacement. Returns (name, race, final stats, source, old_name)
    or raises ValueError/anything on failure (the caller logs and skips)."""
    from ai_names import NameGenerator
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
    return name, race, final, source, old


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
                    name, race, final, source, old = _fill_slot(
                        turn_num, mid, tid, slot, team, old_name, check_new_warrior=check_new_warrior,
                        replace_warrior=replace_warrior, rr=rr, registry=registry, playable=playable)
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


def fill_before_turn(turn_num: int, uploads: dict, managers: dict, *, check_new_warrior: Callable,
                     replace_warrior: Callable, roll_registry: Callable, save_upload: Callable,
                     load_team: Callable, log_activity: Callable = None) -> Tuple[List[str], List[int]]:
    """Before the fights: fill slots that were already open when the turn started, so the team plays this
    turn instead of being skipped for having fewer than 5 active warriors.

    `uploads` (key "{manager}_team{id}" -> upload dict) is updated in place and saved through `save_upload`.
    A team that has an upload this turn gets the new warrior patched into it (the owner's other settings stay);
    a team with no upload (auto-carry skips a team with a fallen warrior) gets an auto-carry style one built from
    the saved team. Teams with "Run Next Turn" off get their open slots filled but no new upload (they stay
    paused), and a team whose upload already has five healthy warriors is left alone. Returns (summary lines, team ids changed)."""
    import autopilot
    from ai_names import make_registry
    from races import list_playable_races
    from team import TEAM_SIZE

    cfg = autopilot.load_config()
    if not cfg.get("enabled") or not cfg.get("auto_replace", False):
        return [], []
    dry = bool(cfg.get("dry_run", True))
    summary, changed = [], []
    rr = registry = None
    playable = list(list_playable_races())
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")

    for mid, mcfg in (cfg.get("managers") or {}).items():
        mid = str(mid)
        if mcfg.get("auto_replace", True) is False or mid not in managers:
            continue
        for tid_raw in managers[mid].get("team_ids", []):
            try:
                tid = int(tid_raw)
            except (TypeError, ValueError):
                continue
            if not autopilot._team_enabled(mcfg, tid):
                continue
            key = "%s_team%s" % (mid, tid)
            upload = uploads.get(key)
            if upload is not None and not isinstance(upload.get("team"), dict):
                continue
            try:
                team = load_team(tid)
            except Exception:
                continue                       # no saved team to work from
            # "Run Next Turn" off (the owner, or the 3-turn auto-run limit): the open slots are still filled so the
            # team is ready, but it stays paused, so no new upload is made for it (the server skips it anyway).
            paused = not getattr(team, "auto_upload_enabled", True)
            ws = list(team.warriors or [])
            open_disk = [s for s in range(TEAM_SIZE) if needs_replacing(ws[s] if s < len(ws) else None)]
            if upload is not None:
                uws = upload["team"].get("warriors") or []
                open_up = {s for s in range(TEAM_SIZE) if _dict_needs_replacing(uws[s] if s < len(uws) else None)}
                slots = [s for s in open_disk if s in open_up]
            else:
                slots = open_disk
            if not slots:
                continue
            tname = getattr(team, "team_name", tid)
            filled = []
            for slot in slots:
                old_name = getattr(ws[slot] if slot < len(ws) else None, "name", "(empty)")
                tag = "%s slot %d (%s)" % (tname, slot, old_name)
                entry = {"ts": stamp, "turn": turn_num, "manager": mid, "team_id": tid, "slot": slot,
                         "warrior": old_name, "dry_run": dry}
                if dry:
                    autopilot._log(dict(entry, change="auto_replace (before turn): WOULD replace this slot"))
                    summary.append("[dry run] would replace " + tag + " before the turn")
                    continue
                try:
                    rr = rr or roll_registry()
                    registry = registry if registry is not None else make_registry()
                    name, race, final, source, old = _fill_slot(
                        turn_num, mid, tid, slot, team, old_name, check_new_warrior=check_new_warrior,
                        replace_warrior=replace_warrior, rr=rr, registry=registry, playable=playable)
                except Exception as e:
                    autopilot._log(dict(entry, error="auto_replace (before turn) failed: %s" % e))
                    print("  [AUTO-REPLACE] %s: skipped (%s)" % (tag, e))
                    continue
                filled.append(slot)
                detail = "%s: %s the %s replaces %s via %s (before the turn)" % (tag, name, race, old_name, source)
                autopilot._log(dict(entry, change="auto_replace (before turn): " + detail, race=race,
                                    stats=final, name=name))
                summary.append(detail)
                print("  [AUTO-REPLACE] " + detail)
                if log_activity:
                    try:
                        log_activity("warrior_replaced", mid, managers[mid].get("manager_name", ""),
                                     "AUTO: Team %s slot %s: %s replaces %s" % (tid, slot, name, old_name))
                    except Exception:
                        pass
            if not filled:
                continue
            changed.append(tid)
            # `team` was updated in place and saved by replace_warrior. Put it into this turn's upload.
            fresh = team.to_dict()
            if upload is not None:
                up_team = upload["team"]
                uw = list(up_team.get("warriors") or [])
                while len(uw) < TEAM_SIZE:
                    uw.append(None)
                for slot in filled:
                    uw[slot] = fresh["warriors"][slot]
                up_team["warriors"] = uw
                up_team["archived_warriors"] = fresh.get("archived_warriors", up_team.get("archived_warriors"))
                up_team["pending_replacements"] = fresh.get("pending_replacements", {})
                upload["team"] = up_team
            elif paused:
                continue                       # nothing to patch and the team is paused: leave it sitting out
            else:
                upload = {"manager_id": mid, "manager_name": managers[mid].get("manager_name", ""), "team_id": tid,
                          "team": fresh, "uploaded_at": "%s (auto-replace)" % stamp,
                          "auto_upload_enabled": fresh.get("auto_upload_enabled", True), "auto_uploaded": True}
            uploads[key] = upload
            save_upload(turn_num, mid, upload)
    return summary, sorted(set(changed))
