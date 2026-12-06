"""Visual theme for the Bloodspire Warrior Optimizer: a dark stone / brass / blood "fight card" look.

apply(root) restyles every ttk widget and sets defaults for the plain tk widgets. The colour constants and the
named fonts (CFBody, CFBold, CFSerif, CFSerifSmall, CFMono) are used by the other modules so nothing hard-codes a look.
"""
import os
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

# --- palette -------------------------------------------------------------------------------------------------
PIT = "#17120F"          # window background
SLAB = "#221B17"         # panels, table rows
STONE = "#2E2520"        # raised controls, table headings
STONE_HI = "#3A2F29"     # hover
EDGE = "#40342D"         # borders, grid lines
BONE = "#E6DCC8"         # primary text
DUST = "#A0937E"         # secondary text
BRASS = "#CFA23A"        # best / champion / selected tab
BRASS_DK = "#8F6F22"
BLOOD = "#B3261E"        # primary action
BLOOD_HI = "#C93329"
BLOOD_TXT = "#E8725F"    # errors on dark
GOOD_BG = "#1F2D1E"      # moss tint, winning rows
BAD_BG = "#38191A"       # oxblood tint, losing rows
SELECT = "#5A2A22"

FONT_UI = "Segoe UI"
FONT_SERIF = "Georgia"
FONT_MONO = "Consolas"


def _pick(root, wanted, fallback):
    have = set(tkfont.families(root))
    for w in wanted:
        if w in have:
            return w
    return fallback


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def heat(p):
    """Heat-map cell colours for a win percentage.  Red = bad matchup (30% or less), yellow = neutral (50%),
    green = good matchup (70% or more), tuned to sit on the dark palette.  Returns (background, foreground)."""
    t = max(0.0, min(1.0, (p - 30.0) / 40.0))
    lo, mid, hi = _rgb("#B0352B"), _rgb("#D9B83F"), _rgb("#3F9B4A")
    rgb = _lerp(lo, mid, t * 2) if t < 0.5 else _lerp(mid, hi, (t - 0.5) * 2)
    lum = (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) / 255
    return "#%02x%02x%02x" % rgb, (PIT if lum > 0.52 else "#FBF3E4")


_KEEP = []   # Tk deletes a named font when its Python object is collected, so hold references


def apply(root):
    global FONT_UI
    FONT_UI = _pick(root, ("Bahnschrift SemiCondensed", "Bahnschrift", "Segoe UI"), "TkDefaultFont")
    ui = (FONT_UI, 10)
    bold = (FONT_UI, 10, "bold")
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont"):
        tkfont.nametofont(name).configure(family=FONT_UI, size=10)
    tkfont.nametofont("TkFixedFont").configure(family=FONT_MONO, size=10)
    _KEEP.append(tkfont.Font(root, name="CFBody", family=FONT_UI, size=10))
    _KEEP.append(tkfont.Font(root, name="CFBold", family=FONT_UI, size=10, weight="bold"))
    _KEEP.append(tkfont.Font(root, name="CFSerif", family=FONT_SERIF, size=13, weight="bold"))
    _KEEP.append(tkfont.Font(root, name="CFSerifSmall", family=FONT_SERIF, size=11, weight="bold"))
    _KEEP.append(tkfont.Font(root, name="CFMono", family=FONT_MONO, size=10))

    root.configure(bg=PIT)
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=PIT, foreground=BONE, fieldbackground=SLAB, bordercolor=EDGE, darkcolor=EDGE,
                lightcolor=EDGE, troughcolor=SLAB, focuscolor=BRASS, insertcolor=BONE, font=ui,
                selectbackground=SELECT, selectforeground=BONE)
    s.map(".", foreground=[("disabled", "#6B6153")])

    s.configure("TFrame", background=PIT)
    s.configure("TLabel", background=PIT, foreground=BONE)
    s.configure("TLabelframe", background=PIT, bordercolor=EDGE, relief="solid", borderwidth=1)
    s.configure("TLabelframe.Label", background=PIT, foreground=BRASS, font=bold)
    s.configure("TSeparator", background=EDGE)
    s.configure("TPanedwindow", background=PIT)
    s.configure("Sash", sashthickness=6, background=PIT)

    # buttons
    s.configure("TButton", background=STONE, foreground=BONE, bordercolor=EDGE, padding=(12, 5), relief="flat",
                focusthickness=1, focuscolor=BRASS)
    s.map("TButton", background=[("disabled", SLAB), ("pressed", EDGE), ("active", STONE_HI)],
          bordercolor=[("focus", BRASS), ("active", BRASS_DK)])
    s.configure("Accent.TButton", background=BLOOD, foreground="#FBF3E4", bordercolor=BLOOD, padding=(16, 5),
                font=bold)
    s.map("Accent.TButton", background=[("disabled", "#4A2420"), ("pressed", "#8E1D17"), ("active", BLOOD_HI)],
          foreground=[("disabled", "#8A6A62")], bordercolor=[("focus", BRASS), ("active", BLOOD_HI)])

    # inputs
    for w in ("TEntry", "TCombobox", "TSpinbox"):
        s.configure(w, fieldbackground=SLAB, background=STONE, foreground=BONE, bordercolor=EDGE,
                    insertcolor=BRASS, arrowcolor=BRASS, padding=4)
        s.map(w, bordercolor=[("focus", BRASS), ("hover", BRASS_DK)], fieldbackground=[("readonly", SLAB),
              ("disabled", PIT)], foreground=[("disabled", "#6B6153")], background=[("active", STONE_HI)],
              arrowcolor=[("disabled", "#6B6153")])
    s.map("TCombobox", selectbackground=[("readonly", SLAB)], selectforeground=[("readonly", BONE)])
    root.option_add("*TCombobox*Listbox.background", SLAB)
    root.option_add("*TCombobox*Listbox.foreground", BONE)
    root.option_add("*TCombobox*Listbox.selectBackground", SELECT)
    root.option_add("*TCombobox*Listbox.selectForeground", BONE)
    root.option_add("*TCombobox*Listbox.font", "CFBody")

    s.configure("TCheckbutton", background=PIT, foreground=BONE, indicatorbackground=SLAB,
                indicatorforeground=BRASS, upperbordercolor=EDGE, lowerbordercolor=EDGE)
    s.map("TCheckbutton", background=[("active", PIT)], indicatorbackground=[("pressed", STONE),
          ("selected", SLAB)], foreground=[("disabled", "#6B6153")])
    s.configure("TRadiobutton", background=PIT, foreground=BONE, indicatorbackground=SLAB,
                indicatorforeground=BRASS)
    s.map("TRadiobutton", background=[("active", PIT)])

    # tabs: the selected tab carries a brass top edge
    s.configure("TNotebook", background=PIT, bordercolor=EDGE, tabmargins=(0, 0, 0, 0), borderwidth=1)
    s.configure("TNotebook.Tab", background=PIT, foreground=DUST, padding=(18, 7), bordercolor=PIT,
                font=bold)
    s.map("TNotebook.Tab", background=[("selected", SLAB), ("active", STONE)],
          foreground=[("selected", BRASS), ("active", BONE)],
          bordercolor=[("selected", EDGE)], lightcolor=[("selected", BRASS), ("!selected", PIT)])

    # sub-tabs (inside a page): quieter than the main tabs
    s.configure("Sub.TNotebook", background=PIT, borderwidth=0, tabmargins=(0, 0, 0, 0))
    s.configure("Sub.TNotebook.Tab", background=PIT, foreground=DUST, padding=(14, 5), bordercolor=PIT,
                font=bold)
    s.map("Sub.TNotebook.Tab", background=[("selected", STONE), ("active", STONE)],
          foreground=[("selected", BONE), ("active", BONE)], bordercolor=[("selected", EDGE)],
          lightcolor=[("selected", EDGE), ("!selected", PIT)])
    s.configure("Hint.TLabel", background=PIT, foreground=DUST)
    s.configure("Warn.TLabel", background=PIT, foreground=BLOOD_TXT)
    s.configure("Big.TLabel", background=PIT, foreground=BRASS, font=("Georgia", 12, "bold"))

    # tables
    s.configure("Treeview", background=SLAB, fieldbackground=SLAB, foreground=BONE, rowheight=24,
                bordercolor=EDGE, borderwidth=0, relief="flat")
    s.configure("Tight.Treeview", rowheight=20)
    s.configure("Treeview.Heading", background=STONE, foreground=BRASS, bordercolor=EDGE, relief="flat",
                padding=(6, 5), font=bold)
    s.map("Treeview.Heading", background=[("active", STONE_HI)])
    s.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", "#FFF6E2")])

    s.configure("Vertical.TScrollbar", background=STONE, troughcolor=PIT, bordercolor=PIT, arrowcolor=DUST,
                arrowsize=14, gripcount=0)
    s.configure("Horizontal.TScrollbar", background=STONE, troughcolor=PIT, bordercolor=PIT, arrowcolor=DUST,
                arrowsize=14, gripcount=0)
    s.map("Vertical.TScrollbar", background=[("active", STONE_HI)])
    s.map("Horizontal.TScrollbar", background=[("active", STONE_HI)])
    s.configure("Horizontal.TProgressbar", background=BRASS, troughcolor=SLAB, bordercolor=EDGE,
                lightcolor=BRASS, darkcolor=BRASS)

    # plain tk widgets
    root.option_add("*Text.background", SLAB)
    root.option_add("*Text.foreground", BONE)
    root.option_add("*Text.insertBackground", BRASS)
    root.option_add("*Text.selectBackground", SELECT)
    root.option_add("*Text.selectForeground", BONE)
    root.option_add("*Text.relief", "flat")
    root.option_add("*Text.highlightThickness", 1)
    root.option_add("*Text.highlightBackground", EDGE)
    root.option_add("*Text.highlightColor", BRASS)
    root.option_add("*Text.font", "CFMono")
    root.option_add("*Canvas.background", PIT)
    root.option_add("*Label.background", PIT)
    root.option_add("*Label.foreground", BONE)
    root.option_add("*Toplevel.background", PIT)
    root.option_add("*Listbox.background", SLAB)
    root.option_add("*Listbox.foreground", BONE)
    root.option_add("*Listbox.selectBackground", SELECT)
    root.option_add("*Listbox.highlightThickness", 0)
    root.option_add("*Listbox.relief", "flat")


def tag_rows(tree, win=True):
    """Row tints shared by every results table."""
    tree.tag_configure("good", background=GOOD_BG)
    tree.tag_configure("up", background=GOOD_BG)
    tree.tag_configure("bad", background=BAD_BG)
    tree.tag_configure("down", background=BAD_BG)
    tree.tag_configure("champ", foreground=BRASS)


ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


def _logo(size):
    """The emblem as a PhotoImage (made by make_logo.py), or None if the file is missing."""
    try:
        return tk.PhotoImage(file=os.path.join(ASSETS, f"logo_{size}.png"))
    except Exception:
        return None


def set_window_icon(root):
    """Use the emblem as the window and taskbar icon."""
    imgs = [i for i in (_logo(n) for n in (256, 48, 32, 16)) if i]
    if imgs:
        root.iconphoto(True, *imgs)
        _KEEP.extend(imgs)


class Masthead(tk.Canvas):
    """Title strip: the emblem, the name in serif, and a blood-red rule underneath."""
    H = 76

    def __init__(self, master, subtitle="Replacement Builder"):
        self.subtitle = subtitle
        super().__init__(master, height=self.H, bg=PIT, highlightthickness=0, bd=0)
        self.logo = _logo(64)
        self.bind("<Configure>", self._draw)

    def _draw(self, _e=None):
        self.delete("all")
        w = max(self.winfo_width(), 200)
        h = self.H
        x = 14
        if self.logo:
            self.create_image(x, 4, image=self.logo, anchor="nw")
            x += 64 + 12
        self.create_text(x, 32, text="Bloodspire", anchor="w", fill=BONE, font=("Georgia", 24, "bold"))
        self.create_text(x + self._measure("Bloodspire") + 14, 40, text=self.subtitle, anchor="w", fill=DUST,
                         font=("Georgia", 13, "italic"))
        self.create_rectangle(0, h - 3, w, h - 1, fill=BLOOD, outline="")

    @staticmethod
    def _measure(text):
        return tkfont.Font(family="Georgia", size=24, weight="bold").measure(text)
