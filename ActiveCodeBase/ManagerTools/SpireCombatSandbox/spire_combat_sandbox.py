#!/usr/bin/env python3
"""
spire_combat_sandbox.py - Combat sandbox for the immortal arenas (Manager Hub tool).

One window, one tab per arena (Elite Spire, Soul Spire). Each tab is a full, independent Combat Sandbox (the same
panels as the Hub's Combat Sandbox) loaded only with that arena's warriors, so warrior lists and random matchups never
cross between arenas.

Warriors come from saves/<arena>/teams/, with a team's saves/<arena>/uploads/ copy used instead when present: the same
source the arena's turn fights with. Read-only: the saves are locked against any write (readonly_guard.py), and every
fight is run on copies of the warriors. It needs the game folder, so it runs on the league host's PC.

Run with:  python spire_combat_sandbox.py     (the Manager Hub starts it for you)
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)                         # the ManagerTools folder
sys.path.insert(0, os.path.join(TOOLS, "CombatSandbox"))

import tkinter as tk
from tkinter import ttk

import combat_sandbox as cs            # locks the saves read-only, finds the game folder, loads the engine
import rb_theme as T
from warrior import Warrior

ARENAS = [("elite", "Elite Spire"), ("veteran", "Soul Spire")]


def _read_team_dicts(folder: str) -> dict:
    teams = {}
    if not os.path.isdir(folder):
        return teams
    for fn in sorted(os.listdir(folder)):
        if not (fn.startswith("team_") and fn.endswith(".json")) or ".backup" in fn:
            continue
        try:
            with open(os.path.join(folder, fn), encoding="utf-8") as f:
                data = json.load(f)
            teams[int(data.get("team_id", 0))] = data
        except Exception as e:
            print(f"  WARNING: could not read {fn}: {e}")
    return teams


def load_arena_warriors(arena: str) -> list:
    """Living warriors currently in `arena`, as the arena's turn would see them."""
    base = _read_team_dicts(os.path.join(cs.SAVES_DIR, arena, "teams"))
    uploads = _read_team_dicts(os.path.join(cs.SAVES_DIR, arena, "uploads"))
    warriors = []
    for tid, team in base.items():
        src = uploads.get(tid, team)
        for wd in (src.get("warriors") or []) + (src.get("archived_warriors") or []):
            if not isinstance(wd, dict) or wd.get("is_dead"):
                continue
            if (wd.get("current_arena") or arena) != arena:
                continue
            try:
                w = Warrior.from_dict(wd)
            except Exception as e:
                print(f"  WARNING: skipping {wd.get('name')}: {e}")
                continue
            w.team_name = src.get("team_name", team.get("team_name", "Unknown"))
            w.manager_name = src.get("manager_name", team.get("manager_name", "")) or ""
            warriors.append(w)
    warriors.sort(key=lambda w: w.name)
    return warriors


class ArenaSandbox(cs.CombatSandbox):
    """A full combat sandbox embedded in a notebook tab, limited to one arena's warriors."""

    def __init__(self, parent, arena_label: str, warriors: list):
        self.root = parent
        self._arena_label = arena_label
        self._all_warriors = warriors
        self._last_narrative = ""
        self._embedded = True
        self._subtitle = (f"{len(warriors)} {arena_label} warriors loaded - matchups only include {arena_label} warriors. "
                          "Read-only: nothing here changes the saves.")
        self._build()


def main():
    root = tk.Tk()
    root.title("Bloodspire Spire Combat Sandbox")
    cs.setup_style(root)
    T.set_window_icon(root)
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    w, h = min(1600, sw - 24), min(1000, sh - 70)
    root.geometry("%dx%d+%d+0" % (w, h, max(0, (sw - w) // 2)))
    root.minsize(min(1200, w), min(700, h))
    T.Masthead(root, "Spire Combat Sandbox").pack(fill=tk.X)

    notebook = ttk.Notebook(root)
    notebook.pack(fill=tk.BOTH, expand=True)
    for arena, label in ARENAS:
        tab = ttk.Frame(notebook)
        warriors = load_arena_warriors(arena)
        notebook.add(tab, text=f"  {label} ({len(warriors)})  ")
        if len(warriors) < 2:
            ttk.Label(tab, text=f"Not enough {label} warriors to run fights ({len(warriors)} found).",
                      style="SectionTitle.TLabel").pack(padx=20, pady=20, anchor="w")
            continue
        ArenaSandbox(tab, label, warriors)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
