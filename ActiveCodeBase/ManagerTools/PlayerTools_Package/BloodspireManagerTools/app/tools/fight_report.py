"""Detailed, explained analysis report for the Fights & Strategy data.

Built on demand (by the local server) for either the whole stable or one warrior. Everything is derived from the same
records the Fights & Strategy tab uses; nothing here invents data. Advice is worded as "what the data suggests" and always
carries the sample size, because most fight statistics are noisy.
"""
import os
import time
from collections import Counter
from urllib.parse import quote

from report import html as H
from tools import fights as F

SMALL_N = F.SMALL_N
EXTRA_CSS = """
.rep{max-width:1100px}.rep h2{border-bottom:1px solid var(--line);padding-bottom:4px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin:10px 0}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:10px 12px}
.kpi b{display:block;font-size:22px;color:var(--gold)}.kpi span{font-size:12px;color:var(--dim)}
.act{border-left:4px solid var(--gold);background:var(--panel);border-radius:6px;padding:9px 12px;margin:8px 0}
.act.fix{border-left-color:var(--red)}.act.keep{border-left-color:var(--green)}.act.test{border-left-color:var(--amber)}
.act .tag{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:var(--dim)}
.read{background:var(--bg);border:1px dashed var(--line);border-radius:6px;padding:8px 12px;margin:6px 0 12px;font-size:13px}
.toolbar{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}
.toolbar a,.toolbar button{background:var(--panel);color:var(--gold);border:1px solid var(--line);border-radius:6px;padding:6px 12px;font:inherit;cursor:pointer;text-decoration:none}
@media print{header,nav,.toolbar,#refresh-btn{display:none!important}body{background:#fff;color:#000}.card,.act,.kpi{break-inside:avoid}}
"""


def _chrono(recs):
    """Oldest to newest across ALL arenas. Turn numbers restart in each arena (Elite and Soul Spire begin again at 1), so turns
    cannot be compared across arenas. The career fight count saved with each fight (wins + losses so far) does grow across
    arenas and is used first; arena order (Regular, Elite, Soul Spire) then turn is the fallback."""
    rank = {"normal": 0, "elite": 1, "veteran": 2}

    def k(r):
        try:
            fid = int(r.get("fight_id") or 0)
        except (TypeError, ValueError):
            fid = 0
        return (rank.get(r["arena"], 3), r["turn"], fid)
    if recs and all(r.get("career_n") is not None for r in recs):
        by_career = sorted(recs, key=lambda r: (r["career_n"],) + k(r))
        # trust the career count only if it never contradicts the order inside one arena
        ok = all(sorted((x for x in by_career if x["arena"] == a_), key=k) == [x for x in by_career if x["arena"] == a_]
                 for a_ in {r["arena"] for r in recs})
        seq = [by_career[0]["arena"]] if by_career else []
        for x in by_career:
            if x["arena"] != seq[-1]:
                seq.append(x["arena"])
        # each arena must form one block, and Regular fights always come first (a warrior starts in the Regular arena)
        ok = ok and len(seq) == len(set(seq)) and ("normal" not in seq or seq[0] == "normal")
        if ok:
            return by_career
    return sorted(recs, key=k)


def key_str(tid, name):
    return f"{tid}:{name}"


def report_url(warrior=None):
    return "/fightreport" + (f"?w={quote(warrior)}" if warrior else "")


def _pct(x):
    return f"{x:.0%}"


def _rate(rs):
    d = F._decided(rs)
    return (sum(1 for r in d if r["won"]) / len(d)) if d else None, len(d)


def _good(rows, base):
    """Groups with enough fights that beat the overall rate by 10+ points / trail it by 10+ points."""
    ok = [r for r in rows if r["n"] >= SMALL_N]
    return (sorted([r for r in ok if r["rate"] >= base + 0.10], key=lambda r: -r["rate"]),
            sorted([r for r in ok if r["rate"] <= base - 0.10], key=lambda r: r["rate"]))


def _desc(r, name=True):
    return (f'{H.esc(r["key"])} ' if name else "") + f'({r["w"]}-{r["n"] - r["w"]}, {_pct(r["rate"])}, range {_pct(r["lo"])}-{_pct(r["hi"])})'


def _luck(r, base):
    """True if the 95% range still contains the overall rate, i.e. the gap could be luck."""
    return r["lo"] <= base <= r["hi"]


def _act(kind, title, body):
    tag = {"fix": "Fix", "keep": "Keep", "test": "Test"}.get(kind, "Note")
    return f'<div class="act {kind}"><span class="tag">{tag}</span> <b>{title}</b><div>{body}</div></div>'


def _read(text):
    return f'<div class="read"><b>How to use this:</b> {text}</div>'


def _group_section(title, what, use, rows, label, base, recs, key, scope_note=""):
    left = sum(1 for r in F._decided(recs) if r.get(key) is None)
    note = (f"<p class='dim'>{left} fight(s) are left out because no fight log was saved for them.</p>" if left else "")
    if not rows:
        return f"<h3>{title}</h3><p class='dim'>{what}</p><p class='dim'>Not enough data yet.</p>"
    good, bad = _good(rows, base)
    lines = []
    for r in good[:3]:
        lines.append(f"<li class='good'>Above your average: {_desc(r)}" + (" - the range still touches your average, so this may be luck." if _luck(r, base) else "") + "</li>")
    for r in bad[:3]:
        lines.append(f"<li class='bad'>Below your average: {_desc(r)}" + (" - the range still touches your average, so this may be luck." if _luck(r, base) else "") + "</li>")
    small = [r for r in rows if r["n"] < SMALL_N]
    if small:
        lines.append(f"<li class='dim'>{len(small)} group(s) have fewer than {SMALL_N} fights and are ignored in the comments above.</li>")
    verdict = f"<ul>{''.join(lines)}</ul>" if lines else "<p class='dim'>Nothing stands out: every group with enough fights is within 10 points of your average.</p>"
    return f"<h3>{title}</h3><p class='dim'>{what}</p>{verdict}{_read(use)}{F._tbl(rows, label)}{note}"


def _form_chips(d, n=15):
    chips = "".join(f'<span class="formchip {"W" if r["won"] else "L"}" title="turn {r["turn"]} vs {H.esc(r["opp"])}">{"W" if r["won"] else "L"}</span>'
                    for r in d[-n:])
    return chips


def _trend(d):
    """(recent rate, earlier rate) over the last 10 decided fights vs the rest; None if too few."""
    if len(d) < 20:
        return None
    last, prev = d[-10:], d[:-10]
    return (sum(1 for r in last if r["won"]) / len(last), sum(1 for r in prev if r["won"]) / len(prev))


def _length_section(recs, base):
    d = F._decided(recs)
    if not d:
        return ""
    rows = F.breakdown(recs, lambda r: ("1-3 min" if r["minutes"] <= 3 else "4-6 min" if r["minutes"] <= 6
                                         else "7-10 min" if r["minutes"] <= 10 else "11+ min"))
    order = {"1-3 min": 0, "4-6 min": 1, "7-10 min": 2, "11+ min": 3}
    rows.sort(key=lambda r: order.get(r["key"], 9))
    losses = [r for r in d if r["lost"]]
    early = sum(1 for r in losses if r["minutes"] <= 3)
    msg = ""
    if len(losses) >= 5:
        share = early / len(losses)
        if share >= 0.6:
            msg = (f"<li><b>{_pct(share)}</b> of your losses ({early} of {len(losses)}) end within 3 minutes. You are being beaten quickly, which "
                   "usually means the opening exchange (initiative, damage taken per hit, or too little armor) is the problem rather than endurance.</li>")
        elif share <= 0.25:
            msg = (f"<li>Only <b>{_pct(share)}</b> of your losses end within 3 minutes. You mostly lose long fights, which points toward endurance, "
                   "activity level too high for your stamina, or being ground down rather than overwhelmed.</li>")
    slain = sum(1 for r in d if r["i_slain"])
    kills = sum(1 for r in d if r["opp_slain"])
    msg += f"<li>Kills: <b>{kills}</b>. Deaths: <b>{slain}</b> in {len(d)} decided fights.</li>"
    return ("<h3>Fight length</h3><p class='dim'>How long fights last and how they end.</p><ul>" + msg + "</ul>" +
            _read("Fast losses and slow losses need different fixes. Fast losses: look at armor, the starting style on row D and initiative. "
                  "Slow losses: look at the activity level and whether a late-fight trigger row should lower it.") + F._tbl(rows, "Length"))


def _hits_section(taken, dealt, name_scope, aims=None):
    tt, dd = sum(taken.values()), sum(dealt.values())
    if not tt and not dd:
        return ""
    lines = []
    names = {"head": "head", "torso": "torso", "arm": "arms", "leg": "legs", "armor/other": "armor/other"}
    if tt >= 20:
        top = max(taken, key=taken.get)
        lines.append(f"<li>{_pct(taken[top] / tt)} of the {tt} hits {name_scope} took landed on the <b>{names.get(top, top)}</b>. "
                     "Armor or a helm covering that area is where protection is worth the most.</li>")
        head = taken.get("head", 0) / tt
        if head >= 0.2:
            lines.append(f"<li>Head hits are {_pct(head)} of the hits taken. Head hits are the most dangerous; check the helm choice in the Simulator's Armor lab.</li>")
    if dd >= 20:
        top = max(dealt, key=dealt.get)
        lines.append(f"<li>{_pct(dealt[top] / dd)} of the {dd} hits landed went to the <b>{names.get(top, top)}</b>.</li>")
        if aims:
            lines.append(f"<li>Aiming point(s) set in the current strategy: {H.esc(', '.join(sorted(aims)))}. If most hits go somewhere else, "
                         "the aim is probably not doing what you expect; test other aim points in the Simulator's Aim lab.</li>")
    return ("<h3>Where hits land</h3><p class='dim'>Body areas hit, counted from the fight text (approximate).</p><ul>" + "".join(lines) + "</ul>" +
            _read("Compare what you take with what you land. If the opponent keeps hitting an area your armor does not cover, fix that before "
                  "anything else; it is the cheapest improvement.") + F._region_bars(taken, dealt))


def _strategy_section(w):
    out = ["<h2>Strategy review</h2>"]
    tips = []
    eras = [e for e in w["eras"] if len(F._decided(e["recs"])) >= 1]
    if len(eras) >= 2:
        scored = []
        for i, e in enumerate(eras, 1):
            rate, n = _rate(e["recs"])
            scored.append((i, e, rate, n))
        sized = [s for s in scored if s[3] >= SMALL_N]
        if len(sized) >= 2:
            best = max(sized, key=lambda s: s[2])
            cur = scored[-1]
            dflt = next((x for x in best[1]["strategy"] if x[0] == "D"), None)
            dtxt = f"{dflt[1]}, activity {dflt[2]}, aim {dflt[3]}" if dflt else "n/a"
            if best[0] != cur[0] and cur[3] >= SMALL_N and best[2] - cur[2] >= 0.10:
                tips.append(_act("test", f"Setup {best[0]} did better than your current setup {cur[0]}",
                                 f"Setup {best[0]} won {_pct(best[2])} over {best[3]} fights (default row: {H.esc(dtxt)}); the current setup has {_pct(cur[2])} over {cur[3]}. "
                                 "Other things may have changed too (opponents, training), so treat this as a reason to test, not proof."))
            elif best[0] == cur[0]:
                tips.append(_act("keep", "Your current setup is your best so far", f"Setup {cur[0]}: {_pct(cur[2])} over {cur[3]} fights."))
        small = [s for s in scored if s[3] < SMALL_N]
        if small:
            tips.append(_act("note", "Judge new setups slowly",
                             f"{len(small)} setup(s) have fewer than {SMALL_N} fights. Win % from that few fights swings wildly; wait for more fights before deciding a change worked."))
    rows = w["never"]
    dead = [r for r in rows if r["row"] != "D" and r["fired_fights"] == 0 and r["of"] >= 5]
    for r in dead:
        tips.append(_act("fix", f"Row {r['row']} never fired ({r['of']} fights)",
                         f"Trigger <b>{H.esc(r['trigger'])}</b> -> {H.esc(r['style'])} {r['level']}. In {r['of']} fights with this row in the table it never took over. "
                         "Either the trigger almost never happens, or something earlier already switched away. Pick a trigger that actually occurs "
                         "(for example hurt/tired conditions) or use the row for something else."))
    unused = [r for r in rows if r["row"] != "D" and r["of"] == 0]
    if unused:
        tips.append(_act("note", f"{len(unused)} row(s) not tested yet",
                         "These rows were added after the last logged fight, so there is no evidence about them yet."))
    if not tips:
        tips.append(_act("note", "No strategy red flags", "No unused rows and no clear better setup in the logged fights."))
    out.append("".join(tips))
    if w["eras"] and len(w["eras"]) > 1:
        out.append("<h3>Setup history</h3>" + _read("Each setup is a stretch of fights with an identical strategy table. Compare neighbours: "
                                                     "a rise after an edit supports that edit, but only when both setups have plenty of fights."))
        out.append(_era_table(w["eras"]))
    hist = _d_history(w["recs"])
    if hist:
        out.append("<h3>Default row history</h3>" + _read(
            "Every distinct version of row D this warrior has fought with, oldest first. A change to ANY part (style, level, aim point or defense point) "
            "counts as a new version, so the 'N of M' counts in the table below only cover fights since the most recent change. This table shows how "
            "long each version really ran.") + _d_history_table(hist))
    out.append("<h3>Current strategy rows</h3>" + _read("Row D always starts the fight. Rows 1-5 take over when their trigger happens. "
                                                          "'Fired' counts fights where the row actually came into play."))
    out.append(_rows_table(rows))
    if w.get("chal_rows"):
        out.append("<h3>Challenge strategy rows</h3>" + _rows_table(w["chal_rows"]))
    return "".join(out)


def _d_history(recs):
    """How long each exact default-row (D) configuration has been in use, oldest first."""
    arena_name = {"normal": "Regular", "elite": "Elite Spire", "veteran": "Soul Spire"}
    out, idx = [], {}
    for r in _chrono(recs):
        dr = next((x for x in r["strat_rows"] if x["row"] == "D"), None)
        if not dr or not (r["won"] or r["lost"]):
            continue
        k = (dr["style"], int(dr["level"]), dr["aim"], dr["defense"])
        e = idx.get(k)
        if e is None:
            e = idx[k] = {"style": k[0], "level": k[1], "aim": k[2], "defense": k[3], "fights": 0, "wins": 0, "arenas": set(),
                          "first_turn": r["turn"], "first_arena": arena_name.get(r["arena"], r["arena"])}
            out.append(e)
        e["fights"] += 1
        e["wins"] += 1 if r["won"] else 0
        e["arenas"].add(arena_name.get(r["arena"], r["arena"]))
        e["last_turn"], e["last_arena"] = r["turn"], arena_name.get(r["arena"], r["arena"])
    for e in out:
        e["arenas"] = sorted(e["arenas"])
    return out


def _d_history_table(hist):
    rows = [[i, f'{e["style"]} {e["level"]}', e["aim"], e["defense"], f'{e["first_arena"]} t{e["first_turn"]} to {e["last_arena"]} t{e["last_turn"]}',
             e["fights"], f'{e["wins"]}-{e["fights"] - e["wins"]}', f'{e["wins"] / e["fights"]:.0%}'] for i, e in enumerate(hist, 1)]
    return H.table(["#", "Default row", "Aim", "Defense", "Used from - to", "Fights", "W-L", "Win %"], rows, numeric=(0, 5), sortable=False, explain=False)


def _rows_table(rows):
    rr = []
    for r in rows:
        kind = H.pill("starting row", "good") if r["row"] == "D" else (
            H.pill("never fired", "amber") if r["of"] >= 5 and r["fired_fights"] == 0 else (H.pill("untested", "") if r["of"] == 0 else ""))
        rr.append([r["row"], r["trigger"], r["style"], r["level"], r["aim"], f'{r["fired_fights"]} of {r["of"]}', kind])
    return H.table(["Row", "Trigger", "Style", "Level", "Aim", "Fights it fired in", ""], rr, numeric=(3,), raw_cols=(6,), sortable=False,
                   tips={"Aim": "Aiming point used while this row is active."})


def _era_table(eras):
    rows, prev = [], None
    for i, e in enumerate(eras, 1):
        d = F._decided(e["recs"])
        wn = sum(1 for r in d if r["won"])
        rate = wn / len(d) if d else None
        dflt = next((x for x in e["strategy"] if x[0] == "D"), None)
        dtxt = f"{dflt[1]} {dflt[2]}, aim {dflt[3]}" if dflt else "-"
        chg = f"{(rate - prev) * 100:+.0f} pts" if prev is not None and rate is not None else "-"
        rows.append([i, f'{e["recs"][0]["turn"]}-{e["recs"][-1]["turn"]}', dtxt, len(d), f"{wn}-{len(d) - wn}",
                     f"{rate:.0%}" if rate is not None else "-", chg])
        if rate is not None:
            prev = rate
    return H.table(["Setup", "Turns", "Default row", "Fights", "W-L", "Win %", "Change in win %"], rows, numeric=(0, 3), sortable=False,
                   tips={"Default row": "Style, activity level and aim of row D during this setup."})


def _actions(recs, base, groups):
    """Ranked, plain-language to-do list from the group tables."""
    acts = []
    names = {"by_opp_race": "race", "by_opp_weapon": "weapon", "by_opp_armor": "armor class"}
    for gkey, rows in groups.items():
        good, bad = _good(rows, base)
        for r in bad[:2]:
            what = names.get(gkey)
            if what:
                tip = ("Look at your armor against that weapon and consider a trigger row that changes style once you are hurt." if gkey == "by_opp_weapon"
                       else "Check whether your weapon suits that armor, and test other styles in the Simulator." if gkey == "by_opp_armor"
                       else "Run the Simulator against that race to see which style or weapon copes best.")
                acts.append((base - r["rate"], r["n"], _act("fix", f"Weak against opponent {what}: {H.esc(r['key'])}",
                             f"{_desc(r, False)} versus your overall {_pct(base)}. " + ("This could be luck. " if _luck(r, base) else "") + tip)))
            elif gkey in ("by_style", "by_my_weapon"):
                acts.append((base - r["rate"], r["n"], _act("fix", f"Underperforming {'style' if gkey == 'by_style' else 'weapon'}: {H.esc(r['key'])}",
                             f"{_desc(r, False)} versus your overall {_pct(base)}. " + ("This could be luck. " if _luck(r, base) else "") +
                             "If you can, move your warriors toward the better-performing option in the tables below.")))
        for r in good[:1]:
            if gkey in ("by_style", "by_my_weapon"):
                acts.append((r["rate"] - base, r["n"], _act("keep", f"Strong {'style' if gkey == 'by_style' else 'weapon'}: {H.esc(r['key'])}",
                             f"{_desc(r, False)} versus your overall {_pct(base)}. Consider using it for similar warriors.")))
    acts.sort(key=lambda a: (-(a[0] if a[1] >= 20 else a[0] * 0.7), -a[1]))
    return [a[2] for a in acts[:8]]


def _section_groups(recs, base):
    L = lambda f: F.breakdown(recs, f)
    return {
        "by_type": L(lambda r: r["type"]),
        "by_style": L(lambda r: r["default_style"] if r["has_log"] else None),
        "by_my_weapon": L(lambda r: r["my_weapon"] if r["has_log"] else None),
        "by_opp_race": L(lambda r: r["opp_race"]),
        "by_opp_weapon": L(lambda r: r["opp_weapon"] if r["has_log"] else None),
        "by_opp_armor": L(lambda r: r["opp_armor_class"] if r["has_log"] else None),
    }


def _summary(recs, scope):
    d = F._decided(recs)
    wins = sum(1 for r in d if r["won"])
    base = wins / len(d) if d else 0.0
    lo, hi = F.wilson(wins, len(d))
    avg = sum(r["minutes"] for r in d) / len(d) if d else 0
    kpis = [(f"{wins}-{len(d) - wins}", "Record (decided fights)"), (_pct(base), f"Win rate (range {_pct(lo)}-{_pct(hi)})"),
            (str(sum(1 for r in d if r["opp_slain"])), "Kills"), (str(sum(1 for r in d if r["i_slain"])), "Deaths"),
            (f"{avg:.1f} min", "Average fight length")]
    out = ["<div class='kpis'>" + "".join(f"<div class='kpi'><b>{H.esc(a)}</b><span>{H.esc(b)}</span></div>" for a, b in kpis) + "</div>"]
    if d:
        out.append(f"<p>Last {min(15, len(d))} fights (oldest to newest): {_form_chips(d)}</p>")
    t = _trend(d)
    lines = []
    if t:
        diff = t[0] - t[1]
        if diff >= 0.15:
            lines.append(f"Recent form is <b class='good'>up</b>: {_pct(t[0])} over the last 10 versus {_pct(t[1])} before that.")
        elif diff <= -0.15:
            lines.append(f"Recent form is <b class='bad'>down</b>: {_pct(t[0])} over the last 10 versus {_pct(t[1])} before that. "
                         "Check the Setup history below for a recent edit, and whether the warrior's opponents got tougher (higher tier).")
        else:
            lines.append(f"Recent form is steady: {_pct(t[0])} over the last 10 versus {_pct(t[1])} earlier.")
    if len(d) < 20:
        lines.append(f"Only {len(d)} decided fights so far. With this few fights, percentages are rough: trust the 95% range more than the headline number.")
    out.append("<p>" + " ".join(lines) + "</p>")
    return "".join(out), base


def _how_to():
    return H.card(
        "<b>How to read this report.</b><ol>"
        "<li><b>Start with 'What to do next'.</b> It turns the tables into a short, ranked list. Fix items are underperformers, Keep items are strengths, "
        "Test items are ideas worth trying in the Simulator tab.</li>"
        "<li><b>Always check the sample size.</b> A group needs about 10+ fights before its win % means much. The 95% range shows how far luck could move the number; "
        "if it still contains your average, the group may not really be different.</li>"
        "<li><b>Change one thing at a time</b>, then wait for 10+ fights before judging it. The Setup history shows how each edit worked out.</li>"
        "<li><b>Use the Simulator to test before you commit.</b> Its labs (activity, aim, armor, weapon, training) answer 'what if' without risking a real fight.</li>"
        "<li><b>The opponent's own style and skills are not in your files</b>, so opponents are grouped by what is visible: race, weapon and armor.</li></ol>")


def build(data, ds, warrior_key=None):
    """Return a complete HTML page. warrior_key = 'team_id:name' or None for the whole stable."""
    warriors = data["warriors"]
    w = None
    if warrior_key:
        for (tid, name), wd in warriors.items():
            if key_str(tid, name) == warrior_key or name.lower() == warrior_key.lower():
                w, scope_name = wd, f"{name} (team {tid})"
                break
        if w is None:
            body = H.card(f"<b class='bad'>No analysis for '{H.esc(warrior_key)}'.</b> A warrior needs at least 3 decided logged fights.", "warn")
            return _page("Fight analysis", "not found", body)
    recs = _chrono(w["recs"] if w else data["recs"])
    scope = scope_name if w else "all your warriors"
    summ, base = _summary(recs, scope)
    groups = _section_groups(recs, base)
    out = ["<div class='rep'>"]
    out.append(f"<h1>Fight &amp; strategy analysis: {H.esc(scope)}</h1>")
    out.append("<div class='toolbar'><button onclick='window.print()'>Print / save as PDF</button>" +
               (f"<a href='{report_url()}'>Report for all warriors</a>" if w else "") + "</div>")
    out.append(_how_to())
    out.append("<h2>Summary</h2>" + summ)
    acts = _actions(recs, base, groups)
    out.append("<h2>What to do next</h2>")
    out.append("".join(acts) if acts else _act("note", "Nothing stands out yet",
                                                  "No group with 10+ fights is more than 10 points away from your average. Keep fighting and revisit once there is more data."))
    if not w:
        rows = []
        for (tid, name), wd in sorted(warriors.items(), key=lambda kv: -kv[1]["n"]):
            lo, hi = F.wilson(wd["wins"], wd["n"])
            rows.append([f'<a href="{report_url(key_str(tid, name))}">{H.esc(name)}</a>', tid, wd["n"], f'{wd["wins"]}-{wd["n"] - wd["wins"]}',
                         f'{wd["wins"] / wd["n"]:.0%}', f"{lo:.0%}-{hi:.0%}"])
        out.append("<h2>Your warriors</h2><p class='dim'>Click a name for that warrior's own detailed report.</p>" +
                   H.table(["Warrior", "Team #", "Fights", "W-L", "Win %", "95% range"], rows, numeric=(1, 2), raw_cols=(0,), explain=False))
    out.append("<h2>Matchups and choices</h2>")
    out.append(_group_section("By fight type", "Standard fights versus challenges.",
                              "Challenge results are tougher on average; do not mix them into your judgement of a style.", groups["by_type"], "Type", base, recs, "type"))
    out.append(_group_section("By your default style", "Style on row D, the row every fight starts on.",
                              "This is the most direct lever you have. If one style clearly beats another for the same warrior, move toward it. "
                              "Compare only styles used with similar weapons.", groups["by_style"], "Default style", base, recs, "default_style"))
    out.append(_group_section("By your weapon", "The weapon your warrior carried.",
                              "A weapon that underperforms may simply be paired with a skill level that is too low. Check training before swapping.",
                              groups["by_my_weapon"], "Weapon", base, recs, "my_weapon"))
    out.append(_group_section("By opponent race", "Race of the warrior you fought.",
                              "Races differ in size, speed and toughness. A weak race matchup is the best candidate for a trigger row or a different style.",
                              groups["by_opp_race"], "Race", base, recs, "opp_race"))
    out.append(_group_section("By opponent weapon", "Weapon the opponent used.",
                              "Some weapons are hard to parry or hit hard against light armor. A bad result against one weapon often points to armor or parry skill.",
                              groups["by_opp_weapon"], "Weapon", base, recs, "opp_weapon"))
    out.append(_group_section("By opponent armor", "Armor weight class the opponent wore.",
                              "Heavy armor soaks damage; light armor is easier to hurt. A weak result against plate suggests the weapon or aim is not penetrating enough; "
                              "test the Weapon and Aim labs.", groups["by_opp_armor"], "Armor class", base, recs, "opp_armor_class"))
    out.append(_length_section(recs, base))
    aims = None
    if w:
        aims = {r["aim"] for r in w["never"] if r.get("aim") and r["aim"] != "None"}
    out.append(_hits_section(w["taken"] if w else data["taken"], w["dealt"] if w else data["dealt"], "your warrior" if w else "your warriors", aims))
    if w:
        out.append(_strategy_section(w))
    out.append("<h2>Test it before you change it</h2>" + H.card(
        "Open the <b>Simulator</b> tab and run: the <b>Activity lab</b> for the best aggression level; the <b>Aim lab</b> for the best aiming point; "
        "the <b>Armor lab</b> if the hits-taken section shows one area getting hit a lot; the <b>Weapon lab</b> for weapon quality; "
        "the <b>Training lab</b> for which skill to train next. Pick the biggest, clearest gain, change only that, then fight 10+ times and come back here."))
    out.append(_ai_box(key_str(*_wkey(data, w)) if w else None))
    out.append(f"<p class='dim'>Generated {time.strftime('%Y-%m-%d %H:%M')} from {len(F._decided(recs))} decided fights.</p></div>")
    return _page(f"Fight analysis: {scope}", ds.manager_name, "".join(out))


def _wkey(data, w):
    for k, v in data["warriors"].items():
        if v is w:
            return k
    return ("", "")


def facts(data, warrior_key=None):
    """Compact, numbers-only summary for the optional AI narrative."""
    w, name = None, None
    if warrior_key:
        for (tid, nm), wd in data["warriors"].items():
            if key_str(tid, nm) == warrior_key or nm.lower() == warrior_key.lower():
                w, name = wd, nm
        if w is None:
            raise ValueError("Unknown warrior.")
    recs = _chrono(w["recs"] if w else data["recs"])
    d = F._decided(recs)
    wins = sum(1 for r in d if r["won"])
    lo, hi = F.wilson(wins, len(d))
    l10 = d[-10:]
    slim = lambda rows: [{"group": r["key"], "fights": r["n"], "wins": r["w"], "win_rate": round(r["rate"], 3),
                          "range95": [round(r["lo"], 3), round(r["hi"], 3)], "avg_minutes": round(r["mins"], 1),
                          "kills": r["kills"], "deaths": r["deaths"]} for r in rows[:8]]
    out = {"scope": name or "all warriors", "decided_fights": len(d), "wins": wins,
           "win_rate": round(wins / len(d), 3) if d else None, "range95": [round(lo, 3), round(hi, 3)],
           "last_10_oldest_to_newest": "".join("W" if r["won"] else "L" for r in l10),
           "last_10_record": f'{sum(1 for r in l10 if r["won"])}-{sum(1 for r in l10 if r["lost"])}',
           "last_10_turns": f'{l10[0]["turn"]}-{l10[-1]["turn"]}' if l10 else None,
           "arenas_fought": sorted({r["arena"] for r in recs}), "my_weapons_used": sorted({r["my_weapon"] for r in recs if r["my_weapon"]})}
    for k, rows in _section_groups(recs, wins / len(d) if d else 0).items():
        out[k] = slim(rows)
    base = wins / len(d) if d else 0.0
    names = {"by_type": "fight type", "by_style": "my default style", "by_my_weapon": "my weapon", "by_opp_race": "opponent race",
             "by_opp_weapon": "opponent weapon", "by_opp_armor": "opponent armor class"}
    finds = []
    for gk, rows in _section_groups(recs, base).items():
        for r in rows:
            gap = r["rate"] - base
            if r["n"] < SMALL_N:
                ev = "insufficient"
            elif r["lo"] > base or r["hi"] < base:
                ev = "strong"
            elif r["n"] >= 20:
                ev = "moderate"
            else:
                ev = "weak"
            if ev != "insufficient" and abs(gap) >= 0.08:
                finds.append({"category": names[gk], "group": r["key"], "fights": r["n"], "record": f'{r["w"]}-{r["n"] - r["w"]}',
                              "win_rate": round(r["rate"], 3), "points_vs_overall_average": round(gap * 100, 1),
                              "better_or_worse": "better" if gap > 0 else "worse", "evidence": ev,
                              "expected_wins_at_average": round(base * r["n"], 1)})
    finds.sort(key=lambda f: -abs(f["points_vs_overall_average"]) * (1.5 if f["evidence"] == "strong" else 1))
    out["findings"] = finds[:12]
    out["findings_note"] = ("Groups with enough fights that differ from the overall average by 8+ points; groups with fewer than "
                            f"{SMALL_N} fights are excluded as insufficient evidence.")
    per = {}
    for r in d:
        a = per.setdefault(r["arena"], [0, 0])
        a[0 if r["won"] else 1] += 1
    out["record_by_arena"] = {({"normal": "Regular", "elite": "Elite Spire", "veteran": "Soul Spire"}).get(k, k): f"{v[0]}-{v[1]}" for k, v in per.items()}
    out["avg_fight_minutes"] = round(sum(r["minutes"] for r in d) / len(d), 1) if d else None
    out["kills"] = sum(1 for r in d if r["opp_slain"])
    out["deaths"] = sum(1 for r in d if r["i_slain"])
    out["early_losses_within_3_min"] = f'{sum(1 for r in d if r["lost"] and r["minutes"] <= 3)} of {sum(1 for r in d if r["lost"])} losses'
    out["hits_taken"] = dict(w["taken"] if w else data["taken"])
    out["hits_landed"] = dict(w["dealt"] if w else data["dealt"])
    if w:
        def judge(r):
            if r["row"] == "D":
                return "starting row: used in every fight"
            if r["of"] == 0:
                return "not used in any logged fight yet"
            if r["of"] < 5:
                return f"too new to judge: the row has only been in the table for {r['of']} logged fight(s)"
            return "never fired" if r["fired_fights"] == 0 else "fired in some fights"
        hist = _d_history(w["recs"])
        out["default_row_history_oldest_first"] = [{"style": e["style"], "level": e["level"], "aim": e["aim"], "defense": e["defense"],
                                                    "fights": e["fights"], "wins": e["wins"], "arenas": e["arenas"],
                                                    "first": f'{e["first_arena"]} turn {e["first_turn"]}',
                                                    "last": f'{e["last_arena"]} turn {e["last_turn"]}'} for e in hist]
        out["strategy_rows"] = [dict(r, judgement=judge(r),
                                     meaning="fired_fights = fights where this trigger actually happened and switched the warrior to this row; "
                                             "of = logged fights in which this EXACT row (style, level, aim and defense all identical) existed in the table; changing any part restarts the count, so it is NOT how long the warrior has used the style overall")
                                for r in w["never"]]
        out["setups"] = []
        for i, e in enumerate(w["eras"], 1):
            de = F._decided(e["recs"])
            dflt = next((x for x in e["strategy"] if x[0] == "D"), None)
            out["setups"].append({"setup": i, "turns": f'{e["recs"][0]["turn"]}-{e["recs"][-1]["turn"]}', "fights": len(de),
                                  "wins": sum(1 for r in de if r["won"]),
                                  "default_row": list(dflt[1:5]) if dflt else None,
                                  "other_rows": [list(x[1:3]) + [x[5]] for x in e["strategy"] if x[0] != "D"]})
    else:
        out["warriors"] = [{"name": n, "fights": wd["n"], "wins": wd["wins"]} for (t, n), wd in sorted(data["warriors"].items(), key=lambda kv: -kv[1]["n"])[:15]]
    return out


def _ai_box(warrior_key):
    import json as _json
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "ai_box.html"), encoding="utf-8") as f:
        return f.read().replace("__WARRIOR__", _json.dumps(warrior_key).replace("</", "<\\/"))


def _page(title, sub, body):
    page = H.page(title, sub, [("report", "Analysis", body)])
    return page.replace("</style>", EXTRA_CSS + "</style>", 1)
