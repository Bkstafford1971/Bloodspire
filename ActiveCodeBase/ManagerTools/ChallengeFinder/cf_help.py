"""Help for Challenge Finder: hover tooltips and the in-app "How to use" pages.

Everything here is plain text so it is easy to edit. The same material (with more detail) is in GUIDE.md.
"""
import tkinter as tk
from tkinter import ttk

import cf_theme as theme


# =============================================================================== tooltips
class Tip:
    """Small themed pop-up that appears when the mouse rests on a widget."""

    def __init__(self, widget, text, delay=450, wrap=360):
        self.w, self.text, self.delay, self.wrap = widget, text, delay, wrap
        self.job = None
        self.win = None
        widget._cf_tip = self
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress>", self._leave, add="+")
        widget.bind("<Destroy>", self._leave, add="+")

    def _enter(self, _e=None):
        self._cancel()
        self.job = self.w.after(self.delay, self._show)

    def _cancel(self):
        if self.job:
            try:
                self.w.after_cancel(self.job)
            except Exception:
                pass
            self.job = None

    def _leave(self, _e=None):
        self._cancel()
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None

    def _show(self):
        self.job = None
        try:
            if not self.w.winfo_exists():
                return
            x = self.w.winfo_rootx() + 12
            y = self.w.winfo_rooty() + self.w.winfo_height() + 6
            self.win = tk.Toplevel(self.w)
            self.win.wm_overrideredirect(True)
            self.win.configure(background=theme.BRASS_DK)
            tk.Label(self.win, text=self.text, justify="left", wraplength=self.wrap, background=theme.STONE,
                     foreground=theme.BONE, font=(theme.FONT_UI, 9), padx=10, pady=7, borderwidth=0).pack(padx=1, pady=1)
            self.win.update_idletasks()
            sw, sh = self.w.winfo_screenwidth(), self.w.winfo_screenheight()
            x = max(0, min(x, sw - self.win.winfo_reqwidth() - 8))
            if y + self.win.winfo_reqheight() > sh - 40:
                y = self.w.winfo_rooty() - self.win.winfo_reqheight() - 6
            self.win.wm_geometry(f"+{x}+{y}")
        except Exception:
            self.win = None


def tip(widget, text):
    """Attach a tooltip and return the widget."""
    Tip(widget, text)
    return widget


# =============================================================================== help pages
# Each page is a list of (kind, text): "h" heading, "p" paragraph, "b" bullet, "x" worked example, "n" note.
PLANNER_HELP = [
    ("h", "What the Team Planner is for"),
    ("p", "You have several warriors and each can challenge one opponent this turn. The arena tabs find the best "
          "target for ONE warrior at a time, so two of your warriors can end up wanting the same opponent. The "
          "planner looks at all of your warriors together and gives each one a different target so the whole team "
          "is expected to win as many fights as possible."),
    ("h", "Quick start"),
    ("b", "1. Pick the Arena and the Manager (all of that manager's teams are planned together)."),
    ("b", "2. Optional: open the 'Who is in the plan' tab and untick any warrior you want left out of this turn."),
    ("b", "3. Press Build plan. It runs real simulated fights, so it takes a while (the status line shows progress)."),
    ("b", "4. Read the table. One row per warrior: who it should challenge, that opponent's race, record and team, "
          "the chance to win and the chance the opponent accepts."),
    ("b", "5. Not happy with a pick? Select the warrior and use 'Change a pick' (below). This is instant."),
    ("b", "6. When you are happy, Copy turn sheet / Save as .txt / Save as .csv to take the plan with you."),
    ("h", "Worked example"),
    ("x", "You manage three warriors. After Build plan, the best opponent for each on its own would be:\n"
          "    Grimtooth: Bonecrusher 85%     Vex: Bonecrusher 80%     Mara: Hollow Jack 60%\n"
          "Grimtooth and Vex both want Bonecrusher, but only one of them can have him. The planner compares every "
          "legal way to share the targets and keeps the best total. Say Vex's next best is Skarn at 78%:\n"
          "    Grimtooth -> Bonecrusher 85%,  Vex -> Skarn 78%,  Mara -> Hollow Jack 60%   (total 2.23 wins)\n"
          "That beats giving Bonecrusher to Vex and sending Grimtooth to a 70% fight (total 2.10).\n"
          "Vex's Notes cell then reads: best pick Bonecrusher goes to Grimtooth. The headline says: "
          "3 of 3 warriors challenge: about 2.2 wins expected (74% each).\n"
          "(These names and numbers are only an illustration.)"),
    ("h", "The table, column by column"),
    ("b", "Warrior / Team: yours."),
    ("b", "Challenge: the opponent this warrior should challenge. Race and Record (wins-losses-kills) are the "
          "opponent's, shown after their latest fight."),
    ("b", "Their team (manager): who owns that opponent."),
    ("b", "Win %: how often your warrior won in the simulated fights against that opponent. Green rows are 70% or "
          "better, red rows are under 40%. It is an estimate: with 100 fights it can be off by several points."),
    ("b", "Accept: the chance the opponent accepts your challenge (the game decides this, not the simulation). "
          "A challenge that is declined does not become a fight."),
    ("b", "Notes: CHAMPION (the target is the champion), 'locked by you', 'avoids you' (the opponent's strategy "
          "avoids your warrior), or 'best pick X goes to Y' (the warrior's own favourite was given to a teammate)."),
    ("b", "Greyed rows are warriors that sit out. The Notes cell says why."),
    ("h", "The headline and the line under it"),
    ("p", "'8 of 9 warriors challenge: about 5.9 wins expected (73% each). 1 sits out.' 'Expected wins' is the sum "
          "of the win rates, not a promise. Under it: how many double-booked targets were avoided (cases where two "
          "warriors both wanted the same opponent), how many picks you locked, and how many fights were simulated. "
          "Select a warrior to see its tier, recognition, record and presence, and how many warriors are in its "
          "challenge pool."),
    ("h", "The top row"),
    ("b", "Arena, Manager: whose plan. Changing them clears the current plan."),
    ("b", "Sims per matchup: fights simulated for each finalist matchup. 50 is quick, 200 is steadier. "
          "More sims = more accurate Win % but a longer wait."),
    ("b", "Build plan: runs the simulations and builds the plan. Cancel stops a run in progress."),
    ("b", "Options: shows or hides the extra settings (next section)."),
    ("h", "Options (press the Options button)"),
    ("b", "Minimum win %: a warrior sits out rather than take a fight it is less likely to win than this. "
          "Example: at 50, a warrior whose best option is 45% sits out ('no target at 50% or better'). Set it to "
          "0 if every warrior must fight. Changes apply instantly."),
    ("b", "Weigh by accept chance: scores each target as win % x accept %. Example: Target A is 90% to win but "
          "accepts only 20% of the time (score 18). Target B is 70% to win and accepts 90% (score 63). With this "
          "ticked the plan prefers B. Instant."),
    ("b", "Count my deaths against a target: subtracts half the chance your warrior dies. Example: 80% win with "
          "20% deaths scores 70, while 75% win with 0% deaths scores 75. Use it for warriors you cannot afford to "
          "lose. Instant."),
    ("b", "Include champion: lets the champion be a possible target. Applies when you next press Build plan."),
    ("b", "Skip opponents who avoid me: leaves out opponents whose strategy avoids your warrior, since they would "
          "refuse. Applies when you next press Build plan."),
    ("b", "Quick-screen sims / Finalists per warrior: to save time, every opponent first gets a few fights "
          "(the screen); only each warrior's best finalists then get the full 'Sims per matchup'. Raise finalists "
          "to be more thorough, lower it for speed. Applies when you next press Build plan."),
    ("b", "Leave out managers: pick managers whose warriors must never be a target (for example allies, or a manager you do not want to fight this turn). Press Choose..., tick the names, then Use these. If a plan is already built it updates instantly and any pick against those managers is replaced; if you want to put a manager back, press Build plan again so their warriors are included in the fights. The list is remembered between sessions. Clear empties it."),
    ("x", "Example: Grimtooth is planned against Skarn, who belongs to manager Ilneval. You tick Ilneval in Leave out managers. Skarn and every other Ilneval warrior disappear from the choices; Grimtooth is re-planned to the best remaining opponent, and the line under the headline reads: Leaving out: Ilneval."),
    ("b", "Skip 0-0-0 opponents: a warrior with no fights yet is never picked as a target, unless your own warrior is also 0-0-0. Changes apply instantly."),
    ("b", "Match experience: aims for opponents with a similar number of fights (wins + losses). The allowed gap is 4 fights for warriors below Veterans and 8 for Veterans and above (both editable). Prefer lowers the score of a target outside the gap by 3 points per extra fight, so a closer match wins unless the far one is clearly better. Require forbids targets outside the gap. Off ignores experience. The champion is exempt."),
    ("x", "Example: Rookie Brak has 6 fights. Gap for his tier is 4, so 2 to 10 fights is ideal. Target A has 20 fights and a 70% win chance; target B has 8 fights and 66%. A is 10 over the gap, so its score drops by 30 points and B is chosen. In Require mode A would not be offered at all."),
    ("p", "Rule of thumb: the three plan-scoring options, Leave out managers and the two rules above change the answer immediately; the other options and the "
          "top row need Build plan again."),
    ("h", "Change a pick (bottom tab)"),
    ("p", "Select a warrior in the table. The tab lists every opponent it could challenge, best first, with the "
          "Status of each: 'In the plan', 'Taken by <teammate>', 'Below 50%' (under your minimum) or 'Free'. "
          "Deaths is how many of the simulated fights your warrior died in."),
    ("b", "Use this target (or double-click a row): force this pairing. If a teammate had it, the teammate is "
          "re-planned to something else. Nobody can be locked to a target another locked warrior already has."),
    ("b", "Sit this warrior out: this warrior does not challenge this turn."),
    ("b", "Let the plan choose: removes the lock on the selected warrior."),
    ("b", "Clear all locks: removes every lock and sit-out."),
    ("x", "Example: Mara is planned against Hollow Jack at 60%, but you want her to fight Skarn, who is 'Taken by Vex'. "
          "Select Mara, pick Skarn, press Use this target. Vex is automatically moved to her next best free "
          "opponent and the headline total updates. No new fights are run."),
    ("h", "Who is in the plan (bottom tab)"),
    ("p", "Click the box in the In column to include or leave out a warrior (All / None tick everything or nothing). "
          "'Targets in range' is how many opponents that warrior may legally challenge. Leave out warriors who are "
          "injured, retiring, or that you want to keep out of danger, then press Build plan. Leaving someone out "
          "also frees the targets they would have taken."),
    ("h", "Saving and sharing the plan"),
    ("b", "Copy turn sheet: puts a plain-text list on the clipboard (paste it into a message, note or the "
          "game). Nothing is saved to disk."),
    ("b", "Save as .txt: the same list, saved as a text file."),
    ("b", "Save as .csv: a spreadsheet version with extra columns (wins, sims, kills, your deaths, their race and "
          "record). Opens in Excel."),
    ("b", "Open in single view (or double-click a table row): jumps to the arena tab for that warrior and "
          "opponent so you can watch a sample fight."),
    ("h", "Tips"),
    ("b", "Start with defaults and 50 sims to get a quick draft, then raise sims to 200 for the final plan."),
    ("b", "Changing a lock, the minimum win %, or the two scoring checkboxes never re-runs fights; it re-uses the "
          "results already computed, so experiment freely."),
    ("b", "Locks are cleared when you press Build plan again."),
    ("b", "The plan assumes the data you loaded. After new turn files arrive, reload (Settings > Reload saves, or "
          "Fetch from server) and build again."),
]

SERVER_HELP = ("Use this when you are away from the server. Enter your website's address (use https://) and the host "
               "password, then press Fetch latest from server. The newest teams, champions and the latest turn's "
               "uploads are downloaded into the server_data folder next to this app and loaded. The password is "
               "used only for this download and is never saved.")

TIPS = {
    # Team Planner
    "plan_arena": "Which arena to plan for. Changing it clears the current plan.",
    "plan_mgr": "Whose warriors to plan. Every team this manager owns in the arena is planned together. "
                "Start typing to jump to a name.",
    "plan_sims": "Fights simulated per finalist matchup. 50 = quick draft, 200 = steadier. More is slower.",
    "plan_build": "Runs the simulations, then picks one target per warrior so that no two warriors share a target "
                  "and the team's total expected wins is as high as possible.",
    "plan_cancel": "Stops the run in progress.",
    "plan_opts": "Show or hide extra settings: minimum win %, scoring options, champion, screening.",
    "plan_open": "Open the selected warrior and its planned opponent on the arena tab so you can watch a sample fight. "
                 "Double-clicking a row does the same.",
    "plan_copy": "Copies a plain-text turn sheet to the clipboard. Paste it anywhere. Nothing is saved to disk.",
    "plan_txt": "Saves the same turn sheet as a .txt file.",
    "plan_csv": "Saves a spreadsheet (.csv) with wins, sims, kills, your deaths and the opponent's race and record.",
    "plan_use": "Force the selected warrior to challenge the selected opponent. A teammate who had that opponent is "
                "re-planned to another target. No new fights are run.",
    "plan_sit": "The selected warrior does not challenge this turn.",
    "plan_unlock": "Remove the lock on the selected warrior and let the plan choose again.",
    "plan_clear": "Remove every lock and sit-out you have made.",
    "plan_all": "Include every warrior in the plan (then press Build plan).",
    "plan_none": "Leave every warrior out, then tick the ones you want.",
    "opt_min": "A warrior sits out rather than take a fight it is less likely to win than this percentage. "
               "Set 0 so everyone fights. Applies instantly. Remembered between sessions.",
    "opt_acc": "Score targets as win % times accept %, so a target that will probably decline is worth less. "
               "Applies instantly.",
    "opt_death": "Subtract half of your warrior's chance of dying from each target's score. Useful for warriors "
                 "you cannot afford to lose. Applies instantly.",
    "opt_excl": "Managers whose warriors will never be picked as targets. Use Choose... to change the list.",
    "opt_excl_pick": "Open a list of the other managers in this arena and tick the ones to leave out. Applies instantly to a plan you have already built.",
    "opt_excl_clear": "Stop leaving out any managers. If you already built a plan, press Build plan again so their warriors are simulated.",
    "opt_skipnew": "Never challenge an opponent with a 0-0-0 record, unless your own warrior is 0-0-0. Applies instantly; to put them back after building, press Build plan.",
    "opt_xp": "Prefer = a target whose fight count differs from your warrior by more than the allowed gap scores 3 points lower per extra fight, so a closer match wins when it is nearly as good. Require = targets outside the gap are not allowed at all. Off = ignore experience. The champion is exempt. Applies instantly.",
    "opt_gap_low": "Allowed difference in fights (wins + losses) for warriors below Veterans: Adepts, Initiates, Rookies and Recruits. Default 4.",
    "opt_rot": "Prefer = a target this warrior challenged in the last few turns scores 8 points lower, so a nearly-as-good alternative gets the slot. Require = recent targets are not allowed (unless nothing else is left). Off = ignore history. Uses each warrior's fight history, so fetch fresh server data first. Applies instantly.",
    "opt_rot_turns": "How many past turns count as recent. 1 = only last turn's challenge.",
    "opt_gap_high": "Allowed difference in fights for Veterans, Experts and Elites. Default 8.",
    "opt_champ": "Allow the champion as a target. Takes effect when you press Build plan.",
    "opt_avoid": "Leave out opponents whose strategy avoids your warrior. Takes effect when you press Build plan.",
    "opt_screen": "Every opponent first gets this many quick fights. Takes effect when you press Build plan.",
    "opt_final": "Only this many best opponents per warrior then get the full Sims per matchup. "
                 "Higher = more thorough, slower. Takes effect when you press Build plan.",
    # Settings > Server
    "srv_url": "Your website's address, for example https://example.com. Use https so the password is encrypted.",
    "srv_pw": "The league host password. Used for this download only; never saved to disk.",
    "srv_fetch": "Download the newest teams, champions and latest turn files from the server's admin panel into "
                 "the server_data folder, then load them. If it fails, your current data is left untouched.",
    "srv_cancel": "Stop the download.",
}



# =============================================================================== tips for every other control
# Buttons and check boxes are matched by their text; entries, spinboxes and drop-downs by the label beside them.
TEXT_TIPS = {
    "Include champion": "Add the arena champion to the possible targets when the rules allow it. It has no effect in "
                        "the Soul Spire, which has no champion challenge.",
    "Find best challenges": "Simulates this warrior against every opponent in its challenge pool (after the Opponents "
                            "from filter) and ranks them by win %. The table fills in as results arrive.",
    "Cancel": "Stops the run in progress. Results already finished are kept.",
    "View a sample fight vs selected": "Plays one full fight, round by round, against the selected opponent. "
                                       "Use Roll another in that window for a new fight.",
    "Send to Loadout Lab": "Opens this warrior in the Loadout Lab with the same arena, manager, team and warrior "
                           "selected, so you can try gear and strategy changes.",
    "Export all to CSV": "Saves every ranked opponent (not just the rows shown) to a spreadsheet file.",
    "Simulate": "Fights your warrior against the chosen opponent and shows wins, kills, how often your warrior "
                "dies, the average fight length and the accept chance.",
    "Any warrior in this arena (ignore challenge range)": "For 'what if' matchups: choose from every warrior in the "
                                                          "arena that belongs to a different manager, not only the "
                                                          "ones you are allowed to challenge.",
    "Roll another": "Plays a new fight against the same opponent.",
    "Browse...": "Choose a folder.",
    "Reload saves": "Re-reads the saves folder and refreshes every tab. Use it after new turn files arrive.",
    "New random seeds each run (leave off for repeatable results)": "Off: the same inputs always give the same "
                                                                    "results. On: every run uses fresh random seeds.",
    "Compare vs original": "Runs the original loadout and your modified loadout against the same opponents and "
                           "shows the difference on the Compare results tab.",
    "Reset to original": "Reloads the warrior as saved, discarding every edit in the gear and strategy editors.",
    "Stop & refresh data": "Stops any running simulation immediately, re-reads the saves, and keeps your edits.",
    "View sample fight (modified) vs selected row": "Plays one fight using your modified loadout against the "
                                                     "opponent selected in Compare results.",
    "Assume new weapons have the same skill as the current primary": "A weapon the warrior has not trained has no "
                                                                      "skill. Tick this to test a new weapon as if it "
                                                                      "were trained as well as the current primary.",
    "Use challenge strategies in challenge fights": "Challenge fights can use their own strategy set. Tick to test "
                                                    "that set; untick to use the standard set.",
    "Update row": "Save the editor boxes into the selected strategy row.",
    "Add row": "Add the editor boxes as a new strategy row (up to 6 rows in total).",
    "Delete row": "Remove the selected strategy row. The default Always row cannot be deleted.",
    "Move up": "Move the selected row earlier. Rows are checked from the top and the first one whose trigger "
               "applies is used.",
    "Move down": "Move the selected row later.",
    "Export as client template...": "Saves the strategy rows as a template file the game client can load.",
    "Reverse order": "Flip the sort order of the results.",
    "Armor": "Include every armor choice in the auto-sweep.",
    "Helm": "Include every helm choice in the auto-sweep.",
    "Primary weapon": "Include every primary weapon choice in the auto-sweep.",
    "Off-hand": "Include every off-hand choice (shield or weapon) in the auto-sweep.",
    "Default style": "Try each fighting style on the default (Always) strategy row.",
    "Default activity": "Try each activity level on the default (Always) strategy row.",
    "Style/activity grid": "Also test every style and activity combination and draw it as a heat map on the "
                           "Style grid tab.",
    "Run auto-sweep": "Tries each option in the ticked categories, one at a time, on top of the current loadout, "
                      "and ranks them by win rate. Sweeps use at most 50 fights per matchup.",
    "Resume sweep": "Continue the sweep that was stopped, without redoing finished options.",
    "Apply selected option to editor": "Put the selected sweep result into the editors. Press Compare vs original to "
                                       "confirm it with more fights.",
    "Open grid in its own window": "Show the style grid in a larger separate window.",
    "Save current loadout...": "Store the gear and strategy tables now in the editors under a name.",
}

FIELD_TIPS = {
    "Manager": "Whose warriors to choose from. Type to jump to a name.",
    "Team": "One of this manager's teams.",
    "Warrior": "The warrior to work with. The challenge pool is recalculated each time you change it.",
    "Arena": "Which arena the warrior fights in.",
    "Opponents from": "Limit the targets to one manager's warriors, or leave on All managers.",
    "Opponent": "A single opponent to fight. Type to jump to a name.",
    "Sims per matchup": "Fights simulated per opponent (1 to 2000). More is steadier but slower. Shared with the "
                        "Settings tab, the Lab and the Planner.",
    "Show top": "How many ranked opponents the table lists (1 to 500). The CSV export always has everyone.",
    "Armor": "Armor worn in the modified loadout. The original is shown in grey beside it.",
    "Helm": "Helm worn in the modified loadout.",
    "Primary weapon": "Main-hand weapon. Skill for the new weapon is shown beside it.",
    "Off-hand": "Off-hand item: a shield or a second weapon.",
    "Backup weapon": "Weapon switched to if the primary is lost.",
    "Set": "Which strategy set to edit: the standard set or the challenge set.",
    "Strategy row to optimize": "The row whose style and activity the grid and sweep will vary.",
    "Trigger for a new row": "When the grid adds a new row, this is the trigger it uses.",
    "Sweep against (one warrior is fastest)": "Who the sweep fights. One opponent is much faster than many.",
    "Saves folder": "The server's saves folder: the one holding teams, elite, veteran and league.",
    "Game folder (engine)": "The folder containing combat.py and warrior.py. Restart the app after changing it.",
    "Templates folder": "Where Export as client template starts. Use the strategy_templates folder in your "
                        "manager's client folder.",
    "CPU workers": "How many processes simulate at the same time. More is faster, up to your CPU's core count.",
    "Name": "A short name for this build.",
    "Note (optional)": "Anything you want to remember about this build.",
}

EDITOR_COL_TIPS = {
    "trigger": "When this row applies (for example when your HP is low or the opponent is down).",
    "style": "Fighting style used while this row applies.",
    "act": "Activity level while this row applies.",
    "aim": "Where to aim attacks while this row applies.",
    "defense": "Where to defend while this row applies.",
}


def _row_label(w):
    """Text of the label that names an input: same grid row to its left, else the nearest earlier text label."""
    try:
        sibs = w.master.winfo_children()
        gi = w.grid_info()
        if gi:
            row, col = int(gi.get("row", 0)), int(gi.get("column", 0))
            best, best_col = None, -1
            for s in sibs:
                if s is w or s.winfo_class() not in ("TLabel", "Label"):
                    continue
                si = s.grid_info()
                if not si or not str(s.cget("text")).strip():
                    continue
                sc = int(si.get("column", 0))
                if int(si.get("row", -1)) == row and sc < col and sc > best_col:
                    best, best_col = s, sc
            if best is not None:
                return str(best.cget("text")).strip()
        else:
            for s in reversed(sibs[:sibs.index(w)]):
                if s.winfo_class() in ("TLabel", "Label") and str(s.cget("text")).strip():
                    return str(s.cget("text")).strip()
    except Exception:
        pass
    return ""


def auto_tips(root):
    """Give every button, check box and input under root a tooltip, unless it already has one. Returns the count."""
    n = 0
    for w in root.winfo_children():
        n += auto_tips(w)
        cls = w.winfo_class()
        if getattr(w, "_cf_tip", None) is not None:
            continue
        text = ""
        if cls in ("TButton", "TCheckbutton", "Button", "Checkbutton"):
            try:
                text = TEXT_TIPS.get(str(w.cget("text")), "")
            except Exception:
                pass
        elif cls in ("TEntry", "TSpinbox", "TCombobox", "Entry", "Spinbox"):
            text = FIELD_TIPS.get(_row_label(w), "")
        if text:
            Tip(w, text)
            n += 1
    return n


def render(text_widget, page):
    """Fill a read-only Text widget from a help page."""
    t = text_widget
    t.configure(state="normal")
    t.delete("1.0", "end")
    t.tag_configure("h", font=(theme.FONT_SERIF, 13, "bold"), foreground=theme.BRASS, spacing1=14, spacing3=4)
    t.tag_configure("p", font=(theme.FONT_UI, 10), foreground=theme.BONE, spacing3=4, lmargin1=4, lmargin2=4)
    t.tag_configure("b", font=(theme.FONT_UI, 10), foreground=theme.BONE, spacing3=3, lmargin1=18, lmargin2=34)
    t.tag_configure("x", font=(theme.FONT_MONO, 9), foreground=theme.BONE, background=theme.SLAB, spacing1=4,
                    spacing3=6, lmargin1=14, lmargin2=14, rmargin=10)
    t.tag_configure("n", font=(theme.FONT_UI, 10, "italic"), foreground=theme.DUST, lmargin1=4, lmargin2=4)
    for kind, text in page:
        t.insert("end", text + "\n", kind)
    t.configure(state="disabled")


def help_pane(parent, page):
    """A scrollable read-only help page. Returns the frame."""
    fr = ttk.Frame(parent)
    t = tk.Text(fr, wrap="word", borderwidth=0, highlightthickness=0, background=theme.PIT, foreground=theme.BONE,
                padx=14, pady=4, cursor="arrow", insertwidth=0)
    sb = ttk.Scrollbar(fr, orient="vertical", command=t.yview)
    t.configure(yscrollcommand=sb.set)
    t.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    render(t, page)
    fr.text = t
    return fr


class ScrollFrame(ttk.Frame):
    """A frame whose content scrolls (scroll bar and mouse wheel) when the window is too small to show it all.
    Put widgets in `.body`."""

    def __init__(self, parent, padding=16):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, background=theme.PIT, highlightthickness=0, borderwidth=0)
        self.sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.sb.set)
        self.sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = ttk.Frame(self.canvas, padding=padding)
        self._win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._on_body)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)
        self.body.bind("<Enter>", self._bind_wheel)

    def _on_body(self, _e=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self._toggle_bar()

    def _on_canvas(self, e):
        self.canvas.itemconfigure(self._win, width=e.width)
        self._toggle_bar()

    def _toggle_bar(self):
        need = self.body.winfo_reqheight() > self.canvas.winfo_height()
        if need and not self.sb.winfo_ismapped():
            self.sb.pack(side="right", fill="y", before=self.canvas)
        elif not need and self.sb.winfo_ismapped():
            self.sb.pack_forget()
            self.canvas.yview_moveto(0)

    def _bind_wheel(self, _e=None):
        self.canvas.bind_all("<MouseWheel>", self._wheel)

    def _unbind_wheel(self, _e=None):
        # keep the binding while the pointer is over a child of this frame
        try:
            w = self.winfo_containing(*self.winfo_pointerxy())
        except Exception:
            w = None
        while w is not None and w is not self:
            w = getattr(w, "master", None)
        if w is None:
            self.canvas.unbind_all("<MouseWheel>")

    def _wheel(self, e):
        if self.sb.winfo_ismapped():
            self.canvas.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")
