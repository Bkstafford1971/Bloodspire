"""Plain-English help for the Opponent Intel tools: column and field tooltips, and a "What the numbers mean" tab.

All wording lives here so both the Rival Dossier and the Strategy Advisor explain a number the same way.
Rules quoted here (tiers, challenge odds, avoid lists) come from PlayerTools/RULES_KNOWLEDGE.md (game version 4.0.0);
re-check them after a balance change.
"""
import os
import sys
import tkinter as tk
from tkinter import ttk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "ChallengeFinder"))
import cf_help  # noqa: E402
import cf_theme as theme  # noqa: E402

tip = cf_help.tip      # tip(widget, text): hover tooltip on any widget


# ----------------------------------------------------------------------------- column tooltips for tables
class HeadingTips:
    """Hover text on a Treeview's column headings. texts: {column key: explanation}."""

    def __init__(self, tree, texts, delay=500):
        self.tree, self.texts, self.delay = tree, texts, delay
        self.job, self.win, self.col = None, None, None
        tree.bind("<Motion>", self._move, add="+")
        tree.bind("<Leave>", self._hide, add="+")
        tree.bind("<ButtonPress>", self._hide, add="+")

    def _move(self, e):
        col = None
        if self.tree.identify_region(e.x, e.y) == "heading":
            idx = int(self.tree.identify_column(e.x).lstrip("#") or 0) - 1
            cols = self.tree["columns"]
            if 0 <= idx < len(cols):
                col = cols[idx]
        if col == self.col:
            return
        self._hide()
        self.col = col
        if col and self.texts.get(col):
            self.job = self.tree.after(self.delay, lambda: self._show(e.x_root, e.y_root, self.texts[col]))

    def _show(self, x, y, text):
        self.job = None
        self.win = tk.Toplevel(self.tree)
        self.win.wm_overrideredirect(True)
        self.win.wm_geometry(f"+{x + 12}+{y + 18}")
        tk.Label(self.win, text=text, justify="left", wraplength=340, bg=theme.STONE, fg=theme.BONE,
                 relief="solid", bd=1, padx=8, pady=5, font="CFBody").pack()

    def _hide(self, _e=None):
        if self.job:
            self.tree.after_cancel(self.job)
            self.job = None
        if self.win:
            self.win.destroy()
            self.win = None
        self.col = None


def heading_tips(tree, texts):
    if texts:
        HeadingTips(tree, texts)


# ----------------------------------------------------------------------------- explanations
TIER = ("Rank band, set by Recognition. A warrior can challenge their own tier or one tier above. "
        "Spires use their own tier names, but the bands are the same.")
REC = ("Recognition, 0 to 100. A win is +3, a win that kills is +5, a loss is +1. It only goes up. "
       "Tiers start at 0 Recruits, 13 Rookies, 26 Initiates, 41 Adepts, 56 Veterans, 71 Experts, 87 Elites.")
WLK = "Wins - losses - kills for this warrior's whole career. A kill is a win where the opponent died."
WINPCT = "Wins divided by (wins + losses) over the warrior's whole career."
WEAPON = "The warrior's primary weapon. Its skill level decides how well they fight with it."
ARMOR = "Body armor worn. Heavier armor protects more but costs endurance and needs strength."
DEFSTYLE = ("Fighting style on the 'Always (Default Loop)' row. This is what the warrior falls back to when none of "
            "their trigger rows apply, so it is the style you will see most. Trigger rows (very tired, heavy damage, "
            "minute 3...) can switch them to something else mid-fight.")
ACCEPT_THREAT = ("Chance your warrior accepts this challenge: 75 + their Presence - your Presence, kept between 5% "
                 "and 95%. Presence is the charisma-style attribute.")
ACCEPT_COUNTER = ("Chance they accept your challenge: 75 + your Presence - their Presence, kept between 5% and 95%. "
                  "The champion is always 100%.")
AVOID_THREAT = ("'manager' means their team has your manager on its avoid list. 'warrior' means that warrior has your "
                "warrior on their avoid list. '(you avoid)' means they are on your own avoid list. An avoid list "
                "does not forbid a fight, it gives the avoider a chance to refuse.")
AVOID_COUNTER = ("'manager' means their team has your manager on its avoid list. 'warrior' means that warrior has "
                 "your warrior on their avoid list. Either way they get a chance to refuse your challenge.")
THEIR_WIN = ("How often this warrior beats yours in simulation when THEY challenge you. Uses the real combat engine "
             "and your warrior's strategy table as it is saved now.")
MY_WIN = "How often your warrior wins when this warrior challenges them. It is 100% minus their win %."

ROSTER_TIPS = {
    "n": "Warrior name.", "mg": "The manager who runs this warrior's team.", "t": "The team this warrior fights for.",
    "a": "Arena the warrior fights in: Regular, Elite Spire or Soul Spire.", "r": "Race.",
    "ti": TIER, "rec": REC, "wlk": WLK, "p": WINPCT, "wp": WEAPON, "ar": ARMOR, "st": DEFSTYLE,
}
THREAT_TIPS = {
    "n": "A rival warrior who is allowed to challenge your warrior (same tier or one tier above).",
    "mg": "The manager who runs this warrior's team.", "t": "Their team.", "ti": TIER, "st": DEFSTYLE, "wp": WEAPON, "acc": ACCEPT_THREAT, "th": THEIR_WIN,
    "me": MY_WIN, "av": AVOID_THREAT,
}
COUNTER_TIPS = {
    "n": "A rival warrior that your warrior is allowed to challenge (their tier is yours or one above).",
    "mg": "The manager who runs this warrior's team.", "t": "Their team.", "ti": TIER, "st": DEFSTYLE, "wp": WEAPON, "ar": ARMOR, "acc": ACCEPT_COUNTER,
    "av": AVOID_COUNTER,
}
MANAGER_LIST_TIPS = {
    "m": "Manager name. [AI] means the game's computer-run managers, not a person.",
    "w": "Living warriors across all their teams and arenas.",
    "r": "Recent win %: wins divided by fights over the turns still stored on their team files (about the last 20).",
}
HABIT_TIPS = {
    "m": "The other manager.",
    "n": "Number of recorded challenge fights between the two managers. Each warrior only keeps about its last "
         "38 fights, so older challenges are not counted. Each fight is counted once, using the records of both "
         "sides, so A's 'issued against B' always equals B's 'received from A'.",
}
AVOID_TIPS = {
    "m": "Names on the list. '<- you' marks your own manager when you have picked one.",
    "n": "For warrior names: how many of this manager's warriors have that name on their avoid list.",
}
ADVICE_TIPS = {
    "c": ("The change being tested. 'Row 2 (You have taken heavy damage): Wall of Steel -> Parry' means: on your "
          "second strategy row, switch from Wall of Steel to Parry and leave everything else alone."),
    "sp": "Win rate of your warrior with this change in the first test (the sweep).",
    "sd": ("Points gained or lost against your current table in the first test. Many changes are tried, so the "
           "biggest ones can be partly luck. That is why the best ones are tested again."),
    "cp": "Win rate in the second test: brand-new random fights, more of them per opponent.",
    "cd": "Points gained or lost against your current table in the second test. This is the number to trust.",
    "pm": ("Noise margin (one standard error). The real change is probably within about twice this number of the "
           "figure shown. If the change is smaller than the margin, it may not be real."),
    "v": ("Likely better: at least +2 points and at least twice the margin. Maybe better: at least +1 and at least "
          "the margin. No clear change: inside the noise. Worse: at least 2 points lower. 'Not re-tested' means it "
          "was not among the best, so only its first-test number exists."),
}
STYLE_MATCHUP_TIPS = {
    "s": DEFSTYLE.split(". ")[0] + ". (The opponent's default-row style.)",
    "n": "How many of the opponents you are testing use this style by default.",
    "p": "Your win % against opponents with this style, using your current strategy table. Low numbers are your "
         "weak matchups.",
}
OPP_TIPS = {
    "n": "Opponent warrior.", "s": DEFSTYLE.split(". ")[0] + ".", "w": "Simulated fights your warrior won.",
    "t": "Simulated fights fought against this opponent.", "p": "Wins divided by fights.",
}

# Overview rows: (key, label, tip)
FACTS = [
    ("teams", "Teams", "Number of teams the manager runs. Each team has up to 5 warrior slots."),
    ("alive", "Living warriors", "Warriors currently alive and active, across all three arenas. "
                                 "Regular is the main arena; Elite is the Elite Spire; Soul is the Soul Spire."),
    ("fallen", "Fallen", "Warriors that have died. Retired warriors are not counted here."),
    ("life", "Lifetime (roster)", "Combined career wins - losses and win % of the warriors who are alive now. "
                                  "Warriors who have died or retired are not included, so this flatters long-lived "
                                  "teams."),
    ("recent", "Recent form", "The team's win-loss results over the turns still saved on the team files (about "
                              "the last 20). Shows current form better than lifetime numbers."),
    ("idle", "Last turn run", "The last turn this manager played. 'Idle' is how many turns behind the league they "
                              "are. Regular Arena teams idle for more than 3 turns are skipped by matchmaking, so "
                              "you cannot challenge them."),
    ("blood", "Blood challenges", "Blood challenges on file. A blood challenge is a revenge fight after a warrior "
                                  "is killed: warrior against warrior, lasts 3 turns, and can only be used once."),
    ("types", "Fight types", "Kinds of fights in the recorded histories. standard = normal matchmaking, challenge = "
                             "chosen by a manager, blood_challenge = revenge, champion = fight for the title, "
                             "monster and peasant = special fights."),
]
CHART_TIPS = {
    "style": "How many of their living warriors use each fighting style on their 'Always' row.",
    "weapon": "How many of their living warriors wield each primary weapon.",
    "armor": "How many of their living warriors wear each armor.",
}

# ----------------------------------------------------------------------------- glossary pages
SORT_HELP = ("Sorting tables", [
    ("Click a column heading", "Sorts the table by that column. Numbers and percentages go highest first, text goes "
                               "A to Z. Click the same heading again to reverse it. An arrow shows which column is "
                               "sorted and which way. Empty cells ('-') always stay at the bottom."),
    ("After a simulation", "Sort by 'Their win %' to see your most dangerous opponents first, or by 'My win %' to see "
                           "your weakest matchups. Your sort stays in place when the table refreshes."),
])

DOSSIER_GLOSSARY = [
    SORT_HELP,
    ("Reading a warrior", [
        ("Recognition (Rec)", REC),
        ("Tier", TIER),
        ("W-L-K", WLK),
        ("Win %", WINPCT),
        ("Default style", DEFSTYLE),
        ("Presence (PRE)", "An attribute. It decides how likely challenges are to be accepted: 75 + the "
                           "challenger's Presence - the defender's Presence, kept between 5% and 95%."),
    ]),
    ("Reading a manager (Overview tab)", [(label, text) for _k, label, text in FACTS]),
    ("Habits and avoid lists", [
        ("Challenges they issued / against them", HABIT_TIPS["n"]),
        ("Avoid lists", "Each team can list managers and individual warriors to avoid. An avoid list does not "
                        "forbid a fight: it gives the avoider a chance to refuse, roughly 60-70% for a named "
                        "warrior and 25-30% for a whole manager."),
        ("They avoid you / You avoid them", "Shown under the manager's name when your manager is on their list or "
                                            "theirs is on yours."),
        ("Recent challenges", "Counted from the saved fight histories of every warrior on file (alive, retired or "
                              "dead), which each keep only their last 38 fights, so a quiet manager can look like "
                              "they never challenge. Every fight is counted once, so one manager's 'issued' count "
                              "matches the other's 'received' count."),
    ]),
    ("Threats tab (they challenge you)", [
        ("Who is listed", "Only rival warriors who could actually issue a challenge to your warrior right now, using "
                          "the same rules as the Warrior Optimizer: same arena, their tier is yours or one below, "
                          "a different manager (a manager cannot challenge their own warriors), your team is not "
                          "idle, and the champion rule. Regular Arena teams idle for more than 3 turns are not "
                          "taking part, so their warriors are left out. The note above the table says how many "
                          "were left out and why. Warriors who merely could be paired with yours in a normal "
                          "random match are not threats and are not listed."),
        ("Accepts", ACCEPT_THREAT),
        ("Their win % / My win %", THEIR_WIN + " My win % is the other side of the same fights."),
        ("Sims", "Fights simulated per matchup. 30 or more gives steadier numbers; very small numbers jump around."),
        ("Avoid", AVOID_THREAT),
    ]),
    ("Counter-pick tab (you challenge them)", [
        ("Who is listed", "Their warriors your warrior may challenge: their tier is yours or one above, and they are "
                          "on someone else's team."),
        ("Accepts", ACCEPT_COUNTER),
        ("Counter-pick in Strategy Advisor", "Opens the Advisor on your warrior against the selected opponent and "
                                             "searches for strategy changes that beat them."),
    ]),
    ("Trend tab", [
        ("Line", "Win % each turn across all of the manager's teams."),
        ("Bars", "How many fights they had that turn. Short bars mean a turn with few fights, so that point on the "
                 "line is less reliable."),
    ]),
]

ADVISOR_GLOSSARY = [
    SORT_HELP,
    ("Settings", [
        ("Sims per matchup", "How many simulated fights are run against each opponent. More fights give steadier "
                             "numbers but take longer. Counter-pick mode raises it to 200 because there is only one "
                             "opponent."),
        ("Max opponents", "If your warrior can challenge more warriors than this, an evenly spread sample of that "
                          "size is used (strongest to weakest) so the run stays fast."),
        ("Try", "All strategy rows tests every style on every row. Default row only tests the 'Always' row, "
                "which is faster and usually where the biggest gain is."),
        ("Counter-pick against", "Leave on Everyone in range for the best table against the whole pool. Pick one "
                                 "warrior to tune against just them."),
    ]),
    ("The Advice table", [(label, ADVICE_TIPS[k]) for k, label in
                           (("c", "Change"), ("sp", "Sweep win %"), ("sd", "Sweep change"), ("cp", "Re-test win %"),
                            ("cd", "Re-test change"), ("pm", "+/-"), ("v", "Verdict"))]),
    ("How it works", [
        ("Win %", "How often your warrior wins when they challenge, using the game's real combat engine. This is "
                  "the same setup as the Warrior Optimizer."),
        ("Sweep, then re-test", "First every change is tried once. The best few, plus all good changes combined, are "
                                "then run again on new random fights. Because a large number of changes are tried, "
                                "some will look good by luck, so the re-test is what to believe."),
        ("All suggested changes together", "Applies every change that did well at once. It gets its own re-test "
                                           "because changes do not always add up."),
        ("Not a prediction", "A change that wins more in simulation is a good bet, not a promise. Fights are "
                             "random, and opponents change their tables."),
    ]),
    ("Matchups tab", [
        ("Opponent style", STYLE_MATCHUP_TIPS["s"]),
        ("Your win %", STYLE_MATCHUP_TIPS["p"]),
    ]),
]


# ----------------------------------------------------------------------------- glossary tab
def glossary_tab(nb, sections, title="What the numbers mean"):
    """Adds a scrollable read-only help page to a ttk.Notebook."""
    f = ttk.Frame(nb, padding=8)
    nb.add(f, text=title)
    txt = tk.Text(f, wrap="word", bg=theme.SLAB, fg=theme.BONE, relief="flat", padx=12, pady=8, font="CFBody",
                  cursor="arrow")
    sb = ttk.Scrollbar(f, orient="vertical", command=txt.yview)
    txt.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    txt.pack(side="left", fill="both", expand=True)
    txt.tag_configure("h", font="CFSerifSmall", foreground=theme.BRASS, spacing1=12, spacing3=4)
    txt.tag_configure("t", font="CFBold", foreground=theme.BONE, spacing1=6)
    txt.tag_configure("b", lmargin1=16, lmargin2=16, foreground=theme.DUST, spacing3=2)
    for heading, items in sections:
        txt.insert("end", heading + "\n", "h")
        for term, text in items:
            txt.insert("end", term + "\n", "t")
            txt.insert("end", text + "\n", "b")
    txt.configure(state="disabled")
    return f


# ----------------------------------------------------------------------------- scrollable tab pages
class ScrollPage(ttk.Frame):
    """A tab page that is exactly as tall as the window when its content fits (so tables and charts still grow with
    the window), and gets a scroll bar plus mouse-wheel scrolling when the content is taller than the window.
    Put widgets in `.body`."""

    _wheel_ready = False

    def __init__(self, parent, padding=6):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, background=theme.PIT, highlightthickness=0, borderwidth=0)
        self.sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = ttk.Frame(self.canvas, padding=padding)
        self._win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self._last = None
        self.body.bind("<Configure>", self._layout)
        self.canvas.bind("<Configure>", self._layout)
        if not ScrollPage._wheel_ready:
            ScrollPage._wheel_ready = True
            self.bind_all("<MouseWheel>", ScrollPage._on_wheel, add="+")

    def _layout(self, _e=None):
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        if cw <= 1 or ch <= 1:
            return
        need = self.body.winfo_reqheight()
        h = max(need, ch)
        if self._last != (cw, h):
            self._last = (cw, h)
            self.canvas.itemconfigure(self._win, width=cw, height=h)
            self.canvas.configure(scrollregion=(0, 0, cw, h))
        overflow = need > ch + 1
        if overflow and not self.sb.winfo_ismapped():
            self.sb.pack(side="right", fill="y", before=self.canvas)
        elif not overflow and self.sb.winfo_ismapped():
            self.sb.pack_forget()
            self.canvas.yview_moveto(0)

    @staticmethod
    def _on_wheel(e):
        w = e.widget
        if isinstance(w, (ttk.Treeview, tk.Text, tk.Listbox)):
            try:
                if w.yview() != (0.0, 1.0):
                    return                      # the table or text box scrolls itself
            except tk.TclError:
                return
        while w is not None and not isinstance(w, ScrollPage):
            w = getattr(w, "master", None)
        if w is not None and w.sb.winfo_ismapped():
            w.canvas.yview_scroll(-1 * (e.delta // 120) * 2, "units")


def scroll_page(nb, text, padding=6):
    """Add a scrollable page to a ttk.Notebook and return its body frame."""
    page = ScrollPage(nb, padding=padding)
    nb.add(page, text=text)
    return page.body
