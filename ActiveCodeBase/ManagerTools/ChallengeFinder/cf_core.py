"""Warrior Optimizer - core logic (no UI).

Reads a server `saves` folder, builds the challenge pool for one arena the same way the server's
/api/challenge/targets endpoint and the client's "Available to Challenge" list do, and runs the
real combat engine against every eligible target.

Nothing here is hard-coded to a machine: the saves folder and the game-engine folder are parameters.
"""
import json
import os
import sys
import zlib

ARENAS = ("normal", "elite", "veteran")
ARENA_LABEL = {"normal": "Regular Arena", "elite": "Elite Spire", "veteran": "Soul Spire"}
INACTIVE_AFTER_TURNS = 3          # server skips normal-arena teams idle for more than this many turns
DEFAULT_SIMS = 50


# --------------------------------------------------------------------------------------- engine
def find_engine_dir(start):
    """Return `start` (or a parent of it) if it holds the game engine (combat.py + warrior.py)."""
    d = os.path.abspath(start)
    for _ in range(4):
        if os.path.isfile(os.path.join(d, "combat.py")) and os.path.isfile(os.path.join(d, "warrior.py")):
            return d
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    return ""


def load_engine(engine_dir):
    """Import warrior + combat from engine_dir. Returns (warrior_module, combat_module)."""
    if engine_dir not in sys.path:
        sys.path.insert(0, engine_dir)
    import warrior as W
    import combat as C
    return W, C


# --------------------------------------------------------------------------------------- reading saves
def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def validate_saves_dir(saves):
    """Returns '' if this looks like a server saves folder, else a message."""
    if not saves or not os.path.isdir(saves):
        return "Folder does not exist."
    if not (os.path.isdir(os.path.join(saves, "teams")) or os.path.isdir(os.path.join(saves, "elite"))
            or os.path.isdir(os.path.join(saves, "veteran"))):
        return "No teams/, elite/ or veteran/ folder in there. Pick the server's saves folder."
    return ""


def _arena_team_dir(saves, arena):
    return os.path.join(saves, "teams") if arena == "normal" else os.path.join(saves, arena, "teams")


def current_turn(saves):
    cfg = _read_json(os.path.join(saves, "league", "config.json")) or {}
    try:
        return int(cfg.get("current_turn", 0) or 0)
    except Exception:
        return 0


def _ai_teams(saves):
    """Active AI teams (saves/league/ai_teams.json); same activation rule as ai_league_teams.py."""
    cfg = _read_json(os.path.join(saves, "league", "config.json")) or {}
    try:
        count = max(1, min(20, int(cfg.get("ai_manager_count", 16))))
    except Exception:
        count = 16
    data = _read_json(os.path.join(saves, "league", "ai_teams.json")) or []
    out = []
    for t in data if isinstance(data, list) else []:
        slot = t.get("ai_slot")
        if not isinstance(slot, int):
            import re
            m = re.match(r"ai_(\d+)", str(t.get("manager_id", "")))
            slot = int(m.group(1)) if m else 0
        if slot < count:
            out.append(t)
    return out


def champion_name(saves, arena):
    """Current champion warrior name for the arena ('' if none; the Soul Spire has no champion challenge)."""
    if arena == "veteran":
        return ""
    path = os.path.join(saves, "champion.json") if arena == "normal" else os.path.join(saves, arena, "champion.json")
    d = _read_json(path)
    if isinstance(d, list):
        d = d[0] if d else {}
    return ((d or {}).get("name") or "").strip()


def _team_warriors(tdata, arena):
    """Living warriors that belong in this arena, as the server's challenge-targets list reads them."""
    out = []
    if arena == "normal":
        for w in tdata.get("warriors", []) or []:
            if not w or w.get("is_dead") or w.get("is_retired"):
                continue
            if (w.get("current_arena") or "normal") != "normal":
                continue
            out.append(w)
    else:
        for w in tdata.get("warriors", []) or []:
            if not w or w.get("is_dead") or w.get("is_retired"):
                continue
            out.append(w)
        for w in tdata.get("archived_warriors", []) or []:
            if not w or not isinstance(w, dict) or w.get("is_dead", True):
                continue
            out.append(w)
    return out


def load_arena(saves, arena):
    """Load every team and living warrior of one arena.

    Returns {"teams": [team summary...], "turn": int, "champion": str}.
    Each team summary: {team_id, team_name, manager_name, is_ai, last_turn_ran, avoid_managers, warriors:[dict]}.
    """
    turn = current_turn(saves)
    teams = []
    seen_ids = set()
    ai = _ai_teams(saves) if arena == "normal" else []
    ai_ids = {t.get("team_id") for t in ai if t.get("team_id")}

    d = _arena_team_dir(saves, arena)
    try:
        names = sorted(os.listdir(d))
    except OSError:
        names = []
    for fn in names:
        if not (fn.startswith("team_") and fn.endswith(".json")):
            continue
        t = _read_json(os.path.join(d, fn))
        if not isinstance(t, dict):
            continue
        tid = t.get("team_id", 0)
        if tid in ai_ids:                 # ai_teams.json is the authoritative copy
            continue
        teams.append(_summ(t, arena, False))
        seen_ids.add(tid)
    for t in ai:
        if t.get("team_id") in seen_ids:
            continue
        teams.append(_summ(t, arena, True))
    return {"teams": teams, "turn": turn, "champion": champion_name(saves, arena)}


def _summ(t, arena, is_ai):
    return {"team_id": t.get("team_id", 0), "team_name": t.get("team_name", "?"),
            "manager_name": t.get("manager_name", "?"), "is_ai": is_ai,
            "last_turn_ran": t.get("last_turn_ran", 0) or 0,
            "avoid_managers": [str(x).lower() for x in (t.get("avoid_managers") or [])],
            "warriors": _team_warriors(t, arena)}


# --------------------------------------------------------------------------------------- challenge pool
def _tier(W, w):
    class _T:
        pass
    o = _T()
    o.recognition = w.get("recognition", 0) or 0
    return W.get_warrior_tier(o)


def _lbl(tier):
    return tier.title()


def build_pool(W, data, arena, my_team, my_warrior, include_champion=True, ignore_inactive=False):
    """Everyone `my_warrior` may challenge in this arena.

    Rules (server /api/challenge/targets + client 'Available to Challenge'):
      - warriors of this arena only; teams of the same manager are excluded; inactive teams skipped
        (normal arena: idle more than 3 turns);
      - regular targets: own tier or one tier above (warrior.challenge_tier_allowed);
      - the champion: only when the challenger's tier is one of the two highest tiers present
        (Soul Spire has no champion challenge).
    Returns list of dicts {warrior, team, tier, is_champion, accept_pct, avoids}.
    """
    turn = data["turn"]
    champ = (data["champion"] or "").lower()
    my_manager = (my_team["manager_name"] or "").lower()
    my_tier = _tier(W, my_warrior)

    cand = []
    for t in data["teams"]:
        if t["team_id"] == my_team["team_id"] or (t["manager_name"] or "").lower() == my_manager:
            continue
        if (arena == "normal" and not ignore_inactive and turn > 0 and t["last_turn_ran"] > 0
                and (turn - t["last_turn_ran"]) > INACTIVE_AFTER_TURNS):
            continue
        for w in t["warriors"]:
            cand.append((w, t))

    tiers_present = set()
    for w, _ in cand:
        tr = _tier(W, w)
        if tr != W.TIER_CHAMPION:
            tiers_present.add(tr)
    top2 = sorted(tiers_present, key=lambda x: W.TIER_ORDER.index(x) if x in W.TIER_ORDER else 999)[:2]

    my_pre = my_warrior.get("presence", 0) or 0
    out = []
    for w, t in cand:
        is_champ = bool(champ and (w.get("name") or "").lower() == champ)
        tr = _tier(W, w)
        if is_champ:
            if not include_champion or my_tier not in top2:
                continue
            base, shown = 100, W.TIER_CHAMPION
        else:
            if not W.challenge_tier_allowed(my_tier, tr):
                continue
            base, shown = 75, tr
        pct = max(5, min(95, base + my_pre - (w.get("presence", 0) or 0)))
        avoids = []
        if (my_warrior.get("name") or "").lower() in [str(x).lower() for x in (w.get("avoid_warriors") or [])]:
            avoids.append("warrior")
        if my_manager and my_manager in t["avoid_managers"]:
            avoids.append("manager")
        out.append({"warrior": w, "team": t, "tier": shown, "is_champion": is_champ, "accept_pct": pct,
                    "avoids": avoids})
    return out, my_tier


def describe(W, entry):
    w, t = entry["warrior"], entry["team"]
    return {"name": w.get("name", "?"), "team": t["team_name"], "manager": t["manager_name"],
            "race": w.get("race", "?"), "tier": _lbl(entry["tier"]), "rec": w.get("recognition", 0) or 0,
            "fights": w.get("total_fights", 0) or 0,
            "record": f'{w.get("wins", 0)}-{w.get("losses", 0)}-{w.get("kills", 0)}',
            "weapon": w.get("primary_weapon", "?"), "champion": entry["is_champion"],
            "accept_pct": entry["accept_pct"], "avoids": ",".join(entry["avoids"])}


# --------------------------------------------------------------------------------------- simulation
_E = {}


def _init_worker(engine_dir):
    """Process-pool initializer: load the engine once per worker and silence its console output."""
    sys.stdout = open(os.devnull, "w")
    _E["W"], _E["C"] = load_engine(engine_dir)


def _reset_narrative():
    """The engine keeps a 'recently used lines' memory (narrative._RECENT_PICKS) that is meant to be cleared once
    per fight but never is. Left alone it shifts the random stream, so identical seeds give different fights.
    Clearing it before every simulated fight makes results repeatable."""
    try:
        import narrative
        narrative.reset_narrative_history()
    except Exception:
        pass


def _seed_for(me_name, opp_name, salt):
    return zlib.crc32((me_name + "|" + opp_name).encode("utf-8")) % 1000003 + salt * 7919


def simulate(task):
    """One matchup: `n` challenge fights, challenger = my warrior. task = dict with me, opp, n, arena, salt."""
    import copy
    import random
    W, C = _E["W"], _E["C"]
    me, opp, n, arena, salt = task["me"], task["opp"], task["n"], task["arena"], task["salt"]
    opp = copy.deepcopy(opp)
    if (opp.get("name") or "") == (me.get("name") or ""):
        opp["name"] = opp["name"] + " (opp)"
    wins = kills = deaths = 0
    minutes = 0
    base = _seed_for(me.get("name", ""), opp.get("name", ""), salt)
    err = ""
    done = 0
    for i in range(n):
        try:
            _reset_narrative()
            random.seed(base + i)
            A = W.Warrior.from_dict(copy.deepcopy(me))
            B = W.Warrior.from_dict(copy.deepcopy(opp))
            r = C.run_fight(A, B, "CHALLENGER", "DEFENDER", "MGR A", "MGR B",
                            fight_type="challenge", challenger_name=A.name, arena=arena)
        except Exception as e:           # never lose the whole scan to one bad warrior
            err = f"{type(e).__name__}: {e}"[:120]
            break
        done += 1
        won = r.winner is A
        wins += won
        minutes += r.minutes_elapsed
        if r.loser_died:
            if won:
                kills += 1
            else:
                deaths += 1
    return {"key": task["key"], "n": done, "wins": wins, "kills": kills, "deaths": deaths,
            "avg_min": (minutes / done) if done else 0.0, "error": err}


def simulate_many(task):
    """One build against several opponents. task: {key, me, opps:[dict...], n, arena, salt}.
    Returns {"key", "per": [per-opponent result dicts in the same order]}."""
    per = []
    for opp in task["opps"]:
        r = simulate({"key": 0, "me": task["me"], "opp": opp, "n": task["n"], "arena": task["arena"],
                      "salt": task["salt"]})
        per.append(r)
    return {"key": task["key"], "per": per}


def sample_fight(engine_dir, me, opp, arena, seed=None):
    """Run one challenge fight in-process and return (won, narrative_text)."""
    import copy
    import random
    W, C = load_engine(engine_dir)
    opp = copy.deepcopy(opp)
    if (opp.get("name") or "") == (me.get("name") or ""):
        opp["name"] += " (opp)"
    _reset_narrative()
    random.seed(seed if seed is not None else random.randrange(1, 10 ** 6))
    A = W.Warrior.from_dict(copy.deepcopy(me))
    B = W.Warrior.from_dict(copy.deepcopy(opp))
    r = C.run_fight(A, B, "CHALLENGER", "DEFENDER", "MGR A", "MGR B",
                    fight_type="challenge", challenger_name=A.name, arena=arena)
    return (r.winner is A), r.narrative
