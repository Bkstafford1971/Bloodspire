"""Team Planner tab: one challenge plan for every warrior a manager has in an arena, with no two warriors
sent at the same target.

How it works
  1. For every warrior in the plan, build the legal challenge pool (same rules as the arena tabs).
  2. Quick screen: simulate every warrior against its whole pool with a few fights per matchup.
  3. Finalists: re-simulate each warrior's best few opponents with the full "sims per matchup".
  4. Assign: pick one target per warrior so the total value is as high as possible and each target is used
     once (an assignment problem, solved exactly with the Hungarian method).
  5. You can lock a warrior to a different target, or sit one out; the plan is re-solved instantly with no
     new simulation.

The arena tabs are untouched: single-warrior scans and single-opponent simulations work exactly as before.
"""
import csv
import math
import os
import queue
import threading
import time
import tkinter as tk
from concurrent.futures import ProcessPoolExecutor, as_completed
from tkinter import filedialog, messagebox, ttk

import cf_core as core
import cf_help
import cf_pick
import cf_theme as theme

DEF_MIN_PCT = 50          # a warrior sits out rather than take a target it is not likely to beat
DEF_SCREEN_SIMS = 10      # quick-screen fights per matchup
DEF_FINALISTS = 12        # opponents per warrior that get the full number of sims
DEATH_WEIGHT = 0.5        # when deaths count against a target: 10% chance of dying costs 5 points
SCREEN_CHUNK = 10         # opponents per quick-screen task
BONUS = 1.0               # makes any allowed target beat "sit out" in the solver
BIG = 1e9
XP_PENALTY = 0.03         # 'prefer' mode: each fight past the allowed experience gap costs 3 points
DEF_GAP_LOW = 4           # allowed difference in fights between my warrior and a target, lower tiers
DEF_GAP_HIGH = 8          # the same for upper tiers (Veterans and above)
XP_MODES = ("Off", "Prefer", "Require")
REPEAT_PEN = 0.08         # 'prefer' rotation: challenging the same opponent as last turn costs 8 points
DEF_ROT_TURNS = 1         # how many past turns count as "recently challenged"


# =============================================================================== pure logic (no UI)
def fights_of(w):
    """Fights a warrior has had (wins + losses; the saved total if that is higher)."""
    wl = int(w.get("wins", 0) or 0) + int(w.get("losses", 0) or 0)
    return max(wl, int(w.get("total_fights", 0) or 0))


def is_untested(w):
    """A 0-0-0 record."""
    return fights_of(w) == 0 and int(w.get("kills", 0) or 0) == 0


def allowed_gap(W, tier, low, high):
    """Fights of difference tolerated for a warrior of this tier: wider for Veterans and above."""
    try:
        upper = W.TIER_ORDER.index(tier) <= W.TIER_ORDER.index(W.TIER_VETERANS)
    except Exception:
        upper = False
    return high if upper else low


def recent_targets(team, warrior, lookback):
    """Identities (team_id, name) of everyone this warrior challenged in the last `lookback` turns, read from its
    saved fight_history. The reference turn is the team's last_turn_ran (else the warrior's newest history turn)."""
    hist = [h for h in (warrior.get("fight_history") or []) if isinstance(h, dict)]
    if lookback <= 0 or not hist:
        return set()
    ref = int(team.get("last_turn_ran", 0) or 0)
    if not ref:
        ref = max(int(h.get("turn", 0) or 0) for h in hist)
    out = set()
    for h in hist:
        if h.get("fight_type") != "challenge":
            continue
        if int(h.get("turn", 0) or 0) > ref - lookback:
            out.add((h.get("opponent_team_id"), h.get("opponent_name") or ""))
    return out


def wid_of(team, warrior):
    """Identity of one of my warriors."""
    return (team["team_id"], warrior.get("name") or "")


def tid_of(entry):
    """Identity of a target."""
    return (entry["team"]["team_id"], entry["warrior"].get("name") or "")


def cand_value(c, weighted=False, penalize=False):
    """Score of one (warrior, target) pairing: win rate, optionally times the accept chance, optionally minus a
    penalty for the chance of dying. A tiny kill bonus breaks ties."""
    n = max(1, c["n"])
    v = c["wins"] / n
    if weighted:
        v *= c["accept"] / 100.0
    if penalize:
        v -= DEATH_WEIGHT * c["deaths"] / n
    # ties (very common among strong warriors) go to the opponent more likely to accept, then to more kills
    v -= c.get("xpen", 0.0) * c.get("excess", 0)       # experience-gap preference (set by the planner)
    if c.get("repeat"):
        v -= c.get("rpen", 0.0)                         # same opponent as a recent turn (set by the planner)
    return v + 1e-3 * c["accept"] / 100.0 + 1e-4 * c["kills"] / n


def hungarian_min(cost):
    """Minimum-cost assignment for an n x m matrix with n <= m. Returns, for each row, its column."""
    n = len(cost)
    if n == 0:
        return []
    m = len(cost[0])
    inf = float("inf")
    u = [0.0] * (n + 1)
    v = [0.0] * (m + 1)
    p = [0] * (m + 1)
    way = [0] * (m + 1)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [inf] * (m + 1)
        used = [False] * (m + 1)
        while True:
            used[j0] = True
            i0, delta, j1 = p[j0], inf, 0
            row = cost[i0 - 1]
            for j in range(1, m + 1):
                if not used[j]:
                    cur = row[j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j], way[j] = cur, j0
                    if minv[j] < delta:
                        delta, j1 = minv[j], j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    ans = [-1] * n
    for j in range(1, m + 1):
        if p[j]:
            ans[p[j] - 1] = j - 1
    return ans


def solve(cands, min_pct=0.0, locks=None, weighted=False, penalize=False):
    """Choose one target per warrior, each target at most once, maximising the total value.

    cands: {wid: [cand, ...]}, each cand a dict with tid, wins, n, kills, deaths, accept (the value is worked out here).
    locks: {wid: tid} forces that pairing, {wid: None} makes that warrior sit out.
    Returns {wid: cand or None}. Only targets whose win % is at least `min_pct` are considered."""
    locks = locks or {}
    out = {}
    taken = set()
    for wid, tid in locks.items():
        if wid not in cands:
            continue
        if tid is None:
            out[wid] = None
            continue
        c = next((x for x in cands[wid] if x["tid"] == tid), None)
        if c is not None:
            out[wid] = c
            taken.add(tid)
    free = [w for w in cands if w not in out]
    allowed = {}
    for w in free:
        allowed[w] = [c for c in cands[w] if c["tid"] not in taken and 100.0 * c["wins"] / max(1, c["n"]) >= min_pct]
    cols = sorted({c["tid"] for w in free for c in allowed[w]})
    index = {t: j for j, t in enumerate(cols)}
    n = len(free)
    if n:
        cost = [[BIG] * len(cols) + [0.0] * n for _ in range(n)]
        for i, w in enumerate(free):
            for c in allowed[w]:
                cost[i][index[c["tid"]]] = -(cand_value(c, weighted, penalize) + BONUS)
        pick = hungarian_min(cost)
        for i, w in enumerate(free):
            j = pick[i]
            if 0 <= j < len(cols):
                tid = cols[j]
                out[w] = next(c for c in allowed[w] if c["tid"] == tid)
            else:
                out[w] = None
    return out


def double_booked(cands, min_pct=0.0, weighted=False, penalize=False):
    """If every warrior simply took its own best target, how many targets would be claimed by two or more?"""
    claims = {}
    for w, lst in cands.items():
        ok = [c for c in lst if 100.0 * c["wins"] / max(1, c["n"]) >= min_pct]
        if ok:
            b = max(ok, key=lambda c: cand_value(c, weighted, penalize))
            claims.setdefault(b["tid"], []).append(w)
    return sum(1 for v in claims.values() if len(v) > 1)


def chunks(seq, n):
    n = max(1, n)
    for i in range(0, len(seq), n):
        yield i, seq[i:i + n]


def rank_key(r):
    """Order opponents by how well one warrior did against them: win rate, then kills, then fewest deaths.
    (The caller appends the accept chance as a last tie-break.)"""
    n = max(1, r["n"])
    return (-r["wins"] / n, -r["kills"] / n, r["deaths"] / n)


def to_cand(entry, res):
    return {"tid": tid_of(entry), "entry": entry, "wins": res["wins"], "n": res["n"], "kills": res["kills"],
            "deaths": res["deaths"], "avg_min": res["avg_min"], "error": res.get("error", ""),
            "accept": entry["accept_pct"], "avoids": entry.get("avoids") or []}


def gather(W, data, arena, mgr_teams, picked, include_champion, skip_avoiders, excluded=None, skip_untested=False):
    """Warriors in the plan and each one's legal pool. picked: set of wid. Returns [(wid, team, warrior, [entries])]."""
    out = []
    for t in mgr_teams:
        for w in t["warriors"]:
            wid = wid_of(t, w)
            if wid not in picked:
                continue
            pool, _ = core.build_pool(W, data, arena, t, w, include_champion=include_champion)
            if skip_avoiders:
                pool = [e for e in pool if not e["avoids"]]
            if excluded:
                pool = [e for e in pool if (e["team"]["manager_name"] or "").lower() not in excluded]
            if skip_untested and not is_untested(w):
                pool = [e for e in pool if not is_untested(e["warrior"])]
            out.append((wid, t, w, pool))
    return out


def estimate_fights(pools, n_full, n_screen, finalists):
    """(screen fights, finalist fights, used_screen). The screen is skipped for small pools or low sims."""
    scr = fin = 0
    use_screen = n_full > n_screen
    for _, _, _, pool in pools:
        if use_screen and len(pool) > finalists:
            scr += len(pool) * n_screen
            fin += finalists * n_full
        else:
            fin += len(pool) * n_full
    return scr, fin, use_screen


# =============================================================================== the tab
class PlanTab(ttk.Frame):
    def __init__(self, app):
        super().__init__(app.nb, padding=12)
        self.app = app
        self.arena = "normal"
        self.teams, self.mgr_labels, self.mgr_groups = [], [], []
        self.mteams = []
        self.members = []                 # [(wid, team, warrior)] for the chosen manager
        self.picked = set()
        self.cands = {}                   # wid -> [cand] (after leaving out excluded managers)
        self.cands_all = {}               # wid -> [cand] exactly as simulated
        saved = (getattr(app, "_s", {}) or {}).get("planner_exclude", [])
        self.excl_names = [str(n) for n in saved] if isinstance(saved, list) else []
        self._cfg = getattr(app, "_s", {}) or {}
        self.plan = {}                    # wid -> cand or None
        self.locks = {}
        self.info = {}
        self.q = queue.Queue()
        self.run = None
        self.cancel = threading.Event()
        self._build()

    # ------------------------------------------------------------------ layout
    def _build(self):
        # ---- row 1: who to plan for, and the go button
        top = ttk.Frame(self)
        top.pack(fill="x")
        self.arena_var, self.mgr_var = tk.StringVar(value=core.ARENA_LABEL["normal"]), tk.StringVar()
        ttk.Label(top, text="Arena").pack(side="left")
        self.arena_cb = ttk.Combobox(top, textvariable=self.arena_var, state="readonly", width=14,
                                     values=[core.ARENA_LABEL[a] for a in core.ARENAS])
        self.arena_cb.pack(side="left", padx=(6, 18))
        cf_help.tip(self.arena_cb, cf_help.TIPS["plan_arena"])
        self.arena_cb.bind("<<ComboboxSelected>>", lambda e: self._arena_changed())
        ttk.Label(top, text="Manager").pack(side="left")
        self.mgr_cb = ttk.Combobox(top, textvariable=self.mgr_var, state="readonly", width=28)
        self.mgr_cb.pack(side="left", padx=(6, 18))
        cf_help.tip(self.mgr_cb, cf_help.TIPS["plan_mgr"])
        self.mgr_cb.bind("<<ComboboxSelected>>", lambda e: self._manager_changed())
        cf_pick.type_ahead(self.mgr_cb)
        ttk.Label(top, text="Sims per matchup").pack(side="left")
        sims_sp = ttk.Spinbox(top, from_=1, to=2000, textvariable=self.app.sims_var, width=6)
        sims_sp.pack(side="left", padx=(6, 18))
        cf_help.tip(sims_sp, cf_help.TIPS["plan_sims"])
        self.go_btn = ttk.Button(top, text="Build plan", command=self.start, style="Accent.TButton")
        self.go_btn.pack(side="left")
        cf_help.tip(self.go_btn, cf_help.TIPS["plan_build"])
        self.cancel_btn = ttk.Button(top, text="Cancel", command=self._cancel, state="disabled")
        self.cancel_btn.pack(side="left", padx=(6, 0))
        cf_help.tip(self.cancel_btn, cf_help.TIPS["plan_cancel"])
        self.opt_btn = ttk.Button(top, text="Options  ▾", command=self._toggle_options)
        self.opt_btn.pack(side="right")
        cf_help.tip(self.opt_btn, cf_help.TIPS["plan_opts"])
        self.prog = ttk.Progressbar(top, length=160, mode="determinate")
        self.prog.pack(side="right", padx=(0, 12))
        self.status = ttk.Label(top, text="", style="Hint.TLabel")
        self.status.pack(side="right", padx=10)

        # ---- options (hidden until asked for)
        start_min = (getattr(self.app, "_s", {}) or {}).get("planner_min_pct", DEF_MIN_PCT)
        try:
            start_min = int(max(0, min(100, float(start_min))))
        except Exception:
            start_min = DEF_MIN_PCT
        self.min_var = tk.StringVar(value=str(start_min))
        self.min_var.trace_add("write", lambda *_: self._remember_min())
        self.skip_new_var = tk.BooleanVar(value=bool(self._cfg.get("planner_skip_new", True)))
        mode = self._cfg.get("planner_xp_mode", "Prefer")
        self.xp_mode_var = tk.StringVar(value=mode if mode in XP_MODES else "Prefer")
        self.gap_low_var = tk.StringVar(value=str(self._cfg.get("planner_gap_low", DEF_GAP_LOW)))
        self.gap_high_var = tk.StringVar(value=str(self._cfg.get("planner_gap_high", DEF_GAP_HIGH)))
        rmode = self._cfg.get("planner_rot_mode", "Prefer")
        self.rot_mode_var = tk.StringVar(value=rmode if rmode in XP_MODES else "Prefer")
        self.rot_turns_var = tk.StringVar(value=str(self._cfg.get("planner_rot_turns", DEF_ROT_TURNS)))
        for v in (self.skip_new_var, self.xp_mode_var, self.gap_low_var, self.gap_high_var, self.rot_mode_var,
                  self.rot_turns_var):
            v.trace_add("write", lambda *_: self._remember_rules())
        self.scr_var = tk.StringVar(value=str(DEF_SCREEN_SIMS))
        self.fin_var = tk.StringVar(value=str(DEF_FINALISTS))
        self.champ_var = tk.BooleanVar(value=True)
        self.avoid_var = tk.BooleanVar(value=True)
        self.acc_var = tk.BooleanVar(value=False)
        self.death_var = tk.BooleanVar(value=False)
        self.opt_frame = ttk.LabelFrame(self, text="Options", padding=10)
        a = ttk.Frame(self.opt_frame)
        a.pack(fill="x")
        ttk.Label(a, text="Minimum win %").pack(side="left")
        sp = ttk.Spinbox(a, from_=0, to=100, textvariable=self.min_var, width=4, command=self._resolve)
        sp.pack(side="left", padx=(6, 8))
        cf_help.tip(sp, cf_help.TIPS["opt_min"])
        sp.bind("<Return>", lambda e: self._resolve())
        sp.bind("<FocusOut>", lambda e: self._resolve())
        ttk.Label(a, text="(a warrior sits out rather than take a worse fight)", style="Hint.TLabel").pack(
            side="left", padx=(0, 20))
        cf_help.tip(ttk.Checkbutton(a, text="Weigh by accept chance", variable=self.acc_var, command=self._resolve),
                    cf_help.TIPS["opt_acc"]).pack(side="left", padx=(0, 16))
        cf_help.tip(ttk.Checkbutton(a, text="Count my deaths against a target", variable=self.death_var,
                                    command=self._resolve), cf_help.TIPS["opt_death"]).pack(side="left")
        b = ttk.Frame(self.opt_frame)
        b.pack(fill="x", pady=(8, 0))
        cf_help.tip(ttk.Checkbutton(b, text="Include champion", variable=self.champ_var),
                    cf_help.TIPS["opt_champ"]).pack(side="left", padx=(0, 16))
        cf_help.tip(ttk.Checkbutton(b, text="Skip opponents who avoid me", variable=self.avoid_var),
                    cf_help.TIPS["opt_avoid"]).pack(side="left", padx=(0, 24))
        ttk.Label(b, text="Quick-screen sims").pack(side="left")
        cf_help.tip(ttk.Spinbox(b, from_=1, to=200, textvariable=self.scr_var, width=4),
                    cf_help.TIPS["opt_screen"]).pack(side="left", padx=(6, 14))
        ttk.Label(b, text="Finalists per warrior").pack(side="left")
        cf_help.tip(ttk.Spinbox(b, from_=1, to=100, textvariable=self.fin_var, width=4),
                    cf_help.TIPS["opt_final"]).pack(side="left", padx=(6, 8))
        ttk.Label(b, text="(every opponent is screened; the best finalists get the full sims)",
                  style="Hint.TLabel").pack(side="left")

        c = ttk.Frame(self.opt_frame)
        c.pack(fill="x", pady=(8, 0))
        ttk.Label(c, text="Leave out managers").pack(side="left")
        self.excl_var = tk.StringVar()
        ex_e = ttk.Entry(c, textvariable=self.excl_var, width=52, state="readonly")
        ex_e.pack(side="left", padx=(6, 8))
        cf_help.tip(ex_e, cf_help.TIPS["opt_excl"])
        cf_help.tip(ttk.Button(c, text="Choose...", command=self.choose_excluded), cf_help.TIPS["opt_excl_pick"]).pack(
            side="left")
        cf_help.tip(ttk.Button(c, text="Clear", command=lambda: self._set_excluded([])), cf_help.TIPS["opt_excl_clear"]).pack(
            side="left", padx=6)
        ttk.Label(c, text="(nobody from these managers' teams is picked as a target)", style="Hint.TLabel").pack(
            side="left")
        self._excl_refresh_text()
        d = ttk.Frame(self.opt_frame)
        d.pack(fill="x", pady=(8, 0))
        cf_help.tip(ttk.Checkbutton(d, text="Skip 0-0-0 opponents", variable=self.skip_new_var, command=self._resolve),
                    cf_help.TIPS["opt_skipnew"]).pack(side="left", padx=(0, 20))
        ttk.Label(d, text="Match experience").pack(side="left")
        mcb = ttk.Combobox(d, textvariable=self.xp_mode_var, values=XP_MODES, state="readonly", width=8)
        mcb.pack(side="left", padx=(6, 14))
        mcb.bind("<<ComboboxSelected>>", lambda e: self._resolve())
        cf_help.tip(mcb, cf_help.TIPS["opt_xp"])
        ttk.Label(d, text="Gap, lower tiers").pack(side="left")
        for var, key in ((self.gap_low_var, "opt_gap_low"),):
            g = ttk.Spinbox(d, from_=0, to=99, textvariable=var, width=3, command=self._resolve)
            g.pack(side="left", padx=(6, 14))
            g.bind("<Return>", lambda e: self._resolve())
            g.bind("<FocusOut>", lambda e: self._resolve())
            cf_help.tip(g, cf_help.TIPS[key])
        ttk.Label(d, text="upper tiers").pack(side="left")
        g2 = ttk.Spinbox(d, from_=0, to=99, textvariable=self.gap_high_var, width=3, command=self._resolve)
        g2.pack(side="left", padx=(6, 8))
        g2.bind("<Return>", lambda e: self._resolve())
        g2.bind("<FocusOut>", lambda e: self._resolve())
        cf_help.tip(g2, cf_help.TIPS["opt_gap_high"])
        ttk.Label(d, text="fights (upper = Veterans and above)", style="Hint.TLabel").pack(side="left")

        e = ttk.Frame(self.opt_frame)
        e.pack(fill="x", pady=(8, 0))
        ttk.Label(e, text="Rotate opponents").pack(side="left")
        rcb = ttk.Combobox(e, textvariable=self.rot_mode_var, values=XP_MODES, state="readonly", width=8)
        rcb.pack(side="left", padx=(6, 14))
        rcb.bind("<<ComboboxSelected>>", lambda ev: self._resolve())
        cf_help.tip(rcb, cf_help.TIPS["opt_rot"])
        ttk.Label(e, text="Look back").pack(side="left")
        rsp = ttk.Spinbox(e, from_=1, to=10, textvariable=self.rot_turns_var, width=3, command=self._resolve)
        rsp.pack(side="left", padx=(6, 6))
        rsp.bind("<Return>", lambda ev: self._resolve())
        rsp.bind("<FocusOut>", lambda ev: self._resolve())
        cf_help.tip(rsp, cf_help.TIPS["opt_rot_turns"])
        ttk.Label(e, text="turn(s)  (avoid challenging the same opponent again; needs fresh server data)",
                  style="Hint.TLabel").pack(side="left")

        # ---- headline
        head = ttk.Frame(self)
        head.pack(fill="x", pady=(12, 0))
        self.summary = ttk.Label(head, text="Pick a manager, then press Build plan. (Instructions are in the tab below.)", style="Big.TLabel",
                                 wraplength=900, justify="left")
        self.summary.pack(side="left", anchor="w")
        self.export_btn = ttk.Button(head, text="Save as .csv", command=self.export_csv, state="disabled")
        self.export_btn.pack(side="right")
        cf_help.tip(self.export_btn, cf_help.TIPS["plan_csv"])
        cf_help.tip(ttk.Button(head, text="Save as .txt", command=self.save_txt), cf_help.TIPS["plan_txt"]).pack(
            side="right", padx=6)
        cf_help.tip(ttk.Button(head, text="Copy turn sheet", command=self.copy_sheet), cf_help.TIPS["plan_copy"]).pack(
            side="right")
        cf_help.tip(ttk.Button(head, text="Open in single view", command=self.open_single),
                    cf_help.TIPS["plan_open"]).pack(side="right")
        self.note = ttk.Label(self, text="", style="Hint.TLabel", wraplength=1250, justify="left")
        self.note.pack(fill="x", anchor="w", pady=(2, 4))
        self.wline = ttk.Label(self, text="", wraplength=1250, justify="left")
        self.wline.pack(fill="x", anchor="w", pady=(0, 8))

        # ---- the plan itself: one row per warrior
        cols = (("war", "Warrior", 125, "w"), ("team", "Team", 105, "w"), ("tgt", "Challenge", 135, "w"),
                ("race", "Race", 80, "w"), ("rec", "Record", 78, "center"), ("tteam", "Their team (manager)", 230, "w"),
                ("pct", "Win %", 52, "e"), ("acc", "Accept", 56, "e"), ("notes", "Notes", 240, "w"))
        self.pcols = [c[0] for c in cols]
        pw = ttk.PanedWindow(self, orient="vertical")
        pw.pack(fill="both", expand=True)
        upper = ttk.Frame(pw)
        pw.add(upper, weight=4)
        self.tree = ttk.Treeview(upper, columns=self.pcols, show="headings", selectmode="browse", height=10)
        for k, h, w, a in cols:
            self.tree.heading(k, text=h, anchor=a)
            self.tree.column(k, width=w, anchor=a, stretch=(k in ("notes", "tteam")))
        sb = ttk.Scrollbar(upper, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        theme.tag_rows(self.tree)
        self.tree.tag_configure("out", foreground=theme.DUST)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._show_alts())
        self.tree.bind("<Double-1>", lambda e: self.open_single())

        # ---- below: two tabs, one job each
        self.low = ttk.Notebook(pw, style="Sub.TNotebook")
        pw.add(self.low, weight=2)
        alt = ttk.Frame(self.low, padding=(0, 8, 0, 0))
        self.low.add(alt, text="Change a pick")
        ab = ttk.Frame(alt)
        ab.pack(fill="x", pady=(0, 6))
        self.alt_title = ttk.Label(ab, text="Select a warrior above to see its other choices.", style="Hint.TLabel")
        self.alt_title.pack(side="left")
        cf_help.tip(ttk.Button(ab, text="Clear all locks", command=self.clear_locks), cf_help.TIPS["plan_clear"]).pack(
            side="right")
        cf_help.tip(ttk.Button(ab, text="Let the plan choose", command=self.unlock), cf_help.TIPS["plan_unlock"]).pack(
            side="right", padx=6)
        cf_help.tip(ttk.Button(ab, text="Sit this warrior out", command=self.sit_out), cf_help.TIPS["plan_sit"]).pack(
            side="right")
        cf_help.tip(ttk.Button(ab, text="Use this target", command=self.lock_selected), cf_help.TIPS["plan_use"]).pack(
            side="right", padx=6)
        acols = (("tgt", "Opponent", 135, "w"), ("race", "Race", 80, "w"), ("rec", "Record", 78, "center"),
                 ("team", "Team (manager)", 230, "w"), ("pct", "Win %", 52, "e"), ("acc", "Accept", 56, "e"),
                 ("deaths", "Deaths", 52, "e"), ("status", "Status", 170, "w"))
        awrap = ttk.Frame(alt)
        awrap.pack(fill="both", expand=True)
        self.atree = ttk.Treeview(awrap, columns=[c[0] for c in acols], show="headings", height=6,
                                  selectmode="browse")
        for k, h, w, a in acols:
            self.atree.heading(k, text=h, anchor=a)
            self.atree.column(k, width=w, anchor=a, stretch=(k in ("status", "team")))
        asb = ttk.Scrollbar(awrap, orient="vertical", command=self.atree.yview)
        self.atree.configure(yscrollcommand=asb.set)
        self.atree.pack(side="left", fill="both", expand=True)
        asb.pack(side="right", fill="y")
        theme.tag_rows(self.atree)
        self.atree.tag_configure("mine", foreground=theme.BRASS)
        self.atree.tag_configure("out", foreground=theme.DUST)
        self.atree.bind("<Double-1>", lambda e: self.lock_selected())

        who = ttk.Frame(self.low, padding=(0, 8, 0, 0))
        self.low.add(who, text="Who is in the plan")
        lb = ttk.Frame(who)
        lb.pack(fill="x", pady=(0, 6))
        ttk.Label(lb, text="Click the box on a row to include or leave out that warrior, then Build plan again.",
                  style="Hint.TLabel").pack(side="left")
        cf_help.tip(ttk.Button(lb, text="None", width=6, command=lambda: self._tick_all(False)),
                    cf_help.TIPS["plan_none"]).pack(side="right")
        cf_help.tip(ttk.Button(lb, text="All", width=6, command=lambda: self._tick_all(True)),
                    cf_help.TIPS["plan_all"]).pack(side="right", padx=6)
        wcols = (("in", "In", 40, "center"), ("name", "Warrior", 140, "w"), ("team", "Team", 130, "w"),
                 ("tier", "Tier", 80, "w"), ("rec", "Record", 80, "center"), ("pool", "Targets in range", 110, "e"))
        wwrap = ttk.Frame(who)
        wwrap.pack(fill="both", expand=True)
        self.wtree = ttk.Treeview(wwrap, columns=[c[0] for c in wcols], show="headings", height=6,
                                  selectmode="none")
        for k, h, w, a in wcols:
            self.wtree.heading(k, text=h, anchor=a)
            self.wtree.column(k, width=w, anchor=a)
        wsb = ttk.Scrollbar(wwrap, orient="vertical", command=self.wtree.yview)
        self.wtree.configure(yscrollcommand=wsb.set)
        self.wtree.pack(side="left", fill="both", expand=True)
        wsb.pack(side="right", fill="y")
        theme.tag_rows(self.wtree)
        self.wtree.bind("<Button-1>", self._toggle_click)

        self.help_page = cf_help.help_pane(self.low, cf_help.PLANNER_HELP)
        self.low.add(self.help_page, text="How to use this tab")
        self.low.select(self.help_page)          # new users see the instructions until the first plan is built
        self._seen_plan = False

    def _toggle_options(self):
        if self.opt_frame.winfo_ismapped():
            self.opt_frame.pack_forget()
            self.opt_btn.config(text="Options  ▾")
        else:
            self.opt_frame.pack(fill="x", pady=(10, 0), after=self.opt_btn.master)
            self.opt_btn.config(text="Options  ▴")

    # ------------------------------------------------------------------ data and pickers
    def reload(self):
        """Called by the app after the saves are (re)loaded."""
        self.clear_plan()
        self._arena_changed(keep=True)

    def _arena_changed(self, keep=False):
        lab = self.arena_var.get()
        self.arena = next((a for a in core.ARENAS if core.ARENA_LABEL[a] == lab), "normal")
        tab = self.app.tabs[self.arena]
        self.data = tab.data
        self.teams = list(getattr(tab, "teams", []) or [])
        self.mgr_labels, self.mgr_groups = cf_pick.manager_index(self.teams)
        self.mgr_cb["values"] = self.mgr_labels
        prev = self.mgr_var.get()
        want = prev if prev in self.mgr_labels else self._remembered()
        if self.mgr_labels:
            self.mgr_cb.current(self.mgr_labels.index(want) if want in self.mgr_labels else 0)
            self._manager_changed()
        else:
            self.mgr_cb.set("")
            self.members, self.mteams = [], []
            self._fill_members()
        if not keep:
            self.clear_plan()

    def _remembered(self):
        s = getattr(self.app, "_s", {}) or {}
        return s.get("planner_manager", "") if s.get("planner_arena", self.arena) == self.arena else ""

    def _manager_changed(self):
        i = self.mgr_cb.current()
        if i < 0:
            return
        self.mteams = self.mgr_groups[i]
        self.members = [(wid_of(t, w), t, w) for t in self.mteams for w in t["warriors"]]
        self.picked = {m[0] for m in self.members}
        self.clear_plan()
        self._fill_members()
        try:
            s = self.app._s
            s["planner_arena"], s["planner_manager"] = self.arena, self.mgr_var.get()
        except Exception:
            pass

    def _fill_members(self):
        W = self.app.W
        self.wtree.delete(*self.wtree.get_children())
        for wid, t, w in self.members:
            pool = ""
            if W:
                try:
                    ex = self._excluded()
                    pool = len([e for e in core.build_pool(W, self.data, self.arena, t, w,
                                                           include_champion=self.champ_var.get())[0]
                                if (e["team"]["manager_name"] or "").lower() not in ex])
                except Exception:
                    pool = "?"
            tier = core._tier(W, w).title() if W else ""
            self.wtree.insert("", "end", iid=self._iid(wid), values=(
                "[x]" if wid in self.picked else "[ ]", w.get("name"), t["team_name"], tier,
                f'{w.get("wins", 0)}-{w.get("losses", 0)}-{w.get("kills", 0)}', pool))
        n = len(self.members)
        self.summary.config(text=(f"{self.mgr_var.get().replace('  [AI]', '')}: {n} warrior(s) across "
                                  f"{len(self.mteams)} team(s). Press Build plan (leave warriors out on the \"Who is in the plan\" tab).") if n else
                            "No warriors with a living roster for this manager in this arena.")

    @staticmethod
    def _iid(wid):
        return f"{wid[0]}|{wid[1]}"

    def _wid_from_iid(self, iid):
        for wid, _, _ in self.members:
            if self._iid(wid) == iid:
                return wid
        return None

    def _warrior_line(self, wid):
        """Tier, recognition, record, presence and challenge-pool size for one of my warriors."""
        t, w = self._member(wid)
        if w is None:
            self.wline.config(text="")
            return
        W = self.app.W
        try:
            pool, _ = core.build_pool(W, self.data, self.arena, t, w, include_champion=self.champ_var.get())
            if self.avoid_var.get():
                pool = [e for e in pool if not e["avoids"]]
            n = f"{len(pool)} warrior(s)"
        except Exception:
            n = "unknown"
        self.wline.config(text=f'{w.get("name")} ({t["team_name"]}): {core._tier(W, w).title()} tier, '
                               f'REC {w.get("recognition", 0)}, {w.get("wins", 0)}-{w.get("losses", 0)}-{w.get("kills", 0)}, '
                               f'{w.get("total_fights", 0)} fights, PRE {w.get("presence", 0)}.   '
                               f'Challenge pool: {n} (own tier or one above, other managers only).')

    def _toggle_click(self, e):
        if self.wtree.identify_region(e.x, e.y) == "cell" and self.wtree.identify_column(e.x) != "#1":
            wid = self._wid_from_iid(self.wtree.identify_row(e.y))
            if wid is not None:
                self._warrior_line(wid)
            return
        if self.wtree.identify_region(e.x, e.y) != "cell" or self.wtree.identify_column(e.x) != "#1":
            return
        iid = self.wtree.identify_row(e.y)
        wid = self._wid_from_iid(iid)
        if wid is None:
            return
        self.picked.symmetric_difference_update({wid})
        self.wtree.set(iid, "in", "[x]" if wid in self.picked else "[ ]")
        return "break"

    def _tick_all(self, on):
        self.picked = {m[0] for m in self.members} if on else set()
        for wid, _, _ in self.members:
            self.wtree.set(self._iid(wid), "in", "[x]" if on else "[ ]")

    # ------------------------------------------------------------------ running
    def _ints(self):
        def g(var, d, lo, hi):
            try:
                return max(lo, min(hi, int(var.get())))
            except Exception:
                return d
        return (self.app.sims(), g(self.scr_var, DEF_SCREEN_SIMS, 1, 200), g(self.fin_var, DEF_FINALISTS, 1, 100))

    def _gaps(self):
        def one(v, d):
            try:
                return max(0, min(99, int(float(v.get()))))
            except Exception:
                return d
        return one(self.gap_low_var, DEF_GAP_LOW), one(self.gap_high_var, DEF_GAP_HIGH)

    def _rot_turns(self):
        try:
            return max(1, min(10, int(float(self.rot_turns_var.get()))))
        except Exception:
            return DEF_ROT_TURNS

    def _remember_rules(self):
        try:
            lo, hi = self._gaps()
            vals = {"planner_rot_mode": self.rot_mode_var.get(), "planner_rot_turns": self._rot_turns(),
                    "planner_skip_new": bool(self.skip_new_var.get()), "planner_xp_mode": self.xp_mode_var.get(),
                    "planner_gap_low": lo, "planner_gap_high": hi}
            if any(self.app._s.get(k) != v for k, v in vals.items()):
                self.app._s.update(vals)
                self.app.save_now()
        except Exception:
            pass

    def _remember_min(self):
        """Keep the minimum win % between sessions (only a valid 0-100 number is stored)."""
        try:
            v = float(self.min_var.get())
        except Exception:
            return
        if not 0 <= v <= 100:
            return
        try:
            v = int(v) if v == int(v) else v
            if self.app._s.get("planner_min_pct") != v:
                self.app._s["planner_min_pct"] = v
                self.app.save_now()
        except Exception:
            pass

    def _min_pct(self):
        try:
            return max(0.0, min(100.0, float(self.min_var.get())))
        except Exception:
            return float(DEF_MIN_PCT)

    # ------------------------------------------------------------------ managers left out
    def _excluded(self):
        return {n.lower() for n in self.excl_names}

    def _excl_refresh_text(self):
        self.excl_var.set(", ".join(self.excl_names) if self.excl_names else "(none)")

    def _filtered(self):
        """Candidates left after the rules that can change instantly: managers left out, 0-0-0 opponents, and the
        experience gap (which is also recorded on each candidate so the scoring can prefer a close match)."""
        ex = self._excluded()
        skip = self.skip_new_var.get()
        mode = self.xp_mode_var.get()
        rot = self.rot_mode_var.get()
        rturns = self._rot_turns()
        lo, hi = self._gaps()
        W = self.app.W
        out = {}
        for wid, lst in self.cands_all.items():
            t, w = self._member(wid)
            mine = fights_of(w) if w else 0
            my_new = bool(w) and is_untested(w)
            allowed = allowed_gap(W, core._tier(W, w), lo, hi) if (w and W) else 0
            recent = recent_targets(t, w, rturns) if (w and rot != "Off") else set()
            keep = []
            dropped = []
            for c in lst:
                tw = c["entry"]["warrior"]
                if ex and (c["entry"]["team"]["manager_name"] or "").lower() in ex:
                    continue
                if skip and not my_new and is_untested(tw):
                    continue
                gap = abs(fights_of(tw) - mine)
                excess = 0
                if mode != "Off" and not c["entry"].get("is_champion"):
                    excess = max(0, gap - allowed)
                    if mode == "Require" and excess > 0:
                        continue
                c["gap"], c["excess"] = gap, excess
                c["xpen"] = XP_PENALTY if mode == "Prefer" else 0.0
                c["repeat"] = c["tid"] in recent and not c["entry"].get("is_champion")
                c["rpen"] = REPEAT_PEN if rot == "Prefer" else 0.0
                if rot == "Require" and c["repeat"]:
                    dropped.append(c)
                    continue
                keep.append(c)
            if not keep and dropped:        # never leave a warrior with nothing only because of rotation
                keep = dropped
            out[wid] = keep
        return out

    def _set_excluded(self, names):
        seen, out = set(), []
        for n in names:
            if n.lower() not in seen:
                seen.add(n.lower())
                out.append(n)
        had = self._excluded()
        self.excl_names = out
        self._excl_refresh_text()
        try:
            self.app._s["planner_exclude"] = list(out)
            self.app.save_now()
        except Exception:
            pass
        if self.cands_all:
            self.cands = self._filtered()
            for wid, tid in list(self.locks.items()):          # a lock on a now-excluded target cannot stand
                if tid is not None and not any(c["tid"] == tid for c in self.cands.get(wid, [])):
                    del self.locks[wid]
            self._resolve()
            now = self._excluded()
            if had - now:
                self.note.config(text=self.note.cget("text") + "  Managers you removed from the list only come "
                                 "back if they were in the last run: press Build plan to be sure.")
        else:
            self._fill_members()

    def choose_excluded(self):
        mine = (self.mgr_var.get() or "").replace("  [AI]", "").strip().lower()
        names = {}
        for t in self.teams:
            n = (t.get("manager_name") or "").strip()
            if n and n.lower() != mine:
                names.setdefault(n.lower(), [n, False])
                names[n.lower()][1] = names[n.lower()][1] or bool(t.get("is_ai"))
        if not names:
            messagebox.showinfo("Team Planner", "There are no other managers to choose from.")
            return
        rows = sorted(names.values(), key=lambda r: r[0].lower())
        ticked = set(self._excluded())
        win = tk.Toplevel(self)
        win.title("Leave out managers")
        win.transient(self.winfo_toplevel())
        win.geometry("420x520")
        win.configure(background=theme.PIT)
        top = ttk.Frame(win, padding=(12, 12, 12, 4))
        top.pack(fill="x")
        ttk.Label(top, text="Tick the managers whose warriors must NOT be picked as targets.",
                  wraplength=380, justify="left").pack(anchor="w")
        fv = tk.StringVar()
        fe = ttk.Entry(top, textvariable=fv)
        fe.pack(fill="x", pady=(8, 0))
        cf_help.tip(fe, "Type part of a name to narrow the list. Ticks you have made are kept.")
        mid = ttk.Frame(win, padding=(12, 4))
        mid.pack(fill="both", expand=True)
        tv = ttk.Treeview(mid, columns=("in", "name"), show="headings", selectmode="none")
        tv.heading("in", text="Out")
        tv.heading("name", text="Manager")
        tv.column("in", width=50, anchor="center", stretch=False)
        tv.column("name", width=300, anchor="w")
        sb = ttk.Scrollbar(mid, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        theme.tag_rows(tv)
        by_iid = {}

        def fill(*_):
            tv.delete(*tv.get_children())
            by_iid.clear()
            q = fv.get().strip().lower()
            for n, ai in rows:
                if q and q not in n.lower():
                    continue
                iid = "m%d" % len(by_iid)
                by_iid[iid] = n
                tv.insert("", "end", iid=iid, values=("[x]" if n.lower() in ticked else "[ ]", n + ("  [AI]" if ai else "")))

        def toggle(e):
            iid = tv.identify_row(e.y)
            if not iid or iid not in by_iid:
                return "break"
            n = by_iid[iid].lower()
            ticked.symmetric_difference_update({n})
            tv.set(iid, "in", "[x]" if n in ticked else "[ ]")
            return "break"

        tv.bind("<Button-1>", toggle)
        fv.trace_add("write", fill)
        fill()
        bb = ttk.Frame(win, padding=12)
        bb.pack(fill="x")

        def ok():
            chosen = [n for n, _ in rows if n.lower() in ticked]
            win.destroy()
            self._set_excluded(chosen)

        ttk.Button(bb, text="Use these", command=ok, style="Accent.TButton").pack(side="left")
        ttk.Button(bb, text="Untick all", command=lambda: (ticked.clear(), fill())).pack(side="left", padx=6)
        ttk.Button(bb, text="Cancel", command=win.destroy).pack(side="right")
        fe.focus_set()

    def clear_plan(self):
        self.wline.config(text="")
        self.cands, self.cands_all, self.plan, self.locks = {}, {}, {}, {}
        self.tree.delete(*self.tree.get_children())
        self.atree.delete(*self.atree.get_children())
        self.export_btn.config(state="disabled")
        self.note.config(text="")

    def start(self):
        if not self.app.W:
            messagebox.showerror("Engine", "The game engine is not loaded. Set a valid engine folder in Settings.")
            return
        if self.run and self.run["thread"].is_alive():
            return
        if not self.members or not self.picked:
            messagebox.showinfo("Team Planner", "Pick a manager and tick at least one warrior.")
            return
        n_full, n_scr, k = self._ints()
        pools = gather(self.app.W, self.data, self.arena, self.mteams, self.picked, self.champ_var.get(),
                       self.avoid_var.get(), self._excluded(), self.skip_new_var.get())
        if not any(p[3] for p in pools):
            messagebox.showinfo("Team Planner", "None of the chosen warriors has anyone in range to challenge.")
            return
        scr, fin, use_screen = estimate_fights(pools, n_full, n_scr, k)
        total = scr + fin
        if total > 400000 and not messagebox.askokcancel(
                "Team Planner", f"This plan needs about {total:,} simulated fights, which can take a long while. "
                                "Lower the sims, the finalists, or the warriors in the plan to speed it up.\n\nContinue?"):
            return
        self.clear_plan()
        self.cancel.clear()
        run = {"q": queue.Queue(), "stop": False, "t0": time.time(), "total": total, "done": 0, "stage": "Screening",
               "pools": pools, "scr": scr, "fin": fin}
        self.run = run
        self.prog.config(maximum=max(1, total), value=0)
        self.go_btn.config(state="disabled")
        self.cancel_btn.config(state="normal")
        self.summary.config(text=f"Planning {len(pools)} warrior(s): about {total:,} simulated fights.")
        th = threading.Thread(target=self._worker, daemon=True, args=(
            run, pools, n_full, n_scr, k, use_screen, self.app.workers(), self.app.engine_var.get().strip(),
            self.app.salt()))
        run["thread"] = th
        th.start()
        self.after(150, self._poll, run)

    def _worker(self, run, pools, n_full, n_scr, k, use_screen, workers, engine_dir, salt):
        q = run["q"]
        ex = None
        arena = self.arena

        def execute(tasks, label):
            q.put(("stage", label))
            futs = [ex.submit(core.simulate_many, t) for t in tasks]
            got = {}
            for f in as_completed(futs):
                if self.cancel.is_set() or run["stop"]:
                    raise InterruptedError
                r = f.result()
                got[r["key"]] = r["per"]
                q.put(("fights", sum(p["n"] for p in r["per"])))
            return got

        try:
            ex = ProcessPoolExecutor(max_workers=workers, initializer=core._init_worker, initargs=(engine_dir,))
            finalists = {}
            if use_screen:
                tasks = []
                for wi, (wid, t, w, pool) in enumerate(pools):
                    if len(pool) <= k:
                        finalists[wid] = list(pool)
                        continue
                    for ci, part in chunks(pool, SCREEN_CHUNK):
                        tasks.append({"key": (wi, ci), "me": w, "opps": [e["warrior"] for e in part], "n": n_scr,
                                      "arena": arena, "salt": salt})
                got = execute(tasks, "Quick screen") if tasks else {}
                for wi, (wid, t, w, pool) in enumerate(pools):
                    if wid in finalists:
                        continue
                    rows = []
                    for ci, part in chunks(pool, SCREEN_CHUNK):
                        per = got.get((wi, ci), [])
                        for e, r in zip(part, per):
                            rows.append((rank_key(r) + (-e["accept_pct"],), e))
                    rows.sort(key=lambda x: x[0])
                    finalists[wid] = [e for _, e in rows[:k]]
            else:
                for wid, t, w, pool in pools:
                    finalists[wid] = list(pool)
            tasks = []
            step = max(1, k // 4)
            for wi, (wid, t, w, pool) in enumerate(pools):
                for ci, part in chunks(finalists[wid], step):
                    tasks.append({"key": (wi, ci), "me": w, "opps": [e["warrior"] for e in part], "n": n_full,
                                  "arena": arena, "salt": salt})
            got = execute(tasks, "Full sims on finalists") if tasks else {}
            cands = {}
            for wi, (wid, t, w, pool) in enumerate(pools):
                lst = []
                for ci, part in chunks(finalists[wid], step):
                    for e, r in zip(part, got.get((wi, ci), [])):
                        if r["n"]:
                            lst.append(to_cand(e, r))
                cands[wid] = lst
            q.put(("final", cands))
        except InterruptedError:
            q.put(("cancelled", None))
        except Exception as e:
            q.put(("error", f"{type(e).__name__}: {e}"))
        finally:
            if ex is not None:
                try:
                    ex.shutdown(wait=not (self.cancel.is_set() or run["stop"]), cancel_futures=True)
                except Exception:
                    pass

    def _cancel(self):
        self.cancel.set()
        self.status.config(text="Cancelling...")

    def _poll(self, run):
        if run is not self.run:
            return
        finished = False
        try:
            while True:
                kind, val = run["q"].get_nowait()
                if kind == "fights":
                    run["done"] += val
                    self.prog["value"] = min(run["done"], run["total"])
                elif kind == "stage":
                    run["stage"] = val
                elif kind == "final":
                    finished = True
                    self.cands_all = val
                    self.cands = self._filtered()
                    self.info = {"elapsed": time.time() - run["t0"], "fights": run["done"]}
                    self._resolve()
                elif kind == "cancelled":
                    finished = True
                    self.summary.config(text="Cancelled.")
                elif kind == "error":
                    finished = True
                    messagebox.showerror("Team Planner", val)
        except queue.Empty:
            pass
        if finished or not run["thread"].is_alive():
            self.go_btn.config(state="normal")
            self.cancel_btn.config(state="disabled")
            self.status.config(text="")
            self.prog["value"] = 0 if self.cancel.is_set() else self.prog["maximum"]
            self.run = None
            return
        el = time.time() - run["t0"]
        done, total = run["done"], max(1, run["total"])
        eta = el / done * (total - done) if done else 0
        self.status.config(text=f'{run["stage"]}: {100 * done // total}%   {self._mmss(el)} elapsed'
                                + (f", about {self._mmss(eta)} left" if done else ""))
        self.after(200, self._poll, run)

    @staticmethod
    def _mmss(sec):
        sec = int(max(0, sec))
        return f"{sec // 60}:{sec % 60:02d}"

    # ------------------------------------------------------------------ solving and showing the plan
    def _resolve(self):
        """Re-solve from the stored simulation results (no new fights). Called after any option or lock change."""
        if not self.cands and not self.cands_all:
            return
        if self.cands_all:
            self.cands = self._filtered()
            for wid, tid in list(self.locks.items()):
                if tid is not None and not any(c["tid"] == tid for c in self.cands.get(wid, [])):
                    del self.locks[wid]
        mp = self._min_pct()
        wt, pn = self.acc_var.get(), self.death_var.get()
        self.plan = solve(self.cands, mp, self.locks, wt, pn)
        self._conflicts = double_booked(self.cands, mp, wt, pn)
        self._render()

    def _member(self, wid):
        for w, t, warrior in self.members:
            if w == wid:
                return t, warrior
        return None, None

    def _render(self):
        keep = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        W = self.app.W
        taken_by = {c["tid"]: wid for wid, c in self.plan.items() if c}
        planned = exp = 0.0
        sit = 0
        order = [m[0] for m in self.members if m[0] in self.cands]
        for wid in order:
            t, w = self._member(wid)
            c = self.plan.get(wid)
            tier = core._tier(W, w).title()
            if c is None:
                why = "sits out (you chose this)" if wid in self.locks and self.locks[wid] is None else (
                    ("no opponent left after your rules" if self.cands_all.get(wid) else "no opponent in range")
                    if not self.cands.get(wid) else f"no target at {self._min_pct():.0f}% or better")
                sit += 1
                self.tree.insert("", "end", iid=self._iid(wid), tags=("out",), values=(
                    w.get("name"), t["team_name"], "-", "", "", "", "", "", why))
                continue
            e, d = c["entry"], core.describe(W, c["entry"])
            n = max(1, c["n"])
            pct = 100.0 * c["wins"] / n
            planned += 1
            exp += c["wins"] / n
            notes = []
            if d["champion"]:
                notes.append("CHAMPION")
            if wid in self.locks:
                notes.append("locked by you")
            best = max(self.cands[wid], key=lambda x: cand_value(x, self.acc_var.get(), self.death_var.get()))
            if best["tid"] != c["tid"] and wid not in self.locks:
                other = taken_by.get(best["tid"])
                if other:
                    ot, ow = self._member(other)
                    notes.append("best pick " + str(best["entry"]["warrior"].get("name")) + " goes to " + str(ow.get("name")))
            if c["avoids"]:
                notes.append("avoids you")
            if c.get("repeat"):
                notes.append("challenged recently")
            if c.get("excess"):
                notes.append(f'{c["gap"]} fights apart (over the gap by {c["excess"]})')
            if c["error"]:
                notes.append("sim error: " + c["error"])
            tags = ["champ"] if d["champion"] else []
            tags.append("good" if pct >= 70 else ("bad" if pct < 40 else ""))
            self.tree.insert("", "end", iid=self._iid(wid), tags=tags, values=(
                w.get("name"), t["team_name"], d["name"], d["race"], d["record"], f'{d["team"]} ({d["manager"]})',
                f"{pct:.0f}%", f'{d["accept_pct"]}%', "; ".join(notes)))
        n_in = len(order)
        avg = 100.0 * exp / planned if planned else 0.0
        txt = f"{int(planned)} of {n_in} warriors challenge: about {exp:.1f} wins expected ({avg:.0f}% each)."
        if sit:
            txt += f" {sit} sit out."
        self.summary.config(text=txt)
        extra = []
        if self._conflicts:
            extra.append(f"{self._conflicts} double-booked target(s) avoided.")
        if self.locks:
            extra.append(f"{len(self.locks)} locked by you.")
        if self.excl_names:
            extra.append("Leaving out: " + ", ".join(self.excl_names) + ".")
        if self.info:
            extra.append(f'{self.info["fights"]:,} fights simulated in {self._mmss(self.info["elapsed"])}.')
        self.note.config(text="  ".join(extra))
        self.export_btn.config(state="normal" if planned or sit else "disabled")
        if not self._seen_plan:
            self._seen_plan = True
            self.low.select(0)
        kids = self.tree.get_children()
        if keep and self.tree.exists(keep[0]):
            self.tree.selection_set(keep[0])
        elif kids:
            self.tree.selection_set(kids[0])
        self._show_alts()

    def _sel_wid(self):
        s = self.tree.selection()
        return self._wid_from_iid(s[0]) if s else None

    def _show_alts(self):
        self.atree.delete(*self.atree.get_children())
        wid = self._sel_wid()
        if wid is not None:
            self._warrior_line(wid)
        if wid is None or wid not in self.cands:
            self.alt_title.config(text="Select a warrior above to see its other choices.")
            return
        self.alt_title.config(text=f'Choices for {self._member(wid)[1].get("name")}  (double-click one to use it)')
        W = self.app.W
        wt, pn, mp = self.acc_var.get(), self.death_var.get(), self._min_pct()
        taken_by = {c["tid"]: w for w, c in self.plan.items() if c}
        cur = self.plan.get(wid)
        lst = sorted(self.cands[wid], key=lambda c: -cand_value(c, wt, pn))
        for i, c in enumerate(lst):
            d = core.describe(W, c["entry"])
            n = max(1, c["n"])
            pct = 100.0 * c["wins"] / n
            if cur and c["tid"] == cur["tid"]:
                status, tag = ("In the plan" + (" (locked)" if wid in self.locks else "")), "mine"
            elif c["tid"] in taken_by:
                ot, ow = self._member(taken_by[c["tid"]])
                status, tag = f'Taken by {ow.get("name")}', "out"
            elif pct < mp:
                status, tag = f"Below {mp:.0f}%", "out"
            else:
                status, tag = "Free", ""
                if c.get("excess"):
                    status = f'Free, {c["excess"]} past the experience gap'
                if c.get("repeat"):
                    status += " (challenged recently)" if status != "Free" else ", challenged recently"
            self.atree.insert("", "end", iid=f"{c['tid'][0]}|{c['tid'][1]}", tags=(tag,), values=(
                d["name"], d["race"], d["record"], f'{d["team"]} ({d["manager"]})', f"{pct:.0f}%",
                f'{d["accept_pct"]}%', c["deaths"], status))

    # ------------------------------------------------------------------ manual changes
    def lock_selected(self):
        wid = self._sel_wid()
        a = self.atree.selection()
        if wid is None or not a:
            messagebox.showinfo("Team Planner", "Select a warrior in the plan, then one of its choices below.")
            return
        tid = next((c["tid"] for c in self.cands.get(wid, []) if f"{c['tid'][0]}|{c['tid'][1]}" == a[0]), None)
        if tid is None:
            return
        clash = next((w for w, t in self.locks.items() if t == tid and w != wid), None)
        if clash:
            messagebox.showinfo("Team Planner", f"{self._member(clash)[1].get('name')} is already locked to that "
                                                "target. Unlock that warrior first.")
            return
        self.locks[wid] = tid
        self._resolve()

    def sit_out(self):
        wid = self._sel_wid()
        if wid is None:
            return
        self.locks[wid] = None
        self._resolve()

    def unlock(self):
        wid = self._sel_wid()
        if wid is not None and wid in self.locks:
            del self.locks[wid]
            self._resolve()

    def clear_locks(self):
        if self.locks:
            self.locks = {}
            self._resolve()

    # ------------------------------------------------------------------ output
    def _rows_out(self):
        W = self.app.W
        rows = []
        for wid, t, w in self.members:
            if wid not in self.cands:
                continue
            c = self.plan.get(wid)
            if c is None:
                rows.append([w.get("name"), t["team_name"], core._tier(W, w).title(), "", "", "", "", "", "", "", "",
                             "", "", "sits out" if wid in self.locks else "no target", "", ""])
                continue
            d = core.describe(W, c["entry"])
            n = max(1, c["n"])
            rows.append([w.get("name"), t["team_name"], core._tier(W, w).title(), d["name"], d["team"], d["manager"],
                         d["tier"], c["wins"], c["n"], f"{100.0 * c['wins'] / n:.1f}", d["accept_pct"], c["kills"],
                         c["deaths"], ("locked " if wid in self.locks else "") + ("CHAMPION" if d["champion"] else ""),
                         d["race"], d["record"]])
        return rows

    def _default_name(self, prefix, ext):
        """e.g. turn_sheet_Ilneval_normal_turn71.txt: manager, arena and the turn the data is for."""
        mgr = self.mgr_var.get().replace("  [AI]", "")
        mgr = "".join(ch if ch not in '\\/:*?"<>|' else "_" for ch in mgr).strip() or "manager"
        try:
            turn = int((self.data or {}).get("turn") or 0)
        except Exception:
            turn = 0
        return f"{prefix}_{mgr}_{self.arena}" + (f"_turn{turn}" if turn else "") + f".{ext}"

    def export_csv(self):
        rows = self._rows_out()
        if not rows:
            return
        fn = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                                          initialfile=self._default_name("plan", "csv"))
        if not fn:
            return
        with open(fn, "w", newline="", encoding="utf-8") as f:
            wr = csv.writer(f)
            wr.writerow(["Warrior", "Team", "Tier", "Challenge", "Their team", "Their manager", "Their tier", "Wins",
                         "Sims", "Win%", "Accept%", "Kills", "MyDeaths", "Notes", "Their race", "Their record (W-L-K)"])
            wr.writerows(rows)

    def _sheet_text(self):
        rows = self._rows_out()
        if not rows:
            messagebox.showinfo("Team Planner", "Build a plan first.")
            return None
        mgr = self.mgr_var.get().replace("  [AI]", "")
        lines = [f"Challenge plan for {mgr}, {core.ARENA_LABEL[self.arena]}, turn {self.data['turn']}", ""]
        for r in rows:
            if r[3]:
                lines.append(f"{r[0]} ({r[1]})  ->  {r[3]} [{r[14]}, {r[15]}] ({r[4]}, {r[5]}): {float(r[9]):.0f}% to win, "
                             f"accepts about {r[10]}%" + (f"  [{r[13].strip()}]" if r[13].strip() else ""))
            else:
                lines.append(f"{r[0]} ({r[1]})  ->  sits out ({r[13]})")
        return "\n".join(lines)

    def copy_sheet(self):
        text = self._sheet_text()
        if text is None:
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        self.status.config(text="Turn sheet copied.")

    def save_txt(self):
        text = self._sheet_text()
        if text is None:
            return
        fn = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text file", "*.txt")],
                                          initialfile=self._default_name("turn_sheet", "txt"))
        if not fn:
            return
        try:
            with open(fn, "w", encoding="utf-8") as f:
                f.write(text + "\n")
            self.status.config(text="Saved " + os.path.basename(fn))
        except OSError as e:
            messagebox.showerror("Team Planner", f"Could not save: {e}")

    def open_single(self):
        wid = self._sel_wid()
        c = self.plan.get(wid) if wid else None
        if wid is None:
            messagebox.showinfo("Team Planner", "Select a warrior in the plan first.")
            return
        t, w = self._member(wid)
        tab = self.app.tabs[self.arena]
        tab.pick(t["team_id"], w.get("name"))
        if c:
            tab.show_single(c["entry"]["team"]["team_id"], c["entry"]["warrior"].get("name"))
        self.app.nb.select(tab)
