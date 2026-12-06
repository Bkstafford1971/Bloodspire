"""Loadout Lab tab: edit a warrior's armor / helm / weapons / strategies and compare win chances against the
original build (same fights, same seeds) versus a chosen opponent or the whole challenge pool."""
import copy
import math
import json
import os
import queue
import threading
import time
import tkinter as tk
from concurrent.futures import ProcessPoolExecutor, as_completed
from tkinter import filedialog, messagebox, ttk

import cf_builds
import cf_help
import cf_core as core
import cf_pick
import cf_theme as theme

ALL_MGRS = "(All managers)"
ALL_OPPS = "(Everyone in range)"
NO_BACKUP = "(none)"
SORTS = ["Change (best first)", "Manager", "Tier", "Original win %", "Modified win %", "Opponent name"]
GRID = "Style/activity grid"
NEW_ROW = "(add a NEW row using the trigger chosen at right)"
SWEEP_CATS = ["Armor", "Helm", "Primary weapon", "Off-hand", "Default style", "Default activity", GRID]
MAX_ROWS = 6            # the client's strategy table: 5 numbered rows + 1 default row
MAX_NUMBERED = 5
DEFAULT_TRIGGER = "Always (Default Loop)"
SWEEP_MAX_SIMS = 50      # sweeps try many builds, so each matchup is capped at this many fights
SW_SORTS = ["Change (best first)", "Win % (best first)", "Category, then win %"]
SV_SCOPES = ["This warrior", "This warrior's team", "Everyone (all arenas)"]

BUILD_TIPS = {
    "save": "Store the gear and strategy tables now in the editors under a name, so you can reuse them later or on "
            "another warrior. If you ran Compare on exactly this loadout, its result is saved with it.",
    "load": "Put the selected saved build into the editors (on the warrior currently selected). Nothing is "
            "changed in the game; press Compare vs original to test it.",
    "loadcmp": "Load the selected build and immediately run Compare vs original.",
    "edit": "Rename the selected build or change its note.",
    "del": "Remove the selected build from your saved list.",
}


class BuildDialog(tk.Toplevel):
    """Small modal box asking for a build's name and an optional note. `result` is (name, note) or None."""

    def __init__(self, parent, title, name, note, hint):
        super().__init__(parent)
        self.title(title)
        self.transient(parent.winfo_toplevel())
        self.resizable(False, False)
        self.result = None
        f = ttk.Frame(self, padding=14)
        f.pack(fill="both", expand=True)
        self.name, self.note = tk.StringVar(value=name), tk.StringVar(value=note)
        ttk.Label(f, text="Name").grid(row=0, column=0, sticky="w")
        e = ttk.Entry(f, textvariable=self.name, width=52)
        e.grid(row=0, column=1, pady=4, padx=(8, 0))
        ttk.Label(f, text="Note (optional)").grid(row=1, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.note, width=52).grid(row=1, column=1, pady=4, padx=(8, 0))
        if hint:
            ttk.Label(f, text=hint, style="Hint.TLabel", wraplength=420, justify="left").grid(
                row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        bb = ttk.Frame(f)
        bb.grid(row=3, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(bb, text="Save", command=self._ok, style="Accent.TButton").pack(side="left")
        ttk.Button(bb, text="Cancel", command=self.destroy).pack(side="left", padx=(6, 0))
        cf_help.auto_tips(self)
        self.bind("<Return>", lambda ev: self._ok())
        self.bind("<Escape>", lambda ev: self.destroy())
        self.update_idletasks()
        top = parent.winfo_toplevel()
        self.geometry(f"+{top.winfo_rootx() + 160}+{top.winfo_rooty() + 120}")
        self.grab_set()
        e.focus_set()
        e.select_range(0, "end")
        self.wait_window()

    def _ok(self):
        n = self.name.get().strip()
        if not n:
            messagebox.showinfo("Save build", "Give the build a name.", parent=self)
            return
        self.result = (n, self.note.get().strip())
        self.destroy()


class LabTab(ttk.Frame):
    def __init__(self, app):
        super().__init__(app.nb, padding=12)
        self.app = app
        self.arena = "normal"
        self.team = self.base = self.mod = None
        self.pool = []
        self.entries = []
        self.sets = {"Standard": [], "Challenge": []}
        self.q = queue.Queue()
        self.run_thread = None
        self.cancel = threading.Event()
        self.base_res, self.mod_res = {}, {}
        self.ready = False
        self.builds = cf_builds.load()
        self.last_cmp = None
        self._build()

    # ------------------------------------------------------------------ layout
    def _build(self):
        # ---- always visible: who and against whom, then the action bar
        pick = ttk.LabelFrame(self, text="Warrior and opponents", padding=10)
        pick.pack(fill="x")
        self.arena_var = tk.StringVar(value=core.ARENA_LABEL["normal"])
        self.cmgr_var, self.team_var, self.war_var = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.mgr_var, self.opp_var = tk.StringVar(value=ALL_MGRS), tk.StringVar(value=ALL_OPPS)
        specs = [("Arena", self.arena_var, 13, "arena_cb", 0, 0), ("Manager", self.cmgr_var, 20, "cmgr_cb", 0, 2),
                 ("Team", self.team_var, 24, "team_cb", 0, 4), ("Warrior", self.war_var, 20, "war_cb", 0, 6)]
        for lab, var, w, attr, r, c in specs:
            ttk.Label(pick, text=lab).grid(row=r, column=c, sticky="w", padx=(0 if c == 0 else 14, 6))
            cb = ttk.Combobox(pick, textvariable=var, state="readonly", width=w)
            cb.grid(row=r, column=c + 1, sticky="w")
            setattr(self, attr, cb)
        self.arena_cb["values"] = [core.ARENA_LABEL[a] for a in core.ARENAS]
        self.arena_cb.bind("<<ComboboxSelected>>", lambda e: self._arena_changed())
        self.cmgr_cb.bind("<<ComboboxSelected>>", lambda e: self._cmgr_changed())
        self.team_cb.bind("<<ComboboxSelected>>", lambda e: self._team_changed())
        self.war_cb.bind("<<ComboboxSelected>>", lambda e: self._warrior_changed())
        ttk.Label(pick, text="Opponents from").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.mgr_cb = ttk.Combobox(pick, textvariable=self.mgr_var, state="readonly", width=14, values=[ALL_MGRS])
        self.mgr_cb.grid(row=1, column=1, sticky="w", pady=(8, 0))
        self.mgr_cb.bind("<<ComboboxSelected>>", lambda e: self._scope_changed())
        ttk.Label(pick, text="Opponent").grid(row=1, column=2, sticky="w", padx=(18, 6), pady=(8, 0))
        self.opp_cb = ttk.Combobox(pick, textvariable=self.opp_var, state="readonly", width=38, values=[ALL_OPPS])
        self.opp_cb.grid(row=1, column=3, sticky="w", pady=(8, 0))
        self.opp_cb.bind("<<ComboboxSelected>>", lambda e: self._opp_changed())
        ttk.Label(pick, text="Sims per matchup").grid(row=1, column=4, sticky="w", padx=(18, 6), pady=(8, 0))
        ttk.Spinbox(pick, from_=1, to=2000, textvariable=self.app.sims_var, width=6).grid(
            row=1, column=5, sticky="w", pady=(8, 0))
        self.info = ttk.Label(pick, text="Pick a warrior, change the loadout, then compare.", style="Hint.TLabel",
                              wraplength=1150, justify="left")
        self.info.grid(row=2, column=0, columnspan=8, sticky="w", pady=(10, 0))
        for cb in (self.arena_cb, self.cmgr_cb, self.team_cb, self.war_cb, self.mgr_cb, self.opp_cb):
            cf_pick.type_ahead(cb)

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(10, 8))
        self.go_btn = ttk.Button(bar, text="Compare vs original", command=self.compare, style="Accent.TButton")
        self.go_btn.pack(side="left")
        self.cancel_btn = ttk.Button(bar, text="Cancel", command=self._cancel, state="disabled")
        self.cancel_btn.pack(side="left", padx=(6, 18))
        ttk.Button(bar, text="Reset to original", command=self._load_editor).pack(side="left")
        cf_help.tip(ttk.Button(bar, text="Save build...", command=self.save_build), BUILD_TIPS["save"]).pack(
            side="left", padx=(6, 0))
        ttk.Button(bar, text="Stop & refresh data", command=self.refresh_data).pack(side="left", padx=6)
        ttk.Button(bar, text="View sample fight (modified) vs selected row", command=self.view_fight).pack(
            side="left", padx=(6, 0))
        self.prog = ttk.Progressbar(bar, length=180, mode="determinate")
        self.prog.pack(side="right")
        self.status = ttk.Label(bar, text="")
        self.status.pack(side="right", padx=10)

        # ---- the working area: one tab per job
        self.res_nb = ttk.Notebook(self, style="Sub.TNotebook")
        self.res_nb.pack(fill="both", expand=True)

        # ---- Loadout tab: gear and strategies, side by side with room to breathe
        ld_page = ttk.Frame(self.res_nb, padding=(0, 10, 0, 0))
        self.ld_page = ld_page
        self.res_nb.add(ld_page, text="Loadout")
        gear = ttk.LabelFrame(ld_page, text="Gear", padding=10)
        gear.pack(side="left", anchor="n")
        self.gear = {}
        self.orig_lbl = {}
        self.skill_lbl = {}
        ttk.Label(gear, text="Original shown in grey", style="Hint.TLabel").grid(row=0, column=0, columnspan=4,
                                                                                    sticky="w", pady=(0, 6))
        for r, (key, label) in enumerate((("armor", "Armor"), ("helm", "Helm"), ("primary", "Primary weapon"),
                                          ("secondary", "Off-hand"), ("backup", "Backup weapon")), 1):
            ttk.Label(gear, text=label).grid(row=r, column=0, sticky="w", pady=3)
            v = tk.StringVar()
            cb = ttk.Combobox(gear, textvariable=v, state="readonly", width=20)
            cb.grid(row=r, column=1, padx=8, pady=3)
            cb.bind("<<ComboboxSelected>>", lambda e: self._gear_changed())
            self.gear[key] = (v, cb)
            self.orig_lbl[key] = ttk.Label(gear, text="", style="Hint.TLabel", width=16)
            self.orig_lbl[key].grid(row=r, column=2, sticky="w")
            self.skill_lbl[key] = ttk.Label(gear, text="", width=10)
            self.skill_lbl[key].grid(row=r, column=3, sticky="w")
        self.same_skill = tk.BooleanVar(value=False)
        ttk.Checkbutton(gear, text="Assume new weapons have the same skill as the current primary",
                        variable=self.same_skill, command=self._gear_changed).grid(
            row=6, column=0, columnspan=4, sticky="w", pady=(10, 0))
        self.gear_note = ttk.Label(gear, text="", style="Warn.TLabel", wraplength=470, justify="left")
        self.gear_note.grid(row=7, column=0, columnspan=4, sticky="w")

        st = ttk.LabelFrame(ld_page, text="Strategies", padding=10)
        st.pack(side="left", fill="both", expand=True, padx=(12, 0))
        st_top = ttk.Frame(st)
        st_top.pack(fill="x", pady=(0, 6))
        ttk.Label(st_top, text="Set").pack(side="left")
        self.set_var = tk.StringVar(value="Standard")
        self.set_cb = ttk.Combobox(st_top, textvariable=self.set_var, state="readonly", width=10,
                                   values=["Standard", "Challenge"])
        self.set_cb.pack(side="left", padx=8)
        self.set_cb.bind("<<ComboboxSelected>>", lambda e: self._show_set())
        self.chal_on = tk.BooleanVar(value=False)
        ttk.Checkbutton(st_top, text="Use challenge strategies in challenge fights", variable=self.chal_on,
                        command=self._show_set).pack(side="left", padx=14)
        self.set_note = ttk.Label(st_top, text="", style="Hint.TLabel")
        self.set_note.pack(side="left")
        cols = ("#", "Trigger", "Style", "Act", "Aim", "Defense")
        self.st_tree = ttk.Treeview(st, columns=cols, show="headings", height=7, selectmode="browse")
        for c, w in zip(cols, (30, 230, 140, 40, 110, 110)):
            self.st_tree.heading(c, text=c, anchor="w")
            self.st_tree.column(c, width=w, anchor="w", stretch=(c == "Trigger"))
        self.st_tree.pack(fill="both", expand=True)
        self.st_tree.bind("<<TreeviewSelect>>", lambda e: self._row_to_editor())
        ed = ttk.Frame(st)
        ed.pack(fill="x", pady=(8, 0))
        self.e_vars = {k: tk.StringVar() for k in ("trigger", "style", "act", "aim", "defense")}
        self.e_cbs = {}
        for i, (k, w) in enumerate((("trigger", 28), ("style", 15), ("act", 3), ("aim", 11), ("defense", 11))):
            cb = ttk.Combobox(ed, textvariable=self.e_vars[k], state="readonly", width=w)
            cb.grid(row=0, column=i, padx=(0 if i == 0 else 4, 0), sticky="w")
            self.e_cbs[k] = cb
            cf_help.tip(cb, cf_help.EDITOR_COL_TIPS[k])
        eb = ttk.Frame(st)
        eb.pack(fill="x", pady=(6, 0))
        for j, (text, fn) in enumerate((("Update row", self._row_update), ("Add row", self._row_add),
                                        ("Delete row", self._row_delete), ("Move up", lambda: self._row_move(-1)),
                                        ("Move down", lambda: self._row_move(1)))):
            ttk.Button(eb, text=text, command=fn).pack(side="left", padx=(0, 6))
        ttk.Button(eb, text="Export as client template...", command=self.export_template).pack(side="right")
        self.row_note = ttk.Label(st, text="Up to 6 rows: 5 numbered rows and the default (Always) row, which stays last.",
                                  style="Hint.TLabel")
        self.row_note.pack(fill="x", pady=(6, 0), anchor="w")

        # ---- Compare results tab
        cmp_page = ttk.Frame(self.res_nb, padding=(0, 10, 0, 0))
        self.cmp_page = cmp_page
        self.res_nb.add(cmp_page, text="Compare results")
        self.summary = ttk.Label(cmp_page, text="", style="Big.TLabel", wraplength=1200, justify="left")
        self.summary.pack(fill="x", anchor="w")
        self.verdict = ttk.Label(cmp_page, text="", style="Hint.TLabel")
        self.verdict.pack(fill="x", anchor="w")
        sb_ = ttk.Frame(cmp_page)
        sb_.pack(fill="x", pady=(8, 6))
        ttk.Label(sb_, text="Sort by").pack(side="left")
        self.sort_var = tk.StringVar(value=SORTS[0])
        sc = ttk.Combobox(sb_, textvariable=self.sort_var, values=SORTS, state="readonly", width=22)
        cf_help.tip(sc, "Order of the Compare results rows.")
        sc.pack(side="left", padx=8)
        sc.bind("<<ComboboxSelected>>", lambda e: self._render())
        self.rev_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(sb_, text="Reverse order", variable=self.rev_var, command=self._render).pack(side="left", padx=8)
        rc = ("name", "race", "record", "team", "manager", "tier", "base", "mod", "delta")
        wrap = ttk.Frame(cmp_page)
        wrap.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(wrap, columns=rc, show="headings", height=8, selectmode="browse")
        left = ("name", "race", "team", "manager", "tier")
        for c, h, w in (("name", "Opponent", 150, ), ("race", "Race", 80), ("record", "W-L-K", 70),
                        ("team", "Team", 160), ("manager", "Manager", 120), ("tier", "Tier", 80),
                        ("base", "Original", 100), ("mod", "Modified", 100), ("delta", "Change", 80)):
            self.tree.heading(c, text=h, anchor="w" if c in left else "center")
            self.tree.column(c, width=w, anchor="w" if c in left else "center")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        theme.tag_rows(self.tree)

        # ---- Auto-sweep tab: set up (cards), run, then results
        sw_page = ttk.Frame(self.res_nb, padding=(0, 10, 0, 0))
        self.sw_page = sw_page
        self.res_nb.add(sw_page, text="Auto-sweep")
        setup = ttk.Frame(sw_page)
        setup.pack(fill="x")
        what = ttk.LabelFrame(setup, text="Options to try, one at a time", padding=10)
        what.pack(side="left", fill="y")
        self.sw_cats = {}
        for i, cat in enumerate(SWEEP_CATS):
            v = tk.BooleanVar(value=cat in ("Armor", "Helm", "Primary weapon", "Default style"))
            ttk.Checkbutton(what, text=cat, variable=v).grid(row=i // 3, column=i % 3, sticky="w", padx=(0, 22),
                                                             pady=2)
            self.sw_cats[cat] = v
        grid_cfg = ttk.LabelFrame(setup, text="Style/activity grid settings", padding=10)
        grid_cfg.pack(side="left", fill="both", expand=True, padx=(12, 0))
        ttk.Label(grid_cfg, text="Strategy row to optimize").grid(row=0, column=0, sticky="w", pady=3)
        self.grid_row_cb = ttk.Combobox(grid_cfg, state="readonly", width=58)
        self.grid_row_cb.grid(row=0, column=1, sticky="w", padx=8, pady=3)
        ttk.Label(grid_cfg, text="Trigger for a new row").grid(row=1, column=0, sticky="w", pady=3)
        self.grid_trig_var = tk.StringVar(value="You have taken heavy damage")
        self.grid_trig_cb = ttk.Combobox(grid_cfg, textvariable=self.grid_trig_var, state="readonly", width=30)
        self.grid_trig_cb.grid(row=1, column=1, sticky="w", padx=8, pady=3)
        ttk.Label(grid_cfg, text="Sweep against (one warrior is fastest)").grid(row=2, column=0, sticky="w", pady=3)
        self.sw_opp_cb = ttk.Combobox(grid_cfg, textvariable=self.opp_var, state="readonly", width=58,
                                      values=[ALL_OPPS])
        self.sw_opp_cb.grid(row=2, column=1, sticky="w", padx=8, pady=3)
        self.sw_opp_cb.bind("<<ComboboxSelected>>", lambda e: self._opp_changed())
        cf_pick.type_ahead(self.sw_opp_cb)

        run = ttk.Frame(sw_page)
        run.pack(fill="x", pady=(10, 0))
        self.sw_btn = ttk.Button(run, text="Run auto-sweep", command=self.sweep, style="Accent.TButton")
        self.sw_btn.pack(side="left")
        self.sw_resume_btn = ttk.Button(run, text="Resume sweep", command=lambda: self.sweep(resume=True))
        self.sw_resume_btn.pack(side="left", padx=6)
        self.sw_prog = ttk.Progressbar(run, length=320, mode="determinate")
        self.sw_prog.pack(side="left", padx=(14, 0))
        self.sw_stat = ttk.Label(run, text="Idle.", font="CFBold")
        self.sw_stat.pack(side="left", padx=10)
        self.sw_note = ttk.Label(sw_page, text="Each option is tried on top of the loadout currently in the "
                                 "editors, against the opponents chosen above, with the same seeds as the original.",
                                 style="Hint.TLabel", wraplength=1200, justify="left")
        self.sw_note.pack(fill="x", anchor="w", pady=(6, 6))
        sf = ttk.Frame(sw_page)
        sf.pack(fill="x", pady=(0, 6))
        ttk.Label(sf, text="Show").pack(side="left")
        self.sw_filter = tk.StringVar(value="All")
        fc = ttk.Combobox(sf, textvariable=self.sw_filter, values=["All"] + SWEEP_CATS, state="readonly", width=16)
        cf_help.tip(fc, "Show all sweep results or only one category (armor, helm, weapons, styles...).")
        fc.pack(side="left", padx=8)
        fc.bind("<<ComboboxSelected>>", lambda e: self._render_sweep())
        ttk.Label(sf, text="Sort by").pack(side="left", padx=(10, 0))
        self.sw_sort = tk.StringVar(value=SW_SORTS[0])
        sc2 = ttk.Combobox(sf, textvariable=self.sw_sort, values=SW_SORTS, state="readonly", width=20)
        cf_help.tip(sc2, "Order of the sweep results.")
        sc2.pack(side="left", padx=8)
        sc2.bind("<<ComboboxSelected>>", lambda e: self._render_sweep())
        ttk.Button(sf, text="Apply selected option to editor", command=self.sw_apply).pack(side="left", padx=12)
        self.sw_sum = ttk.Label(sf, text="", style="Big.TLabel")
        self.sw_sum.pack(side="left", padx=8)
        swrap = ttk.Frame(sw_page)
        swrap.pack(fill="both", expand=True)
        sc_ = ("cat", "opt", "wins", "pct", "delta")
        self.sw_tree = ttk.Treeview(swrap, columns=sc_, show="headings", height=6, selectmode="browse")
        for c, h, w, an in (("cat", "Category", 130, "w"), ("opt", "Option", 260, "w"), ("wins", "Wins", 130, "center"),
                            ("pct", "Win %", 90, "center"), ("delta", "Change vs original", 140, "center")):
            self.sw_tree.heading(c, text=h, anchor=an)
            self.sw_tree.column(c, width=w, anchor=an)
        sb2 = ttk.Scrollbar(swrap, orient="vertical", command=self.sw_tree.yview)
        self.sw_tree.configure(yscrollcommand=sb2.set)
        self.sw_tree.pack(side="left", fill="both", expand=True)
        sb2.pack(side="right", fill="y")
        theme.tag_rows(self.sw_tree)
        self.sw_tree.tag_configure("ref", font="CFBold", foreground=theme.BRASS)

        # ---- Style grid tab
        grid_page = ttk.Frame(self.res_nb, padding=(0, 10, 0, 0))
        self.res_nb.add(grid_page, text="Style grid")
        grid_page.pack_propagate(True)
        self.grid_title = ttk.Label(grid_page, text="Tick the style/activity grid on the Auto-sweep tab and run it "
                                    "to fill this in.", style="Big.TLabel", wraplength=1200, justify="left")
        self.grid_title.pack(fill="x", anchor="w")
        ttk.Button(grid_page, text="Open grid in its own window", command=self.pop_grid).pack(anchor="w", pady=(6, 0))
        holder = ttk.Frame(grid_page)
        holder.pack(fill="both", expand=True, pady=8)
        self.grid_canvas = tk.Canvas(holder, highlightthickness=0, height=200)
        vs = ttk.Scrollbar(holder, orient="vertical", command=self.grid_canvas.yview)
        hs = ttk.Scrollbar(holder, orient="horizontal", command=self.grid_canvas.xview)
        self.grid_canvas.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        vs.pack(side="right", fill="y")
        hs.pack(side="bottom", fill="x")
        self.grid_canvas.pack(side="left", fill="both", expand=True)
        self.grid_box = ttk.Frame(self.grid_canvas)
        self.grid_canvas.create_window((0, 0), window=self.grid_box, anchor="nw")
        self.grid_box.bind("<Configure>", lambda e: self.grid_canvas.configure(
            scrollregion=self.grid_canvas.bbox("all")))

        def _wheel(e):
            if e.state & 0x1:                                  # Shift = sideways
                self.grid_canvas.xview_scroll(-1 * (e.delta // 120), "units")
            else:
                self.grid_canvas.yview_scroll(-1 * (e.delta // 120), "units")
        for w_ in (holder, self.grid_canvas):
            w_.bind("<Enter>", lambda e: self.grid_canvas.bind_all("<MouseWheel>", _wheel))
            w_.bind("<Leave>", lambda e: self.grid_canvas.unbind_all("<MouseWheel>"))
        self._build_saved_page()

    # ------------------------------------------------------------------ loading / selection
    def reload(self):
        """Called by the app after the saves folder / engine is (re)loaded."""
        self.ready = bool(self.app.W)
        if not self.ready:
            return
        import armor as A
        import weapons as Wp
        import strategy as S
        import warrior as Wm
        self.e_cbs["trigger"]["values"] = list(S.ALL_STRATEGY_TRIGGERS)
        self.grid_trig_cb["values"] = list(S.ALL_STRATEGY_TRIGGERS)
        self.e_cbs["style"]["values"] = list(S.STYLE_PROPERTIES)
        self.e_cbs["act"]["values"] = [str(i) for i in range(10)]
        self.e_cbs["aim"]["values"] = list(Wm.AIM_DEFENSE_POINTS)
        self.e_cbs["defense"]["values"] = list(Wm.AIM_DEFENSE_POINTS)
        self.armors = ["None"] + list(A.ARMOR_TIERS)
        self.helms = ["None"] + list(A.HELM_TIERS)
        allw = [w.display for w in Wp.WEAPONS.values()]
        shields = [w.display for w in Wp.WEAPONS.values() if w.is_shield]
        self.w_primary = [w for w in allw if w not in shields]
        self.w_off = allw
        self.w_backup = [NO_BACKUP] + [w for w in allw if w not in shields and w != "Open Hand"]
        self._arena_changed(keep=True)

    def _tab(self):
        return self.app.tabs[self.arena]

    def _arena_changed(self, keep=False):
        lab = self.arena_var.get()
        self.arena = next((a for a in core.ARENAS if core.ARENA_LABEL[a] == lab), "normal")
        t = self._tab()
        self.data = t.data
        self.teams = getattr(t, "teams", [])
        self.mgr_labels, self.mgr_groups = cf_pick.manager_index(self.teams)
        self.cmgr_cb["values"] = self.mgr_labels
        prev = self.cmgr_var.get()
        if self.mgr_labels:
            self.cmgr_cb.current(self.mgr_labels.index(prev) if (keep and prev in self.mgr_labels) else 0)
            self._cmgr_changed()
        else:
            self.cmgr_cb.set("")
            self.team_cb.set("")
            self.team_cb["values"] = []
            self.war_cb["values"] = []
            self.war_cb.set("")
            self.base = None

    def _cmgr_changed(self):
        i = self.cmgr_cb.current()
        if i < 0:
            return
        self.mteams = self.mgr_groups[i]
        names = [x["team_name"] for x in self.mteams]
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

    def select(self, arena, team_id, warrior_name):
        """Used by the 'Send to Loadout Lab' button on the arena tabs."""
        self.res_nb.select(self.ld_page)
        self.arena_var.set(core.ARENA_LABEL[arena])
        self._arena_changed()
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
        self.base = self.team["warriors"][i]
        self.pool, self.my_tier = core.build_pool(self.app.W, self.data, self.arena, self.team, self.base)
        mgrs = sorted({e["team"]["manager_name"] for e in self.pool if e["team"]["manager_name"]}, key=str.lower)
        self.mgr_cb["values"] = [ALL_MGRS] + mgrs
        self.mgr_var.set(ALL_MGRS)
        self._scope_changed()
        self._load_editor()

    def _opp_changed(self):
        self._pick_opp_label()

    def _pick_opp_label(self):
        i = self.opp_cb.current()
        if i <= 0:
            n = len(self.scope)
            txt = f"{n} opponent(s)"
        else:
            txt = "1 opponent"
        n_sw = min(self.app.sims(), SWEEP_MAX_SIMS)
        self.sw_note.config(text=f"Each option is tried one at a time on top of the loadout currently in the editors, "
                                 f"against {txt}, same seeds as the original. Sweeps use at most {SWEEP_MAX_SIMS} fights "
                                 f"per matchup (this run: {n_sw}). The style/activity grid tries all 15 styles x 10 levels on the row chosen above; "
                                 f"confirm a winner afterwards with Compare at a higher "
                                 f"sims count.")

    def _scope_changed(self):
        m = self.mgr_var.get()
        self.scope = [e for e in self.pool if m == ALL_MGRS or e["team"]["manager_name"] == m]
        self.scope.sort(key=lambda e: (e["warrior"].get("name") or "").lower())
        self.opp_cb["values"] = [f"{ALL_OPPS} - {len(self.scope)}"] + [
            f'{e["warrior"].get("name")}  -  {e["warrior"].get("race", "?")}, {e["warrior"].get("wins", 0)}-'
            f'{e["warrior"].get("losses", 0)}-{e["warrior"].get("kills", 0)}  -  '
            f'{e["team"]["team_name"]} ({e["team"]["manager_name"]}), '
            f'{e["tier"].title()}, {e["warrior"].get("total_fights", 0)} fights' for e in self.scope]
        self.opp_cb.current(0)
        self.sw_opp_cb["values"] = list(self.opp_cb["values"])
        self._pick_opp_label()
        self.tree.delete(*self.tree.get_children())
        self.summary.config(text="")
        self.verdict.config(text="")

    # ------------------------------------------------------------------ editor state
    def _combo_values(self, key):
        return {"armor": self.armors, "helm": self.helms, "primary": self.w_primary, "secondary": self.w_off,
                "backup": self.w_backup}[key]

    def _orig_gear(self):
        b = self.base
        return {"armor": b.get("armor") or "None", "helm": b.get("helm") or "None",
                "primary": b.get("primary_weapon") or "Open Hand", "secondary": b.get("secondary_weapon") or "Open Hand",
                "backup": b.get("backup_weapon") or NO_BACKUP}

    def _load_editor(self):
        if not self.base:
            return
        og = self._orig_gear()
        for k, (v, cb) in self.gear.items():
            vals = list(self._combo_values(k))
            if og[k] not in vals:
                vals.append(og[k])
            cb["values"] = vals
            v.set(og[k])
            self.orig_lbl[k].config(text=f"was: {og[k]}")
        self.sets = {"Standard": copy.deepcopy(self.base.get("strategies") or []),
                     "Challenge": copy.deepcopy(self.base.get("challenge_strategies") or [])}
        self.chal_on.set(bool(self.base.get("challenge_strategy_enabled")))
        self.set_var.set("Challenge" if (self.chal_on.get() and self.sets["Challenge"]) else "Standard")
        self._show_set()
        self._select_default_grid_row()
        self._gear_changed()
        w = self.base
        self.info.config(text=f'{w.get("name")} ({self.arena and core.ARENA_LABEL[self.arena]}): {self.my_tier.title()}, '
                              f'STR {w.get("strength")}, {w.get("race")}, '
                              f'{w.get("wins", 0)}-{w.get("losses", 0)}-{w.get("kills", 0)}.  '
                              f'{len(self.pool)} warrior(s) in challenge range.')
        self.tree.delete(*self.tree.get_children())
        self.summary.config(text="")
        self.verdict.config(text="")
        self.status.config(text="")
        self.prog["value"] = 0
        self._refresh_builds()

    def _skill(self, wname):
        import weapons as Wp
        try:
            key = Wp.get_weapon(wname).skill_key
        except Exception:
            return None, 0
        return key, int((self.base.get("skills") or {}).get(key, 0) or 0)

    def _gear_changed(self):
        if not self.base:
            return
        notes = []
        for k in ("primary", "secondary", "backup"):
            name = self.gear[k][0].get()
            if name in (NO_BACKUP, ""):
                self.skill_lbl[k].config(text="")
                continue
            _, lvl = self._skill(name)
            self.skill_lbl[k].config(text=f"skill {lvl}")
        import armor as A
        is_dwarf = (self.base.get("race") == "Dwarf")
        strength = self.base.get("strength", 10)
        for k in ("armor", "helm"):
            ok, why = A.can_wear_armor(self.gear[k][0].get(), strength, is_dwarf)
            if not ok or "under-strength" in why:
                notes.append(("BLOCKED: " if not ok else "Warning: ") + why)
        og = self._orig_gear()
        for k in ("primary", "secondary", "backup"):
            name = self.gear[k][0].get()
            if name != og[k] and name not in (NO_BACKUP, "Open Hand") and not self.same_skill.get():
                if self._skill(name)[1] == 0:
                    notes.append(f"{name}: skill 0 - this warrior has never trained it (tick the box above to assume "
                                 "the primary's skill level).")
        self.gear_note.config(text="\n".join(notes))
        self._armor_blocked = any(n.startswith("BLOCKED") for n in notes)

    # ------------------------------------------------------------------ strategy editing
    def _cur_list(self):
        return self.sets[self.set_var.get()]

    def _show_set(self):
        name = self.set_var.get()
        if name == "Challenge":
            self.set_note.config(text="(in effect for challenges)" if self.chal_on.get()
                                 else "(NOT used: challenge strategies are switched off)")
        else:
            self.set_note.config(text="(in effect for challenges)" if not (self.chal_on.get() and self.sets["Challenge"])
                                 else "(overridden by the challenge set while that is enabled)")
        self._refresh_rows()

    def _refresh_rows(self, select=None):
        self.st_tree.delete(*self.st_tree.get_children())
        for i, s in enumerate(self._cur_list()):
            self.st_tree.insert("", "end", iid=str(i), values=(i + 1, s.get("trigger"), s.get("style"),
                                                               s.get("activity"), s.get("aim_point"),
                                                               s.get("defense_point")))
        if select is not None and 0 <= select < len(self._cur_list()):
            self.st_tree.selection_set(str(select))
        self._refresh_row_choices()

    def _sel(self):
        s = self.st_tree.selection()
        return int(s[0]) if s else None

    def _row_to_editor(self):
        i = self._sel()
        if i is None:
            return
        s = self._cur_list()[i]
        self.e_vars["trigger"].set(s.get("trigger") or "")
        self.e_vars["style"].set(s.get("style") or "")
        self.e_vars["act"].set(str(s.get("activity", 5)))
        self.e_vars["aim"].set(s.get("aim_point") or "None")
        self.e_vars["defense"].set(s.get("defense_point") or "None")

    def _editor_row(self):
        v = self.e_vars
        if not (v["trigger"].get() and v["style"].get()):
            messagebox.showinfo("Strategy row", "Choose a trigger and a style.")
            return None
        return {"trigger": v["trigger"].get(), "style": v["style"].get(), "activity": int(v["act"].get() or 5),
                "aim_point": v["aim"].get() or "None", "defense_point": v["defense"].get() or "None"}

    @staticmethod
    def _is_default(row):
        return str(row.get("trigger", "")).startswith("Always")

    def _row_limit_error(self, lst, new_row, replacing=None):
        """Why `new_row` cannot go into `lst` (as a new row, or replacing row index `replacing`); "" if it can.
        The client's table is 5 numbered rows plus one default row, so: at most 6 rows, at most 5 numbered rows,
        and exactly one default ("Always") row."""
        others = [x for k, x in enumerate(lst) if k != replacing]
        if replacing is None and len(lst) >= MAX_ROWS:
            return ("A strategy table holds at most 6 rows: 5 numbered rows plus the default \"Always\" row. "
                    "Delete a row first.")
        if self._is_default(new_row):
            if any(self._is_default(x) for x in others):
                return "This set already has a default \"Always\" row, and a table can only have one."
        else:
            if sum(1 for x in others if not self._is_default(x)) >= MAX_NUMBERED:
                return "A strategy table holds at most 5 numbered rows (plus the default row)."
            if replacing is not None and self._is_default(lst[replacing]) and not any(
                    self._is_default(x) for x in others):
                return "The default row has to keep an \"Always\" trigger."
        return ""

    def _row_update(self):
        i = self._sel()
        r = self._editor_row()
        if i is None or not r:
            return
        lst = self._cur_list()
        err = self._row_limit_error(lst, r, replacing=i)
        if err:
            messagebox.showinfo("Strategy row", err)
            return
        lst[i] = r
        self._refresh_rows(i)

    def _row_add(self):
        r = self._editor_row()
        if not r:
            return
        lst = self._cur_list()
        err = self._row_limit_error(lst, r)
        if err:
            messagebox.showinfo("Strategy row", err)
            return
        i = self._sel()
        di = self._default_row_idx(lst)
        if self._is_default(r):
            pos = len(lst)                                   # the default row is always last
        else:
            pos = (i + 1) if i is not None else (di if di is not None else len(lst))
            if di is not None:
                pos = min(pos, di)                           # never below the default row
        lst.insert(pos, r)
        self._refresh_rows(pos)

    def _row_delete(self):
        i = self._sel()
        if i is None:
            return
        lst = self._cur_list()
        if self._is_default(lst[i]) and len(lst) > 1:
            messagebox.showinfo("Strategy row", "The default \"Always\" row can't be deleted while other rows exist. "
                                                "Edit it instead.")
            return
        del lst[i]
        self._refresh_rows(min(i, len(lst) - 1))

    def _row_move(self, d):
        i = self._sel()
        lst = self._cur_list()
        if i is None or not (0 <= i + d < len(lst)):
            return
        if self._is_default(lst[i]) or self._is_default(lst[i + d]):
            messagebox.showinfo("Strategy row", "The default \"Always\" row always stays last. Rows above it can be "
                                                "reordered.")
            return
        lst[i], lst[i + d] = lst[i + d], lst[i]
        self._refresh_rows(i + d)

    # ------------------------------------------------------------------ saved builds
    def _build_saved_page(self):
        page = ttk.Frame(self.res_nb, padding=(0, 10, 0, 0))
        self.sv_page = page
        self.res_nb.insert(2, page, text="Saved builds")
        top = ttk.Frame(page)
        top.pack(fill="x")
        ttk.Label(top, text="Show").pack(side="left")
        self.sv_scope = tk.StringVar(value=SV_SCOPES[0])
        cb = ttk.Combobox(top, textvariable=self.sv_scope, values=SV_SCOPES, state="readonly", width=22)
        cf_help.tip(cb, "Which saved builds to list: this warrior's, this team's, or everyone's.")
        cb.pack(side="left", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: self._refresh_builds())
        for key, text, fn in (("save", "Save current loadout...", self.save_build),
                              ("load", "Load into editor", self.load_build),
                              ("loadcmp", "Load and compare", lambda: self.load_build(True)),
                              ("edit", "Edit name / note...", self.edit_build), ("del", "Delete", self.delete_build)):
            cf_help.tip(ttk.Button(top, text=text, command=fn), BUILD_TIPS[key]).pack(side="left", padx=(8, 0))
        ttk.Label(page, text="A build is the gear and strategy tables in the editors. Save one after a Compare to keep "
                  "its result with it. Loading a build puts it in the editors; it never changes the game. "
                  "Example: you find that a spear and Aggressive style beats your current set-up. Press Save build, "
                  "name it 'Spear aggressive', and later load it onto any other warrior with Load into editor.",
                  style="Hint.TLabel", wraplength=1200, justify="left").pack(fill="x", anchor="w", pady=(6, 6))
        wrap = ttk.Frame(page)
        wrap.pack(fill="both", expand=True)
        cols = (("name", "Build", 170, "w"), ("war", "Warrior", 120, "w"), ("gear", "Gear", 280, "w"),
                ("strat", "Strategy", 220, "w"), ("res", "Compare result", 150, "center"),
                ("saved", "Saved", 110, "center"), ("note", "Note", 200, "w"))
        self.sv_tree = ttk.Treeview(wrap, columns=[c[0] for c in cols], show="headings", height=6, selectmode="browse")
        for k, h, w, a in cols:
            self.sv_tree.heading(k, text=h, anchor=a)
            self.sv_tree.column(k, width=w, anchor=a, stretch=(k == "note"))
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.sv_tree.yview)
        self.sv_tree.configure(yscrollcommand=sb.set)
        self.sv_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        theme.tag_rows(self.sv_tree)
        self.sv_tree.bind("<<TreeviewSelect>>", lambda e: self._show_build_detail())
        self.sv_tree.bind("<Double-1>", lambda e: self.load_build())
        self.sv_detail = ttk.Label(page, text="", style="Hint.TLabel", wraplength=1200, justify="left")
        self.sv_detail.pack(fill="x", anchor="w", pady=(8, 0))

    def _scope_key(self):
        return {SV_SCOPES[0]: "warrior", SV_SCOPES[1]: "team"}.get(self.sv_scope.get(), "all")

    def _refresh_builds(self):
        if not hasattr(self, "sv_tree"):
            return
        keep = self.sv_tree.selection()
        self.sv_tree.delete(*self.sv_tree.get_children())
        tid = (self.team or {}).get("team_id")
        wname = (self.base or {}).get("name")
        for b in cf_builds.mine(self.builds, self.arena, tid, wname, self._scope_key()):
            r = b.get("result")
            tag = "good" if r and r["delta"] >= 5 else ("bad" if r and r["delta"] <= -5 else "")
            self.sv_tree.insert("", "end", iid=b["id"], tags=(tag,), values=(
                b["name"], b.get("warrior", ""), cf_builds.gear_text(b), cf_builds.strat_text(b),
                cf_builds.result_text(b), b.get("saved", ""), b.get("note", "")))
        if keep and self.sv_tree.exists(keep[0]):
            self.sv_tree.selection_set(keep[0])
        self._show_build_detail()

    def _sel_build(self):
        s = self.sv_tree.selection()
        return next((b for b in self.builds if b["id"] == s[0]), None) if s else None

    def _show_build_detail(self):
        b = self._sel_build()
        self.sv_detail.config(text=cf_builds.detail_text(b) if b else "")

    def _snapshot_build(self):
        return {"gear": {k: v.get() for k, (v, _) in self.gear.items()}, "sets": copy.deepcopy(self.sets),
                "chal_on": self.chal_on.get(), "same_skill": self.same_skill.get()}

    def _scope_text(self):
        i = self.opp_cb.current()
        if i > 0 and i - 1 < len(self.scope):
            return "vs " + (self.scope[i - 1]["warrior"].get("name") or "?")
        m = self.mgr_var.get()
        return f"{len(self.scope)} opponents in range" + ("" if m == ALL_MGRS else f", {m} only")

    def _persist_builds(self):
        err = cf_builds.save(self.builds)
        if err:
            messagebox.showerror("Saved builds", err)

    def save_build(self):
        """Save the loadout now in the editors, with the Compare result if one was run on exactly this loadout."""
        if not self.base:
            messagebox.showinfo("Save build", "Select a warrior first.")
            return
        mod, err = self.build_modified()
        if err:
            messagebox.showerror("Save build", err)
            return
        snap = self._snapshot_build()
        g = snap["gear"]
        default = f'{g["primary"]} / {g["armor"]}'
        result = None
        lc = self.last_cmp
        if lc and lc.get("fp") == cf_builds.fingerprint(snap):
            result = {k: lc[k] for k in ("orig", "mod", "delta", "noise", "opps", "sims", "scope", "complete", "when")}
        hint = ("The latest Compare result will be saved with it." if result else
                "No Compare has been run on this exact loadout, so no result is stored.")
        dlg = BuildDialog(self, "Save build", default, "", hint)
        if not dlg.result:
            return
        name, note = dlg.result
        tid = self.team["team_id"]
        same = next((b for b in self.builds if b.get("arena") == self.arena and b.get("team_id") == tid
                     and b.get("warrior") == self.base.get("name") and b["name"].lower() == name.lower()), None)
        rec = cf_builds.new_record(name, note, self.arena, tid, self.base.get("name"), snap, result)
        if same:
            if not messagebox.askyesno("Save build", f'"{same["name"]}" already exists for this warrior. Replace it?'):
                return
            rec["id"] = same["id"]
            self.builds[self.builds.index(same)] = rec
        else:
            self.builds.append(rec)
        self._persist_builds()
        self.sv_scope.set(SV_SCOPES[0])
        self._refresh_builds()
        self.sv_tree.selection_set(rec["id"])
        self.info.config(text=f'Saved build "{rec["name"]}".')

    def _apply_build(self, b):
        """Put a saved build into the editors (for the warrior now selected)."""
        for k, (v, cb) in self.gear.items():
            val = b["gear"].get(k)
            if val is None:
                continue
            vals = list(cb["values"])
            if val not in vals:
                cb["values"] = vals + [val]
            v.set(val)
        self.sets = {"Standard": copy.deepcopy(b["sets"].get("Standard") or []),
                     "Challenge": copy.deepcopy(b["sets"].get("Challenge") or [])}
        self.chal_on.set(bool(b.get("chal_on")))
        self.same_skill.set(bool(b.get("same_skill")))
        self.set_var.set("Challenge" if (self.chal_on.get() and self.sets["Challenge"]) else "Standard")
        self._show_set()
        self._select_default_grid_row()
        self._gear_changed()

    def load_build(self, compare=False):
        b = self._sel_build()
        if not b:
            messagebox.showinfo("Saved builds", "Select a build in the list first.")
            return
        if not self.base:
            messagebox.showinfo("Saved builds", "Select a warrior first.")
            return
        if self.run_thread and self.run_thread.is_alive():
            messagebox.showinfo("Saved builds", "Wait for the current run to finish, or press Cancel.")
            return
        self._apply_build(b)
        other = b.get("warrior") != self.base.get("name")
        self.info.config(text=f'Loaded build "{b["name"]}"' + (f' (saved for {b.get("warrior")})' if other else "")
                         + f' into {self.base.get("name")}\'s editors.' + ("  " + self.gear_note.cget("text")
                                                                          if self.gear_note.cget("text") else ""))
        if compare:
            self.compare()
        else:
            self.res_nb.select(self.ld_page)

    def edit_build(self):
        b = self._sel_build()
        if not b:
            messagebox.showinfo("Saved builds", "Select a build in the list first.")
            return
        dlg = BuildDialog(self, "Edit build", b["name"], b.get("note", ""), "")
        if not dlg.result:
            return
        b["name"], b["note"] = dlg.result
        self._persist_builds()
        self._refresh_builds()

    def delete_build(self):
        b = self._sel_build()
        if not b:
            messagebox.showinfo("Saved builds", "Select a build in the list first.")
            return
        if not messagebox.askyesno("Delete build", f'Delete "{b["name"]}"? This cannot be undone.'):
            return
        self.builds = [x for x in self.builds if x["id"] != b["id"]]
        self._persist_builds()
        self._refresh_builds()

    # ------------------------------------------------------------------ export as a client strategy template
    def template_dict(self, name, set_name=None):
        """The editors as a Bloodspire client strategy template: (dict, error). The client's table is 5 numbered
        rows plus one default row, always saved last as "Always (Default Loop)"."""
        set_name = set_name or self.set_var.get()
        rows = self.sets.get(set_name) or []
        if not rows:
            return None, f"The {set_name} strategy set is empty, so there is nothing to export."
        defaults = [r for r in rows if self._is_default(r)]
        numbered = [r for r in rows if not self._is_default(r)]
        if len(defaults) != 1:
            return None, (f'The {set_name} set needs exactly one default "Always" row (it has {len(defaults)}).')
        if len(numbered) > MAX_NUMBERED:
            return None, (f"The {set_name} set has {len(numbered)} numbered rows. A client template holds at most 5 "
                          "plus the default row. Delete some rows first.")

        def clean(r, trigger=None):
            try:
                act = int(r.get("activity", 5))
            except (TypeError, ValueError):
                act = 5
            return {"trigger": trigger or r.get("trigger"), "style": r.get("style") or "Strike", "activity": act,
                    "aim_point": r.get("aim_point") or "None", "defense_point": r.get("defense_point") or "None"}

        g = {k: v.get() for k, (v, _) in self.gear.items()}
        strategies = [clean(r) for r in numbered] + [clean(defaults[0], DEFAULT_TRIGGER)]
        return {"name": name, "armor": g["armor"] or "None", "helm": g["helm"] or "None",
                "primary_weapon": g["primary"] or "Open Hand", "secondary_weapon": g["secondary"] or "Open Hand",
                "backup_weapon": "None" if g["backup"] in (NO_BACKUP, "") else g["backup"],
                "strategies": strategies}, ""

    def export_template(self):
        """Save the gear and the strategy set shown in the editors as a client strategy template (.json)."""
        if not self.base:
            messagebox.showinfo("Export template", "Select a warrior first.")
            return
        set_name = self.set_var.get()
        tpl, err = self.template_dict("", set_name)
        if err:
            messagebox.showerror("Export template", err)
            return
        if self._armor_blocked and not messagebox.askyesno(
                "Export template", "This warrior is too weak to wear the armor or helm in the editor (see the red "
                                   "note). The client may not accept it. Export anyway?"):
            return
        start = self.app.templates_var.get().strip()
        default = f'{self.base.get("name")} {self.base.get("race")}'.strip()
        fn = filedialog.asksaveasfilename(
            title=f"Export {set_name} strategy as a client template", defaultextension=".json",
            filetypes=[("Strategy template", "*.json")], initialdir=start if os.path.isdir(start) else None,
            initialfile=default + ".json")
        if not fn:
            return
        tpl["name"] = os.path.splitext(os.path.basename(fn))[0]
        try:
            tmp = fn + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(tpl, f, indent=2, ensure_ascii=False)
            os.replace(tmp, fn)
        except OSError as e:
            messagebox.showerror("Export template", f"Could not save the file: {e}")
            return
        self.app.templates_var.set(os.path.dirname(os.path.abspath(fn)))
        self.app.save_now()
        rows = len(tpl["strategies"])
        self.info.config(text=f'Exported "{tpl["name"]}" ({rows} rows, {set_name} set).')
        messagebox.showinfo("Export template", f'Saved "{tpl["name"]}" ({rows} strategy rows, {set_name} set, with '
                            f'gear).\n\nIn the client: Templates > {tpl["name"]} > Apply.'
                            + ("\n\nThis is the Challenge set; apply it with the client's challenge-strategy switch on."
                               if set_name == "Challenge" else ""))

    # ------------------------------------------------------------------ build the modified warrior
    def build_modified(self):
        """Returns (warrior dict, error string)."""
        m = copy.deepcopy(self.base)
        g = {k: v.get() for k, (v, _) in self.gear.items()}
        if self._armor_blocked:
            return None, "This warrior is too weak to wear that armor/helm (see the red note)."
        m["armor"], m["helm"] = g["armor"], g["helm"]
        m["primary_weapon"], m["secondary_weapon"] = g["primary"], g["secondary"]
        m["backup_weapon"] = None if g["backup"] == NO_BACKUP else g["backup"]
        std, chal = self.sets["Standard"], self.sets["Challenge"]
        for name, lst in (("Standard", std), ("Challenge", chal)):
            if lst and not any(str(s.get("trigger", "")).startswith("Always") for s in lst):
                return None, f'The {name} strategy set needs an "Always" row (the default).'
            if len(lst) > MAX_ROWS:
                return None, (f"The {name} strategy set has {len(lst)} rows. The game allows 6 "
                              "(5 numbered rows plus the default row). Delete some rows on the Loadout tab.")
        if not std:
            return None, "The Standard strategy set is empty."
        m["strategies"] = copy.deepcopy(std)
        m["challenge_strategies"] = copy.deepcopy(chal)
        m["challenge_strategy_enabled"] = bool(self.chal_on.get() and chal)
        if self.same_skill.get():
            _, lvl = self._skill(self._orig_gear()["primary"])
            og = self._orig_gear()
            for k in ("primary", "secondary", "backup"):
                if g[k] != og[k] and g[k] not in (NO_BACKUP, "Open Hand"):
                    key, cur = self._skill(g[k])
                    if key:
                        m.setdefault("skills", {})[key] = max(cur, lvl)
        return m, ""

    # ------------------------------------------------------------------ compare
    def compare(self):
        if not self.app.W or not self.base:
            messagebox.showinfo("Pick a warrior", "Select a team and warrior first.")
            return
        if self.run_thread and self.run_thread.is_alive():
            return
        mod, err = self.build_modified()
        if err:
            messagebox.showerror("Loadout", err)
            return
        self.mod = mod
        i = self.opp_cb.current()
        self.entries = list(self.scope) if i <= 0 else [self.scope[i - 1]]
        self._cmp_fp = cf_builds.fingerprint(self._snapshot_build())
        self._cmp_scope = self._scope_text()
        if not self.entries:
            messagebox.showinfo("No opponents", "Nobody to simulate against with this selection.")
            return
        n, salt = self.app.sims(), self.app.salt()
        self._cmp_n = n
        tasks = []
        for idx, e in enumerate(self.entries):
            for tag, me in (("b", self.base), ("m", mod)):
                tasks.append((core.simulate, {"key": (tag, idx), "me": me, "opp": e["warrior"], "n": n,
                                              "arena": self.arena, "salt": salt}))
        self.base_res, self.mod_res = {}, {}
        self.mode = "compare"
        self.prog.config(maximum=len(tasks), value=0)
        self.status.config(text=f"0 / {len(tasks)}")
        self.go_btn.config(state="disabled")
        self.cancel_btn.config(state="normal")
        self.tree.delete(*self.tree.get_children())
        self.res_nb.select(self.cmp_page)
        self._start(tasks, "Comparing")

    def _start(self, tasks, verb, start=0):
        """Launch a worker thread for this run. Each run has its own queue, so a run that was abandoned
        (Stop & refresh) can never feed results into the next one."""
        run = {"stop": False, "ex": None, "q": queue.Queue()}
        self.run = run
        self.cancel.clear()
        th = threading.Thread(target=self._worker, daemon=True, args=(
            tasks, self.app.workers(), self.app.engine_var.get().strip(), run))
        run["thread"] = th
        self.run_thread = th
        th.start()
        self._begin_progress(len(tasks) + start, verb, start)
        self.after(100, self._poll, run)

    def _worker(self, tasks, workers, engine_dir, run):
        q = run["q"]
        ex = None
        try:
            ex = ProcessPoolExecutor(max_workers=workers, initializer=core._init_worker, initargs=(engine_dir,))
            run["ex"] = ex
            futs = [ex.submit(fn, t) for fn, t in tasks]
            for f in as_completed(futs):
                if run["stop"] or self.cancel.is_set():
                    q.put(("cancelled", None))
                    return
                q.put(("row", f.result()))
            q.put(("done", None))
        except Exception as e:
            q.put(("error", f"{type(e).__name__}: {e}"))
        finally:
            if ex is not None:
                try:
                    ex.shutdown(wait=not (run["stop"] or self.cancel.is_set()), cancel_futures=True)
                except Exception:
                    pass

    def _hard_stop(self):
        """Abandon the current run right now: kill the worker processes and re-enable the buttons."""
        run = getattr(self, "run", None)
        self.cancel.set()
        if run:
            run["stop"] = True
            ex = run.get("ex")
            if ex is not None:
                for pr in list((getattr(ex, "_processes", None) or {}).values()):
                    try:
                        pr.kill()
                    except Exception:
                        pass
                try:
                    ex.shutdown(wait=False, cancel_futures=True)
                except Exception:
                    pass
        self.run = None
        self.run_thread = None
        if getattr(self, "_pg", None):
            self._end_progress()
        self.go_btn.config(state="normal")
        self.sw_btn.config(state="normal", text="Run auto-sweep")
        self.sw_resume_btn.config(state="normal")
        self.cancel_btn.config(state="disabled")

    def _snapshot_editor(self):
        return {"arena": self.arena, "team_id": (self.team or {}).get("team_id"),
                "warrior": (self.base or {}).get("name"),
                "gear": {k: v.get() for k, (v, cb) in self.gear.items()},
                "sets": copy.deepcopy(self.sets), "chal_on": self.chal_on.get(), "set": self.set_var.get(),
                "grid_row": self.grid_row_cb.current(), "grid_trig": self.grid_trig_var.get(),
                "mgr": self.mgr_var.get(),
                "opp": (self.scope[self.opp_cb.current() - 1]["warrior"].get("name")
                        if self.opp_cb.current() > 0 and self.opp_cb.current() - 1 < len(self.scope) else None)}

    def _restore_editor(self, snap):
        if not snap or not self.base or self.base.get("name") != snap["warrior"]:
            return False
        if snap["mgr"] in list(self.mgr_cb["values"]):
            self.mgr_var.set(snap["mgr"])
            self._scope_changed()
        if snap["opp"]:
            for i, e in enumerate(self.scope):
                if e["warrior"].get("name") == snap["opp"]:
                    self.opp_cb.current(i + 1)
                    self.sw_opp_cb.current(i + 1)
                    self._pick_opp_label()
                    break
        for k, (v, cb) in self.gear.items():
            val = snap["gear"][k]
            if val not in list(cb["values"]):
                cb["values"] = list(cb["values"]) + [val]
            v.set(val)
        self.sets = copy.deepcopy(snap["sets"])
        self.chal_on.set(snap["chal_on"])
        self.set_var.set(snap["set"])
        self._show_set()
        self.grid_trig_var.set(snap["grid_trig"])
        if 0 <= snap["grid_row"] < len(self.grid_row_cb["values"]):
            self.grid_row_cb.current(snap["grid_row"])
        self._gear_changed()
        return True

    def refresh_data(self):
        """Stop whatever is running (even if it is hung), re-read the saves folder, and put the editors back
        exactly as they were. Finished sweep results are kept so 'Resume sweep' can carry on."""
        snap = self._snapshot_editor() if self.base else None
        self._hard_stop()
        self.app.reload()
        kept = self._restore_editor(snap)
        if getattr(self, "sw_res", None):
            self._render_sweep()
        done = len(getattr(self, "sw_res", {}) or {})
        tot = len(getattr(self, "sw_variants", []) or []) + 1
        msg = "Stopped and refreshed the saves data."
        if kept:
            msg += " Your loadout edits were kept."
        if done and getattr(self, "sw_variants", None):
            msg += f" {done} of {tot} sweep builds are saved - click 'Resume sweep' to finish the rest."
        self.info.config(text=msg)
        self.status.config(text="Refreshed.")

    def _poll(self, run):
        if run is not self.run:
            return
        finished = False
        try:
            while True:
                kind, val = run["q"].get_nowait()
                if kind == "row":
                    if self.mode == "sweep":
                        vi = val["key"][1]
                        per = val["per"]
                        self.sw_res[vi] = {"wins": sum(r["wins"] for r in per), "n": sum(r["n"] for r in per),
                                           "err": next((r["error"] for r in per if r["error"]), "")}
                        self.prog["value"] = len(self.sw_res)
                    else:
                        tag, idx = val["key"]
                        (self.base_res if tag == "b" else self.mod_res)[idx] = val
                        self.prog["value"] = len(self.base_res) + len(self.mod_res)
                elif kind in ("done", "cancelled"):
                    finished = True
                elif kind == "error":
                    finished = True
                    messagebox.showerror("Simulation failed", val)
        except queue.Empty:
            pass
        if self.mode == "sweep":
            self._render_sweep()
        else:
            self._render()
        if finished or not run["thread"].is_alive():
            self.go_btn.config(state="normal")
            self.sw_btn.config(state="normal", text="Run auto-sweep")
            self.sw_resume_btn.config(state="normal")
            self.cancel_btn.config(state="disabled")
            self._end_progress()
            return
        self.after(150, self._poll, run)

    @staticmethod
    def _pct(w, n):
        return f"{w}/{n}  {100.0 * w / n:.0f}%" if n else "-"

    def _tier_rank(self, e):
        order = self.app.W.TIER_ORDER
        return order.index(e["tier"]) if e["tier"] in order else 99

    def _render(self):
        done = [i for i in range(len(self.entries)) if i in self.base_res and i in self.mod_res]
        self.tree.delete(*self.tree.get_children())
        rows = []
        bw = bn = mw = mn = 0
        for i in done:
            b, m = self.base_res[i], self.mod_res[i]
            bw += b["wins"]
            bn += b["n"]
            mw += m["wins"]
            mn += m["n"]
            bp = 100.0 * b["wins"] / b["n"] if b["n"] else 0.0
            mp = 100.0 * m["wins"] / m["n"] if m["n"] else 0.0
            rows.append({"i": i, "b": b, "m": m, "bp": bp, "mp": mp, "d": mp - bp, "e": self.entries[i]})
        key = {
            "Change (best first)": lambda r: (-r["d"], -r["mp"]),
            "Manager": lambda r: ((r["e"]["team"]["manager_name"] or "").lower(), -r["d"]),
            "Tier": lambda r: (self._tier_rank(r["e"]), -r["d"]),
            "Original win %": lambda r: (-r["bp"], -r["d"]),
            "Modified win %": lambda r: (-r["mp"], -r["d"]),
            "Opponent name": lambda r: ((r["e"]["warrior"].get("name") or "").lower(),),
        }.get(self.sort_var.get(), lambda r: (-r["d"],))
        rows.sort(key=key, reverse=self.rev_var.get())
        for r in rows:
            e, d = r["e"], r["d"]
            self.tree.insert("", "end", iid=str(r["i"]), tags=("up" if d >= 5 else ("down" if d <= -5 else ""),),
                             values=(e["warrior"].get("name"), e["warrior"].get("race", "?"),
                                     f'{e["warrior"].get("wins", 0)}-{e["warrior"].get("losses", 0)}-'
                                     f'{e["warrior"].get("kills", 0)}', e["team"]["team_name"],
                                     e["team"]["manager_name"], e["tier"].title(), self._pct(r["b"]["wins"], r["b"]["n"]),
                                     self._pct(r["m"]["wins"], r["m"]["n"]), f"{d:+.0f} pts"))
        if not bn or not mn:
            return
        pb, pm = bw / bn, mw / mn
        diff = 100.0 * (pm - pb)
        self.summary.config(text=f'{self.base.get("name")}: original {100 * pb:.1f}% ({bw}/{bn})  ->  modified '
                                 f'{100 * pm:.1f}% ({mw}/{mn})   change {diff:+.1f} points   '
                                 f'[{len(done)} opponent(s)]')
        se = 100.0 * math.sqrt(pb * (1 - pb) / bn + pm * (1 - pm) / mn)
        self.last_cmp = {"fp": getattr(self, "_cmp_fp", None), "orig": 100 * pb, "mod": 100 * pm, "delta": diff,
                         "noise": 1.96 * se, "opps": len(done), "sims": getattr(self, "_cmp_n", 0),
                         "scope": getattr(self, "_cmp_scope", ""), "complete": len(done) == len(self.entries),
                         "when": time.strftime("%Y-%m-%d %H:%M")}
        if abs(diff) < 1.96 * se:
            self.verdict.config(text=f"Within simulation noise (about +/-{1.96 * se:.1f} points at 95%). "
                                     "Raise sims per matchup to tell them apart.")
        else:
            self.verdict.config(text=("Likely a real improvement" if diff > 0 else "Likely worse than the original")
                                + f" (noise margin about +/-{1.96 * se:.1f} points at 95%).")

    # ------------------------------------------------------------------ grid target (row to optimize)
    def _eff_name(self):
        return "Challenge" if (self.chal_on.get() and self.sets["Challenge"]) else "Standard"

    def _refresh_row_choices(self):
        if not hasattr(self, "grid_row_cb"):
            return
        lst = self.sets[self._eff_name()]
        di = self._default_row_idx(lst)
        labels = [f'Row {i + 1}: {r.get("trigger")} - {r.get("style")} @ {r.get("activity")}'
                  + ("   [default]" if i == di else "") for i, r in enumerate(lst)]
        labels.append(NEW_ROW)
        prev = self.grid_row_cb.current()
        self.grid_row_cb["values"] = labels
        self.grid_row_cb.current(prev if 0 <= prev < len(labels) else (di if di is not None else 0))

    def _select_default_grid_row(self):
        lst = self.sets[self._eff_name()]
        di = self._default_row_idx(lst)
        self._refresh_row_choices()
        if di is not None:
            self.grid_row_cb.current(di)

    def _grid_target(self):
        """('row', index) of the effective strategy set, or ('new', trigger). None if invalid."""
        lst = self.sets[self._eff_name()]
        i = self.grid_row_cb.current()
        if 0 <= i < len(lst):
            return ("row", i)
        trig = self.grid_trig_var.get()
        return ("new", trig) if trig else None

    def _grid_target_text(self):
        t = self._grid_target()
        lst = self.sets[self._eff_name()]
        if not t:
            return ""
        if t[0] == "row":
            return f'row {t[1] + 1} ("{lst[t[1]].get("trigger")}")'
        return f'a new row with trigger "{t[1]}"'

    # ------------------------------------------------------------------ progress display
    def _begin_progress(self, total, verb, start=0):
        self._pg = {"total": total, "verb": verb, "t0": time.time(), "tick": 0, "cancelled": False,
                    "start": start, "last": start, "last_t": time.time()}
        self.sw_prog.config(maximum=total, value=start)
        self._tick(self.run)

    def _cancel(self):
        self.cancel.set()
        if getattr(self, "_pg", None):
            self._pg["cancelled"] = True

    @staticmethod
    def _mmss(sec):
        sec = int(max(0, sec))
        return f"{sec // 60}:{sec % 60:02d}"

    def _progress_text(self):
        g = self._pg
        done = int(self.prog["value"])
        total = g["total"]
        now = time.time()
        el = now - g["t0"]
        if done != g["last"]:
            g["last"], g["last_t"] = done, now
        spin = "|/-\\"[g["tick"] % 4]
        if g["cancelled"]:
            return f"{spin} Cancelling - finishing the builds already running... (use Stop & refresh if it hangs)"
        fresh = done - g["start"]
        if fresh <= 0:
            txt = f"{spin} {g['verb']}... starting workers ({self._mmss(el)} elapsed)"
        else:
            eta = el / fresh * (total - done)
            txt = (f"{spin} {g['verb']}: {done} / {total} builds  ({100 * done // total}%)   "
                   f"elapsed {self._mmss(el)}   about {self._mmss(eta)} left")
        idle = now - g["last_t"]
        if idle > 30:
            txt += f"   no new result for {self._mmss(idle)} - if stuck, click Stop & refresh data"
        return txt

    def _tick(self, run):
        """Runs every 250 ms while a run is active so the display visibly moves even between results."""
        g = getattr(self, "_pg", None)
        if not g or run is not self.run or not run["thread"].is_alive():
            return
        g["tick"] += 1
        self.sw_prog["value"] = self.prog["value"]
        txt = self._progress_text()
        self.sw_stat.config(text=txt)
        self.status.config(text=txt.split("   ")[0])
        self.after(250, self._tick, run)

    def _end_progress(self):
        g = getattr(self, "_pg", None)
        if not g:
            return
        el = self._mmss(time.time() - g["t0"])
        done = int(self.prog["value"])
        msg = (f"Cancelled after {done} / {g['total']} builds ({el})." if self.cancel.is_set()
               else f"Done: {done} / {g['total']} builds in {el}.")
        self.sw_prog["value"] = self.prog["value"]
        self.sw_stat.config(text=msg)
        self.status.config(text=msg)
        self._pg = None

    # ------------------------------------------------------------------ auto-sweep
    def _effective_key(self, m):
        if m.get("challenge_strategy_enabled") and m.get("challenge_strategies"):
            return "challenge_strategies"
        return "strategies"

    @staticmethod
    def _default_row_idx(lst):
        idx = [i for i, r in enumerate(lst) if str(r.get("trigger", "")).startswith("Always")]
        return idx[-1] if idx else None

    def _skill_label(self, w, assume):
        key, lvl = self._skill(w)
        if not key or w == "Open Hand":
            return w
        return f"{w} (skill {max(lvl, assume) if assume is not None else lvl})"

    def _variants(self, cats, mod):
        """[(category, option label, warrior dict, (category, value))] - one change at a time on top of `mod`."""
        import armor as A
        import strategy as S
        out = []
        assume = self._skill(self._orig_gear()["primary"])[1] if self.same_skill.get() else None
        is_dwarf = mod.get("race") == "Dwarf"
        strength = mod.get("strength", 10)

        def add(cat, label, m, val):
            out.append((cat, label, m, (cat, val)))

        for cat, field, pool in (("Armor", "armor", self.armors), ("Helm", "helm", self.helms)):
            if cat not in cats:
                continue
            for a in pool:
                if a != mod.get(field) and A.can_wear_armor(a, strength, is_dwarf)[0]:
                    m = copy.deepcopy(mod)
                    m[field] = a
                    add(cat, a, m, a)
        for cat, field, pool in (("Primary weapon", "primary_weapon", self.w_primary),
                                 ("Off-hand", "secondary_weapon", self.w_off)):
            if cat not in cats:
                continue
            for w in pool:
                if w == mod.get(field):
                    continue
                m = copy.deepcopy(mod)
                m[field] = w
                if assume is not None and w != "Open Hand":
                    key, cur = self._skill(w)
                    if key:
                        m.setdefault("skills", {})[key] = max(cur, assume)
                add(cat, self._skill_label(w, assume), m, w)
        ek = self._effective_key(mod)
        di = self._default_row_idx(mod.get(ek) or [])
        if GRID in cats:
            tgt = self._grid_target()
            for st in S.STYLE_PROPERTIES:
                for act in range(10):
                    m = copy.deepcopy(mod)
                    rows = m[ek]
                    if tgt[0] == "row":
                        rows[tgt[1]]["style"], rows[tgt[1]]["activity"] = st, act
                    else:
                        rows.insert(di if di is not None else len(rows),
                                    {"trigger": tgt[1], "style": st, "activity": act, "aim_point": "None",
                                     "defense_point": "None"})
                    add(GRID, f"{st} @ {act}", m, (st, act, tgt))
        if di is not None:
            cur = mod[ek][di]
            if "Default style" in cats:
                for st in S.STYLE_PROPERTIES:
                    if st != cur.get("style"):
                        m = copy.deepcopy(mod)
                        m[ek][di]["style"] = st
                        add("Default style", st, m, st)
            if "Default activity" in cats:
                for act in range(10):
                    if act != cur.get("activity"):
                        m = copy.deepcopy(mod)
                        m[ek][di]["activity"] = act
                        add("Default activity", f'{cur.get("style")} @ {act}', m, act)
        return out

    def sweep(self, resume=False):
        if not self.app.W or not self.base:
            messagebox.showinfo("Pick a warrior", "Select a team and warrior first.")
            return
        if self.run_thread and self.run_thread.is_alive():
            return
        cats = {c for c, v in self.sw_cats.items() if v.get()}
        if not cats:
            messagebox.showinfo("Auto-sweep", "Tick at least one category to try.")
            return
        mod, err = self.build_modified()
        if err:
            messagebox.showerror("Loadout", err)
            return
        i = self.opp_cb.current()
        self.entries = list(self.scope) if i <= 0 else [self.scope[i - 1]]
        if not self.entries:
            messagebox.showinfo("No opponents", "Nobody to simulate against with this selection.")
            return
        if GRID in cats:
            tgt = self._grid_target()
            if tgt is None or (tgt[0] == "row" and tgt[1] >= len(mod[self._effective_key(mod)])):
                messagebox.showinfo("Auto-sweep", "Choose which strategy row (or a trigger for a new row) the "
                                                  "style/activity grid should optimize.")
                return
            if tgt[0] == "new" and len(mod[self._effective_key(mod)]) >= MAX_ROWS:
                messagebox.showinfo("Auto-sweep", "That strategy table already has 6 rows, so there is no room for a "
                                                  "new row. Pick an existing row to optimize, or delete a row first.")
                return
            self.sw_target_desc = self._grid_target_text()
        variants = self._variants(cats, mod)
        if not variants:
            messagebox.showinfo("Auto-sweep", "No alternative options for those categories.")
            return
        self._pick_opp_label()
        opps = [e["warrior"] for e in self.entries]
        if resume:
            ctx = getattr(self, "_sw_ctx", None)
            if not ctx or not getattr(self, "sw_variants", None):
                messagebox.showinfo("Resume sweep", "There is no earlier sweep to resume. Run the auto-sweep first.")
                return
            n, salt = ctx["n"], ctx["salt"]
            if self._sweep_sig(variants, opps, n, salt) != ctx["sig"]:
                messagebox.showinfo("Resume sweep", "The warrior, loadout, categories or opponents are not the same "
                                    "as the sweep being resumed (or the saves changed), so the old results cannot be "
                                    "mixed in. Run a fresh auto-sweep instead.")
                return
            self.sw_variants = variants
            missing = [vi for vi in range(-1, len(variants)) if vi not in self.sw_res]
            if not missing:
                messagebox.showinfo("Resume sweep", "That sweep is already complete.")
                return
            self._launch_sweep(missing)
            return
        n, salt = min(self.app.sims(), SWEEP_MAX_SIMS), self.app.salt()
        total = (len(variants) + 1) * len(self.entries) * n
        if total > 150000 and not messagebox.askyesno(
                "Large sweep", f"{len(variants)} options x {len(self.entries)} opponent(s) x {n} sims = {total:,} fights. "
                               "This can take a few minutes (you can cancel). Continue?"):
            return
        self._sw_ctx = {"n": n, "salt": salt, "opps": opps, "sig": self._sweep_sig(variants, opps, n, salt)}
        self.sw_variants = variants
        self.sw_res = {}
        self.sw_tree.delete(*self.sw_tree.get_children())
        self.sw_sum.config(text="")
        self._launch_sweep(list(range(-1, len(variants))))

    def _sweep_sig(self, variants, opps, n, salt):
        return json.dumps([self.base, [v[2] for v in variants], opps, n, salt, self.arena], sort_keys=True,
                          default=str)

    def _launch_sweep(self, which):
        c = self._sw_ctx
        tasks = []
        for vi in which:
            me = self.base if vi < 0 else self.sw_variants[vi][2]
            tasks.append((core.simulate_many, {"key": ("s", vi), "me": me, "opps": c["opps"], "n": c["n"],
                                               "arena": self.arena, "salt": c["salt"]}))
        total = len(self.sw_variants) + 1
        have = len(self.sw_res)
        self.mode = "sweep"
        self.prog.config(maximum=total, value=have)
        self.status.config(text=f"{have} / {total} builds")
        self.go_btn.config(state="disabled")
        self.sw_btn.config(state="disabled", text="Sweeping...")
        self.sw_resume_btn.config(state="disabled")
        self.cancel_btn.config(state="normal")
        self.res_nb.select(self.sw_page)
        self._start(tasks, "Sweeping" if not have else "Resuming sweep", start=have)

    def _render_sweep(self):
        base = self.sw_res.get(-1)
        self.sw_tree.delete(*self.sw_tree.get_children())
        if not base or not base["n"]:
            return
        bp = 100.0 * base["wins"] / base["n"]
        self.sw_tree.insert("", "end", iid="ref", tags=("ref",), values=(
            "-", "Original build (reference)", f'{base["wins"]}/{base["n"]}', f"{bp:.1f}%", "-"))
        flt = self.sw_filter.get()
        rows = []
        for vi, r in self.sw_res.items():
            if vi < 0 or not r["n"]:
                continue
            cat, label, _, _ = self.sw_variants[vi]
            if flt != "All" and cat != flt:
                continue
            p = 100.0 * r["wins"] / r["n"]
            rows.append({"vi": vi, "cat": cat, "label": label, "w": r["wins"], "n": r["n"], "p": p, "d": p - bp,
                         "err": r["err"]})
        mode = self.sw_sort.get()
        if mode.startswith("Category"):
            rows.sort(key=lambda r: (SWEEP_CATS.index(r["cat"]), -r["p"]))
        elif mode.startswith("Win"):
            rows.sort(key=lambda r: (-r["p"], r["cat"]))
        else:
            rows.sort(key=lambda r: (-r["d"], r["cat"]))
        for r in rows:
            self.sw_tree.insert("", "end", iid=str(r["vi"]),
                                tags=("up" if r["d"] >= 3 else ("down" if r["d"] <= -3 else ""),),
                                values=(r["cat"], r["label"] + (" [sim error]" if r["err"] else ""),
                                        f'{r["w"]}/{r["n"]}', f'{r["p"]:.1f}%', f'{r["d"]:+.1f} pts'))
        self._render_grid(bp)
        allr = [(vi, 100.0 * r["wins"] / r["n"]) for vi, r in self.sw_res.items() if vi >= 0 and r["n"]]
        if allr:
            vi, p = max(allr, key=lambda t: t[1])
            n = self.sw_res[vi]["n"]
            se = 196.0 * math.sqrt((bp / 100) * (1 - bp / 100) / base["n"] + (p / 100) * (1 - p / 100) / n)
            cat, label, _, _ = self.sw_variants[vi]
            self.sw_sum.config(text=f"Best: {cat} - {label}: {p:.1f}% ({p - bp:+.1f} pts, noise about +/-{se:.1f})")

    def _render_grid(self, bp):
        import strategy as S
        cells = {}
        for vi, r in self.sw_res.items():
            if vi < 0 or not r["n"]:
                continue
            cat, _, _, (_, val) = self.sw_variants[vi]
            if cat == GRID:
                cells[(val[0], val[1])] = (vi, 100.0 * r["wins"] / r["n"])
        for w in self.grid_box.winfo_children():
            w.destroy()
        self._grid_cells = cells
        if not cells:
            return
        best = max(cells, key=lambda k: cells[k][1])
        self._grid_title_text = (
            f'Win % by style (rows) and activity (columns) for {getattr(self, "sw_target_desc", "")}.  '
            f'Original build: {bp:.1f}%.  Best: {best[0]} @ {best[1]} = {cells[best][1]:.0f}%.  '
            f'Red is a bad matchup (30% or less), yellow is neutral (50%), green is a good matchup (70% or more). Click a cell to load it into the strategy editor.')
        self.grid_title.config(text=self._grid_title_text)
        self._draw_grid(self.grid_box, cells)

    def _draw_grid(self, box, cells):
        import strategy as S
        best = max(cells, key=lambda k: cells[k][1])
        tk.Label(box, text="Style / Activity", font="CFBold", fg=theme.DUST, width=18, anchor="w").grid(row=0, column=0)
        for act in range(10):
            tk.Label(box, text=str(act), font="CFBold", fg=theme.DUST, width=6).grid(row=0, column=act + 1, padx=1, pady=1)
        for ri, st in enumerate(S.STYLE_PROPERTIES, 1):
            tk.Label(box, text=st, anchor="w", width=18).grid(row=ri, column=0, pady=1)
            for act in range(10):
                hit = cells.get((st, act))
                if not hit:
                    continue
                vi, p = hit
                col, fg = theme.heat(p)
                is_best = (st, act) == best
                lab = tk.Label(box, text=f"{p:.0f}" + ("*" if is_best else ""), width=6, bg=col, fg=fg, relief="flat",
                               bd=0, cursor="hand2", font="CFBold" if is_best else "CFBody",
                               highlightthickness=2 if is_best else 0, highlightbackground=theme.BONE,
                               highlightcolor=theme.BONE)
                lab.grid(row=ri, column=act + 1, padx=1, pady=1)
                lab.bind("<Button-1>", lambda e, v=vi: self._apply_variant(v))

    def pop_grid(self):
        cells = getattr(self, "_grid_cells", None)
        if not cells:
            messagebox.showinfo("Style grid", "Run an auto-sweep with 'Style/activity grid' ticked first.")
            return
        win = tk.Toplevel(self)
        win.title("Style grid - click a cell to load it into the strategy editor")
        win.geometry("980x640")
        ttk.Label(win, text=self._grid_title_text, wraplength=940, justify="left",
                  font="CFBold").pack(fill="x", padx=8, pady=6)
        holder = ttk.Frame(win)
        holder.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        cv = tk.Canvas(holder, highlightthickness=0)
        vs = ttk.Scrollbar(holder, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=vs.set)
        hs = ttk.Scrollbar(holder, orient="horizontal", command=cv.xview)
        cv.configure(xscrollcommand=hs.set)
        vs.pack(side="right", fill="y")
        hs.pack(side="bottom", fill="x")
        cv.pack(side="left", fill="both", expand=True)
        box = ttk.Frame(cv)
        cv.create_window((0, 0), window=box, anchor="nw")
        box.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        win.bind("<MouseWheel>", lambda e: cv.yview_scroll(-1 * (e.delta // 120), "units"))
        self._draw_grid(box, cells)

    def sw_apply(self):
        sel = self.sw_tree.selection()
        if not sel or sel[0] == "ref":
            messagebox.showinfo("Apply", "Select a sweep result first.")
            return
        self._apply_variant(int(sel[0]))

    def _apply_variant(self, vi):
        cat, label, _, (c, val) = self.sw_variants[vi]
        gk = {"Armor": "armor", "Helm": "helm", "Primary weapon": "primary", "Off-hand": "secondary"}.get(cat)
        if gk:
            v, cb = self.gear[gk]
            if val not in list(cb["values"]):
                cb["values"] = list(cb["values"]) + [val]
            v.set(val)
            self._gear_changed()
        else:
            key = self._eff_name()
            lst = self.sets[key]
            di = self._default_row_idx(lst)
            if cat == GRID:
                st, act, tgt = val
                if tgt[0] == "row":
                    if tgt[1] >= len(lst):
                        return
                    lst[tgt[1]]["style"], lst[tgt[1]]["activity"] = st, act
                else:
                    ex = next((r for r in lst if r.get("trigger") == tgt[1]), None)
                    if ex:
                        ex["style"], ex["activity"] = st, act
                    elif len(lst) >= MAX_ROWS:
                        messagebox.showinfo("Strategy row", "That strategy table already has 6 rows, so the new row "
                                                            "can't be added. Delete a row first.")
                        return
                    else:
                        lst.insert(di if di is not None else len(lst),
                                   {"trigger": tgt[1], "style": st, "activity": act, "aim_point": "None",
                                    "defense_point": "None"})
            else:
                if di is None:
                    return
                lst[di]["style" if cat == "Default style" else "activity"] = val
            self.set_var.set(key)
            self._show_set()
        self.info.config(text=f"Applied {cat}: {label}. Click Compare vs original to see the combined build.")

    def view_fight(self):
        sel = self.tree.selection()
        if not sel or not self.mod:
            messagebox.showinfo("Pick a row", "Run Compare, then select an opponent row.")
            return
        self.warrior = self.mod               # FightWindow reads .warrior, .arena and .app from its tab
        self.app.FightWindow(self, self.entries[int(sel[0])])
