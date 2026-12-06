"""rb_picks.py - remember which suggested build was used for a new warrior, then compare the prediction with what happened.

A pick stores the roll, the final build, the race and what the tool predicted (grade, estimated win rate, confidence).
Later the warrior is found in the saves automatically: a warrior of the same race whose creation build equals the picked
final stats. If the match is ambiguous or the build was changed, a warrior name can be typed in by hand.
"""
import json
import os
import time

ATTRS = ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def save(path, picks):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(picks, f, indent=1)
    os.replace(tmp, path)


def make_pick(roll, r):
    """r = one suggestion dict from Advisor.suggest."""
    gear = r.get("gear") or {}
    wp = (r.get("weapons") or {}).get("picks") or []
    return {
        "id": time.strftime("%Y%m%d%H%M%S"), "when": time.strftime("%Y-%m-%d %H:%M"), "roll": dict(roll), "race": r["race"],
        "final": dict(r["final"]), "adds": dict(r["adds"]), "grade": r["grade"], "win_est": round(r["win_est"], 1),
        "confidence": r["confidence"]["score"], "rank": r["rank"],
        "weapon": wp[0]["name"] if wp else "", "armor": (gear.get("armor") or [{}])[0].get("name", ""),
        "helm": (gear.get("helm") or [{}])[0].get("name", ""), "name": "",
    }


def _same(b, pick):
    return b["race"] == pick["race"] and all(b["stats"].get(a) == pick["final"].get(a) for a in ATTRS)


def find_match(pick, builds, taken=()):
    """The saved warrior this pick became, or None. `taken` = names already matched to other picks."""
    if pick.get("name"):
        low = pick["name"].strip().lower()
        for b in builds:
            if b["name"].lower() == low:
                return b
        return None
    cands = [b for b in builds if _same(b, pick) and b["name"] not in taken]
    if not cands:
        return None
    return max(cands, key=lambda b: (b["fights"], b["name"]))


def summarize(rows):
    """rows = [(pick, build or None)]. Predicted vs actual win rate, overall and by grade, counting only warriors with fights."""
    out = {"picked": len(rows), "matched": 0, "with_fights": 0, "by_grade": {}}
    pf = pw = af = aw = 0.0
    for pick, b in rows:
        if not b:
            continue
        out["matched"] += 1
        if b["fights"] <= 0:
            continue
        out["with_fights"] += 1
        pf += pick["win_est"] * b["fights"]
        af += b["wins"]
        aw += b["fights"]
        g = out["by_grade"].setdefault(pick["grade"], {"n": 0, "pred": 0.0, "wins": 0, "fights": 0})
        g["n"] += 1
        g["pred"] += pick["win_est"] * b["fights"]
        g["wins"] += b["wins"]
        g["fights"] += b["fights"]
    if aw:
        out["pred"] = pf / aw
        out["actual"] = 100.0 * af / aw
        out["fights"] = int(aw)
    return out
