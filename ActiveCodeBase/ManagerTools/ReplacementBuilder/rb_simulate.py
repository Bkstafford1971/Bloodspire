"""rb_simulate.py - measure what each attribute point is worth in the game's own combat engine.

For real warriors of each race, change ONE attribute by +3 / -3 and replay the same fights (same random seeds) against a
sample of opponents. The paired difference in win rate is the value of that attribute for that race, straight from the
game code. The result is written to game_effects.json, which the Replacement Builder blends with what your history shows.

    python rb_simulate.py <saves folder> <game folder> [warriors per race] [opponents] [fights per matchup]
    python rb_simulate.py gear <saves folder> <game folder> [warriors] [opponents] [fights per matchup]

The second form measures body armor and helms the same way (writes game_gear.json): each warrior is replayed wearing every piece
his strength can carry freely, so the result is the net worth of the piece including the DEX it costs.

Needs the game engine and the Challenge Finder package (cf_core.py) for its fight runner. Re-run it whenever the combat rules change.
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
import cf_core as core  # noqa: E402

ATTRS = ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]
STEP = 3
OUT = os.path.join(HERE, "game_effects.json")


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
                    out.append(w)
    return out


def job(task):
    return core.simulate(task)


GEAR_OUT = os.path.join(HERE, "game_gear.json")


def main_gear():
    sys.path.insert(0, HERE)
    import rb_game
    saves, engine = sys.argv[2], sys.argv[3]
    n_w = int(sys.argv[4]) if len(sys.argv) > 4 else 200
    n_opp = int(sys.argv[5]) if len(sys.argv) > 5 else 12
    sims = int(sys.argv[6]) if len(sys.argv) > 6 else 16
    game = rb_game.load(engine)
    ws = [w for w in load_warriors(saves) if w["race"] != "Lizardfolk"]       # Lizardfolk have natural armor and their own rules
    rng = random.Random(23)
    rng.shuffle(ws)
    mine, opps = ws[:n_w], ws[n_w:n_w + n_opp]
    tiers = {"armor": game.data["armor_tiers"], "helm": game.data["helm_tiers"]}
    tasks, elig = [], {}
    for mi, me in enumerate(mine):
        for kind, field in (("armor", "armor"), ("helm", "helm")):
            ok = [nm for nm in tiers[kind] if game.armor_penalty(nm, me["race"], me["strength"]) == 0]
            elig[(mi, kind)] = ok
            for nm in ok:
                v = copy.deepcopy(me)
                v[field] = nm
                for oi, opp in enumerate(opps):
                    tasks.append({"key": (mi, kind, nm, oi), "me": v, "opp": opp, "n": sims, "arena": "normal", "salt": 0})
    print("warriors", len(mine), "matchups", len(tasks), "fights", len(tasks) * sims, flush=True)
    t0 = time.time()
    res = {}
    with ProcessPoolExecutor(max_workers=6, initializer=core._init_worker, initargs=(engine,)) as ex:
        for i, r in enumerate(ex.map(job, tasks, chunksize=16)):
            res[tuple(r["key"])] = r
            if i % 5000 == 0:
                print("  %d / %d  %ds" % (i, len(tasks), time.time() - t0), flush=True)
    out = {"opponents": len(opps), "fights_per_matchup": sims, "armor": {}, "helm": {}}
    for kind in ("armor", "helm"):
        rel = {nm: [] for nm in tiers[kind]}
        for mi in range(len(mine)):
            ok = elig[(mi, kind)]
            if len(ok) < 2:
                continue
            rate = {}
            for nm in ok:
                w = sum(res[(mi, kind, nm, oi)]["wins"] for oi in range(len(opps)))
                n = sum(res[(mi, kind, nm, oi)]["n"] for oi in range(len(opps)))
                rate[nm] = 100.0 * w / n if n else None
            vals = [v for v in rate.values() if v is not None]
            if len(vals) < 2:
                continue
            m = sum(vals) / len(vals)                               # this warrior's own average over the pieces he can wear
            for nm, v in rate.items():
                if v is not None:
                    rel[nm].append(v - m)
        for nm, xs in rel.items():
            if len(xs) >= 3:
                out[kind][nm] = {"rel": st.mean(xs), "se": st.pstdev(xs) / len(xs) ** 0.5, "n": len(xs)}
    with open(GEAR_OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print("wrote", GEAR_OUT, "in", round(time.time() - t0), "s")
    for kind in ("armor", "helm"):
        print(kind + ": " + ", ".join("%s %+.1f (n=%d)" % (k, v["rel"], v["n"]) for k, v in out[kind].items()))


def main():
    if sys.argv[1] == "gear":
        return main_gear()
    saves, engine = sys.argv[1], sys.argv[2]
    per_race = int(sys.argv[3]) if len(sys.argv) > 3 else 30
    n_opp = int(sys.argv[4]) if len(sys.argv) > 4 else 15
    sims = int(sys.argv[5]) if len(sys.argv) > 5 else 20
    ws = load_warriors(saves)
    rng = random.Random(11)
    rng.shuffle(ws)
    by_race = {}
    for w in ws:
        by_race.setdefault(w["race"], []).append(w)
    mine = {r: v[:per_race] for r, v in by_race.items()}
    opps = ws[:n_opp * 4]
    rng.shuffle(opps)
    opps = opps[:n_opp]
    tasks = []
    for race, lst in mine.items():
        for mi, me in enumerate(lst):
            for stat, d in [("base", 0)] + [(a, s) for a in ATTRS for s in (-STEP, STEP)]:
                v = copy.deepcopy(me)
                if stat != "base":
                    v[stat] = max(3, v[stat] + d)
                    if stat == "size":
                        v["size"] = max(3, v["size"])
                for oi, opp in enumerate(opps):
                    tasks.append({"key": (race, mi, stat, d, oi), "me": v, "opp": opp, "n": sims, "arena": "normal", "salt": 0})
    print("races", len(mine), "warriors", sum(len(v) for v in mine.values()), "matchups", len(tasks), "fights", len(tasks) * sims, flush=True)
    t0 = time.time()
    res = {}
    with ProcessPoolExecutor(max_workers=6, initializer=core._init_worker, initargs=(engine,)) as ex:
        for i, r in enumerate(ex.map(job, tasks, chunksize=16)):
            res[tuple(r["key"])] = r
            if i % 5000 == 0:
                print("  %d / %d  %ds" % (i, len(tasks), time.time() - t0), flush=True)

    def rate(race, mi, stat, d):
        w = sum(res[(race, mi, stat, d, oi)]["wins"] for oi in range(len(opps)))
        n = sum(res[(race, mi, stat, d, oi)]["n"] for oi in range(len(opps)))
        return 100.0 * w / n if n else None

    out = {"step": STEP, "opponents": len(opps), "fights_per_matchup": sims, "races": {}, "all": {}}
    pooled = {a: [] for a in ATTRS}
    for race, lst in mine.items():
        slopes = {}
        for a in ATTRS:
            per = []
            for mi in range(len(lst)):
                lo, hi, b = rate(race, mi, a, -STEP), rate(race, mi, a, STEP), rate(race, mi, "base", 0)
                if None not in (lo, hi, b):
                    per.append(((hi - lo) / (2.0 * STEP), (hi - b) / STEP, (b - lo) / STEP))
            if not per:
                continue
            sl = [p[0] for p in per]
            pooled[a].extend(sl)
            slopes[a] = {"slope": st.mean(sl), "se": (st.pstdev(sl) / len(sl) ** 0.5) if len(sl) > 1 else 1.0,
                         "up": st.mean(p[1] for p in per), "down": st.mean(p[2] for p in per), "n": len(sl)}
        out["races"][race] = slopes
    for a in ATTRS:
        sl = pooled[a]
        out["all"][a] = {"slope": st.mean(sl), "se": st.pstdev(sl) / len(sl) ** 0.5, "n": len(sl)}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print("wrote", OUT, "in", round(time.time() - t0), "s")
    print("win-rate points per attribute point (all races): " + ", ".join("%s %+.2f" % (a[:3], out["all"][a]["slope"]) for a in ATTRS))


if __name__ == "__main__":
    main()
