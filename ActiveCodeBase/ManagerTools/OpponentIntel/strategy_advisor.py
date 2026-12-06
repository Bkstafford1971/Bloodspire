"""Bloodspire Strategy Advisor.

Pick one of your warriors. The tool simulates the warrior's current strategy table against everyone it may
challenge, then tries other styles on each strategy row and other activity levels on the default row, and tells you
which changes actually help. Top candidates are re-tested on fresh fights so luck is not mistaken for improvement.

Run:  python strategy_advisor.py        (or double-click RUN_StrategyAdvisor.bat)
Settings (saves folder, game folder, your manager) come from the Manager Hub when launched there (BS_* variables),
otherwise from settings.json next to this file (shared with the Rival Dossier).
"""
import argparse
import multiprocessing as mp
import os
import queue
import random
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import oi_profiles as P  # noqa: E402
import sa_engine as E  # noqa: E402
import cf_core as core  # noqa: E402
import cf_pick  # noqa: E402
import cf_theme as theme  # noqa: E402
import oi_help  # noqa: E402
import sa_history  # noqa: E402
from rival_dossier import load_settings, save_settings, make_tree, fill, bars  # noqa: E402

ARENA_ALL = "All arenas"
ARENA_CHOICES = [ARENA_ALL] + list(core.ARENA_LABEL.values())
EVERYONE = "(Everyone in range)"
SCOPES = {"All strategy rows (slower, thorough)": "all", "Default row only (fast)": "default"}


class App(ttk.Frame):
    def __init__(self, master, pending=None):
        super().__init__(master, padding=8)
        self.pending = pending or {}
        self.opp_list = []
        self._sims_prev = None
        self.single = None
        self.pack(fill="both", expand=True)
        self.s = load_settings()
        self.W = None
        self.profiles = {}
        self.world = None
        self.arena_cache = {}
        self.pool = []              # all valid pool entries for the chosen warrior
        self.me_w = None            # WarriorProfile
        self.result = None
        self.q = queue.Queue()
        self.cancel = threading.Event()
        self.running = False
        self.t0 = 0.0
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
        ttk.Label(top, text="Game folder").grid(row=1, column=0, sticky="w")
        self.engine_var = tk.StringVar(value=self.s["engine_dir"])
        ttk.Entry(top, textvariable=self.engine_var).grid(row=1, column=1, sticky="ew", padx=6, pady=2)
        ttk.Button(top, text="Reload", command=self.reload).grid(row=0, column=2, rowspan=2, padx=(8, 0))
        self.status = ttk.Label(top, text="", foreground=theme.DUST)
        self.status.grid(row=2, column=0, columnspan=3, sticky="w")

        pick = ttk.Frame(self)
        pick.pack(fill="x", pady=(6, 0))
        self.mgr_var, self.team_var, self.war_var = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.mgr_cb = self._combo(pick, "Manager", self.mgr_var, 24, self._mgr_changed)
        self.team_cb = self._combo(pick, "Team", self.team_var, 24, self._team_changed)
        self.arena_var = tk.StringVar(value=self.s.get("adv_arena", ARENA_ALL))
        if self.arena_var.get() not in ARENA_CHOICES:
            self.arena_var.set(ARENA_ALL)
        self.arena_cb = self._combo(pick, "Arena", self.arena_var, 14, self._arena_changed)
        self.arena_cb["values"] = ARENA_CHOICES
        self.war_cb = self._combo(pick, "Warrior", self.war_var, 28, self._war_changed)

        row2 = ttk.Frame(self)
        row2.pack(fill="x", pady=(6, 0))
        self.opp_var = tk.StringVar(value=EVERYONE)
        self.opp_cb = self._combo(row2, "Counter-pick against", self.opp_var, 48, self._opp_changed)
        ttk.Label(row2, text="  (leave on Everyone in range for whole-pool advice)", foreground=theme.DUST).pack(
            side="left")

        opt = ttk.Frame(self)
        opt.pack(fill="x", pady=(6, 0))
        ttk.Label(opt, text="Sims per matchup").pack(side="left")
        self.sims_var = tk.IntVar(value=int(self.s.get("adv_sims", 30)))
        self.sims_sp = ttk.Spinbox(opt, from_=5, to=200, increment=5, textvariable=self.sims_var, width=5)
        self.sims_sp.pack(side="left", padx=4)
        ttk.Label(opt, text="Max opponents").pack(side="left", padx=(10, 0))
        self.cap_var = tk.IntVar(value=int(self.s.get("adv_cap", 50)))
        self.cap_sp = ttk.Spinbox(opt, from_=5, to=300, increment=5, textvariable=self.cap_var, width=5)
        self.cap_sp.pack(side="left", padx=4)
        self.seed_var = tk.BooleanVar(value=bool(self.s.get("adv_newseed", False)))
        self.seed_cb = ttk.Checkbutton(opt, text="New seed each analysis", variable=self.seed_var)
        self.seed_cb.pack(side="left", padx=(10, 0))
        ttk.Label(opt, text="Try").pack(side="left", padx=(10, 0))
        self.scope_var = tk.StringVar(value=list(SCOPES)[0])
        self.scope_cb = ttk.Combobox(opt, textvariable=self.scope_var, values=list(SCOPES), state="readonly",
                                     width=34)
        self.scope_cb.pack(side="left", padx=4)
        self.run_btn = ttk.Button(opt, text="Analyze", command=self.start)
        self.run_btn.pack(side="left", padx=(10, 4))
        self.cancel_btn = ttk.Button(opt, text="Cancel", command=self.cancel.set)
        self.cancel_btn.pack(side="left")
        self.cancel_btn.state(["disabled"])
        self.prog = ttk.Progressbar(self, maximum=100)
        self.prog.pack(fill="x", pady=(6, 0))
        self.info = ttk.Label(self, text="", foreground=theme.DUST, wraplength=1100, justify="left")
        self.info.pack(anchor="w", pady=(2, 4))

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True)
        self._tab_advice()
        self._tab_history()
        self._tab_matchups()
        self._tab_pool()
        oi_help.glossary_tab(self.nb, oi_help.ADVISOR_GLOSSARY)
        self._add_tips()

    def _add_tips(self):
        T = oi_help.tip
        T(self.mgr_cb, "The manager whose warrior you want to analyse. Any manager works, not just you.")
        T(self.arena_cb, "Show only this team's warriors in one arena (Regular, Elite Spire or Soul Spire). The arena "
                         "a warrior fights in decides who it can challenge.")
        T(self.war_cb, "The warrior to analyse. Its arena decides who it may challenge.")
        T(self.opp_cb, "Leave on 'Everyone in range' for the best table against the whole pool, or pick one warrior "
                       "to tune against only them (counter-pick).")
        T(self.sims_sp, "Simulated fights per opponent. More is steadier but slower. Counter-pick raises it to 200 "
                        "because there is only one opponent.")
        T(self.seed_cb, "Off: the same random seeds are used every time, so re-running gives identical results. "
                        "On: every Analyze uses fresh random fights, so repeated runs show how much the result "
                        "moves by luck alone.")
        T(self.cap_sp, "If your warrior can challenge more warriors than this, an evenly spread sample is used so the "
                       "run stays fast.")
        T(self.scope_cb, "All strategy rows tries every style on every row. Default row only tries the 'Always' row "
                         "and its activity level: faster, and usually where the biggest gain is.")
        T(self.run_btn, "Run the analysis. The best changes are tested a second time on fresh fights.")
        T(self.cancel_btn, "Stop the analysis.")

    def _combo(self, parent, label, var, width, cb):
        ttk.Label(parent, text=label).pack(side="left", padx=(0 if label in ("Manager", "Counter-pick against") else 10, 0))
        c = ttk.Combobox(parent, textvariable=var, state="readonly", width=width)
        c.pack(side="left", padx=4)
        c.bind("<<ComboboxSelected>>", lambda _e: cb())
        cf_pick.type_ahead(c)
        return c

    def _tab_advice(self):
        f = oi_help.scroll_page(self.nb, "Advice", padding=8)
        self.headline = ttk.Label(f, text="Pick a warrior and click Analyze.", font="CFSerifSmall",
                                  wraplength=1100, justify="left")
        self.headline.pack(anchor="w")
        cols = [("c", "Change", 400, "w"), ("sp", "Sweep win %", 90, "e"), ("sd", "Sweep change", 105, "e"),
                ("cp", "Re-test win %", 90, "e"), ("cd", "Re-test change", 95, "e"), ("pm", "+/-", 50, "e"),
                ("v", "Verdict", 130, "w")]
        fr, self.adv_tree = make_tree(f, cols, height=9, tips=oi_help.ADVICE_TIPS)
        fr.pack(fill="both", expand=True, pady=6)
        self.adv_tree.tag_configure("good", foreground=theme.BRASS)
        self.adv_tree.tag_configure("bad", foreground=theme.BLOOD_TXT)
        ttk.Label(f, text="Suggested strategy table", font="CFBold", foreground=theme.BRASS).pack(anchor="w")
        self.table_txt = tk.Text(f, height=8, bg=theme.SLAB, fg=theme.BONE, font="CFMono", relief="flat", wrap="none")
        self.table_txt.pack(fill="x")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(4, 0))
        ttk.Button(row, text="Copy as text", command=self.copy_table).pack(side="left")
        ttk.Label(row, text="  The tool never edits your warrior. Apply changes in the game client.",
                  foreground=theme.DUST).pack(side="left")

    def _tab_history(self):
        f = oi_help.scroll_page(self.nb, "What worked", padding=8)
        self.hist_head = ttk.Label(f, text="Pick a warrior to see what has worked for similar warriors.", font="CFSerifSmall",
                                   wraplength=1100, justify="left")
        self.hist_head.pack(anchor="w")
        ttk.Label(f, text="Default row (the 'Always' row): style and activity used by warriors with the same weapon, best first",
                  font="CFBold", foreground=theme.BRASS).pack(anchor="w", pady=(8, 0))
        cols = [("st", "Style", 200, "w"), ("ac", "Activity", 70, "e"), ("n", "Warriors", 75, "e"), ("sm", "Same race", 80, "e"),
                ("ft", "Fights", 70, "e"), ("wr", "Win % (adjusted)", 120, "e"), ("me", "Yours", 80, "w")]
        fr, self.hist_default = make_tree(f, cols, height=9)
        fr.pack(fill="x", pady=4)
        self.hist_default.tag_configure("cur", foreground=theme.BRASS)
        ttk.Label(f, text="Triggered rows that better warriors tend to have (win % with the row, and how much better than warriors without it)",
                  font="CFBold", foreground=theme.BRASS).pack(anchor="w", pady=(8, 0))
        cols = [("tr", "Trigger", 300, "w"), ("st", "Style", 170, "w"), ("n", "Warriors", 75, "e"), ("wr", "Win % (adjusted)", 120, "e"),
                ("lf", "Better by", 90, "e"), ("me", "Yours", 80, "w")]
        fr2, self.hist_trig = make_tree(f, cols, height=9)
        fr2.pack(fill="x", pady=4)
        self.hist_note = ttk.Label(f, text="", foreground=theme.DUST, wraplength=1100, justify="left")
        self.hist_note.pack(anchor="w", pady=(4, 0))

    def _fill_history(self):
        fill(self.hist_default, [])
        fill(self.hist_trig, [])
        self.hist_note.config(text="")
        if not self.me_w or not self.world:
            self.hist_head.config(text="Pick a warrior to see what has worked for similar warriors.")
            return
        ev = sa_history.evidence(self.world, self.me_w)
        if not ev or not ev["default"]:
            n = ev["n"] if ev else 0
            self.hist_head.config(text=f"Only {n} other warriors with {self.me_w.primary_weapon} and at least {sa_history.MIN_FIGHTS} fights are "
                                       "in the saves, which is too few to show a pattern.")
            return
        self.hist_head.config(text=f"{ev['n']} other warriors used {ev['weapon']} ({ev['race_n']} of them {ev['race']}). Together they won "
                                   f"{ev['base']:.0f}% of their fights. Other races count 40% as much as {ev['race']}.")
        fill(self.hist_default, [(d["style"], d["activity"], d["n"], d["same"], d["fights"], f"{d['rate']:.1f}%", "current" if d["current"] else "")
                                 for d in ev["default"][:12]])
        fill(self.hist_trig, [(t["trigger"], t["style"], t["n"], f"{t['rate']:.1f}%", f"{t['lift']:+.1f}", "has it" if t["have"] else "")
                              for t in ev["triggers"][:12]])
        self.hist_note.config(text="This is what real warriors did, not a test of your warrior. A better win rate can come from stronger warriors "
                                   "choosing a style as much as from the style itself, so treat it as a guide and confirm it with the Analyze "
                                   "button (which replays your warrior's fights). Rows with fewer than 3 warriors are left out.")

    def _tab_matchups(self):
        f = oi_help.scroll_page(self.nb, "Matchups", padding=8)
        ttk.Label(f, text="Your current table's win % by the opponent's default style (baseline fights).",
                  foreground=theme.DUST).pack(anchor="w")
        fr, self.style_tree = make_tree(f, [("s", "Opponent style", 170, "w"), ("n", "Opponents", 80, "e"),
                                            ("p", "Your win %", 90, "e")], height=8,
                                        tips=oi_help.STYLE_MATCHUP_TIPS)
        fr.pack(fill="x", pady=4)
        fr, self.opp_tree = make_tree(f, [("n", "Opponent", 200, "w"), ("s", "Default style", 140, "w"),
                                          ("w", "Wins", 60, "e"), ("t", "Fights", 60, "e"), ("p", "Win %", 70, "e")],
                                      height=14, tips=oi_help.OPP_TIPS)
        fr.pack(fill="both", expand=True)

    def _tab_pool(self):
        f = oi_help.scroll_page(self.nb, "Pool & current table", padding=8)
        self.pool_note = ttk.Label(f, text="", foreground=theme.DUST)
        self.pool_note.pack(anchor="w")
        self.rows_lbl = ttk.Label(f, text="", font="CFMono", justify="left")
        self.rows_lbl.pack(anchor="w", pady=(4, 6))
        self.charts = {}
        for key, head in (("style", "Opponents' default styles"), ("weapon", "Opponents' weapons")):
            ttk.Label(f, text=head, font="CFBold", foreground=theme.BRASS).pack(anchor="w", pady=(6, 2))
            c = tk.Canvas(f, height=20, bg=theme.PIT, highlightthickness=0)
            c.pack(fill="x")
            self.charts[key] = c

    # ------------------------------------------------------------------ loading and pickers
    def reload(self):
        saves, eng = self.saves_var.get().strip(), self.engine_var.get().strip()
        msg = core.validate_saves_dir(saves)
        if msg:
            self.status.config(text=msg, foreground=theme.BLOOD_TXT)
            return
        try:
            self.W, _ = core.load_engine(eng)
        except Exception as ex:
            self.status.config(text=f"Game engine not found: {ex}", foreground=theme.BLOOD_TXT)
            return
        self.world = P.load_world(saves)
        self.profiles = P.build_profiles(self.world)
        self.arena_cache = {}
        save_settings({**self.s, "saves_dir": saves, "engine_dir": eng})
        self.status.config(text=f"Turn {self.world['turn']}: {len(self.world['teams'])} teams, "
                                f"{len(self.profiles)} managers", foreground=theme.DUST)
        names = sorted((p.name for p in self.profiles.values()), key=str.lower)
        self.mgr_cb["values"] = names
        want = self.s.get("my_manager", "")
        self.mgr_var.set(want if want in names else (names[0] if names else ""))
        self._mgr_changed()
        self._apply_pending()

    def _apply_pending(self):
        """Command-line preselection (used when the Rival Dossier opens the Advisor on a matchup)."""
        pd, self.pending = self.pending, {}
        if not pd:
            return

        def pick(cb, name, cb_fn, prefix=False):
            for i, v in enumerate(cb["values"]):
                v = str(v).lower()
                if v == name.lower() or (v.startswith(name.lower()) if prefix else v.startswith(name.lower() + "  (")):
                    cb.current(i)
                    cb_fn()
                    return True
            return False
        if pd.get("manager"):
            pick(self.mgr_cb, pd["manager"], self._mgr_changed)
        if pd.get("team"):
            pick(self.team_cb, pd["team"], self._team_changed)
        if pd.get("warrior"):
            if self.arena_var.get() != ARENA_ALL:         # never hide the warrior we were asked to open
                self.arena_var.set(ARENA_ALL)
                self._team_changed()
            pick(self.war_cb, pd["warrior"], self._war_changed)
        if pd.get("opponent"):
            om = pd.get("opponent_manager")
            hit = (pd["opponent"] + "  (" + om + ",") if om else None
            if not (hit and pick(self.opp_cb, hit, self._opp_changed, prefix=True)):
                pick(self.opp_cb, pd["opponent"], self._opp_changed)
        if pd.get("run") and self.me_w:
            self.after(300, self.start)

    def _mgr_changed(self):
        p = self.profiles.get(self.mgr_var.get().strip().lower())
        self.teams = sorted(p.teams, key=lambda t: t.team_name.lower()) if p else []
        self.team_cb["values"] = [t.team_name for t in self.teams]
        if self.teams:
            self.team_cb.current(0)
        else:
            self.team_var.set("")
        self._team_changed()

    def _arena_changed(self):
        self.s["adv_arena"] = self.arena_var.get()
        save_settings({**self.s, "saves_dir": self.saves_var.get(), "engine_dir": self.engine_var.get()})
        self._team_changed()

    def _arena_key(self):
        """Arena key chosen in the Arena dropdown, or '' for all arenas."""
        for key, label in core.ARENA_LABEL.items():
            if label == self.arena_var.get():
                return key
        return ""

    def _team_changed(self):
        i = self.team_cb.current()
        arena = self._arena_key()
        ws = self.teams[i].warriors if 0 <= i < len(self.teams) else []
        self.wars = sorted((w for w in ws if not arena or w.arena == arena), key=lambda w: w.name.lower())
        self.war_cb["values"] = [f"{w.name}  ({core.ARENA_LABEL.get(w.arena, w.arena).split()[0]})" for w in self.wars]
        if self.wars:
            self.war_cb.current(0)
        else:
            self.war_var.set("")
        self._war_changed()

    def _war_changed(self):
        i = self.war_cb.current()
        self.me_w = self.wars[i] if 0 <= i < len(self.wars) else None
        self.result = None
        fill(self.adv_tree, [])
        fill(self.style_tree, [])
        fill(self.opp_tree, [])
        self.table_txt.delete("1.0", "end")
        if self.me_w:
            self.headline.config(text="Pick a warrior and click Analyze.")
        elif self._arena_key() and self.team_var.get():
            self.headline.config(text=f"{self.team_var.get()} has no living warriors in "
                                      f"{core.ARENA_LABEL.get(self._arena_key())}. Pick another team or arena.")
        else:
            self.headline.config(text="No warriors to analyze.")
        self._load_pool()
        self._fill_history()

    def _load_pool(self):
        w = self.me_w
        self.pool = []
        if not w or not self.W:
            return
        arena = w.arena
        data = self.arena_cache.get(arena)
        if data is None:
            data = self.arena_cache[arena] = core.load_arena(self.saves_var.get().strip(), arena)
        team = next((t for t in data["teams"] if t["team_id"] == w.team_id),
                    {"team_id": w.team_id, "manager_name": w.manager, "avoid_managers": []})
        self.pool, _tier = core.build_pool(self.W, data, arena, team, w.raw)
        self.opp_list = sorted(self.pool, key=lambda e: ((e["team"]["manager_name"] or "").lower(),
                                                          (e["warrior"].get("name") or "").lower()))
        self.opp_cb["values"] = [EVERYONE] + [f'{e["warrior"].get("name")}  ({e["team"]["manager_name"]}, '
                                              f'{core._lbl(e["tier"])})' for e in self.opp_list]
        self.opp_var.set(EVERYONE)
        if self._sims_prev is not None:
            self.sims_var.set(self._sims_prev)
            self._sims_prev = None
        self.rows_lbl.config(text="Current strategy table (" + ("challenge set" if E.effective_key(w.raw) ==
                                                                "challenge_strategies" else "standard set") + ")\n  "
                             + "\n  ".join(E.describe_rows(w.raw)))
        self.pool_note.config(text=f"{len(self.pool)} warriors in {core.ARENA_LABEL.get(arena, arena)} may be "
                                   f"challenged by {w.name}.")
        from collections import Counter
        st = Counter(E.default_style(e["warrior"]) for e in self.pool)
        wp = Counter(e["warrior"].get("primary_weapon") or "?" for e in self.pool)
        self.update_idletasks()
        bars(self.charts["style"], st.most_common(10), theme.BRASS)
        bars(self.charts["weapon"], wp.most_common(10), theme.BLOOD)

    def _selected_opp(self):
        i = self.opp_cb.current()
        return self.opp_list[i - 1] if 0 < i <= len(self.opp_list) else None

    def _opp_changed(self):
        e = self._selected_opp()
        if e and self._sims_prev is None:
            self._sims_prev = int(self.sims_var.get() or 30)
            self.sims_var.set(max(200, self._sims_prev))      # one opponent: spend the fights where they count
        elif not e and self._sims_prev is not None:
            self.sims_var.set(self._sims_prev)
            self._sims_prev = None
        w = self.me_w
        if not w:
            return
        base_txt = self.rows_lbl.cget("text").split("\n\nOpponent")[0]
        if e:
            o = e["warrior"]
            self.pool_note.config(text=f"Counter-pick: {w.name} against {o.get('name')} ({e['team']['manager_name']}, "
                                       f"{core._lbl(e['tier'])}), {o.get('primary_weapon')}, {o.get('armor')}.")
            self.rows_lbl.config(text=base_txt + "\n\nOpponent's strategy table\n  " + "\n  ".join(E.describe_rows(o)))
        else:
            self.pool_note.config(text=f"{len(self.pool)} warriors in {core.ARENA_LABEL.get(w.arena, w.arena)} may be "
                                       f"challenged by {w.name}.")
            self.rows_lbl.config(text=base_txt)

    # ------------------------------------------------------------------ run
    def start(self):
        w = self.me_w
        if self.running or not w:
            return
        if not self.pool:
            self.info.config(text="No valid opponents for this warrior.", foreground=theme.BLOOD_TXT)
            return
        n = max(5, int(self.sims_var.get() or 30))
        cap = max(5, int(self.cap_var.get() or 50))
        scope = SCOPES.get(self.scope_var.get(), "all")
        self.s.update({"adv_sims": self._sims_prev if self._sims_prev is not None else n, "adv_cap": cap, "adv_newseed": bool(self.seed_var.get())})
        save_settings({**self.s, "saves_dir": self.saves_var.get(), "engine_dir": self.engine_var.get()})
        one = self._selected_opp()
        ents = [one] if one else E.pick_opponents(self.pool, cap)
        opps = [e["warrior"] for e in ents]
        self.single = one
        self.cancel.clear()
        self.running = True
        self.run_btn.state(["disabled"])
        self.cancel_btn.state(["!disabled"])
        self.prog["value"] = 0
        self.t0 = time.time()
        self.info.config(text=(f"Counter-pick against {opps[0].get('name')}." if one
                               else f"Using {len(opps)} of {len(self.pool)} opponents."), foreground=theme.DUST)
        eng = self.engine_var.get().strip()
        me = w.raw
        workers = int(self.s["workers"])
        threading.Thread(target=self._worker, args=(eng, workers, me, opps, w.arena, n, scope,
                                                   random.randrange(1, 100000) * 2 if self.seed_var.get() else 0),
                         daemon=True).start()
        self.after(150, self._poll, len(opps), {"stage": "Starting", "fights": 0})

    def _worker(self, eng, workers, me, opps, arena, n, scope, seed_offset=0):
        try:
            res = E.advise(eng, workers, me, opps, arena, n, scope, self.q.put, self.cancel, seed_offset)
            self.q.put(("result", res))
        except E.Cancelled:
            self.q.put(("cancelled",))
        except Exception as ex:
            self.q.put(("error", f"{type(ex).__name__}: {ex}"))

    def _poll(self, nopp, st):
        end = None
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "plan":
                    st["fights"] = m[1]
                elif m[0] == "stage":
                    st["stage"] = m[1]
                elif m[0] == "progress":
                    self.prog["value"] = 100.0 * m[1] / max(1, m[2])
                elif m[0] in ("result", "cancelled", "error"):
                    end = m
        except queue.Empty:
            pass
        el = time.time() - self.t0
        if end is None:
            self.info.config(text=f"{st['stage']}...  {self.prog['value']:.0f}%   ({el:.0f}s, about "
                                  f"{st['fights']:,} simulated fights in total)", foreground=theme.DUST)
            self.after(200, self._poll, nopp, st)
            return
        self.running = False
        self.run_btn.state(["!disabled"])
        self.cancel_btn.state(["disabled"])
        if end[0] == "result":
            self.prog["value"] = 100
            self.result = end[1]
            self.info.config(text=f"Finished in {el:.0f}s: {end[1]['fights']:,} simulated fights against "
                                  f"{end[1]['opps']} opponents.", foreground=theme.DUST)
            self.show(end[1])
        elif end[0] == "cancelled":
            self.info.config(text="Cancelled.", foreground=theme.DUST)
        else:
            self.info.config(text="Analysis failed: " + end[1], foreground=theme.BLOOD_TXT)

    # ------------------------------------------------------------------ results
    def show(self, r):
        w = self.me_w
        rows = []
        tags = []
        shown = []
        if r["combined"] and r["combined"].get("conf"):
            shown.append(r["combined"])
        shown += [c for c in r["candidates"] if c["delta"] > 0 or c.get("conf")][:14]
        for c in shown:
            cf = c.get("conf")
            rows.append((c["label"], f"{c['pct']:.1f}%" if "pct" in c else "-",
                         f"{c['delta']:+.1f}" if "delta" in c else "-",
                         f"{cf['pct']:.1f}%" if cf else "-", f"{cf['delta']:+.1f}" if cf else "-",
                         f"{cf['se']:.1f}" if cf else (f"{c['se']:.1f}" if "se" in c else "-"),
                         cf["verdict"] if cf else "Not re-tested"))
            tags.append("good" if cf and cf["verdict"] == "Likely better" else ("bad" if cf and cf["verdict"] == "Worse" else ""))
        self.adv_tree.delete(*self.adv_tree.get_children())
        for row, tg in zip(rows, tags):
            self.adv_tree.insert("", "end", values=row, tags=(tg,) if tg else ())
        self.adv_tree.resort()

        best = self._best(r)
        base = r["baseline_pct"]
        who = f" against {self.single['warrior'].get('name')}" if self.single else ""
        if best:
            c, cf = best
            self.headline.config(text=f"{w.name}{who} wins {base:.1f}% with its current table "
                                      f"({r['conf_baseline_pct']:.1f}% on the re-test fights). Best re-tested change: "
                                      f"{c['label']}  ({cf['delta']:+.1f} points, {cf['verdict'].lower()}).")
        else:
            self.headline.config(text=f"{w.name}{who} wins {base:.1f}% with its current table. No single style or activity "
                                      "change clearly beats it once re-tested on fresh fights, so the table is already "
                                      "near the best this tool can find (or any gain is smaller than the noise).")
        self._suggest(r, best)
        fill(self.style_tree, [(s, c, f"{p:.0f}%") for s, c, p in r["by_style"]])
        fill(self.opp_tree, [(o["name"], o["style"], o["wins"], o["n"],
                              f"{100.0 * o['wins'] / o['n']:.0f}%" if o["n"] else "-")
                             for o in sorted(r["per_opp"], key=lambda o: (o["wins"] / o["n"]) if o["n"] else 0)])

    @staticmethod
    def _best(r):
        pool = [(c, c["conf"]) for c in r["candidates"] if c.get("conf")]
        if r["combined"] and r["combined"].get("conf"):
            pool.append((r["combined"], r["combined"]["conf"]))
        pool = [p for p in pool if p[1]["verdict"] in ("Likely better", "Maybe better")]
        return max(pool, key=lambda p: p[1]["delta"]) if pool else None

    def _suggest(self, r, best):
        w = self.me_w
        self.table_txt.delete("1.0", "end")
        key = E.effective_key(w.raw)
        old = w.raw.get(key) or []
        if not best:
            self.table_txt.insert("end", "Keep your current table:\n" + "\n".join(E.describe_rows(w.raw)))
            return
        c = best[0]
        new = c["warrior"].get(key) or []
        lines = []
        for i, (a, b) in enumerate(zip(old, new), 1):
            mark = "   <-- change" if (a.get("style"), a.get("activity")) != (b.get("style"), b.get("activity")) else ""
            lines.append(f'{i}. {b.get("trigger")}: {b.get("style")} @ {b.get("activity")}{mark}')
        self.table_txt.insert("end", f"Suggested ({c['label']}):\n" + "\n".join(lines))

    def copy_table(self):
        self.clipboard_clear()
        self.clipboard_append(self.table_txt.get("1.0", "end").strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manager")
    ap.add_argument("--team")
    ap.add_argument("--warrior")
    ap.add_argument("--opponent")
    ap.add_argument("--opponent-manager", dest="opponent_manager")
    ap.add_argument("--run", action="store_true")
    a = ap.parse_args()
    root = tk.Tk()
    root.title("Bloodspire Strategy Advisor")
    theme.apply(root)
    root.geometry("1180x800")
    App(root, pending={k: v for k, v in vars(a).items() if v})
    root.mainloop()


if __name__ == "__main__":
    mp.freeze_support()
    main()
