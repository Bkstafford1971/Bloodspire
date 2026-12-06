"""Saved builds: named loadouts (gear + strategy tables) kept per warrior in builds.json beside the app.

A build is everything the Loadout Lab editors hold: armor, helm, weapons, the Standard and Challenge strategy
sets, the "use challenge strategies" switch and the "same skill" assumption. If a Compare was run on exactly that
loadout, its result (original vs modified win %) is stored with it, so a later session can see what each
experiment achieved without re-running it. This file knows nothing about the UI.
"""
import copy
import json
import os
import shutil
import time
import uuid

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "builds.json")
VERSION = 1


def load(path=FILE):
    """All saved builds. A missing file is an empty list. A file that cannot be read is copied aside
    (builds.json.corrupt) so a later save can never destroy it."""
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        recs = data.get("builds", []) if isinstance(data, dict) else data
        return [r for r in recs if isinstance(r, dict) and r.get("id") and r.get("name")]
    except Exception:
        try:
            shutil.copy2(path, path + ".corrupt")
        except OSError:
            pass
        return []


def save(builds, path=FILE):
    """Write every build, atomically. Returns '' or an error message."""
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": VERSION, "builds": builds}, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
        return ""
    except OSError as e:
        return f"Could not save builds: {e}"


def fingerprint(snap):
    """Stable text identifying a loadout, used to match a Compare result to the build it was run on."""
    return json.dumps({"gear": snap["gear"], "sets": snap["sets"], "chal_on": bool(snap["chal_on"]),
                       "same": bool(snap["same_skill"])}, sort_keys=True, ensure_ascii=False)


def new_record(name, note, arena, team_id, warrior, snap, result):
    return {"id": uuid.uuid4().hex[:12], "name": name.strip(), "note": (note or "").strip(),
            "saved": time.strftime("%Y-%m-%d %H:%M"), "arena": arena, "team_id": team_id, "warrior": warrior,
            "gear": copy.deepcopy(snap["gear"]), "sets": copy.deepcopy(snap["sets"]),
            "chal_on": bool(snap["chal_on"]), "same_skill": bool(snap["same_skill"]),
            "result": copy.deepcopy(result) if result else None}


def mine(builds, arena, team_id, warrior, scope):
    """Builds to show: scope is 'warrior', 'team' or 'all'. Newest first."""
    out = []
    for b in builds:
        if scope == "all" or (b.get("arena") == arena and b.get("team_id") == team_id and (
                scope == "team" or b.get("warrior") == warrior)):
            out.append(b)
    out.sort(key=lambda b: b.get("saved", ""), reverse=True)
    return out


def _default_row(rows):
    for r in reversed(rows or []):
        if str(r.get("trigger", "")).startswith("Always"):
            return r
    return None


def gear_text(b):
    g = b.get("gear", {})
    parts = [f'{g.get("armor", "None")} / {g.get("helm", "None")}', g.get("primary", "")]
    if g.get("secondary") and g["secondary"] != "Open Hand":
        parts.append("+ " + g["secondary"])
    if g.get("backup") and g["backup"] not in ("(none)", "None"):
        parts.append("(backup " + g["backup"] + ")")
    return "  ".join(p for p in parts if p)


def strat_text(b):
    sets = b.get("sets", {})
    std, chal = sets.get("Standard") or [], sets.get("Challenge") or []
    d = _default_row(chal if (b.get("chal_on") and chal) else std)
    t = f"{len(std)} row(s)"
    if chal:
        t += f", challenge set {len(chal)}" + (" (on)" if b.get("chal_on") else " (off)")
    if d:
        t += f"; default {d.get('style')} @ {d.get('activity')}"
    return t


def result_text(b):
    r = b.get("result")
    if not r:
        return "not compared"
    t = f"{r['orig']:.0f}% -> {r['mod']:.0f}%  ({r['delta']:+.1f})"
    return t if r.get("complete", True) else t + " *"


def detail_text(b):
    g = b.get("gear", {})
    lines = [f'Gear: armor {g.get("armor")}, helm {g.get("helm")}, primary {g.get("primary")}, '
             f'off-hand {g.get("secondary")}, backup {g.get("backup")}.'
             + ("  (assumes new weapons keep the primary's skill)" if b.get("same_skill") else "")]
    for name in ("Standard", "Challenge"):
        rows = b.get("sets", {}).get(name) or []
        if rows:
            lines.append(f"{name} strategy set"
                         + (" (used in challenges)" if (name == "Challenge") == bool(b.get("chal_on") and
                                                          (b.get("sets", {}).get("Challenge")))
                            else "") + ":")
            for i, s in enumerate(rows, 1):
                lines.append(f'   {i}. {s.get("trigger")} - {s.get("style")} @ {s.get("activity")}'
                             f'  aim {s.get("aim_point", "None")}, defense {s.get("defense_point", "None")}')
    r = b.get("result")
    if r:
        lines.append(f"Compare result: original {r['orig']:.1f}% -> this build {r['mod']:.1f}% "
                     f"({r['delta']:+.1f} points, noise about +/-{r.get('noise', 0):.1f}), {r.get('opps', '?')} "
                     f"opponent(s) at {r.get('sims', '?')} sims each ({r.get('scope', '')}), {r.get('when', '')}."
                     + ("" if r.get("complete", True) else "  * The run was cut short."))
    else:
        lines.append("No Compare result stored. Run Compare on this loadout, then save it again to keep the result.")
    return "\n".join(lines)
