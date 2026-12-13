# =============================================================================
# roll_registry.py - Server-side record of the stat rolls it has handed out
# =============================================================================
# A new warrior's starting stats are random. The server remembers each roll it
# issues (per manager) so that, when a team or replacement warrior is created,
# the submitted stats can be checked against the roll plus the 16 allowed
# points. Rolls are also sticky: asking again returns the same roll, so
# clearing the client cache is not a way to re-roll. Replacement warriors get
# exactly one re-roll.
#
# Three separate pools, so the same stats never turn up in two places (balance round 2026-12-13):
#   "team"          : one set of 5 per manager, for creating a NEW team
#                     (refreshed each turn if unused)
#   "team_replace"  : one set of 5 per manager AND team slot, for replacing a whole team
#                     (refreshed each turn if unused)
#   "replacement"   : one roll per manager, team and warrior slot (replacing one warrior).
#                     It is STATIC: it never refreshes with time, so waiting a turn gains
#                     nothing. The player gets that roll plus exactly one re-roll.
# =============================================================================

import json
import os
import threading
import time
import uuid
from typing import Dict, List, Optional

from warrior import (
    ATTRIBUTES, ROLLUP_POINTS, STAT_MAX, STAT_MIN, generate_base_stats, max_addable,
)

_lock = threading.RLock()
_PATH: Optional[str] = None


_CONFIG_PATH: Optional[str] = None


def configure(saves_dir: str) -> None:
    """Point the registry at the saves folder (called once at server start)."""
    global _PATH, _CONFIG_PATH
    _PATH = os.path.join(saves_dir, "pending_rolls.json")
    _CONFIG_PATH = os.path.join(saves_dir, "league", "config.json")


def _current_turn() -> Optional[int]:
    """The regular arena's current turn number (it goes up when a turn finishes),
    read from the league config. None if it can't be read, in which case team
    roll sets simply stay as they are (never refreshed by mistake)."""
    if not _CONFIG_PATH:
        return None
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            return int(json.load(f).get("current_turn"))
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _load() -> dict:
    if _PATH and os.path.exists(_PATH):
        try:
            with open(_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            pass
    return {"team": {}, "team_replace": {}, "replacement": {}}


def _pool(data: dict, manager_id: str, replace_team_id=None):
    """(bucket dict, key) for a team roll set: the new-team pool, or the pool of one team being replaced."""
    if replace_team_id is None:
        return data.setdefault("team", {}), str(manager_id)
    return data.setdefault("team_replace", {}), f"{manager_id}:{int(replace_team_id)}"


def _stale(entry: dict, turn) -> bool:
    """True when `entry` was issued in an earlier turn. An entry from before turn tracking existed is stamped
    with the current turn (so nobody's roll is swapped mid-build) and refreshes after the next turn."""
    if turn is None:
        return False
    if entry.get("issued_turn") is None:
        entry["issued_turn"] = turn
        return False
    return entry["issued_turn"] != turn


def _save(data: dict) -> None:
    if not _PATH:
        return
    os.makedirs(os.path.dirname(_PATH), exist_ok=True)
    tmp = _PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, _PATH)


def _new_roll() -> dict:
    return {"roll_id": uuid.uuid4().hex, "base": generate_base_stats()}


# ---------------------------------------------------------------------------
# ISSUING
# ---------------------------------------------------------------------------

def get_team_rolls(manager_id: str, count: int, replace_team_id=None) -> List[dict]:
    """Return this manager's pending set of rolls for a new team (replace_team_id None), or for
    replacing the given team (its own separate set), creating it the first time. Within one turn
    the same set is returned every time, so asking again is no way to re-roll. Once a turn has run,
    an unused set is thrown away and the next request gets a brand-new one. The set is kept until
    the team is created."""
    with _lock:
        data = _load()
        bucket, key = _pool(data, manager_id, replace_team_id)
        entry = bucket.get(key)
        turn = _current_turn()
        if entry and len(entry.get("rolls", [])) == count:
            was = entry.get("issued_turn")
            if _stale(entry, turn):
                entry = None    # a turn has run since it was issued: refresh
            elif was is None and turn is not None:
                _save(data)     # persist the stamp
        if not entry or len(entry.get("rolls", [])) != count:
            entry = {"rolls": [_new_roll() for _ in range(count)], "issued_at": time.time(),
                     "issued_turn": turn}
            bucket[key] = entry
            _save(data)
        return entry["rolls"]


def get_replacement_roll(manager_id: str, team_id: int, slot: int, reroll: bool = False) -> dict:
    """Return the pending roll for a replacement warrior. `reroll` hands out one
    new roll; after that the roll is locked and further requests return it. The roll
    is static: it stays the same, turn after turn, until the warrior is replaced."""
    key = f"{manager_id}:{team_id}:{slot}"
    with _lock:
        data = _load()
        entry = data["replacement"].get(key)
        denied = False
        if entry is None:
            entry = {**_new_roll(), "rerolled": False, "issued_at": time.time()}
            data["replacement"][key] = entry
        elif reroll:
            if entry.get("rerolled"):
                denied = True
            else:
                entry = {**_new_roll(), "rerolled": True, "issued_at": time.time()}
                data["replacement"][key] = entry
        _save(data)
        return {"roll_id": entry["roll_id"], "base": entry["base"],
                "rerolled": bool(entry.get("rerolled")), "reroll_denied": denied}


# ---------------------------------------------------------------------------
# CHECKING + CONSUMING
# ---------------------------------------------------------------------------

def final_stats(base: Dict[str, int], submitted: dict) -> Dict[str, int]:
    """Check `submitted` (final attribute values) is `base` plus a legal spend of
    the rollup points. Returns the stats as ints; raises ValueError if illegal."""
    stats = {}
    spent = 0
    for attr in ATTRIBUTES:
        try:
            final = int(submitted[attr])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"Missing or invalid {attr}.")
        added = final - int(base[attr])
        if added < 0:
            raise ValueError(f"{attr.capitalize()} is below the rolled value.")
        if added > max_addable(base, attr):
            raise ValueError(f"{attr.capitalize()} has too many points added.")
        if not (STAT_MIN <= final <= STAT_MAX):
            raise ValueError(f"{attr.capitalize()} is out of range.")
        spent += added
        stats[attr] = final
    if spent != ROLLUP_POINTS:
        raise ValueError(f"Exactly {ROLLUP_POINTS} points must be spent (got {spent}).")
    return stats


def find_team_roll(manager_id: str, roll_id, replace_team_id=None) -> Optional[dict]:
    with _lock:
        bucket, key = _pool(_load(), manager_id, replace_team_id)
        entry = bucket.get(key)
        for r in (entry or {}).get("rolls", []):
            if r.get("roll_id") == roll_id:
                return r
    return None


def consume_team_rolls(manager_id: str, replace_team_id=None) -> None:
    with _lock:
        data = _load()
        bucket, key = _pool(data, manager_id, replace_team_id)
        if bucket.pop(key, None) is not None:
            _save(data)


def find_replacement_roll(manager_id: str, team_id: int, slot: int, roll_id) -> Optional[dict]:
    with _lock:
        entry = _load()["replacement"].get(f"{manager_id}:{team_id}:{slot}")
        if entry and entry.get("roll_id") == roll_id:
            return entry
    return None


def consume_replacement_roll(manager_id: str, team_id: int, slot: int) -> None:
    with _lock:
        data = _load()
        if data["replacement"].pop(f"{manager_id}:{team_id}:{slot}", None) is not None:
            _save(data)
