"""Bloodspire Soul Spire Watch: see (or rebuild) the report on Soul Spire warriors who are close to the Elite Spire.

The league server writes this report after every Soul Spire turn (saves/league/reports/soul_spire_watch_turn_NNNN.html).
This tool lets you
  * open the latest report the server wrote, exactly as it was at the end of that turn, and
  * generate a fresh one from your current saves whenever you like (written next to this tool, never into the saves).

The report is the server's own (soul_spire_report.py). It is loaded from the game folder when that exists, so a fresh
report always matches the turn report; otherwise the copy in this folder is used.

Run:  python soul_spire_watch.py        (or launch it from the Manager Hub)
      python soul_spire_watch.py --generate     build a fresh report, open it, and exit (no window)
Standard library only.
"""
import argparse
import importlib.util
import json
import os
import re
import sys
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)                     # the ManagerTools folder
sys.path.insert(0, os.path.join(TOOLS, "ChallengeFinder"))
sys.path.insert(0, TOOLS)
import tool_paths  # noqa: E402
import cf_theme as theme  # noqa: E402  (shared look)

OUT_DIR = os.path.join(HERE, "reports")
FRESH = os.path.join(OUT_DIR, "soul_spire_watch_now.html")
SETTINGS = os.path.join(HERE, "settings.json")
DEFAULT_MAX_DEATHS, DEFAULT_MIN_SOUL = 2, 10      # the server's defaults when the arena config has no rules
LATEST = re.compile(r"^soul_spire_watch_turn_(\d+)\.html$")


# ----------------------------------------------------------------------------- data
def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def load_settings():
    s = read_json(SETTINGS, {})
    s = s if isinstance(s, dict) else {}
    s["saves_dir"] = tool_paths.resolve(s.get("saves_dir"), tool_paths.saves_dir)
    return s


def save_settings(d):
    try:
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2)
    except OSError:
        pass


def report_module():
    """soul_spire_report from the game folder if it is there (always current), else the copy next to this file."""
    game = tool_paths.game_dir()
    for folder in ([game] if game else []) + [HERE]:
        path = os.path.join(folder, "soul_spire_report.py")
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location("soul_spire_report_live", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise FileNotFoundError("soul_spire_report.py is missing from both the game folder and the SoulSpireWatch folder.")


def valid_saves(saves):
    return bool(saves) and os.path.isdir(os.path.join(saves, "veteran", "teams"))


def latest_turn_report(saves):
    """(path, turn number, modified time) of the newest report the server wrote, or None."""
    folder = os.path.join(saves, "league", "reports")
    best = None
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for fn in names:
        m = LATEST.match(fn)
        if m and (best is None or int(m.group(1)) > best[1]):
            best = (os.path.join(folder, fn), int(m.group(1)))
    if not best:
        return None
    return best[0], best[1], os.path.getmtime(best[0])


def load_soul_teams(saves):
    tdir = os.path.join(saves, "veteran", "teams")
    teams = []
    for fn in sorted(os.listdir(tdir)):
        if fn.startswith("team_") and fn.endswith(".json"):
            t = read_json(os.path.join(tdir, fn))
            if isinstance(t, dict):
                teams.append(t)
    return teams


def generate_fresh(saves):
    """Build a report from the current saves. Returns (path, number of warriors in the Soul Spire)."""
    ssr = report_module()
    criteria = (read_json(os.path.join(saves, "league", "config.json"), {}) or {}).get("promotion_criteria") or {}
    arena_cfg = read_json(os.path.join(saves, "veteran", "config.json"), {}) or {}
    rules = arena_cfg.get("arena_rules") or {}
    try:
        max_deaths = max(1, int(rules.get("max_soul_deaths", DEFAULT_MAX_DEATHS)))
    except (TypeError, ValueError):
        max_deaths = DEFAULT_MAX_DEATHS
    try:
        min_soul = max(0, int(rules.get("min_soul_fights_for_elite", DEFAULT_MIN_SOUL)))
    except (TypeError, ValueError):
        min_soul = DEFAULT_MIN_SOUL
    turn = int(arena_cfg.get("turn_counter") or arena_cfg.get("last_run_turn") or 0)
    if not turn:
        latest = latest_turn_report(saves)
        turn = latest[1] if latest else 0
    teams = load_soul_teams(saves)
    data = ssr.collect(teams, criteria, min_soul, max_deaths, rules.get("watch_margins"))
    page = ssr.render_html(data, turn, max_deaths, criteria, min_soul)
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(FRESH, "w", encoding="utf-8") as f:
        f.write(page)
    return FRESH, data.get("in_spire", 0)


def open_file(path):
    webbrowser.open("file:///" + os.path.abspath(path).replace("\\", "/"))


def open_folder(path):
    if os.name == "nt":
        os.startfile(path)  # noqa: S606
    else:
        import subprocess
        subprocess.Popen(["xdg-open" if sys.platform != "darwin" else "open", path])


# ----------------------------------------------------------------------------- window
class Masthead(theme.Masthead):
    def _draw(self, _e=None):
        self.delete("all")
        w = max(self.winfo_width(), 200)
        x = 14
        if self.logo:
            self.create_image(x, 4, image=self.logo, anchor="nw")
            x += 64 + 12
        self.create_text(x, 32, text="Bloodspire", anchor="w", fill=theme.BONE, font=("Georgia", 24, "bold"))
        self.create_text(x + self._measure("Bloodspire") + 14, 40, text="Soul Spire Watch", anchor="w",
                         fill=theme.DUST, font=("Georgia", 13, "italic"))
        self.create_rectangle(0, self.H - 3, w, self.H - 1, fill=theme.BLOOD, outline="")


class App:
    def __init__(self, root):
        self.root = root
        start = os.environ.get("BS_SAVES_DIR", "").strip() or load_settings().get("saves_dir", "")
        if start and not valid_saves(start):
            start = load_settings().get("saves_dir", "") or start
        self.saves = tk.StringVar(value=start)
        self.status = tk.StringVar(value="")
        self.latest_text = tk.StringVar(value="")
        self._build()
        self.refresh()

    def _build(self):
        Masthead(self.root).pack(fill="x")
        body = ttk.Frame(self.root, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Soul Spire warriors on their last life, and those close to ascending to the Elite Spire "
                  "with exactly what each still needs.", style="Hint.TLabel", wraplength=640,
                  justify="left").pack(anchor="w", pady=(0, 12))

        row = ttk.Frame(body)
        row.pack(fill="x")
        ttk.Label(row, text="Saves folder").pack(side="left")
        ent = ttk.Entry(row, textvariable=self.saves)
        ent.pack(side="left", fill="x", expand=True, padx=8)
        ent.bind("<KeyRelease>", lambda _e: self.refresh())
        ttk.Button(row, text="Browse", command=self.browse).pack(side="left")

        card = ttk.Frame(body, padding=(0, 16, 0, 0))
        card.pack(fill="x")
        self.latest_btn = ttk.Button(card, text="Open the latest turn report", style="Accent.TButton",
                                     command=self.open_latest)
        self.latest_btn.pack(anchor="w")
        ttk.Label(card, textvariable=self.latest_text, style="Hint.TLabel").pack(anchor="w", pady=(4, 14))
        self.fresh_btn = ttk.Button(card, text="Generate a fresh report now", command=self.generate)
        self.fresh_btn.pack(anchor="w")
        ttk.Label(card, text="Built from your current Soul Spire files. Saved in this tool's reports folder, "
                  "nothing in your saves is changed.", style="Hint.TLabel", wraplength=640,
                  justify="left").pack(anchor="w", pady=(4, 0))
        ttk.Label(body, textvariable=self.status).pack(anchor="w", pady=(16, 0))

    def refresh(self):
        saves = self.saves.get().strip()
        ok = valid_saves(saves)
        self.fresh_btn.state(["!disabled"] if ok else ["disabled"])
        latest = latest_turn_report(saves) if saves else None
        self.latest_btn.state(["!disabled"] if latest else ["disabled"])
        if latest:
            when = time.strftime("%b %d, %I:%M %p", time.localtime(latest[2])).replace(" 0", " ")
            self.latest_text.set("Turn %d, written %s" % (latest[1], when))
        else:
            self.latest_text.set("No turn report in this saves folder. Generate a fresh one instead." if ok
                                 else "")
        if not ok:
            self.status.set("Pick the saves folder (the one that has veteran\\teams inside it).")
        elif not self.status.get().startswith(("Opened", "Generated", "Failed")):
            self.status.set("")

    def browse(self):
        d = filedialog.askdirectory(title="Choose your saves folder", initialdir=self.saves.get() or TOOLS)
        if d:
            self.saves.set(os.path.normpath(d))
            self.status.set("")
            self.refresh()

    def open_latest(self):
        latest = latest_turn_report(self.saves.get().strip())
        if not latest:
            return
        open_file(latest[0])
        self.status.set("Opened the turn %d report." % latest[1])

    def generate(self):
        saves = self.saves.get().strip()
        if not valid_saves(saves):
            return
        try:
            path, count = generate_fresh(saves)
        except Exception as ex:  # noqa: BLE001
            self.status.set("Failed: %s" % ex)
            messagebox.showerror("Soul Spire Watch", "Could not build the report:\n%s" % ex)
            return
        save_settings({"saves_dir": saves})
        open_file(path)
        self.status.set("Generated a fresh report from %d Soul Spire warriors and opened it." % count)


def main():
    ap = argparse.ArgumentParser(description="Soul Spire Watch report.")
    ap.add_argument("--generate", action="store_true", help="build a fresh report, open it, and exit")
    ap.add_argument("--saves", help="saves folder (default: auto-detected)")
    a = ap.parse_args()
    if a.generate:
        saves = a.saves or os.environ.get("BS_SAVES_DIR", "").strip() or load_settings().get("saves_dir", "")
        if not valid_saves(saves):
            print("No Soul Spire files found (needs veteran/teams in the saves folder). Pass --saves <folder>.")
            return 1
        path, count = generate_fresh(saves)
        print("Wrote %s (%d warriors in the Soul Spire)" % (path, count))
        if not os.environ.get("BS_NO_OPEN"):
            open_file(path)
        return 0
    root = tk.Tk()
    root.title("Bloodspire Soul Spire Watch")
    theme.apply(root)
    theme.set_window_icon(root)
    root.geometry("700x400+40+30")
    App(root)
    root.minsize(560, 340)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
