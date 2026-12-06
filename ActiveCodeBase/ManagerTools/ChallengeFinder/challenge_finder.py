"""Bloodspire Warrior Optimizer.

Pick the server's saves folder, pick one of your warriors, and the tool simulates that warrior against every
warrior it may legally challenge in the arena (50 fights each by default, real combat engine), then ranks the
opponents by win rate. One tab per arena; each tab uses only that arena's pool.

Run:  python challenge_finder.py        (or double-click RunChallengeFinder.bat)
"""
import csv
import json
import multiprocessing as mp
import os
import queue
import sys
import threading
import tkinter as tk
from concurrent.futures import ProcessPoolExecutor, as_completed
from tkinter import filedialog, messagebox, ttk

import cf_core as core
import cf_fetch
import cf_help
import cf_lab
import cf_pick
import cf_plan
import cf_theme as theme

APP_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(APP_DIR, "settings.json")
sys.path.insert(0, os.path.dirname(APP_DIR))
import tool_paths  # noqa: E402  (finds the game and saves folders on any machine)


def load_settings():
    try:
        with open(SETTINGS, "r", encoding="utf-8") as f:
            s = json.load(f)
    except Exception:
        s = {}
    # Manager Hub shared settings (environment variables) override the saved values when set.
    for key, var in (("saves_dir", "BS_SAVES_DIR"), ("engine_dir", "BS_ENGINE_DIR"),
                     ("planner_manager", "BS_MANAGER"), ("server_url", "BS_SERVER_URL")):
        if os.environ.get(var):
            s[key] = os.environ[var]
    # A blank or missing folder (e.g. a path from another PC) falls back to the auto-detected one.
    s["engine_dir"] = tool_paths.resolve(s.get("engine_dir"), tool_paths.game_dir)
    s["saves_dir"] = tool_paths.resolve(s.get("saves_dir"), tool_paths.saves_dir)
    return s


def save_settings(d):
    try:
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2)
    except Exception:
        pass


ALL_MGRS = "(All managers)"

COLS = [  # key, heading, width, anchor
    ("rank", "#", 34, "e"), ("name", "Opponent", 130, "w"), ("race", "Race", 70, "w"),
    ("record", "W-L-K", 64, "center"), ("team", "Team", 130, "w"), ("manager", "Manager", 100, "w"),
    ("tier", "Tier", 80, "w"), ("rec", "Rec", 40, "e"), ("fights", "Fights", 50, "e"),
    ("wins", "Wins", 70, "center"), ("pct", "Win %", 55, "e"),
    ("kills", "Kills", 45, "e"), ("deaths", "My deaths", 70, "e"), ("avg_min", "Avg min", 60, "e"),
    ("accept", "Accept %", 65, "e"), ("notes", "Notes", 150, "w"),
]


class ArenaTab(ttk.Frame):
    def __init__(self, app, arena):
        super().__init__(app.nb, padding=12)
        self.app, self.arena = app, arena
        self.data = None
        self.team = None
        self.warrior = None
        self.pool = []               # challenge pool entries for the selected warrior
        self.rows = {}               # key -> result row (all of them, not just the top N)
        self.run_thread = None
        self.cancel = threading.Event()
        self.q = queue.Queue()
        self.single_entries = []
        self._build()

    # ------------------------------------------------------------------ layout
    def _build(self):
        app = self.app
        # ---- who is challenging
        pick = ttk.LabelFrame(self, text="Challenger", padding=10)
        pick.pack(fill="x")
        ttk.Label(pick, text="Manager").grid(row=0, column=0, sticky="w")
        self.cmgr_var = tk.StringVar()
        self.cmgr_cb = ttk.Combobox(pick, textvariable=self.cmgr_var, state="readonly", width=28)
        self.cmgr_cb.grid(row=0, column=1, padx=(6, 24), sticky="w")
        self.cmgr_cb.bind("<<ComboboxSelected>>", lambda e: self._cmgr_changed())
        ttk.Label(pick, text="Team").grid(row=0, column=2, sticky="w")
        self.team_var = tk.StringVar()
        self.team_cb = ttk.Combobox(pick, textvariable=self.team_var, state="readonly", width=32)
        self.team_cb.grid(row=0, column=3, padx=(6, 24), sticky="w")
        self.team_cb.bind("<<ComboboxSelected>>", lambda e: self._team_changed())
        ttk.Label(pick, text="Warrior").grid(row=0, column=4, sticky="w")
        self.war_var = tk.StringVar()
        self.war_cb = ttk.Combobox(pick, textvariable=self.war_var, state="readonly", width=28)
        self.war_cb.grid(row=0, column=5, padx=(6, 0), sticky="w")
        self.war_cb.bind("<<ComboboxSelected>>", lambda e: self._warrior_changed())
        ttk.Label(pick, text="Opponents from").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.mgr_var = tk.StringVar(value=ALL_MGRS)
        self.mgr_cb = ttk.Combobox(pick, textvariable=self.mgr_var, state="readonly", width=28, values=[ALL_MGRS])
        self.mgr_cb.grid(row=1, column=1, padx=(6, 24), pady=(8, 0), sticky="w")
        self.mgr_cb.bind("<<ComboboxSelected>>", lambda e: self._manager_changed())
        opts = ttk.Frame(pick)
        opts.grid(row=1, column=2, columnspan=4, sticky="w", pady=(8, 0))
        self.champ_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="Include champion", variable=self.champ_var,
                        command=self._warrior_changed).pack(side="left", padx=(0, 24))
        ttk.Label(opts, text="Sims per matchup").pack(side="left")
        ttk.Spinbox(opts, from_=1, to=2000, textvariable=app.sims_var, width=5).pack(side="left", padx=(6, 24))
        ttk.Label(opts, text="Show top").pack(side="left")
        ttk.Spinbox(opts, from_=1, to=500, textvariable=app.top_var, width=4).pack(side="left", padx=6)
        for cb in (self.cmgr_cb, self.team_cb, self.war_cb, self.mgr_cb):
            cf_pick.type_ahead(cb)
        self.info = ttk.Label(pick, text="", style="Hint.TLabel", wraplength=1150, justify="left")
        self.info.grid(row=2, column=0, columnspan=6, sticky="w", pady=(10, 0))

        # ---- actions
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(10, 8))
        self.go_btn = ttk.Button(bar, text="Find best challenges", command=self.start_scan, style="Accent.TButton")
        self.go_btn.pack(side="left")
        self.cancel_btn = ttk.Button(bar, text="Cancel", command=self.cancel.set, state="disabled")
        self.cancel_btn.pack(side="left", padx=(6, 18))
        self.fight_btn = ttk.Button(bar, text="View a sample fight vs selected", command=self.view_fight)
        self.fight_btn.pack(side="left")
        ttk.Button(bar, text="Send to Loadout Lab", command=self.send_to_lab).pack(side="left", padx=6)
        self.export_btn = ttk.Button(bar, text="Export all to CSV", command=self.export_csv, state="disabled")
        self.export_btn.pack(side="left")
        self.prog = ttk.Progressbar(bar, length=220, mode="determinate")
        self.prog.pack(side="right")
        self.status = ttk.Label(bar, text="")
        self.status.pack(side="right", padx=10)

        # ---- results: ranked targets, or one opponent at a time
        sub = ttk.Notebook(self, style="Sub.TNotebook")
        self.sub = sub
        sub.pack(fill="both", expand=True)
        ranked = ttk.Frame(sub, padding=(0, 8, 0, 0))
        sub.add(ranked, text="Ranked targets")
        wrap = ttk.Frame(ranked)
        wrap.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(wrap, columns=[c[0] for c in COLS], show="headings", selectmode="browse", height=12)
        for k, h, w, a in COLS:
            self.tree.heading(k, text=h, anchor=a)
            self.tree.column(k, width=w, anchor=a, stretch=(k == "notes"))
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(ranked, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=sb.set, xscrollcommand=hsb.set)
        hsb.pack(side="bottom", fill="x")
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        theme.tag_rows(self.tree)

        one = ttk.Frame(sub, padding=(0, 12, 0, 0))
        sub.add(one, text="Single opponent")
        ttk.Label(one, text="Opponent").grid(row=0, column=0, sticky="w")
        self.one_var = tk.StringVar()
        self.one_cb = ttk.Combobox(one, textvariable=self.one_var, state="readonly", width=80)
        self.one_cb.grid(row=0, column=1, padx=8, sticky="w")
        cf_pick.type_ahead(self.one_cb)
        self.one_btn = ttk.Button(one, text="Simulate", command=self.run_single, style="Accent.TButton")
        self.one_btn.grid(row=0, column=2, padx=(8, 0))
        self.any_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(one, text="Any warrior in this arena (ignore challenge range)", variable=self.any_var,
                        command=self._fill_single).grid(row=1, column=1, sticky="w", padx=8, pady=(8, 0))
        self.one_res = ttk.Label(one, text="", style="Big.TLabel", wraplength=1100, justify="left")
        self.one_res.grid(row=2, column=0, columnspan=3, sticky="w", pady=(16, 0))

    # ------------------------------------------------------------------ data
    def _in_scope(self, entry):
        m = self.mgr_var.get()
        return m == ALL_MGRS or (entry["team"]["manager_name"] or "") == m

    def scoped_pool(self):
        return [e for e in self.pool if self._in_scope(e)]

    def _manager_changed(self):
        self._refresh_scope()
        self.tree.delete(*self.tree.get_children())
        self.rows.clear()
        self.export_btn.config(state="disabled")
        self.status.config(text="")
        self.prog["value"] = 0
        self._fill_single()

    def _refresh_scope(self):
        w = self.warrior
        m = self.mgr_var.get()
        n = len(self.scoped_pool())
        self.info.config(text=f'{w.get("name")}: {self.my_tier.title()} tier, REC {w.get("recognition", 0)}, '
                              f'{w.get("wins", 0)}-{w.get("losses", 0)}-{w.get("kills", 0)}, {w.get("total_fights", 0)} fights, '
                              f'PRE {w.get("presence", 0)}.   Challenge pool: {n} warrior(s) '
                              + ("(own tier or one above; other managers only)." if m == ALL_MGRS
                                 else f'(own tier or one above, {m} only; {len(self.pool)} in range overall).'))

    def reload(self):
        saves = self.app.saves_var.get().strip()
        self.data = core.load_arena(saves, self.arena)
        mine = [t for t in self.data["teams"] if t["warriors"]]
        mine.sort(key=lambda t: (t["manager_name"].lower(), t["team_name"].lower()))
        self.teams = mine
        self.mgr_labels, self.mgr_groups = cf_pick.manager_index(mine)
        self.cmgr_cb["values"] = self.mgr_labels
        self.tree.delete(*self.tree.get_children())
        self.rows.clear()
        self.one_res.config(text="")
        champ = self.data["champion"]
        self.info.config(text=f'{core.ARENA_LABEL[self.arena]}: {len(self.data["teams"])} teams, '
                              f'{sum(len(t["warriors"]) for t in self.data["teams"])} living warriors'
                              f'{", champion " + champ if champ else ""}, turn {self.data["turn"]}.')
        if mine:
            prev = self.cmgr_var.get()
            self.cmgr_cb.current(self.mgr_labels.index(prev) if prev in self.mgr_labels else 0)
            self._cmgr_changed()
        else:
            self.cmgr_cb.set("")
            self.team_cb.set("")
            self.team_cb["values"] = []
            self.war_cb.set("")
            self.war_cb["values"] = []
            self.team = self.warrior = None
            self.info.config(text=self.info.cget("text") + "  No teams with living warriors in this arena.")

    def _cmgr_changed(self):
        i = self.cmgr_cb.current()
        if i < 0:
            return
        self.mteams = self.mgr_groups[i]
        names = [t["team_name"] for t in self.mteams]
        prev = self.team_var.get()
        self.team_cb["values"] = names
        self.team_cb.current(names.index(prev) if prev in names else 0)
        self._team_changed()

    def _team_changed(self):
        i = self.team_cb.current()
        if i < 0:
            return
        self.team = self.mteams[i]
        names = [w.get("name", "?") for w in self.team["warriors"]]
        prev = self.war_var.get()
        self.war_cb["values"] = names
        self.war_cb.current(names.index(prev) if prev in names else 0)
        self._warrior_changed()

    def pick(self, team_id, warrior_name):
        """Select a specific team and warrior (used when another screen hands one over)."""
        for mi, grp in enumerate(self.mgr_groups):
            for ti, t in enumerate(grp):
                if t["team_id"] == team_id:
                    self.cmgr_cb.current(mi)
                    self._cmgr_changed()
                    self.team_cb.current(ti)
                    self._team_changed()
                    names = list(self.war_cb["values"])
                    if warrior_name in names:
                        self.war_cb.current(names.index(warrior_name))
                        self._warrior_changed()
                    return

    def _warrior_changed(self):
        i = self.war_cb.current()
        if i < 0 or not self.team:
            return
        self.warrior = self.team["warriors"][i]
        W = self.app.W
        if not W:
            return
        self.pool, self.my_tier = core.build_pool(W, self.data, self.arena, self.team, self.warrior,
                                                  include_champion=self.champ_var.get())
        mgrs = sorted({e["team"]["manager_name"] for e in self.pool if e["team"]["manager_name"]}, key=str.lower)
        keep = self.mgr_var.get()
        self.mgr_cb["values"] = [ALL_MGRS] + mgrs
        if keep not in mgrs:
            self.mgr_var.set(ALL_MGRS)
        self._refresh_scope()
        self.tree.delete(*self.tree.get_children())
        self.rows.clear()
        self.export_btn.config(state="disabled")
        self.status.config(text="")
        self.prog["value"] = 0
        self._fill_single()

    def _fill_single(self):
        self.single_entries = []
        W = self.app.W
        if not (W and self.team and self.warrior):
            return
        if self.any_var.get():
            my_mgr = (self.team["manager_name"] or "").lower()
            ents = []
            for t in self.data["teams"]:
                if (t["manager_name"] or "").lower() == my_mgr:
                    continue
                if self.mgr_var.get() != ALL_MGRS and t["manager_name"] != self.mgr_var.get():
                    continue
                for w in t["warriors"]:
                    tr = core._tier(W, w)
                    pct = max(5, min(95, 75 + (self.warrior.get("presence", 0) or 0) - (w.get("presence", 0) or 0)))
                    ents.append({"warrior": w, "team": t, "tier": tr, "is_champion": False, "accept_pct": pct,
                                 "avoids": []})
        else:
            ents = self.scoped_pool()
        ents.sort(key=lambda e: ((e["warrior"].get("name") or "").lower()))
        self.single_entries = ents
        self.one_cb["values"] = [f'{e["warrior"].get("name")}  -  {e["warrior"].get("race", "?")}, '
                                 f'{e["warrior"].get("wins", 0)}-{e["warrior"].get("losses", 0)}-{e["warrior"].get("kills", 0)}'
                                 f'  -  {e["team"]["team_name"]} ({e["team"]["manager_name"]}), '
                                 f'{e["tier"].title()}, {e["warrior"].get("total_fights", 0)} fights'
                                 for e in ents]
        self.one_cb.set("")

    # ------------------------------------------------------------------ simulation plumbing
    def _tasks(self, entries):
        n = self.app.sims()
        out = []
        for idx, e in enumerate(entries):
            out.append({"key": idx, "me": self.warrior, "opp": e["warrior"], "n": n, "arena": self.arena,
                        "salt": self.app.salt()})
        return out

    def _guard(self):
        if not self.app.W:
            messagebox.showerror("Engine", "The game engine is not loaded. Set a valid engine folder at the top.")
            return False
        if not self.warrior:
            messagebox.showinfo("Pick a warrior", "Select a team and a warrior first.")
            return False
        if self.run_thread and self.run_thread.is_alive():
            return False
        return True

    def _set_running(self, on):
        st = "disabled" if on else "normal"
        self.go_btn.config(state=st)
        self.one_btn.config(state=st)
        self.cancel_btn.config(state="normal" if on else "disabled")

    def start_scan(self):
        if not self._guard():
            return
        entries = self.scoped_pool()
        if not entries:
            messagebox.showinfo("No targets", "This warrior has nobody in range to challenge right now"
                                + ("." if self.mgr_var.get() == ALL_MGRS else f" from {self.mgr_var.get()}."))
            return
        self.entries = entries
        self.rows.clear()
        self.tree.delete(*self.tree.get_children())
        self.cancel.clear()
        self.prog.config(maximum=len(entries), value=0)
        self.status.config(text=f"0 / {len(entries)} opponents")
        self._set_running(True)
        tasks = self._tasks(entries)
        self.run_thread = threading.Thread(target=self._scan_worker, daemon=True, args=(
            tasks, self.app.workers(), self.app.engine_var.get().strip()))
        self.run_thread.start()
        self.after(100, self._poll)

    def _scan_worker(self, tasks, workers, engine_dir):
        try:
            with ProcessPoolExecutor(max_workers=workers, initializer=core._init_worker,
                                     initargs=(engine_dir,)) as ex:
                futs = [ex.submit(core.simulate, t) for t in tasks]
                for f in as_completed(futs):
                    if self.cancel.is_set():
                        for g in futs:
                            g.cancel()
                        self.q.put(("cancelled", None))
                        return
                    try:
                        self.q.put(("row", f.result()))
                    except Exception as e:
                        self.q.put(("error", str(e)))
            self.q.put(("done", None))
        except Exception as e:
            self.q.put(("error", f"{type(e).__name__}: {e}"))

    def _poll(self):
        finished = False
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "row":
                    self.rows[val["key"]] = val
                    self.prog["value"] = len(self.rows)
                    self.status.config(text=f"{len(self.rows)} / {len(self.entries)} opponents")
                elif kind in ("done", "cancelled"):
                    finished = True
                    if kind == "cancelled":
                        self.status.config(text=f"Cancelled at {len(self.rows)} / {len(self.entries)}")
                elif kind == "error":
                    finished = True
                    messagebox.showerror("Simulation failed", val)
        except queue.Empty:
            pass
        self._render()
        if finished or not (self.run_thread and self.run_thread.is_alive()):
            self._set_running(False)
            if self.rows:
                self.export_btn.config(state="normal")
            if finished and not self.cancel.is_set():
                self.status.config(text=f"Done: {len(self.rows)} opponents")
            return
        self.after(150, self._poll)

    def _ranked(self):
        out = []
        for key, r in self.rows.items():
            e = self.entries[key]
            d = core.describe(self.app.W, e)
            n = max(1, r["n"])
            d.update({"wins": r["wins"], "n": r["n"], "pct": 100.0 * r["wins"] / n, "kills": r["kills"],
                      "deaths": r["deaths"], "avg_min": r["avg_min"], "error": r["error"], "key": key})
            out.append(d)
        out.sort(key=lambda d: (-d["pct"], -d["kills"], d["deaths"], -d["accept_pct"], d["name"]))
        return out

    def _render(self):
        ranked = self._ranked()
        self.ranked = ranked
        top = ranked[: self.app.top_n()]
        self.tree.delete(*self.tree.get_children())
        for i, d in enumerate(top, 1):
            notes = []
            if d["champion"]:
                notes.append("CHAMPION")
            if d["avoids"]:
                notes.append("avoids you (" + d["avoids"] + ")")
            if d["error"]:
                notes.append("sim error: " + d["error"])
            tags = []
            if d["champion"]:
                tags.append("champ")
            tags.append("good" if d["pct"] >= 70 else ("bad" if d["pct"] < 40 else ""))
            self.tree.insert("", "end", iid=str(d["key"]), tags=tags, values=(
                i, d["name"], d["race"], d["record"], d["team"], d["manager"], d["tier"], d["rec"], d["fights"],
                f'{d["wins"]}/{d["n"]}', f'{d["pct"]:.0f}%', d["kills"], d["deaths"], f'{d["avg_min"]:.1f}',
                f'{d["accept_pct"]}%', "; ".join(notes)))

    def export_csv(self):
        if not getattr(self, "ranked", None):
            return
        fn = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                                          initialfile=f'challenges_{self.warrior.get("name")}_{self.arena}.csv')
        if not fn:
            return
        with open(fn, "w", newline="", encoding="utf-8") as f:
            wr = csv.writer(f)
            wr.writerow(["Rank", "Opponent", "Team", "Manager", "Race", "Tier", "Rec", "Fights", "Record", "Wins",
                         "Sims", "Win%", "Kills", "MyDeaths", "AvgMin", "Accept%", "Notes"])
            for i, d in enumerate(self.ranked, 1):
                wr.writerow([i, d["name"], d["team"], d["manager"], d["race"], d["tier"], d["rec"], d["fights"],
                             d["record"], d["wins"], d["n"], f'{d["pct"]:.1f}', d["kills"], d["deaths"],
                             f'{d["avg_min"]:.2f}', d["accept_pct"],
                             ("CHAMPION " if d["champion"] else "") + (d["avoids"] and "avoids:" + d["avoids"] or "")])

    # ------------------------------------------------------------------ single opponent + sample fight
    def run_single(self):
        if not self._guard():
            return
        i = self.one_cb.current()
        if i < 0:
            messagebox.showinfo("Pick an opponent", "Choose an opponent from the list.")
            return
        e = self.single_entries[i]
        self.entries = [e]
        self.cancel.clear()
        self.one_res.config(text="Simulating...")
        self._set_running(True)
        task = self._tasks([e])[0]
        engine_dir = self.app.engine_var.get().strip()

        def work():
            try:
                with ProcessPoolExecutor(max_workers=1, initializer=core._init_worker,
                                         initargs=(engine_dir,)) as ex:
                    self.q_single = ex.submit(core.simulate, task).result()
            except Exception as ex_:
                self.q_single = {"error": f"{type(ex_).__name__}: {ex_}", "n": 0}
        self.q_single = None
        self.run_thread = threading.Thread(target=work, daemon=True)
        self.run_thread.start()
        self.after(100, lambda: self._poll_single(e))

    def _poll_single(self, e):
        if self.run_thread.is_alive():
            self.after(100, lambda: self._poll_single(e))
            return
        self._set_running(False)
        r = self.q_single or {}
        if not r.get("n"):
            self.one_res.config(text="Simulation failed: " + r.get("error", "unknown error"))
            return
        n = r["n"]
        d = core.describe(self.app.W, e)
        self.one_res.config(text=f'{self.warrior.get("name")} vs {d["name"]} ({d["race"]}, {d["record"]}): {r["wins"]}/{n} wins '
                                 f'({100.0 * r["wins"] / n:.0f}%), kills {r["kills"]}, '
                                 f'{self.warrior.get("name")} dies {r["deaths"]}x, avg {r["avg_min"]:.1f} min.  '
                                 f'Challenge accepted ~{d["accept_pct"]}% of the time.'
                                 + (f'  (sim error: {r["error"]})' if r["error"] else ""))

    def show_single(self, team_id, name):
        """Open one opponent in the 'Single opponent' sub-tab (used by the Team Planner)."""
        def find():
            for i, e in enumerate(self.single_entries):
                if e["team"]["team_id"] == team_id and (e["warrior"].get("name") or "") == name:
                    return i
            return -1
        if self.mgr_var.get() != ALL_MGRS:
            self.mgr_var.set(ALL_MGRS)
            self._manager_changed()
        i = find()
        if i < 0 and not self.champ_var.get():
            self.champ_var.set(True)
            self._warrior_changed()
            i = find()
        if i < 0:
            self.any_var.set(True)
            self._fill_single()
            i = find()
        if i >= 0:
            self.one_cb.current(i)
        self.sub.select(self.sub.tabs()[1])

    def send_to_lab(self):
        if not self.warrior or not self.team:
            messagebox.showinfo("Pick a warrior", "Select a team and a warrior first.")
            return
        lab = self.app.lab
        lab.select(self.arena, self.team["team_id"], self.warrior.get("name"))
        self.app.nb.select(lab)

    def view_fight(self):
        if not self.app.W or not self.warrior:
            return
        entry = None
        sel = self.tree.selection()
        if sel and getattr(self, "entries", None) and int(sel[0]) < len(self.entries) and len(self.entries) > 1:
            entry = self.entries[int(sel[0])]
        elif self.one_cb.current() >= 0:
            entry = self.single_entries[self.one_cb.current()]
        if not entry:
            messagebox.showinfo("Pick an opponent", "Select a row in the results, or an opponent in 'Single opponent'.")
            return
        FightWindow(self, entry)


class FightWindow(tk.Toplevel):
    def __init__(self, tab, entry):
        super().__init__(tab)
        self.tab, self.entry = tab, entry
        self.title(f'{tab.warrior.get("name")} vs {entry["warrior"].get("name")} - sample challenge fight')
        self.geometry("820x700")
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=6, pady=4)
        ttk.Button(bar, text="Roll another", command=self.roll).pack(side="left")
        cf_help.auto_tips(self)
        self.lbl = ttk.Label(bar, text="")
        self.lbl.pack(side="left", padx=10)
        self.txt = tk.Text(self, wrap="word", padx=12, pady=8, spacing1=2)
        sb = ttk.Scrollbar(self, command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.txt.pack(fill="both", expand=True)
        self.roll()

    def roll(self):
        try:
            won, text = core.sample_fight(self.tab.app.engine_var.get().strip(), self.tab.warrior,
                                          self.entry["warrior"], self.tab.arena)
        except Exception as e:
            won, text = None, f"Fight failed: {type(e).__name__}: {e}"
        self.lbl.config(text="" if won is None else ("Win" if won else "Loss"),
                        foreground=theme.BRASS if won else theme.BLOOD_TXT, font="CFSerif")
        self.txt.delete("1.0", "end")
        self.txt.insert("1.0", text)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Bloodspire Warrior Optimizer")
        # open at a size that fits the screen's usable area (smaller laptops and scaled displays are shorter than 860)
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            gw, gh = min(1320, sw - 24), min(860, sh - 110)
            self.geometry(f"{max(900, gw)}x{max(560, gh)}+{max(0, (sw - gw) // 2)}+8")
        except Exception:
            self.geometry("1320x860")
        theme.apply(self)
        theme.set_window_icon(self)
        self.W = self.C = None
        s = load_settings()
        self._s = s                 # kept so settings this window does not own (planner choices) survive a save
        eng = s.get("engine_dir") or core.find_engine_dir(APP_DIR)
        self.saves_var = tk.StringVar(value=s.get("saves_dir", ""))
        self.engine_var = tk.StringVar(value=eng)
        self.sims_var = tk.StringVar(value=str(s.get("sims", core.DEFAULT_SIMS)))
        self.top_var = tk.StringVar(value=str(s.get("top", 10)))
        self.work_var = tk.StringVar(value=str(s.get("workers", max(1, (os.cpu_count() or 2) - 1))))
        self.rand_var = tk.BooleanVar(value=False)
        self.templates_var = tk.StringVar(value=s.get("templates_dir", ""))
        self.server_url_var = tk.StringVar(value=s.get("server_url", ""))
        self.server_pw_var = tk.StringVar(value="")       # host password: kept in memory only, never saved
        self.fetch_q = queue.Queue()
        self.fetch_thread = None
        self.fetch_cancel = threading.Event()

        theme.Masthead(self).pack(fill="x", pady=(0, 6))
        self.msg = ttk.Label(self, text="", style="Warn.TLabel", padding=(12, 2), wraplength=1200)  # shown only on errors

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(6, 12))
        self.tabs = {}
        for a in core.ARENAS:
            t = ArenaTab(self, a)
            self.tabs[a] = t
            self.nb.add(t, text=core.ARENA_LABEL[a])
        self.planner = cf_plan.PlanTab(self)
        self.nb.add(self.planner, text="Team Planner")
        self.lab = cf_lab.LabTab(self)
        self.nb.add(self.lab, text="Loadout Lab")
        self.settings_tab = self._build_settings()
        self.nb.add(self.settings_tab, text="Settings")
        self.FightWindow = FightWindow
        self._salt = 0
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        cf_help.auto_tips(self)             # hover help on every button and field not already covered
        self.after(200, self.reload)

    def _build_settings(self):
        outer = cf_help.ScrollFrame(self.nb, padding=16)
        page = outer.body
        fold = ttk.LabelFrame(page, text="Folders", padding=12)
        fold.pack(fill="x")
        ttk.Label(fold, text="Saves folder").grid(row=0, column=0, sticky="w")
        ttk.Entry(fold, textvariable=self.saves_var, width=80).grid(row=0, column=1, padx=8, sticky="w")
        ttk.Button(fold, text="Browse...", command=self.pick_saves).grid(row=0, column=2)
        ttk.Label(fold, text="The server's saves folder: the one holding teams, elite, veteran and league.",
                  style="Hint.TLabel").grid(row=1, column=1, sticky="w", padx=8, pady=(2, 10))
        ttk.Label(fold, text="Game folder (engine)").grid(row=2, column=0, sticky="w")
        ttk.Entry(fold, textvariable=self.engine_var, width=80).grid(row=2, column=1, padx=8, sticky="w")
        ttk.Button(fold, text="Browse...", command=self.pick_engine).grid(row=2, column=2)
        ttk.Label(fold, text="The folder containing combat.py and warrior.py. Restart the app after changing it.",
                  style="Hint.TLabel").grid(row=3, column=1, sticky="w", padx=8, pady=(2, 10))
        ttk.Button(fold, text="Reload saves", command=self.reload, style="Accent.TButton").grid(
            row=4, column=1, sticky="w", padx=8)
        sv = ttk.LabelFrame(page, text="Server (use this away from home)", padding=12)
        sv.pack(fill="x", pady=(14, 0))
        ttk.Label(sv, text="Server web address").grid(row=0, column=0, sticky="w")
        cf_help.tip(ttk.Entry(sv, textvariable=self.server_url_var, width=60), cf_help.TIPS["srv_url"]).grid(
            row=0, column=1, padx=8, sticky="w")
        ttk.Label(sv, text="Host password").grid(row=1, column=0, sticky="w", pady=(6, 0))
        cf_help.tip(ttk.Entry(sv, textvariable=self.server_pw_var, width=30, show="•"), cf_help.TIPS["srv_pw"]).grid(
            row=1, column=1, padx=8, sticky="w", pady=(6, 0))
        brow = ttk.Frame(sv)
        brow.grid(row=2, column=1, sticky="w", padx=8, pady=(10, 0))
        self.fetch_btn = ttk.Button(brow, text="Fetch latest from server", command=self.fetch_server,
                                    style="Accent.TButton")
        self.fetch_btn.pack(side="left")
        cf_help.tip(self.fetch_btn, cf_help.TIPS["srv_fetch"])
        self.fetch_cancel_btn = ttk.Button(brow, text="Cancel", command=self.fetch_cancel.set, state="disabled")
        self.fetch_cancel_btn.pack(side="left", padx=8)
        cf_help.tip(self.fetch_cancel_btn, cf_help.TIPS["srv_cancel"])
        self.fetch_status = ttk.Label(sv, text="", style="Hint.TLabel", wraplength=900, justify="left")
        self.fetch_status.grid(row=3, column=1, sticky="w", padx=8, pady=(6, 0))
        ttk.Label(sv, text="Downloads the newest turn's teams and champions from your server's admin panel into the "
                           "server_data folder next to this app, then loads it. The password is used for this download "
                           "only and is never saved. Use your https:// address.", style="Hint.TLabel",
                  wraplength=900, justify="left").grid(row=4, column=1, sticky="w", padx=8, pady=(6, 0))
        self._show_last_fetch()
        tp = ttk.LabelFrame(page, text="Strategy templates", padding=12)
        tp.pack(fill="x", pady=(14, 0))
        ttk.Label(tp, text="Templates folder").grid(row=0, column=0, sticky="w")
        ttk.Entry(tp, textvariable=self.templates_var, width=80).grid(row=0, column=1, padx=8, sticky="w")
        ttk.Button(tp, text="Browse...", command=self.pick_templates).grid(row=0, column=2)
        ttk.Label(tp, text="Where Export as client template starts. Use the strategy_templates folder inside your "
                           "manager's client folder so the client sees the file.", style="Hint.TLabel",
                  wraplength=900, justify="left").grid(row=1, column=1, sticky="w", padx=8, pady=(2, 0))
        sim = ttk.LabelFrame(page, text="Simulation", padding=12)
        sim.pack(fill="x", pady=(14, 0))
        for i, (lab, var, hi, note) in enumerate((
                ("Sims per matchup", self.sims_var, 2000, "Fights per opponent. More is steadier but slower."),
                ("Show top", self.top_var, 500, "How many ranked opponents the arena tabs list."),
                ("CPU workers", self.work_var, 64, "Processes used for simulation."))):
            ttk.Label(sim, text=lab).grid(row=i, column=0, sticky="w", pady=4)
            ttk.Spinbox(sim, from_=1, to=hi, textvariable=var, width=6).grid(row=i, column=1, padx=8, sticky="w")
            ttk.Label(sim, text=note, style="Hint.TLabel").grid(row=i, column=2, sticky="w", padx=8)
        ttk.Checkbutton(sim, text="New random seeds each run (leave off for repeatable results)",
                        variable=self.rand_var).grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))
        return outer

    def _fail(self, text):
        self.msg.config(text=text)
        self.msg.pack(fill="x", before=self.nb)
        self.nb.select(self.settings_tab)

    # --- settings accessors
    def _int(self, var, default, lo, hi):
        try:
            return max(lo, min(hi, int(var.get())))
        except Exception:
            return default

    def sims(self):
        return self._int(self.sims_var, core.DEFAULT_SIMS, 1, 2000)

    def top_n(self):
        return self._int(self.top_var, 10, 1, 500)

    def workers(self):
        return self._int(self.work_var, 1, 1, 64)

    def salt(self):
        if self.rand_var.get():
            import random
            return random.randrange(1, 10 ** 6)
        return 0

    # --- actions
    def pick_saves(self):
        d = filedialog.askdirectory(title="Select the server saves folder", initialdir=self.saves_var.get() or None)
        if d:
            self.saves_var.set(os.path.normpath(d))
            self.reload()

    def pick_templates(self):
        d = filedialog.askdirectory(title="Select the client's strategy_templates folder",
                                    initialdir=self.templates_var.get() or None)
        if d:
            self.templates_var.set(os.path.normpath(d))
            self.save_now()

    def save_now(self):
        d = dict(getattr(self, "_s", {}) or {})
        d.update({"saves_dir": self.saves_var.get().strip(), "engine_dir": self.engine_var.get().strip(),
                  "sims": self.sims(), "top": self.top_n(), "workers": self.workers(),
                  "templates_dir": self.templates_var.get().strip(),
                  "server_url": self.server_url_var.get().strip()})
        self._s = d
        save_settings(d)

    # --- fetch from the server
    def _show_last_fetch(self):
        info = cf_fetch.last_fetch()
        if info:
            self.fetch_status.config(text=f'Last fetched: turn {info.get("turn")} on {info.get("fetched")} '
                                          f'({info.get("files")} files).')

    def fetch_server(self):
        if self.fetch_thread and self.fetch_thread.is_alive():
            return
        url, pw = self.server_url_var.get().strip(), self.server_pw_var.get()
        try:
            full = cf_fetch.normalize_url(url)
        except cf_fetch.FetchError as e:
            messagebox.showinfo("Fetch from server", str(e))
            return
        if not pw:
            messagebox.showinfo("Fetch from server", "Enter the host password.")
            return
        if cf_fetch.is_insecure(full) and not messagebox.askokcancel(
                "Fetch from server", "This address starts with http://, so the host password would travel unencrypted. "
                                     "Use your https:// address if you have one. Send it anyway?"):
            return
        self.server_url_var.set(full)
        self.fetch_cancel.clear()
        self.fetch_btn.config(state="disabled")
        self.fetch_cancel_btn.config(state="normal")
        self.fetch_status.config(text="Starting...")
        q = self.fetch_q

        def work():
            try:
                r = cf_fetch.fetch_bundle(full, pw, progress=lambda t: q.put(("say", t)),
                                          cancel=self.fetch_cancel.is_set)
                q.put(("done", r))
            except cf_fetch.FetchError as e:
                q.put(("err", str(e)))
            except Exception as e:
                q.put(("err", f"Unexpected problem: {type(e).__name__}: {e}"))

        self.fetch_thread = threading.Thread(target=work, daemon=True)
        self.fetch_thread.start()
        self.after(150, self._poll_fetch)

    def _poll_fetch(self):
        finished = False
        try:
            while True:
                kind, val = self.fetch_q.get_nowait()
                if kind == "say":
                    self.fetch_status.config(text=val)
                elif kind == "err":
                    finished = True
                    self.fetch_status.config(text="Not updated. " + val + " Your existing data is unchanged.")
                elif kind == "done":
                    finished = True
                    self.fetch_status.config(text=f'Fetched turn {val["turn"]} ({val["files"]} files) at {val["fetched"]}.')
                    self.saves_var.set(os.path.normpath(val["dir"]))
                    self.reload()
        except queue.Empty:
            pass
        if finished or not (self.fetch_thread and self.fetch_thread.is_alive()):
            self.fetch_btn.config(state="normal")
            self.fetch_cancel_btn.config(state="disabled")
            return
        self.after(150, self._poll_fetch)

    def pick_engine(self):
        d = filedialog.askdirectory(title="Select the game folder (contains combat.py, warrior.py)",
                                    initialdir=self.engine_var.get() or None)
        if d:
            self.engine_var.set(os.path.normpath(d))
            self.reload()

    def reload(self):
        eng = self.engine_var.get().strip()
        if not self.W or getattr(self, "_loaded_engine", None) != eng:
            if not core.find_engine_dir(eng) == os.path.abspath(eng):
                self._fail("Game folder must contain combat.py and warrior.py (the folder with the game code).")
                self.W = self.C = None
                return
            if self.W and getattr(self, "_loaded_engine", None) != eng:
                self._fail("Restart the app to switch to a different engine folder.")
                return
            try:
                self.W, self.C = core.load_engine(eng)
                self._loaded_engine = eng
            except Exception as e:
                self._fail(f"Could not load the engine: {type(e).__name__}: {e}")
                return
        saves = self.saves_var.get().strip()
        err = core.validate_saves_dir(saves)
        if err:
            self._fail("Saves folder: " + err)
            return
        self.msg.pack_forget()
        self.save_now()
        for t in self.tabs.values():
            t.reload()
        self.planner.reload()
        self.lab.reload()

    def on_close(self):
        self.save_now()
        for t in self.tabs.values():
            t.cancel.set()
        self.destroy()
        os._exit(0)


if __name__ == "__main__":
    mp.freeze_support()
    App().mainloop()
