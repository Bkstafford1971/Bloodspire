"""Bloodspire Rival Dossier.

Pick a rival manager and see everything the saves show about them: roster, styles, gear, challenge habits, who
avoids whom, recent form, and which of their warriors can challenge one of yours next turn (with simulated odds).

Run:  python rival_dossier.py        (or double-click RUN_RivalDossier.bat)
Settings (saves folder, game folder, your manager) come from the Manager Hub when launched there (BS_* variables),
otherwise from settings.json next to this file.
"""
import json
import multiprocessing as mp
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from concurrent.futures import ProcessPoolExecutor, as_completed
from tkinter import filedialog, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import oi_profiles as P  # noqa: E402  (also puts ChallengeFinder on sys.path)
import sa_engine as E  # noqa: E402
import oi_help  # noqa: E402
import cf_core as core  # noqa: E402
import cf_pick  # noqa: E402
import cf_theme as theme  # noqa: E402

SETTINGS = os.path.join(HERE, "settings.json")
ARENA_MATCH = "Same arena as my warrior"
ARENA_CHOICES = [ARENA_MATCH, "All arenas"] + list(core.ARENA_LABEL.values())
ALL_ID = "__all__"
ALL_LABEL = "(All managers)"
TREND_WINDOWS = ["One turn at a time", "Last 5 turns (rolling)"]
TREND_RANGES = ["All turns", "Last 15 turns", "Custom range"]
SORTS = ["Name", "Recent win %", "Lifetime win %", "Living warriors", "Challenges issued", "Most idle"]


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    for key, var in (("saves_dir", "BS_SAVES_DIR"), ("engine_dir", "BS_ENGINE_DIR"), ("my_manager", "BS_MANAGER")):
        if os.environ.get(var):
            s[key] = os.environ[var]
    s.setdefault("sims", 30)
    s.setdefault("workers", max(1, (os.cpu_count() or 4) - 2))
    # A blank or missing folder (e.g. a path from another PC) falls back to the auto-detected one.
    import tool_paths
    s["saves_dir"] = tool_paths.resolve(s.get("saves_dir"), tool_paths.saves_dir)
    s["engine_dir"] = tool_paths.resolve(s.get("engine_dir"), lambda: tool_paths.game_dir() or core.find_engine_dir(os.path.dirname(HERE)))
    return s


def save_settings(d):
    try:
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2)
    except OSError:
        pass


def pct(a, b):
    return f"{100.0 * a / (a + b):.0f}%" if a + b else "-"


def sort_key(v):
    """Sort key for a table cell: numbers and percentages by value, W-L-K by wins then losses, text A-Z.
    Returns None for an empty cell ('' or '-'), which always sorts last."""
    t = str(v).strip()
    if t in ("", "-"):
        return None
    try:
        return (0, (float(t.rstrip("%").replace("+", "")),))
    except ValueError:
        pass
    if re.fullmatch(r"\d+(?:-\d+)+", t):
        return (0, tuple(int(x) for x in t.split("-")))
    return (1, t.casefold())


def make_tree(parent, cols, height=12, tips=None):
    """cols: [(key, heading, width, anchor)] -> (frame, tree) with a vertical scrollbar.
    tips: {column key: explanation} shown when the mouse rests on a column heading.
    Click a column heading to sort by it (numbers highest first, text A-Z); click again to reverse."""
    fr = ttk.Frame(parent)
    tv = ttk.Treeview(fr, columns=[c[0] for c in cols], show="headings", height=height)
    tv._heads = {c[0]: c[1] for c in cols}
    tv._sort = None
    tv._pinned = set()
    for key, head, w, anc in cols:
        tv.heading(key, text=head, command=lambda k=key, t=tv: toggle_sort(t, k))
        tv.column(key, width=w, anchor=anc, stretch=(anc == "w"))
    sb = ttk.Scrollbar(fr, orient="vertical", command=tv.yview)
    tv.configure(yscrollcommand=sb.set)
    tv.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    tv.resort = lambda t=tv: apply_sort(t)
    oi_help.heading_tips(tv, tips)
    return fr, tv


def toggle_sort(tv, col):
    if tv._sort and tv._sort[0] == col:
        tv._sort = (col, not tv._sort[1])
    else:
        keys = [sort_key(tv.set(i, col)) for i in tv.get_children() if i not in tv._pinned]
        first = next((k for k in keys if k is not None), None)
        tv._sort = (col, bool(first and first[0] == 0))      # numeric columns start highest-first
    apply_sort(tv)


def clear_sort(tv):
    tv._sort = None
    for k, head in tv._heads.items():
        tv.heading(k, text=head)


def apply_sort(tv):
    """Re-apply the chosen sort (if any) and mark the sorted heading with an arrow."""
    for k, head in tv._heads.items():
        tv.heading(k, text=head)
    if not tv._sort:
        return
    col, desc = tv._sort
    tv.heading(col, text=tv._heads[col] + ("  \u25BC" if desc else "  \u25B2"))
    ids = [i for i in tv.get_children() if i not in tv._pinned]
    pinned = [i for i in tv.get_children() if i in tv._pinned]
    keyed = [(i, sort_key(tv.set(i, col))) for i in ids]
    have = sorted((x for x in keyed if x[1] is not None), key=lambda x: x[1], reverse=desc)
    missing = [x for x in keyed if x[1] is None]
    for pos, i in enumerate(pinned + [x[0] for x in have] + [x[0] for x in missing]):
        tv.move(i, "", pos)


def fill(tv, rows):
    tv.delete(*tv.get_children())
    for r in rows:
        tv.insert("", "end", values=r)
    tv.resort()


def bars(canvas, items, colour):
    """Horizontal bar chart of [(label, count)] on a canvas."""
    canvas.delete("all")
    if not items:
        canvas.create_text(8, 10, anchor="w", text="(none)", fill=theme.DUST)
        return
    top = max(n for _, n in items) or 1
    w = max(canvas.winfo_width(), 300)
    for i, (label, n) in enumerate(items):
        y = 6 + i * 20
        canvas.create_text(4, y + 8, anchor="w", text=str(label)[:22], fill=theme.BONE, font="CFBody")
        x0 = 160
        x1 = x0 + (w - x0 - 50) * n / top
        canvas.create_rectangle(x0, y + 2, max(x0 + 2, x1), y + 14, fill=colour, outline="")
        canvas.create_text(max(x0 + 2, x1) + 6, y + 8, anchor="w", text=str(n), fill=theme.DUST, font="CFBody")
    canvas.configure(height=12 + 20 * len(items))


class App(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=8)
        self.pack(fill="both", expand=True)
        self.s = load_settings()
        self.world = None
        self.profiles = {}
        self.W = None
        self.cur = None            # current ManagerProfile (None while '(All managers)' is selected)
        self.all_mode = True       # '(All managers)' row selected
        self.q = queue.Queue()
        self.running = False
        self.arena_cache = {}
        self.cp_entries = []
        self._build()
        self.after(100, self.reload)

    # ------------------------------------------------------------------ layout
    def _build(self):
        top = ttk.Frame(self)
        top.pack(fill="x")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="Saves folder").grid(row=0, column=0, sticky="w")
        self.saves_var = tk.StringVar(value=self.s["saves_dir"])
        ttk.Entry(top, textvariable=self.saves_var).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(top, text="Browse", command=lambda: self._browse(self.saves_var)).grid(row=0, column=2)
        ttk.Label(top, text="Game folder").grid(row=1, column=0, sticky="w")
        self.engine_var = tk.StringVar(value=self.s["engine_dir"])
        ttk.Entry(top, textvariable=self.engine_var).grid(row=1, column=1, sticky="ew", padx=6, pady=2)
        ttk.Button(top, text="Browse", command=lambda: self._browse(self.engine_var)).grid(row=1, column=2)
        ttk.Button(top, text="Reload", command=self.reload).grid(row=0, column=3, rowspan=2, padx=(8, 0))
        ttk.Label(top, text="My manager").grid(row=2, column=0, sticky="w")
        self.me_var = tk.StringVar(value=self.s.get("my_manager", ""))
        self.me_cb = ttk.Combobox(top, textvariable=self.me_var, state="readonly", width=30)
        self.me_cb.grid(row=2, column=1, sticky="w", padx=6)
        self.me_cb.bind("<<ComboboxSelected>>", lambda _e: self._me_changed())
        cf_pick.type_ahead(self.me_cb)
        self.status = ttk.Label(top, text="", foreground=theme.DUST)
        self.status.grid(row=2, column=1, columnspan=3, sticky="e")

        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, pady=(8, 0))
        left = ttk.Frame(body, padding=(0, 0, 6, 0))
        body.add(left, weight=1)
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *_: self._refresh_list())
        ttk.Entry(left, textvariable=self.search).pack(fill="x")
        row = ttk.Frame(left)
        row.pack(fill="x", pady=4)
        self.sort_var = tk.StringVar(value=SORTS[0])
        cb = ttk.Combobox(row, textvariable=self.sort_var, values=SORTS, state="readonly", width=18)
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda _e: (clear_sort(self.mgr_tree), self._refresh_list()))
        self.sort_cb = cb
        self.ai_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(row, text="Show AI", variable=self.ai_var, command=self._refresh_list).pack(side="left", padx=8)
        fr, self.mgr_tree = make_tree(left, [("m", "Manager", 118, "w"), ("w", "Warr.", 42, "e"), ("r", "Recent", 62, "e")],
                                      height=24, tips=oi_help.MANAGER_LIST_TIPS)
        fr.pack(fill="both", expand=True)
        self.mgr_tree.bind("<<TreeviewSelect>>", lambda _e: self._select())

        right = ttk.Frame(body)
        body.add(right, weight=4)
        self.title = ttk.Label(right, text="Pick a manager", font="CFSerif")
        self.title.pack(anchor="w")
        self.flags = ttk.Label(right, text="", foreground=theme.BRASS, wraplength=820, justify="left")
        self.flags.pack(anchor="w", pady=(0, 4))
        self.nb = ttk.Notebook(right)
        self.nb.pack(fill="both", expand=True)
        self._tab_overview()
        self._tab_roster()
        self._tab_habits()
        self._tab_avoid()
        self._tab_trend()
        self._tab_threats()
        self._tab_counter()
        oi_help.glossary_tab(self.nb, oi_help.DOSSIER_GLOSSARY)
        self._add_tips()

    def _add_tips(self):
        T = oi_help.tip
        T(self.me_cb, "Your manager. Used to flag who avoids you, who challenges you, and to fill the Threats and "
                      "Counter-pick tabs. Pick your own name here.")
        T(self.sort_cb, "How to order the manager list on the left.")
        T(self.trend_team_cb, "Chart all of the manager's teams together, or just one team.")
        T(self.trend_win_cb, "One turn at a time shows each turn's result. Last 5 turns (rolling) adds up that turn "
                             "and the 4 before it, which smooths out luck and matches the newsletter's 'last 5 "
                             "turns' standings.")
        T(self.trend_range_cb, "Which turns to draw: all of them, the most recent 15, or a range you type in.")
        T(self.trend_from_sb, "First turn to show (Custom range only).")
        T(self.trend_to_sb, "Last turn to show (Custom range only).")
        T(self.arena_cb, "Which arena's warriors to show. 'Same arena as my warrior' follows the warrior you pick on "
                         "the Threats tab, so you only see warriors you could actually fight.")
        T(self.team_cb, "One of your teams.")
        T(self.war_cb, "The warrior of yours to compare against. Its arena decides who it can fight.")
        T(self.sims_sb, "Fights simulated per matchup. 30 or more gives steadier odds; very small numbers jump around.")
        T(self.run_btn, "Simulate every matchup in the list with the game's real combat engine.")
        T(self.cp_btn, "Open the Strategy Advisor on your selected warrior against the selected opponent and start "
                       "searching for the best strategy changes.")

    def _browse(self, var):
        p = filedialog.askdirectory(initialdir=var.get() or HERE)
        if p:
            var.set(os.path.normpath(p))

    # ------------------------------------------------------------------ tabs
    def _tab_overview(self):
        f = oi_help.scroll_page(self.nb, "Overview", padding=10)
        grid = ttk.Frame(f)
        grid.pack(anchor="w")
        self.fact_vals = {}
        for r, (key, label, text) in enumerate(oi_help.FACTS):
            lb = ttk.Label(grid, text=label, foreground=theme.DUST, width=18)
            lb.grid(row=r, column=0, sticky="w")
            val = ttk.Label(grid, text="", font="CFMono")
            val.grid(row=r, column=1, sticky="w")
            oi_help.tip(lb, text)
            oi_help.tip(val, text)
            self.fact_vals[key] = val
        self.charts = {}
        for key, head in (("style", "Default styles (the 'Always' row)"), ("weapon", "Primary weapons"),
                          ("armor", "Armor")):
            hl = ttk.Label(f, text=head, font="CFBold", foreground=theme.BRASS)
            hl.pack(anchor="w", pady=(10, 2))
            oi_help.tip(hl, oi_help.CHART_TIPS[key])
            c = tk.Canvas(f, height=20, bg=theme.PIT, highlightthickness=0)
            c.pack(fill="x")
            self.charts[key] = c

    def _tab_roster(self):
        f = oi_help.scroll_page(self.nb, "Roster", padding=6)
        cols = [("n", "Warrior", 150, "w"), ("mg", "Manager", 110, "w"), ("t", "Team", 130, "w"), ("a", "Arena", 60, "w"), ("r", "Race", 80, "w"),
                ("ti", "Tier", 80, "w"), ("rec", "Rec", 45, "e"), ("wlk", "W-L-K", 80, "e"), ("p", "Win %", 50, "e"),
                ("wp", "Weapon", 110, "w"), ("ar", "Armor", 90, "w"), ("st", "Default style", 120, "w")]
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(0, 4))
        ttk.Label(bar, text="Show arena").pack(side="left")
        self.arena_var = tk.StringVar(value=self.s.get("roster_arena", ARENA_MATCH))
        if self.arena_var.get() not in ARENA_CHOICES:
            self.arena_var.set(ARENA_MATCH)
        cb = ttk.Combobox(bar, textvariable=self.arena_var, values=ARENA_CHOICES, state="readonly", width=27)
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda _e: self._arena_changed())
        self.arena_cb = cb
        self.roster_note = ttk.Label(bar, text="", foreground=theme.DUST)
        self.roster_note.pack(side="left", padx=6)
        fr, self.roster = make_tree(f, cols, height=18, tips=oi_help.ROSTER_TIPS)
        fr.pack(fill="both", expand=True)

    def _tab_habits(self):
        f = oi_help.scroll_page(self.nb, "Habits", padding=6)
        self.habit_sum = ttk.Label(f, text="", justify="left", wraplength=800)
        self.habit_sum.pack(anchor="w", pady=(0, 6))
        row = ttk.Frame(f)
        row.pack(fill="both", expand=True)
        for side, attr, head in (("left", "made_tree", "Challenges they issued, by target manager"),
                                 ("right", "got_tree", "Challenges issued against them, by manager")):
            box = ttk.LabelFrame(row, text=head, padding=4)
            box.pack(side=side, fill="both", expand=True, padx=3)
            fr, tv = make_tree(box, [("m", "Manager", 170, "w"), ("n", "Count", 60, "e")], height=14,
                               tips=oi_help.HABIT_TIPS)
            fr.pack(fill="both", expand=True)
            setattr(self, attr, tv)
        ttk.Label(f, text="Counts come from the saved fight histories of every warrior on file, alive, retired or dead "
                          "(each keeps about its last 38 fights). Each fight is counted once, so one manager's "
                          "'issued' count equals the other's 'received' count.", wraplength=800, justify="left",
                  foreground=theme.DUST).pack(anchor="w", pady=(6, 0))

    def _tab_avoid(self):
        f = oi_help.scroll_page(self.nb, "Avoid lists", padding=6)
        row = ttk.Frame(f)
        row.pack(fill="both", expand=True)
        self.avoid_trees = {}
        for key, head in (("out", "Managers they avoid"), ("in", "Managers who avoid them"),
                          ("war", "Warriors they avoid (times listed)")):
            box = ttk.LabelFrame(row, text=head, padding=4)
            box.pack(side="left", fill="both", expand=True, padx=3)
            fr, tv = make_tree(box, [("m", "Name", 170, "w"), ("n", "", 50, "e")], height=16, tips=oi_help.AVOID_TIPS)
            fr.pack(fill="both", expand=True)
            self.avoid_trees[key] = tv

    def _tab_trend(self):
        f = oi_help.scroll_page(self.nb, "Trend", padding=6)
        bar = ttk.Frame(f)
        bar.pack(fill="x")
        ttk.Label(bar, text="Team").pack(side="left")
        self.trend_team_var = tk.StringVar(value="All teams")
        self.trend_team_cb = ttk.Combobox(bar, textvariable=self.trend_team_var, state="readonly", width=24)
        self.trend_team_cb.pack(side="left", padx=6)
        self.trend_team_cb.bind("<<ComboboxSelected>>", lambda _e: self._trend_redraw())
        ttk.Label(bar, text="Points").pack(side="left", padx=(8, 0))
        self.trend_win_var = tk.StringVar(value=TREND_WINDOWS[0])
        self.trend_win_cb = ttk.Combobox(bar, textvariable=self.trend_win_var, values=TREND_WINDOWS,
                                         state="readonly", width=21)
        self.trend_win_cb.pack(side="left", padx=6)
        self.trend_win_cb.bind("<<ComboboxSelected>>", lambda _e: self._trend_redraw())
        ttk.Label(bar, text="Show").pack(side="left", padx=(8, 0))
        self.trend_range_var = tk.StringVar(value=TREND_RANGES[0])
        self.trend_range_cb = ttk.Combobox(bar, textvariable=self.trend_range_var, values=TREND_RANGES,
                                           state="readonly", width=13)
        self.trend_range_cb.pack(side="left", padx=6)
        self.trend_range_cb.bind("<<ComboboxSelected>>", lambda _e: self._trend_range_changed())
        self.trend_from, self.trend_to = tk.StringVar(value="1"), tk.StringVar(value="1")
        ttk.Label(bar, text="from").pack(side="left")
        self.trend_from_sb = ttk.Spinbox(bar, from_=1, to=9999, textvariable=self.trend_from, width=5,
                                         command=self._trend_redraw)
        self.trend_from_sb.pack(side="left", padx=4)
        ttk.Label(bar, text="to").pack(side="left")
        self.trend_to_sb = ttk.Spinbox(bar, from_=1, to=9999, textvariable=self.trend_to, width=5,
                                       command=self._trend_redraw)
        self.trend_to_sb.pack(side="left", padx=4)
        for sb in (self.trend_from_sb, self.trend_to_sb):
            sb.bind("<Return>", lambda _e: self._trend_redraw())
            sb.bind("<FocusOut>", lambda _e: self._trend_redraw())
            sb.state(["disabled"])
        self.trend_note = ttk.Label(f, text="", foreground=theme.DUST, wraplength=780, justify="left")
        self.trend_note.pack(anchor="w", pady=(4, 2))
        self.trend = tk.Canvas(f, bg=theme.PIT, highlightthickness=0, height=290)
        self.trend.pack(fill="both", expand=True)
        self.trend.bind("<Configure>", lambda _e: self._draw_trend())
        self.trend.bind("<Motion>", self._trend_hover)
        self.trend.bind("<Button-1>", self._trend_click)
        self.trend.bind("<Leave>", lambda _e: self._trend_show(self._trend_pin))
        self.trend_read = tk.Text(f, height=8, bg=theme.SLAB, fg=theme.BONE, font="CFMono", relief="flat",
                                  wrap="none", cursor="arrow")
        self.trend_read.pack(fill="x", pady=(6, 0))
        self.trend_read.configure(state="disabled")
        self._trend_pts, self._trend_pin, self._trend_sel = [], None, None

    def _tab_threats(self):
        f = oi_help.scroll_page(self.nb, "Threats", padding=6)
        bar = ttk.Frame(f)
        bar.pack(fill="x")
        ttk.Label(bar, text="My team").pack(side="left")
        self.team_var = tk.StringVar()
        self.team_cb = ttk.Combobox(bar, textvariable=self.team_var, state="readonly", width=24)
        self.team_cb.pack(side="left", padx=4)
        self.team_cb.bind("<<ComboboxSelected>>", lambda _e: self._team_changed())
        cf_pick.type_ahead(self.team_cb)
        ttk.Label(bar, text="Warrior").pack(side="left", padx=(8, 0))
        self.war_var = tk.StringVar()
        self.war_cb = ttk.Combobox(bar, textvariable=self.war_var, state="readonly", width=26)
        self.war_cb.pack(side="left", padx=4)
        self.war_cb.bind("<<ComboboxSelected>>", lambda _e: self._threat_rows(False))
        cf_pick.type_ahead(self.war_cb)
        ttk.Label(bar, text="Sims").pack(side="left", padx=(8, 0))
        self.sims_var = tk.IntVar(value=self.s["sims"])
        self.sims_sb = ttk.Spinbox(bar, from_=5, to=500, increment=5, textvariable=self.sims_var, width=5)
        self.sims_sb.pack(side="left", padx=4)
        self.run_btn = ttk.Button(bar, text="Simulate", command=self._simulate)
        self.run_btn.pack(side="left", padx=6)
        self.threat_note = ttk.Label(f, text="", foreground=theme.DUST, wraplength=860, justify="left")
        self.threat_note.pack(anchor="w", pady=4)
        cols = [("n", "Their warrior", 150, "w"), ("mg", "Manager", 110, "w"), ("t", "Team", 120, "w"), ("ti", "Tier", 70, "w"),
                ("st", "Default style", 110, "w"), ("wp", "Weapon", 100, "w"), ("acc", "Accepts", 60, "e"),
                ("th", "Their win %", 80, "e"), ("me", "My win %", 70, "e"), ("av", "Avoid", 70, "w")]
        fr, self.threat_tree = make_tree(f, cols, height=16, tips=oi_help.THREAT_TIPS)
        fr.pack(fill="both", expand=True)
        self.threat_entries = []

    def _tab_counter(self):
        f = oi_help.scroll_page(self.nb, "Counter-pick", padding=6)
        self.cp_note = ttk.Label(f, text="", foreground=theme.DUST, wraplength=860, justify="left")
        self.cp_note.pack(anchor="w", pady=(0, 4))
        cols = [("n", "Their warrior", 160, "w"), ("mg", "Manager", 110, "w"), ("t", "Team", 130, "w"), ("ti", "Tier", 70, "w"),
                ("st", "Default style", 120, "w"), ("wp", "Weapon", 110, "w"), ("ar", "Armor", 90, "w"),
                ("acc", "Accepts", 60, "e"), ("av", "Avoid", 90, "w")]
        fr, self.cp_tree = make_tree(f, cols, height=10, tips=oi_help.COUNTER_TIPS)
        fr.pack(fill="both", expand=True)
        self.cp_tree.bind("<<TreeviewSelect>>", lambda _e: self._cp_detail())
        self.cp_tree.bind("<Double-1>", lambda _e: self.open_advisor())
        self.cp_detail = tk.Text(f, height=8, bg=theme.SLAB, fg=theme.BONE, font="CFMono", relief="flat", wrap="none")
        self.cp_detail.pack(fill="x", pady=6)
        row = ttk.Frame(f)
        row.pack(fill="x")
        self.cp_btn = ttk.Button(row, text="Counter-pick in Strategy Advisor", command=self.open_advisor)
        self.cp_btn.pack(side="left")
        ttk.Label(row, text="  Opens the Advisor on your selected warrior against the selected opponent and runs it "
                            "(double-click a row does the same).", foreground=theme.DUST).pack(side="left")

    def _scope(self):
        """(profiles, label) the Threats / Counter-pick / Roster tabs cover: every rival or the selected manager."""
        me = self._me()
        if self.all_mode:
            ps = [q for q in self.profiles.values() if (self.ai_var.get() or not q.is_ai)
                  and not (me and q.name.lower() == me.name.lower())]
            return ps, "all managers"
        return ([self.cur] if self.cur else []), (self.cur.name if self.cur else "")

    def _cp_rows(self):
        """Their warriors that MY warrior may challenge (the reverse of the Threats tab)."""
        ps, label = self._scope()
        me = self._my_warrior()
        self.cp_entries = []
        fill(self.cp_tree, [])
        self.cp_detail.delete("1.0", "end")
        if not ps or not me or not self.W:
            self.cp_note.config(text="Pick a manager (or All managers), then your manager, team and warrior (on the "
                                     "Threats tab or at the top).")
            return
        arena = me.arena
        data = self.arena_cache.get(arena)
        if data is None:
            data = self.arena_cache[arena] = core.load_arena(self.saves_var.get().strip(), arena)
        team = next((t for t in data["teams"] if t["team_id"] == me.team_id),
                    {"team_id": me.team_id, "manager_name": me.manager, "avoid_managers": []})
        pool, _ = core.build_pool(self.W, data, arena, team, me.raw)
        names = {q.name.lower() for q in ps}
        mine = [e for e in pool if (e["team"]["manager_name"] or "").lower() in names]
        mine.sort(key=lambda e: -(e["warrior"].get("recognition", 0) or 0))
        self.cp_entries = mine
        self.cp_tree.delete(*self.cp_tree.get_children())
        for i, e in enumerate(mine):
            o = e["warrior"]
            self.cp_tree.insert("", "end", iid=str(i), values=(
                o.get("name"), e["team"]["manager_name"], e["team"]["team_name"], core._lbl(e["tier"]),
                E.default_style(o), o.get("primary_weapon") or "?", o.get("armor") or "None",
                f"{e['accept_pct']}%", ",".join(e["avoids"])))
        self.cp_tree.resort()
        arena_name = core.ARENA_LABEL.get(arena, arena)
        if self.all_mode:
            text = (f"{len(mine)} warriors across all other managers in {arena_name} can be challenged by "
                    f"{me.name}. " if mine else f"{me.name} can't challenge anyone in {arena_name} right now. ")
        else:
            text = (f"{len(mine)} of {label}'s warriors in {arena_name} can be challenged by {me.name}. " if mine
                    else f"{me.name} can't challenge any of {label}'s warriors in {arena_name} (tier range, same "
                         f"manager, or idle team). ")
        self.cp_note.config(text=text + ("Select one to see their strategy table, then open the Strategy Advisor to "
                                         "find the best counter." if mine else ""))

    def _cp_entry(self):
        sel = self.cp_tree.selection()
        return self.cp_entries[int(sel[0])] if sel else None

    def _cp_detail(self):
        e = self._cp_entry()
        self.cp_detail.delete("1.0", "end")
        if not e:
            return
        o = e["warrior"]
        self.cp_detail.insert("end", f"{o.get('name')}  ({o.get('race')}, {core._lbl(e['tier'])})  "
                                     f"STR {o.get('strength')} DEX {o.get('dexterity')} CON {o.get('constitution')} "
                                     f"INT {o.get('intelligence')} PRE {o.get('presence')}\n"
                                     f"Record {o.get('wins', 0)}-{o.get('losses', 0)}-{o.get('kills', 0)}\n"
                                     "Strategy table:\n  " + "\n  ".join(E.describe_rows(o)))

    def open_advisor(self):
        me, e = self._my_warrior(), self._cp_entry()
        if not me or not e:
            self.cp_note.config(text="Select one of their warriors first.")
            return
        script = os.path.join(HERE, "strategy_advisor.py")
        exe = sys.executable
        if os.name == "nt":
            w = os.path.join(os.path.dirname(exe), "pythonw.exe")
            exe = w if os.path.isfile(w) else exe
        env = dict(os.environ)
        env["BS_SAVES_DIR"] = self.saves_var.get().strip()
        env["BS_ENGINE_DIR"] = self.engine_var.get().strip()
        args = [exe, script, "--manager", me.manager, "--team", me.team_name, "--warrior", me.name,
                "--opponent", e["warrior"].get("name") or "", "--opponent-manager", e["team"]["manager_name"] or "", "--run"]
        try:
            subprocess.Popen(args, cwd=HERE, env=env)
            self.cp_note.config(text=f"Opened the Strategy Advisor: {me.name} vs {e['warrior'].get('name')}.")
        except OSError as ex:
            self.cp_note.config(text=f"Could not open the Strategy Advisor: {ex}")

    # ------------------------------------------------------------------ loading
    def reload(self):
        saves, eng = self.saves_var.get().strip(), self.engine_var.get().strip()
        msg = core.validate_saves_dir(saves)
        if msg:
            self.status.config(text=msg, foreground=theme.BLOOD_TXT)
            return
        try:
            self.W, _ = core.load_engine(eng)
        except Exception as ex:
            self.W = None
            self.status.config(text=f"Game engine not found ({ex}). Tiers and simulation are off.",
                               foreground=theme.BLOOD_TXT)
        self.arena_cache = {}
        self.world = P.load_world(saves)
        self.profiles = P.build_profiles(self.world)
        save_settings({**self.s, "saves_dir": saves, "engine_dir": eng, "my_manager": self.me_var.get()})
        names = sorted((p.name for p in self.profiles.values()), key=str.lower)
        self.me_cb["values"] = names
        if self.me_var.get() not in names:
            self.me_var.set("")
        self.status.config(text=f"Turn {self.world['turn']}: {len(self.world['teams'])} teams, "
                                f"{len(self.profiles)} managers", foreground=theme.DUST)
        self._refresh_teams()
        self._refresh_list()

    def _me(self):
        return self.profiles.get(self.me_var.get().strip().lower())

    def _me_changed(self):
        self.s["my_manager"] = self.me_var.get()
        save_settings({**self.s, "saves_dir": self.saves_var.get(), "engine_dir": self.engine_var.get()})
        self._refresh_teams()
        self._select()

    def _refresh_teams(self):
        me = self._me()
        teams = sorted(me.teams, key=lambda t: t.team_name.lower()) if me else []
        self.my_teams = teams
        self.team_cb["values"] = [t.team_name for t in teams]
        if teams:
            self.team_cb.current(0)
        else:
            self.team_var.set("")
        self._team_changed()

    def _team_changed(self):
        i = self.team_cb.current()
        ws = self.my_teams[i].warriors if 0 <= i < len(self.my_teams) else []
        self.my_ws = sorted(ws, key=lambda w: w.name.lower())
        self.war_cb["values"] = [f"{w.name}  ({w.arena})" for w in self.my_ws]
        if self.my_ws:
            self.war_cb.current(0)
        else:
            self.war_var.set("")
        self._threat_rows(False)

    # ------------------------------------------------------------------ manager list
    def _refresh_list(self):
        q = self.search.get().strip().lower()
        ps = [p for p in self.profiles.values() if (self.ai_var.get() or not p.is_ai) and q in p.name.lower()]
        key = self.sort_var.get()
        if key == "Name":
            ps.sort(key=lambda p: p.name.lower())
        else:
            f = {"Recent win %": lambda p: -p.recent_pct, "Lifetime win %": lambda p: -p.win_pct,
                 "Living warriors": lambda p: -len(p.warriors), "Challenges issued": lambda p: -p.challenges_issued,
                 "Most idle": lambda p: -p.turns_idle}[key]
            ps.sort(key=lambda p: (f(p), p.name.lower()))
        self.mgr_tree.delete(*self.mgr_tree.get_children())
        total = sum(len(q.warriors) for q in self.profiles.values() if self.ai_var.get() or not q.is_ai)
        self.mgr_tree._pinned = {ALL_ID}
        self.mgr_tree.insert("", "end", iid=ALL_ID, values=(ALL_LABEL, total, ""))
        for p in ps:
            self.mgr_tree.insert("", "end", iid=p.name.lower(),
                                 values=(p.name + ("  [AI]" if p.is_ai else ""), len(p.warriors),
                                         f"{p.recent_pct:.0f}%" if p.recent_w + p.recent_l else "-"))
        self.mgr_tree.resort()
        if self.all_mode:
            self.mgr_tree.selection_set(ALL_ID)
        elif self.cur and self.cur.name.lower() in self.mgr_tree.get_children():
            self.mgr_tree.selection_set(self.cur.name.lower())

    def _select(self):
        sel = self.mgr_tree.selection()
        if sel:
            self.all_mode = sel[0] == ALL_ID
            self.cur = None if self.all_mode else self.profiles.get(sel[0])
        p = self.cur
        if self.all_mode:
            self._select_all()
            return
        if not p:
            return
        me = self._me()
        self.title.config(text=p.name + ("   [AI]" if p.is_ai else ""))
        flags = []
        if me:
            if me.name.lower() in [a.lower() for a in p.avoids_managers]:
                flags.append("They avoid you")
            if p.name.lower() in [a.lower() for a in me.avoids_managers]:
                flags.append("You avoid them")
            if me.challenges_received.get(p.name):
                flags.append(f"They challenged you {me.challenges_received[p.name]}x recently")
            if p.challenges_received.get(me.name):
                flags.append(f"You challenged them {p.challenges_received[p.name]}x recently")
        self.flags.config(text="   |   ".join(flags))
        self._overview(p)
        self._roster(p)
        self._habits(p)
        self._avoid(p, me)
        self._trend_setup(p)
        self._threat_rows(False)

    def _select_all(self):
        """'(All managers)': Threats, Counter-pick and Roster cover every rival; the per-manager tabs are blank."""
        ps, _ = self._scope()
        self.title.config(text="All managers")
        self.flags.config(text="Every rival is included (your own manager is left out, since a manager can't "
                               "challenge their own warriors). Pick a single manager for their Overview, Habits, "
                               "Avoid lists and Trend.")
        ws = [w for q in ps for w in q.warriors]
        vals = {k: "-" for k in self.fact_vals}
        vals["teams"] = str(sum(len(q.teams) for q in ps))
        vals["alive"] = f"{len(ws)}"
        vals["fallen"] = str(sum(q.fallen for q in ps))
        for k, lab in self.fact_vals.items():
            lab.config(text=vals.get(k, "-"))
        from collections import Counter
        self.update_idletasks()
        bars(self.charts["style"], Counter(w.default_style for w in ws).most_common(8), theme.BRASS)
        bars(self.charts["weapon"], Counter(w.primary_weapon for w in ws).most_common(8), theme.BLOOD)
        bars(self.charts["armor"], Counter(w.armor for w in ws).most_common(8), theme.BRASS_DK)
        self._roster(None)
        self.habit_sum.config(text="Pick a single manager to see their challenge habits.")
        for tv in (self.made_tree, self.got_tree, *self.avoid_trees.values()):
            fill(tv, [])
        self._trend_pts, self._trend_pin = [], None
        self.trend.delete("all")
        self.trend_note.config(text="Pick a single manager to see their trend.")
        self._trend_text("")
        self._threat_rows(False)

    def _overview(self, p):
        arenas = {a: sum(1 for w in p.warriors if w.arena == a) for a in core.ARENAS}
        ft = ", ".join(f"{k} {v}" for k, v in p.fight_types.most_common())
        vals = {
            "teams": f"{len(p.teams)}",
            "alive": f"{len(p.warriors)}   (Regular {arenas['normal']}, Elite {arenas['elite']}, "
                     f"Soul {arenas['veteran']})",
            "fallen": f"{p.fallen}",
            "life": f"{p.wins}-{p.losses}  {pct(p.wins, p.losses)}   kills {p.kills}",
            "recent": f"{p.recent_w}-{p.recent_l}  {pct(p.recent_w, p.recent_l)}   kills {p.recent_k}"
                      f"   over {p.recent_turns} turns",
            "idle": f"turn {p.last_turn_ran}   (idle {p.turns_idle} turn{'s' if p.turns_idle != 1 else ''})",
            "blood": f"{p.blood_challenges} on file",
            "types": ft or "-",
        }
        for k, lab in self.fact_vals.items():
            lab.config(text=vals.get(k, ""))
        self.update_idletasks()
        bars(self.charts["style"], p.style_mix.most_common(8), theme.BRASS)
        bars(self.charts["weapon"], p.weapon_mix.most_common(8), theme.BLOOD)
        bars(self.charts["armor"], p.armor_mix.most_common(8), theme.BRASS_DK)

    def _arena_changed(self):
        self.s["roster_arena"] = self.arena_var.get()
        save_settings({**self.s, "saves_dir": self.saves_var.get(), "engine_dir": self.engine_var.get()})
        if self.cur or self.all_mode:
            self._roster(self.cur)

    def _roster_arena(self):
        """Arena key to show in the Roster tab, or '' for all arenas."""
        choice = self.arena_var.get()
        if choice == ARENA_MATCH:
            me = self._my_warrior() if hasattr(self, "my_ws") else None
            return me.arena if me else ""
        for key, label in core.ARENA_LABEL.items():
            if label == choice:
                return key
        return ""

    def _roster(self, p):
        rows = []
        arena = self._roster_arena()
        allw = [w for q in self._scope()[0] for w in q.warriors] if p is None else p.warriors
        shown = [w for w in allw if not arena or w.arena == arena]
        self.roster_note.config(text=(f"{len(shown)} of {len(allw)} warriors ({core.ARENA_LABEL.get(arena, arena)})"
                                      if arena else f"{len(shown)} warriors, all arenas"))
        for w in sorted(shown, key=lambda w: (-w.recognition, w.name.lower())):
            tier = core._lbl(core._tier(self.W, w.raw)) if self.W else "-"
            rows.append((w.name, w.manager, w.team_name, core.ARENA_LABEL.get(w.arena, w.arena).split()[0], w.race, tier,
                         w.recognition, f"{w.wins}-{w.losses}-{w.kills}", pct(w.wins, w.losses), w.primary_weapon,
                         w.armor, w.default_style))
        fill(self.roster, rows)

    def _habits(self, p):
        done = p.challenge_results
        self.habit_sum.config(text=(
            f"Challenges issued on record: {p.challenges_issued}  (won {done.get('win', 0)}, lost {done.get('loss', 0)}). "
            f"Blood challenges on file: {p.blood_challenges}."))
        fill(self.made_tree, [(m, n) for m, n in p.challenges_made.most_common()])
        fill(self.got_tree, [(m, n) for m, n in p.challenges_received.most_common()])

    def _avoid(self, p, me):
        mine = me.name.lower() if me else ""
        fill(self.avoid_trees["out"], [(a + ("  <- you" if a.lower() == mine else ""), "") for a in p.avoids_managers])
        fill(self.avoid_trees["in"], [(a + ("  <- you" if a.lower() == mine else ""), "") for a in p.avoided_by])
        fill(self.avoid_trees["war"], [(n, c) for n, c in p.avoids_warriors.most_common()])

    def _trend_setup(self, p):
        """Reset the Trend tab's controls for a newly selected manager."""
        teams = sorted(p.teams, key=lambda t: (t.team_name.lower(), t.team_id))
        self._trend_teams = [None] + [t.team_id for t in teams]
        self.trend_team_cb["values"] = ["All teams"] + [f"{t.team_name}  (#{t.team_id})" for t in teams]
        self.trend_team_cb.current(0)
        self._trend_pin = None
        full = P.trend_series(p, None, 1)
        lo, hi = (full[0]["turn"], full[-1]["turn"]) if full else (1, 1)
        self.trend_from.set(str(lo))
        self.trend_to.set(str(hi))
        self.trend_from_sb.configure(from_=lo, to=hi)
        self.trend_to_sb.configure(from_=lo, to=hi)
        self._trend_redraw()

    def _trend_range_changed(self):
        custom = self.trend_range_var.get() == TREND_RANGES[2]
        for sb in (self.trend_from_sb, self.trend_to_sb):
            sb.state(["!disabled"] if custom else ["disabled"])
        self._trend_redraw()

    def _trend_range(self, series):
        """Turns to show, as (lo, hi), for the chosen range."""
        hi = max(x["turn"] for x in series)
        lo = min(x["turn"] for x in series)
        mode = self.trend_range_var.get()
        if mode == TREND_RANGES[1]:
            return max(lo, hi - 14), hi
        if mode == TREND_RANGES[2]:
            try:
                a, b = int(self.trend_from.get()), int(self.trend_to.get())
            except ValueError:
                return lo, hi
            return (min(a, b), max(a, b))
        return lo, hi

    def _trend_redraw(self):
        self._trend_pin = None
        self._draw_trend()

    def _draw_trend(self):
        c = self.trend
        c.delete("all")
        p = self.cur
        self._trend_pts = []
        if not p:
            self.trend_note.config(text="Pick a single manager to see their trend.")
            self._trend_text("")
            return
        i = self.trend_team_cb.current()
        tid = self._trend_teams[i] if 0 <= i < len(getattr(self, "_trend_teams", [])) else None
        window = 5 if self.trend_win_var.get() == TREND_WINDOWS[1] else 1
        series = P.trend_series(p, tid, window)
        if not series:
            self.trend_note.config(text="No turn history on file for this selection.")
            self._trend_text("")
            return
        lo, hi = self._trend_range(series)
        series = [x for x in series if lo <= x["turn"] <= hi]
        if not series:
            self.trend_note.config(text=f"No turn records between turn {lo} and turn {hi}. Try a wider range.")
            self._trend_text("")
            return
        self.trend_note.config(text=(
            f"Showing turns {series[0]['turn']} to {series[-1]['turn']}. "
            "Each point is " + ("one turn" if window == 1 else "that turn plus the 4 before it") + ": wins divided by "
            "fights (left scale). Grey bars are the number of fights. Hover over a point to read the exact wins and "
            "losses; click to keep it. A hollow point means not every team has a record for that turn (the game only "
            "keeps about the last 20 turns per team)."))
        w, h = max(c.winfo_width(), 400), max(c.winfo_height(), 200)
        l, r, t, b = 52, 14, 28, 34
        n = len(series)
        maxf = max(x["fights"] for x in series) or 1
        for g in (0, 25, 50, 75, 100):
            y = t + (h - t - b) * (1 - g / 100)
            c.create_line(l, y, w - r, y, fill=theme.EDGE)
            c.create_text(l - 6, y, text=f"{g}%", anchor="e", fill=theme.DUST, font="CFBody")
        c.create_text(4, 4, text="Win %", anchor="nw", fill=theme.BRASS, font="CFBold")
        c.create_text((l + w - r) / 2, h - 8, text="Turn", fill=theme.BRASS, font="CFBold")
        step = (w - l - r) / max(1, n)
        line = []
        for i, x in enumerate(series):
            cx = l + step * (i + 0.5)
            bh = (h - t - b) * 0.35 * x["fights"] / maxf
            c.create_rectangle(cx - step * 0.35, h - b - bh, cx + step * 0.35, h - b, fill=theme.STONE, outline="")
            y = t + (h - t - b) * (1 - x["pct"] / 100) if x["fights"] else None
            x["x"], x["y"] = cx, y
            if y is not None:
                line.append((cx, y))
            if n <= 24 or i % max(1, n // 12) == 0:
                c.create_text(cx, h - b + 12, text=str(x["turn"]), fill=theme.DUST, font="CFBody")
        if len(line) > 1:
            c.create_line(*[v for pt in line for v in pt], fill=theme.BRASS, width=2)
        for x in series:
            if x["y"] is None:
                continue
            partial = x["teams_reporting"] < x["teams_total"]
            c.create_oval(x["x"] - 4, x["y"] - 4, x["x"] + 4, x["y"] + 4, outline=theme.BRASS, width=2,
                          fill=theme.PIT if partial else theme.BRASS)
            if step >= 40:
                c.create_text(x["x"], x["y"] - 12, text=f"{x['w']}-{x['l']}", fill=theme.BONE, font="CFBody")
        self._trend_pts = series
        self._trend_text("Hover over a point on the chart to see the wins, losses and kills behind it.")
        if self._trend_pin is not None and self._trend_pin < n:
            self._trend_show(self._trend_pin)

    def _trend_nearest(self, ex):
        if not self._trend_pts:
            return None
        return min(range(len(self._trend_pts)), key=lambda i: abs(self._trend_pts[i]["x"] - ex))

    def _trend_hover(self, e):
        if self._trend_pin is None:
            self._trend_show(self._trend_nearest(e.x))

    def _trend_click(self, e):
        i = self._trend_nearest(e.x)
        self._trend_pin = None if i is None or i == self._trend_pin else i
        self._trend_show(i if self._trend_pin is not None else i)

    def _trend_text(self, text):
        self.trend_read.configure(state="normal")
        self.trend_read.delete("1.0", "end")
        self.trend_read.insert("end", text)
        self.trend_read.configure(state="disabled")

    def _trend_show(self, i):
        c = self.trend
        c.delete("hl")
        if i is None or not self._trend_pts or i >= len(self._trend_pts):
            return
        x = self._trend_pts[i]
        h = max(c.winfo_height(), 200)
        c.create_line(x["x"], 28, x["x"], h - 34, fill=theme.BLOOD_HI, dash=(3, 3), tags="hl")
        if x["y"] is not None:
            c.create_oval(x["x"] - 6, x["y"] - 6, x["x"] + 6, x["y"] + 6, outline=theme.BLOOD_HI, width=2, tags="hl")
        pin = "  (kept: click again to release)" if self._trend_pin == i else ""
        lines = [f"{x['label']}{pin}",
                 f"  {x['w']} wins, {x['l']} losses, {x['k']} kills  =  {x['pct']:.0f}% wins from {x['fights']} fights"
                 if x["fights"] else "  No fights recorded.",
                 f"  Counted: {x['teams_reporting']} of {x['teams_total']} team(s)"
                 + ("" if x["teams_reporting"] == x["teams_total"]
                    else "  (the rest have no record for this turn, so this is only part of the manager)")]
        for name, tid, w, l, k in x["breakdown"][:5]:
            lines.append(f"    {name} (#{tid})   {w}-{l}-{k}")
        if len(x["breakdown"]) > 5:
            lines.append(f"    ... and {len(x['breakdown']) - 5} more team(s)")
        self._trend_text("\n".join(lines))

    # ------------------------------------------------------------------ threats
    def _my_warrior(self):
        i = self.war_cb.current()
        return self.my_ws[i] if 0 <= i < len(self.my_ws) else None

    def _arena_data(self, arena):
        data = self.arena_cache.get(arena)
        if data is None:
            data = self.arena_cache[arena] = core.load_arena(self.saves_var.get().strip(), arena)
        return data

    def _why_unavailable(self, w, team, me, data):
        """'' if rival warrior `w` could issue a challenge to my warrior right now, else a short reason.

        Uses the same rules as the Warrior Optimizer's challenge pool (core.build_pool: same tier or one above,
        champion rule, other manager, target team not idle), run from the rival's side, plus: a Regular Arena team
        that has been idle for more than 3 turns is not taking part, so it is not issuing challenges."""
        turn = self.world["turn"]
        if (w.arena == "normal" and team is not None and turn > 0 and team.last_turn_ran > 0
                and (turn - team.last_turn_ran) > core.INACTIVE_AFTER_TURNS):
            return "their team is idle"
        chal = next((t for t in data["teams"] if t["team_id"] == w.team_id), None)
        if chal is None:
            return "their team is not in this arena"
        pool, _ = core.build_pool(self.W, data, me.arena, chal, w.raw)
        for e in pool:
            if e["team"]["team_id"] == me.team_id and (e["warrior"].get("name") or "") == me.name:
                return ""
        return "challenge rules"

    def _threat_rows(self, keep):
        """List the rival warriors that may challenge my warrior (no simulation yet)."""
        ps, label = self._scope()
        me = self._my_warrior()
        self.threat_entries = []
        fill(self.threat_tree, [])
        if not self.all_mode and self.cur:
            self._roster(self.cur)        # the roster's arena filter follows the selected warrior
        elif self.all_mode:
            self._roster(None)
        if not self.all_mode and me and self.cur and self.cur.name.lower() == me.manager.lower():
            self.threat_note.config(text="A manager can't challenge their own warriors, so there are no threats "
                                         "between your own teams. Pick another manager, or (All managers).")
            self._cp_rows()
            return
        if not ps or not me:
            self.threat_note.config(text="Pick a manager (or All managers), then your manager, team and warrior.")
            self._cp_rows()
            return
        if not self.W:
            self.threat_note.config(text="The game folder is needed for tiers and simulation.")
            return
        my_tier = core._tier(self.W, me.raw)
        mgr = me.manager.lower()
        me_avoids = {str(a).lower() for a in (me.raw.get("avoid_warriors") or [])}
        entries = []
        excluded = {}
        data = self._arena_data(me.arena)
        for q in ps:
            if q.name.lower() == mgr:
                continue                  # a manager can't challenge their own warriors
            teams = {t.team_id: t for t in q.teams}
            for w in q.warriors:
                if w.arena != me.arena:
                    continue
                their_tier = core._tier(self.W, w.raw)
                if not self.W.challenge_tier_allowed(their_tier, my_tier):
                    continue
                team = teams.get(w.team_id)
                why = self._why_unavailable(w, team, me, data)
                if why:
                    excluded[why] = excluded.get(why, 0) + 1
                    continue
                avoids = []
                if mgr in [a.lower() for a in (team.avoid_managers if team else [])]:
                    avoids.append("manager")
                if (me.name or "").lower() in [str(a).lower() for a in (w.raw.get("avoid_warriors") or [])]:
                    avoids.append("warrior")
                accept = max(5, min(95, 75 + w.presence - me.presence))   # 75 + their Presence - mine
                entries.append({"w": w, "tier": their_tier, "accept": accept, "avoids": ",".join(avoids),
                                "mgr": q.name,
                                "idle": (self.world["turn"] - team.last_turn_ran) if team and team.last_turn_ran else 0,
                                "you_avoid": w.name.lower() in me_avoids})
        entries.sort(key=lambda e: -e["w"].recognition)
        self._cp_rows()
        self.threat_entries = entries
        self._show_threats({})
        arena_name = core.ARENA_LABEL.get(me.arena, me.arena)
        self._threat_excluded = (f"  Left out as unable to challenge: {sum(excluded.values())} "
                                 f"({', '.join(f'{n} {k}' for k, n in excluded.items())})." if excluded else "")
        if self.all_mode:
            nm = len({e["mgr"] for e in entries})
            self.threat_note.config(text=(
                f"{len(entries)} warriors from {nm} manager(s) in {arena_name} can challenge {me.name} (same tier or "
                f"one above). Click Simulate for win odds." if entries else
                f"No rival warriors in {arena_name} can challenge {me.name}.") + self._threat_excluded)
        else:
            self.threat_note.config(text=(
                f"{len(entries)} of {label}'s warriors in {arena_name} can challenge {me.name} (same tier or one "
                f"above). Click Simulate for win odds." if entries else
                f"None of {label}'s warriors in {arena_name} can challenge {me.name}.") + self._threat_excluded)

    def _show_threats(self, results):
        rows = []
        order = list(range(len(self.threat_entries)))
        if results:
            order.sort(key=lambda i: -(results[i]["wins"] / results[i]["n"]) if i in results and results[i]["n"] else 0)
        for i in order:
            e = self.threat_entries[i]
            w = e["w"]
            r = results.get(i)
            th = me_ = "-"
            if r and r["n"]:
                th = f"{100.0 * r['wins'] / r['n']:.0f}%"
                me_ = f"{100.0 * (r['n'] - r['wins']) / r['n']:.0f}%"
            av = e["avoids"] + (" (you avoid)" if e["you_avoid"] else "")
            rows.append((w.name, e["mgr"], w.team_name, core._lbl(e["tier"]), w.default_style, w.primary_weapon,
                         f"{e['accept']}%", th, me_, av.strip()))
        fill(self.threat_tree, rows)

    def _simulate(self):
        me = self._my_warrior()
        if self.running or not self.threat_entries or not me:
            return
        n = max(5, int(self.sims_var.get() or 30))
        eng = self.engine_var.get().strip()
        tasks = [{"key": i, "me": e["w"].raw, "opp": me.raw, "n": n, "arena": me.arena, "salt": 0}
                 for i, e in enumerate(self.threat_entries)]
        self.running = True
        self.run_btn.state(["disabled"])
        self.threat_note.config(text=f"Simulating 0 / {len(tasks)}...")
        threading.Thread(target=self._worker, args=(eng, tasks), daemon=True).start()
        self.after(150, self._poll, {}, len(tasks))

    def _worker(self, eng, tasks):
        try:
            with ProcessPoolExecutor(max_workers=int(self.s["workers"]), initializer=core._init_worker,
                                     initargs=(eng,)) as ex:
                futs = [ex.submit(core.simulate, t) for t in tasks]
                for f in as_completed(futs):
                    self.q.put(("r", f.result()))
        except Exception as ex:
            self.q.put(("e", f"{type(ex).__name__}: {ex}"))
        self.q.put(("done", None))

    def _poll(self, results, total):
        finished = False
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "r":
                    results[val["key"]] = val
                elif kind == "e":
                    self.threat_note.config(text="Simulation failed: " + val, foreground=theme.BLOOD_TXT)
                else:
                    finished = True
        except queue.Empty:
            pass
        if finished:
            self.running = False
            self.run_btn.state(["!disabled"])
            self._show_threats(results)
            errs = [r["error"] for r in results.values() if r.get("error")]
            self.threat_note.config(text=(f"Done: {len(results)} matchups, {self.sims_var.get()} fights each. "
                                          "'Their win %' is the rival warrior as the challenger. "
                                          + (f"{len(errs)} matchup(s) had errors." if errs else "")),
                                    foreground=theme.DUST)
        else:
            if results:
                self.threat_note.config(text=f"Simulating {len(results)} / {total}...")
            self.after(150, self._poll, results, total)


def main():
    root = tk.Tk()
    root.title("Bloodspire Rival Dossier")
    theme.apply(root)
    root.geometry("1180x760")
    App(root)
    root.mainloop()


if __name__ == "__main__":
    mp.freeze_support()
    main()
