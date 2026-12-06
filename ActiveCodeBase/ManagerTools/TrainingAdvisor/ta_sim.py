"""ta_sim.py - measure what each training option is really worth, by fighting.

For one warrior it builds a copy with +LEVELS in each candidate (a skill level, or an attribute point with the game's own
side effects), then runs the same seeded fights for the baseline and every copy against the same opponents the warrior can
actually challenge. Same seeds + same opponents means the only difference between two runs is the training, so the
win-rate gap is the training's effect. The result replaces the rule-of-thumb value in ta_model.

    measured = measure(engine_dir, saves, arena, raw, items, ...)    -> {key: (gain per level in win-rate points, std error)}
    overrides = blend(items, measured)                               -> {key: value}  (pass to ta_model.analyze)
"""
import copy
import os
import sys
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "ChallengeFinder"))
import cf_core as core  # noqa: E402

LEVELS = 2            # levels added per test (the effect of one level is too small to see through fight-to-fight luck)
MAX_CANDIDATES = 14   # most promising options by rule-of-thumb value; the rest keep their scaled estimate
# Attribute value that a fight cannot show: INT and CON also make every later training session more likely to succeed.
# For INT the whole rule value is that speed-up; for CON the first 2.0 is HP (which fights do see), the rest is speed.
HIDDEN_OFFSET = {"intelligence": 0.0, "constitution": 2.0}
PRIOR_WEIGHT = 0.30   # share of the rule-of-thumb value kept when blending, to damp simulation noise


def make_variant(eng, raw, item, levels=LEVELS):
    """The warrior's record with `levels` more levels in `item`, as the game would apply them."""
    w = eng.W.Warrior.from_dict(copy.deepcopy(raw))
    for _ in range(levels):
        if item.kind == "skill":
            w.skills[item.key] = min(9, w.skills.get(item.key, 0) + 1)
        else:
            if w.get_attr(item.key) >= 25:
                break
            w.set_attr(item.key, w.get_attr(item.key) + 1)
            w.attribute_gains[item.key] = w.attribute_gains.get(item.key, 0) + 1
            if item.key == "strength":
                w.training_weight_bonus = getattr(w, "training_weight_bonus", 0) + 2
            elif item.key == "constitution":
                w.training_weight_bonus = getattr(w, "training_weight_bonus", 0) + 6
    w.recalculate_derived()
    return w.to_dict()


def pick_opponents(saves, arena, team_id, raw, count, W):
    """A spread of the warriors this one could really challenge, weakest to strongest (by recognition)."""
    data = core.load_arena(saves, arena)
    team = next((t for t in data["teams"] if t["team_id"] == team_id), None)
    if team is None:
        return [], ""
    pool, tier = core.build_pool(W, data, arena, team, raw, include_champion=False)
    opps = sorted((e["warrior"] for e in pool), key=lambda w: (w.get("recognition", 0) or 0, w.get("name", "")))
    if len(opps) > count:
        step = len(opps) / float(count)
        opps = [opps[int(i * step)] for i in range(count)]
    return opps, tier


def _winrate(res):
    n = sum(p["n"] for p in res["per"])
    wins = sum(p["wins"] for p in res["per"])
    return (wins / n if n else 0.0), n


def measure(eng, engine_dir, saves, arena, team_id, raw, items, opponents=24, per_test=3000, workers=None,
            progress=None, cancel=None):
    """Simulate the baseline and each promising option. Returns (measured, info).

    measured: {key: (win-rate points gained per level, standard error)}; info: {"base": win rate, "fights": total, ...}"""
    opps, tier = pick_opponents(saves, arena, team_id, raw, opponents, eng.W)
    if not opps:
        return {}, {"error": "No opponents available to test against in this arena."}
    fights = max(10, -(-int(per_test) // len(opps)))          # fights per opponent so each test is about `per_test` fights
    cands = [i for i in items if i.value > 0 and not i.maxed]
    cands.sort(key=lambda i: -i.worth(i.gains))
    cands = cands[:MAX_CANDIDATES]
    tasks = [{"key": "__base__", "me": raw, "opps": opps, "n": fights, "arena": arena, "salt": 0}]
    for it in cands:
        tasks.append({"key": it.key, "me": make_variant(eng, raw, it), "opps": opps, "n": fights, "arena": arena, "salt": 0})
    workers = workers or max(1, (os.cpu_count() or 4) - 1)
    results = {}
    with ProcessPoolExecutor(max_workers=workers, initializer=core._init_worker, initargs=(engine_dir,)) as ex:
        futs = [ex.submit(core.simulate_many, t) for t in tasks]
        for n, f in enumerate(futs, 1):
            if cancel and cancel():
                for g in futs:
                    g.cancel()
                return {}, {"error": "Cancelled."}
            r = f.result()
            results[r["key"]] = r
            if progress:
                progress(n, len(futs))
    base, n_base = _winrate(results["__base__"])
    measured = {}
    for it in cands:
        p, n = _winrate(results[it.key])
        gain = (p - base) * 100.0 / LEVELS
        se = (((p * (1 - p)) / max(1, n) + (base * (1 - base)) / max(1, n_base)) ** 0.5) * 100.0 / LEVELS
        measured[it.key] = (round(gain, 2), round(se, 2))
    return measured, {"base": base, "fights": n_base * len(tasks), "opponents": len(opps), "tier": tier,
                      "levels": LEVELS, "tested": len(cands)}


def blend(items, measured):
    """Turn measured gains into item values, all in win-rate points per level.

    Tested options use mostly their measurement (a little rule-of-thumb value is kept to damp noise). Untested options keep
    their rule-of-thumb value scaled by how the measured ones compare. Options that cannot work stay at 0."""
    ratios_num = ratios_den = 0.0
    for it in items:
        if it.key in measured and it.value > 0:
            ratios_num += max(0.0, measured[it.key][0])
            ratios_den += it.value
    k = (ratios_num / ratios_den) if ratios_den > 0 else 1.0
    out = {}
    for it in items:
        if it.value <= 0:
            continue
        prior = it.value * k
        if it.key in measured:
            gain = max(0.0, measured[it.key][0])
            out[it.key] = round((1 - PRIOR_WEIGHT) * gain + PRIOR_WEIGHT * prior, 3)
            if it.key in HIDDEN_OFFSET:                           # add the training-speed benefit fights cannot see
                out[it.key] = round(gain + max(0.0, it.value - HIDDEN_OFFSET[it.key]) * k, 3)
        else:
            out[it.key] = round(prior, 3)
    return out
