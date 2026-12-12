"""Test for the 'autopilot teams ignore the 3-turn auto-run limit' change in league_server.py.

Safe: it copies autopilot.py into a temp folder with its own autopilot.json, takes the helper function out of
league_server.py with `ast` (the server module is NOT imported or run), and uses the real Team.record_turn_run from
team.py on a bare object. Nothing in the project is written.

    python -B -I tests/test_autopilot_limit.py
"""
import ast
import importlib
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True

SERVER_SRC = open(os.path.join(ROOT, "league_server.py"), encoding="utf-8").read()

# 1. the server really contains exactly the three-line hook, right before record_turn_run
HOOK = ('                _ran_auto = getattr(team, "_ran_on_auto", False)\n'
        '                if _ran_auto and _autopilot_exempt_from_auto_run_limit(manager_id, team.team_id):\n'
        '                    _ran_auto = False   # autopilot teams are not paused by the auto-run limit\n'
        '                if team.record_turn_run(_ran_auto):\n')
assert HOOK in SERVER_SRC, "hook lines not found in league_server.py"
assert SERVER_SRC.count("record_turn_run(") == 1, "unexpected extra record_turn_run call"

# 2. pull the helper function out of the server source
tree = ast.parse(SERVER_SRC)
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_autopilot_exempt_from_auto_run_limit")
helper_src = ast.get_source_segment(SERVER_SRC, fn)

# 3. the real Team.record_turn_run
sys.path.insert(0, ROOT)
team_mod = importlib.import_module("team")
LIMIT = team_mod.AUTO_RUN_TURN_LIMIT


class FakeTeam:
    record_turn_run = team_mod.Team.record_turn_run

    def __init__(self, streak=0):
        self.auto_carry_streak = streak
        self.auto_upload_enabled = True
        self.team_id = 129


def make_env(config_text, with_autopilot=True):
    d = tempfile.mkdtemp(prefix="bs_aplimit_")
    os.makedirs(os.path.join(d, "saves", "league"))
    if with_autopilot:
        shutil.copy(os.path.join(ROOT, "autopilot.py"), d)
    if config_text is not None:
        with open(os.path.join(d, "saves", "league", "autopilot.json"), "w", encoding="utf-8") as f:
            f.write(config_text)
    return d


def helper_for(env_dir):
    """The server's helper, run so that `import autopilot` finds only the copy in env_dir (or nothing)."""
    ns = {}
    exec(compile(helper_src, "helper", "exec"), ns)
    real = ns["_autopilot_exempt_from_auto_run_limit"]

    def bound(manager_id, team_id):
        saved_path, saved_mod = list(sys.path), sys.modules.pop("autopilot", None)
        sys.path[:] = [env_dir] + [p for p in sys.path if p not in (ROOT, "")]
        try:
            return real(manager_id, team_id)
        finally:
            sys.path[:] = saved_path
            sys.modules.pop("autopilot", None)
            if saved_mod is not None:
                sys.modules["autopilot"] = saved_mod
    return bound, env_dir


def play_auto_turns(helper, n, manager_id, team_id=129, streak=0):
    """Mirror of the server code: n turns, all auto-carried. Returns (turn it paused on or None, final streak)."""
    t = FakeTeam(streak)
    for i in range(1, n + 1):
        ran = True
        if ran and helper(manager_id, t.team_id if team_id is None else team_id):
            ran = False
        if t.record_turn_run(ran):
            return i, t.auto_carry_streak
    return None, t.auto_carry_streak


def cfg(**over):
    c = {"enabled": True, "dry_run": False, "auto_replace": True, "managers": {"43": {"name": "The Punisher"}}}
    c.update(over)
    return json.dumps(c, indent=2)


results = []


def case(name, ok, detail=""):
    results.append(ok)
    print("%-62s %s %s" % (name, "PASS" if ok else "FAIL", detail))


cleanup = []

# ---- autopilot teams: never paused
env = make_env(cfg()); cleanup.append(env)
h, _ = helper_for(env)
r = play_auto_turns(h, 8, "43"); case("autopilot team, 8 auto-carried turns: never paused", r == (None, 0), str(r))
r = play_auto_turns(h, 8, "43_team129"); case("same, manager key in 'id_teamNNN' form", r == (None, 0), str(r))
r = play_auto_turns(h, 5, "43", team_id="129"); case("same, team id given as a string", r == (None, 0), str(r))
r = play_auto_turns(h, 3, "43", streak=2); case("autopilot team already at streak 2: reset, not paused", r == (None, 0), str(r))

# ---- everyone else: unchanged (paused on the limit-th turn)
for label, text in [
    ("non-autopilot manager (not on the list)", cfg(managers={"99": {"name": "x"}})),
    ("autopilot list empty", cfg(managers={})),
    ("autopilot enabled=false", cfg(enabled=False)),
    ("autopilot dry_run=true", cfg(dry_run=True)),
    ("manager on 'hold'", cfg(managers={"43": {"hold": True}})),
    ("manager 'enabled': false", cfg(managers={"43": {"enabled": False}})),
    ("team listed in hold_teams", cfg(managers={"43": {"hold_teams": [129]}})),
    ("manager limited to other teams", cfg(managers={"43": {"teams": [1, 2]}})),
    ("autopilot.json broken (trailing comma)", '{"enabled": true, "dry_run": false, "managers": {"43": {},},}'),
    ("autopilot.json not JSON at all", "oops"),
    ("autopilot.json missing", None),
]:
    env = make_env(text); cleanup.append(env)
    h, _ = helper_for(env)
    r = play_auto_turns(h, 8, "43")
    case("limit still applies: " + label, r[0] == LIMIT, "paused on turn %s" % (r[0],))

env = make_env(None, with_autopilot=False); cleanup.append(env)
h, _ = helper_for(env)
r = play_auto_turns(h, 8, "43"); case("limit still applies: autopilot module cannot be imported", r[0] == LIMIT, "paused on turn %s" % (r[0],))

# ---- manual uploads reset the counter for everybody (unchanged)
t = FakeTeam(2)
case("manual upload resets the streak (non-autopilot)", (t.record_turn_run(False), t.auto_carry_streak) == (False, 0))

print()
for d in cleanup:
    shutil.rmtree(d, ignore_errors=True)
print("%d of %d checks passed" % (sum(results), len(results)))
sys.exit(0 if all(results) else 1)
