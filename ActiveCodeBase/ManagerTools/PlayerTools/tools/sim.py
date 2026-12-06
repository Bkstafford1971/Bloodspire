"""
What-if combat simulator (tool 5). Runs the REAL combat engine (frozen copy in PlayerTools/engine/).

Honest limits: opponents' skills, attributes and strategies are not saved locally. Opponents are *estimates*
rebuilt from what IS known (race, weapons, armor, helm, height, record/fights, HP from a scout report) plus
documented assumptions (see build_opponent). Treat results as directional; the calibration section compares
simulated win rates with your real results so you can judge how far to trust them.
"""
import copy
import math
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(HERE, "engine")
_E = {}

SKILL_CAP = 9
DEFAULT_TRIGGER = "Always (Default Loop)"


def engine():
    """Lazily import the bundled engine; returns (warrior_module, combat_module)."""
    if not _E:
        if ENGINE not in sys.path:
            sys.path.insert(0, ENGINE)
        import warrior as W
        import combat as C
        _E["W"], _E["C"] = W, C
    return _E["W"], _E["C"]


def wilson(w, n, z=1.96):
    if n == 0:
        return 0.0, 0.0
    p = w / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    a = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (c - a) / d), min(1.0, (c + a) / d)


def _pf(parsed, name):
    from bsdata.fightlog import parsed_fighter
    return parsed_fighter(parsed, name) or None


def clone(d):
    return copy.deepcopy(d)


# ------------------------------------------------------------------------------------------ what-if edits
def default_row(d):
    for s in d.get("strategies") or []:
        if str(s.get("trigger", "")).startswith("Always"):
            return s
    return (d.get("strategies") or [None])[-1]


def with_default_style(d, style, activity=None, aim=None):
    x = clone(d)
    r = default_row(x)
    if r is None:
        x["strategies"] = [{"trigger": DEFAULT_TRIGGER, "style": style, "activity": activity or 5,
                            "aim_point": aim or "None", "defense_point": "None"}]
        return x
    r["style"] = style
    if activity is not None:
        r["activity"] = activity
    if aim is not None:
        r["aim_point"] = aim
    return x


def with_skill_delta(d, skill, delta):
    x = clone(d)
    sk = x.setdefault("skills", {})
    sk[skill] = max(0, min(SKILL_CAP, sk.get(skill, 0) + delta))
    return x


def with_gear(d, armor=None, helm=None, primary=None, secondary=None):
    x = clone(d)
    if armor is not None:
        x["armor"] = armor
    if helm is not None:
        x["helm"] = helm
    if primary is not None:
        x["primary_weapon"] = primary
    if secondary is not None:
        x["secondary_weapon"] = secondary
    return x


# ------------------------------------------------------------------------------------------ opponents
def _title_armor(rules, name):
    """Normalize armor/helm text (logs add flavor text, e.g. 'BRIGANDINE, PLATES CATCHING ...') to a known name."""
    if not name:
        return "None"
    low = str(name).split(",")[0].strip().lower()
    for k in rules.d["armor_pieces"]:
        if k.lower() == low:
            return k
    for k in sorted(rules.d["armor_pieces"], key=len, reverse=True):   # longest known name contained in the text
        if k != "None" and k.lower() in low:
            return k
    return "None"


def _skill_weights(rules, race, primary, secondary, style):
    sd = rules.style_skills["styles"].get(style, {"core": [], "useful": []})
    wskill = rules.weapon_skill(primary)
    sec = rules.weapon_skill(secondary) if secondary and str(secondary).lower() != "open hand" else None
    w = {}

    def add(k, v):
        if not k:
            return
        if k in ("slash", "cleave", "bash", "strike") and not rules.in_family(k, primary):
            return
        if k == "lunge" and style != "Lunge":
            return
        if k == "throw" and style != "Opportunity Throw":
            return
        w[k] = max(w.get(k, 0), v)
    add(wskill, 3.0)
    defend = "dodge" if style in rules.style_skills["defends_by"]["dodge"] else "parry"
    add(defend, 2.5)
    add("initiative", 2.0)
    for k in sd.get("core", []):
        if k != "weapon":
            add(k, 1.5)
    if defend == "parry":
        add("riposte", 1.5)
    add(sec, 1.0)
    return w


def distribute_skills(total, weights, cap=SKILL_CAP):
    skills = {k: 0 for k in weights}
    for _ in range(int(total)):
        cand = [(w / (skills[k] + 1.0), k) for k, w in weights.items() if skills[k] < cap]
        if not cand:
            break
        skills[max(cand)[1]] += 1
    return skills


def estimate_attrs(rules, race, hp=None, height_in=None):
    """Estimate attributes from known HP/height. Others default to 12. Returns dict."""
    W, _ = engine()
    a = {"strength": 13, "dexterity": 12, "constitution": 13, "intelligence": 12, "presence": 12, "size": 12}
    hp_bonus = rules.race_mods(race).get("hp_bonus", 0)
    if height_in:
        best = None
        for s in range(3, 26):
            tmp = dict(_TEMPLATE_FOR_EST, race=race, size=s)
            try:
                w = W.Warrior.from_dict(clone(tmp))
                err = abs(w.height_in - height_in)
            except Exception:
                continue
            if best is None or err < best[0]:
                best = (err, s)
        if best:
            a["size"] = best[1]
    if hp:
        x = (hp - hp_bonus) / 1.8 - a["size"]
        c = max(3, min(25, round(x / 3.5)))
        s_ = max(3, min(25, round(x - 2.5 * c)))
        a["constitution"], a["strength"] = c, s_
    return a


_RULES = {}
_TEMPLATE_FOR_EST = {}


def rules_ref():
    return _RULES.get("r")


def set_context(rules, template):
    """Register rules + a full warrior dict used as the structural template for new warriors."""
    _RULES["r"] = rules
    _TEMPLATE_FOR_EST.clear()
    _TEMPLATE_FOR_EST.update(clone(template))


def build_opponent(rules, template, name="OPPONENT", race="Human", primary="Short Sword", secondary=None, backup=None,
                   armor="Leather", helm="Steel Cap", fights=20, hp=None, height_in=None, style=None, activity=6,
                   aim="None", attrs=None, skill_trains=None, gender="Male"):
    """Estimated opponent. Assumptions (documented in RULES_KNOWLEDGE.md): attributes from HP/height else 12-13s;
    total skill trains ~ 0.9 x fights (observed ratio ~1.15 trains/fight incl. attributes); trains spread over the
    weapon, defense, initiative and the style's core skills; one default-loop strategy row."""
    set_context(rules, template)
    d = clone(template)
    wk = rules.weapon_key(primary)
    if not style:
        prefs = (rules.weapons.get(wk) or {}).get("preferred_styles") or []
        style = next((s for s in prefs if s in rules.d["styles"]), "Strike")
    a = attrs or estimate_attrs(rules, race, hp, height_in)
    d.update({"name": name, "race": race, "gender": gender, "primary_weapon": rules.weapon_display(wk) if wk else primary,
              "secondary_weapon": secondary or "Open Hand", "backup_weapon": backup, "armor": _title_armor(rules, armor),
              "helm": _title_armor(rules, helm), "wins": 0, "losses": 0, "kills": 0, "total_fights": fights,
              "fight_history": [], "injuries": {k: 0 for k in (d.get("injuries") or {})}, "attribute_gains": {},
              "is_dead": False, "is_retired": False, "trains": [], "streak": 0, "popularity": 10, "recognition": 0})
    d.update(a)
    weights = _skill_weights(rules, race, d["primary_weapon"], secondary, style)
    total = skill_trains if skill_trains is not None else round(OPP_TRAIN_FACTOR * fights)
    sk = {k: 0 for k in (template.get("skills") or {})}
    sk.update(distribute_skills(total, weights))
    d["skills"] = sk
    d["strategies"] = [{"trigger": DEFAULT_TRIGGER, "style": style, "activity": activity,
                        "aim_point": aim, "defense_point": "None"}]
    d["challenge_strategies"], d["challenge_strategy_enabled"] = [], False
    return d


def opponent_from_scout(rules, template, s):
    return build_opponent(rules, template, name=(s.get("name") or "SCOUTED") + " (est)", race=s.get("race") or "Human",
                          primary=s.get("primary_weapon") or "Short Sword", secondary=s.get("secondary_weapon"),
                          armor=s.get("armor"), helm=s.get("helm"), fights=s.get("fights") or 20, hp=s.get("hp"),
                          height_in=s.get("height_in"), style=s.get("style"))


def opponent_from_log(rules, template, fighter, race, fights, name="OPP"):
    """fighter: parsed log header dict (weapon, offhand, armor, helm, height_in...)."""
    return build_opponent(rules, template, name=name, race=race or fighter.get("race") or "Human",
                          primary=(fighter.get("weapon") or "Short Sword").title(),
                          secondary=(fighter.get("offhand") or None) and fighter["offhand"].title(),
                          armor=fighter.get("armor"), helm=fighter.get("helm"), fights=fights,
                          height_in=fighter.get("height_in"))


# ------------------------------------------------------------------------------------------ fights
def duel(a, b, n=200, seed0=1000):
    """A vs B, n fights, alternating who is passed first (removes ordering bias). Returns dict about A."""
    W, C = engine()
    wins = kills = deaths = 0
    mins = 0
    an, bn = a["name"], b["name"]
    if an == bn:
        b = clone(b)
        b["name"] = bn + " (opp)"
    for i in range(n):
        random.seed(seed0 + i)
        A, B = W.Warrior.from_dict(clone(a)), W.Warrior.from_dict(clone(b))
        r = C.run_fight(A, B, "TEAM A", "TEAM B", "MGR A", "MGR B") if i % 2 == 0 else \
            C.run_fight(B, A, "TEAM B", "TEAM A", "MGR B", "MGR A")
        a_won = r.winner is A
        wins += a_won
        mins += r.minutes_elapsed
        if a_won and r.loser_died:
            kills += 1
        if (not a_won) and r.loser_died:
            deaths += 1
    lo, hi = wilson(wins, n)
    return {"n": n, "wins": wins, "rate": wins / n, "lo": lo, "hi": hi, "avg_min": mins / n, "kills": kills, "deaths": deaths}


def per_opponent(me, opps, n_each=20, seed0=1000):
    """Same fights as vs_field, but one result per opponent: [(opponent dict, duel result)]."""
    return [(o, duel(me, o, n_each, seed0 + 7919 * k)) for k, o in enumerate(opps)]


def vs_field(me, opps, n_each=20, seed0=1000):
    """Win rate of `me` over a list of opponent dicts (each fought n_each times, shared seeds)."""
    tw = tn = 0
    kills = deaths = 0
    mins = 0.0
    for k, o in enumerate(opps):
        r = duel(me, o, n_each, seed0 + 7919 * k)
        tw += r["wins"]
        tn += r["n"]
        kills += r["kills"]
        deaths += r["deaths"]
        mins += r["avg_min"] * r["n"]
    lo, hi = wilson(tw, tn)
    return {"n": tn, "wins": tw, "rate": tw / tn if tn else 0, "lo": lo, "hi": hi, "avg_min": mins / max(1, tn),
            "kills": kills, "deaths": deaths}


# ------------------------------------------------------------------------------------------ labs
def _lab(base, variants, opps, n_each, seed0=1000):
    """variants: list of (label, warrior_dict). Common seeds across variants => paired comparison."""
    b = vs_field(base, opps, n_each, seed0)
    rows = [{"label": "(current)", "delta": 0.0, **b}]
    for label, v in variants:
        try:
            r = vs_field(v, opps, n_each, seed0)
        except Exception as e:                      # e.g. gear the engine rejects
            rows.append({"label": label, "error": str(e)[:80], "rate": 0, "delta": 0, "n": 0, "lo": 0, "hi": 0})
            continue
        rows.append({"label": label, "delta": r["rate"] - b["rate"], **r})
    rows.sort(key=lambda r: -r["rate"])
    return rows


def style_lab(rules, me, opps, n_each=20):
    cur = default_row(me)
    act = cur.get("activity") if cur else 5
    return _lab(me, [(s, with_default_style(me, s, act)) for s in rules.d["styles"]], opps, n_each)


def activity_lab(rules, me, opps, n_each=20):
    r = default_row(me) or {}
    return _lab(me, [(f"{r.get('style', '?')} @ {a}", with_default_style(me, r.get("style", "Strike"), a)) for a in range(10)],
                opps, n_each)


def aim_lab(rules, me, opps, n_each=20):
    r = default_row(me) or {}
    return _lab(me, [(f"aim: {p}", with_default_style(me, r.get("style", "Strike"), None, p))
                     for p in rules.d["aim_defense_points"]], opps, n_each)


def armor_lab(rules, me, opps, n_each=20):
    v = [(f"armor: {a}", with_gear(me, armor=a)) for a in ["None"] + rules.d["armor_tiers"]]
    v += [(f"helm: {h}", with_gear(me, helm=h)) for h in ["None"] + rules.d["helm_tiers"]]
    return _lab(me, v, opps, n_each)


def weapon_lab(rules, me, opps, n_each=20, same_skill=True):
    """Try every weapon with the SAME skill level the warrior has in the current primary weapon."""
    cur = rules.weapon_skill(me.get("primary_weapon"))
    lvl = (me.get("skills") or {}).get(cur, 0)
    v = []
    for k, w in rules.weapons.items():
        if w.get("is_shield"):
            continue
        x = with_gear(me, primary=w["display"])
        if same_skill:
            x = clone(x)
            x["skills"][w["skill_key"]] = max(x["skills"].get(w["skill_key"], 0), lvl)
        v.append((f"weapon: {w['display']} (skill {x['skills'].get(w['skill_key'], 0)})", x))
    return _lab(me, v, opps, n_each)


def train_lab(rules, me, opps, n_each=20, plus=1):
    """Which skill is worth training next? +`plus` level in each non-maxed skill vs the current build."""
    v = []
    for sk in rules.skill_keys:
        if (me.get("skills") or {}).get(sk, 0) >= SKILL_CAP:
            continue
        # only skills that could matter: weapon + non-weapon
        v.append((f"+{plus} {rules.weapon_display(sk) if sk in rules.weapons else sk}", with_skill_delta(me, sk, plus)))
    return _lab(me, v, opps, n_each)


# ------------------------------------------------------------------------------------------ calibration
OPP_TRAIN_FACTOR = 0.9          # opponent skill trains ~= factor x opponent fights (calibrated against real results)
SNAP_KEYS = ("strength", "dexterity", "constitution", "intelligence", "presence", "size", "skills", "armor", "helm",
             "primary_weapon", "secondary_weapon", "strategies", "attribute_gains")


def set_train_factor(f):
    global OPP_TRAIN_FACTOR
    OPP_TRAIN_FACTOR = float(f)


def _historic(current, snap):
    h = clone(current)
    for k in SNAP_KEYS:
        if snap.get(k) is not None:
            h[k] = clone(snap[k])
    return h


def matchups(ds, rules, my_dicts, min_fights=15):
    """Every real STANDARD fight of warriors with >= min_fights, as (my historic build, opponent facts, real result)."""
    idx = {(r["arena"], r["turn"], r["team_id"]): r for r in ds.results}
    per = {}
    for b in ds.bouts:
        key = (b["team_id"], b["warrior_name"])
        if key not in my_dicts or b.get("fight_type", "standard") != "standard" or b["arena"] != "normal":
            continue
        rec = idx.get((b["arena"], b["turn"], b["team_id"]))
        f = rec["fights"].get(str(b.get("fight_id"))) if rec else None
        if not f or not f["parsed"].get("ok"):
            continue
        fi = _pf(f["parsed"], b.get("opponent_name"))
        snap = next((w for w in rec["warriors"] if w["name"] == b["warrior_name"]), None)
        if not fi or not snap:
            continue
        per.setdefault(key, []).append({
            "me": _historic(my_dicts[key], snap), "fighter": fi, "race": b.get("opponent_race"),
            "fights": (b.get("opponent_wins") or 0) + (b.get("opponent_losses") or 0),
            "won": str(b.get("result", "")).upper().startswith("W"), "turn": b["turn"]})
    return {k: v for k, v in per.items() if len(v) >= min_fights}


def calibrate(ds, rules, my_dicts, factors=(0.5, 0.7, 0.9, 1.1, 1.3, 1.6), n_each=6, min_fights=15, progress=None):
    """Sweep the opponent-training factor; compare simulated vs real win rate against the opponents actually faced.
    Returns {'sweep': [{factor, sim_rate, real_rate, bias}], 'best': factor, 'rows': per-warrior rows at best}."""
    pm = matchups(ds, rules, my_dicts, min_fights)
    if not pm:
        return {"sweep": [], "best": OPP_TRAIN_FACTOR, "rows": []}
    template = next(iter(my_dicts.values()))
    set_context(rules, template)
    real_w = sum(m["won"] for v in pm.values() for m in v)
    real_n = sum(len(v) for v in pm.values())
    sweep, by_factor = [], {}
    for fi_, fac in enumerate(factors):
        tw = tn = 0
        rows = []
        for (tid, name), ms in pm.items():
            w_ = n_ = 0
            for k, m in enumerate(ms):
                opp = build_opponent(rules, template, name="OPP", race=m["race"] or m["fighter"].get("race") or "Human",
                                     primary=(m["fighter"].get("weapon") or "Short Sword").title(),
                                     secondary=m["fighter"].get("offhand") and m["fighter"]["offhand"].title(),
                                     armor=m["fighter"].get("armor"), helm=m["fighter"].get("helm"),
                                     fights=m["fights"], height_in=m["fighter"].get("height_in"),
                                     skill_trains=round(fac * m["fights"]))
                r = duel(m["me"], opp, n_each, 5000 + 31 * k)
                w_ += r["wins"]
                n_ += r["n"]
            rr = sum(m["won"] for m in ms) / len(ms)
            rows.append({"team_id": tid, "name": name, "real_n": len(ms), "real_rate": rr, "sim_rate": w_ / n_,
                         "diff": w_ / n_ - rr})
            tw += w_
            tn += n_
        sweep.append({"factor": fac, "sim_rate": tw / tn, "real_rate": real_w / real_n, "bias": tw / tn - real_w / real_n})
        by_factor[fac] = rows
        if progress:
            progress(f"Calibrating simulator ({fi_ + 1}/{len(factors)})...", None)
    best = min(sweep, key=lambda r: abs(r["bias"]))["factor"]
    return {"sweep": sweep, "best": best, "rows": sorted(by_factor[best], key=lambda r: -r["real_n"])}


# ------------------------------------------------------------------------------------------ report section
def live_dicts(ds, normal_only=False):
    from tools.promotion import pick_live_records
    out = {}
    for tid, arena, sec, w in pick_live_records(ds):
        from tools.promotion import is_shown
        if not is_shown(arena, sec, w) or w.get("race") in ("Monster", "Peasant"):
            continue
        if normal_only and arena != "normal":
            continue
        out[(tid, w["name"])] = w
    return out


def analyze(ds, rules, opts=None):
    opts = opts or {}
    if opts.get("skip_sim"):
        return {"skipped": True}
    live = live_dicts(ds)
    if not live:
        return {"cal": None}
    cal = calibrate(ds, rules, live)
    if cal["sweep"]:
        set_train_factor(cal["best"])
        try:
            import json
            os.makedirs(os.path.join(HERE, "cache"), exist_ok=True)
            with open(os.path.join(HERE, "cache", "sim_factor.json"), "w") as f:
                json.dump({"factor": cal["best"], "folder": ds.root}, f)
        except OSError:
            pass
    return {"cal": cal, "n_live": len(live)}


def render(data, ds, rules=None):
    from report import html as H
    from tools.sim_view import PANEL
    out = ["<h2>Combat Simulator</h2>", PANEL, "<h2>How far can you trust it? (calibration)</h2>",
           "<p class='dim'>To check the simulator, it replays your real past fights and compares its win rate with what actually happened. "
           "It also uses this to guess how trained the opponents are.</p>"]
    if data.get("skipped"):
        return "".join(out) + H.card("Simulator calibration was skipped for this report.")
    cal = data.get("cal")
    if not cal or not cal["sweep"]:
        return "".join(out) + H.card("Not enough fights yet to calibrate (needs a warrior with 15+ standard normal-arena fights).")
    best = cal["best"]
    sw = [[f'{r["factor"]:.1f}', f'{r["sim_rate"]:.1%}', f'{r["real_rate"]:.1%}', f'{r["bias"]:+.1%}',
           H.pill("chosen", "good") if r["factor"] == best else ""] for r in cal["sweep"]]
    out.append("<p class='dim'>Every real standard normal-arena fight is replayed (6 sim fights each) using the warrior's build at that turn "
               "against an estimated copy of the opponent. The unknown is how trained opponents are, so it is swept as "
               "<i>opponent skill trains = factor x their fights</i>; the factor whose overall win rate is closest to reality is used for the labs.</p>")
    out.append(H.table(["Opponent training factor", "Simulated win %", "Real win %", "Bias", ""], sw, sortable=False, raw_cols=(4,)))
    rows = [[r["name"], r["team_id"], r["real_n"], f'{r["real_rate"]:.0%}', f'{r["sim_rate"]:.0%}', f'{r["diff"]:+.0%}'] for r in cal["rows"]]
    out.append("<h3>Per warrior at the chosen factor</h3>" + H.table(
        ["Warrior", "Team", "Real fights", "Real win %", "Simulated win %", "Difference"], rows, numeric=(1, 2)))
    import statistics
    if len(cal["rows"]) >= 3:
        d = [abs(r["diff"]) for r in cal["rows"]]
        out.append(f"<p class='dim'>Typical per-warrior error: about {statistics.mean(d):.0%}. The overall rate is calibrated, "
                   "single-warrior predictions are rougher because each opponent's real strategy is unknown. "
                   "Use the labs to compare options (differences between choices), not to predict one exact number.</p>")
    return "".join(out)


def load_saved_factor():
    import json
    try:
        with open(os.path.join(HERE, "cache", "sim_factor.json")) as f:
            set_train_factor(json.load(f)["factor"])
    except (OSError, ValueError, KeyError):
        pass


def field_from_ds(ds, rules, template, k=25, arena="normal", allowed=None):
    """League field: the k opponents you have faced most (standard fights), rebuilt from their latest log header."""
    idx = {(r["arena"], r["turn"], r["team_id"]): r for r in ds.results}
    seen = {}
    for b in ds.bouts:
        if b["arena"] != arena or b.get("fight_type", "standard") != "standard":
            continue
        rec = idx.get((b["arena"], b["turn"], b["team_id"]))
        f = rec["fights"].get(str(b.get("fight_id"))) if rec else None
        if not f or not f["parsed"].get("ok"):
            continue
        fi = _pf(f["parsed"], b.get("opponent_name"))
        if not fi:
            continue
        if allowed is not None and (b.get("opponent_name") or "").lower() not in allowed:
            continue
        e = seen.setdefault(b["opponent_name"], {"n": 0})
        e["n"] += 1
        if b["turn"] >= e.get("turn", -1):
            e.update(turn=b["turn"], fi=fi, race=b.get("opponent_race"),
                     fights=(b.get("opponent_wins") or 0) + (b.get("opponent_losses") or 0))
    top = sorted(seen.items(), key=lambda kv: -kv[1]["n"])[:k]
    set_context(rules, template)
    out = []
    for name, e in top:
        try:
            out.append((name, opponent_from_log(rules, template, e["fi"], e["race"], e["fights"], name=name + " (est)")))
        except Exception:
            pass
    return out
