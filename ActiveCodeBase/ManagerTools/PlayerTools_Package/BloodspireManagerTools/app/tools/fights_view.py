"""HTML rendering for the Fights & Strategy tab (every section explains what it shows)."""
from report import html as H


def render(data, ds, rules, F):
    _decided, _tbl, _region_bars, wilson, SMALL_N = F._decided, F._tbl, F._region_bars, F.wilson, F.SMALL_N

    def unknown_note(recs, key):
        n = sum(1 for r in _decided(recs) if r.get(key) is None)
        return (f"<p class='dim'>{n} fight(s) are left out of this table because no fight log was saved for them, "
                "so that detail cannot be known.</p>") if n else ""

    def sec(title, what, table_html):
        return f"<h3>{title}</h3><p class='dim'>{what}</p>{table_html}"

    def era_table(eras):
        rows, prev = [], None
        names = {"veteran": "Soul Spire", "normal": "Regular", "elite": "Elite"}
        for i, e in enumerate(eras, 1):
            d = _decided(e["recs"])
            wn = sum(1 for r in d if r["won"])
            rate = wn / len(d) if d else None
            st = e["strategy"]
            dflt = next((x for x in st if x[0] == "D"), st[-1] if st else None)
            dtxt = f"{dflt[1]}, activity {dflt[2]}, aim {dflt[3]}" if dflt else "-"
            others = [f"{H.esc(x[5])} &rarr; {H.esc(x[1])} {x[2]}" for x in st if x[0] != "D"]
            chg = f"{(rate - prev) * 100:+.0f} pts" if prev is not None and rate is not None else "-"
            rows.append([i, f'{e["recs"][0]["turn"]}-{e["recs"][-1]["turn"]}', names.get(e["arena"], e["arena"]), dtxt,
                         "<br>".join(others) or "none (default only)", len(d), f"{wn}-{len(d) - wn}",
                         f"{rate:.0%}" if rate is not None else "-", chg])
            if rate is not None:
                prev = rate
        return H.table(
            ["Setup", "Turns", "Arena", "Default row (always on)", "Other rows (trigger to style level)", "Fights", "W-L", "Win %",
             "Change in win %"], rows, numeric=(0, 5), raw_cols=(4,), sortable=False,
            tips={"Setup": "Setup 1 is the oldest strategy table. A new setup starts every time the table was edited.",
                  "Turns": "First and last turn this setup was used.",
                  "Default row (always on)": "Row D: the style, activity level and aiming point every fight starts with.",
                  "Other rows (trigger to style level)": "Extra rows that take over when their trigger happens during a fight.",
                  "Change in win %": "Win rate of this setup minus the previous setup. Positive = the change helped, but check the fight counts: few fights = luck."})

    out = ["<h2>Fight & Strategy Analysis</h2>",
           H.card("<b>How to read this tab.</b> Every number comes from your saved fight logs. Each table groups your fights by one thing "
                  "(your style, your weapon, the opponent's race...) and shows how you did in that group. "
                  "<b>Win %</b> counts only decided fights. The <b>95% range</b> is the honesty check: a wide range means few fights, so the "
                  "percentage could just be luck. Tags: <span class='pill good'>strong</span> 75%+ with enough fights, "
                  "<span class='pill bad'>weak</span> under 40% with enough fights, <span class='pill amber'>small sample</span> too few fights to judge. "
                  "The opponent's own style and skills are not in the logs, so opponent groups use what <i>is</i> visible: race, weapon and armor.")]
    from urllib.parse import quote
    opts = "".join(f"<option value='{H.esc(quote(f'{t}:{n}'))}'>{H.esc(n)} (team {t})</option>"
                   for (t, n), _w in sorted(data["warriors"].items(), key=lambda kv: kv[0][1].lower()))
    out.append(
        "<div class='card'><b>Detailed analysis report</b><p class='dim'>Turns all of the data below into a written report: a summary, a ranked "
        "list of what to fix, keep and test, and a plain-language explanation of every table and how to use it. Opens in a new tab; "
        "use Print to save it as a PDF.</p>"
        "<div class='toolbar needsserver'><a class='btn' target='_blank' href='/fightreport'>Report for all warriors</a> "
        "<select id='wrsel'>" + opts + "</select> "
        "<a class='btn' target='_blank' href='#' onclick=\"this.href='/fightreport?w='+document.getElementById('wrsel').value\">Report for this warrior</a></div>"
        "<p class='dim serverhint' style='display:none'>The report buttons only work while the Bloodspire Manager Tools window is open and "
        "you opened this page from it (use 'Open last report' after clicking Analyze).</p></div>")
    R = data["recs"]
    out.append(f"<div class='card'><b>{len(_decided(R))}</b> decided fights across all your warriors.</div>")
    out.append(sec("By fight type", "Standard league fights versus challenges and blood challenges.", _tbl(data["by_type"], "Type")))
    out.append(sec("By your default-loop style (all warriors)",
                   "A style is how a warrior fights. This groups fights by the style on the default row D, the row every fight starts on.",
                   _tbl(data["by_style"], "Default style") + unknown_note(R, "default_style")))
    out.append(sec("By your weapon", "The weapon your warrior carried in the fight.",
                   _tbl(data["by_my_weapon"], "Weapon") + unknown_note(R, "my_weapon")))
    out.append(sec("By opponent race", "Race of the warrior you fought.", _tbl(data["by_opp_race"], "Race") + unknown_note(R, "opp_race")))
    out.append(sec("By opponent weapon", "Weapon the opponent used.", _tbl(data["by_opp_weapon"], "Weapon") + unknown_note(R, "opp_weapon")))
    out.append(sec("By opponent armor", "Armor weight class the opponent wore: none/cloth, light (leather), medium (cuir boulli, brigandine), "
                   "mail (scale, chain), plate.", _tbl(data["by_opp_armor"], "Armor class") + unknown_note(R, "opp_armor_class")))
    out.append(sec("By fight length", "How long the fight lasted. Many quick losses can mean a style gets overwhelmed early.",
                   _tbl(data["by_length"], "Length")))
    out.append(sec("Where hits land (all fights)",
                   "Body areas hit, counted from the fight text. Taken = hits on your warriors, landed = hits by them. "
                   "Bars compare areas within each column.", _region_bars(data["taken"], data["dealt"])))
    from tools.promotion import pick_live_records
    arena_of = {(tid, w.get("name")): arena for tid, arena, _s, w in pick_live_records(ds)}
    out.append("<h2>Per warrior</h2><p class='dim'>Open a warrior for their own breakdown. Only warriors with 3+ decided logged fights are listed. "
               "The buttons filter this list by the arena each warrior is in now; the tables above always cover every arena.</p>")
    out.append(H.arena_bar())
    for (tid, name), w in sorted(data["warriors"].items(), key=lambda kv: (-kv[1]["n"], kv[0])):
        rate = w["wins"] / w["n"]
        lo, hi = wilson(w["wins"], w["n"])
        head = f"{H.esc(name)} (team {tid}) - {w['wins']}-{w['n'] - w['wins']} ({rate:.0%}, range {lo:.0%}-{hi:.0%}) in {w['n']} logged fights"
        body = []
        def rows_table(rows, title, note):
            rr = []
            for r in rows:
                kind = ""
                if r["row"] == "D":
                    kind = H.pill("always the starting row", "good")
                elif r["of"] == 0:
                    kind = H.pill("not used in a logged fight yet", "")
                elif r["fired_fights"] == 0 and r["of"] >= 5:
                    kind = H.pill("never fired - consider changing", "amber")
                rr.append([r["row"], r["trigger"], r["style"], r["level"], f'{r["fired_fights"]} of {r["of"]}', kind])
            return (f"<h3>{title}</h3><p class='dim'>{note}</p>" +
                    H.table(["Row", "Trigger", "Style", "Level", "Fights it fired in", ""], rr, numeric=(3,), raw_cols=(5,), sortable=False))

        if w["never"]:
            body.append(rows_table(
                w["never"], "Current strategy: every row and how often it came into play",
                "This is the warrior's strategy table as it is saved right now, so every trigger is listed. For each row, the count is out of the "
                "fights that were fought with that exact row in the table (an edited row starts a fresh count). Row D is the default and is "
                "always the row a fight starts on, so it counts every fight. Rows 1-5 only count when their trigger happened and the game "
                "switched to them. A row that never fires may have a trigger that is too rare to matter."))
        if w.get("chal_rows"):
            body.append(rows_table(
                w["chal_rows"], "Challenge strategy rows",
                "Used only in challenge fights, when the warrior's challenge strategy is switched on. Counts come from challenge fights only."))
        if len(w["eras"]) > 1:
            body.append("<h3>Strategy changes over time</h3>"
                        "<p class='dim'>Each row below is one <b>setup</b>: a stretch of fights where the strategy table was exactly the same. "
                        "When you edit the table (a new style, level, aim or trigger row) a new setup starts. Compare the win % of neighbouring "
                        "setups to see whether a change helped, and only trust a comparison when both setups have plenty of fights.</p>"
                        + era_table(w["eras"]))
        body.append(sec("By default style", "Your results with each style on row D.", _tbl(w["by_style"], "Default style")))
        body.append(sec("Vs opponent weapon", "How this warrior fares against each weapon.", _tbl(w["by_weapon"], "Weapon")))
        body.append(sec("Vs opponent armor", "How this warrior fares against each armor class.", _tbl(w["by_armor"], "Armor class")))
        body.append(sec("Vs opponent race", "How this warrior fares against each race.", _tbl(w["by_race"], "Race")))
        body.append(sec("Where hits land", "Hits this warrior took and landed, by body area.", _region_bars(w["taken"], w["dealt"])))
        weak = [r for r in w["by_weapon"] + w["by_race"] + w["by_armor"] if r["n"] >= SMALL_N and r["rate"] < 0.40]
        if weak:
            body.insert(0, "<div class='card warn'><b>Weak matchups (10+ fights, under 40%):</b> " +
                        ", ".join(f"{H.esc(r['key'])} ({r['w']}-{r['n'] - r['w']})" for r in weak) + "</div>")
        from tools import fight_report as FR
        body.insert(0, f"<p><a class='btn' target='_blank' href='{FR.report_url(FR.key_str(tid, name))}'>Detailed analysis report for {H.esc(name)}</a></p>")
        out.append(f"<details class='card' data-arena='{arena_of.get((tid, name), 'normal')}'><summary>{head}</summary>{''.join(body)}</details>")
    return "".join(out)
