"""Interactive what-if Simulator window (tkinter). Opened from app.py."""
import csv
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from bsdata.loader import load_dataset
from bsdata.rules import Rules
from tools import sim as S
from tools.intel import scouted

LABS = [
    ("Duel: current build only", "duel"),
    ("Style lab: best default-loop style", "style"),
    ("Activity lab: best activity level", "activity"),
    ("Aim lab: best aiming point", "aim"),
    ("Armor lab: best armor and helm", "armor"),
    ("Weapon lab: best weapon (same skill level)", "weapon"),
    ("Training lab: best next +1 skill", "train"),
]


class SimWindow:
    def __init__(self, parent, folder, cache_dir):
        self.top = tk.Toplevel(parent)
        self.top.title("Bloodspire Simulator (what-if labs)")
        self.top.geometry("980x640")
        self.folder, self.cache_dir = folder, cache_dir
        self.rules = Rules()
        self.ds = None
        self.live = {}
        self.rows = []
        self.status = tk.StringVar(value="Loading your save folder...")
        self._build()
        threading.Thread(target=self._load, daemon=True).start()

    def _build(self):
        f = ttk.Frame(self.top, padding=10)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Estimated opponents: their skills and strategies are not saved locally, so results are directional. "
                          "Compare options against each other rather than trusting one number.",
                  wraplength=930, foreground="#a05a00").grid(row=0, column=0, columnspan=6, sticky="w", pady=(0, 8))
        ttk.Label(f, text="Warrior:").grid(row=1, column=0, sticky="w")
        self.cb_w = ttk.Combobox(f, state="readonly", width=34)
        self.cb_w.grid(row=1, column=1, sticky="w", padx=4)
        ttk.Label(f, text="Opponent:").grid(row=1, column=2, sticky="e")
        self.cb_o = ttk.Combobox(f, state="readonly", width=44)
        self.cb_o.grid(row=1, column=3, columnspan=3, sticky="w", padx=4)
        ttk.Label(f, text="Lab:").grid(row=2, column=0, sticky="w", pady=6)
        self.cb_l = ttk.Combobox(f, state="readonly", width=40, values=[l for l, _ in LABS])
        self.cb_l.current(1)
        self.cb_l.grid(row=2, column=1, sticky="w", padx=4)
        ttk.Label(f, text="Fights per opponent:").grid(row=2, column=2, sticky="e")
        self.sp_n = ttk.Spinbox(f, from_=5, to=1000, width=6)
        self.sp_n.set(20)
        self.sp_n.grid(row=2, column=3, sticky="w", padx=4)
        self.btn = ttk.Button(f, text="Run", command=self.run, state="disabled")
        self.btn.grid(row=2, column=4, padx=6)
        self.btn_csv = ttk.Button(f, text="Save CSV...", command=self.save_csv, state="disabled")
        self.btn_csv.grid(row=2, column=5)
        cols = ("opt", "rate", "range", "delta", "min", "kills", "deaths")
        self.tv = ttk.Treeview(f, columns=cols, show="headings", height=22)
        for c, t, w in (("opt", "Option", 330), ("rate", "Win %", 70), ("range", "95% range", 100), ("delta", "vs current", 90),
                        ("min", "Avg min", 70), ("kills", "Kills", 60), ("deaths", "My deaths", 80)):
            self.tv.heading(c, text=t)
            self.tv.column(c, width=w, anchor="w" if c == "opt" else "e")
        self.tv.grid(row=3, column=0, columnspan=6, sticky="nsew", pady=8)
        self.tv.tag_configure("good", foreground="#2e7d32")
        self.tv.tag_configure("bad", foreground="#b02a1d")
        self.tv.tag_configure("cur", background="#f3e7c9")
        ttk.Label(f, textvariable=self.status, wraplength=930).grid(row=4, column=0, columnspan=6, sticky="w")
        f.rowconfigure(3, weight=1)
        f.columnconfigure(5, weight=1)

    # ---------------------------------------------------------------------------------- data
    def _load(self):
        try:
            ds = load_dataset(self.folder, cache_dir=self.cache_dir)
            S.load_saved_factor()
            live = S.live_dicts(ds)
            self.ds, self.live = ds, live
            template = next(iter(live.values()))
            S.set_context(self.rules, template)
            self.template = template
            self.opps = {}
            names = []
            self.opps["League field: the 25 opponents you have faced most"] = ("field", None)
            names.append("League field: the 25 opponents you have faced most")
            for s in scouted(ds):
                if s["name"]:
                    k = f"Scouted: {s['name']} ({s['team']}, {s['fights']} fights, {s['style'] or '?'})"
                    self.opps[k] = ("scout", s)
                    names.append(k)
            for (tid, n), w in sorted(live.items()):
                k = f"My warrior: {n} (team {tid})"
                self.opps[k] = ("mine", w)
                names.append(k)
            k = "Custom archetype (edit below after choosing)"
            self.opps[k] = ("custom", None)
            names.append(k)
            wl = [f"{n} (team {tid}, {w.get('current_arena', 'normal')})" for (tid, n), w in sorted(live.items())]
            self.keys = sorted(live)

            def ready():
                self.cb_w["values"] = wl
                self.cb_w.current(0)
                self.cb_o["values"] = names
                self.cb_o.current(0)
                self.btn.config(state="normal")
                self.status.set(f"Ready. Opponent training factor {S.OPP_TRAIN_FACTOR} "
                                "(run the main analysis to recalibrate). Pick a warrior, an opponent and a lab, then Run.")
            self.top.after(0, ready)
        except Exception as e:
            self.top.after(0, lambda: self.status.set(f"Could not load: {e}"))

    # ---------------------------------------------------------------------------------- run
    def _opponents(self):
        kind, obj = self.opps[self.cb_o.get()]
        if kind == "field":
            return [o for _, o in S.field_from_ds(self.ds, self.rules, self.template, 25)]
        if kind == "scout":
            return [S.opponent_from_scout(self.rules, self.template, obj)]
        if kind == "mine":
            return [obj]
        # custom: a mid-level Human with a short sword; edit via a small dialog
        return [S.build_opponent(self.rules, self.template, name="CUSTOM", race="Human", primary="Short Sword",
                                 armor="Brigandine", helm="Steel Cap", fights=30)]

    def run(self):
        if not self.cb_w.get():
            return
        self.btn.config(state="disabled")
        self.status.set("Simulating...")
        for i in self.tv.get_children():
            self.tv.delete(i)
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        try:
            me = self.live[self.keys[self.cb_w.current()]]
            opps = self._opponents()
            n = int(self.sp_n.get())
            lab = LABS[self.cb_l.current()][1]
            if len(opps) == 1 and lab != "duel":
                n = max(n, 100)               # single opponent: more fights for a tighter range
            fn = {"duel": None, "style": S.style_lab, "activity": S.activity_lab, "aim": S.aim_lab, "armor": S.armor_lab,
                  "weapon": S.weapon_lab, "train": S.train_lab}[lab]
            if fn is None:
                r = S.vs_field(me, opps, n * (5 if len(opps) == 1 else 1))
                rows = [{"label": "(current build)", "delta": 0.0, **r}]
            else:
                rows = fn(self.rules, me, opps, n)
            self.rows = rows
            self.top.after(0, self._show)
        except Exception as e:
            import traceback
            msg = traceback.format_exc()[-800:]
            self.top.after(0, lambda: (self.btn.config(state="normal"), self.status.set(f"Failed: {e}"),
                                       messagebox.showerror("Simulation failed", msg)))

    def _show(self):
        for r in self.rows:
            if r.get("error"):
                self.tv.insert("", "end", values=(r["label"], "-", "-", "-", "-", "-", "skipped: " + r["error"]))
                continue
            tag = "cur" if r["label"].startswith("(current") else ("good" if r["delta"] >= 0.03 else "bad" if r["delta"] <= -0.03 else "")
            self.tv.insert("", "end", tags=(tag,), values=(
                r["label"], f"{r['rate']:.0%}", f"{r['lo']:.0%}-{r['hi']:.0%}", f"{r['delta']:+.1%}" if r["label"] != "(current)" else "-",
                f"{r['avg_min']:.1f}", r["kills"], r["deaths"]))
        n = self.rows[0]["n"] if self.rows else 0
        cur = next((r for r in self.rows if r["label"].startswith("(current")), None)
        hint = ""
        if cur and (cur["rate"] >= 0.92 or cur["rate"] <= 0.08):
            hint = (" NOTE: the current build wins " + f"{cur['rate']:.0%}" + " here, so options cannot be told apart. "
                    "Try a tougher opponent (one of your Elite warriors or a scouted veteran).")
        self.status.set(f"Done. {n} fights per option. Green/red = 3+ points better/worse than the current build "
                        "(differences under ~3 points are within simulation noise)." + hint)
        self.btn.config(state="normal")
        self.btn_csv.config(state="normal")

    def save_csv(self):
        p = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not p:
            return
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["option", "win_rate", "lo", "hi", "delta", "avg_min", "kills", "deaths", "fights"])
            for r in self.rows:
                w.writerow([r["label"], round(r.get("rate", 0), 4), round(r.get("lo", 0), 4), round(r.get("hi", 0), 4),
                            round(r.get("delta", 0), 4), round(r.get("avg_min", 0), 2), r.get("kills", ""), r.get("deaths", ""), r.get("n", "")])
