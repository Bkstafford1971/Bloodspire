"""Matchup Simulator - how would the matchmaker pair everyone for a turn?

Pick a turn and the tool replays the game's own matchmaker (matchmaking.build_global_fight_card) on the teams that
were uploaded for that turn, then lays the result out: who fights whom, tier by tier, how far apart the two sides are
in experience, which managers meet most often, and which warriors are paired more than once. The matchmaker has a
random element, so run it again for a different draw; the real turn can pair differently from any single run.

It only READS the saves (it loads the uploads, builds the card in memory and fights nothing). To make sure of that the
saves folder is locked read-only for the whole process (readonly_guard.py) before the game code is loaded.

It needs the game folder (matchmaking.py, team.py, warrior.py ...), so it runs on the league host's PC.

Run:   python matchup_simulator.py                 the window
       python matchup_simulator.py --text 77       plain text report for turn 77 (no window)
       python matchup_simulator.py --list          the turns that have uploads
The Manager Hub starts it for you. Standard library only.
"""
import contextlib
import io
import os
import sys
import threading
import time
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from types import SimpleNamespace
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)                         # the ManagerTools folder
sys.path.insert(0, os.path.join(TOOLS, "ReplacementBuilder"))
sys.path.insert(0, TOOLS)
import tool_paths          # noqa: E402
import readonly_guard      # noqa: E402

# Fight types whose two sides both have a real competitive tier (peasants and monsters do not)
TIER_BAND_FIGHT_TYPES = {"standard", "challenge", "blood_challenge"}
# Blood challenges match a killer with their victim whatever the experience, so they stay out of the gap averages
GAP_FIGHT_TYPES = {"standard", "challenge"}
FIGHT_TYPE_ORDER = ["standard", "challenge", "blood_challenge", "monster", "peasant"]
FIGHT_TYPE_NAME = {"standard": "Standard", "challenge": "Challenge", "blood_challenge": "Blood challenge",
                   "monster": "Monster", "peasant": "Peasant"}
# (up to this average gap in fights, key, label)
GAP_LEVELS = [(1.5, "good", "Good"), (3.0, "warning", "Fair"), (5.0, "serious", "High"), (float("inf"), "critical", "Poor")]


# ===================================================================================================== game code
_engine = None


def engine():
    """Lock the saves read-only, then load the game's own modules. Raises RuntimeError with a plain message."""
    global _engine
    if _engine:
        return _engine
    game, saves = tool_paths.game_dir(), tool_paths.saves_dir()
    if not game:
        raise RuntimeError("The game folder was not found (matchmaking.py, team.py and warrior.py are needed).\n"
                           "This tool runs on the league host's PC.")
    if not saves:
        raise RuntimeError("The saves folder was not found.")
    readonly_guard.install(saves, os.path.join(game, "saves"))
    sys.path.insert(0, game)
    try:
        os.chdir(game)
        from team import Team
        from matchmaking import build_global_fight_card
        from warrior import get_warrior_tier, TIER_ORDER
        from file_protection import load_json_protected
    except Exception as e:
        raise RuntimeError("Could not load the game code from %s:\n%s" % (game, e))
    _engine = SimpleNamespace(Team=Team, build=build_global_fight_card, tier_of=get_warrior_tier,
                              tier_order=list(TIER_ORDER), load=load_json_protected,
                              league=os.path.join(saves, "league"), game=game, saves=saves)
    return _engine


def available_turns():
    """Turn numbers that have an upload folder, oldest first."""
    league = engine().league
    try:
        return sorted(int(d.split("_")[1]) for d in os.listdir(league)
                      if d.startswith("turn_") and os.path.isdir(os.path.join(league, d)) and d.split("_")[1].isdigit()
                      and any(f.startswith("upload_") and f.endswith(".json") for f in os.listdir(os.path.join(league, d))))
    except OSError:
        return []


def load_teams(turn):
    """(teams, skipped): every readable upload of the turn; `skipped` lists uploads that could not be loaded."""
    E = engine()
    folder = os.path.join(E.league, "turn_%04d" % turn)
    teams, skipped = [], []
    for fn in sorted(os.listdir(folder)):
        if not (fn.startswith("upload_") and fn.endswith(".json")):
            continue
        try:
            data = E.load(os.path.join(folder, fn))
            teams.append(E.Team.from_dict(data.get("team", data)))
        except Exception as e:                      # a tampered or damaged upload: the server would skip it too
            skipped.append("%s (%s)" % (fn, str(e).split(".")[0][:70]))
    return teams, skipped


def simulate(turn):
    """Run the matchmaker for `turn`. Returns a result dict (see summarize) or raises RuntimeError."""
    E = engine()
    teams, skipped = load_teams(turn)
    if not teams:
        raise RuntimeError("Turn %d has no uploads that could be loaded." % turn)
    try:
        with contextlib.redirect_stdout(io.StringIO()):          # the matchmaker prints a lot of debug lines
            fights = E.build(teams, teams, champion_state={})
    except Exception as e:
        raise RuntimeError("The matchmaker failed: %s" % e)
    res = summarize(turn, fights, E)
    res["skipped"] = skipped
    res["teams"] = len(teams)
    return res


# ============================================================================================ analysis (plain data)
def gap_status(avg):
    for limit, key, label in GAP_LEVELS:
        if avg <= limit:
            return key, label
    return GAP_LEVELS[-1][1], GAP_LEVELS[-1][2]


def row_of(f, E):
    """One fight as plain data, so the window and the export never touch game objects."""
    pw, ow = f.player_warrior, f.opponent
    return {"type": f.fight_type,
            "a_manager": f.player_team.manager_name, "a_name": pw.name, "a_record": "%d-%d" % (pw.wins, pw.losses),
            "a_fights": pw.total_fights, "a_tier": E.tier_of(pw),
            "b_manager": f.opponent_manager, "b_name": ow.name, "b_record": "%d-%d" % (ow.wins, ow.losses),
            "b_fights": ow.total_fights, "b_tier": E.tier_of(ow),
            "gap": abs(pw.total_fights - ow.total_fights)}


def section(label, rows):
    gaps = [r["gap"] for r in rows if r["type"] in GAP_FIGHT_TYPES]
    s = {"label": label, "rows": rows}
    if gaps:
        s["avg_gap"], s["max_gap"] = sum(gaps) / len(gaps), max(gaps)
        s["status"], s["status_label"] = gap_status(s["avg_gap"])
    return s


def summarize(turn, fights, E):
    rows = [row_of(f, E) for f in fights]
    low_to_high = list(reversed(E.tier_order))          # tier_order is highest first
    comp = [r for r in rows if r["type"] in TIER_BAND_FIGHT_TYPES]
    sections, used = [], set()
    for i, tier in enumerate(low_to_high):
        same = [r for r in comp if (r["a_tier"], r["b_tier"]) == (tier, tier)]
        if same:
            sections.append(section("%s matchups" % tier.title(), same))
            used.update(id(r) for r in same)
        if i + 1 < len(low_to_high):
            nxt = low_to_high[i + 1]
            cross = [r for r in comp if {r["a_tier"], r["b_tier"]} == {tier, nxt}]
            if cross:
                sections.append(section("%s / %s matchups" % (tier.title(), nxt.title()), cross))
                used.update(id(r) for r in cross)
    left = [r for r in comp if id(r) not in used]
    if left:                                            # nothing is silently dropped
        sections.append(section("Other / non-adjacent matchups", left))
    flat = []
    for ftype, label in (("peasant", "Peasant fights"), ("monster", "Monster fights")):
        part = [r for r in rows if r["type"] == ftype]
        if part:
            flat.append({"label": label, "rows": part})
    mgr, rep = Counter(), Counter()
    for r in rows:
        if r["b_manager"] != "The Arena":
            mgr[tuple(sorted((r["a_manager"], r["b_manager"])))] += 1
        rep[tuple(sorted((r["a_name"], r["b_name"])))] += 1
    return {"turn": turn, "rows": rows, "sections": sections, "flat": flat,
            "types": dict(Counter(r["type"] for r in rows)),
            "managers": sorted(mgr.items(), key=lambda kv: (-kv[1], kv[0])),
            "repeats": sorted(((k, v) for k, v in rep.items() if v > 1), key=lambda kv: (-kv[1], kv[0]))}


def text_report(res):
    out = ["Matchup simulation, turn %d: %d fights from %d teams" % (res["turn"], len(res["rows"]), res["teams"])]
    if res["skipped"]:
        out.append("  skipped uploads: " + "; ".join(res["skipped"]))
    out.append("  " + ", ".join("%s %d" % (FIGHT_TYPE_NAME.get(t, t), res["types"][t])
                                for t in FIGHT_TYPE_ORDER if t in res["types"]))
    out.append("")
    for s in res["sections"] + res["flat"]:
        tail = "  avg gap %.1f (%s), worst %d" % (s["avg_gap"], s["status_label"], s["max_gap"]) if "avg_gap" in s else ""
        out.append("%s: %d fights%s" % (s["label"], len(s["rows"]), tail))
    out.append("")
    out.append("Most frequent manager pairs: " + "; ".join("%s vs %s x%d" % (a, b, n) for (a, b), n in res["managers"][:5]))
    out.append("Warriors paired more than once: %d" % len(res["repeats"]))
    return "\n".join(out)


# ===================================================================================== Excel export (stdlib only)
def _cell(ref, v, style=0):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return '<c r="%s" s="%d"><v>%s</v></c>' % (ref, style, v)
    return '<c r="%s" s="%d" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (ref, style, escape(str(v)))


def _colname(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def write_xlsx(path, sheets):
    """sheets = [(name, [header row, data rows...], [column widths])]. A plain .xlsx with a bold header row."""
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/'
              'spreadsheetml/2006/main"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/>'
              '<color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/>'
              '</fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF366092"/>'
              '</patternFill></fill></fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2">'
              '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" '
              'xfId="0" applyFont="1" applyFill="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" '
              'builtinId="0"/></cellStyles></styleSheet>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/'
                   'vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="'
                   'application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>' +
                   "".join('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                           'spreadsheetml.worksheet+xml"/>' % (i + 1) for i in range(len(sheets))) + "</Types>")
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.'
                   'openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                   'officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.'
                   'openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/'
                   'relationships"><sheets>' + "".join('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (escape(n[:31]), i + 1, i + 1)
                                                      for i, (n, _r, _w) in enumerate(sheets)) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="'
                   'http://schemas.openxmlformats.org/package/2006/relationships">' +
                   "".join('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                           'worksheet" Target="worksheets/sheet%d.xml"/>' % (i + 1, i + 1) for i in range(len(sheets))) +
                   '<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
                   'Target="styles.xml"/></Relationships>' % (len(sheets) + 1))
        z.writestr("xl/styles.xml", styles)
        for i, (_name, rows, widths) in enumerate(sheets):
            body = "".join('<row r="%d">%s</row>' % (r + 1, "".join(_cell("%s%d" % (_colname(c), r + 1), v, 1 if r == 0 else 0)
                                                                 for c, v in enumerate(row))) for r, row in enumerate(rows))
            cols = "".join('<col min="%d" max="%d" width="%s" customWidth="1"/>' % (c + 1, c + 1, w) for c, w in enumerate(widths))
            z.writestr("xl/worksheets/sheet%d.xml" % (i + 1),
                       '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/'
                       'spreadsheetml/2006/main">%s<sheetData>%s</sheetData></worksheet>' % ("<cols>%s</cols>" % cols if cols else "", body))


def export_sheets(res):
    summary = [["Fight type", "Count"]] + [[FIGHT_TYPE_NAME.get(t, t), res["types"][t]] for t in FIGHT_TYPE_ORDER if t in res["types"]]
    summary += [["TOTAL", len(res["rows"])], [], ["Turn", res["turn"]], ["Generated", datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
                [], ["Tier section", "Fights", "Average gap", "Worst gap", "Rating"]]
    for s in res["sections"]:
        summary.append([s["label"], len(s["rows"]), round(s.get("avg_gap", 0), 2) if "avg_gap" in s else "",
                        s.get("max_gap", ""), s.get("status_label", "")])
    fights = [["Section", "Fight type", "A manager", "A warrior", "A record", "A fights", "A tier",
               "B manager", "B warrior", "B record", "B fights", "B tier", "Experience gap"]]
    for s in res["sections"] + res["flat"]:
        for r in s["rows"]:
            fights.append([s["label"], FIGHT_TYPE_NAME.get(r["type"], r["type"]), r["a_manager"], r["a_name"], r["a_record"],
                           r["a_fights"], r["a_tier"], r["b_manager"], r["b_name"], r["b_record"], r["b_fights"], r["b_tier"], r["gap"]])
    return [("Summary", summary, [26, 10, 14, 12, 10]),
            ("Manager Matchups", [["Manager 1", "Manager 2", "Matchups"]] + [[a, b, n] for (a, b), n in res["managers"]], [22, 22, 12]),
            ("Repeated Matchups", [["Warrior 1", "Warrior 2", "Times"]] + [[a, b, n] for (a, b), n in res["repeats"]], [26, 26, 10]),
            ("All Fights", fights, [28, 16, 18, 22, 9, 9, 11, 18, 22, 9, 9, 11, 14])]


# ===================================================================================================== the window
def run_gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    import rb_theme as T

    try:
        engine()
        turns = available_turns()
    except RuntimeError as e:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Matchup Simulator", str(e))
        return 2

    root = tk.Tk()
    root.title("Bloodspire Matchup Simulator")
    T.apply(root)
    T.set_window_icon(root)
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    w, h = min(1300, sw - 24), min(860, sh - 100)
    root.geometry("%dx%d+%d+0" % (w, h, max(0, (sw - w) // 2)))
    root.minsize(1000, 600)
    T.Masthead(root, "Matchup Simulator").pack(fill="x")

    state = {"res": None, "busy": False, "box": None, "jump": {}}
    STATUS_FG = {"good": "#8FC27A", "warning": T.BRASS, "serious": "#E0914F", "critical": T.BLOOD_TXT}
    ROW_TINT = {"good": None, "warning": "#33290F", "serious": "#3A2210", "critical": T.BAD_BG}

    # ---- control bar ----------------------------------------------------------------------------------
    bar = ttk.Frame(root)
    bar.pack(fill="x", padx=14, pady=(10, 6))
    ttk.Label(bar, text="Turn").pack(side="left")
    turn_var = tk.StringVar(value=str(turns[-1]) if turns else "")
    ttk.Combobox(bar, textvariable=turn_var, values=[str(t) for t in reversed(turns)], state="readonly", width=7).pack(side="left", padx=(8, 12))
    run_btn = ttk.Button(bar, text="Run simulation", style="Accent.TButton")
    run_btn.pack(side="left")
    export_btn = ttk.Button(bar, text="Export to Excel", state="disabled")
    export_btn.pack(side="left", padx=(10, 0))
    ttk.Label(bar, text="Jump to").pack(side="left", padx=(24, 6))
    jump_var = tk.StringVar()
    jump_cb = ttk.Combobox(bar, textvariable=jump_var, values=[], state="disabled", width=34)
    jump_cb.pack(side="left")
    status = ttk.Label(bar, text="Pick a turn and press Run. Each run is a fresh draw.", foreground=T.DUST)
    status.pack(side="left", padx=16)

    # ---- one long scrolling page, like the original ----------------------------------------------------
    holder = ttk.Frame(root)
    holder.pack(fill="both", expand=True, padx=(14, 4), pady=(0, 4))
    page = tk.Canvas(holder, bg=T.PIT, highlightthickness=0)
    vsb = ttk.Scrollbar(holder, orient="vertical", command=page.yview)
    page.configure(yscrollcommand=vsb.set)
    vsb.pack(side="right", fill="y")
    page.pack(side="left", fill="both", expand=True)
    body = tk.Frame(page, bg=T.PIT)
    win = page.create_window((0, 0), window=body, anchor="nw")
    body.bind("<Configure>", lambda _e: page.configure(scrollregion=page.bbox("all")))
    page.bind("<Configure>", lambda e: page.itemconfigure(win, width=e.width))

    def wheel(e):
        under = root.winfo_containing(e.x_root, e.y_root)
        if under is not None and under.winfo_class() == "Treeview" and under.yview() != (0.0, 1.0):
            return                                          # a table with its own scrollbar keeps the wheel
        page.yview_scroll(int(-e.delta / 120) * 3, "units")

    root.bind_all("<MouseWheel>", wheel)

    ttk.Label(root, text="A simulation: the matchmaker has a random element, so the real turn can pair differently. "
                         "Read-only: nothing here changes the saves.", foreground=T.DUST).pack(anchor="w", padx=16, pady=(0, 8))

    def heading(text):
        tk.Label(body, text=text, font=("Georgia", 15, "bold"), bg=T.PIT, fg=T.BRASS).pack(anchor="w", padx=4, pady=(22, 0))
        tk.Frame(body, bg=T.EDGE, height=1).pack(fill="x", padx=4, pady=(3, 6))

    def note(text):
        tk.Label(body, text=text, bg=T.PIT, fg=T.DUST, justify="left", anchor="w", wraplength=1150,
                 font=(T.FONT_UI, 9)).pack(anchor="w", padx=4, pady=(0, 8))

    def table(parent, columns, headings, widths, anchors, rows, max_height=None, tags=None, stretch=()):
        fr = tk.Frame(parent, bg=T.PIT)
        height = len(rows) if max_height is None else min(len(rows), max_height)
        tv = ttk.Treeview(fr, columns=columns, show="headings", height=max(1, height), style="Tight.Treeview", selectmode="browse")
        for c, hd, wd, an in zip(columns, headings, widths, anchors):
            tv.heading(c, text=hd)
            tv.column(c, width=wd, anchor=an, stretch=c in stretch)
        tv.tag_configure("warning", background=ROW_TINT["warning"])
        tv.tag_configure("serious", background=ROW_TINT["serious"])
        tv.tag_configure("critical", background=ROW_TINT["critical"])
        tv.tag_configure("blood", foreground=T.BLOOD_TXT)
        tv.tag_configure("challenge", foreground=T.BRASS)
        for i, vals in enumerate(rows):
            tv.insert("", "end", values=vals, tags=(tags[i],) if tags and tags[i] else ())
        tv.pack(side="left", fill="both", expand=True)
        if max_height is not None and len(rows) > max_height:
            sb = ttk.Scrollbar(fr, orient="vertical", command=tv.yview)
            tv.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
        fr.pack(fill="x", padx=4)
        return tv

    def stat_cards(res):
        row = tk.Frame(body, bg=T.PIT)
        row.pack(fill="x", padx=4, pady=(8, 0))
        cards = [("Total fights", len(res["rows"]))] + [(FIGHT_TYPE_NAME.get(t, t), res["types"][t]) for t in FIGHT_TYPE_ORDER if t in res["types"]]
        for cap, n in cards:
            f = tk.Frame(row, bg=T.SLAB, highlightthickness=1, highlightbackground=T.EDGE)
            f.pack(side="left", fill="x", expand=True, padx=(0, 8))
            tk.Label(f, text=str(n), font=("Georgia", 26, "bold"), bg=T.SLAB, fg=T.BRASS).pack(pady=(8, 0))
            tk.Label(f, text=cap.upper(), font=(T.FONT_UI, 8, "bold"), bg=T.SLAB, fg=T.DUST).pack(pady=(0, 8))

    def gap_meters(res):
        secs = [s for s in res["sections"] if "avg_gap" in s]
        if not secs:
            note("No standard or challenge matchups with gap data this turn.")
            return
        scale = max(8.0, max(s["avg_gap"] for s in secs))        # a floor so a fair turn does not max out every bar
        cv = tk.Canvas(body, bg=T.PIT, highlightthickness=0, height=len(secs) * 30 + 6)
        cv.pack(fill="x", padx=4)

        def draw(_e=None):
            cv.delete("all")
            W = max(cv.winfo_width(), 700)
            left, right = 250, 130
            for i, s in enumerate(secs):
                y = 4 + i * 30
                col = STATUS_FG[s["status"]]
                cv.create_text(6, y + 11, anchor="w", fill=T.BONE, font=(T.FONT_UI, 10, "bold"), text=s["label"].replace(" matchups", ""))
                cv.create_rectangle(left, y, W - right, y + 22, fill=T.SLAB, outline=T.EDGE)
                cv.create_rectangle(left, y, left + (W - right - left) * min(1.0, s["avg_gap"] / scale), y + 22, fill=col, outline="")
                cv.create_text(W - right + 12, y + 11, anchor="w", fill=col, font=(T.FONT_UI, 10, "bold"),
                               text="%.1f   %s" % (s["avg_gap"], s["status_label"]))

        cv.bind("<Configure>", draw)

    def tier_block(s, flat):
        outer = tk.Frame(body, bg=T.PIT)
        outer.pack(fill="x", padx=4, pady=(0, 14))
        hdr = tk.Frame(outer, bg=T.STONE if not flat else T.SLAB, highlightthickness=1, highlightbackground=T.EDGE)
        hdr.pack(fill="x")
        has_gap = "avg_gap" in s
        tk.Label(hdr, text=s["label"], font=("Georgia", 12, "bold"), bg=hdr["bg"], fg=T.DUST if flat else T.BONE).pack(side="left", padx=(10, 8), pady=6)
        tk.Label(hdr, text="(%d fight%s%s)" % (len(s["rows"]), "" if len(s["rows"]) == 1 else "s",
                                               ", avg gap %.1f" % s["avg_gap"] if has_gap else ""),
                 bg=hdr["bg"], fg=T.DUST, font=(T.FONT_UI, 9)).pack(side="left")
        if has_gap:
            tk.Label(hdr, text=" %s " % s["status_label"].upper(), bg=ROW_TINT[s["status"]] or T.GOOD_BG, fg=STATUS_FG[s["status"]],
                     font=(T.FONT_UI, 8, "bold")).pack(side="right", padx=10)
        cols = ["n", "type", "am", "aw", "ar", "at", "bm", "bw", "br", "bt"] + (["gap"] if has_gap else [])
        heads = ["#", "Type", "Player manager", "Player warrior", "Record", "Tier", "Opponent manager", "Opponent warrior", "Record", "Tier"] + (["Gap"] if has_gap else [])
        widths = [38, 110, 150, 190, 62, 78, 150, 190, 62, 78] + ([48] if has_gap else [])
        anchors = ["e", "w", "w", "w", "center", "w", "w", "w", "center", "w"] + (["e"] if has_gap else [])
        rows, tags = [], []
        for i, r in enumerate(s["rows"], 1):
            rows.append([i, FIGHT_TYPE_NAME.get(r["type"], r["type"]), r["a_manager"], r["a_name"], r["a_record"], r["a_tier"].title(),
                         r["b_manager"], r["b_name"], r["b_record"], r["b_tier"].title()] + ([r["gap"]] if has_gap else []))
            level = gap_status(r["gap"])[0] if has_gap and r["type"] in GAP_FIGHT_TYPES else None
            tags.append(level if level in ("warning", "serious", "critical") else ("blood" if r["type"] == "blood_challenge" else None))
        table(outer, cols, heads, widths, anchors, rows, tags=tags, stretch=("aw", "bw"))
        state["jump"][s["label"]] = outer

    def fill(res):
        state["res"], state["jump"] = res, {}
        for ch in body.winfo_children():
            ch.destroy()
        banner = tk.Frame(body, bg=T.SLAB, highlightthickness=1, highlightbackground=T.EDGE)
        banner.pack(fill="x", padx=4, pady=(6, 0))
        tk.Frame(banner, bg=T.BRASS, width=5).pack(side="left", fill="y")
        tk.Label(banner, text="Turn %d matchup simulation" % res["turn"], font=("Georgia", 15, "bold"), bg=T.SLAB, fg=T.BONE).pack(side="left", padx=12, pady=10)
        tk.Label(banner, text="%d fights from %d teams" % (len(res["rows"]), res["teams"]), bg=T.SLAB, fg=T.DUST).pack(side="left")
        if res.get("skipped"):
            tk.Label(body, text="Skipped %d upload(s) that could not be loaded: %s" % (len(res["skipped"]), "; ".join(res["skipped"])),
                     bg=T.PIT, fg=T.BLOOD_TXT, wraplength=1150, justify="left").pack(anchor="w", padx=6, pady=(6, 0))
        stat_cards(res)
        heading("Manager vs manager matchups")
        table(body, ("m1", "m2", "n"), ("Manager 1", "Manager 2", "Matchups"), (260, 260, 110), ("w", "w", "e"),
              [(a, b, n) for (a, b), n in res["managers"]] or [("(none)", "", "")], max_height=8, stretch=("m2",))
        heading("Repeated warrior matchups")
        if res["repeats"]:
            table(body, ("w1", "w2", "n"), ("Warrior 1", "Warrior 2", "Times matched"), (260, 260, 110), ("w", "w", "e"),
                  [(a, b, n) for (a, b), n in res["repeats"]], max_height=8, stretch=("w2",))
        else:
            note("No warrior is paired with the same opponent more than once this turn.")
        heading("Experience gap by tier")
        note("Average difference in total fights between matched warriors, per tier section below. Lower is better: it means warriors are matched "
             "with peers of similar experience, not just similar tier. Blood challenge fights are left out of this average. They are "
             "vengeance-driven with no tier or experience limit, so they would skew the number unfairly.")
        gap_meters(res)
        heading("Matchups by tier")
        note("Standard, challenge and blood challenge fights, lowest tier to highest, with the cross-tier matchups between each same-tier section. "
             "The Gap column is each pair's difference in fight count: amber, orange and red rows are the wider gaps (blood challenges are not "
             "counted in a section's average, and show in red text). Peasant and monster fights have no competitive tier, so they are listed "
             "separately at the end.")
        for s in res["sections"]:
            tier_block(s, False)
        for s in res["flat"]:
            tier_block(s, True)
        names = [s["label"] for s in res["sections"] + res["flat"]]
        jump_cb.config(values=names, state="readonly")
        jump_var.set("")
        status.config(text="Turn %d: %d fights from %d teams." % (res["turn"], len(res["rows"]), res["teams"]), foreground=T.BONE)
        export_btn.config(state="normal")
        root.update_idletasks()
        page.yview_moveto(0)

    def jump(_e=None):
        target = state["jump"].get(jump_var.get())
        if target is not None:
            root.update_idletasks()
            page.yview_moveto(max(0.0, (target.winfo_y() - 6) / max(1, body.winfo_height())))

    jump_cb.bind("<<ComboboxSelected>>", jump)

    def poll():
        box = state["box"]
        if box and "done" in box:
            state["busy"] = False
            run_btn.config(state="normal")
            state["box"] = None
            if "error" in box:
                status.config(text=box["error"], foreground=T.BLOOD_TXT)
            else:
                fill(box["result"])
            return
        root.after(150, poll)

    def run():
        if state["busy"] or not turn_var.get():
            return
        state["busy"] = True
        run_btn.config(state="disabled")
        status.config(text="Running the matchmaker...", foreground=T.BONE)
        box = {}
        state["box"] = box

        def work(turn=int(turn_var.get())):
            try:
                box["result"] = simulate(turn)
            except Exception as e:
                box["error"] = str(e).strip().splitlines()[0] if str(e).strip() else repr(e)
            box["done"] = True

        threading.Thread(target=work, daemon=True).start()
        root.after(150, poll)

    def export():
        res = state["res"]
        if not res:
            return
        path = filedialog.asksaveasfilename(parent=root, title="Save the matchup simulation", defaultextension=".xlsx",
                                            initialfile="matchup_simulation_turn%d_%s.xlsx" % (res["turn"], time.strftime("%Y%m%d_%H%M%S")),
                                            filetypes=[("Excel workbook", "*.xlsx")])
        if not path:
            return
        try:
            write_xlsx(path, export_sheets(res))
        except OSError as e:
            messagebox.showerror("Export", "Could not save the file:\n%s" % e, parent=root)
            return
        status.config(text="Saved %s" % path, foreground=T.BONE)

    run_btn.config(command=run)
    export_btn.config(command=export)
    if not turns:
        status.config(text="No turn has any uploads yet.", foreground=T.BLOOD_TXT)
        run_btn.config(state="disabled")
    root.mainloop()
    return 0


def main(argv):
    if argv[:1] == ["--list"]:
        try:
            print(", ".join(str(t) for t in available_turns()))
        except RuntimeError as e:
            print(e)
            return 2
        return 0
    if argv[:1] == ["--text"]:
        try:
            turn = int(argv[1])
            print(text_report(simulate(turn)))
        except (IndexError, ValueError):
            print("usage: matchup_simulator.py --text TURN")
            return 2
        except RuntimeError as e:
            print(e)
            return 2
        return 0
    return run_gui()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
