#!/usr/bin/env python3
"""
combat_sandbox.py - Head-to-head combat testing sandbox (Manager Hub tool).

Load real warriors from the saves, override their weapons / skills / strategies, and run repeated fights to test
weapon viability and race/build interactions. The fights use the game's own combat engine on COPIES of the warriors.

It only READS the saves. To make sure of that, the saves folder is locked read-only for the whole process
(readonly_guard.py) before any game code is loaded, so no fight can change a warrior, a record or a file.
It needs the game folder, so it runs on the league host's PC.

Run with:  python combat_sandbox.py     (the Manager Hub starts it for you)
"""

import sys
import os
import random
import math
import re
import time
from copy import deepcopy

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)                       # the ManagerTools folder
sys.path.insert(0, os.path.join(TOOLS, "ReplacementBuilder"))
sys.path.insert(0, TOOLS)

import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox

import tool_paths
import readonly_guard
import rb_theme as T

GAME_DIR = tool_paths.game_dir()
SAVES_DIR = tool_paths.saves_dir()
if not GAME_DIR or not SAVES_DIR:
    _r = tk.Tk()
    _r.withdraw()
    messagebox.showerror("Combat Sandbox", "The game folder and its saves were not found.\n"
                         "This tool runs on the league host's PC (it needs combat.py, warrior.py and the saves).")
    sys.exit(2)
readonly_guard.install(SAVES_DIR, os.path.join(GAME_DIR, "saves"))     # from here nothing can write to the saves
sys.path.insert(0, GAME_DIR)
os.chdir(GAME_DIR)

from warrior import Warrior, Strategy, FIGHTING_STYLES, TRIGGERS, AIM_DEFENSE_POINTS, get_warrior_tier
from weapons import WEAPONS, get_weapon
from armor import ARMOR_PIECES
from races import get_race, list_playable_races
from combat import run_fight
from combat_debug_logger import CombatDebugLogger
from save import load_all_teams
from matchmaking import challenge_tier_allowed
import narrative as _N

# Known scout-attendance lines, used to detect the line reliably in narrative
# output. Keyword matching (e.g. "scout" in text) is NOT reliable here - about
# 40% of the multi-scout flavor lines deliberately avoid the word "scout" for
# variety (e.g. "watchful eyes", "interested observers").
def _expected_scout_lines(scout_names: list) -> list:
    """All possible rendered scout-attendance lines for this scout list,
    mirroring narrative.get_scout_flavor_line()'s single-vs-multi logic."""
    if not scout_names:
        return []
    if len(scout_names) == 1:
        return [t.format(mgr=scout_names[0]) for t in _N._SCOUT_FLAVOR_SINGLE]
    return list(_N._SCOUT_FLAVOR_MULTI)

# ─────────────────────────────────────────────────────────────────────────────
# DATA SETUP
# ─────────────────────────────────────────────────────────────────────────────

# All skills: core non-weapon skills + all weapon skills
CORE_SKILLS = [
    "parry", "dodge", "initiative", "lunge", "feint",
    "slash", "charge", "strike", "sweep", "throw", "brawl", "disarm", "acrobatics",
    "riposte", "bash", "cleave",
]

# Add all weapon skills to the display list
WEAPON_SKILLS = sorted(set(
    w.skill_key for w in WEAPONS.values() if w.skill_key != "open_hand"
))

ALL_SKILLS = CORE_SKILLS + WEAPON_SKILLS

WEAPON_DISPLAY_NAMES = sorted(
    w.display for w in WEAPONS.values() if w.skill_key != "open_hand"
) + ["Open Hand"]

ARMOR_NAMES   = [k for k in ARMOR_PIECES if "Cap" not in k and "Helm" not in k
                 and k not in ("Camail", "Full Helm", "None")]
HELM_NAMES    = [k for k in ARMOR_PIECES if k not in ARMOR_NAMES] + ["None"]
RACE_NAMES    = sorted(list_playable_races())
ALL_STYLES    = FIGHTING_STYLES
ALL_TRIGGERS  = TRIGGERS
ALL_AIM       = AIM_DEFENSE_POINTS


def _load_all_warriors():
    """Load every living warrior from all team saves, return sorted list."""
    try:
        teams = load_all_teams()
    except Exception:
        return []
    warriors = []
    for team in teams:
        pool = team.warriors.values() if isinstance(team.warriors, dict) else team.warriors
        for w in pool:
            if w and hasattr(w, "name") and not getattr(w, "is_dead", False):
                w.team_name = getattr(team, "team_name", "") or ""
                w.manager_name = getattr(team, "manager_name", "") or ""
                warriors.append(w)
    warriors.sort(key=lambda w: w.name)
    return warriors


def _weapon_skill_key(display_name: str) -> str:
    """Convert display name to the skill key combat uses (snake_case of display)."""
    return display_name.lower().replace(" ", "_").replace("&", "and").replace("'", "")


# Random matchups never pick warriors owned by these managers (your own teams: the Hub passes BS_MANAGER).
MY_MANAGER_NAMES = {n.strip().lower() for n in os.environ.get("BS_MANAGER", "").split(",") if n.strip()}


def _eligible_opponent_pool(all_warriors: list, reference_warrior, exclude_name: str = None) -> list:
    """
    Returns warriors that are a "legitimate" matchup for reference_warrior, using
    the SAME recognition-tier rule the real turn-to-turn matchmaker uses to pick
    opponents (matchmaking.py's STEP 6 standard P-vs-P matching and regular
    challenges both gate on challenge_tier_allowed()/get_warrior_tier()).

    Tier rule (mirrors challenge_tier_allowed exactly): an opponent is eligible
    only if their recognition-based tier is the SAME tier as reference_warrior's,
    or exactly ONE tier above it (e.g. a Veteran can only be matched against
    other Veterans or Experts - never a tier below, and never two tiers above).
    Tiers, highest to lowest: Champion, Elites, Experts, Veterans, Adepts,
    Initiates, Rookies, Recruits.

    Within the tier pool, opponents are further narrowed to similar experience
    (total fights within 2-3 of the reference warrior) whenever possible; see
    _narrow_by_experience.

    Always excludes reference_warrior itself so a warrior never gets matched
    against a copy of themselves.
    """
    exclude = {reference_warrior.name} if reference_warrior else set()
    if exclude_name:
        exclude.add(exclude_name)

    def _mine(w):
        return (getattr(w, "manager_name", "") or "").strip().lower() in MY_MANAGER_NAMES

    if not reference_warrior:
        return [w for w in all_warriors if w.name not in exclude and not _mine(w)]

    ref_tier = get_warrior_tier(reference_warrior)
    tier_pool = [
        w for w in all_warriors
        if w.name not in exclude and not _mine(w) and challenge_tier_allowed(ref_tier, get_warrior_tier(w))
    ]
    return _narrow_by_experience(tier_pool, reference_warrior)


# Random opponents should have about the same number of fights as the reference
# warrior (a 0-0-0 rookie meets someone with 2 fights or fewer, not a 30-fight vet).
EXPERIENCE_WINDOW = 2          # preferred: within 2 fights either way
EXPERIENCE_WINDOW_WIDE = 3     # widened if the preferred band is nearly empty
EXPERIENCE_MIN_POOL = 3        # fewest opponents before widening
EXPERIENCE_NEAREST_FALLBACK = 10   # at the top ranks: just take the closest this many


def _narrow_by_experience(pool: list, reference_warrior) -> list:
    """Keep opponents whose fight count is close to reference_warrior's.

    Tries +/-2 fights, then +/-3. If that still leaves too few (the top ranks,
    where nobody has similar experience), falls back to the closest-experience
    warriors in the tier pool so a matchup is always possible.
    """
    if not reference_warrior or not pool:
        return pool
    ref = getattr(reference_warrior, "total_fights", 0) or 0
    diff = lambda w: abs((getattr(w, "total_fights", 0) or 0) - ref)
    for window in (EXPERIENCE_WINDOW, EXPERIENCE_WINDOW_WIDE):
        close = [w for w in pool if diff(w) <= window]
        if len(close) >= EXPERIENCE_MIN_POOL:
            return close
    return sorted(pool, key=diff)[:EXPERIENCE_NEAREST_FALLBACK]


# ─────────────────────────────────────────────────────────────────────────────
# THEME
# ─────────────────────────────────────────────────────────────────────────────
# Single source of truth for colors/fonts so every widget looks consistent.
# Kept as plain module-level constants (not a class) since nothing here needs
# state — just values other builders read.

class Color:
    # The Manager Hub palette (rb_theme): dark stone panels, brass headings, blood-red actions.
    APP_BG      = T.PIT
    PANEL_BG    = T.SLAB
    HEADER_BG   = T.PIT
    HEADER_FG   = T.BRASS
    HEADER_SUB  = T.DUST
    ACCENT      = T.BLOOD
    ACCENT_DARK = "#8E1D17"
    GOLD        = T.BRASS_DK
    GOLD_DARK   = "#6F5419"
    TEXT        = T.BONE
    TEXT_ON_DARK  = T.BONE
    MUTED       = T.DUST
    MUTED_ON_DARK = T.DUST
    BORDER      = T.EDGE
    ROW_ALT     = "#2A221D"
    SUCCESS     = "#8FC27A"          # green text on dark
    SUCCESS_FILL = "#3C6B2E"         # green box with cream text
    SUCCESS_BG  = T.GOOD_BG
    DANGER      = T.BLOOD_TXT        # red text on dark
    DANGER_FILL = T.BLOOD            # red box with cream text
    DANGER_BG   = T.BAD_BG
    WARN        = T.BRASS
    WARN_BG     = "#33290F"
    NEUTRAL_BG  = T.STONE
    DISABLED_FG = "#6B6153"
    CREAM       = "#F3E6C8"


FONT_FAMILY  = T.FONT_UI
FONT_DISPLAY = T.FONT_SERIF
F_H1     = (FONT_DISPLAY, 17, "bold")
F_H2     = (FONT_FAMILY, 10)
F_LABEL  = (FONT_FAMILY, 9, "bold")
F_BODY   = (FONT_FAMILY, 9)
F_SMALL  = (FONT_FAMILY, 8)
F_STAT   = (FONT_FAMILY, 15, "bold")
F_STAT_LBL = (FONT_FAMILY, 8, "bold")
F_MONO   = ("Consolas", 9)
F_MONO_SM = ("Consolas", 8)


def setup_style(root: tk.Tk) -> ttk.Style:
    """The Hub theme, plus the named styles this window uses (cards, field labels, muted text ...)."""
    T.apply(root)
    s = ttk.Style(root)
    C = Color
    s.configure("Card.TFrame", background=C.PANEL_BG)
    s.configure("RowOdd.TFrame", background=C.PANEL_BG)
    s.configure("RowEven.TFrame", background=C.ROW_ALT)
    s.configure("Card.TLabel", background=C.PANEL_BG, foreground=C.TEXT, font=F_BODY)
    s.configure("Muted.TLabel", background=C.APP_BG, foreground=C.MUTED_ON_DARK, font=F_SMALL)
    s.configure("CardMuted.TLabel", background=C.PANEL_BG, foreground=C.MUTED, font=F_SMALL)
    s.configure("FieldLabel.TLabel", background=C.PANEL_BG, foreground=C.TEXT, font=F_LABEL)
    s.configure("SectionTitle.TLabel", background=C.APP_BG, foreground=C.HEADER_FG, font=(FONT_DISPLAY, 11, "bold"))
    s.configure("Card.TLabelframe", background=C.PANEL_BG, bordercolor=C.BORDER, relief="solid", borderwidth=1)
    s.configure("Card.TLabelframe.Label", background=C.PANEL_BG, foreground=T.BRASS, font=(FONT_FAMILY, 9, "bold"))
    s.configure("Secondary.TButton", background=C.NEUTRAL_BG, foreground=C.TEXT, bordercolor=C.BORDER, padding=(8, 5))
    s.map("Secondary.TButton", background=[("active", T.STONE_HI), ("pressed", C.BORDER)])
    s.configure("TCheckbutton", background=C.APP_BG, foreground=C.TEXT_ON_DARK, font=F_BODY)
    s.map("TCheckbutton", foreground=[("active", C.HEADER_FG)], background=[("active", C.APP_BG)])
    s.configure("Card.TCheckbutton", background=C.PANEL_BG, foreground=C.TEXT, font=F_BODY)
    s.map("Card.TCheckbutton", background=[("active", C.PANEL_BG)])
    s.configure("TNotebook", background=C.PANEL_BG, borderwidth=0, tabmargins=(2, 4, 2, 0))
    s.configure("TNotebook.Tab", font=(FONT_FAMILY, 9, "bold"), padding=(14, 7), background=C.NEUTRAL_BG, foreground=C.MUTED)
    s.map("TNotebook.Tab", background=[("selected", C.PANEL_BG)], foreground=[("selected", C.HEADER_FG)])
    return s


class Badge(ttk.Frame):
    """Small colored pill used for pass/fail-style status readouts."""

    def __init__(self, parent, text: str = "", fg=Color.MUTED, bg=Color.NEUTRAL_BG, **kwargs):
        super().__init__(parent, style="Card.TFrame", **kwargs)
        self._label = tk.Label(self, text=text, font=(FONT_FAMILY, 9, "bold"),
                                fg=fg, bg=bg, padx=10, pady=3)
        self._label.pack()

    def set(self, text: str, fg=Color.MUTED, bg=Color.NEUTRAL_BG):
        self._label.config(text=text, fg=fg, bg=bg)


class StatTile(ttk.Frame):
    """One scoreboard number: big value on top, small caption below."""

    def __init__(self, parent, caption: str, value_font=F_STAT, **kwargs):
        super().__init__(parent, style="Card.TFrame", **kwargs)
        self._value_var = tk.StringVar(value="—")
        self._value_lbl = tk.Label(self, textvariable=self._value_var, font=value_font,
                                    fg=Color.TEXT, bg=Color.PANEL_BG)
        self._value_lbl.pack(anchor="center", pady=(4, 0))
        ttk.Label(self, text=caption.upper(), style="CardMuted.TLabel",
                  font=F_STAT_LBL).pack(anchor="center", pady=(0, 6))

    def set(self, value: str, color=Color.TEXT):
        self._value_var.set(value)
        self._value_lbl.config(fg=color)


# ─────────────────────────────────────────────────────────────────────────────
# FIGHTER PANEL
# ─────────────────────────────────────────────────────────────────────────────

class FighterPanel(ttk.Frame):
    """One fighter's configuration — left or right side of the sandbox."""

    ACCENT_A = Color.GOLD
    ACCENT_B = Color.DANGER_FILL

    def __init__(self, parent, label: str, all_warriors: list, is_fighter_b: bool = False, **kwargs):
        super().__init__(parent, style="Card.TFrame", **kwargs)
        self._all_warriors = all_warriors
        self._warrior_map  = {w.name: w for w in all_warriors}
        self._skill_vars   = {}   # skill_name -> IntVar
        self._strat_vars   = []   # list of dicts per strategy row
        self._is_fighter_b = is_fighter_b  # Track if this is Fighter B panel
        self._parent_ref = parent  # Keep reference to get Fighter A if needed
        self._accent = self.ACCENT_B if is_fighter_b else self.ACCENT_A

        self._build(label)

    # ── BUILD UI ─────────────────────────────────────────────────────────────

    def _build(self, label: str):
        self.configure(padding=0)

        # ── Colored header bar with fighter name + warrior selector ────────
        head = tk.Frame(self, bg=self._accent)
        head.pack(fill=tk.X)
        tk.Label(head, text=label, font=(FONT_DISPLAY, 12, "bold"), fg=Color.CREAM,
                 bg=self._accent).pack(side=tk.LEFT, padx=10, pady=8)

        body = ttk.Frame(self, style="Card.TFrame", padding=10)
        body.pack(fill=tk.BOTH, expand=True)

        sel_frame = ttk.Frame(body, style="Card.TFrame")
        sel_frame.pack(fill=tk.X, pady=(0, 6))

        ttk.Label(sel_frame, text="Warrior", style="FieldLabel.TLabel").grid(row=0, column=0, sticky="w")
        self._warrior_var = tk.StringVar()
        names = [w.name for w in self._all_warriors]
        self._warrior_cb = ttk.Combobox(sel_frame, textvariable=self._warrior_var,
                                         values=names, state="readonly", width=26)
        self._warrior_cb.grid(row=1, column=0, sticky="w", pady=(2, 0))
        self._warrior_cb.bind("<<ComboboxSelected>>", self._on_warrior_selected)

        if self._is_fighter_b:
            ttk.Button(sel_frame, text="Random matchup", style="Secondary.TButton",
                       command=self._select_random_matchup).grid(row=1, column=1, sticky="w", padx=(8, 0), pady=(2, 0))

        self._info_var = tk.StringVar(value="No warrior selected yet.")
        ttk.Label(sel_frame, textvariable=self._info_var, style="CardMuted.TLabel"
                  ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))

        # ── Tabbed sections: Gear / Strategies / Skills / Attributes ────────
        tabs = ttk.Notebook(body)
        tabs.pack(fill=tk.BOTH, expand=True, pady=(6, 0))

        gear_tab  = ttk.Frame(tabs, style="Card.TFrame", padding=12)
        strat_tab = ttk.Frame(tabs, style="Card.TFrame", padding=12)
        skill_tab = ttk.Frame(tabs, style="Card.TFrame", padding=12)
        attr_tab  = ttk.Frame(tabs, style="Card.TFrame", padding=12)
        tabs.add(gear_tab, text="Gear & Race")
        tabs.add(attr_tab, text="Attributes")
        tabs.add(strat_tab, text="Strategies")
        tabs.add(skill_tab, text="Skills")

        self._build_gear_tab(gear_tab)
        self._build_attributes_tab(attr_tab)
        self._build_strategy_tab(strat_tab)
        self._build_skill_tab(skill_tab)

    def _build_gear_tab(self, parent):
        gear_rows = [
            ("Primary Weapon",   "_primary_var",   WEAPON_DISPLAY_NAMES, 26),
            ("Secondary Weapon", "_secondary_var",  ["Open Hand"] + WEAPON_DISPLAY_NAMES, 26),
            ("Backup Weapon",    "_backup_var",     ["None"] + WEAPON_DISPLAY_NAMES, 26),
            ("Armor",            "_armor_var",      ARMOR_NAMES,          20),
            ("Helm",             "_helm_var",       HELM_NAMES,           20),
        ]
        for i, (row_label, attr, options, width) in enumerate(gear_rows):
            ttk.Label(parent, text=row_label, style="FieldLabel.TLabel").grid(
                row=i, column=0, sticky="w", pady=5, padx=(0, 10))
            var = tk.StringVar()
            setattr(self, attr, var)
            ttk.Combobox(parent, textvariable=var, values=options, state="readonly",
                         width=width).grid(row=i, column=1, sticky="w", pady=5)

        ttk.Label(parent, text="Drawn automatically if disarmed and no backup is already in hand",
                  style="CardMuted.TLabel").grid(row=2, column=2, sticky="w", padx=(10, 0))

        # Bind primary weapon change so weapon skill label updates
        self._primary_var.trace_add("write", self._on_weapon_changed)

        # Race override
        r = len(gear_rows)
        ttk.Label(parent, text="Race", style="FieldLabel.TLabel").grid(
            row=r, column=0, sticky="w", pady=5, padx=(0, 10))
        self._race_var = tk.StringVar()
        ttk.Combobox(parent, textvariable=self._race_var, values=RACE_NAMES,
                     state="readonly", width=18).grid(row=r, column=1, sticky="w", pady=5)
        ttk.Label(parent, text="Changes max HP & racial traits", style="CardMuted.TLabel"
                  ).grid(row=r + 1, column=0, columnspan=2, sticky="w")

    def _build_attributes_tab(self, parent):
        ttk.Label(parent, text="Core Attributes", style="FieldLabel.TLabel").pack(anchor="w", pady=(0, 12))

        # Store attribute value labels so they can be updated when a warrior is selected
        self._attr_value_labels = {}

        # Create a 2-column grid layout for attributes (3 per column)
        attr_frame = ttk.Frame(parent, style="Card.TFrame")
        attr_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 16))

        attrs = [
            ("Strength", "strength"),
            ("Dexterity", "dexterity"),
            ("Constitution", "constitution"),
            ("Intelligence", "intelligence"),
            ("Presence", "presence"),
            ("Size", "size"),
        ]

        # Left and right columns
        left_col = ttk.Frame(attr_frame, style="Card.TFrame")
        left_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))

        right_col = ttk.Frame(attr_frame, style="Card.TFrame")
        right_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0))

        for i, (label_text, attr_key) in enumerate(attrs):
            col = left_col if i < 3 else right_col

            # Create a container frame for each attribute with a background
            attr_box = tk.Frame(col, bg=Color.NEUTRAL_BG, relief=tk.RAISED, borderwidth=1)
            attr_box.pack(fill=tk.X, pady=6, padx=2, ipady=6, ipadx=6)

            # Label on left
            tk.Label(attr_box, text=f"{label_text}", font=(FONT_FAMILY, 10, "bold"),
                    fg=Color.TEXT, bg=Color.NEUTRAL_BG).pack(side=tk.LEFT, anchor="w")

            # Value on right - large and prominent
            value_var = tk.StringVar(value="—")
            self._attr_value_labels[attr_key] = value_var
            value_label = tk.Label(attr_box, textvariable=value_var, font=(FONT_DISPLAY, 18, "bold"),
                                  fg=Color.ACCENT, bg=Color.NEUTRAL_BG, width=3, anchor="e")
            value_label.pack(side=tk.RIGHT, anchor="e", padx=(10, 0))

        # Derived stats section
        ttk.Label(parent, text="Derived Stats", style="FieldLabel.TLabel").pack(anchor="w", pady=(0, 10))

        derived_frame = ttk.Frame(parent, style="Card.TFrame")
        derived_frame.pack(fill=tk.X)

        self._max_hp_var = tk.StringVar(value="—")
        self._max_endurance_var = tk.StringVar(value="—")

        # HP box
        hp_box = tk.Frame(derived_frame, bg=Color.DANGER_FILL, relief=tk.RAISED, borderwidth=1)
        hp_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6), ipady=8, ipadx=8)
        tk.Label(hp_box, text="MAX HP", font=(FONT_FAMILY, 9, "bold"),
                fg=Color.CREAM, bg=Color.DANGER_FILL).pack(anchor="w")
        tk.Label(hp_box, textvariable=self._max_hp_var, font=(FONT_DISPLAY, 22, "bold"),
                fg=Color.CREAM, bg=Color.DANGER_FILL).pack(anchor="w")

        # Endurance box
        end_box = tk.Frame(derived_frame, bg=Color.SUCCESS_FILL, relief=tk.RAISED, borderwidth=1)
        end_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 0), ipady=8, ipadx=8)
        tk.Label(end_box, text="MAX ENDURANCE", font=(FONT_FAMILY, 9, "bold"),
                fg=Color.CREAM, bg=Color.SUCCESS_FILL).pack(anchor="w")
        tk.Label(end_box, textvariable=self._max_endurance_var, font=(FONT_DISPLAY, 22, "bold"),
                fg=Color.CREAM, bg=Color.SUCCESS_FILL).pack(anchor="w")

    def _build_strategy_tab(self, parent):
        ttk.Label(parent, text="Up to 6 conditional triggers, evaluated top to bottom.",
                  style="CardMuted.TLabel").pack(anchor="w", pady=(0, 8))

        grid = ttk.Frame(parent, style="Card.TFrame")
        grid.pack(fill=tk.X)

        hdr = ttk.Frame(grid, style="Card.TFrame")
        hdr.pack(fill=tk.X, pady=(0, 4))
        for col, w in [("Trigger", 16), ("Style", 20), ("Act", 4), ("Aim Point", 14), ("Defense Point", 14)]:
            ttk.Label(hdr, text=col, width=w, anchor="w", style="FieldLabel.TLabel").pack(side=tk.LEFT, padx=2)

        self._strat_vars = []
        for i in range(6):
            row = tk.Frame(grid, bg=Color.PANEL_BG if i % 2 == 0 else Color.ROW_ALT)
            row.pack(fill=tk.X, pady=1, ipady=2)
            tv = tk.StringVar(value="None")
            sv = tk.StringVar(value="Strike")
            av = tk.IntVar(value=5)
            aiv = tk.StringVar(value="Chest")
            dpv = tk.StringVar(value="None")
            ttk.Combobox(row, textvariable=tv, values=ALL_TRIGGERS,
                         state="readonly", width=14).pack(side=tk.LEFT, padx=2)
            ttk.Combobox(row, textvariable=sv, values=ALL_STYLES,
                         state="readonly", width=18).pack(side=tk.LEFT, padx=2)
            ttk.Spinbox(row, from_=0, to=10, textvariable=av, width=3).pack(side=tk.LEFT, padx=2)
            ttk.Combobox(row, textvariable=aiv, values=ALL_AIM,
                         state="readonly", width=12).pack(side=tk.LEFT, padx=2)
            ttk.Combobox(row, textvariable=dpv, values=ALL_AIM,
                         state="readonly", width=12).pack(side=tk.LEFT, padx=2)
            self._strat_vars.append({"trigger": tv, "style": sv, "activity": av, "aim": aiv, "defense": dpv})

    def _build_skill_tab(self, parent):
        # Weapon skill row (label changes with weapon selection)
        self._wpn_skill_label = tk.StringVar(value="Weapon Skill")
        wpn_row = tk.Frame(parent, bg=Color.SUCCESS_BG)
        wpn_row.pack(fill=tk.X, pady=(0, 10), ipady=4)
        tk.Label(wpn_row, textvariable=self._wpn_skill_label, font=(FONT_FAMILY, 9, "bold"),
                 fg=Color.SUCCESS, bg=Color.SUCCESS_BG).pack(side=tk.LEFT, padx=(6, 8))
        self._wpn_skill_var = tk.IntVar(value=0)
        ttk.Spinbox(wpn_row, from_=0, to=9, textvariable=self._wpn_skill_var,
                    width=3).pack(side=tk.LEFT)
        tk.Label(wpn_row, text="(0 = warrior's actual value)", font=F_SMALL,
                 fg=Color.SUCCESS, bg=Color.SUCCESS_BG).pack(side=tk.LEFT, padx=8)

        ttk.Label(parent, text="All Skills  (0 = use warrior's real value)", style="FieldLabel.TLabel"
                  ).pack(anchor="w", pady=(0, 4))

        # All skills in a 3-column scrollable grid
        grid_frame = ttk.Frame(parent, style="Card.TFrame")
        grid_frame.pack(fill=tk.BOTH, expand=True, pady=2)

        canvas = tk.Canvas(grid_frame, bg=Color.PANEL_BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(grid_frame, orient="vertical", command=canvas.yview)
        scrollable_frame = ttk.Frame(canvas, style="Card.TFrame")

        scrollable_frame.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )

        canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        self._skill_vars = {}
        for i, skill in enumerate(ALL_SKILLS):
            col = i % 3
            row_n = i // 3
            ttk.Label(scrollable_frame, text=f"{skill}:", width=14, anchor="e",
                      style="Card.TLabel").grid(row=row_n, column=col * 2, sticky="e", padx=(4, 0), pady=2)
            var = tk.IntVar(value=0)
            self._skill_vars[skill] = var
            ttk.Spinbox(scrollable_frame, from_=0, to=9, textvariable=var,
                        width=3).grid(row=row_n, column=col * 2 + 1, padx=(2, 8), pady=2)

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # Reset button
        ttk.Button(parent, text="Reset skills to warrior's actual values", style="Secondary.TButton",
                   command=self._reset_skills).pack(anchor="w", pady=(8, 0))

    # ── EVENTS ───────────────────────────────────────────────────────────────

    def _on_warrior_selected(self, _event=None):
        name = self._warrior_var.get()
        w = self._warrior_map.get(name)
        if not w:
            return
        race_name = w.race.name if hasattr(w.race, "name") else str(w.race)
        self._info_var.set(
            f"{race_name}  •  {w.wins}W-{w.losses}L  •  HP {w.max_hp}  •  {w.primary_weapon}"
        )
        # Populate gear
        self._primary_var.set(w.primary_weapon)
        self._secondary_var.set(w.secondary_weapon or "Open Hand")
        self._backup_var.set(getattr(w, "backup_weapon", None) or "None")
        self._armor_var.set(w.armor or "Leather")
        self._helm_var.set(w.helm or "None")
        self._race_var.set(race_name)

        # Populate strategies
        strats = w.strategies if hasattr(w, "strategies") and w.strategies else []
        for i, sv in enumerate(self._strat_vars):
            if i < len(strats):
                s = strats[i]
                sv["trigger"].set(getattr(s, "trigger", "None"))
                sv["style"].set(getattr(s, "style", "Strike"))
                sv["activity"].set(getattr(s, "activity", 5))
                sv["aim"].set(getattr(s, "aim_point", "Chest"))
                sv["defense"].set(getattr(s, "defense_point", "None"))
            else:
                sv["trigger"].set("None")
                sv["style"].set("Strike")
                sv["activity"].set(5)
                sv["aim"].set("Chest")
                sv["defense"].set("None")

        self._reset_skills()

        # Populate attributes
        for attr_key in self._attr_value_labels:
            val = getattr(w, attr_key, 0)
            self._attr_value_labels[attr_key].set(str(val))

        # Calculate and update derived stats
        base_hp = math.ceil((w.constitution * 2.5 + w.strength + w.size) * 1.8)
        self._max_hp_var.set(str(base_hp))

        con_bonus = int((w.constitution - 10) * 0.25)
        endurance = (w.constitution * 5) + (w.strength * 2) + w.intelligence + con_bonus
        self._max_endurance_var.set(str(endurance))

    def _on_weapon_changed(self, *_args):
        wpn_display = self._primary_var.get()
        try:
            wpn = get_weapon(wpn_display)
            label = f"{wpn.display} Skill"
        except Exception:
            label = "Weapon Skill"
        self._wpn_skill_label.set(label)

    def _reset_skills(self):
        """Populate skill spinboxes from the currently selected warrior's real values."""
        name = self._warrior_var.get()
        w = self._warrior_map.get(name)
        if not w:
            for var in self._skill_vars.values():
                var.set(0)
            self._wpn_skill_var.set(0)
            return
        for skill, var in self._skill_vars.items():
            var.set(w.skills.get(skill, 0))
        # Weapon skill: use skill_key derived from selected weapon, fallback to primary_weapon
        wpn_display = self._primary_var.get() or w.primary_weapon
        try:
            wpn_obj = get_weapon(wpn_display)
            val = w.skills.get(wpn_obj.skill_key, 0)
        except Exception:
            val = 0
        self._wpn_skill_var.set(val)

    def _select_random_matchup(self):
        """
        Select a random opponent for Fighter B using the same recognition-tier
        rule the real turn matchmaker uses (same tier or one tier above), so
        the picked opponent is one Fighter A could actually be paired against
        in a real turn.
        """
        # This method should only be called for Fighter B
        if not self._is_fighter_b:
            return

        # Find Fighter A's warrior object (navigate up to parent to find panel_a)
        fighter_a = None
        try:
            top_pane = self._parent_ref
            while top_pane and not hasattr(top_pane, 'panel_a'):
                top_pane = getattr(top_pane, 'master', None)

            if top_pane and hasattr(top_pane, '_panel_a'):
                fighter_a_name = top_pane._panel_a._warrior_var.get()
                if fighter_a_name:
                    fighter_a = top_pane._panel_a._warrior_map.get(fighter_a_name)
        except Exception:
            fighter_a = None

        # Build pool of eligible opponents using the same recognition-tier rule
        # the real turn matchmaker uses (see _eligible_opponent_pool).
        pool = _eligible_opponent_pool(self._all_warriors, fighter_a, exclude_name=self._warrior_var.get())

        if not pool:
            messagebox.showwarning("No Opponents", "No suitable opponents found for random matchup.")
            return

        # Select random opponent
        random_warrior = random.choice(pool)
        self._warrior_var.set(random_warrior.name)
        self._on_warrior_selected()  # Trigger update

    # ── BUILD WARRIOR ─────────────────────────────────────────────────────────

    def build_warrior(self) -> Warrior:
        """
        Return a deep copy of the selected warrior with all overrides applied.
        Raises ValueError if no warrior is selected.
        """
        name = self._warrior_var.get()
        if not name:
            raise ValueError("No warrior selected")
        w = deepcopy(self._warrior_map[name])

        # Gear overrides
        primary_display = self._primary_var.get()
        w.primary_weapon   = primary_display
        w.secondary_weapon = self._secondary_var.get()
        backup_display     = self._backup_var.get()
        w.backup_weapon    = None if backup_display in ("None", "") else backup_display
        w.armor            = self._armor_var.get()
        w.helm             = self._helm_var.get()

        # Race override (recompute HP if changed)
        race_name = self._race_var.get()
        if race_name and race_name != w.race.name:
            w.race = get_race(race_name)
            # Recompute max_hp using the new race modifier (with 1.8x multiplier)
            base_hp = math.ceil((w.size + w.strength + (w.constitution * 2.5)) * 1.8)
            hp_bonus = w.race.modifiers.hp_bonus if hasattr(w.race, "modifiers") else 0
            w.max_hp = max(1, base_hp + hp_bonus)

        # Strategies — use rows where trigger is not "None" or where style differs from default
        strats = []
        for sv in self._strat_vars:
            trigger = sv["trigger"].get()
            style   = sv["style"].get()
            act     = sv["activity"].get()
            aim     = sv["aim"].get()
            defense = sv["defense"].get()
            strats.append(Strategy(
                trigger=trigger, style=style, activity=act,
                aim_point=aim, defense_point=defense,
            ))
        w.strategies = strats

        # Skill overrides — only apply non-zero values (0 means "keep warrior's real value")
        for skill, var in self._skill_vars.items():
            val = var.get()
            if val > 0:
                w.skills[skill] = val

        # Weapon skill override
        wpn_skill_val = self._wpn_skill_var.get()
        if wpn_skill_val > 0:
            # Apply under both the skill_key and the display-name key (in case combat uses either)
            try:
                wpn_obj = get_weapon(primary_display)
                w.skills[wpn_obj.skill_key] = wpn_skill_val
            except Exception:
                pass
            display_key = _weapon_skill_key(primary_display)
            w.skills[display_key] = wpn_skill_val

        return w


# ─────────────────────────────────────────────────────────────────────────────
# RESULTS PANEL
# ─────────────────────────────────────────────────────────────────────────────

class ResultsPanel(ttk.Frame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, style="Card.TFrame", **kwargs)
        self._build()

    def _build(self):
        head = tk.Frame(self, bg=Color.HEADER_BG)
        head.pack(fill=tk.X)
        tk.Label(head, text="Results", font=(FONT_DISPLAY, 12, "bold"), fg=Color.HEADER_FG,
                 bg=Color.HEADER_BG).pack(side=tk.LEFT, padx=10, pady=8)
        self._status_var = tk.StringVar(value="")
        tk.Label(head, textvariable=self._status_var, font=F_H2, fg=Color.HEADER_SUB,
                 bg=Color.HEADER_BG).pack(side=tk.LEFT, padx=6)

        body = ttk.Frame(self, style="Card.TFrame", padding=10)
        body.pack(fill=tk.BOTH, expand=True)

        # ── Scoreboard: big-number tiles instead of a wall of monospace text ──
        self._placeholder = ttk.Label(body, text="Run a fight to see results.", style="CardMuted.TLabel")
        self._placeholder.pack(anchor="w")

        self._scoreboard = ttk.Frame(body, style="Card.TFrame")
        for i in range(6):
            self._scoreboard.columnconfigure(i, weight=1)

        record_font = (FONT_FAMILY, 13, "bold")
        self._tile_a      = StatTile(self._scoreboard, "Fighter A record", value_font=record_font)
        self._tile_b      = StatTile(self._scoreboard, "Fighter B record", value_font=record_font)
        self._tile_fights = StatTile(self._scoreboard, "Fights run")
        self._tile_dur    = StatTile(self._scoreboard, "Avg duration")
        self._tile_deaths = StatTile(self._scoreboard, "Death rate")
        self._tile_hp     = StatTile(self._scoreboard, "Avg winner HP")
        for i, tile in enumerate([self._tile_a, self._tile_b, self._tile_fights,
                                   self._tile_dur, self._tile_deaths, self._tile_hp]):
            tile.grid(row=0, column=i, sticky="nsew", padx=3)

        # Events + scout status row
        self._badges_row = ttk.Frame(body, style="Card.TFrame")

        self._notebook = ttk.Notebook(body)
        self._notebook.pack(fill=tk.BOTH, expand=True, pady=(10, 0))

        self._narrative = scrolledtext.ScrolledText(self._notebook, height=22, font=F_MONO_SM,
                                                     wrap=tk.WORD, state="disabled",
                                                     bg=Color.PANEL_BG, fg=Color.TEXT, relief="flat",
                                                     borderwidth=0, padx=8, pady=6)
        self._notebook.add(self._narrative, text="Narrative")

        self._debug_log = scrolledtext.ScrolledText(self._notebook, height=22, font=F_MONO_SM,
                                                     wrap=tk.WORD, state="disabled",
                                                     bg=Color.PANEL_BG, fg=Color.TEXT, relief="flat",
                                                     borderwidth=0, padx=8, pady=6)
        self._notebook.add(self._debug_log, text="Debug Log (Endurance & Actions)")

        self._opponent_breakdown = scrolledtext.ScrolledText(self._notebook, height=22, font=F_MONO,
                                                              wrap=tk.WORD, state="disabled",
                                                              bg=Color.PANEL_BG, fg=Color.TEXT, relief="flat",
                                                              borderwidth=0, padx=8, pady=6)
        self._notebook.add(self._opponent_breakdown, text="Opponent Breakdown")

    @staticmethod
    def _rate_color(pct: float) -> str:
        if pct >= 55:
            return Color.SUCCESS
        if pct <= 45:
            return Color.DANGER
        return Color.TEXT

    def update(self, stats: dict, narrative: str, debug_log: str = ""):
        fa = stats["name_a"]
        fb = stats["name_b"]
        n  = stats["fights"]
        wa = stats["wins_a"]
        wb = stats["wins_b"]
        avg_min   = stats["total_min"] / n if n else 0
        avg_hp_w  = stats["winner_hp_sum"] / n if n else 0
        kills     = stats["kills"]

        opponent_stats = stats.get("opponent_stats") or {}
        fb_label = f"{fb} ({len(opponent_stats)} unique)" if stats.get("randomized") else fb
        a_kills  = stats.get("a_kills", 0)
        a_deaths = stats.get("a_deaths", 0)
        bleeds   = stats["events"].get("bleeds", 0)

        self._placeholder.pack_forget()
        self._scoreboard.pack(fill=tk.X, pady=(0, 4))
        self._status_var.set(
            f"{n} fight{'s' if n != 1 else ''} — {fa} vs {fb_label}   |   "
            f"{wa} wins - {wb} losses   |   "
            f"Kills {a_kills}  Deaths {a_deaths}   |   "
            f"Bleed events {bleeds}   |   "
            f"Avg. fight duration {avg_min:.1f}m"
        )

        wa_pct = wa / n * 100 if n else 0
        wb_pct = wb / n * 100 if n else 0
        self._tile_a.set(f"{wa}-{wb} ({wa_pct:.0f}%)", self._rate_color(wa_pct))
        self._tile_b.set(f"{wb}-{wa} ({wb_pct:.0f}%)", self._rate_color(wb_pct))
        self._tile_fights.set(str(n))
        self._tile_dur.set(f"{avg_min:.1f}m")
        death_pct = kills / n * 100 if n else 0
        self._tile_deaths.set(f"{death_pct:.0f}%", Color.DANGER if death_pct >= 20 else Color.TEXT)
        self._tile_hp.set(f"{avg_hp_w:.0f}%")

        for w in self._badges_row.winfo_children():
            w.destroy()
        self._badges_row.pack(fill=tk.X, pady=(8, 0))

        ev = stats["events"]
        for key, label in [("trips", "Trips"), ("wraps", "Arm-wraps"), ("bleeds", "Bleeds"),
                            ("disarms", "Disarms"), ("knockdowns", "Knockdowns")]:
            if ev.get(key, 0):
                Badge(self._badges_row, f"{label}: {ev[key]} ({ev[key]/n:.1f}/fight)",
                      fg=Color.TEXT, bg=Color.NEUTRAL_BG).pack(side=tk.LEFT, padx=(0, 6))

        scout_names = stats.get("scout_names", [])
        if scout_names:
            seen = stats.get("scout_line_seen", False)
            mode = "single-scout" if len(scout_names) == 1 else "multi-scout"
            if seen:
                Badge(self._badges_row, f"✓ Scout line seen ({', '.join(scout_names)}, {mode})",
                      fg=Color.SUCCESS, bg=Color.SUCCESS_BG).pack(side=tk.LEFT)
            else:
                Badge(self._badges_row, f"✗ Scout line NOT seen — check narrative ({mode})",
                      fg=Color.DANGER, bg=Color.DANGER_BG).pack(side=tk.LEFT)

        # Update Narrative tab
        self._narrative.config(state="normal")
        self._narrative.delete("1.0", tk.END)
        self._narrative.insert(tk.END, narrative or "(no narrative)")
        self._narrative.config(state="disabled")
        self._narrative.see("1.0")

        # Update Debug Log tab
        self._debug_log.config(state="normal")
        self._debug_log.delete("1.0", tk.END)
        self._debug_log.insert(tk.END, debug_log or "(no debug log)")
        self._debug_log.config(state="disabled")
        self._debug_log.see("1.0")

        # Update Opponent Breakdown tab - toughest opponents (lowest win rate for
        # Fighter A) first, so weaknesses against realistic opponents stand out.
        self._opponent_breakdown.config(state="normal")
        self._opponent_breakdown.delete("1.0", tk.END)
        if opponent_stats:
            rows = sorted(
                opponent_stats.items(),
                key=lambda kv: kv[1]["wins_a"] / kv[1]["fights"] if kv[1]["fights"] else 0,
            )
            lines = [f"{fa} vs randomized pool - by opponent, toughest first:\n",
                     f"  {'OPPONENT':<24} {'RACE':<12} {'MANAGER':<20} {'RECORD':<10} {'WON':>7}   WIN RATE",
                     "  " + "-" * 88]
            for name, s in rows:
                wr = (s["wins_a"] / s["fights"] * 100) if s["fights"] else 0
                won = f"{s['wins_a']}/{s['fights']}"
                lines.append(f"  {name[:24]:<24} {str(s.get('race', '?'))[:12]:<12} "
                             f"{str(s.get('manager', '?'))[:20]:<20} {s.get('record', '?'):<10} "
                             f"{won:>7}   {wr:5.1f}%")
            self._opponent_breakdown.insert(tk.END, "\n".join(lines))
        else:
            self._opponent_breakdown.insert(tk.END,
                "(Opponent randomization was off - all fights were against a single fixed opponent.)")
        self._opponent_breakdown.config(state="disabled")
        self._opponent_breakdown.see("1.0")


# ─────────────────────────────────────────────────────────────────────────────
# RESULTS WINDOW  (opens after every run: just the results, large and readable)
# ─────────────────────────────────────────────────────────────────────────────

def _verdict(pct: float):
    """(plain-English word, colour) for Fighter A's win rate."""
    if pct >= 65:
        return "a clear favorite", Color.SUCCESS
    if pct >= 55:
        return "a slight favorite", Color.SUCCESS
    if pct > 45:
        return "an even matchup", Color.TEXT
    if pct > 35:
        return "a slight underdog", Color.DANGER
    return "a clear underdog", Color.DANGER


def _sort_key(text):
    m = re.match(r"\s*(-?\d+(?:\.\d+)?)", str(text))
    return (0, float(m.group(1)), "") if m else (1, 0.0, str(text).lower())


def _make_sortable(tree, columns):
    """Click a column heading to sort by it (click again to reverse)."""
    state = {}

    def sort_by(col):
        reverse = state.get(col, False)
        items = [(_sort_key(tree.set(i, col)), i) for i in tree.get_children("")]
        items.sort(reverse=reverse)
        for pos, (_, iid) in enumerate(items):
            tree.move(iid, "", pos)
        state[col] = not reverse

    for c in columns:
        tree.heading(c, command=lambda c=c: sort_by(c))


def _table(parent, columns, headings, widths, anchors, stretch=(), height=10):
    """A themed table with a scrollbar; returns the Treeview."""
    fr = tk.Frame(parent, bg=Color.PANEL_BG)
    tv = ttk.Treeview(fr, columns=columns, show="headings", height=height,
                      style="Tight.Treeview", selectmode="browse")
    for c, hd, wd, an in zip(columns, headings, widths, anchors):
        tv.heading(c, text=hd)
        tv.column(c, width=wd, anchor=an, stretch=c in stretch)
    tv.tag_configure("good", background=T.GOOD_BG)
    tv.tag_configure("bad", background=T.BAD_BG)
    sb = ttk.Scrollbar(fr, orient="vertical", command=tv.yview)
    tv.configure(yscrollcommand=sb.set)
    tv.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    _make_sortable(tv, columns)
    tv._frame = fr
    return tv


class ResultsWindow(tk.Toplevel):
    """The results of one run on their own: verdict, scoreboard, opponents, and every fight's story."""

    def __init__(self, master, title: str):
        super().__init__(master)
        self.title(title)
        self.configure(bg=Color.APP_BG)
        try:
            T.set_window_icon(self)
        except Exception:
            pass
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(1240, sw - 60), min(860, sh - 90)
        self.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2), 20))
        self.minsize(min(900, w), min(600, h))
        self._summary_text = ""

    # ── build / rebuild ──────────────────────────────────────────────────────
    def show(self, stats: dict, fights: list, run_no: int):
        for child in self.winfo_children():
            child.destroy()
        fa, fb = stats["name_a"], stats["name_b"]
        n = len(fights)
        wa, wb = stats["wins_a"], stats["wins_b"]
        draws = max(0, n - wa - wb)
        pct = wa / n * 100 if n else 0.0
        opp = stats.get("opponent_stats") or {}
        mins = [f["minutes"] for f in fights] or [0]
        avg_min = sum(mins) / len(mins)
        avg_hp = stats["winner_hp_sum"] / n if n else 0.0
        kills, a_kills, a_deaths = stats["kills"], stats.get("a_kills", 0), stats.get("a_deaths", 0)
        word, vcol = _verdict(pct)

        # Buttons first so they stay visible at the bottom.
        bottom = tk.Frame(self, bg=Color.APP_BG)
        bottom.pack(side=tk.BOTTOM, fill=tk.X, padx=14, pady=(0, 10))
        ttk.Button(bottom, text="Close", style="Secondary.TButton", command=self.destroy).pack(side=tk.RIGHT)
        self._copy_btn = ttk.Button(bottom, text="Copy summary", style="Secondary.TButton", command=self._copy)
        self._copy_btn.pack(side=tk.RIGHT, padx=(0, 8))
        tk.Label(bottom, text="Closing this window does not stop anything; the next run opens it again.",
                 font=F_SMALL, fg=Color.MUTED, bg=Color.APP_BG).pack(side=tk.LEFT)

        # Header
        head = tk.Frame(self, bg=Color.HEADER_BG)
        head.pack(fill=tk.X)
        tk.Label(head, text=f"{fa}  vs  {fb}", font=(FONT_DISPLAY, 19, "bold"),
                 fg=Color.HEADER_FG, bg=Color.HEADER_BG).pack(anchor="w", padx=18, pady=(12, 0))
        bits = [f"Run {run_no}", f"{n} fight{'s' if n != 1 else ''}"]
        if stats.get("randomized"):
            bits.append(f"random opponents ({len(opp)} different warrior{'s' if len(opp) != 1 else ''})")
        bits.append(f"seed {stats['seed']}" if stats.get("seed") else "random seed")
        if stats.get("scout_names"):
            bits.append("scouted by " + ", ".join(stats["scout_names"]))
        bits.append("finished " + stats.get("finished", ""))
        tk.Label(head, text="   ·   ".join(bits), font=F_H2, fg=Color.HEADER_SUB,
                 bg=Color.HEADER_BG).pack(anchor="w", padx=18, pady=(0, 10))
        tk.Frame(self, bg=Color.ACCENT, height=2).pack(fill=tk.X)

        body = tk.Frame(self, bg=Color.APP_BG)
        body.pack(fill=tk.BOTH, expand=True, padx=14, pady=10)

        # Plain-English verdict
        tint = Color.SUCCESS_BG if pct > 55 else Color.DANGER_BG if pct < 45 else Color.NEUTRAL_BG
        verdict = f"{fa} won {wa} of {n} fights ({pct:.0f}%): {word}."
        tk.Label(body, text=verdict, font=(FONT_FAMILY, 13, "bold"), fg=vcol, bg=tint,
                 anchor="w", padx=14, pady=10).pack(fill=tk.X)
        if n < 10:
            tk.Label(body, text=f"Only {n} fight{'s' if n != 1 else ''}, so this is a rough read. "
                                "Run 50 or 100 for a steadier number.",
                     font=F_SMALL, fg=Color.MUTED, bg=Color.APP_BG, anchor="w").pack(fill=tk.X, pady=(2, 0))

        # Scoreboard
        board = ttk.Frame(body, style="Card.TFrame", padding=(6, 4))
        board.pack(fill=tk.X, pady=(10, 8))
        for i in range(6):
            board.columnconfigure(i, weight=1)
        rec_font = (FONT_FAMILY, 14, "bold")
        tiles = [
            ("Fighter A record", f"{wa}-{wb}" + (f" ({draws} draw)" if draws else "") + f"  {pct:.0f}%",
             ResultsPanel._rate_color(pct), rec_font),
            ("Fighter B record", f"{wb}-{wa}" + (f" ({draws} draw)" if draws else "") + f"  {100 * wb / n if n else 0:.0f}%",
             ResultsPanel._rate_color(100 * wb / n if n else 0), rec_font),
            ("Fights run", str(n), Color.TEXT, F_STAT),
            ("Avg duration", f"{avg_min:.1f} min", Color.TEXT, F_STAT),
            ("Death rate", f"{kills / n * 100 if n else 0:.0f}%",
             Color.DANGER if n and kills / n >= 0.2 else Color.TEXT, F_STAT),
            ("Avg winner HP left", f"{avg_hp:.0f}%", Color.TEXT, F_STAT),
        ]
        for i, (cap, val, col, fnt) in enumerate(tiles):
            t = StatTile(board, cap, value_font=fnt)
            t.set(val, col)
            t.grid(row=0, column=i, sticky="nsew", padx=3)

        nb = ttk.Notebook(body)
        nb.pack(fill=tk.BOTH, expand=True)

        # ── Overview ─────────────────────────────────────────────────────────
        ov = ttk.Frame(nb, style="Card.TFrame", padding=16)
        nb.add(ov, text="Overview")
        bar = tk.Canvas(ov, height=32, bg=Color.PANEL_BG, highlightthickness=0)
        bar.pack(fill=tk.X)
        bar.bind("<Configure>", lambda e, b=bar: self._draw_bar(b, fa, fb, wa, wb, draws))

        def fact(text, color=Color.TEXT, top=8):
            tk.Label(ov, text=text, font=(FONT_FAMILY, 10), fg=color, bg=Color.PANEL_BG, anchor="w",
                     justify="left", wraplength=1100).pack(fill=tk.X, pady=(top, 0))

        fact(f"Fights lasted {avg_min:.1f} minutes on average (shortest {min(mins):.1f}, longest {max(mins):.1f}).", top=14)
        fact(f"{fa} killed the opponent in {a_kills} fight{'s' if a_kills != 1 else ''} "
             f"and was killed in {a_deaths}.")
        fact(f"Winners finished with {avg_hp:.0f}% of their HP left on average. A low number means close fights.")

        ev = stats["events"]
        badges = ttk.Frame(ov, style="Card.TFrame")
        shown = False
        for key, label in [("trips", "Trips"), ("wraps", "Arm-wraps"), ("bleeds", "Bleeds"),
                           ("disarms", "Disarms"), ("knockdowns", "Knockdowns")]:
            if ev.get(key, 0):
                Badge(badges, f"{label}: {ev[key]} ({ev[key] / n:.1f}/fight)", fg=Color.TEXT,
                      bg=Color.NEUTRAL_BG).pack(side=tk.LEFT, padx=(0, 6))
                shown = True
        if stats.get("scout_names"):
            mode = "single-scout" if len(stats["scout_names"]) == 1 else "multi-scout"
            if stats.get("scout_line_seen"):
                Badge(badges, f"Scout line seen ({', '.join(stats['scout_names'])}, {mode})",
                      fg=Color.SUCCESS, bg=Color.SUCCESS_BG).pack(side=tk.LEFT)
            else:
                Badge(badges, f"Scout line NOT seen ({mode})", fg=Color.DANGER, bg=Color.DANGER_BG).pack(side=tk.LEFT)
            shown = True
        if shown:
            tk.Label(ov, text="Events across all fights", font=F_LABEL, fg=Color.HEADER_FG, bg=Color.PANEL_BG,
                     anchor="w").pack(fill=tk.X, pady=(16, 4))
            badges.pack(fill=tk.X)
        else:
            fact("No trips, bleeds, disarms or knockdowns happened in these fights.", Color.MUTED, top=16)

        # ── Opponents (random runs only) ─────────────────────────────────────
        rows = []
        if opp:
            rows = sorted(opp.items(), key=lambda kv: kv[1]["wins_a"] / kv[1]["fights"] if kv[1]["fights"] else 0)
            op = ttk.Frame(nb, style="Card.TFrame", padding=10)
            nb.add(op, text=f"Opponents ({len(rows)})")
            tk.Label(op, text=f"How {fa} did against each opponent, toughest first. Click a heading to sort.",
                     font=F_SMALL, fg=Color.MUTED, bg=Color.PANEL_BG, anchor="w").pack(fill=tk.X, pady=(0, 6))
            tv = _table(op, ("opp", "race", "mgr", "rec", "won", "rate"),
                        ("Opponent", "Race", "Manager", "Record (W-L-K)", "A won", "A win rate"),
                        (230, 110, 170, 120, 80, 100), ("w", "w", "w", "center", "center", "center"),
                        stretch=("opp",), height=14)
            tv._frame.pack(fill=tk.BOTH, expand=True)
            for name, s in rows:
                rate = s["wins_a"] / s["fights"] * 100 if s["fights"] else 0
                tag = "good" if rate >= 55 else "bad" if rate <= 45 else ""
                tv.insert("", "end", tags=(tag,) if tag else (), values=(
                    name, str(s.get("race", "?")), str(s.get("manager", "?")), s.get("record", "?"),
                    f"{s['wins_a']}/{s['fights']}", f"{rate:.0f}%"))

        # ── Fight by fight ───────────────────────────────────────────────────
        ff = ttk.Frame(nb, style="Card.TFrame", padding=8)
        nb.add(ff, text=f"Fight by fight ({n})")
        pane = tk.PanedWindow(ff, orient=tk.HORIZONTAL, sashwidth=6, sashrelief=tk.FLAT,
                              background=Color.PANEL_BG, bd=0)
        pane.pack(fill=tk.BOTH, expand=True)
        left = tk.Frame(pane, bg=Color.PANEL_BG)
        pane.add(left, minsize=380, width=560, stretch="never")
        tk.Label(left, text=f"Result is from {fa}'s side. Click a fight to read it.", font=F_SMALL,
                 fg=Color.MUTED, bg=Color.PANEL_BG, anchor="w").pack(fill=tk.X, pady=(0, 6))
        ftv = _table(left, ("n", "opp", "res", "min", "hp", "died"),
                     ("#", "Opponent", "Result", "Minutes", "Winner HP", "Death"),
                     (40, 170, 60, 70, 80, 60), ("center", "w", "center", "center", "center", "center"),
                     stretch=("opp",), height=16)
        ftv._frame.pack(fill=tk.BOTH, expand=True)
        for f in fights:
            res = "Draw" if f["a_won"] is None else "Won" if f["a_won"] else "Lost"
            tag = "good" if res == "Won" else "bad" if res == "Lost" else ""
            ftv.insert("", "end", iid=str(f["n"]), tags=(tag,) if tag else (), values=(
                f["n"], f["opponent"], res, f"{f['minutes']:.1f}",
                f"{f['hp']:.0f}%" if f["winner"] else "-", "Yes" if f["died"] else ""))

        right = tk.Frame(pane, bg=Color.PANEL_BG)
        pane.add(right, minsize=380, stretch="always")
        inner = ttk.Notebook(right)
        inner.pack(fill=tk.BOTH, expand=True)
        story = scrolledtext.ScrolledText(inner, font=("Consolas", 10), wrap=tk.WORD, state="disabled",
                                          bg=Color.PANEL_BG, fg=Color.TEXT, relief="flat", borderwidth=0,
                                          padx=14, pady=10, spacing1=2, spacing3=2)
        inner.add(story, text="Story")
        dbg = scrolledtext.ScrolledText(inner, font=F_MONO, wrap=tk.WORD, state="disabled",
                                        bg=Color.PANEL_BG, fg=Color.TEXT, relief="flat", borderwidth=0,
                                        padx=10, pady=8)
        inner.add(dbg, text="Debug log (endurance & actions)")
        by_n = {str(f["n"]): f for f in fights}

        def fill(widget, text):
            widget.config(state="normal")
            widget.delete("1.0", tk.END)
            widget.insert(tk.END, text)
            widget.config(state="disabled")
            widget.see("1.0")

        def on_select(_e=None):
            sel = ftv.selection()
            f = by_n.get(sel[0]) if sel else None
            if f:
                fill(story, f["narrative"] or "(no narrative)")
                fill(dbg, f["debug"] or "(no debug log)")

        ftv.bind("<<TreeviewSelect>>", on_select)
        if fights:
            ftv.selection_set("1")
            ftv.focus("1")
            on_select()

        # ── Plain-text copy ──────────────────────────────────────────────────
        lines = [f"{fa} vs {fb} - {n} fights", verdict,
                 f"Record {wa}-{wb}" + (f" ({draws} draws)" if draws else "") +
                 f" | avg {avg_min:.1f} min | death rate {kills / n * 100 if n else 0:.0f}% | winner HP left {avg_hp:.0f}%"]
        if rows:
            lines.append("")
            lines.append(f"{fa} vs each opponent, toughest first:")
            for name, s in rows:
                rate = s["wins_a"] / s["fights"] * 100 if s["fights"] else 0
                lines.append(f"  {name}: {s['wins_a']}/{s['fights']} ({rate:.0f}%)")
        self._summary_text = "\n".join(lines)

    def _draw_bar(self, bar, fa, fb, wa, wb, draws):
        bar.delete("all")
        width = max(bar.winfo_width(), 10)
        total = wa + wb + draws
        if not total:
            return
        x = 0
        for count, fill, label in ((wa, Color.GOLD, f"{fa}  {wa}"), (draws, Color.BORDER, f"draws  {draws}"),
                                   (wb, Color.DANGER_FILL, f"{fb}  {wb}")):
            if not count:
                continue
            seg = width * count / total
            bar.create_rectangle(x, 0, x + seg, 32, fill=fill, outline="")
            text = label if seg > 9 * len(label) else str(count)
            if seg > 22:
                bar.create_text(x + seg / 2, 16, text=text, fill=Color.CREAM, font=(FONT_FAMILY, 10, "bold"))
            x += seg

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append(self._summary_text)
        self._copy_btn.config(text="Copied")

        def restore():
            try:
                self._copy_btn.config(text="Copy summary")
            except tk.TclError:
                pass                                   # the window was closed meanwhile
        self.after(1500, restore)


# ─────────────────────────────────────────────────────────────────────────────
# MAIN APP
# ─────────────────────────────────────────────────────────────────────────────

class CombatSandbox:
    def __init__(self, root):
        self.root = root
        self.root.title("Bloodspire Combat Sandbox")
        setup_style(root)
        T.set_window_icon(root)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = min(1600, sw - 24), min(1000, sh - 70)
        self.root.geometry("%dx%d+%d+0" % (w, h, max(0, (sw - w) // 2)))
        self.root.minsize(min(1200, w), min(700, h))

        self._all_warriors = _load_all_warriors()
        if not self._all_warriors:
            messagebox.showerror("No Warriors", "Could not load any warriors from saves.")
            root.destroy()
            return

        self._last_narrative = ""
        self._run_no = 0
        self._results_window = None
        self._build()

    def _build(self):
        # ── Title bar (the Hub's masthead) ────────────────────────────────
        if not getattr(self, "_embedded", False):                 # the Spire sandbox puts this window in tabs
            T.Masthead(self.root, "Combat Sandbox").pack(fill=tk.X)
        ttk.Label(self.root, style="Muted.TLabel",
                  text=getattr(self, "_subtitle", None) or
                       f"{len(self._all_warriors)} warriors loaded - select two, adjust gear & skills, then run fights. "
                       "Read-only: nothing here changes the saves.").pack(anchor="w", padx=16, pady=(6, 0))

        content = ttk.Frame(self.root, padding=10)
        content.pack(fill=tk.BOTH, expand=True)

        # ── Run controls card ───────────────────────────────────────────
        ctrl_card = ttk.LabelFrame(content, text="Run Controls", padding=10)
        ctrl_card.pack(fill=tk.X, pady=(0, 8))

        run_row = ttk.Frame(ctrl_card)
        run_row.pack(fill=tk.X)

        ttk.Label(run_row, text="Run:", style="SectionTitle.TLabel").pack(side=tk.LEFT, padx=(0, 8))
        for n in [1, 5, 10, 25, 50, 100]:
            ttk.Button(run_row, text=f"{n} fight{'s' if n > 1 else ''}", style="Accent.TButton",
                       command=lambda n=n: self._run(n)).pack(side=tk.LEFT, padx=3)

        ttk.Separator(run_row, orient="vertical").pack(side=tk.LEFT, fill=tk.Y, padx=14)

        self._seed_var = tk.IntVar(value=0)
        ttk.Label(run_row, text="RNG seed (0=random):").pack(side=tk.LEFT)
        ttk.Spinbox(run_row, from_=0, to=99999, textvariable=self._seed_var,
                    width=7).pack(side=tk.LEFT, padx=(4, 0))

        self._status_var = tk.StringVar(value="")
        ttk.Label(run_row, textvariable=self._status_var,
                  foreground=Color.HEADER_FG, font=(FONT_FAMILY, 9, "bold")).pack(side=tk.RIGHT, padx=4)

        ttk.Separator(ctrl_card, orient="horizontal").pack(fill=tk.X, pady=8)

        opts_row = ttk.Frame(ctrl_card)
        opts_row.pack(fill=tk.X)

        ttk.Label(opts_row, text="Scouted by:").pack(side=tk.LEFT)
        self._scout_var = tk.StringVar(value="")
        ttk.Entry(opts_row, textvariable=self._scout_var, width=32).pack(side=tk.LEFT, padx=(6, 4))
        ttk.Label(opts_row, text="comma-separated managers, blank = none", style="Muted.TLabel"
                  ).pack(side=tk.LEFT, padx=(0, 20))

        self._randomize_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            opts_row, text="Randomize opponent each fight", variable=self._randomize_var,
        ).pack(side=tk.LEFT)

        ttk.Label(
            ctrl_card,
            text="Randomized fights pick a real, unmodified warrior within Fighter A's real matchmaking "
                 "tier range (same tier or one tier above, same rule the actual turn matchmaker uses) — "
                 "ignores Fighter B's panel.",
            style="Muted.TLabel", wraplength=1100, justify="left",
        ).pack(anchor="w", pady=(4, 0))

        # ── Vertical pane: fighters+controls on top, results on bottom ────
        vpane = tk.PanedWindow(content, orient=tk.VERTICAL,
                               sashwidth=6, sashrelief=tk.FLAT,
                               sashpad=2, background=Color.APP_BG, bd=0)
        vpane.pack(fill=tk.BOTH, expand=True)

        top_pane = ttk.Frame(vpane)
        vpane.add(top_pane, minsize=200, stretch="never")

        # ── Main columns (Fighter panels) ─────────────────────────────────
        col_frame = ttk.Frame(top_pane)
        col_frame.pack(fill=tk.BOTH, expand=True)

        self._panel_a = FighterPanel(col_frame, "FIGHTER A", self._all_warriors, is_fighter_b=False)
        self._panel_a.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 4))

        self._panel_b = FighterPanel(col_frame, "FIGHTER B", self._all_warriors, is_fighter_b=True)
        self._panel_b._parent_ref = self  # Give panel_b a reference back to the main app
        self._panel_b.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(4, 0))

        # ── Results (bottom pane — drag the sash up to expand) ────────────
        self._results = ResultsPanel(vpane)
        vpane.add(self._results, minsize=120, stretch="always")

    # ── FIGHT RUNNER ──────────────────────────────────────────────────────────

    def _run(self, n_fights: int):
        randomize = self._randomize_var.get()
        try:
            wa = self._panel_a.build_warrior()
            wb = None if randomize else self._panel_b.build_warrior()
        except ValueError as e:
            messagebox.showerror("Configuration Error", str(e))
            return

        opponent_pool = []
        if randomize:
            opponent_pool = _eligible_opponent_pool(self._all_warriors, wa)
            if not opponent_pool:
                messagebox.showwarning("No Opponents",
                    "No legitimate opponents found in Fighter A's tier band for randomization.")
                return

        seed = self._seed_var.get()
        if seed:
            random.seed(seed)

        scout_names = [s.strip() for s in self._scout_var.get().split(",") if s.strip()]
        stats = {
            "name_a": wa.name,
            "name_b": "Randomized Pool" if randomize else wb.name,
            "fights": n_fights, "wins_a": 0, "wins_b": 0,
            "total_min": 0, "kills": 0, "a_kills": 0, "a_deaths": 0, "winner_hp_sum": 0.0,
            "events": {"trips": 0, "wraps": 0, "bleeds": 0, "disarms": 0, "knockdowns": 0},
            "scout_names": scout_names, "scout_line_seen": False,
            "randomized": randomize,
            "opponent_stats": {},  # name -> {"fights": int, "wins_a": int}
            "seed": seed, "finished": "",
        }
        last_narrative = ""
        last_debug_log = ""
        fights = []            # one record per completed fight, for the results window

        for i in range(n_fights):
            self._status_var.set(f"Running fight {i+1}/{n_fights}…")
            self.root.update_idletasks()

            b_source = random.choice(opponent_pool) if randomize else wb
            a = deepcopy(wa)
            b = deepcopy(b_source)
            scouting_info = {"scouts": scout_names} if scout_names else None

            if randomize:
                _race = getattr(b_source, "race", "")
                opp_entry = stats["opponent_stats"].setdefault(
                    b_source.name, {
                        "fights": 0, "wins_a": 0,
                        "race": getattr(_race, "name", _race) or "?",
                        "manager": getattr(b_source, "manager_name", "") or "?",
                        "record": f"{b_source.wins}-{b_source.losses}-{b_source.kills}",
                    })
                opp_entry["fights"] += 1

            # Create debug logger for this fight
            debug_logger = CombatDebugLogger()
            debug_logger.fight_id = i + 1
            debug_logger.turn_num = 1
            debug_logger.debug_team = f"SANDBOX_F{i+1}"

            try:
                result = run_fight(
                    a, b,
                    team_a_name=getattr(a, "team_name", "Fighter A"),
                    team_b_name=getattr(b, "team_name", "Fighter B"),
                    manager_a_name="Sandbox",
                    manager_b_name="Sandbox",
                    debug_logger=debug_logger,
                    scouting_info=scouting_info,
                )
            except Exception as ex:
                messagebox.showerror("Fight Error", f"Fight {i+1} crashed:\n{ex}")
                break

            stats["total_min"] += result.minutes_elapsed or 0
            if result.loser_died:
                stats["kills"] += 1
            fight_a_won, fight_hp = None, 0.0
            if result.winner:
                a_won = result.winner.name == wa.name
                fight_a_won = a_won
                fight_hp = result.winner_hp_pct * 100
                stats["wins_a" if a_won else "wins_b"] += 1
                if randomize and a_won:
                    opp_entry["wins_a"] += 1
                hp_pct = result.winner_hp_pct * 100
                stats["winner_hp_sum"] += hp_pct
                if result.loser_died:
                    stats["a_kills" if a_won else "a_deaths"] += 1

            n = (result.narrative or "").lower()
            ev = stats["events"]
            ev["trips"]      += n.count("wraps around") + n.count("tangles") + n.count("drags them to the ground")
            ev["wraps"]      += n.count("rakes across")
            ev["bleeds"]     += n.count("bleeding")
            ev["disarms"]    += n.count("weapon clatters") + n.count("disarmed") + n.count("weapon falls")
            ev["knockdowns"] += n.count("knocked to the ground") + n.count("hits the ground hard")

            if scouting_info:
                expected = _expected_scout_lines(scouting_info["scouts"])
                if any(line.lower() in n for line in expected):
                    stats["scout_line_seen"] = True

            last_narrative = result.narrative or ""
            # Capture debug log output
            last_debug_log = "\n".join(debug_logger._lines) if debug_logger else ""
            fights.append({
                "n": i + 1, "opponent": b.name, "a_won": fight_a_won,
                "winner": result.winner.name if result.winner else "",
                "minutes": float(result.minutes_elapsed or 0), "hp": fight_hp,
                "died": bool(result.loser_died),
                "narrative": result.narrative or "", "debug": last_debug_log,
            })

        stats["fights"] = len(fights)          # fewer than asked if a fight crashed
        stats["finished"] = time.strftime("%H:%M:%S")
        self._status_var.set(f"Done. ({len(fights)} fights)")
        self._results.update(stats, last_narrative, last_debug_log)
        if fights:
            self._show_results_window(stats, fights)

    def _show_results_window(self, stats: dict, fights: list):
        """Open (or refresh) the results-only window for the run that just finished."""
        self._run_no = getattr(self, "_run_no", 0) + 1      # (the Spire sandbox does not run our __init__)
        win = getattr(self, "_results_window", None)
        if win is None or not win.winfo_exists():
            label = getattr(self, "_arena_label", "")
            win = ResultsWindow(self.root.winfo_toplevel(),
                                (label + " - " if label else "") + "Combat Sandbox results")
            self._results_window = win
        win.show(stats, fights, self._run_no)
        win.deiconify()
        win.lift()
        win.focus_force()


# ─────────────────────────────────────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def main():
    root = tk.Tk()
    CombatSandbox(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
