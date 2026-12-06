"""rb_suggest.py - headless Replacement Builder: the best race and stat spend for one stat roll.

    python rb_suggest.py --roll 11,9,10,9,8,8 [--saves DIR] [--engine DIR] [--count 1] [--race Human]

The roll is the six rolled attributes in the order of rb_data.ATTRS (strength, dexterity, constitution,
intelligence, presence, size). Prints ONE JSON object on stdout and exits 0 when it found a suggestion:

  {"ok": true, "race": "Gnome", "final": {...}, "adds": {...}, "grade": "B", "win_est": 60.6,
   "confidence": 48.5, "weapon": "Long Sword", "armor": "...", "helm": "...", "seconds": 3.1}

or {"ok": false, "error": "..."} (exit 1). It uses the same Advisor as the Replacement Builder window
and learns from the team files in the saves folder. The league server calls this as a separate process
so none of it can interfere with the server. Standard library only (no Tk).
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, TOOLS)

import tool_paths  # noqa: E402
import rb_data as D  # noqa: E402
import rb_game as G  # noqa: E402
import rb_model as M  # noqa: E402
import rb_train as P  # noqa: E402

DEFAULTS = {"scope": "blend", "min_fights": 6, "mine_weight": 3.0, "w_win": 0.6, "w_kills": 0.2, "w_length": 0.2}


def _settings():
    """Tuning weights from the Replacement Builder's own settings.json, when present."""
    s = dict(DEFAULTS)
    try:
        with open(os.path.join(HERE, "settings.json"), encoding="utf-8") as f:
            saved = json.load(f)
        for k in DEFAULTS:
            if k in saved:
                s[k] = saved[k]
    except (OSError, ValueError):
        pass
    return s


def suggest(roll, saves_dir=None, engine_dir=None, count=1, race=None, names=()):
    t0 = time.time()
    saves_dir = saves_dir or tool_paths.saves_dir()
    ok, msg = D.check_saves_dir(saves_dir)
    if not ok:
        return {"ok": False, "error": "saves folder problem: " + msg}
    builds, _info = D.load_builds([saves_dir])
    game = G.load(engine_dir or tool_paths.game_dir() or None)
    effects = None
    cur = os.path.join(HERE, "game_curves.json")
    if os.path.exists(cur):
        try:
            effects = P.Prior(cur, game=game)
        except Exception:
            effects = None
    if effects is None:
        effects = M.Effects.load(os.path.join(HERE, "game_effects.json"))
    gear_fx = M.load_gear_effects(os.path.join(HERE, "game_gear.json"))
    adv = M.Advisor(builds, list(names), _settings(), game=game, effects=effects, gear_fx=gear_fx)
    if not adv.ok:
        return {"ok": False, "error": adv.problem}
    res = adv.suggest(dict(zip(D.ATTRS, roll)), race=race, count=count)
    if not res:
        return {"ok": False, "error": "no suggestion for this roll"}
    r = res[0]
    gear = r.get("gear") or {}
    wp = (r.get("weapons") or {}).get("picks") or []
    return {"ok": True, "race": r["race"], "final": dict(r["final"]), "adds": dict(r["adds"]),
            "grade": r.get("grade"), "win_est": round(r.get("win_est", 0.0), 1),
            "confidence": round((r.get("confidence") or {}).get("score", 0.0), 1),
            "weapon": wp[0]["name"] if wp else "",
            "armor": (gear.get("armor") or [{}])[0].get("name", ""),
            "helm": (gear.get("helm") or [{}])[0].get("name", ""),
            "seconds": round(time.time() - t0, 1)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Headless Replacement Builder suggestion.")
    ap.add_argument("--roll", required=True, help="six comma-separated numbers: " + ",".join(D.ATTRS))
    ap.add_argument("--saves")
    ap.add_argument("--engine")
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--race")
    a = ap.parse_args(argv)
    try:
        roll = [int(x) for x in a.roll.split(",")]
        if len(roll) != len(D.ATTRS):
            raise ValueError("need %d numbers" % len(D.ATTRS))
        out = suggest(roll, a.saves, a.engine, a.count, a.race)
    except Exception as e:                       # never a traceback: the caller reads one JSON line
        out = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
    print(json.dumps(out))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
