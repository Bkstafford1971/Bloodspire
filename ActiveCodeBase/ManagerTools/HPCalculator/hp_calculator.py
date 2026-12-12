"""HP Calculator - what max hit points will this warrior have?

Pick a race and type STR, CON and SIZ. The tool shows the warrior's max HP, how it is worked out, what one more
point of each stat is worth, and how every other race would do with the same stats.

The numbers come from the game itself: the formula and each race's hit-point bonus are read from races.py in the
game folder (or from the bundled copy of the race rules when the game folder is not on this PC), so a balance change
to a race shows up here with no edit. Read-only; it never touches the saves.

    max HP = ceil((SIZ + STR + CON x 2.5) x 1.8) + the race's HP bonus

Run:   python hp_calculator.py
       python hp_calculator.py --text human 12 12 12      plain text in the console (race STR CON SIZ)
The Manager Hub starts it for you. Standard library only (plus the Replacement Builder's theme and rules reader).
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)                         # the ManagerTools folder
sys.path.insert(0, os.path.join(TOOLS, "ReplacementBuilder"))
sys.path.insert(0, TOOLS)
import tool_paths          # noqa: E402
import rb_game as G        # noqa: E402

STAT_MIN, STAT_MAX = 3, 25      # what the game allows for a single attribute
FORMULA = "ceil((SIZ + STR + CON x 2.5) x 1.8) + race bonus"


def load_game():
    """The race rules: from the game folder when there is one, else the bundled copy. None if neither works."""
    return G.load(tool_paths.game_dir() or G.default_engine_dir() or None)


def hp_parts(game, race, strength, con, size):
    """(raw, base, bonus, total): the unrounded sum, the rounded-up base, the race bonus, and the max HP."""
    raw = (size + strength + con * 2.5) * 1.8
    bonus = game.races.get(race, {}).get("hp_bonus", 0)
    total = game.max_hp(race, strength, con, size)
    return raw, total - bonus, bonus, total


def parse_stat(text):
    """An int from STAT_MIN..STAT_MAX, or None when the text is not one."""
    try:
        v = int(str(text).strip())
    except ValueError:
        return None
    return v if STAT_MIN <= v <= STAT_MAX else None


def text_report(game, race, s, c, z):
    raw, base, bonus, total = hp_parts(game, race, s, c, z)
    out = ["%s  STR %d  CON %d  SIZ %d" % (race, s, c, z),
           "  (SIZ %d + STR %d + CON %d x 2.5) x 1.8 = %.1f, rounded up = %d" % (z, s, c, raw, base),
           "  race bonus %+d" % bonus, "  MAX HP = %d" % total,
           "  one more point: STR %+d, CON %+d, SIZ %+d" % (
               game.max_hp(race, s + 1, c, z) - total, game.max_hp(race, s, c + 1, z) - total,
               game.max_hp(race, s, c, z + 1) - total), "", "Same stats, every race:"]
    for r in sorted(game.races, key=lambda n: -game.max_hp(n, s, c, z)):
        out.append("  %-12s %+3d   %d" % (r, game.races[r].get("hp_bonus", 0), game.max_hp(r, s, c, z)))
    out.append("(rules: %s)" % game.source)
    return "\n".join(out)


def run_gui(game):
    import tkinter as tk
    from tkinter import ttk
    import rb_theme as T

    root = tk.Tk()
    root.title("Bloodspire HP Calculator")
    T.apply(root)
    T.set_window_icon(root)
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    w, h = min(900, sw - 24), min(760, sh - 100)
    root.geometry("%dx%d+%d+0" % (w, h, max(0, (sw - w) // 2)))
    root.minsize(760, 600)
    T.Masthead(root, "HP Calculator").pack(fill="x")

    races = list(game.races)
    race = tk.StringVar(value="Human" if "Human" in races else races[0])
    stats = {k: tk.StringVar(value="12") for k in ("STR", "CON", "SIZ")}

    body = ttk.Frame(root)
    body.pack(fill="both", expand=True, padx=14, pady=(10, 4))
    body.columnconfigure(1, weight=1)
    body.rowconfigure(1, weight=1)

    # ---- left: the warrior ----------------------------------------------------------------------------
    left = ttk.LabelFrame(body, text="Warrior", padding=14)
    left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
    ttk.Label(left, text="Race").grid(row=0, column=0, sticky="w", pady=5)
    race_cb = ttk.Combobox(left, textvariable=race, values=races, state="readonly", width=14)
    race_cb.grid(row=0, column=1, sticky="w", padx=(10, 0), pady=5)
    for i, (label, name) in enumerate((("Strength", "STR"), ("Constitution", "CON"), ("Size", "SIZ")), start=1):
        ttk.Label(left, text=label).grid(row=i, column=0, sticky="w", pady=5)
        ttk.Spinbox(left, from_=STAT_MIN, to=STAT_MAX, textvariable=stats[name], width=6,
                    command=lambda: refresh()).grid(row=i, column=1, sticky="w", padx=(10, 0), pady=5)
    ttk.Label(left, text="Stats run from %d to %d." % (STAT_MIN, STAT_MAX), foreground=T.DUST).grid(
        row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))
    ttk.Label(left, text="Click a race in the table\nto switch to it.", foreground=T.DUST).grid(
        row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))

    # ---- right: the answer ----------------------------------------------------------------------------
    right = ttk.LabelFrame(body, text="Max HP", padding=14)
    right.grid(row=0, column=1, sticky="nsew")
    hp_lbl = tk.Label(right, text="--", font=("Georgia", 54, "bold"), bg=T.PIT, fg=T.BRASS)
    hp_lbl.pack(anchor="w")
    how_lbl = tk.Label(right, text="", justify="left", anchor="w", bg=T.PIT, fg=T.BONE, font="CFMono")
    how_lbl.pack(anchor="w", pady=(2, 8), fill="x")
    ttk.Separator(right).pack(fill="x", pady=4)
    tk.Label(right, text="What one more point is worth", bg=T.PIT, fg=T.BRASS, font="CFBold").pack(anchor="w", pady=(4, 2))
    worth_lbl = tk.Label(right, text="", justify="left", anchor="w", bg=T.PIT, fg=T.BONE, font="CFMono")
    worth_lbl.pack(anchor="w", fill="x")

    # ---- bottom: every race with the same stats ---------------------------------------------------------
    cmp_box = ttk.LabelFrame(body, text="Same stats, every race", padding=8)
    cmp_box.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(12, 0))
    cols = ("race", "bonus", "hp", "diff")
    tree = ttk.Treeview(cmp_box, columns=cols, show="headings", selectmode="browse", height=10)
    for c, text, wid, anchor in (("race", "Race", 160, "w"), ("bonus", "HP bonus", 90, "e"), ("hp", "Max HP", 90, "e"),
                                 ("diff", "Compared with the chosen race", 220, "e")):
        tree.heading(c, text=text)
        tree.column(c, width=wid, anchor=anchor, stretch=(c == "diff"))
    tree.tag_configure("chosen", foreground=T.BRASS)
    tree.tag_configure("up", background=T.GOOD_BG)
    tree.tag_configure("down", background=T.BAD_BG)
    sb = ttk.Scrollbar(cmp_box, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tree.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")

    ttk.Label(root, text="Rules read from: %s.   Formula: %s" % (game.source, FORMULA), foreground=T.DUST).pack(
        anchor="w", padx=16, pady=(0, 8))

    def clear(msg):
        hp_lbl.config(text="--")
        how_lbl.config(text=msg, fg=T.BLOOD_TXT)
        worth_lbl.config(text="")
        tree.delete(*tree.get_children())

    def refresh(*_):
        s, c, z = (parse_stat(stats[k].get()) for k in ("STR", "CON", "SIZ"))
        if None in (s, c, z):
            clear("Strength, Constitution and Size must each be\na whole number from %d to %d." % (STAT_MIN, STAT_MAX))
            return
        r = race.get()
        raw, base, bonus, total = hp_parts(game, r, s, c, z)
        hp_lbl.config(text=str(total))
        how_lbl.config(fg=T.BONE, text="(SIZ %d + STR %d + CON %d x 2.5) x 1.8\n= %.1f, rounded up to %d\nrace bonus (%s): %+d\n"
                       "max HP = %d %s %d = %d" % (z, s, c, raw, base, r, bonus, base, "+" if bonus >= 0 else "-",
                                                  abs(bonus), total))
        def delta(a, b, cc):
            d = game.max_hp(r, a, cc, b) - total
            return "%+d HP" % d
        worth_lbl.config(text="+1 Strength      %s\n+1 Constitution  %s\n+1 Size          %s" % (
            delta(s + 1, z, c), delta(s, z, c + 1), delta(s, z + 1, c)))
        tree.delete(*tree.get_children())
        for n in sorted(races, key=lambda x: (-game.max_hp(x, s, c, z), x)):
            hp = game.max_hp(n, s, c, z)
            d = hp - total
            tag = ("chosen",) if n == r else (("up",) if d > 0 else (("down",) if d < 0 else ()))
            tree.insert("", "end", iid=n, values=(n, "%+d" % game.races[n].get("hp_bonus", 0), hp,
                                                  "this race" if n == r else "%+d HP" % d), tags=tag)
        tree.see(r)

    def pick_row(_e=None):
        sel = tree.selection()
        if sel and sel[0] != race.get():
            race.set(sel[0])

    tree.bind("<<TreeviewSelect>>", pick_row)
    race_cb.bind("<<ComboboxSelected>>", refresh)
    for v in stats.values():
        v.trace_add("write", refresh)
    race.trace_add("write", refresh)
    refresh()
    root.mainloop()


def main(argv):
    game = load_game()
    if game is None:
        print("HP Calculator: could not find the game rules (races.py) or the bundled copy.")
        return 2
    if argv[:1] == ["--text"]:
        try:
            name = argv[1].lower()
            race = next(r for r in game.races if r.lower() == name)
            s, c, z = (parse_stat(a) for a in argv[2:5])
            if None in (s, c, z):
                raise ValueError
        except (IndexError, StopIteration, ValueError):
            print("usage: hp_calculator.py --text RACE STR CON SIZ     races: %s" % ", ".join(game.races))
            return 2
        print(text_report(game, race, s, c, z))
        return 0
    run_gui(game)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
