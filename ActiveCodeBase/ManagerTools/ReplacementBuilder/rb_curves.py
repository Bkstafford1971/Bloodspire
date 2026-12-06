"""rb_curves.py - measure, in the game's own combat engine, what each attribute LEVEL and each SKILL is worth.

    python rb_curves.py <saves folder> <game folder> [warriors per race] [opponents] [fights per matchup]

Attributes: every sampled warrior is replayed with ONE attribute set to each of the levels 6, 9, 12, 15, 18, 21 (same fights, same
random seeds). A warrior's value of a level is its win rate there minus its own average over the levels; averaging over many
warriors gives a curve per attribute and race. Because the game itself decides the outcome, thresholds in the combat code
(INT 15 and above, DEX steps, armor capacity and so on) appear in the curve without anyone having to list them.
Skills: each combat skill (and the weapon's own skill) is raised by up to 3 levels; the win-rate change per level is the value.

Writes game_curves.json. Takes 15-20 minutes. Re-run it after the combat rules change.
"""
import copy
import glob
import json
import os
import random
import statistics as st
import sys
import time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "ChallengeFinder"))
sys.path.insert(0, HERE)
import cf_core as core  # noqa: E402
import rb_game  # noqa: E402

ATTRS = ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]
LEVELS = [6, 9, 12, 15, 18, 21]
NON_WEAPON = ["dodge", "parry", "throw", "charge", "lunge", "disarm", "initiative", "feint", "brawl", "sweep", "cleave", "bash",
              "acrobatics", "riposte", "slash", "strike"]
OUT = os.path.join(HERE, "game_curves.json")
HEAVY_KEYS = ("fight_history", "taunts_jeers", "blood_cry", "scout_notes")


def slim(w):
    w = copy.deepcopy(w)
    for k in HEAVY_KEYS:
        w.pop(k, None)
    return w


def load_warriors(saves):
    out = []
    for fp in sorted(glob.glob(os.path.join(saves, "**", "team_*.json"), recursive=True)):
        try:
            t = json.load(open(fp, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for bucket in ("warriors", "archived_warriors", "fallen_warriors"):
            for w in t.get(bucket) or []:
                if isinstance(w, dict) and w.get("strategies") and w.get("race") and (w.get("wins", 0) + w.get("losses", 0)) >= 8:
                    out.append(slim(w))
    return out


def job(task):
    return core.simulate(task)


def best_wearable(game, name, kind, race, strength):
    """If the warrior can no longer carry his armor after a strength change, swap to the heaviest piece he can."""
    if not name or name == "None" or game.armor_penalty(name, race, strength) == 0:
        return name
    tiers = game.data["helm_tiers" if kind == "helm" else "armor_tiers"]
    ok = [t for t in tiers if game.armor_penalty(t, race, strength) == 0]
    return ok[-1] if ok else "None"


def main():
    saves, engine = sys.argv[1], sys.argv[2]
    per_race = int(sys.argv[3]) if len(sys.argv) > 3 else 25
    n_opp = int(sys.argv[4]) if len(sys.argv) > 4 else 12
    sims = int(sys.argv[5]) if len(sys.argv) > 5 else 10
    if engine not in sys.path:
        sys.path.append(engine)
    import weapons
    game = rb_game.load(engine)
    ws = load_warriors(saves)
    rng = random.Random(31)
    rng.shuffle(ws)
    by_race = {}
    for w in ws:
        by_race.setdefault(w["race"], []).append(w)
    mine = [(r, w) for r, lst in by_race.items() for w in lst[:per_race]]
    opps = [w for w in ws[: n_opp * 4]]
    rng.shuffle(opps)
    opps = opps[:n_opp]
    res = {}
    t0 = time.time()
    print("warriors", len(mine), "opponents", len(opps), flush=True)
    with ProcessPoolExecutor(max_workers=6, initializer=core._init_worker, initargs=(engine,)) as ex:
        for bi in range(0, len(mine), 10):
            batch = mine[bi:bi + 10]
            tasks = []
            for k, (race, me) in enumerate(batch):
                mi = bi + k
                try:
                    wkey = weapons.get_weapon(me.get("primary_weapon") or "Open Hand").skill_key
                except Exception:
                    wkey = None
                me["_wkey"] = wkey
                variants = [("base", 0, me)]
                for a in ATTRS:
                    for lv in LEVELS:
                        v = copy.deepcopy(me)
                        v[a] = lv
                        if a == "strength":
                            v["armor"] = best_wearable(game, v.get("armor"), "armor", race, lv)
                            v["helm"] = best_wearable(game, v.get("helm"), "helm", race, lv)
                        variants.append((a, lv, v))
                for sk in NON_WEAPON + ([wkey] if wkey else []):
                    cur = me.get("skills", {}).get(sk, 0)
                    if cur >= 9:
                        continue
                    v = copy.deepcopy(me)
                    v.setdefault("skills", {})[sk] = min(9, cur + 3)
                    variants.append(("skill:" + sk, min(9, cur + 3) - cur, v))
                for name, lv, v in variants:
                    for oi, opp in enumerate(opps):
                        tasks.append({"key": (mi, name, lv, oi), "me": v, "opp": opp, "n": sims, "arena": "normal", "salt": 0})
            for r in ex.map(job, tasks, chunksize=16):
                res[tuple(r["key"])] = (r["wins"], r["n"])
            print("  warriors %d / %d  %ds" % (min(bi + 10, len(mine)), len(mine), time.time() - t0), flush=True)

    def rate(mi, name, lv):
        w = sum(res.get((mi, name, lv, oi), (0, 0))[0] for oi in range(len(opps)))
        n = sum(res.get((mi, name, lv, oi), (0, 0))[1] for oi in range(len(opps)))
        return 100.0 * w / n if n else None

    curves = {"all": {a: {} for a in ATTRS}, "races": {}}
    per = {}                                                  # (race, attr, level) -> [relative values]
    for mi, (race, me) in enumerate(mine):
        for a in ATTRS:
            rates = {}
            for lv in LEVELS:
                if a == "strength" and me.get("primary_weapon") and game.under_strength(race, me["primary_weapon"], lv):
                    continue                                   # a weapon he could not wield at that strength says nothing about STR
                r = rate(mi, a, lv)
                if r is not None:
                    rates[lv] = r
            if len(rates) < 3:
                continue
            m = sum(rates.values()) / len(rates)
            for lv, r in rates.items():
                per.setdefault((race, a, lv), []).append(r - m)
                per.setdefault(("*", a, lv), []).append(r - m)
    for (race, a, lv), xs in per.items():
        if len(xs) < 3:
            continue
        rec = {"rel": st.mean(xs), "se": st.pstdev(xs) / len(xs) ** 0.5, "n": len(xs)}
        if race == "*":
            curves["all"][a][str(lv)] = rec
        else:
            curves["races"].setdefault(race, {}).setdefault(a, {})[str(lv)] = rec
    skills = {}
    sk_per = {}
    for mi, (race, me) in enumerate(mine):
        b = rate(mi, "base", 0)
        for sk in NON_WEAPON + ([me.get("_wkey")] if me.get("_wkey") else []):
            cur = me.get("skills", {}).get(sk, 0)
            if cur >= 9:
                continue
            d = min(9, cur + 3) - cur
            r = rate(mi, "skill:" + sk, d)
            if r is not None and b is not None:
                sk_per.setdefault("weapon" if sk == me.get("_wkey") else sk, []).append((r - b) / d)
    for sk, xs in sk_per.items():
        skills[sk] = {"per_level": st.mean(xs), "se": st.pstdev(xs) / len(xs) ** 0.5 if len(xs) > 1 else 1.0, "n": len(xs)}
    out = {"levels": LEVELS, "opponents": len(opps), "fights_per_matchup": sims, "curves": curves, "skills": skills}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print("wrote", OUT, "in", round(time.time() - t0), "s")
    for a in ATTRS:
        print(a, {lv: round(rec["rel"], 1) for lv, rec in curves["all"][a].items()})
    print("skills per level:", {k: round(v["per_level"], 2) for k, v in sorted(skills.items(), key=lambda t: -t[1]["per_level"])})


if __name__ == "__main__":
    main()
