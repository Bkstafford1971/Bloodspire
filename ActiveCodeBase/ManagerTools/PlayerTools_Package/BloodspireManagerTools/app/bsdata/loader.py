"""
Load a Bloodspire local save folder (ManagerFiles/) into a Dataset.

Reads ONLY: teams, results, league fallback results, newsletters, game_data names.
From account.json / settings.json it extracts only non-sensitive keys (team_ids, manager_name,
last_turn_ran); credentials are never kept, printed or cached.
Per-file parse results are cached (PlayerTools/cache/) so a re-run only parses new/changed files.
"""
import hashlib
import json
import os
import pickle
import re
import time

from .fightlog import parse_fight_log

ARENAS = ("normal", "elite", "veteran")          # veteran == Soul Spire
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
CACHE_VERSION = 3

_RES_NAME = re.compile(r"^team_(\d+)_turn_(\d+)\.json$")
_LEAGUE_NAME = re.compile(r"^result_.*?_team(\d+)_team\d+\.json$")
_NEWS_NAME = re.compile(r"^turn_(\d+)\.txt$")
_TEAM_NAME = re.compile(r"^team_(\d+)\.json$")

_T_SKILL_OK = re.compile(r"^(.+?) trained: Level (\d+) \S+ Level (\d+) \((.+?), (\d+)% chance\)")
_T_SKILL_NO = re.compile(r"^(.+?) training: no progress this session \(INT (\d+), level (\d+), (\d+)% chance\)")
_T_ATTR_OK = re.compile(r"^(.+?) trained: (\d+) \S+ (\d+)(?: \[(\w+)\])? \((\d+)% chance\)")
_T_ATTR_NO = re.compile(r"^(.+?) training: no progress this session \((.+?), (\d+)% chance\)")
ATTRS = {"strength", "dexterity", "constitution", "intelligence", "presence"}


class NotASaveFolder(Exception):
    pass


def arena_dir(root, arena, sub):
    return os.path.join(root, sub) if arena == "normal" else os.path.join(root, arena, sub)


def validate_folder(root):
    """Raise NotASaveFolder with a human message if this does not look like a save folder."""
    if not root or not os.path.isdir(root):
        raise NotASaveFolder("That folder does not exist.")
    has_teams = os.path.isdir(os.path.join(root, "teams"))
    has_results = os.path.isdir(os.path.join(root, "results")) or os.path.isdir(os.path.join(root, "league"))
    if not has_teams and not has_results:
        # common mistake: picked the parent of ManagerFiles
        sub = os.path.join(root, "ManagerFiles")
        hint = f" Did you mean:\n{sub}" if os.path.isdir(sub) else ""
        raise NotASaveFolder("This does not look like a Bloodspire save folder (no 'teams' or 'results' "
                             "subfolder found)." + hint)
    return True


def parse_training_line(s):
    """-> dict(kind, key, level_before, level_after, chance, success, int/con?) or None."""
    m = _T_SKILL_OK.match(s)
    if m:
        return {"kind": "skill", "key": m.group(1), "level": int(m.group(2)), "after": int(m.group(3)),
                "chance": int(m.group(5)), "success": True}
    m = _T_SKILL_NO.match(s)
    if m:
        return {"kind": "skill", "key": m.group(1), "level": int(m.group(3)), "after": int(m.group(3)),
                "chance": int(m.group(4)), "success": False, "stat": int(m.group(2))}
    m = _T_ATTR_OK.match(s)
    if m:
        return {"kind": "attr", "key": m.group(1), "value": int(m.group(2)), "after": int(m.group(3)),
                "tier": m.group(4) or "", "chance": int(m.group(5)), "success": True}
    m = _T_ATTR_NO.match(s)
    if m:
        return {"kind": "attr", "key": m.group(1), "tier": m.group(2), "chance": int(m.group(3)), "success": False}
    return None


def compact_warrior(w):
    keep = ("name", "warrior_id", "race", "strength", "dexterity", "constitution", "intelligence", "presence", "size",
            "max_hp", "wins", "losses", "kills", "total_fights", "armor", "helm", "primary_weapon", "secondary_weapon",
            "skills", "attribute_gains", "trains", "strategies", "injuries", "popularity", "recognition",
            "current_arena", "slot_index", "is_dead", "is_retired")
    return {k: w.get(k) for k in keep}


def _read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _parse_result_file(path, arena):
    """Parse one result file into a compact record (cacheable)."""
    d = _read_json(path)
    team = d.get("team") or {}
    rec = {
        "arena": arena, "turn": int(d.get("turn") or 0), "team_id": int(d.get("team_id") or 0),
        "team_name": d.get("team_name", ""), "manager_name": d.get("manager_name", ""),
        "bouts": [], "scouts": d.get("scout_reports") or [],
        "warriors": [compact_warrior(w) for w in (team.get("warriors") or []) if isinstance(w, dict)],
        "fights": {}, "training": [],
    }
    logs = d.get("fight_logs") or {}
    for b in d.get("bouts") or []:
        b = dict(b)
        tr = b.pop("training", None) or []
        fid = b.get("fight_id")
        b["arena"], b["turn"], b["team_id"] = arena, rec["turn"], rec["team_id"]
        rec["bouts"].append(b)
        for line in tr:
            t = parse_training_line(line)
            if t:
                t.update({"arena": arena, "turn": rec["turn"], "team_id": rec["team_id"],
                          "warrior": b.get("warrior_name"), "raw": line})
                rec["training"].append(t)
    for fid, text in logs.items():
        p = parse_fight_log(text)
        rec["fights"][str(fid)] = {"arena": arena, "turn": rec["turn"], "team_id": rec["team_id"],
                                   "fight_id": int(fid) if str(fid).isdigit() else fid, "parsed": p, "raw": text}
    return rec


class Dataset:
    def __init__(self, root):
        self.root = root
        self.manager_name = ""
        self.team_ids = []
        self.last_turn_ran = None
        self.client_version = None
        self.teams = {a: {} for a in ARENAS}       # arena -> team_id -> team dict
        self.results = []                          # compact result records
        self.bouts = []                            # all bouts (arena, turn, team_id,...)
        self.fights = {}                           # (arena, fight_id) -> {...}
        self.training = []                         # parsed training events
        self.scouts = []                           # scout reports (dedup)
        self.newsletters = {}                      # (arena, turn) -> ANSI-stripped text
        self.stats = {}                            # counts + load time

    # convenience
    def all_warriors(self):
        """Yield (arena, team_id, section, warrior_dict) for every warrior in the current team files."""
        for arena, teams in self.teams.items():
            for tid, t in teams.items():
                for section in ("warriors", "archived_warriors"):
                    for w in t.get(section) or []:
                        if isinstance(w, dict) and w.get("name"):
                            yield arena, tid, section, w


def load_dataset(root, progress=None, cache_dir=None, use_cache=True):
    """Load the save folder. progress(msg, fraction 0..1) is optional."""
    validate_folder(root)
    t0 = time.time()
    say = progress or (lambda m, f=None: None)
    ds = Dataset(root)

    cache_path = None
    cache = {"v": CACHE_VERSION, "files": {}}
    if use_cache and cache_dir:
        os.makedirs(cache_dir, exist_ok=True)
        cache_path = os.path.join(cache_dir, hashlib.sha1(os.path.abspath(root).lower().encode()).hexdigest()[:16] + ".pkl")
        try:
            with open(cache_path, "rb") as f:
                c = pickle.load(f)
            if c.get("v") == CACHE_VERSION:
                cache = c
        except Exception:
            pass

    # ---- light, non-sensitive facts ------------------------------------------------
    try:
        acc = _read_json(os.path.join(root, "account.json"))
        ds.manager_name = acc.get("manager_name", "")
        ds.team_ids = [int(x) for x in acc.get("team_ids", []) if str(x).isdigit()]
        del acc
    except Exception:
        pass
    try:
        st = _read_json(os.path.join(root, "settings.json"))
        ds.last_turn_ran = st.get("last_turn_ran")
        del st
    except Exception:
        pass

    # ---- teams ----------------------------------------------------------------------
    say("Reading team files...", 0.02)
    for arena in ARENAS:
        d = arena_dir(root, arena, "teams")
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            m = _TEAM_NAME.match(fn)
            if m:
                try:
                    ds.teams[arena][int(m.group(1))] = _read_json(os.path.join(d, fn))
                except Exception:
                    pass

    # ---- result files (results/ first, league/ fallback) ----------------------------
    todo = []   # (path, arena, key)
    seen = set()
    for arena in ARENAS:
        d = arena_dir(root, arena, "results")
        if os.path.isdir(d):
            for fn in sorted(os.listdir(d)):
                m = _RES_NAME.match(fn)
                if m:
                    key = (arena, int(m.group(1)), int(m.group(2)))
                    seen.add(key)
                    todo.append((os.path.join(d, fn), arena, key))
    ldir = os.path.join(root, "league")
    if os.path.isdir(ldir):
        for tn in sorted(os.listdir(ldir)):
            mt = re.match(r"^turn_(\d+)$", tn)
            if not mt:
                continue
            for fn in sorted(os.listdir(os.path.join(ldir, tn))):
                m = _LEAGUE_NAME.match(fn)
                if not m:
                    continue
                key = ("normal", int(m.group(1)), int(mt.group(1)))
                if key not in seen:
                    seen.add(key)
                    todo.append((os.path.join(ldir, tn, fn), "normal", key))

    new_cache_files = {}
    n = len(todo)
    for i, (path, arena, key) in enumerate(todo):
        if i % 10 == 0:
            say(f"Reading results {i + 1}/{n}...", 0.05 + 0.8 * i / max(1, n))
        try:
            sig = (os.stat(path).st_mtime_ns, os.stat(path).st_size)
        except OSError:
            continue
        rel = os.path.relpath(path, root)
        hit = cache["files"].get(rel)
        if hit and hit[0] == sig:
            rec = hit[1]
        else:
            try:
                rec = _parse_result_file(path, arena)
            except Exception:
                continue
        new_cache_files[rel] = (sig, rec)
        ds.results.append(rec)

    # ---- newsletters ----------------------------------------------------------------
    say("Reading newsletters...", 0.9)
    for arena in ARENAS:
        d = arena_dir(root, arena, "newsletters")
        if os.path.isdir(d):
            for fn in os.listdir(d):
                m = _NEWS_NAME.match(fn)
                if m:
                    try:
                        with open(os.path.join(d, fn), "r", encoding="utf-8", errors="replace") as f:
                            ds.newsletters[(arena, int(m.group(1)))] = ANSI.sub("", f.read())
                    except OSError:
                        pass

    # ---- flatten ----------------------------------------------------------------------
    ds.results.sort(key=lambda r: (r["arena"], r["turn"], r["team_id"]))
    scout_seen = set()
    for r in ds.results:
        ds.bouts.extend(r["bouts"])
        ds.training.extend(r["training"])
        for k, v in r["fights"].items():
            ds.fights.setdefault((r["arena"], v["fight_id"]), v)
        for s in r["scouts"]:
            sk = (s.get("warrior_name"), s.get("arena"), s.get("total_fights"), s.get("scout_report", "")[:40])
            if sk not in scout_seen:
                scout_seen.add(sk)
                ds.scouts.append(dict(s, turn=r["turn"]))

    ds.stats = {
        "teams": {a: len(t) for a, t in ds.teams.items()}, "result_files": len(ds.results),
        "bouts": len(ds.bouts), "fights": len(ds.fights),
        "fights_parsed_ok": sum(1 for f in ds.fights.values() if f["parsed"].get("ok")),
        "training_events": len(ds.training), "scout_reports": len(ds.scouts),
        "newsletters": len(ds.newsletters), "seconds": round(time.time() - t0, 1),
    }
    if cache_path:
        try:
            with open(cache_path, "wb") as f:
                pickle.dump({"v": CACHE_VERSION, "files": new_cache_files}, f, protocol=pickle.HIGHEST_PROTOCOL)
        except Exception:
            pass
    say("Done.", 1.0)
    return ds
