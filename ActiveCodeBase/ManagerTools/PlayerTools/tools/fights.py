"""Fight & strategy analyzer (tool 3). Data: each result file's bouts + its fight_logs (RULES_KNOWLEDGE.md 3-4)."""
import math
import re
from collections import Counter, defaultdict

from bsdata.fightlog import parsed_fighter, parsed_switches
from report import html as H

SMALL_N = 10
REGION_RULES = [   # first match wins; order matters
    ("head", r"temple|headgear|skull|helm|head|face|jaw|throat|neck|(?<![a-z])eyes?(?![a-z])|(?<![a-z])ears?(?![a-z])|nose|brow"),
    ("arm", r"(?<![a-z])arms?(?![a-z])|shoulder|elbow|wrist|(?<![a-z])hands?(?![a-z])|forearm"),
    ("leg", r"(?<![a-z])legs?(?![a-z])|thigh|knee|shin|calf|foot|ankle|(?<![a-z])hips?(?![a-z])"),
    ("torso", r"torso|body|breastplate|chest|rib|abdomen|stomach|belly|midsection|waist|flank|gut|back"),
]
NON_PHYSICAL = re.compile(r"morale|confidence|defense|guard|form\b|attention|resolve|composure|footing", re.I)


def region_of(loc):
    if NON_PHYSICAL.search(loc):
        return None
    for name, pat in REGION_RULES:
        if re.search(pat, loc, re.I):
            return name
    return "armor/other" if "armor" in loc.lower() else None


def wilson(w, n, z=1.96):
    if n == 0:
        return 0.0, 0.0
    p = w / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    a = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (c - a) / d), min(1.0, (c + a) / d)


def armor_class(a):
    a = (a or "").upper()
    for key, cls in (("FULL PLATE", "plate"), ("HALF-PLATE", "plate"), ("CHAIN", "mail"), ("SCALE", "mail"),
                     ("BRIGANDINE", "medium"), ("CUIR", "medium"), ("LEATHER", "light"), ("CLOTH", "none/cloth")):
        if key in a:
            return cls
    return a.title() or None


def collect(ds):
    """One record per bout from my warrior's perspective."""
    idx = {(r["arena"], r["turn"], r["team_id"]): r for r in ds.results}
    recs = []
    # best-known profile of every opponent, from ANY of their parsed logs (latest wins); fills gaps in a single fight
    prof = {}
    for b in sorted(ds.bouts, key=lambda b: b["turn"]):
        rec_ = idx.get((b["arena"], b["turn"], b["team_id"]))
        f_ = rec_["fights"].get(str(b.get("fight_id"))) if rec_ else None
        if f_ and f_["parsed"].get("ok"):
            fi_ = parsed_fighter(f_["parsed"], b.get("opponent_name"))
            d_ = prof.setdefault((b.get("opponent_name") or "").lower(), {})
            for k_, v_ in fi_.items():
                if v_ not in (None, ""):
                    d_[k_] = v_
        if b.get("opponent_race"):
            prof.setdefault((b.get("opponent_name") or "").lower(), {}).setdefault("race", b["opponent_race"])
    for sc_ in ds.scouts:
        d_ = prof.setdefault((sc_.get("warrior_name") or "").lower(), {})
        d_.setdefault("weapon", sc_.get("primary_weapon"))
        d_.setdefault("armor", sc_.get("armor"))
        d_.setdefault("helm", sc_.get("helm"))
    for b in ds.bouts:
        rec = idx.get((b["arena"], b["turn"], b["team_id"]))
        f = rec["fights"].get(str(b.get("fight_id"))) if rec else None
        p = f["parsed"] if f else {}
        me = b["warrior_name"]
        opp = b.get("opponent_name")
        mine, theirs = dict(parsed_fighter(p, me)), dict(parsed_fighter(p, opp))
        snap0 = next((w for w in (rec or {}).get("warriors", []) if w["name"] == me), None) or {}
        if not mine.get("weapon") and snap0.get("primary_weapon"):
            mine["weapon"] = snap0["primary_weapon"]
        if not mine.get("armor") and snap0.get("armor"):
            mine["armor"] = snap0["armor"]
        for k_, v_ in prof.get((opp or "").lower(), {}).items():          # fall back to what we know of this opponent elsewhere
            if not theirs.get(k_) and v_:
                theirs[k_] = v_
        if not theirs.get("armor") and (theirs.get("race") in ("Peasant", "Monster") or not p.get("ok")):
            pass
        res = str(b.get("result", "")).upper()
        won = res.startswith("W")
        lost = res.startswith("L")
        strat = p.get("strategy") or []
        if not any(s_["row"] == "D" for s_ in strat):          # log table missing/unparsed: use the saved snapshot
            snap = next((w for w in (rec or {}).get("warriors", []) if w["name"] == me), None)
            if snap and snap.get("strategies"):
                rows, n_ = [], 0
                for st in snap["strategies"]:
                    isd = str(st.get("trigger", "")).startswith("Always")
                    n_ += 0 if isd else 1
                    rows.append({"row": "D" if isd else str(n_), "trigger": st.get("trigger", ""), "style": st.get("style", ""),
                                 "level": int(st.get("activity", 0)), "aim": st.get("aim_point", "None"),
                                 "defense": st.get("defense_point", "None")})
                strat = rows
        default = next((s_ for s_ in strat if s_["row"] == "D"), None) or (strat[-1] if strat else None)
        sw = Counter(row for (_m, row) in parsed_switches(p, me))
        opp_sw = len(parsed_switches(p, opp))
        taken, dealt = Counter(), Counter()
        for h in p.get("hits") or []:
            rg = region_of(h["location"])
            if not rg:
                continue
            (taken if h["defender"] == me else dealt)[rg] += 1
        recs.append({
            "career_n": ((b.get("wins") or 0) + (b.get("losses") or 0)) if b.get("wins") is not None and b.get("losses") is not None else None,
            "arena": b["arena"], "turn": b["turn"], "team_id": b["team_id"], "fight_id": b.get("fight_id"), "me": me, "opp": opp,
            "won": won, "lost": lost, "result": res, "type": b.get("fight_type", "standard"), "minutes": b.get("minutes", 0),
            "i_slain": bool(b.get("warrior_slain")), "opp_slain": bool(b.get("opponent_slain")),
            "opp_race": b.get("opponent_race") or theirs.get("race") or None,
            "my_weapon": (mine.get("weapon") or "").title() or None, "my_armor": (mine.get("armor") or "").title() or None,
            "opp_weapon": (theirs.get("weapon") or "").title() or None, "opp_armor": (theirs.get("armor") or "").title() or None,
            "opp_armor_class": armor_class(theirs.get("armor")) if theirs.get("armor") else None, "opp_record": (b.get("opponent_wins"), b.get("opponent_losses")),
            "strategy": [(s["row"], s["style"], s["level"], s["aim"], s["defense"], s["trigger"]) for s in strat],
            "default_style": default["style"] if default else None,
            "styles": sorted({s["style"] for s in strat}), "rows_fired": sw, "opp_switches": opp_sw,
            "taken": taken, "dealt": dealt, "has_log": bool(strat), "chal": bool(p.get("challenge_table")),
            "strat_rows": [dict(s_) for s_ in strat],
        })
    recs.sort(key=lambda r: (r["me"], r["arena"], r["turn"]))
    return recs


def _decided(rs):
    return [r for r in rs if r["won"] or r["lost"]]


def breakdown(recs, keyf, min_n=1):
    g = defaultdict(list)
    for r in _decided(recs):
        k = keyf(r)
        if k is not None:
            g[k].append(r)
    rows = []
    for k, rs in g.items():
        n = len(rs)
        w = sum(1 for r in rs if r["won"])
        lo, hi = wilson(w, n)
        rows.append({"key": k, "n": n, "w": w, "rate": w / n, "lo": lo, "hi": hi,
                     "mins": sum(r["minutes"] for r in rs) / n,
                     "kills": sum(1 for r in rs if r["opp_slain"]), "deaths": sum(1 for r in rs if r["i_slain"])})
    rows = [r for r in rows if r["n"] >= min_n]
    rows.sort(key=lambda r: -r["n"])
    return rows


def strategy_eras(wrecs):
    """Consecutive fights with identical strategy tables."""
    eras = []
    for r in wrecs:
        if not r["has_log"] or r.get("chal"):
            continue
        sig = tuple((s[1], s[2], s[3], s[4], s[5]) for s in r["strategy"])
        if eras and eras[-1]["sig"] == sig and eras[-1]["arena"] == r["arena"]:
            eras[-1]["recs"].append(r)
        else:
            eras.append({"sig": sig, "arena": r["arena"], "recs": [r], "strategy": r["strategy"]})
    return eras


def _key(row):
    return (row["row"], row["trigger"], row["style"], int(row["level"]), row["aim"], row["defense"])


def current_rows(wrecs, live, challenge=False):
    """Rows of the warrior's CURRENT strategy table (from the live save, so every trigger is listed), with how many of the
    fights that used that exact row it came into play in. Row D is the starting row of every fight."""
    src = (live or {}).get("challenge_strategies" if challenge else "strategies") or []
    rows = []
    for i, st in enumerate(src, 1):
        isd = (not st.get("trigger")) or str(st.get("trigger", "")).lower().startswith("always")
        rows.append({"row": "D" if isd else str(i), "trigger": "Always (Default Loop)" if isd else st.get("trigger", ""),
                     "style": st.get("style") or "None", "level": int(st.get("activity", 0) or 0),
                     "aim": st.get("aim_point") or "None", "defense": st.get("defense_point") or "None"})
    if not rows:     # no live copy: fall back to the table in the latest logged fight
        for r in reversed(wrecs):
            if r.get("chal") == challenge and r["strat_rows"]:
                rows = [dict(x) for x in r["strat_rows"]]
                break
    out = []
    for row in rows:
        k = _key(row)
        used = fired = 0
        for r in wrecs:
            if r.get("chal") != challenge or not r["strat_rows"]:
                continue
            if any(_key(x) == k for x in r["strat_rows"]):
                used += 1
                if row["row"] == "D" or r["rows_fired"].get(row["row"]):
                    fired += 1
        out.append({"row": row["row"], "style": row["style"], "level": row["level"], "trigger": row["trigger"],
                    "aim": row["aim"], "defense": row["defense"], "fired_fights": fired, "of": used})
    return out


def never_fired(wrecs, live=None):
    """Compatibility wrapper: returns (last regular era, rows of the current regular strategy)."""
    eras = strategy_eras(wrecs)
    return (eras[-1] if eras else None), current_rows(wrecs, live, False)


def analyze(ds, rules, opts=None):
    from tools.promotion import pick_live_records
    live_map = {(tid, w.get("name")): w for tid, arena, sec, w in pick_live_records(ds)}
    from tools.promotion import active_keys
    shown = active_keys(ds)
    recs = [r for r in collect(ds) if (r["team_id"], r["me"]) in shown]      # dead / retired / archived warriors are left out
    by_w = defaultdict(list)
    for r in recs:
        by_w[(r["team_id"], r["me"])].append(r)
    warriors = {}
    for key, rs in by_w.items():
        d = _decided(rs)
        if len(d) < 3:
            continue
        live = live_map.get(key)
        era, rows = never_fired(rs, live)
        crows = current_rows(rs, live, True) if (live or {}).get("challenge_strategies") else []
        taken, dealt = Counter(), Counter()
        for r in rs:
            taken.update(r["taken"])
            dealt.update(r["dealt"])
        warriors[key] = {"recs": rs, "n": len(d), "wins": sum(1 for r in d if r["won"]),
                         "by_style": breakdown(rs, lambda r: r["default_style"] if r["has_log"] else None),
                         "by_weapon": breakdown(rs, lambda r: r["opp_weapon"] if r["has_log"] else None),
                         "by_race": breakdown(rs, lambda r: r["opp_race"]),
                         "by_armor": breakdown(rs, lambda r: r["opp_armor_class"] if r["has_log"] else None),
                         "eras": strategy_eras(rs), "never": rows, "chal_rows": crows, "live": bool(live), "taken": taken, "dealt": dealt}
    allr = [r for r in recs]
    return {"recs": recs, "warriors": warriors,
            "by_type": breakdown(allr, lambda r: r["type"]),
            "by_style": breakdown(allr, lambda r: r["default_style"] if r["has_log"] else None),
            "by_my_weapon": breakdown(allr, lambda r: r["my_weapon"] if r["has_log"] else None),
            "by_opp_race": breakdown(allr, lambda r: r["opp_race"]),
            "by_opp_weapon": breakdown(allr, lambda r: r["opp_weapon"] if r["has_log"] else None),
            "by_opp_armor": breakdown(allr, lambda r: r["opp_armor_class"] if r["has_log"] else None),
            "by_length": breakdown(allr, lambda r: ("1-3 min" if r["minutes"] <= 3 else "4-6 min" if r["minutes"] <= 6
                                                    else "7-10 min" if r["minutes"] <= 10 else "11+ min")),
            "taken": sum((r["taken"] for r in recs), Counter()), "dealt": sum((r["dealt"] for r in recs), Counter())}


# --------------------------------------------------------------------------------------------- render
def _tbl(rows, label):
    body = []
    for r in rows:
        flag = ""
        if r["n"] < SMALL_N:
            flag = H.pill("small sample", "amber")
        elif r["rate"] < 0.40:
            flag = H.pill("weak", "bad")
        elif r["rate"] >= 0.75:
            flag = H.pill("strong", "good")
        body.append([r["key"], r["n"], f'{r["w"]}-{r["n"] - r["w"]}',
                     (f'{r["rate"]:.0%} ' + H.bar(r["rate"], 1.0, 70), f'{r["rate"]:.4f}'),
                     f'{r["lo"]:.0%}-{r["hi"]:.0%}', f'{r["mins"]:.1f}', r["kills"], r["deaths"], flag])
    return H.table([label, "Fights", "W-L", "Win %", "95% range", "Avg min", "Kills", "My deaths", ""],
                   body, numeric=(1, 5, 6, 7), raw_cols=(3, 8))


def _region_bars(taken, dealt):
    regs = ["head", "torso", "arm", "leg", "armor/other"]
    mt, md = max(taken.values() or [1]), max(dealt.values() or [1])
    rows = [[r, taken.get(r, 0), H.bar(taken.get(r, 0), mt, 110, ""), dealt.get(r, 0), H.bar(dealt.get(r, 0), md, 110, "")]
            for r in regs]
    return H.table(["Region", "Hits taken", "", "Hits landed", ""], rows, numeric=(1, 3), raw_cols=(2, 4), sortable=False)


def render(data, ds, rules=None):
    import sys
    from tools import fights_view
    return fights_view.render(data, ds, rules, sys.modules[__name__])
