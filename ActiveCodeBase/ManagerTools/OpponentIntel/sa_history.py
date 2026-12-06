"""sa_history.py - what has worked for warriors like this one (no simulation).

For the warrior picked in the Strategy Advisor, look at every warrior in the saves (living, retired and archived) that fought at least
MIN_FIGHTS and used the same weapon, counting same-race warriors fully and other races at OTHER_RACE weight. Then report:
  - which style and activity level they used on their default ("Always") row, and how those warriors did;
  - which triggered rows (a style used when something happens) the better warriors tend to have.
Win rates are shrunk toward the group average so a few lucky fights do not look like a pattern.
"""
MIN_FIGHTS = 10
OTHER_RACE = 0.4
SHRINK = 12.0


def _rows(raw):
    key = "challenge_strategies" if (raw.get("challenge_strategy_enabled") and raw.get("challenge_strategies")) else "strategies"
    return [r for r in (raw.get(key) or []) if isinstance(r, dict)]


def _default_row(rows):
    for r in reversed(rows):
        if str(r.get("trigger", "")).startswith("Always"):
            return r
    return rows[-1] if rows else None


def _pool(world):
    """Every warrior record in the world as plain dicts: name, team, race, weapon, wins, fights, rows."""
    out = []
    for t in world["teams"]:
        raws = [w.raw for w in t.warriors] + list(t.archive)
        for raw in raws:
            fights = (raw.get("wins", 0) or 0) + (raw.get("losses", 0) or 0)
            rows = _rows(raw)
            if fights >= MIN_FIGHTS and rows:
                out.append({"name": raw.get("name"), "team": t.team_id, "race": raw.get("race"), "weapon": raw.get("primary_weapon"),
                            "wins": raw.get("wins", 0) or 0, "fights": fights, "rows": rows})
    return out


def _rate(wins, fights, prior):
    return 100.0 * (wins + SHRINK * prior) / (fights + SHRINK)


def evidence(world, me):
    """me = WarriorProfile. Returns {"n", "race_n", "weapon", "race", "default": [...], "triggers": [...], "base": float} or None."""
    pool = [p for p in _pool(world) if not (p["name"] == me.name and p["team"] == me.team_id)]
    weapon, race = me.primary_weapon, me.race
    group = [p for p in pool if p["weapon"] == weapon]
    if len(group) < 8:
        return {"n": len(group), "race_n": 0, "weapon": weapon, "race": race, "default": [], "triggers": [], "base": None}
    for p in group:
        p["wt"] = 1.0 if p["race"] == race else OTHER_RACE
    wsum = sum(p["wt"] * p["fights"] for p in group)
    base = sum(p["wt"] * p["wins"] for p in group) / wsum if wsum else 0.5
    # default row: style + activity
    mine = _default_row(_rows(me.raw))
    cur = (mine.get("style"), mine.get("activity")) if mine else None
    cells = {}
    for p in group:
        d = _default_row(p["rows"])
        if not d:
            continue
        c = cells.setdefault((d.get("style"), d.get("activity")), {"n": 0, "w": 0.0, "f": 0.0, "same": 0})
        c["n"] += 1
        c["w"] += p["wt"] * p["wins"]
        c["f"] += p["wt"] * p["fights"]
        c["same"] += 1 if p["race"] == race else 0
    default = sorted(({"style": k[0], "activity": k[1], "n": c["n"], "same": c["same"], "fights": int(c["f"]),
                       "rate": _rate(c["w"], c["f"], base), "current": k == cur} for k, c in cells.items() if c["n"] >= 3),
                     key=lambda x: -x["rate"])
    # triggered rows: warriors having the (trigger, style) versus the rest
    seen = {}
    for p in group:
        for r in p["rows"]:
            if str(r.get("trigger", "")).startswith("Always"):
                continue
            seen.setdefault((r.get("trigger"), r.get("style")), set()).add(id(p))
    mine_rows = {(r.get("trigger"), r.get("style")) for r in _rows(me.raw)}
    trig = []
    for key, ids in seen.items():
        if len(ids) < 5:
            continue
        w1 = sum(p["wt"] * p["wins"] for p in group if id(p) in ids)
        f1 = sum(p["wt"] * p["fights"] for p in group if id(p) in ids)
        w0 = sum(p["wt"] * p["wins"] for p in group if id(p) not in ids)
        f0 = sum(p["wt"] * p["fights"] for p in group if id(p) not in ids)
        if f1 <= 0 or f0 <= 0:
            continue
        r1, r0 = _rate(w1, f1, base), _rate(w0, f0, base)
        trig.append({"trigger": key[0], "style": key[1], "n": len(ids), "rate": r1, "lift": r1 - r0, "have": key in mine_rows})
    trig.sort(key=lambda x: -x["lift"])
    return {"n": len(group), "race_n": sum(1 for p in group if p["race"] == race), "weapon": weapon, "race": race,
            "default": default, "triggers": trig, "base": 100.0 * base}
