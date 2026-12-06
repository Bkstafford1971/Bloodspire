"""Promotion & career tracker (tool 1).  Rules: RULES_KNOWLEDGE.md section 6."""
import math

from report import html as H

ARENA_LABEL = {"normal": "Normal Arena", "elite": "Elite Spire", "veteran": "Soul Spire"}


def _trains(w):
    return sum((w.get("skills") or {}).values()) + sum((w.get("attribute_gains") or {}).values())


def _soul_fights(w):
    return sum(1 for f in (w.get("fight_history") or []) if isinstance(f, dict) and f.get("arena") == "veteran")


def _form(w, n):
    out = []
    for f in (w.get("fight_history") or [])[-n:]:
        r = str(f.get("result", "")).upper()
        out.append("W" if r.startswith("W") else "L" if r.startswith("L") else "?")
    return "".join(out)


def pick_live_records(ds):
    """One record per (team, warrior): the copy in the file of the arena the warrior currently belongs to."""
    groups = {}
    for arena, tid, section, w in ds.all_warriors():
        key = (tid, w.get("warrior_id") if w.get("warrior_id") is not None else w.get("name"))
        groups.setdefault(key, []).append((arena, section, w))
    live = []
    for key, cands in groups.items():
        best = None
        for arena, section, w in cands:
            if (w.get("current_arena") or "normal") == arena:
                if best is None or (w.get("wins", 0) + w.get("losses", 0)) >= (best[2].get("wins", 0) + best[2].get("losses", 0)):
                    best = (arena, section, w)
        if best is None:
            best = max(cands, key=lambda c: c[2].get("wins", 0) + c[2].get("losses", 0))
        live.append((key[0], best[0], best[1], best[2]))
    return live


def is_shown(arena, section, w):
    """Warriors worth showing: alive and not retired/archived, in the Regular arena, Elite Spire or Soul Spire."""
    # Elite/Soul Spire warriors are stored under the "archived_warriors" section of their arena's file, so that section only
    # means "gone" for the Regular arena.
    return (arena in ("normal", "elite", "veteran") and not w.get("is_dead") and not w.get("is_retired")
            and not (section == "archived_warriors" and arena == "normal"))


def active_keys(ds):
    """{(team_id, warrior name)} of the warriors that pass is_shown()."""
    return {(tid, w.get("name")) for tid, arena, sec, w in pick_live_records(ds) if is_shown(arena, sec, w)}


def analyze(ds, rules, opts=None):
    p = dict(rules.promo)
    p.update(opts or {})
    MF, MWR, MT, MSOUL, RET = (p["min_fights"], p["min_win_rate"], p["min_trains"],
                               p["min_soul_fights_for_elite"], p["retire_min_fights"])
    rows = []
    for tid, arena, section, w in pick_live_records(ds):
        if not is_shown(arena, section, w):
            continue
        wins, losses = w.get("wins", 0), w.get("losses", 0)
        fights = wins + losses
        wr = wins / fights if fights else 0.0
        trains = _trains(w)
        soul = _soul_fights(w) if arena == "veteran" else 0
        tier, nxt = rules.tier_of(w.get("recognition", 0), arena)
        dead, retired = bool(w.get("is_dead")), bool(w.get("is_retired"))
        status = ("Dead" if dead else "Retired" if retired else
                  "Elite Spire" if arena == "elite" else
                  "Soul Spire" if arena == "veteran" else
                  "Archived" if section == "archived_warriors" else "Active")
        race = w.get("race")
        is_monster = race == "Monster"
        r = {"team_id": tid, "name": w.get("name"), "arena": arena, "arena_label": ARENA_LABEL.get(arena, arena),
             "section": section, "status": status, "race": race, "wins": wins, "losses": losses,
             "kills": w.get("kills", 0), "fights": fights, "wr": wr, "trains": trains, "soul_fights": soul,
             "recognition": w.get("recognition", 0), "tier": tier, "next_tier": nxt,
             "form5": _form(w, 5), "form10": _form(w, 10), "streak": w.get("streak"),
             "pending": w.get("pending_promotion"), "eligible_track": False, "blockers": [], "ready": False,
             "can_retire": fights >= RET and not w.get("is_promoted") and not w.get("pending_promotion"),
             "fh_len": len(w.get("fight_history") or [])}
        if dead or retired or is_monster or arena == "elite" or section == "archived_warriors" and arena == "normal":
            rows.append(r)
            continue
        r["eligible_track"] = arena in ("normal", "veteran")
        b = r["blockers"]
        need_f = max(0, MF - fights)
        need_t = max(0, MT - trains)
        need_soul = max(0, MSOUL - soul) if arena == "veteran" else 0
        k_wr = 0
        if fights and wr < MWR:
            k_wr = math.ceil((MWR * fights - wins) / (1 - MWR))
        elif not fights:
            k_wr = 0
        if need_f:
            b.append(f"{need_f} more fight{'s' if need_f != 1 else ''} (have {fights}/{MF})")
        if wr < MWR and fights >= 1:
            b.append(f"win rate {wr:.1%} < {MWR:.0%} (needs {k_wr} straight win{'s' if k_wr != 1 else ''})")
        if need_t:
            b.append(f"{need_t} more trains (have {trains}/{MT})")
        if need_soul:
            b.append(f"{need_soul} more Soul Spire fights (have {soul}/{MSOUL})")
        r["ready"] = not b
        # earliest turns if every fight is won (1 fight per turn) and trains are met
        K = max(need_f, k_wr, need_soul)
        r["earliest_fights"] = K
        if K:
            # losses affordable over those K fights while still ending >= MWR
            lose = 0
            for l in range(K, -1, -1):
                if (wins + K - l) / (fights + K) >= MWR:
                    lose = l
                    break
            r["losses_affordable_in_window"] = lose
        elif fights:
            r["cushion_losses"] = max(0, math.floor(wins / MWR - fights + 1e-9))
        rows.append(r)
    rows.sort(key=lambda r: ({"Active": 0, "Soul Spire": 1, "Elite Spire": 2}.get(r["status"], 3), r["team_id"], r["name"]))
    return {"rows": rows, "params": p}


def _meter(label, have, need, fmt, note="", ok=None):
    pct = 100 if not need else max(0, min(100, 100.0 * have / need))
    done = (have >= need) if ok is None else ok
    mark = "&#10004; " if done else ""
    return (f'<div class="meter {"ok" if done else ""}"><div class="lbl">{H.esc(label)}</div>'
            f'<div class="val">{mark}{fmt}</div><div class="trk"><div class="fill" style="width:{pct:.0f}%"></div></div>'
            f'<div class="note dim">{note}</div></div>')


def _chips(form):
    return "".join(f'<span class="formchip {c if c in "WL" else "U"}">{c if c in "WL" else "-"}</span>' for c in form) or "<span class='dim'>no fights yet</span>"


def _card(r, p):
    MF, MWR, MT, MSOUL = p["min_fights"], p["min_win_rate"], p["min_trains"], p["min_soul_fights_for_elite"]
    soul = r["arena"] == "veteran"
    need_f, need_t = max(0, MF - r["fights"]), max(0, MT - r["trains"])
    need_s = max(0, MSOUL - r["soul_fights"]) if soul else 0
    k_wr = 0
    if r["fights"] and r["wr"] < MWR:
        k_wr = math.ceil((MWR * r["fights"] - r["wins"]) / (1 - MWR))
    done = sum([need_f == 0, r["wr"] >= MWR and r["fights"] > 0, need_t == 0] + ([need_s == 0] if soul else []))
    total = 4 if soul else 3
    if r["pending"]:
        head, cls = f"Promotion is pending ({H.esc(r['pending'])}). It happens when the next turn runs.", "ready"
    elif r["ready"]:
        head, cls = "<b class='good'>Ready for the Elite Spire.</b> Every requirement is met; promotion is processed when the turn runs.", "ready"
    else:
        head = f"{done} of {total} requirements met."
        cls = "close" if done >= total - 1 else ""
    m = [_meter("Fights fought", r["fights"], MF, f'{r["fights"]} / {MF}',
                "done" if not need_f else f"{need_f} more to go")]
    wr_note = (f"above the {MWR:.0%} line" if r["wr"] >= MWR else f"below the line; {k_wr} win{'s' if k_wr != 1 else ''} in a row fixes it")
    m.append(_meter("Win rate", r["wr"], MWR, f'{r["wr"]:.1%} (need {MWR:.0%})', wr_note, ok=r["wr"] >= MWR and r["fights"] > 0))
    m.append(_meter("Trains (skill levels + attribute gains)", r["trains"], MT, f'{r["trains"]} / {MT}',
                    "done" if not need_t else f"{need_t} more to go"))
    if soul:
        m.append(_meter("Soul Spire fights", r["soul_fights"], MSOUL, f'{r["soul_fights"]} / {MSOUL}',
                        "done" if not need_s else f"{need_s} more fight{'s' if need_s != 1 else ''} in the Soul Spire"))
    steps = []
    if not r["ready"] and not r["pending"]:
        K = r.get("earliest_fights", 0)
        if K:
            steps.append(f"Fight {K} more time{'s' if K != 1 else ''}"
                         + (f" (you can lose at most {r['losses_affordable_in_window']} of them)" if r.get("losses_affordable_in_window") is not None else ""))
        if need_t:
            steps.append(f"gain {need_t} more train{'s' if need_t != 1 else ''} (see Training Planner)")
        nxt = "<b>Next:</b> " + "; ".join(steps) + "." if steps else ""
    elif r["ready"] and not r["pending"] and r.get("cushion_losses") is not None:
        nxt = f"<b>Keep it safe:</b> you can absorb {r['cushion_losses']} loss{'es' if r['cushion_losses'] != 1 else ''} in a row before the win rate drops under {MWR:.0%}."
    else:
        nxt = ""
    tier = f'{r["tier"].title()} ({r["recognition"]} REC)' + (f", {H.esc(r['next_tier'][0].title())} in {r['next_tier'][1]} more REC" if r.get("next_tier") else "")
    return (f'<div class="wcard {cls}" data-arena="{r["arena"]}"><h3>{H.esc(r["name"])} <span class="dim" style="font-weight:400">- team {r["team_id"]}, '
            f'{H.esc(r["race"] or "")}, {r["arena_label"]}</span></h3>'
            f'<div class="dim">Record {r["wins"]}-{r["losses"]}-{r["kills"]} (W-L-K) &middot; {H.esc(tier)} &middot; last 10: {_chips(r["form10"])}</div>'
            f'<div class="headline">{head}</div><div class="meters">{"".join(m)}</div>'
            + (f'<div class="next">{nxt}</div>' if nxt else "") + "</div>")


def _elite_card(r, p):
    """Elite Spire warriors have no promotion to chase: show their record, tier and how close they are to retirement."""
    RET = p["retire_min_fights"]
    left = max(0, RET - r["fights"])
    tier = f'{r["tier"].title()} ({r["recognition"]} REC)' + (f", {H.esc(r['next_tier'][0].title())} in {r['next_tier'][1]} more REC" if r.get("next_tier") else "")
    m = [_meter("Win rate", r["wr"], 1.0, f'{r["wr"]:.1%}', "", ok=r["wr"] >= 0.5 and r["fights"] > 0),
         _meter("Fights toward retirement", r["fights"], RET, f'{r["fights"]} / {RET}',
                "can retire now" if not left else f"{left} more to go", ok=not left)]
    head = "<b>Can retire now.</b> Keep fighting for recognition or retire." if not left else f"{r['fights']} fights fought."
    return (f'<div class="wcard" data-arena="elite"><h3>{H.esc(r["name"])} <span class="dim" style="font-weight:400">- team {r["team_id"]}, '
            f'{H.esc(r["race"] or "")}, {r["arena_label"]}</span></h3>'
            f'<div class="dim">Record {r["wins"]}-{r["losses"]}-{r["kills"]} (W-L-K) &middot; {H.esc(tier)} &middot; last 10: {_chips(r["form10"])}</div>'
            f'<div class="headline">{head}</div><div class="meters">{"".join(m)}</div></div>')


def render(data, ds):
    p, rows = data["params"], data["rows"]
    track = [r for r in rows if r["eligible_track"]]
    out = ['<h2>Promotion & Career</h2>',
           H.card(f"<b>How promotion works.</b> A warrior can move up to the Elite Spire once all of these are true: "
                  f"<b>{p['min_fights']}+ fights</b>, a <b>{p['min_win_rate']:.0%}+ win rate</b>, and <b>{p['min_trains']}+ trains</b> "
                  f"(every skill level and attribute point you have trained counts as one). Warriors in the Soul Spire also need "
                  f"<b>{p['min_soul_fights_for_elite']}+ fights fought in the Soul Spire</b>. "
                  f"<span class='dim'>These are the usual game values; the host can change them.</span>")]
    out.append('<div class="fbar sub" id="promo-filter"><button data-f="all">All warriors</button>'
               '<button data-f="normal">Regular arena</button><button data-f="veteran">Soul Spire</button><button data-f="elite">Elite Spire</button></div>')
    groups = [("Ready or pending", [r for r in track if r["ready"] or r["pending"]]),
              ("Close (one requirement left)", [r for r in track if not r["ready"] and not r["pending"] and
                                                 sum([r["fights"] >= p["min_fights"], r["wr"] >= p["min_win_rate"] and r["fights"] > 0,
                                                      r["trains"] >= p["min_trains"]] + ([r["soul_fights"] >= p["min_soul_fights_for_elite"]] if r["arena"] == "veteran" else []))
                                                 >= (3 if r["arena"] == "veteran" else 2)]),
              ]
    seen = {id(r) for _, g in groups for r in g}
    groups.append(("Still building", [r for r in track if id(r) not in seen]))
    elite = [r for r in rows if r["arena"] == "elite" and r["status"] == "Elite Spire"]
    groups.append(("Elite Spire", elite))
    for title, g in groups:
        if not g:
            continue
        out.append(f'<div class="pgroup"><h2>{title} (<span class="cnt">{len(g)}</span>)</h2>')
        out.extend((_elite_card(r, p) if r["arena"] == "elite" else _card(r, p)) for r in sorted(g, key=lambda r: -r["fights"]))
        out.append("</div>")
    out.append("""<script>(function(){const bar=document.getElementById('promo-filter');
 const apply=f=>{bar.querySelectorAll('button').forEach(b=>b.classList.toggle('on',b.dataset.f===f));
  document.querySelectorAll('.pgroup').forEach(g=>{let n=0;g.querySelectorAll('.wcard').forEach(c=>{const show=f==='all'||c.dataset.arena===f;c.style.display=show?'':'none';if(show)n++});
   g.querySelector('.cnt').textContent=n;g.style.display=n?'':'none'});try{localStorage.setItem('promoF',f)}catch(e){}};
 bar.querySelectorAll('button').forEach(b=>b.onclick=()=>apply(b.dataset.f));
 let f='all';try{f=localStorage.getItem('promoF')||'all'}catch(e){}apply(f)})();</script>""")
    others = [r for r in rows if not r["eligible_track"] and not (r["arena"] == "elite" and r["status"] == "Elite Spire")]
    if others:
        hdr2 = ["Warrior", "Team", "Where", "Status", "Record", "Win %", "Trains", "Can retire?", "Tier / REC"]
        tr2 = [[r["name"], r["team_id"], r["arena_label"], r["status"], f'{r["wins"]}-{r["losses"]}-{r["kills"]}',
                (f'{r["wr"]:.1%}', f'{r["wr"]:.4f}'), r["trains"], "yes" if r["can_retire"] else "no",
                f'{r["tier"].title()} ({r["recognition"]})'] for r in others]
        out.append("<details><summary>Everyone else: dead, retired and archived warriors (%d)</summary>" % len(others)
                   + H.table(hdr2, tr2, numeric=(1, 6)) + "</details>")
    if any(r["arena"] == "veteran" and r["fh_len"] >= 38 for r in rows):
        out.append("<p class='dim'>Soul Spire fight counts come from each warrior's saved fight history (about the last 38 fights), "
                   "so very long careers may undercount.</p>")
    return "".join(out)
