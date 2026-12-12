"""Bloodspire Manager Hub: one window that launches every manager tool.

Tools are listed in hub_tools.json (add an entry to add a tool; the optional "group" field decides which section it
appears in). Shared settings (saves folder, game folder, manager name, server URL, manager files folder) are saved in
hub_settings.json and passed to each tool as the environment variables BS_SAVES_DIR, BS_ENGINE_DIR, BS_MANAGER,
BS_SERVER_URL and BS_MANAGER_FILES. Each tool still works standalone with its own settings.json.

Run:  python manager_hub.py        (or double-click RUN_ManagerHub.bat)
"""
import json
import os
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, ttk
from tkinter import font as tkfont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "ChallengeFinder"))
sys.path.insert(0, ROOT)
import tool_paths  # noqa: E402  (finds the game and saves folders on any machine)
import cf_theme as theme  # noqa: E402  (shared look)
import cf_core as core  # noqa: E402

TOOLS_FILE = os.path.join(HERE, "hub_tools.json")
SETTINGS = os.path.join(HERE, "hub_settings.json")

# (settings key, label, environment variable, is a folder)
FIELDS = [
    ("saves_dir", "Saves folder", "BS_SAVES_DIR", True),
    ("engine_dir", "Game folder (engine)", "BS_ENGINE_DIR", True),
    ("manager_files", "Manager files folder", "BS_MANAGER_FILES", True),
    ("manager", "Manager name", "BS_MANAGER", False),
    ("server_url", "Server URL", "BS_SERVER_URL", False),
]
GROUP_ORDER = ["Plan and optimize", "Combat Planning", "Scout your rivals", "Reports"]       # other groups follow, in file order
GOOD = "#6DBB63"
CARD_MIN = 430                                                            # narrowest a card gets before the grid drops a column


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def load_tools():
    return load_json(TOOLS_FILE, {}).get("tools", [])


def tool_location(t):
    cwd = os.path.normpath(os.path.join(ROOT, t.get("cwd", "")))
    cmd = t.get("cmd") or []
    ok = bool(cmd) and os.path.isfile(os.path.join(cwd, cmd[0]))
    return cwd, ok


def python_for(t):
    exe = sys.executable
    if t.get("gui", True) and os.name == "nt":
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(w):
            return w
    return exe


# ----------------------------------------------------------------------------- launcher icons (drawn, 48x48)
def _swords(c, col, dk):
    for sx in (1, -1):
        def X(x):
            return x if sx == 1 else 48 - x
        c.create_line(X(10), 38, X(38), 8, fill=col, width=4, capstyle="round")        # blade
        c.create_line(X(10), 38, X(38), 8, fill=dk, width=1)                           # fuller
        c.create_line(X(12), 26, X(24), 36, fill=col, width=3, capstyle="round")      # crossguard
        c.create_oval(X(10) - 3, 38 - 3, X(10) + 3, 38 + 3, fill=col, outline=col)    # pommel


def _scroll(c, col, dk):
    c.create_rectangle(12, 12, 36, 36, fill=dk, outline=col, width=2)                  # paper
    for y in (19, 24, 29):
        c.create_line(16, y, 32, y, fill=col, width=2)                                  # writing
    for y0 in (7, 33):
        c.create_oval(8, y0, 40, y0 + 9, fill=col, outline=dk, width=1)                # top and bottom rolls
        c.create_oval(8, y0 + 2, 15, y0 + 7, fill=dk, outline=dk)                      # roll ends


def _quill(c, col, dk):
    c.create_polygon(10, 28, 26, 28, 29, 41, 7, 41, fill=dk, outline=col, width=2)    # ink pot
    c.create_rectangle(13, 23, 23, 28, fill=col, outline=col)                          # neck
    c.create_polygon(40, 5, 32, 7, 26, 13, 22, 22, 30, 20, 37, 14, fill=col, outline=col, smooth=True)  # vane
    c.create_line(40, 5, 19, 28, fill=dk, width=2)                                      # shaft
    c.create_line(19, 28, 17, 31, fill=col, width=2)                                    # nib


def _eye(c, col, dk):
    c.create_polygon(4, 24, 14, 13, 24, 10, 34, 13, 44, 24, 34, 35, 24, 38, 14, 35, fill=dk, outline=col, width=2,
                     smooth=True)                                                      # lid outline
    c.create_oval(16, 15, 32, 33, fill=col, outline=col)                               # iris
    c.create_oval(21, 20, 27, 28, fill=dk, outline=dk)                                 # pupil
    c.create_oval(24, 19, 28, 23, fill=col, outline=col)                               # glint


def _shield(c, col, dk):
    c.create_polygon(24, 5, 40, 11, 40, 25, 36, 34, 24, 43, 12, 34, 8, 25, 8, 11, fill=dk, outline=col, width=2,
                     joinstyle="round")                                                # shield
    c.create_line(24, 10, 24, 38, fill=col, width=2)                                   # centre line
    c.create_line(12, 19, 36, 19, fill=col, width=2)                                   # cross bar
    c.create_polygon(24, 22, 29, 27, 24, 33, 19, 27, fill=col, outline=col)            # boss


def _spyglass(c, col, dk):
    c.create_line(30, 30, 41, 41, fill=col, width=6, capstyle="round")                 # handle
    c.create_oval(8, 8, 33, 33, fill=dk, outline=col, width=4)                         # lens ring
    c.create_arc(13, 13, 28, 28, start=110, extent=70, style="arc", outline=col, width=2)  # glint on the glass


def _anvil(c, col, dk):
    c.create_polygon(6, 14, 38, 14, 44, 19, 31, 24, 31, 29, 36, 34, 36, 40, 12, 40, 12, 34, 17, 29, 17, 23, 6, 21,
                     fill=dk, outline=col, width=2, joinstyle="round")                 # horn, face, waist and foot
    c.create_line(9, 17, 36, 17, fill=col, width=2)                                    # striking face


def _cross(c, col, dk):
    c.create_polygon(18, 6, 30, 6, 30, 18, 42, 18, 42, 30, 30, 30, 30, 42, 18, 42, 18, 30, 6, 30, 6, 18, 18, 18,
                     fill=dk, outline=col, width=2, joinstyle="round")                 # the doctor's cross
    c.create_line(24, 14, 24, 34, fill=col, width=2)                                   # pulse mark
    c.create_line(14, 24, 34, 24, fill=col, width=2)


def _versus(c, col, dk):
    c.create_polygon(4, 11, 20, 11, 20, 29, 12, 40, 4, 29, fill=dk, outline=col, width=2, joinstyle="round")      # one shield
    c.create_polygon(28, 11, 44, 11, 44, 29, 36, 40, 28, 29, fill=dk, outline=col, width=2, joinstyle="round")    # the other
    c.create_polygon(27, 4, 21, 22, 25, 22, 22, 44, 32, 19, 27, 19, fill=col, outline=col, joinstyle="round")     # the clash between them


def _dummy(c, col, dk):
    c.create_line(24, 15, 24, 40, fill=col, width=4, capstyle="round")                 # post
    c.create_line(8, 24, 40, 24, fill=col, width=4, capstyle="round")                  # arms
    c.create_oval(16, 4, 32, 20, fill=dk, outline=col, width=2)                        # head
    c.create_line(12, 42, 36, 42, fill=col, width=4, capstyle="round")                 # base
    c.create_line(19, 30, 29, 36, fill=col, width=2)                                   # straps
    c.create_line(29, 30, 19, 36, fill=col, width=2)


def _spire(c, col, dk):
    c.create_polygon(20, 42, 20, 22, 24, 4, 28, 22, 28, 42, fill=dk, outline=col, width=2, joinstyle="round")     # the spire
    c.create_polygon(8, 42, 8, 30, 12, 24, 16, 30, 16, 42, fill=dk, outline=col, width=2, joinstyle="round")      # low tower
    c.create_polygon(32, 42, 32, 30, 36, 24, 40, 30, 40, 42, fill=dk, outline=col, width=2, joinstyle="round")    # low tower
    c.create_line(4, 42, 44, 42, fill=col, width=3, capstyle="round")                                             # ground
    c.create_line(24, 28, 24, 34, fill=col, width=2)                                                              # doorway


ICONS = {"swords": _swords, "scroll": _scroll, "quill": _quill, "eye": _eye, "shield": _shield, "spyglass": _spyglass,
         "anvil": _anvil, "cross": _cross, "versus": _versus, "dummy": _dummy, "spire": _spire}


class IconBadge(tk.Canvas):
    """A round launcher badge: brass on the dark card, blood red when its card is hovered, dim when disabled."""

    def __init__(self, master, icon, size=64, bg=theme.SLAB):
        super().__init__(master, width=size, height=size, bg=bg, highlightthickness=0)
        self.icon, self.size, self.bg_col = icon, size, bg
        self.draw(theme.BRASS)

    def draw(self, col, bg=None):
        self.delete("all")
        if bg:
            self.configure(bg=bg)
        s = self.size
        self.create_oval(2, 2, s - 2, s - 2, fill=theme.STONE, outline=col, width=2)
        fn = ICONS.get(self.icon)
        if fn:
            before = set(self.find_all())
            fn(self, col, theme.STONE)
            k = (s - 22) / 48.0
            for item in set(self.find_all()) - before:
                self.scale(item, 0, 0, k, k)
                self.move(item, 11, 11)
        else:
            self.create_text(s / 2, s / 2, text="▶", fill=col, font=("Segoe UI Symbol", 18))


class Hub(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=0)
        self.pack(fill="both", expand=True)
        self.procs = {}
        self.vars = {}
        self.cards = {}                 # tool id -> dict(frame, group, chip, badge, ok, tool, widgets)
        self.cols = 0
        saved = load_json(SETTINGS, {})
        for key, _l, _e, _f in FIELDS:
            val = saved.get(key, "")
            if key == "saves_dir":      # blank or missing folder -> auto-detected
                val = tool_paths.resolve(val, tool_paths.saves_dir)
            elif key == "engine_dir":
                val = tool_paths.resolve(val, tool_paths.game_dir)
            self.vars[key] = tk.StringVar(value=val)
        ui, serif = theme.FONT_UI, theme.FONT_SERIF

        def mk(**k):
            return tkfont.Font(root=master, **k)
        self.f_title = mk(family=serif, size=19, weight="bold")
        self.f_name = mk(family=serif, size=13, weight="bold")
        self.f_body = mk(family=ui, size=10)
        self.f_small = mk(family=ui, size=9)
        self.f_bold = mk(family=ui, size=9, weight="bold")
        self.f_caps = mk(family=ui, size=8, weight="bold")
        self._build()
        for v in self.vars.values():
            v.trace_add("write", lambda *_: self.on_settings_change())
        self.on_settings_change()
        self.after(1000, self.poll)

    # ------------------------------------------------------------------ layout
    def _build(self):
        head = tk.Frame(self, bg=theme.SLAB)
        head.pack(fill="x")
        badge = IconBadge(head, "swords", size=64, bg=theme.SLAB)
        badge.pack(side="left", padx=(18, 6), pady=10)
        tb = tk.Frame(head, bg=theme.SLAB)
        tb.pack(side="left", pady=10)
        tk.Label(tb, text="BLOODSPIRE MANAGER HUB", font=self.f_title, bg=theme.SLAB, fg=theme.BRASS).pack(anchor="w")
        self.sub = tk.Label(tb, text="", font=self.f_small, bg=theme.SLAB, fg=theme.DUST, anchor="w")
        self.sub.pack(anchor="w")
        hb = tk.Frame(head, bg=theme.SLAB)
        hb.pack(side="right", padx=18)
        self.set_btn = ttk.Button(hb, text="Settings", command=self.toggle_settings)
        self.set_btn.pack()
        self.rule = tk.Frame(self, bg=theme.BRASS_DK, height=2)
        self.rule.pack(fill="x")

        self.drawer = tk.Frame(self, bg=theme.STONE)
        self.drawer.columnconfigure(1, weight=1)
        tk.Label(self.drawer, text="SHARED SETTINGS", font=self.f_caps, bg=theme.STONE, fg=theme.BRASS).grid(
            row=0, column=0, columnspan=3, sticky="w", padx=18, pady=(10, 4))
        for r, (key, label, _e, is_dir) in enumerate(FIELDS, start=1):
            tk.Label(self.drawer, text=label, bg=theme.STONE, fg=theme.DUST, font=self.f_small).grid(
                row=r, column=0, sticky="w", padx=(18, 10), pady=3)
            ttk.Entry(self.drawer, textvariable=self.vars[key]).grid(row=r, column=1, sticky="ew", pady=3)
            if is_dir:
                ttk.Button(self.drawer, text="Browse", command=lambda k=key: self.browse(k)).grid(row=r, column=2, padx=(8, 18))
            else:
                tk.Frame(self.drawer, bg=theme.STONE, width=1).grid(row=r, column=2, padx=(8, 18))
        tk.Label(self.drawer, text="Blank settings fall back to each tool's own settings. Changes save automatically.",
                 bg=theme.STONE, fg=theme.DUST, font=self.f_small).grid(row=len(FIELDS) + 1, column=0, columnspan=3,
                                                                           sticky="w", padx=18, pady=(2, 10))

        # footer
        foot = tk.Frame(self, bg=theme.SLAB)
        foot.pack(side="bottom", fill="x")
        tk.Frame(foot, bg=theme.EDGE, height=1).pack(fill="x")
        self.note = tk.Label(foot, text="Click a tool to launch it.", font=self.f_small, bg=theme.SLAB, fg=theme.DUST, anchor="w")
        self.note.pack(fill="x", padx=18, pady=7)

        # scrolling card area
        wrap = tk.Frame(self, bg=theme.PIT)
        wrap.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(wrap, bg=theme.PIT, highlightthickness=0)
        sb = ttk.Scrollbar(wrap, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=theme.PIT)
        self.win = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", self._on_resize)
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.bind_all("<MouseWheel>", lambda e: self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        self.build_cards()
        if not self.vars["saves_dir"].get().strip() or not self.vars["engine_dir"].get().strip():
            self.toggle_settings()                      # first run: show the settings that need filling in

    def toggle_settings(self):
        if self.drawer.winfo_ismapped():
            self.drawer.pack_forget()
            self.set_btn.config(text="Settings")
        else:
            self.drawer.pack(fill="x", after=self.rule)
            self.set_btn.config(text="Hide settings")

    def build_cards(self):
        tools = load_tools()
        order = list(GROUP_ORDER)
        for t in tools:
            g = t.get("group", "Tools")
            if g not in order:
                order.append(g)
        self.sections = []
        for g in order:
            members = [t for t in tools if t.get("group", "Tools") == g]
            if not members:
                continue
            head = tk.Frame(self.inner, bg=theme.PIT)
            tk.Label(head, text=g.upper(), font=self.f_caps, bg=theme.PIT, fg=theme.BRASS).pack(side="left")
            tk.Frame(head, bg=theme.EDGE, height=1).pack(side="left", fill="x", expand=True, padx=(10, 0), pady=1)
            cards = [self.make_card(t) for t in members]
            self.sections.append((head, cards))

    def make_card(self, t):
        cwd, ok = tool_location(t)
        card = tk.Frame(self.inner, bg=theme.SLAB, highlightthickness=1, highlightbackground=theme.EDGE, cursor="hand2" if ok else "")
        badge = IconBadge(card, t.get("icon", ""), size=64, bg=theme.SLAB)
        badge.grid(row=0, column=0, rowspan=3, padx=(16, 14), pady=14, sticky="n")
        card.columnconfigure(1, weight=1)
        name = tk.Label(card, text=t.get("name", t.get("id", "?")), font=self.f_name, bg=theme.SLAB, fg=theme.BONE, anchor="w")
        name.grid(row=0, column=1, sticky="w", pady=(14, 2))
        chip = tk.Label(card, text="", font=self.f_bold, padx=8, pady=1, bg=theme.SLAB)
        chip.grid(row=0, column=2, sticky="e", padx=(6, 14), pady=(14, 2))
        desc = tk.Label(card, text=t.get("description", ""), font=self.f_body, bg=theme.SLAB, fg=theme.DUST, anchor="nw",
                        justify="left", wraplength=300)
        desc.grid(row=1, column=1, columnspan=2, sticky="nw", padx=(0, 14))
        tk.Frame(card, bg=theme.SLAB, height=12).grid(row=2, column=1)
        widgets = [card, badge, name, chip, desc]
        info = {"frame": card, "badge": badge, "name": name, "chip": chip, "desc": desc, "ok": ok, "tool": t, "widgets": widgets}
        self.cards[t["id"]] = info
        for w in widgets:
            w.bind("<Enter>", lambda _e, i=info: self.hover(i, True))
            w.bind("<Leave>", lambda _e, i=info: self.hover(i, False))
            if ok:
                w.bind("<Button-1>", lambda _e, tt=t: self.launch(tt))
        self.set_chip(info, "running" if False else ("ready" if ok else "missing"))
        if not ok:
            name.config(fg=theme.DUST)
            badge.draw(theme.EDGE)
        return info

    def set_chip(self, info, state):
        fg, bg, text = {"ready": (theme.DUST, theme.STONE, "Ready"),
                        "running": (GOOD, theme.GOOD_BG, "Running"),
                        "missing": (theme.BLOOD_TXT, theme.BAD_BG, "Not found")}[state]
        info["chip"].config(fg=fg, bg=bg, text=text)
        info["state"] = state

    def hover(self, info, on):
        if not info["ok"]:
            return
        bg = theme.STONE if on else theme.SLAB
        border = theme.BLOOD_HI if on else theme.EDGE
        info["frame"].config(highlightbackground=border, bg=bg)
        for k in ("name", "desc"):
            info[k].config(bg=bg)
        if info.get("state") != "running":
            info["chip"].config(bg=theme.PIT if on else theme.STONE)
        info["badge"].draw(theme.BLOOD_HI if on else theme.BRASS, bg=bg)
        t = info["tool"]
        self.note.config(text=("Launch %s" % t.get("name", "")) if on else "Click a tool to launch it.")

    def _on_resize(self, e):
        self.canvas.itemconfig(self.win, width=e.width)
        cols = max(1, e.width // CARD_MIN)
        if cols != self.cols:
            self.cols = cols
            self.layout()
        wrap = max(200, (e.width - 36 - 12 * (self.cols - 1)) // self.cols - 140)
        for info in self.cards.values():
            info["desc"].config(wraplength=wrap)

    def layout(self):
        for w in self.inner.grid_slaves():
            w.grid_forget()
        for c in range(8):
            self.inner.columnconfigure(c, weight=0, uniform="")
        for c in range(self.cols):
            self.inner.columnconfigure(c, weight=1, uniform="card")
        row = 0
        for head, cards in self.sections:
            head.grid(row=row, column=0, columnspan=self.cols, sticky="ew", padx=18, pady=(18, 8))
            row += 1
            for i, info in enumerate(cards):
                info["frame"].grid(row=row + i // self.cols, column=i % self.cols, sticky="nsew", padx=(18, 0 if i % self.cols < self.cols - 1 else 18),
                                   pady=5)
            row += (len(cards) + self.cols - 1) // self.cols
        tk.Frame(self.inner, bg=theme.PIT, height=14).grid(row=row, column=0)

    # ------------------------------------------------------------------ settings and launching
    def browse(self, key):
        p = filedialog.askdirectory(initialdir=self.vars[key].get() or ROOT)
        if p:
            self.vars[key].set(os.path.normpath(p))

    def on_settings_change(self):
        self.save()
        mgr = self.vars["manager"].get().strip()
        saves = self.vars["saves_dir"].get().strip()
        bits = ["%d tools" % len(self.cards)]
        bits.insert(0, ("Manager: %s" % mgr) if mgr else "No manager name set")
        if saves:
            bad = core.validate_saves_dir(saves)
            bits.append("saves folder OK" if not bad else "saves folder problem")
        else:
            bits.append("no saves folder set")
        self.sub.config(text="   |   ".join(bits))

    def save(self):
        try:
            with open(SETTINGS, "w", encoding="utf-8") as f:
                json.dump({k: v.get().strip() for k, v in self.vars.items()}, f, indent=2)
        except OSError:
            pass

    def env(self):
        e = dict(os.environ)
        for key, _l, var, _f in FIELDS:
            val = self.vars[key].get().strip()
            if val:
                e[var] = val
            else:
                e.pop(var, None)
        return e

    def launch(self, t):
        p = self.procs.get(t["id"])
        if p and p.poll() is None:
            self.note.config(text="%s is already running." % t["name"])
            return
        cwd, ok = tool_location(t)
        if not ok:
            return
        try:
            self.procs[t["id"]] = subprocess.Popen([python_for(t)] + t["cmd"], cwd=cwd, env=self.env())
            self.note.config(text="Launched %s." % t["name"])
            self.set_chip(self.cards[t["id"]], "running")
        except OSError as ex:
            self.note.config(text="Could not launch %s: %s" % (t["name"], ex))

    def poll(self):
        for tid, info in self.cards.items():
            if not info["ok"]:
                continue
            p = self.procs.get(tid)
            running = bool(p and p.poll() is None)
            if running and info.get("state") != "running":
                self.set_chip(info, "running")
            elif not running and info.get("state") == "running":
                self.set_chip(info, "ready")
        self.after(1000, self.poll)


def main():
    root = tk.Tk()
    root.title("Bloodspire Manager Hub")
    theme.apply(root)
    root.geometry("%dx%d+30+10" % (min(1040, root.winfo_screenwidth() - 60), min(780, int(root.winfo_screenheight() * 0.90))))
    Hub(root)
    root.minsize(520, 480)
    root.mainloop()


if __name__ == "__main__":
    main()
