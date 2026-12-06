"""HTML rendering for the Opponents & League tab (sub-tabs + per-opponent drill-down dossier)."""
import re

from report import html as H


def _heat(v):
    if v == 0:
        return "<td class='n dim'>0</td>"
    a = min(0.85, abs(v) / 12.0)
    col = f"rgba(76,175,80,{a:.2f})" if v > 0 else f"rgba(192,57,43,{a:.2f})"
    return f"<td class='n' style='background:{col}'>{v:+d}</td>"


def _slug(x):
    return re.sub(r"[^a-z0-9]+", "-", (x or "").lower()).strip("-") or "x"


def _regions(counter):
    tot = sum(counter.values())
    if not tot:
        return "<span class='dim'>no hit data</span>"
    return " &middot; ".join(f"{H.esc(k)} {100 * v // tot}%" for k, v in counter.most_common(4))


def _scout_traits(x):
    bits = []
    if x.get("activity"):
        bits.append(f"<b>How active:</b> {H.esc(x['activity'])}")
    if x.get("aim"):
        bits.append(f"<b>Aims at:</b> {H.esc(x['aim'])}")
    if x.get("note"):
        bits.append(f"<b>Scout's take:</b> {H.esc(x['note'])}")
    return ("<div style='margin:6px 0'>" + "<br>".join(bits) + "</div>") if bits else ""


def _scout_block(x, rules, counters_for):
    style = x["style"]
    cs = ""
    if style and style in rules.d["styles"]:
        cs = " Best counters: " + ", ".join(f"{a} ({v:+d})" for a, v in counters_for(rules, style)[:3])
    return (f"<div class='card'><b>Seen using {H.esc(style or 'a style the scout could not read')}</b>{H.esc(cs)}{_scout_traits(x)}"
            f"<div class='dim'>Turn {x['turn']} &middot; {x['w']}-{x['l']}-{x['k']}, {x['fights']} fights, {x['hp']} HP, "
            f"{H.esc(', '.join(v for v in (x['armor'], x['weapons']) if v))}</div>"
            f"<details><summary>Full report</summary><pre>{H.esc(x['report'])}</pre></details></div>")


def dossier(o, lad, scouts, rules, idn, counters_for):
    n = o["w"] + o["l"]
    wr = f'{o["w"] / n:.0%}' if n else "-"
    mins = sum(o["minutes"]) / max(1, len(o["minutes"]))
    swr = sum(o["switches"]) / len(o["switches"]) if o["switches"] else None
    arena = {"veteran": "Soul Spire", "elite": "Elite Spire"}.get(o["arena"], "Normal Arena")
    body = o["body"]
    who = [o["race"]] if o["race"] else []
    if body.get("gender"):
        who.append(body["gender"].title())
    team = o["team"] or body.get("team") or ""
    mgr = o["manager"] or body.get("manager") or ""
    out = [f'<div class="dossier" id="{idn}"><h3 style="font-size:18px;color:var(--gold)">{H.esc(o["name"])}</h3>',
           f'<div class="dim">{" &middot; ".join(H.esc(x) for x in who)} &middot; {H.esc(team)}'
           f'{" (manager " + H.esc(mgr) + ")" if mgr else ""} &middot; {arena}</div>']
    verdict = (f'You are <b>{o["w"]}-{o["l"]}</b> against them ({wr}); fights average {mins:.1f} min.'
               if n else "No decided fights against them yet.")
    if o["kills_of_them"] or o["kills_by_them"]:
        verdict += f' You have killed them {o["kills_of_them"]}x; they have killed your warrior {o["kills_by_them"]}x.'
    out.append(f'<div class="headline">{verdict}</div>')
    chips = []
    if lad:
        chips.append(H.pill(f'Now: {lad["tier"].title()}, REC {lad["rec"]}, {lad["w"]}-{lad["l"]}-{lad["k"]}', "good"))
    if o["record"]:
        chips.append(H.pill(f'Record last seen {o["record"][0]}-{o["record"][1]}-{o["record"][2]} (turn {o["last_turn"]})'))
    if body.get("height_in"):
        wt = f' / {body["weight_lbs"]} lbs' if body.get("weight_lbs") else ""
        chips.append(H.pill("%d ft %d in%s" % (body["height_in"] // 12, body["height_in"] % 12, wt)))
    if body.get("popularity") is not None:
        chips.append(H.pill(f'Popularity {body["popularity"]}'))
    if chips:
        out.append("<div>" + " ".join(chips) + "</div>")
    rows = []
    for e in sorted(o["enc"], key=lambda e: e["turn"]):
        off = e["offhand"] if e["offhand"] and e["offhand"] != "Open Hand" else ""
        usual = o["weapons"].most_common(1)[0][0] + " (usual)" if o["weapons"] else "no fight log saved"
        gear = e["weapon"] + (" + " + off if off else "") if e["weapon"] else usual
        arm = ", ".join(x for x in (e["armor"], e["helm"]) if x and x != "None") or (o["armors"].most_common(1)[0][0] + " (usual)" if o["armors"] else "no fight log saved")
        res = {"W": "Win", "L": "Loss"}.get(e["result"], "Draw")
        if e["killed"]:
            res += " (killed them)"
        if e["slain"]:
            res += " (they killed you)"
        rows.append([e["turn"], e["mine"], (res, e["result"]), e["minutes"], e["type"].title(), gear, arm, e["their_rec"] or "-"])
    out.append("<h3>Every encounter</h3>" + H.table(
        ["Turn", "My warrior", "Result", "Min", "Type", "Their weapon", "Their armor", "Their record then"], rows, numeric=(0, 3)))
    byw = {}
    for e in o["enc"]:
        d = byw.setdefault(e["mine"], [0, 0])
        d[0 if e["result"] == "W" else 1] += 1
    out.append("<h3>How my warriors did</h3>" + H.table(["My warrior", "Wins", "Losses"],
               [[k, v[0], v[1]] for k, v in sorted(byw.items())], numeric=(1, 2), sortable=False))
    wp = ", ".join(f"{k} ({v})" for k, v in o["weapons"].most_common())
    ar = ", ".join(f"{k} ({v})" for k, v in o["armors"].most_common())
    beh = f"{swr:.1f} strategy-row switches per fight" if swr is not None else "No row-switch data"
    out.append('<h3>Build and behaviour</h3><div class="card">' +
               (f"<div><b>Weapons seen:</b> {H.esc(wp)}</div>" if wp else "") + (f"<div><b>Armor seen:</b> {H.esc(ar)}</div>" if ar else "") +
               f"<div><b>Behaviour:</b> {beh}</div>"
               f"<div><b>They hit me mostly in:</b> {_regions(o['hit_by_them'])}</div>"
               f"<div><b>I hit them mostly in:</b> {_regions(o['hit_by_me'])}</div></div>")
    sc = [x for x in scouts if (x["name"] or "").lower() == (o["name"] or "").lower()]
    if sc:
        out.append("<h3>Scout reports</h3>" + "".join(_scout_block(x, rules, counters_for) for x in sc))
    else:
        out.append("<p class='dim'>No scout report on this warrior. Their skills and strategy are not saved locally.</p>")
    out.append("</div>")
    return "".join(out)


def render(data, ds, rules, counters_for):
    nl = data["newsletter"]
    by_name = {e["name"].lower(): e for e in (nl or {}).get("ladder", [])}
    mine = set(ds.team_ids)
    panes = []

    opp = sorted(data["opps"].values(), key=lambda o: (-(o["w"] + o["l"]), o["name"] or ""))
    items, dossiers = [], []
    for o in opp:
        idn = "d-" + _slug(o["name"]) + "-" + _slug(o["arena"])
        lad = by_name.get((o["name"] or "").lower())
        sub = f'{(o["race"] + " &middot; ") if o["race"] else ""}you {o["w"]}-{o["l"]}' + (f' &middot; {lad["tier"].title()}' if lad else "")
        nn = o["w"] + o["l"]
        items.append(f'<div class="it" data-d="{idn}" data-name="{H.esc((o["name"] or "").lower())}" data-n="{nn}" '
                     f'data-turn="{o["last_turn"]}" data-wr="{(o["w"] / nn) if nn else 0:.4f}">{H.esc(o["name"])}'
                     f'<small>fought {nn}x &middot; you {o["w"]}-{o["l"]}{(" &middot; " + o["race"]) if o["race"] else ""}'
                     f'{(" &middot; " + lad["tier"].title()) if lad else ""} &middot; last met turn {o["last_turn"]}</small></div>')
        dossiers.append(dossier(o, lad, data["scouts"], rules, idn, counters_for))
    panes.append(("opp", f"Opponents ({len(opp)})",
                  "<p class='dim'>Pick an opponent on the left for everything saved about them: every fight, their gear, behaviour and scout reports. "
                  "Their skills and strategies are not saved locally.</p><div class='split'><div class='list'>"
                  "<input placeholder='Search opponents...'>"
                  "<select class='sortsel'><option value='n'>Sort: most fought first</option><option value='name'>Sort: A to Z</option>"
                  "<option value='turn'>Sort: most recently met</option><option value='wrlow'>Sort: worst record against them</option>"
                  "<option value='wrhigh'>Sort: best record against them</option></select>" + "".join(items) + "</div><div>" + "".join(dossiers) + "</div></div>"))

    t = ["<p class='dim'>A challenger may target its own tier or the tier above. Success chance = 75 + (your Presence - theirs), kept to 5-95% "
         "(blood challenges add 20%). Their Presence is not saved locally, so your odds are shown for a range. "
         "'In bracket' = the target has 90-130% of your fights.</p>"]
    for (tid, name), tg in sorted(data["targets"].items()):
        me, pre = tg["me"], tg["pre"]
        odds = ", ".join(f"vs PRE {x}: {max(5, min(95, 75 + pre - x))}%" for x in (6, 10, 14, 18))
        rows = [[e["name"], e["tier"].title(), e["team"], f'{e["w"]}-{e["l"]}-{e["k"]}', f'{e["w"] / max(1, e["w"] + e["l"]):.0%}',
                 e["rec"], "yes" if e in tg["bracket"] else ""] for e in sorted(tg["cands"], key=lambda e: (-e["rec"], -e["w"]))]
        t.append(f"<details class='card'><summary>{H.esc(name)} (team {tid}) - {H.esc(me['tier'].title())}, REC {me['rec']}, "
                 f"{me['w']}-{me['l']}-{me['k']}</summary><div class='dim'>May target: {H.esc(' / '.join(x.title() for x in tg['allowed']))}. "
                 f"Your Presence {pre}. {odds}</div>" +
                 H.table(["Target", "Tier", "Team", "W-L-K", "Win %", "REC", "In bracket"], rows, numeric=(4, 5)) + "</details>")
    if not data["targets"]:
        t.append("<p class='dim'>No current ladder data for your active warriors.</p>")
    panes.append(("chal", "Challenge targets", "".join(t)))

    l = []
    if nl and nl["ladder"]:
        rows = [[e["tier"].title(), e["name"] + (" (mine)" if e["team_id"] in mine else ""), e["team"], e["team_id"],
                 f'{e["w"]}-{e["l"]}-{e["k"]}', f'{e["w"] / max(1, e["w"] + e["l"]):.0%}', e["rec"]] for e in nl["ladder"]]
        l.append(f"<h3>Tier ladder (newsletter turn {data['turn']}, {len(rows)} warriors)</h3>" +
                 H.table(["Tier", "Warrior", "Team", "Team #", "W-L-K", "Win %", "REC"], rows, numeric=(3, 5, 6)))
        if nl["career"]:
            top = [[c["pos"], c["team"], c["manager"], c["team_id"], f'{c["w"]}-{c["l"]}-{c["k"]}', f'{c["pct"]}%'] for c in nl["career"][:15]]
            l.append("<h3>Career standings (top 15)</h3>" + H.table(["Pos", "Team", "Manager", "Team #", "W-L-K", "Win %"], top, numeric=(0, 3)))
    else:
        l.append("<p class='dim'>No newsletter found yet.</p>")
    panes.append(("lad", "Ladder & standings", "".join(l)))

    b = [H.card("<b>What is this?</b> When one of your warriors is <b>killed by another warrior</b> (not by a monster or peasant), the game opens a "
                "<b>blood challenge</b>: a chance for one of your living warriors to fight the killer as vengeance. "
                "<ul style='margin:6px 0 0 18px'>"
                "<li>It stays open until the killer has <b>fought 3 turns</b>. If the killer sits out, the clock does not run.</li>"
                "<li>It is a <b>one-shot</b>: win and it is cleared as avenged, lose and it is used up. You can also choose to ignore it.</li>"
                "<li>Success depends on Presence: <b>75 + (your Presence - their Presence)</b>, kept between 5% and 95%, plus 20 for a blood challenge.</li>"
                "<li>Be careful about picking on someone far weaker (3+ tiers below): you lose popularity and a little recognition. "
                "Avenging against someone 3+ tiers above you is \"inspired\" and earns a bonus.</li>"
                "<li>Revenge is optional. If your next-best warrior is much weaker than the killer, it can cost you a second warrior.</li></ul>")]
    b.append("<h3>Active blood challenges</h3>")
    if data["blood"]:
        lad_by = {e["name"].lower(): e for e in (nl or {}).get("ladder", [])}
        rows = []
        for x in data["blood"]:
            lad = lad_by.get((x.get("target_name") or "").lower())
            killer = f'{lad["tier"].title()}, REC {lad["rec"]}, {lad["w"]}-{lad["l"]}-{lad["k"]}' if lad else "not on the current ladder"
            left = x.get("turns_remaining")
            rows.append([x.get("dead_warrior_name"), x.get("target_name"), killer, left if left is not None else "-",
                         x.get("killer_turns_fought", 0), (x.get("status") or "active"), x.get("challenger_name") or "not chosen yet"])
        b.append(H.table(["Your fallen warrior", "Killer", "Killer's record", "Turns left", "Killer's fights since", "Status", "Assigned"],
                         rows, numeric=(3, 4), sortable=False,
                         tips={"Killer's record": "The killer's tier, recognition and wins-losses-kills on the latest ladder."}))
    else:
        b.append("<p class='dim'>None active. You have no open vengeance challenges right now.</p>")
    b.append("<h3>Fallen warriors</h3><p class='dim'>Every warrior your teams have lost, who killed them, and where that killer stands today. "
             "Use it to see whether a killer is still a threat and whether revenge is realistic.</p>")
    if data["fallen"]:
        rows = []
        for f in data["fallen"]:
            lad = f["ladder"]
            rows.append([f["name"], f["team_id"], {"veteran": "Soul Spire", "elite": "Elite Spire"}.get(f["arena"], "Regular arena"),
                         f["killed_by"] or "Unknown (not in save data)",
                         f["killer_fights"] if f["killer_fights"] is not None else "-",
                         f'{lad["tier"].title()}, REC {lad["rec"]}, {lad["w"]}-{lad["l"]}-{lad["k"]}, team {lad["team"]}' if lad else "not on the current ladder (retired, dead or in another arena)"])
        b.append(H.table(["Fallen warrior", "Team #", "Arena", "Killed by", "Killer's fights then", "Killer now"], rows, numeric=(1, 4),
                         tips={"Fallen warrior": "Your warrior who died.", "Team #": "Which of your teams they belonged to.",
                               "Killer now": "Tier, recognition, record and team of the killer on the latest ladder."}))
    else:
        b.append("<p class='dim'>No fallen warriors recorded.</p>")
    panes.append(("blood", "Blood challenges & fallen", "".join(b)))

    sc = []
    for s_ in data["scouts"]:
        style = s_["style"]
        cs = ""
        if style and style in rules.d["styles"]:
            cs = " Best counters: " + ", ".join(f"{a} ({v:+d})" for a, v in counters_for(rules, style)[:3])
        sc.append(f"<details class='card'><summary>{H.esc(s_['name'])} - {H.esc(s_['team'])} - seen using "
                  f"<b>{H.esc(style or 'a style the scout could not read')}</b>{H.esc(cs)} (turn {s_['turn']})</summary>"
                  + _scout_traits(s_) +
                  f"<div class='dim'>{s_['w']}-{s_['l']}-{s_['k']}, {s_['fights']} fights, {s_['hp']} HP, "
                  f"{H.esc(', '.join(v for v in (s_['armor'], s_['helm'], s_['weapons']) if v))}. "
                  f"Scout: {H.esc(s_['scout'])}</div><pre>{H.esc(s_['report'])}</pre></details>")
    panes.append(("scout", f"Scout reports ({len(data['scouts'])})", "".join(sc) or "<p class='dim'>No scout reports saved yet.</p>"))

    styles = rules.d["styles"]
    mat = rules.d["style_counter_matrix"]
    hdr = "<tr><th>attacker \\ defender</th>" + "".join(f"<th>{H.esc(x)}</th>" for x in styles) + "</tr>"
    body = "".join("<tr><th>" + H.esc(a) + "</th>" + "".join(_heat(mat.get(a, {}).get(d, 0)) for d in styles) + "</tr>" for a in styles)
    panes.append(("matrix", "Style matrix", "<p class='dim'>Green = the row style (attacker) has the advantage over the column style. "
                  f"Read across a row to see what it beats.</p><div style='overflow-x:auto'><table>{hdr}{body}</table></div>"))
    return "<h2>Opponents & League Intel</h2>" + H.subtabs("intel", panes)
