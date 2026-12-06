"""Bloodspire Replacement Builder.

Enter the random 55-point roll of a new warrior; the tool learns from the warriors in your saves folder and suggests
where to spend the 16 extra points, as up to three graded builds with the best first.

Run:  python replacement_builder.py
"""
import json
import os
import sys
import tkinter as tk
from tkinter import filedialog, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rb_data as D      # noqa: E402
import rb_game as G      # noqa: E402
import rb_train as P     # noqa: E402
import rb_model as M     # noqa: E402
import rb_theme as T     # noqa: E402
import rb_picks as K     # noqa: E402

SETTINGS = os.path.join(HERE, "settings.json")
PICKS = os.path.join(HERE, "picks.json")
GRADE_NOTE = {"A": "A = top 10%", "B": "B = top 30%", "C": "C = about average", "D": "D = below average", "E": "E = bottom 20%"}
GRADE_COLOR = {"A": T.BRASS, "B": "#8DC27A", "C": T.BONE, "D": "#D9A15C", "E": T.BLOOD_TXT}


# ----------------------------------------------------------------------------- tooltips
class Tip:
    def __init__(self, widget, text):
        self.w, self.text, self.tw, self.job = widget, text, None, None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress>", self._leave, add="+")

    def _enter(self, _e):
        self.job = self.w.after(450, self._show)

    def _show(self):
        if self.tw:
            return
        x, y = self.w.winfo_rootx() + 12, self.w.winfo_rooty() + self.w.winfo_height() + 6
        self.tw = tk.Toplevel(self.w)
        self.tw.wm_overrideredirect(True)
        self.tw.wm_geometry("+%d+%d" % (x, y))
        tk.Label(self.tw, text=self.text, justify="left", wraplength=340, bg=T.STONE, fg=T.BONE, bd=1, relief="solid",
                 padx=8, pady=5, font=(T.FONT_UI, 9)).pack()

    def _leave(self, _e=None):
        if self.job:
            self.w.after_cancel(self.job)
            self.job = None
        if self.tw:
            self.tw.destroy()
            self.tw = None


def tip(widget, text):
    Tip(widget, text)
    return widget


# ----------------------------------------------------------------------------- settings
def default_saves_dir():
    for rel in (("..", "ChallengeFinder", "server_data"), ("..", "..", "saves"), ("..", "saves"), ("saves",)):
        p = os.path.normpath(os.path.join(HERE, *rel))
        if D.check_saves_dir(p)[0]:
            return p
    return ""


def load_settings():
    s = {"saves_dir": "", "my_names": "The Punisher", "scope": "blend", "min_fights": 6, "mine_weight": 3.0,
         "w_win": 0.6, "w_kills": 0.2, "w_length": 0.2, "extra_dirs": [], "engine_dir": "", "race": "Human", "any_race": True, "count": 3, "roll": [11, 9, 10, 9, 8, 8]}
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            s.update(json.load(f))
    except (OSError, ValueError):
        pass
    # Manager Hub shared settings (environment variables) override the saved values when set.
    for key, var in (("saves_dir", "BS_SAVES_DIR"), ("engine_dir", "BS_ENGINE_DIR"), ("my_names", "BS_MANAGER")):
        if os.environ.get(var):
            s[key] = os.environ[var]
    if not s.get("engine_dir") or not os.path.exists(os.path.join(s["engine_dir"], "races.py")):
        s["engine_dir"] = G.default_engine_dir()
    if not s["saves_dir"] or not D.check_saves_dir(s["saves_dir"])[0]:
        s["saves_dir"] = s["saves_dir"] if s["saves_dir"] else default_saves_dir()
    return s


class ScrollFrame(ttk.Frame):
    """A frame that scrolls vertically. Put widgets in `.body`. The mouse wheel works while the pointer is over it."""

    def __init__(self, master):
        super().__init__(master)
        self.canvas = tk.Canvas(self, bg=T.PIT, highlightthickness=0, bd=0)
        self.sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.sb.set)
        self.sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = ttk.Frame(self.canvas, padding=(0, 0, 12, 10))
        self._win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        for w in (self, self.canvas, self.body):
            w.bind("<Enter>", self._grab, add="+")
            w.bind("<Leave>", self._release, add="+")

    def _grab(self, _e=None):
        self.canvas.bind_all("<MouseWheel>", self._wheel)

    def _release(self, _e=None):
        self.canvas.unbind_all("<MouseWheel>")

    def _wheel(self, e):
        if self.body.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Bloodspire Replacement Builder")
        T.apply(self)
        T.set_window_icon(self)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(1180, sw - 24), min(800, sh - 110)
        self.geometry("%dx%d+%d+0" % (w, h, max(0, (sw - w) // 2)))
        self.minsize(900, 560)
        self.s = load_settings()
        self.advisor = None
        self.results = []

        T.Masthead(self, "Replacement Builder").pack(fill="x")
        self.slot = None                                # the empty slot chosen below, if any
        self.slots = []
        srow = ttk.Frame(self)
        srow.pack(fill="x", padx=12, pady=(4, 0))
        ttk.Label(srow, text="Replacing").pack(side="left")
        self.slot_var = tk.StringVar(value=NO_SLOT)
        self.slot_cb = ttk.Combobox(srow, textvariable=self.slot_var, values=[NO_SLOT], state="readonly", width=60)
        self.slot_cb.pack(side="left", padx=6)
        self.slot_cb.bind("<<ComboboxSelected>>", lambda _e: self._slot_changed())
        tip(self.slot_cb, "Slots on your teams where the warrior died or retired, read from your saves. Pick one and Record my pick "
            "remembers which slot the new warrior is for. It only labels the pick; it does not change the suggestions.")
        self.slot_note = ttk.Label(srow, text="", style="Hint.TLabel")
        self.slot_note.pack(side="left")
        self.err = tk.Label(self, text="", bg=T.PIT, fg=T.BLOOD_TXT, anchor="w", justify="left", wraplength=1000)
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=10, pady=(6, 10))
        self.tab_build, self.tab_picks, self.tab_hist, self.tab_ins, self.tab_set, self.tab_help = (ttk.Frame(self.nb, padding=10) for _ in range(6))
        for t, n in ((self.tab_build, "Build"), (self.tab_picks, "My picks"), (self.tab_hist, "History"), (self.tab_ins, "Insights"),
                     (self.tab_set, "Settings"), (self.tab_help, "How it works")):
            self.nb.add(t, text=n)
        self._build_tab()
        self._picks_tab()
        self._history_tab()
        self._insights_tab()
        self._settings_tab()
        self._help_tab()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(150, self.learn)

    # ------------------------------------------------------------------ learning
    def learn(self):
        self.err.pack_forget()
        ok, msg = D.check_saves_dir(self.s["saves_dir"])
        if not ok:
            self._show_error("Saves folder problem: %s Open the Settings tab and choose the folder." % msg)
            self.nb.select(self.tab_set)
            self.advisor = None
            self._refresh_views()
            return
        self.config(cursor="watch")
        self.update_idletasks()
        try:
            folders = [self.s["saves_dir"]] + [d for d in self.s.get("extra_dirs", []) if d and D.check_saves_dir(d)[0]]
            builds, info = D.load_builds(folders)
            self.builds = builds
            names = [n.strip() for n in self.s["my_names"].split(",") if n.strip()]
            cfg = {k: self.s[k] for k in ("scope", "min_fights", "mine_weight", "w_win", "w_kills", "w_length")}
            self.game = G.load(self.s.get("engine_dir") or None)
            self.effects = None
            cur = os.path.join(HERE, "game_curves.json")
            if os.path.exists(cur):
                try:
                    self.effects = P.Prior(cur, game=self.game)          # measured attribute levels + the game's training rules
                except Exception:
                    self.effects = None
            if self.effects is None:
                self.effects = M.Effects.load(os.path.join(HERE, "game_effects.json"))
            self.gear_fx = M.load_gear_effects(os.path.join(HERE, "game_gear.json"))
            self.advisor = M.Advisor(builds, names, cfg, game=self.game, effects=self.effects, gear_fx=self.gear_fx)
            self.info = info
        finally:
            self.config(cursor="")
        if not self.advisor.ok:
            self._show_error(self.advisor.problem)
        self._refresh_views()

    def _show_error(self, text):
        self.err.config(text=text)
        self.err.pack(fill="x", padx=12, before=self.nb)

    def _load_slots(self):
        try:
            names = [n.strip() for n in self.s["my_names"].split(",") if n.strip()]
            self.slots = D.empty_slots(self.s["saves_dir"], names, self.s.get("extra_dirs", []))
        except Exception:
            self.slots = []
        labels = [NO_SLOT] + ["%s: replace %s (%s)" % (x["team"], x["replaces"], x["arena"]) for x in self.slots]
        self.slot_cb["values"] = labels
        if self.slot_var.get() not in labels:
            self.slot_var.set(NO_SLOT)
        self._slot_changed()
        self.slot_note.config(text="" if self.slots else "(none found for: %s. Names are set in Settings > My names)" % (self.s["my_names"] or "nobody"))

    def _slot_changed(self):
        i = self.slot_cb.current()
        self.slot = self.slots[i - 1] if i >= 1 and i - 1 < len(self.slots) else None

    def _refresh_views(self):
        self._load_slots()
        a = self.advisor
        if a and a.ok:
            self.status.config(text="Learning from %d warriors (%d of them yours). Model confidence: %s." %
                               (len(a.pool), a.mine_count, a.confidence_text()))
        else:
            self.status.config(text="No data loaded.")
        self._fill_history()
        self._fill_picks()
        self._fill_insights()
        self.results = []
        self._show_results([])

    # ------------------------------------------------------------------ Build tab
    def _build_tab(self):
        t = self.tab_build
        left = ttk.Frame(t)
        left.pack(side="left", fill="y", padx=(0, 14))
        ttk.Label(left, text="1. Race", style="Big.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        self.race = tk.StringVar(value=self.s.get("race", "Human"))
        self.any_race = tk.BooleanVar(value=bool(self.s.get("any_race", True)))
        self.race_cb = ttk.Combobox(left, textvariable=self.race, values=D.RACES, state="readonly", width=16)
        tip(self.race_cb, "The race of the new warrior. The three builds will all be this race.")
        self.race_cb.grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 4))
        tip(ttk.Checkbutton(left, text="Any race: let the tool choose", variable=self.any_race, command=self._race_mode),
            "Tick this if you do not care about the race. The tool then looks at every example in your history and suggests the "
            "best race together with each build.").grid(row=2, column=0, columnspan=3, sticky="w", pady=(0, 10))
        ttk.Label(left, text="2. The random roll", style="Big.TLabel").grid(row=3, column=0, columnspan=3, sticky="w", pady=(0, 4))
        self.vars = {}
        for i, a in enumerate(D.ATTRS):
            ttk.Label(left, text=a.capitalize()).grid(row=4 + i, column=0, sticky="w", pady=2)
            v = tk.IntVar(value=self.s["roll"][i] if i < len(self.s["roll"]) else 9)
            v.trace_add("write", lambda *_: self._sum())
            sp = ttk.Spinbox(left, from_=D.ROLL_MIN, to=D.ROLL_MAX, textvariable=v, width=5)
            tip(sp, "Rolled %s, from %d to %d. All six must add up to %d." % (a, D.ROLL_MIN, D.ROLL_MAX, D.ROLL_TOTAL))
            sp.grid(row=4 + i, column=1, padx=8)
            self.vars[a] = v
        self.sum_lbl = ttk.Label(left, text="")
        self.sum_lbl.grid(row=10, column=0, columnspan=3, sticky="w", pady=(6, 8))
        self.count = tk.IntVar(value=int(self.s.get("count", 3)))
        ttk.Label(left, text="Builds to show").grid(row=10, column=2, sticky="e")
        tip(ttk.Spinbox(left, from_=1, to=20, textvariable=self.count, width=4),
            "How many suggested builds to list, from 1 to 20. They are ranked best first; later ones differ a little more from the best.").grid(
            row=11, column=2, sticky="e")
        self.go = tip(ttk.Button(left, text="Suggest builds", style="Accent.TButton", command=self.analyze),
                      "Find the best builds for this roll. With a race chosen they are all that race; with Any race ticked the tool picks the race too.")
        self.go.grid(row=11, column=0, columnspan=2, sticky="ew")
        tip(ttk.Button(left, text="Clear results", command=lambda: self._show_results([])), "Empty the results list.").grid(
            row=12, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        ttk.Label(left, text="Rules: add exactly %d points, at most %d to one stat, none above %d." %
                  (D.EXTRA_POINTS, D.MAX_ADD, D.STAT_CEILING), wraplength=210, style="Hint.TLabel").grid(row=13, column=0, columnspan=3, sticky="w", pady=(12, 0))
        self.status = ttk.Label(left, text="", wraplength=210, style="Hint.TLabel")
        self._race_mode()
        self.status.grid(row=14, column=0, columnspan=3, sticky="w", pady=(10, 0))

        right = ttk.Frame(t)
        right.pack(side="left", fill="both", expand=True)
        ttk.Label(right, text="3. Suggested builds (best first)", style="Big.TLabel").pack(anchor="w")
        cols = ("pick", "race", "grade", "conf", "win", "str", "dex", "con", "int", "pre", "siz", "match")
        tfr = ttk.Frame(right)
        self.tree = ttk.Treeview(tfr, columns=cols, show="headings", height=4, selectmode="browse")
        tsb = ttk.Scrollbar(tfr, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tsb.set)
        heads = {"pick": ("Pick", 80), "race": ("Race", 90), "grade": ("Grade", 52), "conf": ("Confidence", 100), "win": ("Est. win", 62), "str": ("STR", 62), "dex": ("DEX", 62),
                 "con": ("CON", 62), "int": ("INT", 62), "pre": ("PRE", 62), "siz": ("SIZ", 62), "match": ("Similar warriors", 120)}
        for c, (txt, wd) in heads.items():
            self.tree.heading(c, text=txt)
            self.tree.column(c, width=wd, anchor="w" if c in ("pick", "race") else "center", stretch=c == "match")
        for g, col in GRADE_COLOR.items():
            self.tree.tag_configure("g" + g, foreground=col)
        tfr.pack(fill="x", pady=(4, 4))
        tsb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="x", expand=True)
        self.rollchk = ttk.Label(right, text="", wraplength=900, justify="left", style="Hint.TLabel")
        self.rollchk.pack(fill="x", pady=(0, 6))
        tip(self.tree, "Select a build to see why it was chosen. Grade = how good the build is. Confidence = how far to trust that "
            "grade. Stat numbers show the final value and, in brackets, the points added to the roll.")
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._detail())
        bar = ttk.Frame(right)
        bar.pack(fill="x")
        tip(ttk.Button(bar, text="Copy selected build", command=self.copy_build), "Copy the final stats and the points to add, "
            "ready to type into the client.").pack(side="left")
        tip(ttk.Button(bar, text="Record my pick", command=self.record_pick), "Save this build on the My picks tab. Once the warrior has fought, "
            "that tab finds it in the saves and compares how it did with what the tool predicted.").pack(side="left", padx=(8, 0))
        self.copied = ttk.Label(bar, text="", style="Hint.TLabel")
        self.copied.pack(side="left", padx=10)
        self.detail = tk.Text(right, wrap="word", bg=T.SLAB, fg=T.BONE, relief="flat", padx=12, pady=10, font=(T.FONT_UI, 10),
                              insertbackground=T.BONE, height=10)
        dsb = ttk.Scrollbar(right, command=self.detail.yview)
        self.detail.configure(yscrollcommand=dsb.set)
        dsb.pack(side="right", fill="y", pady=(8, 0))
        self.detail.pack(side="left", fill="both", expand=True, pady=(8, 0))
        for tag, kw in (("h", {"font": (T.FONT_SERIF, 14, "bold"), "foreground": T.BRASS}), ("b", {"font": (T.FONT_UI, 10, "bold")}),
                        ("dim", {"foreground": T.DUST}), ("warn", {"foreground": T.BLOOD_TXT}),
                        ("sub", {"font": (T.FONT_UI, 11, "bold"), "foreground": T.BONE}), ("mono", {"font": (T.FONT_MONO, 10)}), ("monodim", {"font": (T.FONT_MONO, 10), "foreground": T.DUST})):
            self.detail.tag_configure(tag, **kw)
        self._show_results([])
        self._sum()

    def _race_mode(self):
        self.race_cb.config(state="disabled" if self.any_race.get() else "readonly")

    def _roll(self):
        out = {}
        for a in D.ATTRS:
            try:
                out[a] = int(self.vars[a].get())
            except (tk.TclError, ValueError):
                return None
        return out

    def _sum(self):
        r = self._roll()
        if r is None:
            self.sum_lbl.config(text="Enter a whole number in every box.", foreground=T.BLOOD_TXT)
            return False
        total = sum(r.values())
        bad = [a for a, v in r.items() if not D.ROLL_MIN <= v <= D.ROLL_MAX]
        if total != D.ROLL_TOTAL:
            self.sum_lbl.config(text="Roll total: %d (must be %d)" % (total, D.ROLL_TOTAL), foreground=T.BLOOD_TXT)
        elif bad:
            self.sum_lbl.config(text="Each stat must be %d to %d." % (D.ROLL_MIN, D.ROLL_MAX), foreground=T.BLOOD_TXT)
        else:
            self.sum_lbl.config(text="Roll total: %d  OK" % total, foreground="#8DC27A")
            return True
        return False

    def analyze(self):
        if not (self.advisor and self.advisor.ok):
            self._show_error("There is no learned data yet. Check the Settings tab.")
            return
        if not self._sum():
            return
        roll = self._roll()
        try:
            n = max(1, min(20, int(self.count.get())))
        except (tk.TclError, ValueError):
            n = 3
        self.count.set(n)
        self.s["count"] = n
        self.tree.configure(height=min(max(n, 4), 8))
        self.rollchk.config(text="Checking the roll against a re-roll...", foreground=T.DUST)
        self.update_idletasks()
        fixed = None if self.any_race.get() else self.race.get()
        self.results = self.advisor.suggest(roll, fixed, count=n)
        self._roll_banner(self.advisor.roll_check(roll, fixed))
        self._show_results(self.results)
        self.s["roll"] = [roll[a] for a in D.ATTRS]
        self.s["race"], self.s["any_race"] = self.race.get(), bool(self.any_race.get())

    def _roll_banner(self, rc):
        if not rc:
            self.rollchk.config(text="")
            return
        who = "a %s" % rc["race"] if rc["fixed_race"] else "its best race (%s)" % rc["race"]
        base = ("Roll check: the best build from this roll is worth about %.0f%% wins as %s. A re-roll averages %.0f%% (most re-rolls land "
                "between %.0f%% and %.0f%%), and %d%% of re-rolls would be better than this roll. " %
                (rc["now"], who, rc["mean"], rc["p10"], rc["p90"], int(round(rc["p_better"] * 100))))
        if rc["verdict"] == "keep":
            self.rollchk.config(text=base + "KEEP this roll: a re-roll is unlikely to beat it, and you must accept whatever the re-roll gives.",
                                foreground=T.BRASS)
        elif rc["verdict"] == "reroll":
            self.rollchk.config(text=base + "USE YOUR RE-ROLL: most re-rolls beat this one. You get one re-roll and must keep the result.",
                                foreground=T.BLOOD_TXT)
        else:
            self.rollchk.config(text=base + "CLOSE CALL: a re-roll is about as likely to be worse as better, so keeping this roll is the safe choice.",
                                foreground=T.BONE)

    def _show_results(self, res):
        self.tree.delete(*self.tree.get_children())
        self.detail.config(state="normal")
        self.detail.delete("1.0", "end")
        if not res:
            self.detail.insert("end", "Enter the roll and press Suggest builds.\n\n", "h")
            self.detail.insert("end", "You will get up to three complete builds, each with its own race, a grade from A to E and a "
                               "confidence score, best first. Select one to see the reasoning and the warriors it resembles.", "dim")
            self.detail.config(state="disabled")
            return
        roll = self._roll()
        for r in res:
            cells = ["%d (+%d)" % (r["final"][a], r["adds"][a]) if r["adds"][a] else "%d" % r["final"][a] for a in D.ATTRS]
            label = "#1 Best" if r["rank"] == 1 else "#%d" % r["rank"]
            self.tree.insert("", "end", iid=str(r["rank"] - 1), tags=("g" + r["grade"],),
                             values=[label, r["race"], r["grade"], "%d%% %s" % (r["confidence"]["score"], r["confidence"]["label"]),
                                     "%.0f%%" % r["win_est"]] + cells + ["%d (avg gap %.1f)" % (r["evidence"]["n"], r["evidence"]["avg_dist"])])
        self.tree.selection_set("0")
        self.detail.config(state="disabled")

    def _detail(self):
        sel = self.tree.selection()
        if not sel or not self.results:
            return
        r = self.results[int(sel[0])]
        adv = self.advisor
        c, ev = r["confidence"], r["evidence"]
        t = self.detail
        t.config(state="normal")
        t.delete("1.0", "end")

        def put(text, tag=None):
            t.insert("end", text, tag) if tag else t.insert("end", text)

        adds_txt = ", ".join("%s +%d" % (D.SHORT[a], r["adds"][a]) for a in D.ATTRS if r["adds"][a])
        put("Build #%d: %s\n" % (r["rank"], r["race"]), "h")
        put("Grade %s  |  Confidence %s (%d%%)\n\n" % (r["grade"], c["label"], c["score"]), "sub")

        # ---- in short
        put("In short\n", "b")
        put("Make a %s and add %s to the roll.\n" % (r["race"], adds_txt))
        put("Expected result: about %.0f%% of its fights won. The average warrior in your history wins %.0f%%.\n" % (r["win_est"], adv.base_win))
        put("Grade %s: this build is predicted to do better than %.0f%% of the builds you have used (%s).\n" %
            (r["grade"], 100 * r["percentile"], GRADE_NOTE[r["grade"]]))
        weakest = min(c["parts"], key=c["parts"].get)
        held = {"stability": "the answer shifts when the history is reshuffled", "similar": "no real warrior in your history is very close to this exact build",
                "race": "there are few warriors of this race to learn from", "model": "the model is not very accurate on the whole"}[weakest]
        if c["label"] == "High":
            put("Confidence %d%% (High): we can rely on this fairly well.\n" % c["score"])
        elif c["label"] == "Medium":
            put("Confidence %d%% (Medium): sensible, but look at the real warriors below before you commit. Held back mostly because %s.\n" % (c["score"], held))
        else:
            put("Confidence %d%% (Low): treat this as a hint only. Held back mostly because %s.\n" % (c["score"], held), "warn")
        if r["outside"]:
            put("Caution: %s ends up outside the range your history covers, so the tool is guessing for that stat.\n" %
                ", ".join(D.SHORT[a] for a in r["outside"]), "warn")

        # ---- the build
        put("\nThe build\n", "b")
        put("%-6s %6s %5s %6s   %s\n" % ("Stat", "Rolled", "Add", "Final", "Why"), "monodim")
        for row in r["table"]:
            put("%-6s %6d %5s %6d   " % (D.SHORT[row["stat"]], row["roll"], ("+%d" % row["add"]) if row["add"] else "-", row["final"]), "mono")
            put(row["note"] + "\n", "dim")
        put("The 16 extra points go where they help most. Rules: at most +7 on one stat and nothing above 25. 'Win rate per point' is "
            "how many percentage points of fights won one extra point is worth in your history.\n", "dim")

        # ---- race
        put("\nThe race\n" if r["race_fixed"] else "\nWhy %s\n" % r["race"], "b")
        if r["race_fixed"]:
            put("You chose %s. " % r["race"])
            if r["best_race"] != r["race"]:
                put("For this stat line the history favours %s, predicted at about %.0f%% wins against %.0f%% for %s. Tick Any race to "
                    "see builds for it.\n" % (r["best_race"], r["best_race_win"], r["win_est"], r["race"]))
            else:
                put("It is also the best race for this stat line in your history.\n")
        else:
            put("For this exact stat line, a %s is predicted to win %.1f points %s than the average race. " %
                (r["race"], abs(r["race_edge"]), "more" if r["race_edge"] >= 0 else "fewer"))
        put("%d %s warriors are in your history. This reflects results, which also depend on who picked the race and how they fought it.%s\n" %
            (c["race_n"], r["race"], " That is a small sample, so be careful." if c["race_n"] < 20 else ""))

        g = getattr(self, "game", None)
        if g:
            put("\nWhat the game gives a %s\n" % r["race"], "b")
            for line in g.benefit_lines(r["race"], r["final"]):
                put("  - " + line + "\n")
            put("From the game rules (%s). The tool already counts these in its prediction.\n" % g.source, "dim")

        # ---- confidence
        put("\nHow sure are we? (Confidence %d%%)\n" % c["score"], "b")
        p = c["parts"]

        def lvl(v):
            return "Strong" if v >= 0.7 else "Fair" if v >= 0.4 else "Weak"
        put("%-17s %-7s" % ("Stability", lvl(p["stability"])), "mono")
        put("Re-learning from reshuffled copies of your history: does this build keep its standing?\n", "dim")
        put("%-17s %-7s" % ("Similar warriors", lvl(p["similar"])), "mono")
        put("The %d closest real builds differ by %.1f stat points in total (under 5 is close, over 10 is a stretch).\n" % (ev["n"], ev["avg_dist"]), "dim")
        put("%-17s %-7s" % ("Race history", lvl(p["race"])), "mono")
        put("%d %s warriors in the saves (60 or more is plenty).\n" % (c["race_n"], r["race"]), "dim")
        put("%-17s %-7s" % ("Model accuracy", lvl(p["model"])), "mono")
        put("On warriors it had not seen, predictions matched real results at %.2f (0.5 is good, under 0.15 is very weak).\n" % adv.cv, "dim")

        # ---- real warriors
        put("\nReal warriors with similar builds\n", "b")
        put("The %d closest builds in your history won %.0f%% of their %d fights. A smaller 'differs by' means a closer match.\n" %
            (ev["n"], ev["win_pct"], ev["fights"]))
        wording = {"Died": "died", "Active": "still active", "Archived": "archived", "Retired": "retired", "Promoted": "promoted"}
        for nm, mg, race, w, l, st, d in ev["examples"]:
            put("  %s: %s, manager %s. %d wins, %d losses, %s. Differs by %d.\n" % (nm, race, mg, w, l, wording.get(st, st.lower()), d), "dim")

        # ---- weapons
        wp = r["weapons"]
        if wp["picks"] or wp["excluded"]:
            put("\nWeapons for this build\n", "b")
            put("Ranked by how similar warriors did with them, after applying the game's rules for a %s.\n" % r["race"], "dim")
            for pk in wp["picks"]:
                if pk["history"]:
                    put("  %s: %d similar warriors use it (%d of them %s); they won %.0f%% of %d fights.\n" %
                        (pk["name"], pk["n"], pk["n_same"], r["race"], pk["win_pct"], pk["fights"]))
                else:
                    put("  %s: no similar warriors in your history use it, but the game favours it for a %s.\n" % (pk["name"], r["race"]))
                note = g.weapon_note(r["race"], pk["name"], r["final"]) if g else ""
                if note:
                    put("      Game rules: %s.\n" % note, "dim")
            if wp["excluded"]:
                put("  Not recommended, even though similar warriors used them:\n", "warn")
                for name, why in wp["excluded"]:
                    put("    %s: %s.\n" % (name, why), "dim")
            if g:
                pref = [w for w in g.races.get(r["race"], {}).get("preferred_weapons", [])
                        if not g.heavy_penalty(r["race"], w) and not g.under_strength(r["race"], w, r["final"]["strength"])]
                if pref:
                    put("  Weapons the game favours for a %s that this build can use without a penalty: %s.\n" %
                        (r["race"], ", ".join(pref)), "dim")
            put("The weapon shown for each warrior is the one it uses now, the best record available. Small numbers of warriors mean a rough guide.\n", "dim")

        # ---- armor and helm
        gr = r.get("gear")
        if gr and (gr["armor"] or gr["helm"]):
            put("\nArmor and helm for this build\n", "b")
            if gr.get("measured"):
                put("Starts from what each piece is worth in the game's combat (warriors replayed in different gear, DEX cost included), "
                    "then lets what similar warriors did adjust it. Limited to what this build's strength can carry without a penalty.\n", "dim")
            else:
                put("What worked for similar warriors, limited to what this build's strength can carry without a penalty. Each piece's DEX cost "
                    "is subtracted from its ranking (one DEX point is worth about %.1f%% win rate for this build).\n" % gr["dex_point_win"], "dim")
            for label, key in (("Body armor", "armor"), ("Helm", "helm")):
                for pk in gr[key]:
                    if pk["history"]:
                        put("  %s: %s: %d similar warriors wear it (%d of them %s); they won %.0f%% of %d fights.\n" %
                            (label, pk["name"], pk["n"], pk["n_same"], r["race"], pk["win_pct"], pk["fights"]))
                    else:
                        put("  %s: %s: no similar warriors in your history wear it%s.\n" % (label, pk["name"],
                            ", but the game's combat ranks it well for this build" if pk.get("game_rel") is not None else ", but this build can carry it freely"))
                    put("      Game rules: %s.\n" % g.armor_note(pk["name"], r["race"], r["final"]["strength"]), "dim")
                    if pk.get("game_rel") is not None:
                        put("      Measured in the game's combat: %+.1f%% win rate against an average piece this build could wear (DEX cost already included).\n" % pk["game_rel"], "dim")
                    elif pk.get("dex_pen"):
                        put("      Ranking subtracts its DEX cost: about %.1f%% win rate.\n" % pk["dex_cost_win"], "dim")
            if gr["excluded"]:
                put("  Not recommended, even though similar warriors wore them:\n", "warn")
                for name, why in gr["excluded"]:
                    put("    %s: %s.\n" % (name, why), "dim")
            a, h, pen, edex = gr["pair"]
            put("  Top pair: %s with %s. Together they cost %d DEX, so DEX %d plays as %d in dodge and initiative.\n" %
                (a, h, pen, r["final"]["dexterity"], edex), "dim")

        # ---- training plan
        tp = r.get("training")
        if tp:
            nm = lambda k: k.replace("_", " ").capitalize() if k in tp["skill_values"] else k[:3].upper()
            put("\nTraining plan for this warrior\n", "b")
            put("Skills train on INT and attributes on CON, three sessions a turn. With INT %d a first skill session succeeds %d%% of the time; "
                "with CON %d a first attribute session succeeds %d%%. The plan puts each session where chance times combat worth is highest "
                "(values measured in the game's combat), for a career of about %d turns, the typical length in your history.\n" %
                (r["final"]["intelligence"], int(tp["skill_chance"] * 100), r["final"]["constitution"], int(tp["attr_chance"] * 100), tp["turns"]), "dim")
            for ti in range(min(4, len(tp["log"]))):
                put("  Turn %d: %s\n" % (ti + 1, ", ".join(nm(k) for k in tp["log"][ti])))
            order = sorted(tp["levels"].items(), key=lambda kv: -kv[1])
            put("  Expected after %d turns: %s.\n" % (tp["turns"], "; ".join("%s +%.1f" % (nm(k), v) for k, v in order if v >= 0.5)), "dim")
        t.config(state="disabled")

    def copy_build(self):
        sel = self.tree.selection()
        if not sel or not self.results:
            return
        r = self.results[int(sel[0])]
        txt = "%s build #%d (grade %s, confidence %d%%): " % (r["race"], r["rank"], r["grade"], r["confidence"]["score"]) + ", ".join(
            "%s %d" % (D.SHORT[a], r["final"][a]) for a in D.ATTRS) + " | add: " + ", ".join(
            "%s +%d" % (D.SHORT[a], r["adds"][a]) for a in D.ATTRS if r["adds"][a])
        self.clipboard_clear()
        self.clipboard_append(txt)
        self.copied.config(text="Copied")
        self.after(1500, lambda: self.copied.config(text=""))

    # ------------------------------------------------------------------ My picks tab
    def record_pick(self):
        sel = self.tree.selection()
        if not sel or not self.results:
            return
        picks = K.load(PICKS)
        pick = K.make_pick(self._roll(), self.results[int(sel[0])])
        if self.slot:
            pick["slot"] = dict(self.slot)
        picks.append(pick)
        K.save(PICKS, picks)
        self.copied.config(text="Recorded on My picks")
        self.after(2200, lambda: self.copied.config(text=""))
        self._fill_picks()

    def _picks_tab(self):
        t = self.tab_picks
        ttk.Label(t, text="Builds you picked, and how those warriors have done", style="Big.TLabel").pack(anchor="w")
        ttk.Label(t, text="Press Record my pick on the Build tab when you create a warrior from a suggestion. When the warrior is in the saves and has "
                  "fought, this page finds it automatically (same race and starting stats) and compares the prediction with the result.",
                  wraplength=1000, style="Hint.TLabel").pack(anchor="w", pady=(2, 8))
        cols = ("when", "slot", "race", "grade", "pred", "warrior", "status", "fights", "actual", "kills", "verdict")
        fr = ttk.Frame(t)
        fr.pack(fill="x")
        self.ptree = ttk.Treeview(fr, columns=cols, show="headings", height=9, selectmode="browse")
        for c, txt, wd in (("when", "Picked", 120), ("slot", "For slot", 150), ("race", "Race", 80), ("grade", "Grade", 52), ("pred", "Predicted win", 100), ("warrior", "Warrior", 190),
                           ("status", "Status", 70), ("fights", "Fights", 56), ("actual", "Actual win", 80), ("kills", "Kills", 50), ("verdict", "How it compares", 280)):
            self.ptree.heading(c, text=txt)
            self.ptree.column(c, width=wd, anchor="w" if c in ("when", "slot", "race", "warrior", "verdict") else "center")
        sb = ttk.Scrollbar(fr, command=self.ptree.yview)
        self.ptree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.ptree.pack(side="left", fill="x", expand=True)
        bar = ttk.Frame(t)
        bar.pack(fill="x", pady=8)
        tip(ttk.Button(bar, text="Refresh from saves", command=self.learn), "Re-read the saves folder, then update this list.").pack(side="left")
        tip(ttk.Button(bar, text="Set warrior name...", command=self._pick_name), "If the warrior was not found automatically (for example you "
            "changed a stat), type its name so it can be matched.").pack(side="left", padx=6)
        tip(ttk.Button(bar, text="Delete pick", command=self._pick_delete), "Remove the selected pick from this list.").pack(side="left")
        self.psum = tk.Text(t, wrap="word", height=12, bg=T.SLAB, fg=T.BONE, relief="flat", padx=12, pady=8, font=(T.FONT_UI, 10))
        self.psum.tag_configure("b", font=(T.FONT_UI, 10, "bold"))
        self.psum.tag_configure("dim", foreground=T.DUST)
        self.psum.pack(fill="both", expand=True)
        self.picks = []

    def _fill_picks(self):
        if not hasattr(self, "ptree"):
            return
        self.ptree.delete(*self.ptree.get_children())
        self.picks = K.load(PICKS)
        builds = getattr(self, "builds", None) or []
        taken, rows = set(), []
        for i, pk in enumerate(self.picks):
            b = K.find_match(pk, builds, taken) if builds else None
            if b:
                taken.add(b["name"])
            rows.append((pk, b))
            if not b:
                verdict, vals = ("not found in the saves yet" if not pk.get("name") else "name not found in the saves"), ("-", "-", "-", "-", "-")
            else:
                fights, wins = b["fights"], b["wins"]
                actual = 100.0 * wins / fights if fights else None
                if fights < 8:
                    verdict = "too few fights to judge"
                else:
                    d = actual - pk["win_est"]
                    verdict = "about as predicted" if abs(d) <= 8 else ("better than predicted by %.0f points" % d if d > 0 else "worse than predicted by %.0f points" % -d)
                vals = (b["name"], b["status"], fights, "-" if actual is None else "%.0f%%" % actual, b["kills"])
            self.ptree.insert("", "end", iid=str(i), values=(pk["when"], _slot_text(pk.get("slot")), pk["race"], pk["grade"], "%.0f%%" % pk["win_est"]) + vals + (verdict,))
        sm = K.summarize(rows)
        self.psum.config(state="normal")
        self.psum.delete("1.0", "end")

        def put(txt, tag=None):
            self.psum.insert("end", txt, tag) if tag else self.psum.insert("end", txt)
        if not self.picks:
            put("No picks recorded yet.\n", "b")
            put("Build a replacement, select the build you used and press Record my pick.", "dim")
        else:
            put("%d picks recorded, %d found in the saves, %d with fights.\n" % (sm["picked"], sm["matched"], sm["with_fights"]), "b")
            if "actual" in sm:
                put("Across %d fights the tool predicted %.0f%% wins and they actually won %.0f%%. " % (sm["fights"], sm["pred"], sm["actual"]))
                gap = sm["actual"] - sm["pred"]
                put(("That is close." if abs(gap) <= 4 else ("The tool has been too pessimistic so far." if gap > 0 else "The tool has been too optimistic so far.")) + "\n")
                for g in sorted(sm["by_grade"]):
                    x = sm["by_grade"][g]
                    put("  Grade %s: %d warriors, predicted %.0f%%, actual %.0f%% over %d fights.\n" % (g, x["n"], x["pred"] / x["fights"], 100.0 * x["wins"] / x["fights"], x["fights"]))
                put("Small numbers of fights are noisy: a warrior's win rate moves by 10 points or more over its first 20 fights by luck alone.\n", "dim")
            else:
                put("No picked warrior has fought yet.\n", "dim")
        self.psum.config(state="disabled")

    def _pick_name(self):
        sel = self.ptree.selection()
        if not sel:
            return
        from tkinter import simpledialog
        i = int(sel[0])
        name = simpledialog.askstring("Warrior name", "Type the warrior's name exactly as in the game (leave empty to match automatically):",
                                      initialvalue=self.picks[i].get("name", ""), parent=self)
        if name is None:
            return
        self.picks[i]["name"] = name.strip()
        K.save(PICKS, self.picks)
        self._fill_picks()

    def _pick_delete(self):
        sel = self.ptree.selection()
        if not sel:
            return
        del self.picks[int(sel[0])]
        K.save(PICKS, self.picks)
        self._fill_picks()

    # ------------------------------------------------------------------ History tab
    def _history_tab(self):
        t = self.tab_hist
        bar = ttk.Frame(t)
        bar.pack(fill="x")
        ttk.Label(bar, text="Race").pack(side="left")
        self.h_race = tk.StringVar(value="All")
        cb = ttk.Combobox(bar, textvariable=self.h_race, values=["All"] + D.RACES, state="readonly", width=12)
        cb.pack(side="left", padx=(4, 14))
        ttk.Label(bar, text="Whose").pack(side="left")
        self.h_who = tk.StringVar(value="Everyone")
        cb2 = ttk.Combobox(bar, textvariable=self.h_who, values=["Everyone", "Mine"], state="readonly", width=10)
        cb2.pack(side="left", padx=(4, 14))
        ttk.Label(bar, text="Search").pack(side="left")
        self.h_q = tk.StringVar()
        ent = ttk.Entry(bar, textvariable=self.h_q, width=20)
        ent.pack(side="left", padx=4)
        self.h_count = ttk.Label(bar, text="", style="Hint.TLabel")
        self.h_count.pack(side="right")
        for w, txt in ((cb, "Show one race only."), (cb2, "Mine = the manager names listed in Settings."), (ent, "Filter by warrior, manager or weapon.")):
            tip(w, txt)
        for v in (self.h_race, self.h_who, self.h_q):
            v.trace_add("write", lambda *_: self._fill_history())
        cols = ("name", "mgr", "race", "str", "dex", "con", "int", "pre", "siz", "w", "l", "k", "score", "status", "weapon")
        self.hist = ttk.Treeview(t, columns=cols, show="headings")
        spec = [("name", "Warrior", 140), ("mgr", "Manager", 120), ("race", "Race", 80), ("str", "STR", 44), ("dex", "DEX", 44),
                ("con", "CON", 44), ("int", "INT", 44), ("pre", "PRE", 44), ("siz", "SIZ", 44), ("w", "W", 44), ("l", "L", 44),
                ("k", "Kills", 48), ("score", "Score", 56), ("status", "Status", 70), ("weapon", "Weapon", 110)]
        for c, txt, wd in spec:
            self.hist.heading(c, text=txt, command=lambda c=c: self._sort_hist(c))
            self.hist.column(c, width=wd, anchor="w" if c in ("name", "mgr", "race", "status", "weapon") else "center")
        sb = ttk.Scrollbar(t, command=self.hist.yview)
        self.hist.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", pady=(8, 0))
        self.hist.pack(fill="both", expand=True, pady=(8, 0))
        self._hsort = ("score", True)
        ttk.Label(t, text="", style="Hint.TLabel")

    def _sort_hist(self, c):
        self._hsort = (c, not (self._hsort[0] == c and self._hsort[1]))
        self._fill_history()

    def _fill_history(self):
        self.hist.delete(*self.hist.get_children())
        a = self.advisor
        if not (a and a.ok):
            self.h_count.config(text="")
            return
        rows = []
        for b, y in zip(a.pool, a.y):
            if self.h_race.get() != "All" and b["race"] != self.h_race.get():
                continue
            if self.h_who.get() == "Mine" and not b["mine"]:
                continue
            q = self.h_q.get().strip().lower()
            if q and q not in (b["name"] + " " + b["manager"] + " " + b["weapon"]).lower():
                continue
            rows.append((b, y))
        key, desc = self._hsort
        getter = {"name": lambda r: r[0]["name"], "mgr": lambda r: r[0]["manager"], "race": lambda r: r[0]["race"],
                  "w": lambda r: r[0]["wins"], "l": lambda r: r[0]["losses"], "k": lambda r: r[0]["kills"], "score": lambda r: r[1],
                  "status": lambda r: r[0]["status"], "weapon": lambda r: r[0]["weapon"]}
        for i, at in enumerate(D.ATTRS):
            getter[D.SHORT[at].lower()] = (lambda at: lambda r: r[0]["stats"][at])(at)
        rows.sort(key=getter.get(key, getter["score"]), reverse=desc)
        for b, y in rows[:2000]:
            self.hist.insert("", "end", values=[b["name"], b["manager"], b["race"]] + [b["stats"][x] for x in D.ATTRS] +
                             [b["wins"], b["losses"], b["kills"], "%.2f" % y, b["status"], b["weapon"]])
        self.h_count.config(text="%d warriors shown of %d learned from" % (min(len(rows), 2000), len(a.pool)))

    # ------------------------------------------------------------------ Insights tab
    def _insights_tab(self):
        sf = ScrollFrame(self.tab_ins)
        sf.pack(fill="both", expand=True)
        self.ins_scroll = sf
        t = sf.body
        self.ins_head = ttk.Label(t, text="", wraplength=1000, justify="left")
        self.ins_head.pack(anchor="w")
        ttk.Label(t, text="Where the learning data comes from", style="Big.TLabel").pack(anchor="w", pady=(12, 2))
        self.cov = ttk.Treeview(t, columns=("what", "n", "note"), show="headings", height=11)
        for c, txt, wd, anc in (("what", "What", 330, "w"), ("n", "Warriors", 80, "center"), ("note", "What it means", 560, "w")):
            self.cov.heading(c, text=txt)
            self.cov.column(c, width=wd, anchor=anc)
        self.cov.pack(fill="x")
        tip(self.cov, "Every warrior in the saves is counted here: those the tool learns from and those it has to leave out, with the reason.")
        ttk.Label(t, text="What the game gives each race, and how each has done", style="Big.TLabel").pack(anchor="w", pady=(12, 2))
        rc = ("race", "hp", "dmg", "ini", "dod", "par", "n", "win", "abil")
        self.racetab = ttk.Treeview(t, columns=rc, show="headings", height=10)
        for c, txt, wd in (("race", "Race", 90), ("hp", "HP", 50), ("dmg", "Damage", 66), ("ini", "Initiative", 74),
                           ("dod", "Dodge", 56), ("par", "Parry", 56), ("n", "Warriors", 70), ("win", "Win % so far", 90),
                           ("abil", "Special abilities in the game", 520)):
            self.racetab.heading(c, text=txt)
            self.racetab.column(c, width=wd, anchor="w" if c in ("race", "abil") else "center")
        self.racetab.pack(fill="x")
        tip(self.racetab, "The first six numbers are the game's own built-in race bonuses and penalties (from races.py). 'Win % so far' is "
            "what your history shows for warriors of that race. The two tell the same story when the rules explain the results.")
        self.rule_src = ttk.Label(t, text="", style="Hint.TLabel")
        self.rule_src.pack(anchor="w")
        ttk.Label(t, text="What one more point of each attribute is worth (win-rate points)", style="Big.TLabel").pack(anchor="w", pady=(12, 2))
        self.valtab = ttk.Treeview(t, columns=("a", "g", "r", "h", "u"), show="headings", height=6)
        for c, txt, wd in (("a", "Attribute", 120), ("g", "Game combat says", 140), ("r", "Game training adds", 140), ("h", "Your history says", 140), ("u", "Tool uses (blend)", 140)):
            self.valtab.heading(c, text=txt)
            self.valtab.column(c, width=wd, anchor="w" if c == "a" else "center")
        self.valtab.pack(anchor="w")
        tip(self.valtab, "Game combat: measured by replaying real warriors in the game's combat engine with one attribute changed. "
            "History: what the results of your warriors suggest on their own. The tool starts from the game's numbers and lets the "
            "history adjust them where it has solid evidence. A big gap means the history may be hiding a career effect "
            "(skills, survival) or a habit, such as stronger warriors being given better weapons.")
        ttk.Label(t, text="What each attribute level is worth to a new warrior (win-rate points, game combat plus training)", style="Big.TLabel").pack(anchor="w", pady=(12, 2))
        self.lvltab = ttk.Treeview(t, columns=("a", "l6", "l9", "l12", "l15", "l18", "l21"), show="headings", height=6)
        for c, txt in (("a", "Attribute"), ("l6", "at 6"), ("l9", "at 9"), ("l12", "at 12"), ("l15", "at 15"), ("l18", "at 18"), ("l21", "at 21")):
            self.lvltab.heading(c, text=txt)
            self.lvltab.column(c, width=120 if c == "a" else 84, anchor="w" if c == "a" else "center")
        self.lvltab.pack(anchor="w")
        tip(self.lvltab, "Measured in the game's combat by replaying warriors with the attribute set to each level, plus what the level does "
            "for training speed (INT trains skills, CON trains attributes). Steps in the numbers, such as INT at 15, come from the game's rules.")
        ttk.Label(t, text="Average creation build", style="Big.TLabel").pack(anchor="w", pady=(12, 2))
        self.prof = ttk.Treeview(t, columns=("attr", "top", "bot", "all", "per"), show="headings", height=6)
        for c, txt, wd in (("attr", "Attribute", 120), ("top", "Top quarter", 100), ("bot", "Bottom quarter", 110),
                           ("all", "Everyone", 90), ("per", "Win % per extra point (near average)", 260)):
            self.prof.heading(c, text=txt)
            self.prof.column(c, width=wd, anchor="w" if c == "attr" else "center")
        self.prof.pack(fill="x")
        tip(self.prof, "Top and bottom quarter are ranked by the success score. A big gap between them shows which attributes the "
            "history rewards. The last column is the learned effect of one more point.")
        ttk.Label(t, text="Learned win-rate effect by stat level (percentage points versus an average level)", style="Big.TLabel").pack(anchor="w", pady=(14, 2))
        self.levels = (5, 8, 11, 14, 17, 20, 23)
        self.curve = ttk.Treeview(t, columns=("attr",) + tuple("l%d" % v for v in self.levels), show="headings", height=6)
        self.curve.heading("attr", text="Attribute")
        self.curve.column("attr", width=120)
        for v in self.levels:
            self.curve.heading("l%d" % v, text="at %d" % v)
            self.curve.column("l%d" % v, width=80, anchor="center")
        self.curve.pack(fill="x")
        ttk.Label(t, text="Values flatten outside the range your history covers, because the tool cannot know what happens there.",
                  style="Hint.TLabel").pack(anchor="w", pady=(4, 0))

    def _fill_races(self, a):
        g = getattr(self, "game", None)
        if not g:
            self.rule_src.config(text="No race rules available (races.py not found and no bundled copy).")
            return
        self.rule_src.config(text="Race rules read from: %s." % g.source)
        stat = {}
        for b in a.pool:
            x = stat.setdefault(b["race"], [0, 0, 0])
            x[0] += 1
            x[1] += b["wins"]
            x[2] += b["fights"]
        rows = []
        for race in D.RACES:
            n = g.net(race)
            if not n:
                continue
            cnt, w, f = stat.get(race, [0, 0, 0])
            abil = "; ".join(G.FLAG_TEXT[x] for x in g.races[race]["flags"])
            steps = sorted({int(k) for f in G.TIER_FIELDS for k in g.races[race]["tiers"].get(f, {})})
            if steps:
                abil = ("gains at DEX %s (better dodge, parry, initiative)" % ", ".join(str(x) for x in steps)) + ("; " + abil if abil else "")
            rows.append((100.0 * w / f if f else -1, (race, "%+d" % n["hp_bonus"], "%+d" % n["damage"],
                         "%+d" % n["initiative"], "%+d" % n["dodge"], "%+d" % n["parry"], cnt, "%.0f%%" % (100.0 * w / f) if f else "-", abil)))
        for _, r in sorted(rows, key=lambda t: -t[0]):
            self.racetab.insert("", "end", values=r)

    def _fill_coverage(self, a):
        i = getattr(self, "info", None)
        if not i:
            return
        mn = a.cfg["min_fights"]
        short = sum(1 for b in self.builds if b["fights"] < mn)
        rows = [
            ("Team files read", i["files"], "Across the saves folder%s." % (" and your extra folders" if len(i["by_folder"]) > 1 else "")),
            ("Warriors found (alive, retired and dead)", i["warriors"], "Every warrior record in those files."),
            ("Used: starting build was saved", i["saved"], "The record stores the stats the warrior was created with."),
            ("Used: starting build reconstructed", i["reconstructed"], "Older records: final stats minus later training gains gives the starting build back."),
            ("Left out: no stats recorded", i["no_stats"], "Stub records (often just a name and who killed it). Nothing to learn from."),
            ("Left out: not a 71-point build", i["other_total"], "Created under different rules, or the numbers do not add up."),
            ("Left out: duplicates", i["duplicates"], "The same warrior found twice (for example in two folders)."),
            ("Skipped: fewer than %d fights" % mn, short, "Too short a career to say whether the build was good. Lower this in Settings."),
            ("Learning from", len(a.pool), "Used warriors with enough fights, after the scope setting in Settings."),
        ]
        for st in ("Died", "Retired", "Promoted", "Archived", "Active"):
            n = i["by_status"].get(st, 0)
            if n:
                rows.append(("   of the used warriors: %s" % st.lower(), n, ""))
        for r in rows:
            self.cov.insert("", "end", values=r)

    def _fill_insights(self):
        self.prof.delete(*self.prof.get_children())
        self.curve.delete(*self.curve.get_children())
        self.cov.delete(*self.cov.get_children())
        self.racetab.delete(*self.racetab.get_children())
        self.valtab.delete(*self.valtab.get_children())
        a = self.advisor
        if not (a and a.ok):
            self.ins_head.config(text="No data loaded.")
            return
        self.ins_head.config(text="%d usable warriors out of %d with a creation build (%d yours). Warriors under %d fights are ignored. "
                             "Model confidence: %s. Scope: %s." % (len(a.pool), a.total_seen, a.mine_count, a.cfg["min_fights"],
                                                                   a.confidence_text(), a.cfg["scope"]))
        self._fill_coverage(a)
        self._fill_races(a)
        for at, v in a.attr_values().items():
            self.valtab.insert("", "end", values=(at.capitalize(), "-" if v["game"] is None else "%+.2f" % v["game"], "-" if v.get("train") is None else "%+.2f" % v["train"],
                                                         "%+.2f" % v["history"], "%+.2f" % v["used"]))
        for i in self.lvltab.get_children():
            self.lvltab.delete(i)
        if hasattr(self.effects, "combat"):
            for at in D.ATTRS:
                self.lvltab.insert("", "end", values=(at.capitalize(),) + tuple("%+.1f" % (self.effects.value(None, at, lv) * 100.0) for lv in (6, 9, 12, 15, 18, 21)))
        top, bot, allp = a.profile()
        curves = a.stat_curves()
        for at in D.ATTRS:
            mid = int(round(allp[at]))
            per = curves[at][min(mid + 1, 25)] - curves[at][mid]
            self.prof.insert("", "end", values=[at.capitalize(), "%.1f" % top[at], "%.1f" % bot[at], "%.1f" % allp[at], "%+.2f" % per])
            self.curve.insert("", "end", values=[at.capitalize()] + ["%+.1f" % curves[at][v] for v in self.levels])

    # ------------------------------------------------------------------ Settings tab
    def _settings_tab(self):
        sf = ScrollFrame(self.tab_set)
        sf.pack(fill="both", expand=True)
        t = sf.body
        g = ttk.LabelFrame(t, text="Saves folder", padding=10)
        g.pack(fill="x")
        self.v_dir = tk.StringVar(value=self.s["saves_dir"])
        e = ttk.Entry(g, textvariable=self.v_dir)
        e.pack(side="left", fill="x", expand=True)
        tip(e, "The folder that contains 'teams' (and usually 'elite' and 'veteran'). It can be a different folder on each PC.")
        tip(ttk.Button(g, text="Browse...", command=self._browse), "Pick the saves folder.").pack(side="left", padx=6)
        self.dir_msg = ttk.Label(t, text="", style="Hint.TLabel")
        self.dir_msg.pack(anchor="w", pady=(4, 10))
        gc = ttk.LabelFrame(t, text="Number of builds to suggest", padding=10)
        gc.pack(fill="x", pady=(0, 10))
        ttk.Label(gc, text="How many ranked builds the Build tab lists (1 to 20). The same box is on the Build tab.", style="Hint.TLabel").pack(side="left")
        tip(ttk.Spinbox(gc, from_=1, to=20, textvariable=self.count, width=5), "Best 3, best 5, best 10... up to 20.").pack(side="left", padx=10)
        gg = ttk.LabelFrame(t, text="Game code folder (race rules)", padding=10)
        gg.pack(fill="x", pady=(0, 10))
        ttk.Label(gg, text="The folder that holds the game's races.py and weapons.py. The tool reads the race benefits from there, "
                  "so it follows the game when the rules change. If it is missing, a bundled copy is used.", wraplength=900,
                  style="Hint.TLabel").pack(anchor="w")
        grow = ttk.Frame(gg)
        grow.pack(fill="x", pady=(4, 0))
        self.v_engine = tk.StringVar(value=self.s.get("engine_dir", ""))
        tip(ttk.Entry(grow, textvariable=self.v_engine), "Folder containing races.py. On another PC this may be somewhere else.").pack(
            side="left", fill="x", expand=True)
        tip(ttk.Button(grow, text="Browse...", command=self._browse_engine), "Pick the game code folder.").pack(side="left", padx=6)
        self.game_msg = ttk.Label(gg, text="", style="Hint.TLabel")
        self.game_msg.pack(anchor="w", pady=(4, 0))
        gx = ttk.LabelFrame(t, text="Extra folders to learn from (optional)", padding=10)
        gx.pack(fill="x", pady=(0, 10))
        ttk.Label(gx, text="Old backups or other copies of the saves. Their warriors are added; duplicates are ignored.",
                  style="Hint.TLabel").pack(anchor="w")
        row = ttk.Frame(gx)
        row.pack(fill="x", pady=(4, 0))
        self.lb = tk.Listbox(row, height=3, bg=T.SLAB, fg=T.BONE, selectbackground=T.SELECT, relief="flat", highlightthickness=1,
                             highlightbackground=T.EDGE, activestyle="none")
        for d in self.s.get("extra_dirs", []):
            self.lb.insert("end", d)
        self.lb.pack(side="left", fill="x", expand=True)
        tip(self.lb, "Folders added here are read as well as the main saves folder.")
        col = ttk.Frame(row)
        col.pack(side="left", padx=6)
        tip(ttk.Button(col, text="Add folder...", command=self._add_extra), "Add another folder that contains team files.").pack(fill="x")
        tip(ttk.Button(col, text="Remove", command=self._remove_extra), "Remove the selected folder from the list.").pack(fill="x", pady=(4, 0))
        g2 = ttk.LabelFrame(t, text="Whose warriors to learn from", padding=10)
        g2.pack(fill="x")
        ttk.Label(g2, text="My manager name(s), comma separated").grid(row=0, column=0, sticky="w")
        self.v_names = tk.StringVar(value=self.s["my_names"])
        tip(ttk.Entry(g2, textvariable=self.v_names, width=40), "Exactly as the manager name appears in the team files.").grid(row=0, column=1, padx=8, sticky="w")
        self.v_scope = tk.StringVar(value=self.s["scope"])
        for i, (val, txt, hint) in enumerate((("blend", "Blend: everyone, my warriors count extra", "Most data, tilted toward how you play."),
                                              ("all", "Everyone equally", "All managers' warriors count the same."),
                                              ("mine", "Only my warriors", "Fewest warriors; the model may be unreliable."))):
            tip(ttk.Radiobutton(g2, text=txt, value=val, variable=self.v_scope), hint).grid(row=1 + i, column=0, columnspan=2, sticky="w", pady=1)
        ttk.Label(g2, text="Weight of one of my warriors in Blend").grid(row=4, column=0, sticky="w", pady=(6, 0))
        self.v_mw = tk.DoubleVar(value=self.s["mine_weight"])
        tip(ttk.Spinbox(g2, from_=1, to=10, increment=0.5, textvariable=self.v_mw, width=6), "1 treats everyone alike; 3 means each of "
            "your warriors counts three times.").grid(row=4, column=1, sticky="w", padx=8, pady=(6, 0))
        g3 = ttk.LabelFrame(t, text="What counts as success", padding=10)
        g3.pack(fill="x", pady=10)
        self.v_min = tk.IntVar(value=self.s["min_fights"])
        ttk.Label(g3, text="Ignore warriors with fewer fights than").grid(row=0, column=0, sticky="w")
        tip(ttk.Spinbox(g3, from_=1, to=40, textvariable=self.v_min, width=6), "Short careers say little about a build.").grid(row=0, column=1, sticky="w", padx=8)
        self.v_w = {}
        for i, (k, txt, hint) in enumerate((("w_win", "Weight: win rate", "How much winning matters."),
                                            ("w_kills", "Weight: kills per fight", "How much killing matters."),
                                            ("w_length", "Weight: career length", "How much staying alive for many fights matters."))):
            ttk.Label(g3, text=txt).grid(row=1 + i, column=0, sticky="w")
            v = tk.DoubleVar(value=self.s[k])
            sc = ttk.Scale(g3, from_=0, to=1, variable=v, length=220)
            tip(sc, hint).grid(row=1 + i, column=1, padx=8, sticky="w")
            lab = ttk.Label(g3, text="%.2f" % self.s[k], width=5)
            lab.grid(row=1 + i, column=2)
            v.trace_add("write", lambda *_, v=v, lab=lab: lab.config(text="%.2f" % v.get()))
            self.v_w[k] = v
        row = ttk.Frame(t)
        row.pack(fill="x")
        tip(ttk.Button(row, text="Save and learn again", style="Accent.TButton", command=self._apply), "Save these settings and re-read the "
            "saves folder.").pack(side="left")
        tip(ttk.Button(row, text="Reset success weights", command=self._reset_w), "Back to 0.60 / 0.20 / 0.20.").pack(side="left", padx=8)

    def _browse(self):
        d = filedialog.askdirectory(initialdir=self.v_dir.get() or HERE, title="Choose the saves folder")
        if d:
            self.v_dir.set(os.path.normpath(d))
            self.dir_msg.config(text=D.check_saves_dir(d)[1])

    def _browse_engine(self):
        d = filedialog.askdirectory(initialdir=self.v_engine.get() or HERE, title="Choose the game code folder (contains races.py)")
        if d:
            self.v_engine.set(os.path.normpath(d))
            self._game_status()

    def _game_status(self):
        d = self.v_engine.get().strip()
        if d and os.path.exists(os.path.join(d, "races.py")):
            self.game_msg.config(text="races.py found. Press Save and learn again to use it.", foreground=T.DUST)
        else:
            self.game_msg.config(text="races.py not found there: the bundled copy of the race rules will be used.", foreground=T.BLOOD_TXT)

    def _add_extra(self):
        d = filedialog.askdirectory(initialdir=self.v_dir.get() or HERE, title="Add a folder to learn from")
        if d:
            d = os.path.normpath(d)
            ok, msg = D.check_saves_dir(d)
            if not ok:
                self.dir_msg.config(text="%s: %s" % (d, msg), foreground=T.BLOOD_TXT)
                return
            if d not in self.lb.get(0, "end"):
                self.lb.insert("end", d)
            self.dir_msg.config(text="Added. Press Save and learn again.", foreground=T.DUST)

    def _remove_extra(self):
        for i in reversed(self.lb.curselection()):
            self.lb.delete(i)

    def _reset_w(self):
        for k, v in (("w_win", 0.6), ("w_kills", 0.2), ("w_length", 0.2)):
            self.v_w[k].set(v)

    def _apply(self):
        self.s.update({"saves_dir": self.v_dir.get().strip(), "my_names": self.v_names.get(), "scope": self.v_scope.get(),
                       "mine_weight": float(self.v_mw.get()), "min_fights": int(self.v_min.get()),
                       "extra_dirs": list(self.lb.get(0, "end")), "engine_dir": self.v_engine.get().strip(),
                       "count": max(1, min(20, int(self.count.get() or 3)))})
        for k, v in self.v_w.items():
            self.s[k] = round(float(v.get()), 2)
        ok, msg = D.check_saves_dir(self.s["saves_dir"])
        self.dir_msg.config(text=msg, foreground=T.DUST if ok else T.BLOOD_TXT)
        self._save()
        self.learn()
        if ok and self.advisor and self.advisor.ok:
            self.nb.select(self.tab_build)

    # ------------------------------------------------------------------ Help tab
    def _help_tab(self):
        txt = tk.Text(self.tab_help, wrap="word", bg=T.SLAB, fg=T.BONE, relief="flat", padx=14, pady=12, font=(T.FONT_UI, 10))
        hsb = ttk.Scrollbar(self.tab_help, command=txt.yview)
        txt.configure(yscrollcommand=hsb.set)
        hsb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        txt.tag_configure("h", font=(T.FONT_SERIF, 13, "bold"), foreground=T.BRASS, spacing1=10)
        parts = [
            ("What this tool does", "You enter the random 55-point roll of a replacement warrior. It suggests up to three builds, each "
             "with a race and a way to spend the 16 extra points, graded A to E with the best first. Pick a race to get three "
             "builds for it, or tick Any race and the tool tries every race and suggests the best one with each build (the three "
             "suggestions then use different races when they can)."),
            ("Reading a result, step by step", "1) In short: the race to make, the points to add, how often it should win, and how that "
             "compares with the average warrior in your saves.\n2) Grade (A to E): how good the build is. It ranks the build against "
             "the builds you have actually used: A is the top 10%, B the top 30%, C about average, D below average, E the bottom 20%.\n3) "
             "Confidence (0-100): how much to trust the grade. A build can be an A with Low confidence, which means looks great, but the "
             "history does not back it up much.\n4) The build table: what you rolled, what to add, the final value, and why each stat "
             "got (or did not get) points.\n5) Real warriors: actual warriors from your saves whose builds are closest. If they did "
             "well, that is the best evidence there is. Differs by is the total of the stat differences across all six stats.\n6) "
             "Weapons: what the most similar warriors carry, and how often they won."),
            ("Words used", "Win rate per point: how many percentage points of fights won one extra stat point is worth, according to "
             "your history. Roll: the random 55 points. Add: the 16 points you place. Final: roll plus add. Stability: whether the advice "
             "survives re-learning from a reshuffled copy of the history. Gap or differs by: total stat difference between two builds."),
            ("What it learns from", "Your saves folder, and any extra folders you add in Settings. Living, retired, promoted and dead warriors "
             "all count, including dead warriors who were never in the Soul Spire or any arena now. Each warrior record keeps the stats it "
             "was created with (after the 16 points were spent) plus wins, losses, kills and fights. Older records without that saved "
             "build are reconstructed: final stats minus the training gains since creation. The raw roll is not saved, so the tool learns "
             "which finished builds did well, then searches every legal way to reach one from your roll. The Insights tab lists exactly "
             "which warriors were used and which were left out, and why."),
            ("Game rules and history together", "The builder is a hybrid built for choosing a NEW warrior's starting build. The game's own code "
             "sets the starting value of every attribute level for each race: rb_curves.py replays real warriors in the game's combat engine "
             "with one attribute set to each level (6 to 21), so thresholds in the combat rules show up on their own, and it measures what "
             "each skill is worth. The game's training rules are added on top: skills train on INT and attributes on CON, so INT and CON "
             "are worth more than their effect in a single fight (INT does almost nothing in combat but speeds up learning the weapon "
             "skill, worth about 4 win-rate points per level). The tool starts from those values and then lets the results of real warriors "
             "of the same race and similar build adjust them where the history gives solid evidence. Nothing here replays or tests an existing "
             "warrior; the simulations only calibrate the numbers shipped in game_curves.json and game_gear.json. Re-run rb_curves.py after the "
             "combat rules change (about 15 minutes)."),
            ("My picks", "Press Record my pick on the Build tab when you create a warrior from a suggestion. The My picks tab then finds that "
             "warrior in the saves (same race and starting stats) and compares the predicted win rate with the real one, overall and by "
             "grade. It tells you whether the tool's advice is holding up. Warriors with fewer than 8 fights are marked too early to judge."),
            ("Keep or re-roll", "A replacement warrior gets one re-roll and must keep whatever it gives. The roll check compares the best build "
             "this roll can make with 300 random rolls made the way the game makes them: it shows what a re-roll averages, how often a "
             "re-roll beats this roll, and says KEEP (re-roll rarely better), USE YOUR RE-ROLL (usually better) or CLOSE CALL."),
            ("Training plan", "Each build comes with a training plan for the new warrior: the game's training chances for its INT and CON "
             "(three sessions a turn), the order of sessions that gains the most combat worth, and the levels expected after a typical career "
             "in your history."),
            ("Armor and helm", "Each build also gets body armor and helm suggestions: what similar warriors in your history wore and how they "
             "did, limited to what the build's STR can carry without the game's under-strength penalty (Dwarves get one tier extra). "
             "Heavier pieces that similar warriors used but this build cannot carry are listed as not recommended. The top pair shows "
             "how much DEX it costs, since armor and helm reduce the DEX used for dodge and initiative. The starting value of each piece is measured "
             "in the game's combat by rb_simulate.py gear (warriors replayed wearing each piece they can carry; the DEX cost is already included), "
             "and the history of similar warriors adjusts it. Pieces nobody similar has worn are only suggested when the game's numbers favour them clearly."),
            ("Race benefits from the game", "Each race has built-in bonuses and penalties in the game's races.py: hit points, damage, "
             "initiative, dodge and parry, special abilities, and for Half-Orcs extra gains at DEX 15, 18 and 22. The tool "
             "reads them (Settings > Game code folder; a bundled copy is used if the folder is missing) and feeds them into the "
             "prediction, so races with few warriors in your history still get a sensible answer. The results panel lists what the game "
             "gives the suggested race, the hit points of the build, and whether the weapons seen in your history suit that race and "
             "that much strength. Weapons the game penalises for the race (for example Battle Axe or War Hammer for a Tabaxi or Goblin, "
             "who lose 10 to hit and 10 dodge with heavy weapons) are never recommended, however well other races did with them. The "
             "Insights tab shows the rules next to how each race has actually done."),
            ("Success score", "A blend of win rate, kills per fight and career length (weights in Settings). Win rate is pulled toward 50% "
             "for short careers so one lucky fight does not count."),
            ("Grades", "The grade compares a suggested build with the builds in your history. A = top 10%, B = top 30%, C = about average, "
             "D = below average, E = bottom 20%. A poor roll can only be improved so far, so a good roll earns better grades."),
            ("Confidence score", "Separate from the grade. The grade says how good a build looks; confidence says how much to trust "
             "that. It is 0-100 and combines: stability (does the answer survive resampling the history), how close the similar "
             "real warriors are, how many warriors of that race are in the history, and the model's held-out accuracy. A stat level "
             "the history never covers costs points. High is 70+, Medium 45-69, Low below 45. A Low confidence A-grade build is a "
             "hint worth checking against the similar warriors, not a promise."),
            ("Model accuracy", "Shown in the status line. It comes from hiding some warriors, predicting them, and checking the "
             "predictions. Under 0.15 is very weak: treat suggestions as hints. Around 0.4 is moderate."),
            ("Similar warriors", "Each suggestion lists the closest builds in your history and how they did. Trust this as much as the grade."),
            ("Limits", "A race's results also reflect who chose it and how they played it, not only the race itself. Each race learns "
             "its own stat preferences from fewer samples. Stat levels the history has never seen are flagged. The "
             "weapon shown is each warrior's current primary weapon, not what they started with. Training gains after creation are ignored."),
            ("Changing your mind", "Everything in Settings can be changed and re-learned in a second. Try 'Only my warriors', or give kills "
             "more weight, and compare the suggestions."),
        ]
        for h, body in parts:
            txt.insert("end", h + "\n", "h")
            txt.insert("end", body + "\n")
        txt.config(state="disabled")

    # ------------------------------------------------------------------ misc
    def _save(self):
        try:
            with open(SETTINGS, "w", encoding="utf-8") as f:
                json.dump(self.s, f, indent=2)
        except OSError:
            pass

    def _close(self):
        r = self._roll()
        self.s["race"], self.s["any_race"] = self.race.get(), bool(self.any_race.get())
        if r:
            self.s["roll"] = [r[a] for a in D.ATTRS]
        self._save()
        self.destroy()


NO_SLOT = "(no specific slot)"


def _slot_text(slot):
    if not slot:
        return ""
    return "%s: %s" % (slot.get("team") or "?", slot.get("replaces") or "empty slot")


if __name__ == "__main__":
    App().mainloop()
