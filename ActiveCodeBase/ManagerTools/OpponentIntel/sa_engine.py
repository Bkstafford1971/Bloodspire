"""Strategy Advisor engine (no UI).

Given one of my warriors and the opponents it may challenge, simulate the warrior's current strategy table and
single-change variants of it against every opponent with the real combat engine, then report which changes help.

Stages
  A  baseline + every other style on each tested strategy row
  B  every activity level (0-9) on the default row, using its best style from stage A
  C  re-test the top changes, and all good changes together, on fresh random seeds with more fights each,
     so a lucky sweep result is not mistaken for a real improvement

Win rates are "my warrior challenges them", the same setup as the Warrior Optimizer.
"""
import copy
import math
import os
import sys
import threading
from concurrent.futures import ProcessPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "ChallengeFinder"))
import cf_core as core  # noqa: E402

CHUNK = 6                 # opponents per worker task
TOP_CONFIRM = 3


class Cancelled(Exception):
    pass


# ----------------------------------------------------------------------------- strategy helpers
def effective_key(w):
    """Which strategy list a challenge uses (same rule as the Loadout Lab)."""
    if w.get("challenge_strategy_enabled") and w.get("challenge_strategies"):
        return "challenge_strategies"
    return "strategies"


def default_row_idx(rows):
    idx = [i for i, r in enumerate(rows or []) if str(r.get("trigger", "")).startswith("Always")]
    return idx[-1] if idx else None


def default_style(raw):
    rows = raw.get(effective_key(raw)) or raw.get("strategies") or []
    i = default_row_idx(rows)
    if i is None:
        return rows[0].get("style", "?") if rows else "?"
    return rows[i].get("style", "?")


def describe_rows(raw):
    rows = raw.get(effective_key(raw)) or []
    out = []
    for i, r in enumerate(rows, 1):
        out.append(f'{i}. {r.get("trigger")}: {r.get("style")} @ {r.get("activity")}')
    return out


def styles():
    import strategy as S
    return list(S.STYLE_PROPERTIES)


def make_variants(me, scope):
    """Stage A variants: every other style on each tested row. scope: 'default' or 'all'."""
    key = effective_key(me)
    rows = me.get(key) or []
    di = default_row_idx(rows)
    todo = range(len(rows)) if scope == "all" else ([di] if di is not None else [])
    out = []
    for ri in todo:
        cur = rows[ri].get("style")
        for st in styles():
            if st == cur:
                continue
            m = copy.deepcopy(me)
            m[key][ri]["style"] = st
            out.append({"id": f"s{ri}:{st}", "row": ri, "kind": "style", "value": st,
                        "label": f'Row {ri + 1} ({rows[ri].get("trigger")}): {cur} -> {st}', "warrior": m})
    return out


def apply_changes(me, changes):
    """changes: [(row, field, value)] applied to a copy of `me`."""
    m = copy.deepcopy(me)
    key = effective_key(m)
    for ri, field, val in changes:
        m[key][ri][field] = val
    return m


# ----------------------------------------------------------------------------- pool
def pick_opponents(entries, cap):
    """Deterministic, evenly spread sample of at most `cap` pool entries (strongest-first ordering)."""
    ents = sorted(entries, key=lambda e: (-(e["warrior"].get("recognition", 0) or 0), e["warrior"].get("name", "")))
    if cap <= 0 or len(ents) <= cap:
        return ents
    step = len(ents) / cap
    return [ents[int(i * step)] for i in range(cap)]


# ----------------------------------------------------------------------------- statistics
def rate(per):
    w = sum(r["wins"] for r in per)
    n = sum(r["n"] for r in per)
    return 100.0 * w / n if n else 0.0


def paired(base_per, var_per):
    """(delta points, standard error) of variant vs baseline, from per-opponent win-rate differences."""
    d = []
    for b, v in zip(base_per, var_per):
        if b["n"] and v["n"]:
            d.append(100.0 * (v["wins"] / v["n"] - b["wins"] / b["n"]))
    if not d:
        return 0.0, 0.0
    mean = sum(d) / len(d)
    if len(d) < 5:
        # too few opponents to estimate spread across them (single-opponent counter-pick): binomial error
        nb = sum(b["n"] for b in base_per)
        nv = sum(v["n"] for v in var_per)
        pb = sum(b["wins"] for b in base_per) / nb if nb else 0.0
        pv = sum(v["wins"] for v in var_per) / nv if nv else 0.0
        se = 100.0 * math.sqrt(pb * (1 - pb) / max(nb, 1) + pv * (1 - pv) / max(nv, 1))
        return mean, se
    var = sum((x - mean) ** 2 for x in d) / (len(d) - 1)
    return mean, math.sqrt(var / len(d))


def verdict(delta, se):
    if delta >= max(2.0, 2 * se):
        return "Likely better"
    if delta >= max(1.0, se):
        return "Maybe better"
    if delta <= -max(2.0, 2 * se):
        return "Worse"
    return "No clear change"


# ----------------------------------------------------------------------------- running
class Runner:
    """Runs batches of (warrior variant x opponents) on a process pool and reports progress."""

    def __init__(self, engine_dir, workers, arena, emit, cancel):
        self.engine_dir, self.workers, self.arena = engine_dir, workers, arena
        self.emit, self.cancel = emit, cancel
        self.ex = None
        self.done = 0
        self.total = 0

    def __enter__(self):
        self.ex = ProcessPoolExecutor(max_workers=self.workers, initializer=core._init_worker,
                                      initargs=(self.engine_dir,))
        return self

    def __exit__(self, *exc):
        self.ex.shutdown(wait=False, cancel_futures=True)

    def plan(self, tasks_total):
        self.total += tasks_total

    def batch(self, variants, opps, n, salt, stage):
        """variants: [{id, warrior}] -> {id: [per-opponent result dicts aligned to opps]}"""
        chunks = [list(range(i, min(i + CHUNK, len(opps)))) for i in range(0, len(opps), CHUNK)]
        futs = {}
        for v in variants:
            for ci, idxs in enumerate(chunks):
                task = {"key": (v["id"], ci), "me": v["warrior"], "opps": [opps[i] for i in idxs], "n": n,
                        "arena": self.arena, "salt": salt}
                futs[self.ex.submit(core.simulate_many, task)] = (v["id"], ci)
        out = {v["id"]: [None] * len(opps) for v in variants}
        for f in as_completed(futs):
            if self.cancel.is_set():
                raise Cancelled()
            vid, ci = futs[f]
            res = f.result()
            for k, idx in enumerate(chunks[ci]):
                out[vid][idx] = res["per"][k]
            self.done += 1
            self.emit(("progress", self.done, self.total, stage))
        return out


def advise(engine_dir, workers, me, opps, arena, n, scope, emit, cancel, seed_offset=0):
    """Full three-stage analysis. `opps` are warrior dicts. Returns the result dict (see module docstring)."""
    variants = make_variants(me, scope)
    base = {"id": "base", "warrior": me}
    nchunks = -(-len(opps) // CHUNK)
    key = effective_key(me)
    di = default_row_idx(me.get(key) or [])
    stage_b_n = 9 if di is not None else 0
    conf_n = min(400, max(n * 2, 20))
    runner_total = (1 + len(variants)) * nchunks + stage_b_n * nchunks + (2 + TOP_CONFIRM) * nchunks
    fights = ((1 + len(variants) + stage_b_n) * n + (2 + TOP_CONFIRM) * conf_n) * len(opps)
    emit(("plan", fights))

    with Runner(engine_dir, workers, arena, emit, cancel) as run:
        run.plan(runner_total)

        # ---- stage A
        emit(("stage", "Baseline and style changes"))
        resA = run.batch([base] + variants, opps, n, seed_offset, "A")
        base_per = resA["base"]
        cands = []
        for v in variants:
            d, se = paired(base_per, resA[v["id"]])
            cands.append({**v, "pct": rate(resA[v["id"]]), "delta": d, "se": se})

        # ---- stage B: default-row activity at its best style
        stageb = []
        if di is not None:
            rows = me[key]
            best_style = rows[di]["style"]
            same_row = [c for c in cands if c["row"] == di and c["kind"] == "style" and c["delta"] > 0]
            if same_row:
                best_style = max(same_row, key=lambda c: c["delta"])["value"]
            cur_act = rows[di].get("activity")
            vb = []
            for act in range(10):
                if act == cur_act:
                    continue
                m = apply_changes(me, [(di, "style", best_style), (di, "activity", act)])
                vb.append({"id": f"a{di}:{best_style}@{act}", "row": di, "kind": "activity", "value": act,
                           "style": best_style,
                           "label": f'Row {di + 1} ({rows[di].get("trigger")}): {best_style} @ {act}', "warrior": m})
            emit(("stage", "Default-row activity"))
            resB = run.batch(vb, opps, n, seed_offset, "B")
            for v in vb:
                d, se = paired(base_per, resB[v["id"]])
                stageb.append({**v, "pct": rate(resB[v["id"]]), "delta": d, "se": se})
        cands += stageb
        cands.sort(key=lambda c: -c["delta"])

        # ---- stage C: confirm on fresh seeds
        top = [c for c in cands if c["delta"] > 0][:TOP_CONFIRM]
        combined = None
        changes = {}
        for c in cands:
            if c["delta"] > max(1.0, c["se"]) and c["kind"] == "style" and c["row"] not in changes:
                changes[c["row"]] = [(c["row"], "style", c["value"])]
        if stageb:
            ba = max(stageb, key=lambda c: c["delta"])
            if ba["delta"] > max(1.0, ba["se"]):
                changes[ba["row"]] = [(ba["row"], "style", ba["style"]), (ba["row"], "activity", ba["value"])]
        if changes:
            flat = [x for lst in changes.values() for x in lst]
            combined = {"id": "combined", "row": -1, "kind": "combined", "value": None,
                        "label": "All suggested changes together", "warrior": apply_changes(me, flat),
                        "changes": flat}
        conf_list = [{"id": c["id"], "warrior": c["warrior"]} for c in top]
        if combined:
            conf_list.append({"id": "combined", "warrior": combined["warrior"]})
        conf = {}
        conf_base = None
        if conf_list:
            emit(("stage", "Confirming on fresh fights"))
            resC = run.batch([{"id": "base", "warrior": me}] + conf_list, opps, conf_n, seed_offset + 1, "C")
            conf_base = resC["base"]
            for cl in conf_list:
                d, se = paired(conf_base, resC[cl["id"]])
                conf[cl["id"]] = {"pct": rate(resC[cl["id"]]), "delta": d, "se": se, "verdict": verdict(d, se)}
        for c in cands:
            if c["id"] in conf:
                c["conf"] = conf[c["id"]]
        if combined:
            combined["conf"] = conf.get("combined")

    # ---- matchup by opponent style, from the baseline
    by = {}
    for opp, r in zip(opps, base_per):
        s = default_style(opp)
        row = by.setdefault(s, [0, 0, 0])
        row[0] += 1
        row[1] += r["wins"]
        row[2] += r["n"]
    by_style = sorted(((s, c, 100.0 * w / nn if nn else 0.0) for s, (c, w, nn) in by.items()), key=lambda x: x[2])
    per_opp = [{"name": o.get("name"), "style": default_style(o), "wins": r["wins"], "n": r["n"],
                "error": r.get("error", "")} for o, r in zip(opps, base_per)]
    return {"baseline_pct": rate(base_per), "n": n, "conf_n": conf_n, "opps": len(opps), "candidates": cands,
            "combined": combined, "conf_baseline_pct": rate(conf_base) if conf_base else None,
            "by_style": by_style, "per_opp": per_opp, "fights": fights, "errors": sum(1 for r in base_per if r.get("error"))}
