"""Bloodspire Training Advisor.

Pick a warrior and see what to train next, and what training would be wasted for their build: weapon family, strategy
table, strength limits and the game's own training odds are all read from the game files (see ta_model.py), and the
ranking can be tested by fighting (see ta_sim.py). Nothing is written to your saves or the game folder.

Run:  python training_advisor.py        (or double-click RUN_TrainingAdvisor.bat)
Settings (saves folder, game folder, your manager) come from the Manager Hub when launched there (BS_* variables),
otherwise from OpponentIntel/settings.json (shared with the Rival Dossier, Strategy Advisor and Scout Desk).
"""
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, os.path.join(ROOT, "OpponentIntel"), os.path.join(ROOT, "ChallengeFinder")):
    if p not in sys.path:
        sys.path.insert(0, p)
import oi_profiles as P  # noqa: E402
import cf_core as core  # noqa: E402
import cf_theme as theme  # noqa: E402
import ta_model as M  # noqa: E402
import ta_sim as SIM  # noqa: E402
from rival_dossier import load_settings, save_settings  # noqa: E402

ALL = "All"
ARENAS = {"Regular": "normal", "Elite": "elite", "Soul Spire": "veteran"}
ARENA_NAME = {"normal": "Regular arena", "elite": "Elite Spire", "veteran": "Soul Spire"}
MAX_ROWS = 600
SORTS = ["Team and name", "Most wasted training", "Queue needs attention first", "Name A-Z"]

GOOD = "#6DBB63"
MUTED = "#9A8B76"
PIP_NOW = "#B9AC95"
GOLD_BG = "#3A2F1A"
STYLE_COLOURS = ["#CFA23A", "#5C7A99", "#7E9E6B", "#9A6FA0", "#B07A4F", "#7C8794"]   # neutral: red/green mean bad/good here
VERDICT = {M.TRAIN_NOW: GOOD, M.WORTH_IT: theme.BRASS, M.LOW: MUTED, M.WASTED: theme.BLOOD_TXT, M.MAXED: "#6B6153"}


# ----------------------------------------------------------------------------- small drawing helpers
def rrect(c, x0, y0, x1, y1, r=8, **kw):
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r,
           x0, y0 + r, x0, y0]
    return c.create_polygon(pts, smooth=True, splinesteps=10, **kw)


def fit(font, text, width):
    """Shorten text with an ellipsis so it is at most `width` pixels wide."""
    width = max(20, width)
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "...") > width:
        text = text[:-1]
    return text.rstrip() + "..."


def anvil(c, cx, cy, col, dk, k=1.0):
    pts = [6, 14, 38, 14, 44, 19, 31, 24, 31, 29, 36, 34, 36, 40, 12, 40, 12, 34, 17, 29, 17, 23, 6, 21]
    flat = []
    for i in range(0, len(pts), 2):
        flat += [cx + (pts[i] - 24) * k, cy + (pts[i + 1] - 27) * k]
    c.create_polygon(flat, fill=dk, outline=col, width=2, joinstyle="round")
    c.create_line(cx + (9 - 24) * k, cy + (17 - 27) * k, cx + (36 - 24) * k, cy + (17 - 27) * k, fill=col, width=2)


def short(label):
    return (label.replace(" (main weapon)", "").replace(" (off-hand weapon)", "").replace(" (off-hand shield)", "")
            .replace(" (not carried)", "").replace(" (backup weapon)", ""))


class App(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=0)
        self.pack(fill="both", expand=True)
        self.s = load_settings()
        self.world = None
        self.eng = None
        self.rows = []              # every living warrior: dict(p=WarriorProfile, a=Analysis | Exception | None)
        self.shown = []
        self.sel = None             # index into self.shown
        self.cur = None             # analysis of the selected warrior
        self.sim = {}               # (team id, name) -> {"ov", "meas", "info"}: results of the fight measurements
        self.q = queue.Queue()      # messages from the measuring thread
        self.busy = False
        self.stop = False
        self.show_all = False
        self.t_start = 0.0
        self._rows_hit = []         # detail pane hover rows: (y0, y1, text)
        self._card_bg = {}
        self._cap = None
        self._w_list = self._w_det = 0
        self._mkfonts()
        self._build()
        self.after(100, self.reload)

    def _mkfonts(self):
        ui, serif = theme.FONT_UI, theme.FONT_SERIF

        def mk(**k):
            return tkfont.Font(root=self.master, **k)
        self.f_title = mk(family=serif, size=17, weight="bold")
        self.f_h1 = mk(family=serif, size=21, weight="bold")
        self.f_h2 = mk(family=serif, size=12, weight="bold")
        self.f_num = mk(family=serif, size=30, weight="bold")
        self.f_body = mk(family=ui, size=10)
        self.f_bold = mk(family=ui, size=10, weight="bold")
        self.f_name = mk(family=ui, size=11, weight="bold")
        self.f_small = mk(family=ui, size=9)
        self.f_caps = mk(family=ui, size=8, weight="bold")

    # ------------------------------------------------------------------ layout
    def _build(self):
        head = tk.Frame(self, bg=theme.SLAB)
        head.pack(fill="x")
        ic = tk.Canvas(head, width=62, height=62, bg=theme.SLAB, highlightthickness=0)
        ic.pack(side="left", padx=(16, 4), pady=8)
        ic.create_oval(4, 4, 58, 58, fill=theme.STONE, outline=theme.BRASS_DK, width=2)
        anvil(ic, 31, 33, theme.BRASS, theme.STONE, 0.95)
        tb = tk.Frame(head, bg=theme.SLAB)
        tb.pack(side="left", pady=8)
        tk.Label(tb, text="TRAINING ADVISOR", font=self.f_title, bg=theme.SLAB, fg=theme.BRASS).pack(anchor="w")
        self.status = tk.Label(tb, text="", font=self.f_small, bg=theme.SLAB, fg=theme.DUST, anchor="w")
        self.status.pack(anchor="w")
        hb = tk.Frame(head, bg=theme.SLAB)
        hb.pack(side="right", padx=16)
        ttk.Button(hb, text="How it works", command=self.show_help).pack(side="right", padx=(8, 0))
        ttk.Button(hb, text="Folders", command=self.toggle_settings).pack(side="right")
        self.rule = tk.Frame(self, bg=theme.BRASS_DK, height=2)
        self.rule.pack(fill="x")

        # folders drawer (hidden until asked for)
        self.drawer = tk.Frame(self, bg=theme.STONE)
        self.drawer.columnconfigure(1, weight=1)
        self.saves_var = tk.StringVar(value=self.s.get("saves_dir", ""))
        self.engine_var = tk.StringVar(value=self.s.get("engine_dir", ""))
        for r, (lab, var) in enumerate((("Saves folder", self.saves_var), ("Game folder", self.engine_var))):
            tk.Label(self.drawer, text=lab, bg=theme.STONE, fg=theme.DUST).grid(row=r, column=0, sticky="w", padx=(16, 8), pady=3)
            ttk.Entry(self.drawer, textvariable=var).grid(row=r, column=1, sticky="ew", pady=3)
        ttk.Button(self.drawer, text="Reload", style="Accent.TButton", command=self.reload).grid(
            row=0, column=2, rowspan=2, padx=16)

        self._build_testbar()           # packed at the bottom before the body so it always stays visible

        body = tk.Frame(self, bg=theme.PIT)
        body.pack(fill="both", expand=True)

        # left column: filters + warrior cards
        left = tk.Frame(body, bg=theme.PIT, width=372)
        left.pack(side="left", fill="y", padx=(14, 0), pady=12)
        left.pack_propagate(False)
        self.mgr_var = tk.StringVar(value=ALL)
        self.arena_var = tk.StringVar(value=ALL)
        self.name_var = tk.StringVar()
        self.sort_var = tk.StringVar(value=SORTS[0])
        self.horizon_var = tk.IntVar(value=10)
        f1 = tk.Frame(left, bg=theme.PIT)
        f1.pack(fill="x")
        self.mgr_cb = ttk.Combobox(f1, textvariable=self.mgr_var, values=[ALL], state="readonly", width=18)
        self.mgr_cb.pack(side="left", fill="x", expand=True)
        ttk.Combobox(f1, textvariable=self.sort_var, values=SORTS, state="readonly", width=24).pack(side="left", padx=(6, 0))
        f2 = tk.Frame(left, bg=theme.PIT)
        f2.pack(fill="x", pady=(6, 0))
        self.pills = {}
        for name in [ALL] + list(ARENAS):
            lb = tk.Label(f2, text=name, font=self.f_small, padx=9, pady=3, cursor="hand2")
            lb.pack(side="left", padx=(0, 4))
            lb.bind("<Button-1>", lambda _e, n=name: self.set_arena(n))
            self.pills[name] = lb
        self.set_arena(ALL, refilter=False)
        ttk.Entry(f2, textvariable=self.name_var, width=9).pack(side="right")
        tk.Label(f2, text="find", font=self.f_small, bg=theme.PIT, fg=theme.DUST).pack(side="right", padx=4)
        self.count = tk.Label(left, text="", font=self.f_small, bg=theme.PIT, fg=theme.DUST, anchor="w")
        self.count.pack(fill="x", pady=(8, 4))
        lw = tk.Frame(left, bg=theme.PIT)
        lw.pack(fill="both", expand=True)
        self.lst = tk.Canvas(lw, bg=theme.PIT, highlightthickness=0, cursor="hand2")
        sb = ttk.Scrollbar(lw, command=self.lst.yview)
        self.lst.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.lst.pack(side="left", fill="both", expand=True)
        self.lst.bind("<Configure>", lambda e: self._on_resize("list", e.width))
        self.mgr_cb.bind("<<ComboboxSelected>>", lambda _e: self.refilter())
        self.name_var.trace_add("write", lambda *_: self.refilter())
        self.sort_var.trace_add("write", lambda *_: self.refilter())

        # right: warrior dossier
        right = tk.Frame(body, bg=theme.PIT)
        right.pack(side="left", fill="both", expand=True, padx=14, pady=12)
        bar = tk.Frame(right, bg=theme.PIT)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Button(bar, text="Copy plan", command=self.copy).pack(side="left")
        ttk.Button(bar, text="Copy queue", command=self.copy_queue).pack(side="left", padx=6)
        ttk.Button(bar, text="Save plans for all listed...", command=self.save_all).pack(side="left")
        ttk.Spinbox(bar, from_=3, to=30, textvariable=self.horizon_var, width=4, command=self.reanalyze_selected).pack(side="right")
        tk.Label(bar, text="Roadmap turns", font=self.f_small, bg=theme.PIT, fg=theme.DUST).pack(side="right", padx=6)
        dw = tk.Frame(right, bg=theme.PIT)
        dw.pack(fill="both", expand=True)
        self.det = tk.Canvas(dw, bg=theme.PIT, highlightthickness=0)
        dsb = ttk.Scrollbar(dw, command=self.det.yview)
        self.det.configure(yscrollcommand=dsb.set)
        dsb.pack(side="right", fill="y")
        self.det.pack(side="left", fill="both", expand=True)
        self.det.bind("<Configure>", lambda e: self._on_resize("det", e.width))
        self.det.bind("<Motion>", self._hover)
        self.bind_all("<MouseWheel>", self._wheel)

    def _build_testbar(self):
        tk.Frame(self, bg=theme.EDGE, height=1).pack(side="bottom", fill="x")
        tb = tk.Frame(self, bg=theme.SLAB)
        tb.pack(side="bottom", fill="x")
        row = tk.Frame(tb, bg=theme.SLAB)
        row.pack(fill="x", padx=16, pady=(8, 2))
        tk.Label(row, text="TEST BY FIGHTING", font=self.f_caps, bg=theme.SLAB, fg=theme.BRASS).pack(side="left")
        self.fights_var = tk.IntVar(value=3000)
        tk.Label(row, text="fights per test", font=self.f_small, bg=theme.SLAB, fg=theme.DUST).pack(side="left", padx=(14, 4))
        ttk.Spinbox(row, from_=500, to=20000, increment=500, textvariable=self.fights_var, width=7).pack(side="left")
        self.meas_btn = ttk.Button(row, text="Measure selected warrior", style="Accent.TButton", command=self.measure_selected)
        self.meas_btn.pack(side="left", padx=(14, 6))
        self.meas_all_btn = ttk.Button(row, text="Measure all listed", command=self.measure_all)
        self.meas_all_btn.pack(side="left")
        self.cancel_btn = ttk.Button(row, text="Cancel", command=self.cancel, state="disabled")
        self.cancel_btn.pack(side="left", padx=6)
        self.bar = ttk.Progressbar(row, orient="horizontal", mode="determinate", length=240, maximum=100)
        self.bar.pack(side="left", padx=(14, 6))
        self.pct = tk.Label(row, text="", width=5, font=self.f_bold, bg=theme.SLAB, fg=theme.BRASS)
        self.pct.pack(side="left")
        self.prog = tk.Label(row, text="", font=self.f_small, bg=theme.SLAB, fg=theme.DUST, anchor="w")
        self.prog.pack(side="left", padx=4)
        tk.Label(tb, text="Until tested, rankings are rule-based estimates. Testing fights thousands of seeded fights against "
                 "opponents the warrior can challenge and ranks by what actually wins more.", font=self.f_small, bg=theme.SLAB,
                 fg=theme.DUST, anchor="w").pack(fill="x", padx=16, pady=(0, 8))

    def toggle_settings(self):
        if self.drawer.winfo_ismapped():
            self.drawer.pack_forget()
        else:
            self.drawer.pack(fill="x", after=self.rule)

    def show_help(self):
        top = tk.Toplevel(self)
        top.title("How the Training Advisor decides")
        top.configure(bg=theme.PIT)
        top.geometry("820x640")
        txt = tk.Text(top, wrap="word", padx=18, pady=14, font="CFMono")
        sb = ttk.Scrollbar(top, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(fill="both", expand=True)
        txt.insert("1.0", M.SCORING_NOTES)
        txt.config(state="disabled")

    def set_arena(self, name, refilter=True):
        self.arena_var.set(name)
        for n, lb in self.pills.items():
            on = n == name
            lb.config(bg=theme.BRASS if on else theme.STONE, fg=theme.PIT if on else theme.BONE,
                      font=self.f_bold if on else self.f_small)
        if refilter:
            self.refilter()

    def say(self, text, colour=None):
        self.status.config(text=text, fg=colour or theme.DUST)

    # ------------------------------------------------------------------ resize / scroll plumbing
    def _on_resize(self, which, width):
        attr = "_w_list" if which == "list" else "_w_det"
        if abs(getattr(self, attr) - width) < 4:
            return
        setattr(self, attr, width)
        key = "_rs_" + which
        if getattr(self, key, None):
            self.after_cancel(getattr(self, key))
        setattr(self, key, self.after(60, self.draw_list if which == "list" else self.draw_detail))

    def _wheel(self, e):
        w = self.winfo_containing(e.x_root, e.y_root)
        while w is not None and w not in (self.lst, self.det):
            w = w.master
        if w is not None:
            w.yview_scroll(-1 if e.delta > 0 else 1, "units")

    # ------------------------------------------------------------------ loading
    def reload(self):
        saves, eng = self.saves_var.get().strip(), self.engine_var.get().strip()
        msg = core.validate_saves_dir(saves)
        if msg:
            self.say(msg, theme.BLOOD_TXT)
            return
        try:
            self.eng = M.Engine(eng)
        except Exception as ex:
            self.say("Game folder problem: %s" % ex, theme.BLOOD_TXT)
            return
        self.world = P.load_world(saves)
        self.s.update({"saves_dir": saves, "engine_dir": eng})
        save_settings(self.s)
        self.rows = []
        for team in self.world["teams"]:
            for wp in team.warriors:
                if wp.race == "Monster" or wp.raw.get("is_dead") or wp.raw.get("is_retired"):
                    continue
                self.rows.append({"p": wp, "a": None})
        mgrs = sorted({r["p"].manager for r in self.rows}, key=str.lower)
        self.mgr_cb["values"] = [ALL] + mgrs
        mine = next((m for m in mgrs if m.lower() == str(self.s.get("my_manager", "")).strip().lower()), None)
        if self.mgr_var.get() not in self.mgr_cb["values"] or self.mgr_var.get() == ALL:
            self.mgr_var.set(mine or ALL)
        self.say("Turn %s   |   %d teams, %d living warriors   |   rules read from %s" % (
            self.world["turn"], len(self.world["teams"]), len(self.rows), eng))
        self.refilter()

    @staticmethod
    def key(row):
        return (row["p"].team_id, row["p"].name)

    def analysis(self, row):
        if row["a"] is None:
            try:
                r = self.sim.get(self.key(row))
                row["a"] = M.analyze(self.eng, row["p"].raw, self.horizon_var.get(), r["ov"] if r else None,
                                     r["meas"] if r else None)
            except Exception as ex:                      # one odd record must not stop the list
                row["a"] = ex
        return row["a"]

    @staticmethod
    def _bad_queue(a):
        return sum(1 for _n, it, _v in a.queue if it is not None and it.status in (M.WASTED, M.MAXED))

    def refilter(self):
        if not self.world:
            return
        arena, mgr, q = ARENAS.get(self.arena_var.get()), self.mgr_var.get(), self.name_var.get().strip().lower()
        keep = self.key(self.shown[self.sel]) if self.sel is not None and self.sel < len(self.shown) else None
        rows = [r for r in self.rows if (not arena or r["p"].arena == arena) and (mgr == ALL or r["p"].manager == mgr)
                and (not q or q in r["p"].name.lower())]
        mode = self.sort_var.get()

        def sk(r):
            p = r["p"]
            if mode == SORTS[3]:
                return (p.name,)
            if mode in (SORTS[1], SORTS[2]):
                a = self.analysis(r)
                if isinstance(a, Exception):
                    return (0, p.name)
                score = len(a.wasted) if mode == SORTS[1] else (self._bad_queue(a) + (3 if not a.queue else 0)) * 10 + len(a.wasted)
                return (-score, p.name)
            return (p.manager.lower(), p.team_id, p.name)
        rows.sort(key=sk)
        self.shown = rows[:MAX_ROWS]
        self.sel = next((i for i, r in enumerate(self.shown) if self.key(r) == keep), None)
        extra = "" if len(rows) <= MAX_ROWS else "   (first %d shown; narrow the filters)" % MAX_ROWS
        self.count.config(text="%d warriors%s" % (len(self.shown), extra))
        self.draw_list()
        self.show_detail()

    # ------------------------------------------------------------------ the warrior card list
    def draw_list(self):
        c = self.lst
        c.delete("all")
        w = max(c.winfo_width(), 340) - 6
        y = 2
        H, GAP = 80, 8
        self._card_bg = {}
        for i, r in enumerate(self.shown):
            a = self.analysis(r)
            p = r["p"]
            sel = i == self.sel
            tag = "card%d" % i
            self._card_bg[i] = rrect(c, 2, y, w, y + H, 9, fill=theme.STONE if sel else theme.SLAB,
                                     outline=theme.BRASS if sel else theme.EDGE, width=2 if sel else 1, tags=(tag,))
            if isinstance(a, Exception):
                c.create_text(18, y + 14, text=p.name, anchor="w", font=self.f_name, fill=theme.BONE, tags=(tag,))
                c.create_text(18, y + 40, text="could not analyze", anchor="w", font=self.f_small, fill=theme.BLOOD_TXT, tags=(tag,))
            else:
                bad_q = self._bad_queue(a)
                state = theme.BLOOD_TXT if (a.wasted or bad_q or not a.queue) else GOOD
                c.create_rectangle(2, y + 10, 6, y + H - 10, fill=state, outline=state, tags=(tag,))
                info = self.sim.get(self.key(r), {}).get("info", {})
                right = 0
                if a.simulated and info:
                    t = "%d%%" % round(info.get("base", 0) * 100)
                    c.create_text(w - 12, y + 15, text=t, anchor="e", font=self.f_bold, fill=theme.BRASS, tags=(tag,))
                    right = self.f_bold.measure(t) + 10
                c.create_text(18, y + 15, text=fit(self.f_name, p.name.title(), w - 40 - right), anchor="w", font=self.f_name,
                              fill=theme.BONE, tags=(tag,))
                sub = "%s   |   %s   |   %s" % (p.race, p.primary_weapon, p.default_style)
                c.create_text(18, y + 35, text=fit(self.f_small, sub, w - 36), anchor="w", font=self.f_small, fill=theme.DUST, tags=(tag,))
                x = 18
                if a.wasted:
                    x += self._chip(c, x, y + 59, "%d wasted" % len(a.wasted), theme.BLOOD_TXT, theme.BAD_BG, tag) + 6
                if not a.queue:
                    x += self._chip(c, x, y + 59, "queue empty", theme.BLOOD_TXT, theme.BAD_BG, tag) + 6
                elif bad_q:
                    x += self._chip(c, x, y + 59, "%d bad queued" % bad_q, theme.BLOOD_TXT, theme.BAD_BG, tag) + 6
                else:
                    x += self._chip(c, x, y + 59, "queue ok", GOOD, theme.GOOD_BG, tag) + 6
                if a.simulated:
                    self._chip(c, x, y + 59, "tested", theme.BRASS, GOLD_BG, tag)
            c.tag_bind(tag, "<Button-1>", lambda _e, i=i: self.select(i))
            c.tag_bind(tag, "<Enter>", lambda _e, i=i: self._card_hover(i, True))
            c.tag_bind(tag, "<Leave>", lambda _e, i=i: self._card_hover(i, False))
            y += H + GAP
        if not self.shown:
            c.create_text(w // 2, 60, text="No warriors match these filters.", fill=theme.DUST, font=self.f_body)
        c.configure(scrollregion=(0, 0, w, y))

    def _chip(self, c, x, y, text, fg, bg, tag=""):
        wd = self.f_small.measure(text) + 14
        tg = (tag,) if tag else ()
        rrect(c, x, y - 10, x + wd, y + 10, 9, fill=bg, outline=fg, width=1, tags=tg)
        c.create_text(x + wd / 2, y, text=text, font=self.f_small, fill=fg, tags=tg)
        return wd

    def _card_hover(self, i, on):
        if i != self.sel and i in self._card_bg:
            self.lst.itemconfig(self._card_bg[i], fill=theme.STONE_HI if on else theme.SLAB)

    def select(self, i):
        self.sel = i
        self.draw_list()
        self.show_detail()

    def reanalyze_selected(self):
        for r in self.shown:
            r["a"] = None
        self.show_detail()

    # ------------------------------------------------------------------ the dossier
    def show_detail(self):
        self.cur = None
        if self.sel is not None and self.sel < len(self.shown):
            a = self.analysis(self.shown[self.sel])
            self.cur = None if isinstance(a, Exception) else a
        self.draw_detail()

    def _section(self, c, y, title, pad, width, note=""):
        c.create_text(pad, y, text=title, anchor="w", font=self.f_caps, fill=theme.BRASS)
        tw = self.f_caps.measure(title) + 14
        end = pad + width - (self.f_small.measure(note) + 14 if note else 0)
        c.create_line(pad + tw, y, end, y, fill=theme.EDGE)
        if note:
            c.create_text(pad + width, y, text=note, anchor="e", font=self.f_small, fill=theme.DUST)
        return y + 20

    def _pips(self, c, x, y, level, gain=0.0, size=9):
        """Nine skill-level pips: the level you have, then the expected gain, then empty."""
        for k in range(9):
            col = theme.EDGE
            if k < level:
                col = PIP_NOW
            elif k < level + gain - 1e-9:
                col = theme.BRASS if (k + 1 <= level + gain + 1e-9) else theme.BRASS_DK
            c.create_rectangle(x + k * (size + 3), y - size / 2, x + k * (size + 3) + size, y + size / 2, fill=col, outline=col)

    def draw_detail(self):
        c = self.det
        c.delete("all")
        self._rows_hit, self._cap = [], None
        W = max(c.winfo_width(), 560)
        pad = 8
        cw = W - 2 * pad - 8
        a = self.cur
        if a is None:
            c.create_oval(W / 2 - 40, 110, W / 2 + 40, 190, fill=theme.SLAB, outline=theme.EDGE, width=2)
            anvil(c, W / 2, 152, theme.BRASS_DK, theme.SLAB, 1.1)
            msg = "Pick a warrior from the list." if self.sel is None else "This warrior could not be analyzed."
            c.create_text(W / 2, 224, text=msg, font=self.f_h2, fill=theme.DUST)
            c.create_text(W / 2, 250, text="You will see what to train this turn, what is already wasted, and why.",
                          font=self.f_body, fill=theme.DUST)
            c.configure(scrollregion=(0, 0, W, 300))
            return
        row = self.shown[self.sel]
        p = row["p"]
        info = self.sim.get(self.key(row), {}).get("info", {})
        y = 6

        # --- hero
        rrect(c, pad, y, pad + cw, y + 126, 12, fill=theme.SLAB, outline=theme.EDGE)
        c.create_rectangle(pad, y + 16, pad + 5, y + 110, fill=theme.BRASS, outline=theme.BRASS)
        c.create_text(pad + 24, y + 28, text=fit(self.f_h1, a.name.title(), cw - 260), anchor="w", font=self.f_h1, fill=theme.BONE)
        sub = "%s   |   INT %d   CON %d   |   %s + %s   |   %s" % (a.race, a.int_, a.con, a.primary, a.secondary,
                                                                 ARENA_NAME.get(p.arena, p.arena))
        c.create_text(pad + 24, y + 56, text=fit(self.f_body, sub, cw - 230), anchor="w", font=self.f_body, fill=theme.DUST)
        if info:
            c.create_text(pad + cw - 22, y + 32, text="%d%%" % round(info["base"] * 100), anchor="e", font=self.f_num, fill=theme.BRASS)
            c.create_text(pad + cw - 22, y + 60, text="win rate in testing", anchor="e", font=self.f_small, fill=theme.DUST)
            c.create_text(pad + cw - 22, y + 74, text="vs %d challengers" % info.get("opponents", 0), anchor="e", font=self.f_small,
                          fill=theme.DUST)
        else:
            c.create_text(pad + cw - 22, y + 36, text="NOT TESTED YET", anchor="e", font=self.f_caps, fill=MUTED)
            c.create_text(pad + cw - 22, y + 54, text="rule-based estimate", anchor="e", font=self.f_small, fill=theme.DUST)
        bx, bw = pad + 24, min(cw - 48, 640)
        tot = sum(a.styles.values()) or 1.0
        x, legend = bx, []
        for k, (st, wt) in enumerate(sorted(a.styles.items(), key=lambda kv: -kv[1])):
            w_ = bw * wt / tot
            col = STYLE_COLOURS[k % len(STYLE_COLOURS)]
            c.create_rectangle(x, y + 78, x + max(2, w_ - 2), y + 90, fill=col, outline=col)
            legend.append((st, wt, col))
            x += w_
        lx = bx
        for st, wt, col in legend:
            t = "%s %d%%" % (st, round(wt * 100))
            if lx + self.f_small.measure(t) + 20 > bx + cw - 330:
                break
            c.create_rectangle(lx, y + 101, lx + 8, y + 109, fill=col, outline=col)
            c.create_text(lx + 13, y + 105, text=t, anchor="w", font=self.f_small, fill=theme.DUST)
            lx += self.f_small.measure(t) + 28
        sh = a.shares
        c.create_text(pad + cw - 22, y + 105, anchor="e", font=self.f_small, fill=theme.DUST,
                      text="parry %d%%   dodge %d%%   total kill %d%%" % (round(sh["parry"] * 100), round(sh["dodge"] * 100),
                                                                          round(sh["total_kill"] * 100)))
        y += 126 + 12
        notes = list(a.notes)
        if info and info.get("base", 0) >= 0.9:
            notes.append("This warrior already wins %d%% in testing, so there is little left to gain and small differences below are mostly noise." % round(info["base"] * 100))
        if info and info.get("opponents", 99) < 8:
            notes.append("Only %d opponents are available to this warrior in this arena, so the test is less reliable." % info["opponents"])
        for n in notes:
            t = c.create_text(pad + 4, y, text="Note: " + n, anchor="nw", font=self.f_small, fill=theme.BLOOD_TXT, width=cw)
            y = c.bbox(t)[3] + 6

        # --- this turn: consecutive identical sessions share one card
        y = self._section(c, y + 10, "TRAIN THIS TURN", pad, cw, "3 sessions per turn") + 6
        groups = []
        for it, lvl in a.best_queue:
            if groups and groups[-1][0] is it:
                groups[-1][1] += 1
            else:
                groups.append([it, 1, lvl])
        if not groups:
            c.create_text(pad + 4, y + 8, text="Nothing worth training: everything useful is maxed.", anchor="w", font=self.f_body,
                          fill=theme.DUST)
            y += 30
        else:
            gap = 12
            cardw = min(330.0, (cw - gap * (len(groups) - 1)) / len(groups))
            h = 172
            done = 0
            for k, (it, n, lvl) in enumerate(groups):
                x0 = pad + k * (cardw + gap)
                rrect(c, x0, y, x0 + cardw, y + h, 12, fill=theme.SLAB, outline=theme.BRASS if k == 0 else theme.EDGE,
                      width=2 if k == 0 else 1)
                c.create_text(x0 + 16, y + 34, text=str(done + 1) if n == 1 else "%d-%d" % (done + 1, done + n), anchor="w",
                              font=self.f_num, fill=theme.BRASS_DK)
                done += n
                if n > 1:
                    t = "x%d sessions" % n
                    self._chip(c, x0 + cardw - 16 - self.f_small.measure(t) - 14, y + 22, t, theme.BRASS, GOLD_BG)
                c.create_text(x0 + 16, y + 68, text=fit(self.f_h2, short(it.label), cardw - 32), anchor="w", font=self.f_h2,
                              fill=theme.BONE)
                lv = ("level %.1f" % lvl) if lvl != int(lvl) else ("level %d" % lvl)
                c.create_text(x0 + 16, y + 90, text="%s   |   %.0f%% to succeed" % (lv, it.chance), anchor="w", font=self.f_small,
                              fill=theme.DUST)
                c.create_rectangle(x0 + 16, y + 102, x0 + cardw - 16, y + 108, fill=theme.EDGE, outline=theme.EDGE)
                c.create_rectangle(x0 + 16, y + 102, x0 + 16 + (cardw - 32) * it.chance / 100.0, y + 108, fill=theme.BRASS,
                                   outline=theme.BRASS)
                if it.measured is not None:
                    c.create_text(x0 + 16, y + 124, text="+%.1f win points per level (tested)" % it.measured, anchor="w",
                                  font=self.f_bold, fill=GOOD)
                else:
                    c.create_text(x0 + 16, y + 124, text="estimate: not tested yet", anchor="w", font=self.f_small, fill=MUTED)
                t = c.create_text(x0 + 16, y + 138, text=it.why[0], anchor="nw", font=self.f_small, fill=theme.DUST, width=cardw - 32)
                bb = c.bbox(t)
                if bb and bb[3] > y + h - 6:                      # keep long reasons inside the card
                    c.itemconfig(t, text=fit(self.f_small, it.why[0], (cardw - 32) * 1.8))
            y += h + 14

        # --- current queue
        y = self._section(c, y + 6, "QUEUED RIGHT NOW", pad, cw) + 6
        if not a.queue:
            rrect(c, pad, y, pad + cw, y + 42, 8, fill=theme.BAD_BG, outline=theme.BLOOD_TXT)
            c.create_text(pad + 16, y + 21, text="Nothing is queued: this warrior will not train this turn.", anchor="w",
                          font=self.f_bold, fill=theme.BLOOD_TXT)
            y += 54
        else:
            for k, (nm, it, verdict) in enumerate(a.queue):
                st = it.status if it is not None else M.WASTED
                col = VERDICT.get(st, MUTED)
                bad = st in (M.WASTED, M.MAXED, M.LOW)
                rrect(c, pad, y, pad + cw, y + 40, 8, fill=theme.BAD_BG if st in (M.WASTED, M.MAXED) else theme.SLAB,
                      outline=col if bad else theme.EDGE)
                c.create_text(pad + 16, y + 20, text=str(k + 1), anchor="w", font=self.f_h2, fill=theme.BRASS_DK)
                c.create_text(pad + 40, y + 20, text=fit(self.f_bold, short(nm), 220), anchor="w", font=self.f_bold, fill=theme.BONE)
                label = "Already maxed" if st == M.MAXED else st
                wchip = self._chip(c, pad + cw - 16 - self.f_small.measure(label) - 14, y + 20, label, col, theme.PIT)
                room = cw - 330 - wchip
                if bad and k < len(a.best_queue):
                    c.create_text(pad + cw - 28 - wchip, y + 20, anchor="e", font=self.f_small, fill=theme.DUST,
                                  text=fit(self.f_small, "better: " + short(a.best_queue[k][0].label), room))
                elif it is not None and it.why:
                    c.create_text(pad + cw - 28 - wchip, y + 20, anchor="e", font=self.f_small, fill=theme.DUST,
                                  text=fit(self.f_small, it.why[0], room))
                y += 48
            y += 4

        # --- wasted so far
        if a.wasted:
            y = self._section(c, y + 6, "TRAINING ALREADY WASTED", pad, cw, "levels that cannot work for this build") + 6
            for it in a.wasted:
                rrect(c, pad, y, pad + cw, y + 52, 8, fill=theme.BAD_BG, outline="#6B2A24")
                c.create_rectangle(pad, y + 9, pad + 4, y + 43, fill=theme.BLOOD_TXT, outline=theme.BLOOD_TXT)
                c.create_text(pad + 18, y + 18, text="%s   level %d" % (short(it.label), it.level), anchor="w", font=self.f_bold,
                              fill=theme.BONE)
                c.create_text(pad + cw - 16, y + 18, text="about %d sessions spent" % round(it.sunk), anchor="e", font=self.f_small,
                              fill=theme.BLOOD_TXT)
                c.create_text(pad + 18, y + 37, text=fit(self.f_small, it.why[0], cw - 40), anchor="w", font=self.f_small,
                              fill=theme.DUST)
                y += 60
            y += 4

        # --- ranked options
        ranked = [i for i in a.items if i.status not in (M.WASTED, M.MAXED)]
        shown = ranked if self.show_all else ranked[:12]
        y = self._section(c, y + 6, "EVERY OPTION, BEST FIRST", pad, cw, "bar = chance x worth") + 6
        top = max((i.score for i in shown), default=1.0) or 1.0
        lab_w, pip_w, right_w = 200, 9 * 12 + 14, 120
        bar_x0 = pad + 16 + lab_w + pip_w
        bar_w = max(60, cw - 32 - lab_w - pip_w - right_w)
        for i in shown:
            col = VERDICT.get(i.status, MUTED)
            rrect(c, pad, y, pad + cw, y + 32, 7, fill=theme.SLAB, outline=theme.EDGE)
            c.create_text(pad + 16, y + 16, text=fit(self.f_body, short(i.label) + (" *" if "main weapon" in i.label else ""), lab_w - 10),
                          anchor="w", font=self.f_body, fill=theme.BONE)
            if i.kind == "skill":
                self._pips(c, pad + 16 + lab_w, y + 16, i.level)
            else:
                c.create_text(pad + 16 + lab_w, y + 16, text="attribute %d" % i.level, anchor="w", font=self.f_small, fill=theme.DUST)
            c.create_rectangle(bar_x0, y + 11, bar_x0 + bar_w, y + 21, fill=theme.EDGE, outline=theme.EDGE)
            bl = bar_w * (i.score / top)
            c.create_rectangle(bar_x0, y + 11, bar_x0 + bl, y + 21, fill=col, outline=col)
            if i.measured is not None:
                dx = bar_x0 + min(bar_w - 12, bl + 12)
                c.create_polygon(dx - 6, y + 16, dx, y + 10, dx + 6, y + 16, dx, y + 22, fill=theme.BRASS, outline=theme.BRASS)
            rx = pad + cw - 14
            c.create_text(rx, y + 16, text="%.0f%%" % i.chance, anchor="e", font=self.f_small, fill=theme.DUST)
            if i.measured is not None:
                c.create_text(rx - 46, y + 16, text="%+.1f" % i.measured, anchor="e", font=self.f_bold, fill=GOOD)
            self._rows_hit.append((y, y + 32, self._why_text(i)))
            y += 38
        more = len(ranked) - len(shown)
        if more > 0 or (self.show_all and len(ranked) > 12):
            t = c.create_text(pad + 4, y + 10, anchor="w", font=self.f_bold, fill=theme.BRASS,
                              text=("Show %d more options" % more) if more > 0 else "Show fewer")
            c.tag_bind(t, "<Button-1>", lambda _e: self._toggle_all())
            c.tag_bind(t, "<Enter>", lambda _e: c.config(cursor="hand2"))
            c.tag_bind(t, "<Leave>", lambda _e: c.config(cursor=""))
        self._cap = c.create_text(pad + cw, y + 10, anchor="e", font=self.f_small, fill=theme.DUST,
                                  text="* main weapon.   Hover a row for the reason. Gold diamond = tested; number = win points per level.")
        y += 38

        # --- roadmap
        if a.roadmap:
            y = self._section(c, y + 6, "ROADMAP: NEXT %d TURNS" % self.horizon_var.get(), pad, cw, "expected levels") + 6
            for r in a.roadmap:
                it = r["item"]
                rrect(c, pad, y, pad + cw, y + 32, 7, fill=theme.SLAB, outline=theme.EDGE)
                c.create_text(pad + 16, y + 16, text=fit(self.f_body, short(it.label) + (" *" if "main weapon" in it.label else ""), lab_w - 10),
                              anchor="w", font=self.f_body, fill=theme.BONE)
                if it.kind == "skill":
                    self._pips(c, pad + 16 + lab_w, y + 16, r["start"], r["end"] - r["start"])
                c.create_text(pad + cw - 16, y + 16, anchor="e", font=self.f_small, fill=theme.DUST,
                              text="%d sessions   |   level %g to about %.1f" % (r["sessions"], r["start"], r["end"]))
                y += 38
            y += 6
        c.configure(scrollregion=(0, 0, W, y + 20))

    @staticmethod
    def _why_text(i):
        bits = [short(i.label) + ":", i.why[0]]
        if len(i.why) > 1:
            bits.append(i.why[1])
        if i.measured is not None:
            bits.append("Tested: %+.1f +/- %.1f win points per level." % (i.measured, i.se))
        return "  ".join(bits)

    def _toggle_all(self):
        self.show_all = not self.show_all
        self.draw_detail()

    def _hover(self, e):
        if self._cap is None:
            return
        y = self.det.canvasy(e.y)
        for y0, y1, t in self._rows_hit:
            if y0 <= y <= y1:
                self.det.itemconfig(self._cap, text=fit(self.f_small, t, max(300, self._w_det - 150)), fill=theme.BONE)
                return

    # ------------------------------------------------------------------ measuring by fighting
    def selected_row(self):
        return self.shown[self.sel] if self.sel is not None and self.sel < len(self.shown) else None

    def measure_selected(self):
        row = self.selected_row()
        if row is None:
            messagebox.showinfo("Training Advisor", "Pick a warrior in the list first.")
            return
        self.start_measuring([row])

    def measure_all(self):
        rows = self.shown[:MAX_ROWS]
        if not rows:
            return
        mins = len(rows) * max(0.2, self.fights_var.get() / 6000.0)
        if len(rows) > 3 and not messagebox.askyesno(
                "Training Advisor", "Measure %d warriors? At %d fights per test this takes roughly %d minutes. You can cancel "
                "at any time and keep what is done." % (len(rows), self.fights_var.get(), max(1, round(mins)))):
            return
        self.start_measuring(rows)

    def start_measuring(self, rows):
        if self.busy or not self.eng:
            return
        self.busy, self.stop = True, False
        self.t_start = time.time()
        self.set_progress(0.0, "Starting...")
        for b in (self.meas_btn, self.meas_all_btn):
            b.config(state="disabled")
        self.cancel_btn.config(state="normal")
        per_test, ed, saves = int(self.fights_var.get()), self.engine_var.get().strip(), self.saves_var.get().strip()
        threading.Thread(target=self._measure_thread, args=(rows, per_test, ed, saves, int(self.horizon_var.get())),
                         daemon=True).start()
        self.after(150, self.poll_measuring)

    def set_progress(self, frac, text):
        """Progress bar, percent and time left. frac is 0..1 across every warrior being measured."""
        frac = max(0.0, min(1.0, frac))
        self.bar["value"] = frac * 100
        self.pct.config(text="%d%%" % round(frac * 100))
        eta = ""
        if self.busy and frac > 0.02:
            left = (time.time() - self.t_start) * (1 - frac) / frac
            eta = "  ~%d:%02d left" % divmod(int(left), 60) if left < 3600 else "  ~%dh %02dm left" % (left // 3600, (left % 3600) // 60)
        self.prog.config(text=text + eta)

    def cancel(self):
        self.stop = True
        self.prog.config(text="Cancelling after the current test...")

    def _measure_thread(self, rows, per_test, ed, saves, turns):
        # runs off the main thread: it must not touch any Tk variable or widget, only the queue
        done = 0
        for n, row in enumerate(rows, 1):
            if self.stop:
                break
            p = row["p"]
            try:
                a = M.analyze(self.eng, p.raw, turns)
                label = "%s (%d of %d)" % (p.name, n, len(rows))
                meas, info = SIM.measure(self.eng, ed, saves, p.arena, p.team_id, p.raw, a.items, per_test=per_test,
                                         progress=lambda i, t, lb=label, k=n: self.q.put(
                                             ("prog", ((k - 1) + i / float(t)) / len(rows), "%s: test %d of %d" % (lb, i, t))),
                                         cancel=lambda: self.stop)
                if info.get("error"):
                    if not self.stop:
                        self.q.put(("note", "%s: %s" % (p.name, info["error"])))
                    continue
                self.q.put(("result", self.key(row), {"ov": SIM.blend(a.items, meas), "meas": meas, "info": info}))
                done += 1
            except Exception as ex:                       # one bad warrior must not stop the batch
                self.q.put(("note", "%s: could not measure (%s)" % (p.name, ex)))
        self.q.put(("done", done))

    def poll_measuring(self):
        finished = dirty = False
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "prog":
                    self.set_progress(m[1], m[2])
                elif m[0] == "note":
                    self.say(m[1], theme.BLOOD_TXT)
                elif m[0] == "result":
                    self.sim[m[1]] = m[2]
                    for r in self.shown:
                        if self.key(r) == m[1]:
                            r["a"] = None
                    dirty = True
                elif m[0] == "done":
                    finished = True
                    self.busy = False                      # so the final message carries no "time left"
                    self.set_progress(1.0 if not self.stop else self.bar["value"] / 100.0,
                                      "Measured %d warrior%s%s." % (m[1], "" if m[1] == 1 else "s", " (cancelled)" if self.stop else ""))
        except queue.Empty:
            pass
        if dirty or finished:
            self.draw_list()
            self.show_detail()
        if finished:
            for b in (self.meas_btn, self.meas_all_btn):
                b.config(state="normal")
            self.cancel_btn.config(state="disabled")
        else:
            self.after(150, self.poll_measuring)

    # ------------------------------------------------------------------ output
    def copy(self):
        if not self.cur:
            return
        self.clipboard_clear()
        self.clipboard_append(M.render_text(self.cur, self.horizon_var.get()))
        self.say("Plan for %s copied." % self.cur.name)

    def copy_queue(self):
        if not self.cur or not self.cur.best_queue:
            return
        names = [short(it.label) for it, _l in self.cur.best_queue]
        self.clipboard_clear()
        self.clipboard_append(", ".join(names))
        self.say("Suggested queue for %s copied: %s" % (self.cur.name, ", ".join(names)))

    def save_all(self):
        if not self.shown:
            return
        path = filedialog.asksaveasfilename(defaultextension=".txt", initialfile="training_plans.txt",
                                            filetypes=[("Text file", "*.txt")])
        if not path:
            return
        parts = []
        for r in self.shown[:MAX_ROWS]:
            a = self.analysis(r)
            if not isinstance(a, Exception):
                parts.append(M.render_text(a, self.horizon_var.get()))
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(("\n\n" + "=" * 78 + "\n\n").join(parts))
        except OSError as ex:
            messagebox.showerror("Training Advisor", "Could not save: %s" % ex)
            return
        self.say("Saved %d plans to %s" % (len(parts), path))


def main():
    root = tk.Tk()
    root.title("Bloodspire Training Advisor")
    theme.apply(root)
    # fit the screen: Tk reports logical pixels, and the taskbar needs room at the bottom
    root.geometry("%dx%d+20+10" % (min(1360, root.winfo_screenwidth() - 60), min(860, int(root.winfo_screenheight() * 0.90))))
    App(root)
    root.minsize(1000, 600)
    root.mainloop()


if __name__ == "__main__":
    main()
