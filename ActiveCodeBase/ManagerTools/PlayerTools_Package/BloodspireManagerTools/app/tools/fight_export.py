"""Markdown / text export of the Fights & Strategy analysis (whole stable or one warrior)."""
import html as _h
import json
import re
import time

from tools import fights as F
from tools import fight_report as FR

ARENA = {"normal": "Regular", "elite": "Elite Spire", "veteran": "Soul Spire"}


def _plain(htm):
    t = re.sub(r"<br\s*/?>", " ", htm or "")
    t = re.sub(r"<[^>]+>", "", t)
    return _h.unescape(re.sub(r"\s+", " ", t)).strip()


def _tbl(headers, rows):
    esc = lambda x: str(x).replace("|", "/").replace("\n", " ")
    return "\n".join(["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"] +
                     ["| " + " | ".join(esc(c) for c in r) + " |" for r in rows]) + "\n"


def to_markdown(data, ds, warrior_key=None):
    f = FR.facts(data, warrior_key)
    w = None
    if warrior_key:
        for (tid, nm), wd in data["warriors"].items():
            if FR.key_str(tid, nm) == warrior_key or nm.lower() == warrior_key.lower():
                w = wd
    recs = FR._chrono(w["recs"] if w else data["recs"])
    base = f["win_rate"] or 0.0
    groups = FR._section_groups(recs, base)
    L = [f"# Fight & Strategy Analysis: {f['scope']}", "",
         f"Generated {time.strftime('%Y-%m-%d %H:%M')} for manager {ds.manager_name}. All figures come from decided fights (wins and losses) in your saved logs.", "",
         "## Summary", ""]
    if f["win_rate"] is not None:
        L += [f"- Record: **{f['wins']}-{f['decided_fights'] - f['wins']}** ({f['win_rate']:.0%} win rate; 95% range {f['range95'][0]:.0%}-{f['range95'][1]:.0%})",
              f"- Last 10 (oldest to newest): {f['last_10_oldest_to_newest']} ({f['last_10_record']})",
              "- Record by arena: " + ", ".join(f"{k} {v}" for k, v in f["record_by_arena"].items()),
              f"- Kills: {f['kills']}, deaths: {f['deaths']}, average fight length: {f['avg_fight_minutes']} min",
              f"- Losses ending within 3 minutes: {f['early_losses_within_3_min']}"]
    L.append("")
    acts = FR._actions(recs, base, groups)
    L += ["## What to do next", ""]
    L += [f"- {_plain(a)}" for a in acts] or ["- Nothing stands out yet: no group with 10+ fights is 10+ points from your average."]
    L += ["", "## Notable differences from your average", "", f["findings_note"], ""]
    L.append(_tbl(["Category", "Group", "Fights", "Record", "Win %", "Points vs average", "Evidence"],
                  [[x["category"], x["group"], x["fights"], x["record"], f'{x["win_rate"]:.0%}', f'{x["points_vs_overall_average"]:+.1f}', x["evidence"]]
                   for x in f["findings"]]) if f["findings"] else "None.\n")
    titles = {"by_type": "By fight type", "by_style": "By your default style", "by_my_weapon": "By your weapon",
              "by_opp_race": "By opponent race", "by_opp_weapon": "By opponent weapon", "by_opp_armor": "By opponent armor"}
    L += ["## Breakdown tables", "",
          "Win % counts decided fights only. The 95% range is how far luck could move the number: wide means few fights.", ""]
    for k, rows in groups.items():
        L += [f"### {titles[k]}", ""]
        L.append(_tbl(["Group", "Fights", "W-L", "Win %", "95% range", "Avg min", "Kills", "My deaths"],
                      [[r["key"], r["n"], f'{r["w"]}-{r["n"] - r["w"]}', f'{r["rate"]:.0%}', f'{r["lo"]:.0%}-{r["hi"]:.0%}', f'{r["mins"]:.1f}',
                        r["kills"], r["deaths"]] for r in rows]) if rows else "Not enough data.\n")
    taken, dealt = (w["taken"], w["dealt"]) if w else (data["taken"], data["dealt"])
    L += ["### Where hits land", "", _tbl(["Region", "Hits taken", "Hits landed"],
                                           [[r, taken.get(r, 0), dealt.get(r, 0)] for r in ["head", "torso", "arm", "leg", "armor/other"]])]
    if w:
        L += ["## Strategy", ""]
        hist = FR._d_history(w["recs"])
        if hist:
            L += ["### Default row (D) history, oldest first", "", "Any change to style, level, aim or defense starts a new version.", "",
                  _tbl(["#", "Style / level", "Aim", "Defense", "Used from - to", "Fights", "W-L", "Win %"],
                       [[i, f'{e["style"]} {e["level"]}', e["aim"], e["defense"], f'{e["first_arena"]} t{e["first_turn"]} to {e["last_arena"]} t{e["last_turn"]}',
                         e["fights"], f'{e["wins"]}-{e["fights"] - e["wins"]}', f'{e["wins"] / e["fights"]:.0%}'] for i, e in enumerate(hist, 1)])]
        L += ["### Current strategy rows", "",
              "Fired = fights where the trigger happened and switched the warrior to the row. Of = logged fights containing this exact row.", "",
              _tbl(["Row", "Trigger", "Style", "Level", "Aim", "Defense", "Fired", "Of"],
                   [[r["row"], r["trigger"], r["style"], r["level"], r["aim"], r["defense"], r["fired_fights"], r["of"]] for r in w["never"]])]
        if w.get("chal_rows"):
            L += ["### Challenge strategy rows", "", _tbl(["Row", "Trigger", "Style", "Level", "Aim", "Fired", "Of"],
                                                          [[r["row"], r["trigger"], r["style"], r["level"], r["aim"], r["fired_fights"], r["of"]] for r in w["chal_rows"]])]
        if len(w["eras"]) > 1:
            rows = []
            for i, e in enumerate(w["eras"], 1):
                d = F._decided(e["recs"])
                wn = sum(1 for r in d if r["won"])
                rows.append([i, ARENA.get(e["arena"], e["arena"]), f'{e["recs"][0]["turn"]}-{e["recs"][-1]["turn"]}', len(d), f"{wn}-{len(d) - wn}",
                             f"{wn / len(d):.0%}" if d else "-"])
            L += ["### Setup history (identical strategy tables)", "", _tbl(["Setup", "Arena", "Turns", "Fights", "W-L", "Win %"], rows)]
    L += ["## Every fight (oldest to newest)", ""]
    cols = ["Arena", "Turn"] + ([] if w else ["Warrior"]) + ["Opponent", "Opp race", "Opp weapon", "Opp armor", "Type", "Result", "Min", "My weapon", "Default style"]
    L.append(_tbl(cols, [[ARENA.get(r["arena"], r["arena"]), r["turn"]] + ([] if w else [r["me"]]) +
                         [r["opp"], r["opp_race"] or "?", r["opp_weapon"] or "?", r["opp_armor"] or "?", r["type"], r["result"], r["minutes"],
                          r["my_weapon"] or "?", r["default_style"] or "?"] for r in recs]))
    L += ["## Raw numbers (JSON)", "", "The exact figures the optional AI narrative is based on.", "", "```json", json.dumps(f, indent=1, default=str), "```", ""]
    return "\n".join(L)
