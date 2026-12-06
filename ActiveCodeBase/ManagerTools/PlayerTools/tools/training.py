"""Training planner (tool 2).  Formula: RULES_KNOWLEDGE.md section 6 (warrior.train_skill)."""
import json
import os

from report import html as H
from tools.promotion import pick_live_records, is_shown

SKILL_MAX, ATTR_MAX = 9, 25
LABEL_W = {"Core": 3.0, "Useful": 1.5, "Neutral": 0.5, "Skip": 0.0, "Unused": 0.0}


def chance(rules, race, stat, gains):
    """Exact reproduction of warrior.train_skill's chance (before the random roll)."""
    t = rules.d["training"]
    base = t["base_chance_by_stat"][str(max(t["stat_min"], min(t["stat_max"], stat)))]
    mult = t["skill_level_multiplier_by_gains"].get(str(gains), 0.25)
    c = int(base * mult)
    if gains >= 8 and stat >= 15:
        c += int((stat - 14) * 1.5)
    if rules.race_mods(race).get("trains_stats_faster"):
        c = min(90, c + 7)
    elif race == "Half-Orc":
        c = min(90, c + 3)
    return max(5, min(90, c))


def expected_attempts(rules, race, stat, level_from, level_to):
    """Expected number of training attempts to raise a 0-9 ladder from level_from to level_to."""
    return sum(100.0 / chance(rules, race, stat, g) for g in range(level_from, level_to))


def styles_used(w):
    return [s.get("style") for s in (w.get("strategies") or []) if s.get("style")]


def relevance(rules, w):
    """-> {skill_key: label} using style_skills.json and the weapon-family rules."""
    used = set(styles_used(w))
    prim, sec = w.get("primary_weapon"), w.get("secondary_weapon")
    wskills = {rules.weapon_skill(prim)} if prim else set()
    sec_skill = rules.weapon_skill(sec) if sec else None
    core, useful, skip = set(), set(), set()
    for st in used:
        sd = rules.style_skills["styles"].get(st, {})
        for lst, tgt in ((sd.get("core", []), core), (sd.get("useful", []), useful), (sd.get("skip", []), skip)):
            for sk in lst:
                if sk == "weapon":
                    tgt.update(x for x in wskills if x)
                else:
                    tgt.add(sk)
    core.update(x for x in wskills if x)
    if sec_skill:
        useful.add(sec_skill)

    def blocked(sk):
        if sk in ("slash", "cleave", "bash", "strike"):
            return not rules.in_family(sk, prim) and not (sk == "bash" and sec and rules.in_family("bash", sec))
        if sk == "lunge":
            return "Lunge" not in used
        if sk == "throw":
            return "Opportunity Throw" not in used
        return False

    out = {}
    for sk in rules.skill_keys:
        if sk in rules.d["non_weapon_skills"]:
            if blocked(sk):
                out[sk] = "Skip"
            elif sk in core:
                out[sk] = "Core"
            elif sk in useful:
                out[sk] = "Useful"
            elif sk in skip and sk not in core and sk not in useful:
                out[sk] = "Skip"
            else:
                out[sk] = "Neutral"
        else:
            out[sk] = "Core" if sk in wskills else ("Useful" if sk == sec_skill else "Unused")
    for a in rules.attributes:
        out[a] = "Neutral" if a == "presence" else "Useful"
    return out


def plan_warrior(rules, w):
    race = w.get("race")
    INT, CON = w.get("intelligence", 10), w.get("constitution", 10)
    rel = relevance(rules, w)
    cands = []
    for sk in rules.skill_keys:
        lvl = (w.get("skills") or {}).get(sk, 0)
        if lvl >= SKILL_MAX:
            continue
        c = chance(rules, race, INT, lvl)
        cands.append({"key": sk, "kind": "skill", "level": lvl, "chance": c, "label": rel.get(sk, "Neutral")})
    for a in rules.attributes:
        val = w.get(a, 10)
        if val >= ATTR_MAX:
            continue
        g = (w.get("attribute_gains") or {}).get(a, 0)
        cands.append({"key": a, "kind": "attr", "level": val, "gains": g, "chance": chance(rules, race, CON, g),
                      "label": rel.get(a, "Useful")})
    for c in cands:
        c["score"] = LABEL_W[c["label"]] * c["chance"] / 100.0
    fight = sorted([c for c in cands if LABEL_W[c["label"]] > 0], key=lambda c: (-c["score"], -c["chance"]))
    cheap = sorted([c for c in cands if c["label"] != "Skip"], key=lambda c: -c["chance"])
    # distinct picks, a skill may repeat in a turn but suggestions show distinct best ones
    fight3, cheap3 = fight[:3], cheap[:3]
    return {"race": race, "INT": INT, "CON": CON, "cands": cands, "fight3": fight3, "cheap3": cheap3,
            "queue": list(w.get("trains") or []), "styles": sorted(set(styles_used(w))),
            "gain_per_turn_cheap": sum(c["chance"] for c in cheap3) / 100.0,
            "gain_per_turn_fight": sum(c["chance"] for c in fight3) / 100.0}


def queue_odds(rules, w, queue):
    """Current queue -> list of (name, chance%)."""
    out = []
    race, INT, CON = w.get("race"), w.get("intelligence", 10), w.get("constitution", 10)
    for t in queue:
        key = str(t).lower().replace(" ", "_").replace("&", "and")
        wk = rules.weapon_key(t)
        if wk:
            key = rules.weapons[wk]["skill_key"]
        if key in rules.attributes:
            out.append((t, chance(rules, race, CON, (w.get("attribute_gains") or {}).get(key, 0)), key))
        elif key in rules.skill_keys:
            lvl = (w.get("skills") or {}).get(key, 0)
            out.append((t, chance(rules, race, INT, lvl) if lvl < SKILL_MAX else 0, key))
        else:
            out.append((t, None, key))
    return out


def validate(ds, rules):
    """Compare the formula with every logged '(NN% chance)' skill training line."""
    stats = {"skill_checked": 0, "skill_mismatch": 0, "attr_checked": 0, "attr_mismatch": 0, "samples": [],
             "explained": 0}

    def explained(race, exp, logged):
        # Logs from before the Nov-2026 balance round have no Half-Orc +3 bonus.
        return race == "Half-Orc" and exp - logged == 3
    snap = {}
    for rec in ds.results:
        for w in rec["warriors"]:
            snap[(rec["arena"], rec["turn"], rec["team_id"], w["name"])] = w
    # attribute events grouped per (turn, warrior, attr) in order
    attr_groups = {}
    for ev in ds.training:
        w = snap.get((ev["arena"], ev["turn"], ev["team_id"], ev["warrior"]))
        if not w:
            continue
        if ev["kind"] == "skill":
            INT = ev.get("stat", w.get("intelligence"))
            exp = chance(rules, w.get("race"), INT, ev["level"])
            stats["skill_checked"] += 1
            if exp != ev["chance"] and explained(w.get("race"), exp, ev["chance"]):
                stats["explained"] += 1
            elif exp != ev["chance"]:
                stats["skill_mismatch"] += 1
                if len(stats["samples"]) < 8:
                    stats["samples"].append((ev["warrior"], ev["turn"], ev["raw"], f"formula says {exp}%"))
        else:
            key = ev["key"].lower()
            attr_groups.setdefault((ev["arena"], ev["turn"], ev["team_id"], ev["warrior"], key), []).append((ev, w))
    for (arena, turn, tid, name, key), evs in attr_groups.items():
        if key not in rules.attributes:
            continue
        G = (evs[0][1].get("attribute_gains") or {}).get(key)
        if G is None:
            continue
        succ_after = sum(1 for e, _ in evs if e["success"])
        w = evs[0][1]
        CON = w.get("constitution", 10)
        for e, _ in evs:
            gains_before = G - succ_after
            con_now = CON - succ_after if key == "constitution" else CON   # CON used for THIS roll
            exp = chance(rules, w.get("race"), con_now, max(0, gains_before))
            stats["attr_checked"] += 1
            if exp != e["chance"] and explained(w.get("race"), exp, e["chance"]):
                stats["explained"] += 1
            elif exp != e["chance"]:
                stats["attr_mismatch"] += 1
                if len(stats["samples"]) < 8:
                    stats["samples"].append((name, turn, e["raw"], f"formula says {exp}% (gains before {gains_before}, CON {con_now})"))
            if e["success"]:
                succ_after -= 1
    return stats


# ---- measured worth of training (skill_values.json, made by ReplacementBuilder/rb_export_values.py) -------------------------
_VALUES = None
TRAINABLE_ATTRS = ("strength", "dexterity", "constitution", "intelligence", "presence")


def measured_values():
    """Win-rate worth of one more skill level / attribute point, measured in the combat engine. {} when the file is missing."""
    global _VALUES
    if _VALUES is None:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skill_values.json")
        try:
            with open(path, encoding="utf-8") as f:
                _VALUES = json.load(f)
        except (OSError, ValueError):
            _VALUES = {}
    return _VALUES


def _options(rules, w, mv):
    """{key: (kind, worth per level in win-rate points, current level, governing stat)} for everything still trainable."""
    race = w.get("race")
    INT, CON = w.get("intelligence", 10), w.get("constitution", 10)
    rel = relevance(rules, w)
    prim = w.get("primary_weapon")
    wsk = rules.weapon_skill(prim) if prim else None
    opts = {}
    for sk, per in (mv.get("skill_per_level") or {}).items():
        key = wsk if sk == "weapon" else sk
        if not key or key not in rules.skill_keys:
            continue
        lvl = (w.get("skills") or {}).get(key, 0)
        if lvl >= SKILL_MAX:
            continue
        if sk != "weapon" and rel.get(key) == "Skip":          # a skill this warrior's weapon or strategy cannot use
            continue
        opts[key] = ("skill", max(0.0, per), lvl, INT)
    curve = (mv.get("attr_curve") or {}).get(race) or mv.get("attr_curve_all") or {}
    extra = mv.get("attr_training_extra") or {}
    for a in TRAINABLE_ATTRS:
        v = w.get(a, 10)
        if v >= ATTR_MAX or a not in curve:
            continue
        c = curve[a]
        worth = max(0.0, c.get(str(v + 1), 0.0) - c.get(str(v), 0.0)) + extra.get(a, 0.0)
        opts[a] = ("attr", worth, (w.get("attribute_gains") or {}).get(a, 0), CON)
    return opts


def _p(rules, race, stat, level):
    lo = int(level)
    a = chance(rules, race, stat, lo) / 100.0
    f = level - lo
    return a if f <= 1e-9 else a * (1 - f) + chance(rules, race, stat, lo + 1) / 100.0 * f


def measured_plan(rules, w, sessions=3):
    """Best use of this turn's sessions by chance x measured worth. -> {"rows": [...], "total": expected win-rate points} or None."""
    mv = measured_values()
    if not mv:
        return None
    opts = _options(rules, w, mv)
    if not opts:
        return None
    race = w.get("race")
    lv = {k: float(o[2]) for k, o in opts.items()}
    first = {}
    count = {}
    gain = {}
    for _ in range(sessions):
        best, bv = None, -1.0
        for k, (kind, worth, _l, stat) in opts.items():
            if kind == "skill" and lv[k] >= SKILL_MAX:
                continue
            ev = _p(rules, race, stat, lv[k]) * worth
            if ev > bv:
                best, bv = k, ev
        if best is None:
            break
        kind, worth, _l, stat = opts[best]
        p = _p(rules, race, stat, lv[best])
        first.setdefault(best, p)
        count[best] = count.get(best, 0) + 1
        gain[best] = gain.get(best, 0.0) + p * worth
        lv[best] += p
    rows = [{"key": k, "times": count[k], "chance": round(first[k] * 100), "worth": opts[k][1], "gain": gain[k], "kind": opts[k][0]}
            for k in sorted(count, key=lambda k: -gain[k])]
    return {"rows": rows, "total": sum(gain.values())}


def queue_worth(rules, w, queue):
    """Expected win-rate points the queued sessions are worth, by the same measure. None when nothing is measured."""
    mv = measured_values()
    if not mv or not queue:
        return None
    opts = _options(rules, w, mv)
    race = w.get("race")
    lv = {k: float(o[2]) for k, o in opts.items()}
    total = 0.0
    for t in queue:
        key = str(t).lower().replace(" ", "_").replace("&", "and")
        wk = rules.weapon_key(t)
        if wk:
            key = rules.weapons[wk]["skill_key"]
        if key not in opts:
            continue                                  # maxed, unmeasured (for example a secondary weapon) or a skill it cannot use
        kind, worth, _l, stat = opts[key]
        if kind == "skill" and lv[key] >= SKILL_MAX:
            continue
        p = _p(rules, race, stat, lv[key])
        total += p * worth
        lv[key] += p
    return total


def analyze(ds, rules, opts=None):
    plans = []
    for tid, arena, section, w in pick_live_records(ds):
        if w.get("race") == "Monster" or not is_shown(arena, section, w):
            continue
        plans.append({"team_id": tid, "arena": arena, "name": w.get("name"), "w": w,
                      "plan": plan_warrior(rules, w), "queue": queue_odds(rules, w, w.get("trains") or []),
                      "measured": measured_plan(rules, w), "queue_worth": queue_worth(rules, w, w.get("trains") or [])})
    plans.sort(key=lambda p: (p["team_id"], p["name"]))
    return {"plans": plans, "validation": validate(ds, rules)}


def _lbl(c):
    k = {"Core": "good", "Useful": "", "Neutral": "dim", "Skip": "bad", "Unused": "dim"}[c]
    return H.pill(c, k)


def _name(rules, key):
    return rules.weapon_display(key) if key in rules.weapons else key.replace("_", " ").title()


def render(data, ds, rules=None):
    from bsdata.rules import Rules
    rules = rules or Rules()
    v = data["validation"]
    ok = v["skill_mismatch"] == 0 and v["attr_mismatch"] == 0
    out = ["<h2>Training Planner</h2>",
           "<p class='dim'>Each warrior may queue 3 trains per turn. Chance = base(INT or CON) x level multiplier, plus mastery and race "
           "bonuses, clamped 5-90% (exact game formula). Skills are governed by INT, attributes by CON. "
           "'Fight priority' favours skills your strategy and weapon actually use; 'Fastest +1' maximizes trains for promotion.</p>",
           H.card("<b>Only skills that can still be trained are listed.</b> A skill already at level 9 (the maximum) cannot be trained any further, "
                  "so it does not appear in these lists. The same goes for an attribute that has reached 25. "
                  "If a warrior's favourite skill seems to be missing, it is probably already maxed.")]
    out.append(H.card(
        f"<b>Formula check against your logs:</b> skill lines {v['skill_checked'] - v['skill_mismatch']}/{v['skill_checked']} match; "
        f"attribute lines {v['attr_checked'] - v['attr_mismatch']}/{v['attr_checked']} match. "
        + (f"<span class='good'>All match</span>" + (f" ({v['explained']} older Half-Orc lines are 3% lower in the log: they predate the Half-Orc +3 balance round)" if v["explained"] else "") if ok else "<span class='bad'>Mismatches - the game's training rules may have changed; refresh the engine.</span>")
        + ("<details><summary>mismatch samples</summary><pre>" + H.esc("\n".join(" | ".join(map(str, s)) for s in v["samples"])) + "</pre></details>" if v["samples"] else ""),
        "" if ok else "warn"))
    out.append(H.arena_bar())
    for p in data["plans"]:
        pl, w = p["plan"], p["w"]
        trains = sum((w.get("skills") or {}).values()) + sum((w.get("attribute_gains") or {}).values())
        head = (f"{H.esc(p['name'])} - team {p['team_id']} - {H.esc(pl['race'])} - INT {pl['INT']} / CON {pl['CON']} - "
                f"{trains} trains - {H.esc(', '.join(pl['styles']) or 'no strategy')}")
        body = []
        if p["queue"]:
            body.append("<b>Current queue:</b> " + ", ".join(
                f"{H.esc(n)} ({'chance n/a' if c is None else str(c) + '%'})" for n, c, _ in p["queue"]) +
                f" &rarr; expected {sum((c or 0) for _, c, _ in p['queue']) / 100:.1f} gains/turn")
        mp = p.get("measured")
        if mp:
            qw = p.get("queue_worth")
            rows_m = [[_name(rules, r["key"]) + (f" x{r['times']}" if r["times"] > 1 else ""), f"{r['chance']}%", f"{r['worth']:+.2f}", f"{r['gain']:+.2f}"]
                      for r in mp["rows"]]
            cmp = ""
            if qw is not None:
                better = mp["total"] - qw
                cmp = (f" Your queue is worth about {qw:+.2f} this turn" +
                       (f"; the measured best is {mp['total']:+.2f}, so changing it gains about {better:.2f}." if better > 0.05 else ", which is about the best available."))
            body.append("<div><h3>Best for winning (measured in combat)</h3>" +
                        H.table(["Train", "Chance", "Worth per level", "Expected gain"], rows_m, numeric=(1, 2, 3), sortable=False) +
                        "<div class='dim'>Worth = win-rate points one more level adds in a fight, measured by replaying real warriors in the game's combat engine "
                        "(the weapon skill is worth far more than any other skill; it was measured around warriors' current levels, so the last levels may be worth somewhat less). Expected gain = chance x worth, in win-rate points, for this turn's three sessions."
                        + cmp + "</div></div>")

        def lst(items):
            rows = [[_name(rules, c["key"]), c["level"], f"{c['chance']}%", _lbl(c["label"]),
                     f"{expected_attempts(rules, pl['race'], pl['INT'], c['level'], 9):.0f}" if c["kind"] == "skill" else "-"] for c in items]
            return H.table(["Train", "Level/Value", "Chance", "Use", "Attempts to 9"], rows, numeric=(1, 2, 4), raw_cols=(3,), sortable=False)
        body.append(f"<div class='grid2'><div><h3>Fight priority (top 3)</h3>{lst(pl['fight3'])}"
                    f"<div class='dim'>~{pl['gain_per_turn_fight']:.1f} gains/turn</div></div>"
                    f"<div><h3>Fastest +1 trains (for promotion)</h3>{lst(pl['cheap3'])}"
                    f"<div class='dim'>~{pl['gain_per_turn_cheap']:.1f} gains/turn</div></div></div>")
        need = max(0, 45 - trains)
        if need and pl["gain_per_turn_cheap"] > 0:
            body.append(f"<div class='dim'>To reach 45 trains by the fastest route: about "
                        f"{need / pl['gain_per_turn_cheap']:.0f} turns (chances fall as levels rise, so this is optimistic).</div>")
        allrows = [[_name(rules, c["key"]), c["kind"], c["level"], f"{c['chance']}%", _lbl(c["label"])]
                   for c in sorted(pl["cands"], key=lambda c: (-LABEL_W[c["label"]], -c["chance"]))]
        body.append("<details><summary>All trainable skills and attributes</summary>" +
                    H.table(["Train", "Type", "Level/Value", "Chance", "Use"], allrows, numeric=(2, 3), raw_cols=(4,)) + "</details>")
        out.append(f"<details class='card' data-arena='{p['arena']}'><summary>{head}</summary>{''.join(body)}</details>")
    return "".join(out)
