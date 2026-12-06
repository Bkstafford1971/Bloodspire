"""Bloodspire Scout Desk.

Make an in-character scouting report on any warrior in your saves, whenever you like, without running a turn.
It uses the game's own report writer, so the wording matches a real turn report. Reports are not stored in the game and
never appear in the game client. The tool never edits your saves or the game files.

Every report can be kept in a scout library (a folder outside the saves, OpponentIntel/scout_library by default);
"Build dossiers" turns the library into one HTML dossier per manager (see scout_dossiers.py).

Run:  python scout_desk.py        (or double-click RUN_ScoutDesk.bat)
Settings (saves folder, game folder, your manager) come from the Manager Hub when launched there (BS_* variables),
otherwise from settings.json next to this file (shared with the Rival Dossier and Strategy Advisor).
"""
import os
import re
import sys
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import oi_profiles as P  # noqa: E402
import sd_scout as S  # noqa: E402
import sd_library as L  # noqa: E402
import scout_dossiers as D  # noqa: E402
import cf_core as core  # noqa: E402
import cf_theme as theme  # noqa: E402
from rival_dossier import load_settings, save_settings, make_tree, fill  # noqa: E402

ALL = "All"
ARENAS = {"Regular arena": "normal", "Elite Spire": "elite", "Soul Spire": "veteran"}
NO_FIGHT = "(no fight: appearance and equipment only)"


class App(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=8)
        self.pack(fill="both", expand=True)
        self.s = load_settings()
        self.world = None
        self.scout = None
        self.rows = []              # every warrior row
        self.shown = []             # rows after filters
        self.row = None
        self.history = []           # reports made this session: (title, text)
        self._build()
        self.after(100, self.reload)

    # ------------------------------------------------------------------ layout
    def _build(self):
        top = ttk.Frame(self)
        top.pack(fill="x")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="Saves folder").grid(row=0, column=0, sticky="w")
        self.saves_var = tk.StringVar(value=self.s.get("saves_dir", ""))
        ttk.Entry(top, textvariable=self.saves_var).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Label(top, text="Game folder").grid(row=1, column=0, sticky="w")
        self.engine_var = tk.StringVar(value=self.s.get("engine_dir", ""))
        ttk.Entry(top, textvariable=self.engine_var).grid(row=1, column=1, sticky="ew", padx=6, pady=2)
        ttk.Button(top, text="Reload", command=self.reload).grid(row=0, column=2, rowspan=2, padx=(8, 0))
        ttk.Label(top, text="Scout library").grid(row=2, column=0, sticky="w")
        self.lib_var = tk.StringVar(value=L.library_dir(self.s))
        ttk.Entry(top, textvariable=self.lib_var).grid(row=2, column=1, sticky="ew", padx=6)
        ttk.Button(top, text="Browse...", command=self.pick_library).grid(row=2, column=2, padx=(8, 0))
        self.status = ttk.Label(top, text="", foreground=theme.DUST)
        self.status.grid(row=3, column=0, columnspan=3, sticky="w")

        f = ttk.Frame(self)
        f.pack(fill="x", pady=(6, 0))
        self.arena_var = tk.StringVar(value=ALL)
        self.race_var = tk.StringVar(value=ALL)
        self.mgr_var = tk.StringVar(value=ALL)
        self.name_var = tk.StringVar()
        self.past_var = tk.BooleanVar(value=False)
        ttk.Label(f, text="Arena").pack(side="left")
        self.arena_cb = ttk.Combobox(f, textvariable=self.arena_var, values=[ALL] + list(ARENAS), state="readonly", width=14)
        self.arena_cb.pack(side="left", padx=(4, 10))
        ttk.Label(f, text="Race").pack(side="left")
        self.race_cb = ttk.Combobox(f, textvariable=self.race_var, values=[ALL], state="readonly", width=12)
        self.race_cb.pack(side="left", padx=(4, 10))
        ttk.Label(f, text="Manager").pack(side="left")
        self.mgr_cb = ttk.Combobox(f, textvariable=self.mgr_var, values=[ALL], state="readonly", width=20)
        self.mgr_cb.pack(side="left", padx=(4, 10))
        ttk.Label(f, text="Name contains").pack(side="left")
        ent = ttk.Entry(f, textvariable=self.name_var, width=18)
        ent.pack(side="left", padx=(4, 10))
        ttk.Checkbutton(f, text="Include dead, retired and archived", variable=self.past_var, command=self.reload_rows).pack(side="left")
        for cb in (self.arena_cb, self.race_cb, self.mgr_cb):
            cb.bind("<<ComboboxSelected>>", lambda _e: self.refilter())
        self.name_var.trace_add("write", lambda *_: self.refilter())

        cols = [("name", "Warrior", 200, "w"), ("race", "Race", 80, "w"), ("team", "Team", 190, "w"), ("mgr", "Manager", 140, "w"),
                ("arena", "Arena", 100, "w"), ("rec", "W-L-K", 90, "e"), ("fights", "Fights", 60, "e"), ("st", "Status", 70, "w")]
        fr, self.tree = make_tree(self, cols, height=9)
        fr.pack(fill="x", pady=6)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.picked())
        self.count = ttk.Label(self, text="", foreground=theme.DUST)
        self.count.pack(anchor="w")

        opt = ttk.Frame(self)
        opt.pack(fill="x", pady=(6, 0))
        ttk.Label(opt, text="Fight to scout").pack(side="left")
        self.fight_var = tk.StringVar(value=NO_FIGHT)
        self.fight_cb = ttk.Combobox(opt, textvariable=self.fight_var, values=[NO_FIGHT], state="readonly", width=58)
        self.fight_cb.pack(side="left", padx=(4, 10))
        ttk.Label(opt, text="Scout").pack(side="left")
        self.persona_var = tk.StringVar(value="veteran")
        ttk.Combobox(opt, textvariable=self.persona_var, values=list(S.PERSONAS), state="readonly", width=9).pack(side="left", padx=4)
        self.scout_name_var = tk.StringVar(value=self.s.get("scout_name", ""))
        ttk.Entry(opt, textvariable=self.scout_name_var, width=20).pack(side="left", padx=4)

        opt2 = ttk.Frame(self)
        opt2.pack(fill="x", pady=(4, 0))
        self.mistakes_var = tk.BooleanVar(value=bool(self.s.get("scout_mistakes", True)))
        ttk.Checkbutton(opt2, text="Include the scout's mistakes (like a real turn report)", variable=self.mistakes_var).pack(side="left")
        self.default_var = tk.BooleanVar(value=bool(self.s.get("scout_default_row", False)))
        ttk.Checkbutton(opt2, text="Describe the default (Always) row, not slot 1", variable=self.default_var).pack(side="left", padx=12)
        self.log_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt2, text="Add the full fight log when it is in the saves", variable=self.log_var).pack(side="left", padx=12)

        opt3 = ttk.Frame(self)
        opt3.pack(fill="x", pady=(4, 0))
        self.autosave_var = tk.BooleanVar(value=bool(self.s.get("scout_autosave", True)))
        ttk.Checkbutton(opt3, text="Save every report to the scout library", variable=self.autosave_var).pack(side="left")
        self.gen_btn = ttk.Button(opt3, text="Make report", command=self.make)
        self.gen_btn.pack(side="left", padx=(12, 4))
        self.team_btn = ttk.Button(opt3, text="Scout whole team", command=self.make_team)
        self.team_btn.pack(side="left", padx=4)
        ttk.Button(opt3, text="Copy", command=self.copy).pack(side="left", padx=4)
        ttk.Button(opt3, text="Save as text file...", command=self.save_file).pack(side="left", padx=4)
        ttk.Button(opt3, text="Build dossiers", command=self.build_dossiers).pack(side="right", padx=4)
        ttk.Button(opt3, text="Open library folder", command=self.open_library).pack(side="right", padx=4)

        # Bulk: scout everyone the filters above leave in the list (e.g. one manager, one arena or all arenas)
        opt4 = ttk.Frame(self)
        opt4.pack(fill="x", pady=(4, 0))
        ttk.Label(opt4, text="Bulk", font="CFBold", foreground=theme.BRASS).pack(side="left")
        self.bulk_btn = ttk.Button(opt4, text="Scout all listed", command=self.make_bulk)
        self.bulk_btn.pack(side="left", padx=(8, 4))
        self.cancel_btn = ttk.Button(opt4, text="Cancel", command=self.cancel_bulk, state="disabled")
        self.cancel_btn.pack(side="left", padx=4)
        self.open_after_var = tk.BooleanVar(value=bool(self.s.get("scout_open_after_bulk", True)))
        ttk.Checkbutton(opt4, text="Open the dossier when done", variable=self.open_after_var).pack(side="left", padx=12)
        ttk.Label(opt4, text="Scouts every warrior in the list above, each on their latest fight. Use the Manager and Arena "
                  "filters to choose who.", foreground=theme.DUST).pack(side="left", padx=8)
        self.note = ttk.Label(self, text="", foreground=theme.DUST, wraplength=1100, justify="left")
        self.note.pack(anchor="w", pady=(4, 0))

        pan = ttk.Panedwindow(self, orient="horizontal")
        pan.pack(fill="both", expand=True, pady=(4, 0))
        left = ttk.Frame(pan)
        self.txt = tk.Text(left, wrap="word", bg=theme.SLAB, fg=theme.BONE, relief="flat", padx=12, pady=8, font="CFMono")
        sb = ttk.Scrollbar(left, command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.txt.pack(side="left", fill="both", expand=True)
        pan.add(left, weight=4)
        right = ttk.Frame(pan)
        ttk.Label(right, text="Saved reports (newest first)", font="CFBold", foreground=theme.BRASS).pack(anchor="w")
        fr2, self.hist = make_tree(right, [("t", "Report", 260, "w")], height=10)
        fr2.pack(fill="both", expand=True)
        self.hist.bind("<<TreeviewSelect>>", lambda _e: self.show_history())
        pan.add(right, weight=1)
        ttk.Label(self, text="These reports are made here from your saved files. They are not stored in the game and do not appear in the "
                  "game client. Saved reports go to the scout library folder above; nothing is written to your saves.",
                  foreground=theme.DUST).pack(anchor="w", pady=(4, 0))

    # ------------------------------------------------------------------ loading
    def reload(self):
        saves, eng = self.saves_var.get().strip(), self.engine_var.get().strip()
        msg = core.validate_saves_dir(saves)
        if msg:
            self.status.config(text=msg, foreground=theme.BLOOD_TXT)
            return
        try:
            self.scout = S.load_scout_module(eng)
        except Exception as ex:
            self.status.config(text="Game folder problem: %s" % ex, foreground=theme.BLOOD_TXT)
            return
        self.world = P.load_world(saves)
        self.s.update({"saves_dir": saves, "engine_dir": eng})
        save_settings(self.s)
        name, typ = S.my_scout([saves, self.s.get("manager_files", ""), os.environ.get("BS_MANAGER_FILES", ""),
                                r"C:\BloodspireArena" if os.path.isdir(r"C:\BloodspireArena") else ""], self.s.get("my_manager"))
        if name and not self.scout_name_var.get():
            self.scout_name_var.set(name)
            self.persona_var.set(typ if typ in S.PERSONAS else "veteran")
        elif not self.scout_name_var.get():
            self.scout_name_var.set(self.scout.random_persona_name(self.persona_var.get()))
        self.status.config(text="Turn %s: %d teams. Scout names are filled from your own latest scout report when one is found." % (
            self.world["turn"], len(self.world["teams"])), foreground=theme.DUST)
        self.reload_rows()
        self.load_library()

    def reload_rows(self):
        if not self.world:
            return
        self.rows = S.warrior_rows(self.world, self.past_var.get())
        self.race_cb["values"] = [ALL] + sorted({r["race"] for r in self.rows})
        self.mgr_cb["values"] = [ALL] + sorted({r["manager"] for r in self.rows}, key=str.lower)
        for v, cb in ((self.race_var, self.race_cb), (self.mgr_var, self.mgr_cb)):
            if v.get() not in cb["values"]:
                v.set(ALL)
        self.refilter()

    def refilter(self):
        arena = ARENAS.get(self.arena_var.get())
        race, mgr, q = self.race_var.get(), self.mgr_var.get(), self.name_var.get().strip().lower()
        self.shown = [r for r in self.rows if (not arena or r["arena"] == arena) and (race == ALL or r["race"] == race)
                      and (mgr == ALL or r["manager"] == mgr) and (not q or q in r["name"].lower())]
        self.shown.sort(key=lambda r: (r["name"].lower(), r["team_id"]))
        self.tree.delete(*self.tree.get_children())
        for i, r in enumerate(self.shown[:1500]):
            self.tree.insert("", "end", iid=str(i), values=(r["name"], r["race"], r["team"], r["manager"], S.ARENA_NAME.get(r["arena"], r["arena"]),
                                                            "%d-%d-%d" % (r["wins"], r["losses"], r["kills"]), r["fights"], r["status"]))
        self.tree.resort()
        self.count.config(text="%d warriors%s" % (len(self.shown), " (first 1,500 shown; narrow the filters)" if len(self.shown) > 1500 else ""))
        if not getattr(self, "_bulk", None):
            n = len(self.shown)
            self.bulk_btn.config(text="Scout all %d listed" % n if n else "Scout all listed", state="normal" if n else "disabled")

    # ------------------------------------------------------------------ choosing and making
    def picked(self):
        sel = self.tree.selection()
        if not sel:
            return
        vals = self.tree.item(sel[0], "values")
        key = (vals[0], vals[2])
        self.row = next((r for r in self.shown if (r["name"], r["team"]) == key), None)
        if not self.row:
            return
        hist = [f for f in (self.row["raw"].get("fight_history") or []) if isinstance(f, dict)]
        labels = [S.fight_label(f) for f in hist]
        self.fight_cb["values"] = [NO_FIGHT] + labels[::-1]           # newest first
        self.fight_var.set(labels[-1] if labels else NO_FIGHT)
        self._hist = hist

    def _report_for(self, row, idx, force_save=False):
        """Make one report (and save it to the library when that is on, or always with force_save).
        Returns (text, note, saved path or None)."""
        text, note = S.make_report(self.scout, row, idx, self.persona_var.get(), self.scout_name_var.get().strip(),
                                   accurate=self.mistakes_var.get(), saves=self.saves_var.get().strip(), with_log=self.log_var.get(),
                                   default_row=self.default_var.get())
        hist = [f for f in (row["raw"].get("fight_history") or []) if isinstance(f, dict)]
        fight = hist[idx] if idx is not None and 0 <= idx < len(hist) else None
        rec = {"manager": row["manager"], "team": row["team"], "team_id": row["team_id"], "warrior": row["name"],
               "race": row["race"], "arena": row["arena"], "status": row["status"], "wins": row["wins"], "losses": row["losses"],
               "kills": row["kills"], "fights": row["fights"], "turn": self.world.get("turn") if self.world else None,
               "fight_label": S.fight_label(fight) if fight else "", "fight_turn": fight.get("turn") if fight else None,
               "scout_name": self.scout_name_var.get().strip(), "scout_type": self.persona_var.get(),
               "mistakes": bool(self.mistakes_var.get()), "default_row": bool(self.default_var.get()),
               "has_log": bool(fight) and bool(self.log_var.get()) and not note}
        path = None
        if self.autosave_var.get() or force_save:
            path = L.save_report(self.lib_var.get().strip() or L.DEFAULT_DIR, rec, text)
            rec["created"] = time.strftime("%Y-%m-%d %H:%M:%S")
        else:
            rec["created"] = time.strftime("%Y-%m-%d %H:%M:%S") + " (not saved)"
        self.history.append(rec)
        self.hist.insert("", 0, iid=str(len(self.history) - 1), values=(L.title(rec),))
        return text, note, path

    def _remember_options(self):
        self.s.update({"scout_name": self.scout_name_var.get().strip(), "scout_mistakes": bool(self.mistakes_var.get()),
                       "scout_default_row": bool(self.default_var.get()), "scout_autosave": bool(self.autosave_var.get()),
                       "scout_library_dir": self.lib_var.get().strip()})
        save_settings(self.s)

    def make(self):
        if not self.row or not self.scout:
            self.note.config(text="Pick a warrior in the list first.")
            return
        hist = getattr(self, "_hist", [])
        lab = self.fight_var.get()
        idx = None
        if lab != NO_FIGHT:
            labels = [S.fight_label(f) for f in hist]
            idx = labels.index(lab) if lab in labels else None
        try:
            text, note, path = self._report_for(self.row, idx)
        except Exception as ex:
            self.note.config(text="Could not make that report: %s" % ex)
            return
        self.note.config(text=" ".join(x for x in (note, "Saved to the scout library." if path else "Not saved (library saving is off).") if x))
        self.txt.delete("1.0", "end")
        self.txt.insert("1.0", text)
        self._remember_options()

    def make_team(self):
        """One report on every living warrior of the picked warrior's team, each on their latest fight."""
        if not self.row or not self.scout:
            self.note.config(text="Pick any warrior on the team you want to scout first.")
            return
        team = [r for r in self.rows if r["team_id"] == self.row["team_id"] and r["status"] == "living"]
        if not team:
            self.note.config(text="That team has no living warriors to scout.")
            return
        made, failed, texts = 0, [], []
        for r in sorted(team, key=lambda r: r["name"].lower()):
            hist = [f for f in (r["raw"].get("fight_history") or []) if isinstance(f, dict)]
            try:
                text, _note, _path = self._report_for(r, len(hist) - 1 if hist else None)
            except Exception as ex:
                failed.append("%s (%s)" % (r["name"], ex))
                continue
            made += 1
            texts.append(text)
        self.txt.delete("1.0", "end")
        self.txt.insert("1.0", ("\n\n" + "=" * 70 + "\n\n").join(texts))
        msg = "Scouted %d warrior%s on %s, each on their latest fight%s." % (
            made, "s" * (made != 1), self.row["team"], ", saved to the scout library" if self.autosave_var.get() else " (not saved)")
        if failed:
            msg += " Could not scout: " + "; ".join(failed)
        self.note.config(text=msg)
        self._remember_options()

    # ------------------------------------------------------------------ bulk scouting
    def _filter_words(self):
        parts = ["manager: %s" % self.mgr_var.get(), "arena: %s" % self.arena_var.get()]
        if self.race_var.get() != ALL:
            parts.append("race: %s" % self.race_var.get())
        if self.name_var.get().strip():
            parts.append('name contains "%s"' % self.name_var.get().strip())
        if self.past_var.get():
            parts.append("including dead, retired and archived")
        return ", ".join(parts).replace(": All", ": all")

    def make_bulk(self):
        """Scout every warrior the filters leave in the list, each on their latest fight, a few per tick so the
        window stays responsive. Bulk reports are always saved to the library (that is the point of them)."""
        if not self.scout or not self.shown:
            self.note.config(text="Nothing to scout: the list is empty. Change the filters first.")
            return
        rows = sorted(self.shown, key=lambda r: (r["manager"].lower(), r["team"].lower(), r["name"].lower()))
        n_mgr = len({r["manager"] for r in rows})
        if not messagebox.askyesno("Scout all listed", "Scout %d warrior%s from %d manager%s?\n\n(%s)\n\nEach report is saved to "
                                   "the scout library." % (len(rows), "s" * (len(rows) != 1), n_mgr, "s" * (n_mgr != 1),
                                                           self._filter_words()), parent=self):
            return
        S.clear_cache()
        self._bulk = {"rows": rows, "i": 0, "made": 0, "failed": [], "texts": [], "cancel": False, "t0": time.time(),
                      "manager": self.mgr_var.get(), "arena": ARENAS.get(self.arena_var.get())}
        for b in (self.bulk_btn, self.gen_btn, self.team_btn):
            b.config(state="disabled")
        self.cancel_btn.config(state="normal")
        self.after(1, self._bulk_step)

    def cancel_bulk(self):
        if getattr(self, "_bulk", None):
            self._bulk["cancel"] = True
            self.cancel_btn.config(state="disabled")

    def _bulk_step(self):
        b = self._bulk
        end = min(len(b["rows"]), b["i"] + 4)
        while b["i"] < end and not b["cancel"]:
            r = b["rows"][b["i"]]
            b["i"] += 1
            hist = [f for f in (r["raw"].get("fight_history") or []) if isinstance(f, dict)]
            try:
                text, _note, _path = self._report_for(r, len(hist) - 1 if hist else None, force_save=True)
                b["made"] += 1
                if len(b["texts"]) < 30:
                    b["texts"].append(text)
            except Exception as ex:
                b["failed"].append("%s (%s)" % (r["name"], ex))
        if b["i"] < len(b["rows"]) and not b["cancel"]:
            r = b["rows"][b["i"]]
            self.note.config(text="Scouting %d of %d: %s (%s)..." % (b["i"] + 1, len(b["rows"]), r["name"], r["manager"]))
            self.after(1, self._bulk_step)
            return
        self._bulk_done()

    def _bulk_done(self):
        b, self._bulk = self._bulk, None
        S.clear_cache()
        self.cancel_btn.config(state="disabled")
        for btn in (self.gen_btn, self.team_btn):
            btn.config(state="normal")
        self.refilter()                                    # restores the bulk button and its count
        secs = time.time() - b["t0"]
        self.txt.delete("1.0", "end")
        if b["made"] <= 30:
            self.txt.insert("1.0", ("\n\n" + "=" * 70 + "\n\n").join(b["texts"]))
        else:
            self.txt.insert("1.0", "%d reports saved to the scout library.\n\nRead them together in the dossier "
                                   "(Build dossiers), or pick any one from the Saved reports list." % b["made"])
        msg = "%s %d of %d warrior%s in %.0f seconds; all saved to the scout library." % (
            "Stopped after scouting" if b["cancel"] else "Scouted", b["made"], len(b["rows"]), "s" * (len(b["rows"]) != 1), secs)
        if b["failed"]:
            msg += " Could not scout: " + "; ".join(b["failed"][:10]) + (" and %d more" % (len(b["failed"]) - 10) if len(b["failed"]) > 10 else "")
        self.note.config(text=msg)
        self.s["scout_open_after_bulk"] = bool(self.open_after_var.get())
        self._remember_options()
        if b["made"] and self.open_after_var.get():
            self.build_dossiers(manager=None if b["manager"] == ALL else b["manager"], arena=b["arena"], show_all=True, prefix=msg)

    def load_library(self):
        """Fill the saved-reports list from the library."""
        self.history = L.load_reports(self.lib_var.get().strip() or L.DEFAULT_DIR)[::-1]   # oldest first, so iids stay stable
        self.hist.delete(*self.hist.get_children())
        for i, rec in enumerate(self.history):
            self.hist.insert("", 0, iid=str(i), values=(L.title(rec),))

    def show_history(self):
        sel = self.hist.selection()
        if sel:
            self.txt.delete("1.0", "end")
            self.txt.insert("1.0", self.history[int(sel[0])]["text"])

    def pick_library(self):
        d = filedialog.askdirectory(initialdir=self.lib_var.get() or HERE, title="Scout library folder")
        if d:
            self.lib_var.set(os.path.normpath(d))
            self._remember_options()
            self.load_library()

    def open_library(self):
        d = self.lib_var.get().strip() or L.DEFAULT_DIR
        os.makedirs(d, exist_ok=True)
        os.startfile(d)

    def build_dossiers(self, manager=None, arena=None, show_all=False, prefix=""):
        """Rebuild the dossier dashboard and open it. The Build dossiers button opens it on the manager and arena picked
        in the filters; a bulk run opens it on what was scouted, with every warrior's reports shown."""
        lib = self.lib_var.get().strip() or L.DEFAULT_DIR
        if not L.load_reports(lib):
            self.note.config(text="The scout library is empty. Make some reports with library saving on first.")
            return
        try:
            index, n_m, n_r = D.build(lib)
        except Exception as ex:
            self.note.config(text="Could not build the dossiers: %s" % ex)
            return
        if manager is None and not prefix and self.mgr_var.get() != ALL:     # the button: follow the filters
            manager, arena = self.mgr_var.get(), ARENAS.get(self.arena_var.get())
        built = "Built dossiers for %d manager%s from %d report%s." % (n_m, "s" * (n_m != 1), n_r, "s" * (n_r != 1))
        self.note.config(text=(prefix + " " if prefix else "") + built)
        D.open_in_browser(index, manager=manager, arena=arena, show_all=show_all)

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.txt.get("1.0", "end").strip())

    def save_file(self):
        text = self.txt.get("1.0", "end").strip()
        if not text:
            return
        nm = re.sub(r"[^A-Za-z0-9]+", "_", self.row["name"] if self.row else "report").strip("_")
        path = filedialog.asksaveasfilename(defaultextension=".txt", initialfile="scout_%s_%s.txt" % (nm, time.strftime("%Y%m%d")),
                                            filetypes=[("Text file", "*.txt")])
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text + "\n")


def main():
    root = tk.Tk()
    root.title("Bloodspire Scout Desk")
    theme.apply(root)
    root.geometry("1180x860")
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
