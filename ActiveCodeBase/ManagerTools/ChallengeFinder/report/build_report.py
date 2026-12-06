"""Builds report/Bloodspire_Optimizer_Report.html (one self-contained, offline file) from GUIDE.md, ARCHITECTURE.md,
the screenshots in report/screens, and the JS files in this folder.   Run:  python report/build_report.py"""
import base64
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import md  # noqa: E402

TOPIC_RULES = [  # (topic, regex matched on the section path, case-insensitive)
    ("Getting started", r"install|first run|what you need|starting it|pointing it|refreshing data"),
    ("Concepts", r"concepts|vocabulary|noise|estimate|colours|other numbers"),
    ("Arena tabs", r"arena tab|picking a warrior|ranked targets|workflows? [abg]\b|^[abg]\. "),
    ("Team Planner", r"planner|workflow h|^h\. |turn plan"),
    ("Loadout Lab", r"loadout lab|strategy editor|gear in detail|auto-sweep|style grid|saved builds|^[cdefi]\. |editor"),
    ("Settings & server", r"settings|server|away from|^j\. |fetch"),
    ("Reading results", r"reading the results|noise verdict|colours|other numbers|reference tables|columns|csv"),
    ("Rules", r"rules for who|rules the editor|row limit|six-row|challenge set"),
    ("Performance", r"speed|workers|run times|progress|concurrency"),
    ("Troubleshooting", r"troubleshooting|faq|known quirks|error handling|what the tool does not do|testing"),
]
TOPICS = [t for t, _ in TOPIC_RULES]

WORKFLOWS = [  # want, label, blurb, guide heading, screen, lab preset
    ("find the best challenge for one warrior", "A. Find the best challenge for a warrior",
     "Pick a manager, team and warrior on an arena tab, press Run and read the ranked list of opponents.", "A. Find the best challenge for a warrior", "arena_ranked", None),
    ("check one specific matchup", "B. Check one specific matchup", "Choose one opponent and run many fights to get a clear win rate and a replayable sample fight.", "B. Check one specific matchup", "arena_single", None),
    ("test a gear or strategy change", "C. Test a gear or strategy change", "Edit the loadout in the Loadout Lab and compare it with the original on the same seeds.", "C. Test a gear or strategy change", "lab_compare", None),
    ("find the best default style or gear automatically", "D. Auto-sweep", "Let the tool try variations of style, activity, armor and weapons and keep what helps.", "D. Find the best default style or gear with an auto-sweep", "lab_sweep", None),
    ("map every style and activity combination", "E. Style grid", "Fill a grid of style against activity for one strategy row to see the whole landscape.", "E. Map every style and activity combination", "lab_grid", None),
    ("confirm a promising result", "F. Confirm a promising result", "Re-run with more fights and fresh seeds before trusting a small improvement.", "F. Confirm a promising result", None, None),
    ("send a warrior from an arena tab to the Lab", "G. Send a warrior to the Lab", "Use the Send to Lab button so the Lab starts from that warrior and opponents.", "G. Send a warrior from an arena tab to the Lab", "arena_ranked", None),
    ("plan a whole turn for every team a manager owns", "H. Plan a whole turn", "The Team Planner picks one target per warrior so no target is used twice.", "H. Plan a whole turn for every team a manager owns", "planner_plan", "start"),
    ("avoid certain managers in the plan", "H. Leave out managers", "Choose managers whose warriors you do not want to fight and re-plan instantly.", "3.5 Team Planner tab (in detail)", "planner_options", "manager"),
    ("stop challenging brand-new 0-0-0 warriors", "H. The 0-0-0 rule", "Newcomers with no fights are skipped unless your own warrior is also 0-0-0.", "3.5 Team Planner tab (in detail)", "planner_options", "zero"),
    ("match opponents of similar experience", "H. Match experience", "Keep the fight-count gap small: 4 for lower tiers, 8 from Veterans up.", "3.5 Team Planner tab (in detail)", "planner_options", "experience"),
    ("save and reuse loadouts", "I. Save and reuse loadouts", "Name a loadout in the Lab and load it again later from Saved builds.", "I. Save and reuse loadouts", "lab_builds", None),
    ("use the tool away from the server", "J. Use Challenge Finder away from the server", "Fetch the newest turn data over the web from the Settings tab.", "J. Use Challenge Finder away from the server", "settings", None),
]

SCREEN_GUIDE = {"arena_ranked": "3.2 Arena tabs", "arena_single": "3.2 Arena tabs", "fight_window": "3.2 Arena tabs",
                "planner_start": "3.5 Team Planner tab (in detail)", "planner_options": "3.5 Team Planner tab (in detail)",
                "planner_plan": "3.5 Team Planner tab (in detail)", "planner_who": "3.5 Team Planner tab (in detail)",
                "planner_help": "3.5 Team Planner tab (in detail)", "lab_loadout": "3.3 Loadout Lab", "lab_compare": "3.3 Loadout Lab",
                "lab_sweep": "3.3 Loadout Lab", "lab_grid": "3.3 Loadout Lab", "lab_builds": "3.6 Saved builds (Loadout Lab)", "settings": "3.4 Settings tab"}

MODULE_ROLES = {"challenge_finder": "Entry point: App window, arena tabs, fight window, Settings, settings persistence.",
                "cf_core": "UI-free logic: loading saves, building the challenge pool, simulating matchups.",
                "cf_lab": "Loadout Lab: editors, compare, auto-sweep, style grid, run control.",
                "cf_plan": "Team Planner: whole-manager turn planning with the Hungarian assignment solver.",
                "cf_help": "Hover tooltips, in-app help text and the scrolling container used by Settings.",
                "cf_fetch": "Fetch client that downloads and safely unpacks the server's utility bundle.",
                "cf_builds": "Saved builds file handling.", "cf_pick": "Searchable picker widgets.", "cf_theme": "Dark theme palette and ttk styling."}
DEPS = {"challenge_finder": ["cf_core", "cf_fetch", "cf_help", "cf_lab", "cf_plan", "cf_pick", "cf_theme"],
        "cf_plan": ["cf_core", "cf_help", "cf_pick", "cf_theme"], "cf_lab": ["cf_builds", "cf_core", "cf_help", "cf_pick", "cf_theme"],
        "cf_fetch": ["cf_core"], "cf_help": ["cf_theme"], "cf_core": [], "cf_builds": [], "cf_pick": [], "cf_theme": []}


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def b64(p):
    with open(p, "rb") as f:
        return base64.b64encode(f.read()).decode()


def line_count(name):
    try:
        return "{:,}".format(len(read(os.path.join(ROOT, name + ".py")).splitlines()))
    except OSError:
        return "?"


def topics_for(path):
    found = []
    for t, rx in TOPIC_RULES:
        if re.search(rx, path, re.I) or re.search(rx, path.split(" > ")[-1], re.I):
            found.append(t)
    return found


def sections(blocks, prefix, assign_topics):
    """Return HTML for the document: H2 sections containing H3 (and deeper) subsections."""
    out, stack, seen = [], [], {}   # stack of (level, title)
    open_levels = []
    first_h2 = True

    def close_to(level):
        while open_levels and open_levels[-1] >= level:
            out.append("@@CLOSE@@")
            open_levels.pop()
    for b in blocks:
        if b[0] == "h":
            _, lvl, title = b
            if lvl == 1:
                continue
            if lvl == 2 and title.strip().lower() == "contents":
                close_to(2)
                stack = [(2, "Contents")]
                continue
            close_to(lvl)
            stack = [s for s in stack if s[0] < lvl] + [(lvl, title)]
            sid = prefix + md.slug(title)
            n = seen.get(sid, 0)
            seen[sid] = n + 1
            if n:
                sid += "-%d" % n
            path = " > ".join(s[1] for s in stack)
            tps = topics_for(path) if assign_topics else []
            plain = re.sub(r"[`*]", "", title)
            out.append('<section class="sec" id="%s" data-lvl="%d" data-title="%s" data-topics="%s"><div class="sechead"><button class="tg" type="button">&#9662;</button><h%d>%s</h%d></div><div class="secbody"><div class="own">'
                       % (sid, lvl, html.escape(plain, quote=True), "|".join(tps), min(lvl, 4), md.inline(title), min(lvl, 4)))
            open_levels.append(lvl)
            out.append("@@OWN_OPEN@@")
        else:
            if not open_levels:
                continue
            if stack and stack[0][1] == "Contents" and len(stack) == 1 and open_levels == []:
                continue
            out.append(b[1])
    close_to(0)
    return fix_nesting("".join(out))


def fix_nesting(s):
    """Sections are emitted as: head + secbody > own(content) and children inside secbody after own closes."""
    # each heading emitted '<div class="own">' then marker; content follows. Close .own before a child section opens or the parent ends.
    parts = re.split(r"(@@OWN_OPEN@@|<section class=\"sec\"|@@CLOSE@@)", s)
    res, own_open = [], []
    for p in parts:
        if p == "@@OWN_OPEN@@":
            own_open.append(True)
        elif p.startswith('<section class="sec"'):
            if own_open and own_open[-1]:
                res.append("</div>")
                own_open[-1] = False
            res.append(p)
        elif p == "@@CLOSE@@":
            if own_open and own_open.pop():
                res.append("</div>")
            res.append("</div></section>")
        else:
            res.append(p)
    return "".join(res)


def main():
    guide_t = read(os.path.join(ROOT, "GUIDE.md"))
    arch_t = read(os.path.join(ROOT, "ARCHITECTURE.md"))
    g_html = sections(md.parse(guide_t, "g-"), "g-", True)
    a_html = sections(md.parse(arch_t, "a-"), "a-", False)
    # drop the markdown "Contents" cross-reference tweaks: xref links inside Architecture point to a- ids
    for name in ("g-", "a-"):
        pass

    man = json.load(open(os.path.join(HERE, "screens", "manifest.json"), encoding="utf-8"))
    screens, groups = [], []
    for sid, v in man.items():
        hot = []
        for h in v["hot"]:
            label = (h.get("label") or "").strip()
            tip = (h.get("tip") or "").strip()
            if not label or re.match(r"^(PY_VAR|!?[a-z]*\d{3,}|\.)", label) or label.lower().startswith("py_var"):
                label = re.split(r"(?<=[.!?:])\s", tip)[0][:44].rstrip(".:") if tip else "Control"
            hot.append({"x": h["x"], "y": h["y"], "w": h["w"], "h": h["h"], "label": label, "tip": tip})
        if v["group"] not in groups:
            groups.append(v["group"])
        guide_id = None
        gt = SCREEN_GUIDE.get(sid)
        if gt:
            guide_id = "g-" + md.slug(gt)
        screens.append({"id": sid, "title": v["title"], "caption": v["caption"], "group": v["group"], "w": v["w"], "h": v["h"],
                        "src": "data:image/png;base64," + b64(os.path.join(HERE, "screens", v["file"])), "hot": hot, "guide": guide_id})

    wf = []
    for want, label, blurb, head, screen, lab in WORKFLOWS:
        wf.append({"want": want[0].upper() + want[1:], "label": label, "blurb": blurb, "guide": "g-" + md.slug(head), "screen": screen, "lab": lab})
    mods = [{"name": n, "deps": DEPS[n], "role": MODULE_ROLES[n], "lines": line_count(n)} for n in DEPS]
    data = {"topics": TOPICS, "modules": mods, "screens": screens, "screenGroups": groups, "workflows": wf}

    # validate workflow anchors exist
    ids = set(re.findall(r'<section class="sec" id="([^"]+)"', g_html))
    bad = [w["guide"] for w in wf if w["guide"] not in ids]
    if bad:
        print("WARNING workflow anchors not found:", bad)
    badscr = [s["guide"] for s in screens if s["guide"] and s["guide"] not in ids]
    if badscr:
        print("WARNING screen anchors not found:", badscr)

    tpl = read(os.path.join(HERE, "report_template.html"))
    n_tables = g_html.count("<table") + a_html.count("<table")
    stats = {"@@NSEC_G@@": str(g_html.count('<section class="sec"')), "@@NSEC_A@@": str(a_html.count('<section class="sec"')),
             "@@NTAB@@": str(n_tables), "@@NSCR@@": str(len(screens)), "@@NCTL@@": str(sum(len(s["hot"]) for s in screens))}
    page = tpl
    page = page.replace("@@CSS@@", read(os.path.join(HERE, "report.css")))
    page = page.replace("@@GUIDE@@", g_html).replace("@@ARCH@@", a_html)
    page = page.replace("@@LOGO@@", "data:image/png;base64," + b64(os.path.join(ROOT, "assets", "logo_128.png")))
    for k, v in stats.items():
        page = page.replace(k, v)
    js = "var DATA = " + json.dumps(data, ensure_ascii=False).replace("</", "<\\/") + ";\n"
    js += read(os.path.join(HERE, "planner_sim.js")).replace("</script", "<\\/script") + "\n"
    js += read(os.path.join(HERE, "planner_model.js")).replace("</script", "<\\/script") + "\n"
    js += read(os.path.join(HERE, "report.js")).replace("</script", "<\\/script")
    page = page.replace("@@JS@@", js)
    out = os.path.join(HERE, "Bloodspire_Optimizer_Report.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    print("wrote", out, "%.1f MB" % (os.path.getsize(out) / 1e6), "| guide sections", stats["@@NSEC_G@@"], "| arch sections", stats["@@NSEC_A@@"])


if __name__ == "__main__":
    main()
