"""Opponent & league intel (tool 4). Sources: bouts + fight logs, scout reports, newsletters, my team files."""
import re
from collections import Counter, defaultdict

from bsdata.fightlog import parsed_fighter, parsed_switches
from report import html as H
from tools.promotion import pick_live_records

TIER_NAMES = ["CHAMPION", "ELITES", "EXPERTS", "VETERANS", "ADEPTS", "INITIATES", "ROOKIES", "RECRUITS"]
_LADDER_ROW = re.compile(r"^(.+?)\s{2,}(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(.+?) \((\d+)\)\s*$")
_STAND = re.compile(r"(\d+)\s+(.+?) \((.+?)\) \((\d+)\)\s+(\d+)\s+(\d+)\s+(\d+)\s+([\d.]+)%")
_SAW = re.compile(r"(?:What I saw|Style observed):\s*([A-Za-z &]+)")
_ACT = re.compile(r"(?:How busy they were|Activity level):\s*(.+)")
_AIM = re.compile(r"(?:Where they're aiming|Target preference):\s*(.+)")
_NOTE = re.compile(r"(?:Take note|Assessment):\s*(.+)")


_LADDER_ROW_NOID = re.compile(r"^(.+?)\s{2,}(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(.+?)\s*$")


def _tier_names(arena):
    from bsdata.rules import Rules
    return Rules.ARENA_TIER_NAMES.get(arena, Rules.ARENA_TIER_NAMES["normal"])


def parse_newsletter(text, arena="normal"):
    """-> {'ladder': [dict], 'career': [dict], 'last5': [dict], 'date', 'turn'}.
    The Spire newsletters use their own tier names and print the team name without its id."""
    TIER_NAMES = _tier_names(arena)
    out = {"ladder": [], "career": [], "last5": []}
    m = re.search(r"Date:\s*(\S+)", text)
    out["date"] = m.group(1) if m else ""
    tier = None
    for ln in text.split("\n"):
        s = ln.rstrip()
        if s.strip() in TIER_NAMES:
            tier = s.strip()
            continue
        if tier:
            m = _LADDER_ROW.match(s)
            if m and not s.startswith("NAME"):
                out["ladder"].append({"tier": tier, "name": re.sub(r"^- ", "", m.group(1).strip()), "w": int(m.group(2)), "l": int(m.group(3)),
                                      "k": int(m.group(4)), "rec": int(m.group(5)), "team": m.group(6).strip(),
                                      "team_id": int(m.group(7))})
                continue
            m = _LADDER_ROW_NOID.match(s)
            if m and not s.startswith("NAME") and not s.startswith("==="):
                out["ladder"].append({"tier": tier, "name": re.sub(r"^- ", "", m.group(1).strip()), "w": int(m.group(2)),
                                      "l": int(m.group(3)), "k": int(m.group(4)), "rec": int(m.group(5)),
                                      "team": m.group(6).strip(), "team_id": None})
                continue
            if s.startswith("NAME") or s.startswith("===") or not s.strip():
                continue
            if not _LADDER_ROW.match(s) and s.strip() and not s.startswith(" "):
                tier = None if s.strip() not in TIER_NAMES else tier
        found = _STAND.findall(s)
        if len(found) >= 1 and "(" in s:
            for k, f in enumerate(found[:2]):
                rec = {"pos": int(f[0]), "team": f[1].strip(), "manager": f[2], "team_id": int(f[3]), "w": int(f[4]),
                       "l": int(f[5]), "k": int(f[6]), "pct": float(f[7])}
                (out["career"] if k == 0 else out["last5"]).append(rec)
    return out


def latest_ladder(ds, arena="normal"):
    ks = sorted(k for k in ds.newsletters if k[0] == arena)
    if not ks:
        return None, None
    return ks[-1][1], parse_newsletter(ds.newsletters[ks[-1]], arena)


def opponents(ds, rules):
    idx = {(r["arena"], r["turn"], r["team_id"]): r for r in ds.results}
    opp = {}
    for b in ds.bouts:
        key = (b.get("opponent_name"), b["arena"])
        o = opp.setdefault(key, {"name": b.get("opponent_name"), "arena": b["arena"], "race": b.get("opponent_race"),
                                 "team": b.get("opponent_team"), "team_id": b.get("opponent_team_id"),
                                 "manager": b.get("opponent_manager"), "w": 0, "l": 0, "kills_by_them": 0, "kills_of_them": 0,
                                 "last_turn": 0, "record": None, "weapons": Counter(), "armors": Counter(), "minutes": [],
                                 "switches": [], "types": Counter(), "enc": [], "hit_by_them": Counter(), "hit_by_me": Counter(),
                                 "body": {}})
        res = str(b.get("result", "")).upper()
        if res.startswith("W"):
            o["w"] += 1
        elif res.startswith("L"):
            o["l"] += 1
        o["kills_by_them"] += bool(b.get("warrior_slain"))
        o["kills_of_them"] += bool(b.get("opponent_slain"))
        o["minutes"].append(b.get("minutes", 0))
        o["types"][b.get("fight_type", "standard")] += 1
        if b["turn"] >= o["last_turn"]:
            o["last_turn"] = b["turn"]
            if b.get("opponent_wins") is not None:
                o["record"] = (b.get("opponent_wins"), b.get("opponent_losses"), b.get("opponent_kills"))
        rec = idx.get((b["arena"], b["turn"], b["team_id"]))
        f = rec["fights"].get(str(b.get("fight_id"))) if rec else None
        e = {"turn": b["turn"], "mine": b.get("warrior_name"), "result": res[:1] or "?", "minutes": b.get("minutes", 0),
             "type": b.get("fight_type", "standard"), "slain": bool(b.get("warrior_slain")), "killed": bool(b.get("opponent_slain")),
             "their_rec": (f'{b.get("opponent_wins")}-{b.get("opponent_losses")}-{b.get("opponent_kills")}'
                           if b.get("opponent_wins") is not None else ""),
             "weapon": "", "offhand": "", "armor": "", "helm": "", "my_weapon": "", "switches": None}
        o["enc"].append(e)
        if f and f["parsed"].get("ok"):
            from tools.fights import region_of
            pf = f["parsed"]
            me_fi = parsed_fighter(pf, b.get("warrior_name"))
            e["my_weapon"] = (me_fi.get("weapon") or "").title()
            fo = parsed_fighter(pf, b.get("opponent_name"))
            e["weapon"] = (fo.get("weapon") or "").title()
            e["offhand"] = (fo.get("offhand") or "").title()
            e["armor"] = (fo.get("armor") or "").title()
            e["helm"] = (fo.get("helm") or "").title()
            e["switches"] = len(parsed_switches(pf, b.get("opponent_name")))
            for k in ("height_in", "weight_lbs", "popularity", "gender", "manager", "team"):
                if fo.get(k) not in (None, ""):
                    o["body"][k] = fo[k]
            low_opp = (b.get("opponent_name") or "").strip().lower()
            for h in pf.get("hits", []):
                reg = region_of(h.get("location", ""))
                if not reg:
                    continue
                if h.get("attacker", "").lower() == low_opp:
                    o["hit_by_them"][reg] += 1
                else:
                    o["hit_by_me"][reg] += 1
        if f and f["parsed"].get("ok"):
            fi = parsed_fighter(f["parsed"], b.get("opponent_name"))
            if fi.get("weapon"):
                o["weapons"][fi["weapon"].title()] += 1
            if fi.get("armor"):
                o["armors"][fi["armor"].title()] += 1
            if not o["race"] and fi.get("race"):
                o["race"] = fi["race"]
            o["switches"].append(len(parsed_switches(f["parsed"], b.get("opponent_name"))))
    return opp


def scouted(ds):
    out = []
    for s in ds.scouts:
        txt = s.get("scout_report", "") or ""
        m = _SAW.search(txt)
        ma, mg, mn = _ACT.search(txt), _AIM.search(txt), _NOTE.search(txt)
        out.append({"activity": ma.group(1).strip() if ma else "", "aim": mg.group(1).strip() if mg else "",
                    "note": mn.group(1).strip() if mn else "","name": s.get("warrior_name"), "team": s.get("team_name"), "arena": s.get("arena"),
                    "style": (m.group(1).strip() if m else None), "w": s.get("wins"), "l": s.get("losses"), "k": s.get("kills"),
                    "fights": s.get("total_fights"), "hp": s.get("max_hp"), "armor": s.get("armor"), "helm": s.get("helm"),
                    "weapons": " / ".join(x for x in (s.get("primary_weapon"), s.get("secondary_weapon")) if x),
                    "scout": s.get("scout_name"), "turn": s.get("turn"),
                    "report": s.get("scout_report", "")})
    out.sort(key=lambda x: (-(x["turn"] or 0), x["name"] or ""))      # newest report first
    return out


def counters_for(rules, opp_style):
    """Best attacking styles vs an opponent style (positive = attacker advantage)."""
    mat = rules.d["style_counter_matrix"]
    rows = [(atk, mat.get(atk, {}).get(opp_style, 0)) for atk in rules.d["styles"]]
    rows.sort(key=lambda x: -x[1])
    return rows


def analyze(ds, rules, opts=None):
    turn, nl = latest_ladder(ds)
    mine = set(ds.team_ids)
    live = [(tid, arena, sec, w) for tid, arena, sec, w in pick_live_records(ds)
            if not w.get("is_dead") and not w.get("is_retired") and sec != "archived_warriors" and arena == "normal"]
    ladder = (nl or {}).get("ladder", [])
    by_name = {e["name"]: e for e in ladder}
    # challenge targets for each of my active normal-arena warriors: own tier or one above
    order = TIER_NAMES
    targets = {}
    for tid, arena, sec, w in live:
        me = by_name.get(w.get("name"))
        if not me:
            continue
        ti = order.index(me["tier"])
        allowed = {me["tier"], order[ti - 1] if ti > 0 else me["tier"]}
        fights = me["w"] + me["l"]
        cand = [e for e in ladder if e["tier"] in allowed and e["team_id"] not in mine]
        for e in cand:
            e["_fights"] = e["w"] + e["l"]
        bracket = [e for e in cand if fights and 0.9 * fights <= e["_fights"] <= 1.3 * fights]
        targets[(tid, w["name"])] = {"me": me, "pre": w.get("presence", 10), "allowed": sorted(allowed, key=order.index),
                                     "cands": cand, "bracket": bracket}
    fallen = []
    for arena, teams in ds.teams.items():
        for tid, t in teams.items():
            for f in t.get("fallen_warriors") or []:
                kn = f.get("killed_by")
                fallen.append({"arena": arena, "team_id": tid, "name": f.get("warrior_name"), "killed_by": kn,
                               "killer_fights": f.get("killer_fights"), "ladder": by_name.get(kn)})
    blood = []
    for arena, teams in ds.teams.items():
        for tid, t in teams.items():
            for b in t.get("blood_challenges") or []:
                blood.append(dict(b, _team=tid, _arena=arena))
    return {"turn": turn, "newsletter": nl, "opps": opponents(ds, rules), "scouts": scouted(ds), "targets": targets,
            "fallen": fallen, "blood": blood, "live": live}


# ----------------------------------------------------------------------------------------- render
def _heat(v):
    if v == 0:
        return "<td class='n dim'>0</td>"
    a = min(0.85, abs(v) / 12.0)
    col = f"rgba(76,175,80,{a:.2f})" if v > 0 else f"rgba(192,57,43,{a:.2f})"
    return f"<td class='n' style='background:{col}'>{v:+d}</td>"


def render(data, ds, rules=None):
    from bsdata.rules import Rules
    from tools import intel_view
    return intel_view.render(data, ds, rules or Rules(), counters_for)
