# Bloodspire Warrior Optimizer: User Guide

The Warrior Optimizer is a desktop tool for Bloodspire managers. It runs the game's own combat engine thousands of times, on your computer, to answer two practical questions about one of your warriors:

1. **Who should I challenge?** It simulates your warrior against every opponent it is allowed to challenge and ranks them by how often your warrior wins.
2. **How should I equip and instruct this warrior?** It changes armor, weapons and strategy rows on a *copy* of the warrior and compares the copy against the original, fight for fight. An auto-sweep can try every option in a category for you, and a style/activity grid maps all 150 combinations of fighting style and activity level.

Nothing the tool does ever changes the game. It reads your saves folder and never writes to it. To use a result, you make the change in the game yourself.

> **Related documents.** `README.md` is a one-page quick reference. `ARCHITECTURE.md` is the developer reference (code structure, data formats, algorithms). This guide is for people using the tool.
>
> **A note on names.** The app is called *Bloodspire Warrior Optimizer*. The folder is still named `ChallengeFinder` and the main file `challenge_finder.py`, because renaming them would break the launcher and your saved settings.

---

## Contents

1. [Install and first run](#1-install-and-first-run)
2. [Concepts and vocabulary](#2-concepts-and-vocabulary)
3. [A tour of the window](#3-a-tour-of-the-window)
4. [Workflows](#4-workflows)
5. [Reading the results](#5-reading-the-results)
6. [The strategy editor in detail](#6-the-strategy-editor-in-detail)
7. [Gear in detail](#7-gear-in-detail)
8. [Auto-sweep in detail](#8-auto-sweep-in-detail)
9. [The style grid in detail](#9-the-style-grid-in-detail)
10. [Rules for who can be challenged](#10-rules-for-who-can-be-challenged)
11. [Speed, workers and run times](#11-speed-workers-and-run-times)
12. [What the tool does not do](#12-what-the-tool-does-not-do)
13. [Reference tables](#13-reference-tables)
14. [Troubleshooting and FAQ](#14-troubleshooting-and-faq)

---

## 1. Install and first run

### What you need

- **Python 3** with **tkinter**. The standard Python installer for Windows includes both. No other packages are used.
- A copy of the **game's code folder** (the one containing `combat.py`, `warrior.py`, `armor.py`, `weapons.py`, `strategy.py` and `narrative.py`). The tool imports these files, so it always uses the same rules as your game.
- The server's **saves folder** (the one containing `teams/`, `elite/`, `veteran/` and `league/`).

The tool loads the game's source code and reads full opponent data, so keep it private.

### Starting it

Double-click `RunChallengeFinder.bat`, or in a terminal from this folder:

```
python challenge_finder.py
```

On the first run the app looks for the game folder in this folder's parent. If it can't find the engine or the saves, it opens the **Settings** tab and shows a red message explaining what is missing.

### Pointing it at your folders

1. Open the **Settings** tab.
2. **Saves folder:** click *Browse...* and choose the server's saves folder. It must contain at least one of `teams`, `elite` or `veteran`.
3. **Game folder (engine):** choose the folder containing `combat.py` and `warrior.py`. If you change this after the engine has loaded, restart the app.
4. Click **Reload saves**.

The folders are remembered in `settings.json`. Nothing is hard-coded, so you can point the tool at a different copy of the saves, such as production data on another machine, at any time.

### Refreshing data

The tool reads the saves when it starts and when you click **Reload saves** (Settings tab) or **Stop & refresh data** (Loadout Lab). If the game advances a turn while the tool is open, reload to see the new records and rosters. Your Manager and Team selections are kept across a reload, and so is your Warrior if that warrior still exists.

---

## 2. Concepts and vocabulary

| Term | Meaning |
|---|---|
| **Arena** | One of three separate populations: *Regular Arena*, *Elite Spire* and *Soul Spire*. Each has its own teams and warriors. A tab only ever uses one arena's warriors. |
| **Manager, Team, Warrior** | A manager runs one or more teams; a team holds warriors. You pick them in that order. |
| **Recognition (Rec)** | A warrior's fame score. It decides the warrior's tier. |
| **Tier** | Recruits, Rookies, Initiates, Adepts, Veterans, Experts, Elites, and the single Champion. From recognition: 13+ Rookies, 26+ Initiates, 41+ Adepts, 56+ Veterans, 71+ Experts, 87+ Elites; below 13 is Recruits. |
| **Presence (PRE)** | A stat that shifts how likely an opponent is to accept your challenge. |
| **Challenge** | A fight where one warrior (the *challenger*) calls out another. The tool always simulates your warrior as the challenger, in the challenge fight type. |
| **Accept %** | The chance the opponent accepts: 75 + your PRE − their PRE, limited to 5 to 95. For the champion the starting value is 100 instead of 75. |
| **W-L-K** | A record written as *wins-losses-kills*, for example `7-3-2`. Kills are fights that ended in the opponent's death. |
| **Sim / sims per matchup** | One simulated fight. "Sims per matchup" is how many times your warrior fights each opponent. |
| **Win %** | Wins divided by simulated fights. It is an *estimate*; more sims make it steadier. |
| **Loadout** | A warrior's armor, helm, weapons and strategy rows. |
| **Build** | A specific loadout being tested. The *original* build is the warrior exactly as saved. A *modified* build is the original plus your edits. |
| **Strategy row** | One line of a warrior's tactics: a **trigger** (when it applies), a **style**, an **activity level**, and optional **aim** and **defense** points. A warrior has up to 6 rows, read top to bottom each minute. |
| **Default row** | The row whose trigger starts with "Always". It applies when no earlier row's trigger matches. |
| **Standard set / Challenge set** | Two separate strategy tables. The Challenge set is used in challenge fights only when "Use challenge strategies in challenge fights" is on. |
| **Effective set** | The set that will actually be used in simulated challenge fights: the Challenge set when it is enabled and not empty, otherwise the Standard set. |
| **Seed** | The starting number for a fight's randomness. The tool derives seeds from the two warriors' names, so the same inputs give the same results. |
| **Noise** | Random variation in a win rate because only a limited number of fights were simulated. Differences smaller than the noise margin are not meaningful. |

---

## 3. A tour of the window

The window has a title strip across the top and five tabs: **Regular Arena**, **Elite Spire**, **Soul Spire**, **Loadout Lab** and **Settings**.

### 3.1 Picking a warrior: Manager, Team, Warrior

The same three dropdowns appear on every arena tab and in the Loadout Lab.

```
Manager  [ Ilneval            v]   Team  [ LAST COMMAND     v]   Warrior  [ TAINTED ANGEL   v]
```

- Choosing a **Manager** fills **Team** with only that manager's teams. Choosing a **Team** fills **Warrior** with that team's living warriors. The warrior's challenge pool is recalculated each time.
- Managers are sorted A to Z regardless of capitals. A manager who only runs AI teams is tagged `[AI]`.
- **Type to jump.** Click a dropdown (or tab to it) and type: `i` jumps to the first entry beginning with I; keep typing within about a second to narrow it (`il`). It works on every dropdown, including **Opponents from**, **Opponent**, and the Single opponent list. It also works while the dropdown list is open; press Enter to confirm the highlighted entry. To start over, pause for a second and type a new letter.
- Reloading the saves keeps your manager and team, and keeps your warrior when switching teams if the same warrior exists on the new team.

**Hover help.** Rest the mouse on any button, check box, drop-down or input box anywhere in the app and a small note explains what it does. The wording lives in `cf_help.py`.

### 3.2 Arena tabs

```
+- Challenger -----------------------------------------------------------------+
| Manager [..] Team [..] Warrior [..]                                          |
| Opponents from [All managers] [x] Include champion  Sims per matchup [100]   |
|                                                          Show top [30]       |
| <warrior summary and size of the challenge pool>                             |
+------------------------------------------------------------------------------+
[Find best challenges] [Cancel]  [View a sample fight] [Send to Loadout Lab] [Export all to CSV]     progress
 Ranked targets | Single opponent
+------------------------------------------------------------------------------+
| # Opponent  Race  W-L-K  Team  Manager  Tier  Rec  Fights  Wins  Win%  ...   |
```

**Challenger card**

| Control | Effect |
|---|---|
| Manager / Team / Warrior | Your warrior (see 3.1). |
| **Opponents from** | Limits the targets to one manager's warriors, or *(All managers)*. |
| **Include champion** | Adds the arena champion to the targets when the rules allow (see section 10). It has no effect in the Soul Spire, which has no champion challenge. |
| **Sims per matchup** | Fights per opponent (1 to 2000). Shared with the Settings tab and the Lab. |
| **Show top** | How many ranked opponents the table lists (1 to 500). The CSV export always contains everyone. |
| Summary line | Your warrior's tier, recognition, record and presence, plus how many warriors are in the challenge pool. |

**Action bar**

| Button | Effect |
|---|---|
| **Find best challenges** | Simulates your warrior against every opponent in the pool (after the *Opponents from* filter). The table fills in as results arrive. |
| **Cancel** | Stops the scan. Results already finished stay on screen. |
| **View a sample fight vs selected** | Opens a window with one full fight narrative against the selected opponent. Select a row in *Ranked targets*, or choose an opponent in *Single opponent*. **Roll another** plays a new fight. The badge shows Win or Loss. |
| **Send to Loadout Lab** | Opens this warrior in the Lab's Loadout tab. |
| **Export all to CSV** | Saves every ranked opponent. See section 13.2 for the columns. |

**Ranked targets** shows the table. Rows are ordered by win %, then kills, then fewer of your deaths, then accept %, then name. Green-tinted rows are 70% wins or better; red-tinted rows are under 40%; the champion's name is brass. If the table is wider than the window, use the scroll bar along its bottom edge.

**Single opponent** simulates one opponent. Pick the opponent, click **Simulate**, and a result line appears: wins, kills, how often your warrior dies, the average fight length and the accept chance. Tick **Any warrior in this arena (ignore challenge range)** to choose from every warrior in the arena that belongs to a different manager, not only those you may challenge. Use this for "what if" matchups. This mode does not skip teams that have been idle, and it applies the normal accept formula even to the champion.

### 3.3 Loadout Lab

The Lab opens with a picker and an action bar that stay visible, with four tabs underneath.

```
+- Warrior and opponents --------------------------------------------------+
| Arena [..] Manager [..] Team [..] Warrior [..]                           |
| Opponents from [..]  Opponent [..]  Sims per matchup [..]               |
+--------------------------------------------------------------------------+
[Compare vs original] [Cancel] [Reset to original] [Stop & refresh data] [View sample fight ...]
 Loadout | Compare results | Auto-sweep | Style grid
```

- **Opponents from** and **Opponent** choose who the Lab fights: everyone in range, one manager's warriors, or a single opponent.
- **Compare vs original** runs the original and modified builds against those opponents and switches to *Compare results*.
- **Reset to original** reloads the warrior into the editors, discarding your edits.
- **Stop & refresh data** kills any running simulation, re-reads the saves, and keeps your edits (see section 8.5).
- **View sample fight (modified) vs selected row** plays one fight using the *modified* build against the opponent selected in *Compare results*.

The four tabs are described in sections 6 to 9. In short:

| Tab | Purpose |
|---|---|
| **Loadout** | Edit gear and strategy rows. |
| **Compare results** | Original versus modified, opponent by opponent. |
| **Auto-sweep** | Try every option in the categories you tick. |
| **Style grid** | A heat map of every style and activity combination. |

### 3.4 Settings tab

| Setting | Meaning |
|---|---|
| Saves folder / Game folder (engine) | See section 1. |
| **Reload saves** | Re-reads the saves and refreshes every tab. |
| **Sims per matchup** | Fights per opponent (1 to 2000). |
| **Show top** | Ranked rows shown on arena tabs (1 to 500). |
| **CPU workers** | How many processes simulate in parallel (1 to 64). |
| **New random seeds each run** | Off (default): the same inputs always give the same results. On: every run uses fresh random seeds. |

Sims per matchup and Show top also appear on the arena and Lab screens so you can change them where you work.

**Server group (Settings).** For use away from home; see workflow J. *Server web address* is your website (use `https://`). *Host password* is the league host password; it is used for the download only and is never saved. **Fetch latest from server** downloads the newest teams, champions and latest turn files into the `server_data` folder next to the app, then loads them. The line under the buttons shows the turn and time of the last fetch. **Cancel** stops a download. If anything fails, the data you already have is left untouched (the previous copy is kept as `server_data.prev`).

### 3.5 Team Planner tab (in detail)

**What it is for.** The arena tabs find the best opponent for one warrior at a time, so two of your warriors can easily want the same target. The planner looks at every warrior a manager owns in the arena and gives each one a *different* opponent, choosing the combination with the highest total expected wins. It uses the same fight engine and the same challenge rules as the arena tabs.

**The top row**

| Control | What it does |
|---|---|
| **Arena** | Which arena to plan. Changing it clears the current plan. |
| **Manager** | Whose warriors to plan. All of that manager's teams are planned together. Start typing to jump to a name. |
| **Sims per matchup** | Fights simulated for each finalist matchup. 50 is a quick draft, 200 is steadier. More sims = more accurate Win % but a longer wait. |
| **Build plan** | Runs the simulations and builds the plan. The status line shows progress and time left. |
| **Cancel** | Stops a run in progress. |
| **Options** | Shows or hides the extra settings below. |

**Options**

| Option | What it does | When it applies |
|---|---|---|
| **Minimum win %** (default 50) | A warrior sits out rather than take a fight it is less likely to win than this. Set 0 if everyone must fight. Your last value is remembered between sessions, so set it to 80 once and it stays 80. | Instantly |
| **Weigh by accept chance** | Scores each target as win % x accept %, so a target who will probably decline is worth less. | Instantly |
| **Count my deaths against a target** | Subtracts half the chance your warrior dies from the target's score. | Instantly |
| **Leave out managers** | Managers whose warriors are never picked as targets. **Choose...** opens a tick list (type to filter), **Clear** empties it. The list is remembered between sessions. | Instantly when removing choices; press Build plan to put a manager back |
| **Skip 0-0-0 opponents** (default on) | Never picks an opponent with a 0-0-0 record, unless your own warrior is 0-0-0. | Instantly; press Build plan to put them back |
| **Match experience** (default Prefer) | Compares fights (wins + losses). **Prefer**: a target further from your warrior's fight count than the allowed gap loses 3 points per extra fight, so a closer match wins unless the far one is clearly better. **Require**: targets outside the gap are not allowed. **Off**: ignore experience. The champion is exempt. | Instantly |
| **Gap, lower tiers** (default 4) / **upper tiers** (default 8) | Allowed difference in fights. *Upper* means Veterans, Experts and Elites; *lower* is Adepts and below. The gap used depends on your warrior's tier. | Instantly |
| **Include champion** | Lets the champion be a possible target. | Next Build plan |
| **Skip opponents who avoid me** | Leaves out opponents whose strategy avoids your warrior. | Next Build plan |
| **Quick-screen sims** (default 10) | Every opponent first gets this many quick fights. | Next Build plan |
| **Finalists per warrior** (default 12) | Only each warrior's best opponents from the screen get the full *Sims per matchup*. Higher is more thorough and slower. | Next Build plan |

**Reading the plan table** (one row per warrior)

| Column | Meaning |
|---|---|
| Warrior, Team | Your warrior and its team. |
| Challenge | The opponent this warrior should challenge. |
| Race, Record | The opponent's race and record (wins-losses-kills) after their latest fight. |
| Their team (manager) | Who owns the opponent. |
| Win % | The share of simulated fights your warrior won. Green is 70% or more, red is under 40%. It is an estimate (see 5.1). |
| Accept | The chance the opponent accepts the challenge. The game decides this, not the simulation. |
| Notes | **CHAMPION**: the target is the champion. **locked by you**: you chose this pairing. **avoids you**: the opponent's strategy avoids your warrior. **best pick X goes to Y**: this warrior's own favourite, X, was given to teammate Y because that made the team total higher. |

Greyed rows are warriors that sit out, with the reason in Notes (*sits out (you chose this)*, *no opponent in range*, or *no target at N% or better*).

**The headline** reads like "8 of 9 warriors challenge: about 5.9 wins expected (73% each). 1 sit out." *Expected wins* is the sum of the win rates: an average, not a promise. The grey line under it reports how many **double-booked targets were avoided** (times two warriors both wanted the same opponent), how many picks you locked, and how many fights were simulated. Select a warrior and the line below shows its tier, recognition, record and presence, and how many warriors are in its challenge pool.

**Change a pick (bottom tab).** Select a warrior in the table and this tab lists every opponent it may challenge, best first. *Status* is **In the plan**, **Taken by** a teammate, **Below N%** (under your minimum) or **Free**. *Deaths* is how many simulated fights your warrior died in.

| Button | What it does |
|---|---|
| **Use this target** (or double-click a row) | Forces this pairing. A teammate who had that opponent is re-planned to another one. You cannot lock two warriors to one target. |
| **Sit this warrior out** | This warrior does not challenge this turn. |
| **Let the plan choose** | Removes the lock on the selected warrior. |
| **Clear all locks** | Removes every lock and sit-out. |

All of these re-solve instantly from the fights already run; no new fights are simulated.

**Who is in the plan (bottom tab).** Click the box in the *In* column to include or leave out a warrior (**All** and **None** tick everything or nothing). *Targets in range* is how many opponents that warrior may legally challenge. Leave out anyone injured, retiring or that you want to keep safe, then press **Build plan** again. A warrior left out also frees the targets it would have taken.

**How to use this tab (bottom tab).** The same instructions, inside the app. It is shown until your first plan is built.

**Output buttons**

| Button | What it does |
|---|---|
| **Copy turn sheet** | Copies a plain-text list to the clipboard so you can paste it into a message or note. Nothing is saved to disk. |
| **Save as .txt** | Saves the same list as a text file. The suggested name includes the manager, arena and turn, for example `turn_sheet_Ilneval_normal_turn71.txt`. |
| **Save as .csv** | Saves a spreadsheet version with extra columns (wins, sims, kills, your deaths, their race and record). Suggested name, for example: `plan_Ilneval_normal_turn71.csv`. |
| **Open in single view** (or double-click a row) | Jumps to the arena tab with that warrior and opponent selected so you can watch a sample fight. |

Hover the mouse over any button, check box or input field in the planner for a short explanation.

**Worked example 1: sharing a favourite target.** After Build plan, each warrior's best opponent on its own would be Grimtooth: Bonecrusher 85%, Vex: Bonecrusher 80%, Mara: Hollow Jack 60%. Grimtooth and Vex both want Bonecrusher. Vex's next best is Skarn at 78%. The planner compares the ways to share:

| Plan | Total expected wins |
|---|---|
| Grimtooth to Bonecrusher (85), Vex to Skarn (78), Mara to Hollow Jack (60) | 2.23 |
| Vex to Bonecrusher (80), Grimtooth to a 70% fight, Mara to Hollow Jack (60) | 2.10 |

It picks the first. Vex's Notes read *best pick Bonecrusher goes to Grimtooth*, and the headline reads "3 of 3 warriors challenge: about 2.2 wins expected (74% each)". (Names and numbers are only an illustration.)

**Worked example 2: a target who may say no.** Target A: 90% to win, accepts 20% of the time. Target B: 70% to win, accepts 90%. Plain scoring prefers A. Tick **Weigh by accept chance** and the scores become 18 and 63, so B is chosen. The table updates immediately.

**Worked example 3: protecting a warrior.** Option A is an 80% win but your warrior died in 20% of the simulated fights; option B is 75% with no deaths. Ticking **Count my deaths against a target** scores A at 70 (80 minus half of 20) and B at 75, so B wins.

**Worked example 4: overriding the plan.** Mara is planned against Hollow Jack at 60%, but you want her to fight Skarn, who is *Taken by Vex*. Select Mara, select Skarn in **Change a pick**, press **Use this target**. Vex is moved to her next best free opponent and the headline total updates. To undo, select Mara and press **Let the plan choose**.

**Worked example 5: a manager you will not fight.** Grimtooth is planned against Skarn, who belongs to manager Ilneval. Open **Options**, press **Choose...** beside *Leave out managers*, tick Ilneval and press **Use these**. Every Ilneval warrior vanishes from the choices, Grimtooth is re-planned to the best remaining opponent, and the line under the headline reads *Leaving out: Ilneval.* If you later untick Ilneval, press **Build plan** again so their warriors are simulated.

**Worked example 6: someone must stay home.** Open **Who is in the plan**, untick the injured warrior, then press **Build plan**. The remaining warriors are planned without that warrior and can take targets it would have used.

**Worked example 7: matching experience.** Rookie Brak has 6 fights; for his tier the gap is 4, so 2 to 10 fights is ideal. Target A has 20 fights and a 70% win chance. Target B has 8 fights and 66%. A is 10 fights past the gap, so with **Prefer** its score drops by 30 points and B is chosen (the Notes column or Status shows how far past the gap a pick is). With **Require**, A is not offered at all. A 0-0-0 opponent is never offered to Brak while **Skip 0-0-0 opponents** is ticked, but a 0-0-0 warrior may still be matched with other 0-0-0 warriors.

**Tips.** Start with defaults and 50 sims for a draft, then raise to 200 for the plan you will actually send. Locks are cleared by Build plan. After new turn files arrive, reload (Settings > Reload saves, or Fetch from server) and build again.

### 3.6 Saved builds (Loadout Lab)

A *build* is the gear and strategy tables currently in the Lab editors. Use it to keep a loadout you like and reuse it on other warriors.

| Button | What it does |
|---|---|
| **Save build...** (editor bar) / **Save current loadout...** (Saved builds tab) | Stores the loadout under a name and an optional note. If you ran **Compare vs original** on exactly this loadout, its result is stored too. Saving under an existing name asks before replacing. |
| **Load into editor** | Puts the selected build in the editors for the warrior you have selected. It does not change the game; press **Compare vs original** to test it. |
| **Load and compare** | Loads the build and immediately runs Compare. |
| **Edit name / note...** | Rename it or change its note. |
| **Delete** | Removes it from the list. |

The scope box chooses which builds are listed: this warrior's, this team's, or everyone's.

**Example.** In the Lab you change a warrior to a spear with an Aggressive style and Compare shows +9 wins per 100 fights. Press **Save build...** and call it "Spear aggressive". Next turn, select a different warrior, open **Saved builds**, choose "Spear aggressive" and press **Load and compare** to see whether it helps that warrior too. Builds are kept in `builds.json` next to the app.

---

## 4. Workflows

### A. Find the best challenge for a warrior

1. Open the warrior's arena tab. Choose Manager, Team, Warrior.
2. Leave *Include champion* ticked if you want the champion considered.
3. Set **Sims per matchup**. 50 is a quick look; 100 or more gives steadier rankings.
4. Click **Find best challenges** and wait for the progress bar.
5. Read the top of the table. Prefer opponents with a high **Win %** *and* a reasonable **Accept %**, and watch **My deaths** (fights where your warrior died).
6. Select a promising row and click **View a sample fight vs selected** to see how the fight actually plays out.
7. Click **Export all to CSV** if you want to sort or filter in a spreadsheet.

*Tip:* the ranking is only as good as its sample. If two opponents are close, re-run with more sims, or simulate each one alone in **Single opponent** with 500 or more sims.

### B. Check one specific matchup

1. Arena tab, then **Single opponent**.
2. Pick the opponent. Tick *Any warrior in this arena* to include opponents outside challenge range.
3. Click **Simulate**. The result line gives wins, kills, your deaths, average minutes and accept chance.

### C. Test a gear or strategy change

1. Open the Lab (or click **Send to Loadout Lab** on an arena tab).
2. Choose **Opponents from** and **Opponent**. *Everyone in range* is the most representative; one opponent answers a specific question.
3. On the **Loadout** tab, change armor, weapons or strategy rows. The original value is shown in grey beside each gear box.
4. Click **Compare vs original**.
5. Read the summary on **Compare results**. If it says the difference is *within simulation noise*, raise **Sims per matchup** and compare again before drawing conclusions.
6. Sort the table (for example *Change (best first)*) to see which opponents the change helps and which it hurts.

### D. Find the best default style or gear with an auto-sweep

1. In the Lab, pick the opponents. For a fast pass choose **one** opponent; for a robust answer use *Everyone in range* (slower).
2. Set up the editors the way you want them as the *starting point*: the sweep changes one thing at a time on top of what is in the editors.
3. On **Auto-sweep**, tick the categories to try (Armor, Helm, Primary weapon, Off-hand, Default style, Default activity).
4. Click **Run auto-sweep**. The tool stays on the Auto-sweep tab and shows progress with an estimate of time left.
5. Sort by *Change (best first)*. The *Original build (reference)* line at the top is your baseline.
6. Select a promising result and click **Apply selected option to editor**. It is loaded into the Loadout tab.
7. Repeat for other categories to *stack* improvements, then go to **Compare vs original** with a higher sims count to confirm the combined build.

The sweep ranks single changes. It does not try every combination of changes at once, so always confirm a stack with Compare.

### E. Map every style and activity combination

1. Tick **Style/activity grid** on the Auto-sweep tab.
2. Under *Style/activity grid settings* choose **Strategy row to optimize**: your default "Always" row (pre-selected), any existing row, or *add a NEW row using the trigger chosen*. For a new row, pick **Trigger for a new row**.
3. Choose opponents (a single opponent is a good first pass).
4. Run the sweep, then open the **Style grid** tab. Cells are coloured red (bad), yellow (neutral) and green (good). The best cell is starred and outlined.
5. Click a cell to load that style and activity into the strategy editor, then compare at higher sims.

### F. Confirm a promising result

Sweeps are capped at 50 fights per matchup so they stay fast. A build that wins the sweep by a small margin may be luck. Always take the finalist back to **Compare vs original**, raise **Sims per matchup** (200 or more), and check the noise verdict.

### G. Send a warrior from an arena tab to the Lab

On any arena tab click **Send to Loadout Lab**. The Lab opens on its Loadout tab with the same arena, manager, team and warrior selected.

### H. Plan a whole turn for every team a manager owns

*Full details of every button, with worked examples, are in section 3.5.*

1. Open the **Team Planner** tab. Choose the arena and the manager (all of that manager's teams are included).
2. Open the **Who is in the plan** tab at the bottom and untick any warrior you want left out. Extra settings are behind the **Options** button.
3. Click **Build plan**. Every opponent gets a quick screen, then each warrior's best finalists get the full *Sims per matchup*. The planner then picks one target per warrior so that **no two warriors share a target** and the total expected wins is as high as possible (an exact assignment, not a greedy guess).
4. Select a warrior to see its other choices below, with who has taken each. **Use this target** locks a different pick, **Sit this warrior out** removes it, **Let the plan choose** undoes a lock. The plan re-solves instantly; no new fights are run.
5. *Minimum win %* makes a warrior sit out rather than take a poor fight. *Weigh by accept chance* and *Count my deaths against a target* change how targets are scored (re-solves instantly).
6. **Copy turn sheet** puts a plain-text list on the clipboard, **Save as .txt** writes the same list to a file, **Save as .csv** saves a spreadsheet version, and **Open in single view** (or double-click a row) opens that pairing on its arena tab so you can watch a sample fight.

The arena tabs still work exactly as before for one warrior at a time.

### I. Save and reuse loadouts

In the Loadout Lab, **Save build...** stores the gear and strategy tables now in the editors under a name (in `builds.json`). If you ran **Compare vs original** on exactly that loadout, its result is stored too. The **Saved builds** sub-tab lists builds for the warrior, the team or everyone; **Load into editor** puts one back (on any warrior, which is how you reuse a loadout), **Load and compare** also runs Compare, and **Edit name / note** and **Delete** manage the list. Saving under an existing name asks before replacing it.

---

### J. Use Challenge Finder away from the server

You do not need the server's saves folder on the machine you are using. Two ways to get the newest turn:

**From inside Challenge Finder (one click).** Open **Settings**, fill in **Server web address** (your website, using `https://`) and the **Host password**, then press **Fetch latest from server**. The app downloads the newest teams, champions and the latest turn's uploads and results into a `server_data` folder next to the app, switches the saves folder to it and reloads. The password is used for that download only and is never saved; the address is remembered. If anything goes wrong (wrong password, a turn still being processed, a dropped connection) your existing data is left untouched, and the previous copy is kept as `server_data.prev`.

**From the admin panel (any browser).** Open your server's `/admin` page, enter the host password and press **Download utility data** in the *Utility Data* panel. Unzip the file anywhere and, in Challenge Finder's Settings, point **Saves folder** at the unzipped folder.

Notes: the machine still needs the game folder (the one with `combat.py` and `warrior.py`) for the simulations. The server must be running a version of `league_server.py` that includes the Utility Data panel (restart it once after updating). The data holds every manager's teams, so keep the ZIP and the `server_data` folder private.

---

## 5. Reading the results

### 5.1 Why a win rate is only an estimate

Each simulated fight is a chance event. If your warrior's true chance against an opponent is 50%, 10 fights could easily show anywhere from 20% to 80%. The more fights, the tighter the estimate. The 95% margin for a single win rate near 50% is about:

| Fights | Margin (± points) |
|---|---|
| 10 | 31 |
| 25 | 20 |
| 50 | 14 |
| 100 | 10 |
| 200 | 7 |
| 500 | 4 |
| 1000 | 3 |

Practical reading: a ranked table at 50 sims separates *clearly good* targets from *clearly bad* ones, but it cannot reliably order two opponents whose win rates are within about 15 points. For a final choice, simulate the shortlisted opponents individually with more sims.

### 5.2 The noise verdict in Compare results

After a comparison, the summary reads, for example:

> CALDARIUS: original 33.7% (375/1112) -> modified 33.7% (375/1112)   change +0.0 points   [278 opponent(s)]
> Within simulation noise (about +/-3.9 points at 95%). Raise sims per matchup to tell them apart.

- The percentages **pool every fight against every selected opponent**, so comparing against many opponents gives a much tighter margin than a single matchup.
- The margin is `1.96 x sqrt( p1(1-p1)/n1 + p2(1-p2)/n2 )`, where p is a win rate and n the number of fights.
- If the change is smaller than the margin, the tool says it is *within simulation noise*. Otherwise it says *Likely a real improvement* or *Likely worse than the original*, with the margin.
- Both builds fight with identical seeds, so differences come from the build, not from different luck.

### 5.3 Colours

| Where | Tint |
|---|---|
| Ranked targets | Green row: 70% or better. Red row: under 40%. Brass name: the champion. |
| Compare results | Green: improved by 5 or more points. Red: worse by 5 or more points. |
| Auto-sweep results | Green: 3 or more points better than the original. Red: 3 or more worse. The *Original build (reference)* line is brass. |
| Style grid | Red at 30% or lower, yellow at 50%, green at 70% or higher, blended in between. |

### 5.4 Other numbers

- **Kills / My deaths.** In a challenge fight a defeat can be fatal. *Kills* counts fights your warrior won where the opponent died; *My deaths* counts fights your warrior lost and died. A tempting win rate with many deaths is a different risk from one with few.
- **Avg min.** Average fight length in minutes. Useful as a sanity check: a build that wins by ending fights quickly behaves differently from one that outlasts the opponent.
- **Accept %.** Not a win chance. It is the chance the opponent *agrees to fight*. A matchup with 90% win and 5% accept may rarely happen.
- **Notes.** `CHAMPION`; `avoids you (warrior)` or `(manager)` when the opponent has your warrior or manager on an avoid list (their avoid roll can still block the challenge); `sim error: ...` if the engine failed for that opponent.

---

## 6. The strategy editor in detail

Strategies are what a warrior *does* during a fight. Each strategy table is a list of rows read top to bottom; the first row whose trigger is true applies for that minute.

### 6.1 Rows

Each row has:

| Field | Values |
|---|---|
| **Trigger** | When the row applies (see 6.2). |
| **Style** | One of 15 fighting styles (6.3). |
| **Act** (activity) | 0 to 9. The warrior's activity level; the engine decides its exact effect. |
| **Aim** | Where the warrior aims: None, Head, Chest, Abdomen, Primary Arm, Secondary Arm, Primary Leg, Secondary Leg. |
| **Defense** | Which body part the warrior protects: the same eight choices. |

### 6.2 Triggers

`Always`, `Always (Default Loop)`, `Minute 1` to `Minute 10`, and conditions such as:

- Your tiredness: *You are very / somewhat / slightly tired*; the same for your foe.
- Damage taken: *You / Your foe have taken heavy / medium / slight damage*.
- Position: *You are / Your foe is on the ground*.
- Weapons: *weaponless*, *no throwable weapons*, *at least one / exactly one throwable weapon*, *exactly one weapon*, *exactly 2 weapons*, *more than 2 weapons*.
- Opponent armor: *Your foe is wearing light / medium / heavy armor*.

### 6.3 Styles

- Aggressive: Total Kill, Bash, Martial Combat, Lunge, Strike, Slash.
- Mid-tier: Wall of Steel, Engage & Withdraw, Decoy, Opportunity Throw.
- Counter: Counterstrike.
- Passive: Sure Strike, Calculated Attack, Parry, Defend.

Aggressive styles hit harder and tire the warrior faster; passive styles tire slowly. The engine's own tables decide the exact numbers.

### 6.4 Editing

1. Choose the **Set** (Standard or Challenge). A grey note says whether that set is in effect for challenges.
2. Click a row. Its values load into the boxes under the table.
3. Change the boxes, then use the buttons:

| Button | Effect |
|---|---|
| **Update row** | Overwrites the selected row with the boxes. |
| **Add row** | Inserts a new row *below the selected row*; with nothing selected it goes just above the last row, so the default row stays last. |
| **Delete row** | Removes the selected row. |
| **Move up / Move down** | Reorders. Order matters: earlier rows win. |

### 6.5 Rules the editor enforces

- You must choose a trigger and a style before Update or Add.
- A strategy set that is not empty **must contain an "Always" row**. Compare and sweeps refuse to run otherwise, with a message.
- The **Standard** set may not be empty.

### 6.6 Challenge set versus Standard set

In a challenge fight the game uses the Challenge set only if it is enabled and not empty; otherwise it uses the Standard set. The tick box **Use challenge strategies in challenge fights** controls this. If you edit the Challenge set while the box is off, **your edits do not affect any simulated fight**, and the grey note says "NOT used: challenge strategies are switched off". The Auto-sweep and the style grid work on the effective set automatically.

### 6.7 The six-row limit

A strategy table holds at most **6 rows**: up to 5 numbered rows plus one default "Always" row, which always stays last. The editor enforces this: Add row, Move, Delete and the style grid's "add a NEW row" option all refuse changes that would break it, and Compare/Sweep refuse a set with more than 6 rows.

### 6.8 Exporting a client strategy template

Click **Export as client template...** (Loadout tab, below the strategy table). It saves the gear in the editors plus the strategy set currently shown (Standard or Challenge) as a `.json` file in the same format as the client's *Templates > Save as Template*: `name`, `armor`, `helm`, `primary_weapon`, `secondary_weapon`, `backup_weapon`, and `strategies` (numbered rows first, the default row last as `Always (Default Loop)`). The template name is the file name.

Save it into the client's `strategy_templates` folder (for example `C:\Bloodspire Managers\<manager>\strategy_templates`). Set that folder once under **Settings > Strategy templates** and the save dialog opens there. Then, in the client, open **Templates** and apply it; untick "Include gear" if you only want the strategy. If you export the Challenge set, apply it in the client with the challenge-strategy switch on.

---

## 7. Gear in detail

### 7.1 The gear boxes

| Box | Choices |
|---|---|
| **Armor** | None, Cloth, Leather, Cuir Boulli, Brigandine, Scale, Chain, Half-Plate, Full Plate. |
| **Helm** | None, Leather Cap, Steel Cap, Helm, Camail, Full Helm. |
| **Primary weapon** | Any weapon except shields. |
| **Off-hand** | Any weapon, including shields (Buckler, Target Shield, Tower Shield) and Open Hand. |
| **Backup weapon** | `(none)` or any non-shield weapon other than Open Hand. |

The weapon list covers all weapons in the game (daggers, swords, axes, picks, hammers, flails, staves, spears, polearms, shields and exotic weapons such as Net, Bola and Trident). The tool reads the list from the game, so new weapons appear automatically.

Beside each box, `was: <name>` shows the original. For weapons, `skill N` shows the warrior's real skill level in that weapon.

### 7.2 Weapon skill

A warrior's skill is specific to each weapon type. A weapon the warrior has never used has **skill 0**, and the tool simulates it at skill 0, because that is the truth today. A red note appears when you equip such a weapon.

Tick **Assume new weapons have the same skill as the current primary** to ask the "what if I trained it" question. The tool then gives every *changed* weapon at least the skill level of the original primary weapon. It never lowers a skill the warrior already has.

### 7.3 Armor strength limits

Each warrior's strength limits how much armor weight is comfortable.

- If the armor or helm is within capacity (or a dwarf's one-tier-above bonus for body armor), nothing is shown.
- If it is beyond capacity but still wearable, a **Warning** appears: the warrior is under-strength for that piece and suffers a penalty.
- If it is too heavy to use at all, the note says **BLOCKED**. Compare and sweeps refuse to run until you change it. Sweeps skip blocked options on their own.

Armor and helms can also reduce dexterity in the engine. The tool does not display those figures, but the engine applies them in the simulation.

### 7.4 Resetting

**Reset to original** reloads the warrior as saved: gear, both strategy sets and the challenge-strategy switch. It discards all edits.

---

## 8. Auto-sweep in detail

An auto-sweep takes the loadout currently in the editors, changes **one thing at a time**, and measures each variation against your chosen opponents. It also measures the unchanged build as a **reference**.

### 8.1 What each category tries

| Category | Builds generated |
|---|---|
| **Armor** | Every armor option that differs from the current one and that the warrior can wear. |
| **Helm** | The same, for helms. |
| **Primary weapon** | Every non-shield weapon other than the current one. |
| **Off-hand** | Every weapon, including shields and Open Hand, other than the current one. |
| **Default style** | The *default row* with each of the other styles. |
| **Default activity** | The default row with each other activity level, 0 to 9. |
| **Style/activity grid** | 15 styles x 10 activity levels = 150 builds on the row you choose (section 9). |

The backup weapon is not swept.

The *default row* is the last row whose trigger starts with "Always". Style and activity changes are applied to the **effective** strategy set (see 6.6).

With **Assume new weapons have the same skill...** ticked, swept weapons get the primary's skill level, and the option names show the skill that was used (for example `Long Sword (skill 3)`).

### 8.2 Opponents and sims

- **Sweep against** (in the grid-settings card) and **Opponent** in the picker are the same choice: *Everyone in range* (optionally limited by **Opponents from**) or one warrior.
- Each matchup is capped at **50 fights** in a sweep, whatever Sims per matchup says. The note under the Run button shows the number used for this run.
- A build's score is its **total wins over total fights across all chosen opponents**.
- The cost is `(builds + 1) x opponents x sims` fights. If that exceeds **150,000** fights the tool asks you to confirm.

### 8.3 Running and reading a sweep

1. Click **Run auto-sweep**. The progress bar and status line show builds finished, elapsed time and an estimate of time left.
2. The results table fills as builds finish. The first line is the *Original build (reference)*.
3. Columns: **Category**, **Option**, **Wins** (out of fights), **Win %**, **Change vs original** (in percentage points).
4. **Show** filters by category. **Sort by** orders by *Change (best first)*, *Win % (best first)* or *Category, then win %*.
5. The bold line next to the filters names the best option found and its noise margin, in the form `Best: <category> - <option>: 61.2% (+8.0 pts, noise about +/-7.1)`.
6. **Apply selected option to editor** loads the selected result into the Loadout tab. If it changes gear it sets the gear box; if it changes a strategy row it edits that row. An info line then reminds you to click Compare.

### 8.4 Stacking improvements

Because a sweep changes one thing at a time, the best style and the best weapon found separately may not be best together. To stack:

1. Apply the best result from one category.
2. Run the sweep again for another category (it now starts from the new build).
3. Finish with **Compare vs original** at a high sims count.

### 8.5 Cancel, Stop, Resume

| Action | What happens |
|---|---|
| **Cancel** | Asks the running workers to stop. Builds already running finish first. Finished results stay in the table. |
| **Stop & refresh data** | Immediately kills the worker processes, re-reads the saves, and keeps your editor changes, opponent choice and all finished sweep results. Use it if a run hangs. |
| **Resume sweep** | Runs only the builds that did not finish, with the same seeds, so the result is identical to an uninterrupted sweep. |

Resume only works if the warrior, the loadout, the ticked categories, the opponents, the sims, the seed setting and the saves data are **exactly** the same as the sweep being resumed. If anything differs, the tool tells you and asks you to run a fresh sweep.

While a run is active, the status line shows `no new result for ...` after 30 seconds with no progress.

### 8.6 Tips

- Use **one opponent** for exploration; it is many times faster.
- Pick the opponent you actually expect to face, or use *Everyone in range* for a general-purpose build.
- Do not trust a small lead from a 50-fight sweep. Confirm with Compare.

---

## 9. The style grid in detail

The grid answers: "for this strategy row, which of the 150 combinations of style and activity does best?"

### 9.1 Setting it up

1. On **Auto-sweep**, tick **Style/activity grid**.
2. Pick **Strategy row to optimize**:
   - a listed row, shown as `Row N: <trigger> - <style> @ <activity>` (the default row is marked `[default]` and is pre-selected); or
   - **(add a NEW row using the trigger chosen at right)**. The new row is inserted just above the default row, with aim and defense set to None, using the trigger in **Trigger for a new row**.
3. Choose the opponents and run.

### 9.2 Reading it

- Rows are styles, columns are activity levels 0 to 9.
- Each cell shows a win percentage (a star marks the best). Colours are absolute: **red** at 30% or less, **yellow** at 50%, **green** at 70% or more. That makes a cell's colour mean the same thing in every grid. When all cells land in a narrow band (all greens, say), use the numbers and the star to tell them apart.
- **Click a cell** to load it into the strategy editor (same as *Apply selected option to editor*). If the target was a new row, the row is created (or updated if it already exists).
- **Open grid in its own window** shows the same grid larger, with scrolling.
- The title line above the grid names the target row, the original build's win rate and the best cell.

### 9.3 Caveats

- The grid changes **only** the chosen row's style and activity. Aim, defense and every other row stay as they are.
- It uses the same 50-fight cap per matchup as any sweep.

---

## 10. Rules for who can be challenged

The Optimizer follows the game server's rules for who may be challenged, so the pool matches what the game would offer.

A warrior is in the pool when **all** of these are true:

1. They are a **living warrior** of the selected arena. (Regular Arena: not dead, not retired, and currently in the regular arena. Elite and Soul Spire: current warriors and living archived warriors.)
2. They belong to a **different manager**. Every team sharing your selected team's manager name is excluded, compared without regard to capitals.
3. For the Regular Arena, their team has been **active recently**: teams that have not run for more than **3 turns** are skipped.
4. Their tier is **your tier or one tier above**.

**The champion** is a special case. They are included only when:
- *Include champion* is ticked;
- the arena has a champion on file (the Soul Spire never does); and
- your warrior's tier is one of the **two highest tiers** present among the other eligible warriors in the pool.

The champion's accept chance starts at 100 instead of 75.

**AI teams** (Regular Arena only) are read from the league's AI team file, limited to the configured number of active AI managers (1 to 20; default 16).

In **Single opponent**, ticking *Any warrior in this arena* relaxes rule 4 and the champion rule, and does not apply rule 3: you can simulate against anyone from another manager.

---

## 11. Speed, workers and run times

- Simulations run in parallel in separate processes. **CPU workers** sets how many. The default is your CPU count minus one. More workers than CPU cores will not help.
- Speed depends on your machine and on the fights themselves. The original README quotes about 1,200 fights per second on its author's computer. In a 4-worker test on a development machine, a Compare of 2,224 fights finished in about 5 seconds (roughly 450 fights per second). Treat these as the right order of magnitude, not a promise.
- **Estimating run time.**
  - Arena scan: `opponents x sims` fights.
  - Compare: `2 x opponents x sims` fights (original and modified).
  - Sweep: `(builds + 1) x opponents x min(sims, 50)` fights.

  Divide by your fights-per-second to estimate seconds. The status line also shows a live "about N left" estimate for sweeps.
- The window stays responsive during runs; the only cost is CPU use. Close other heavy programs for the fastest results.

---

## 12. What the tool does not do

- **It never changes the game.** It reads saves only. Applying a result means making the change yourself in the game.
- **It simulates your warrior as the challenger only,** in the challenge fight type, in the selected arena. It does not simulate being challenged.
- **It does not roll the accept chance.** Accept % is displayed alongside win %; it is not folded into the ranking.
- **It does not model anything outside the fight.** Training, recovery, future recognition changes, and what other managers will do are all outside its scope.
- **Opponents are as saved.** Each opponent fights with the gear and strategies in the saves today. Whether the engine applies stored injuries or fatigue to a warrior is decided by the engine, not by this tool.
- **Results are estimates.** See section 5.
- **It is private tooling.** It loads game source code.

---

## 13. Reference tables

### 13.1 Ranked targets columns

| Column | Meaning |
|---|---|
| `#` | Rank in the current table. |
| Opponent | Warrior name. |
| Race | Warrior race. |
| W-L-K | The opponent's record: wins-losses-kills. |
| Team, Manager | Where they come from. |
| Tier | Their tier (the champion shows as Champion). |
| Rec | Their recognition. |
| Fights | Their total fights. |
| Wins | Your warrior's wins out of the simulated fights, e.g. `42/50`. |
| Win % | Wins as a percentage. |
| Kills | Simulated fights your warrior won that ended in the opponent's death. |
| My deaths | Simulated fights your warrior lost and died. |
| Avg min | Average fight length in minutes. |
| Accept % | Chance the opponent accepts the challenge. |
| Notes | CHAMPION, avoids, or sim errors. |

### 13.2 CSV export

Columns, in order: `Rank, Opponent, Team, Manager, Race, Tier, Rec, Fights, Record, Wins, Sims, Win%, Kills, MyDeaths, AvgMin, Accept%, Notes`. The CSV lists **all** ranked opponents, not only the top N shown. The suggested file name is `challenges_<warrior>_<arena>.csv`. (The CSV column order differs slightly from the on-screen table.)

### 13.3 Compare results columns

Opponent, Race, W-L-K, Team, Manager, Tier, Original (wins/fights and %), Modified (wins/fights and %), Change (percentage points). Sort options: Change (best first), Manager, Tier, Original win %, Modified win %, Opponent name, plus *Reverse order*.

### 13.4 Settings file

`settings.json` (written when you reload and when you close the app):

| Key | Meaning | Range |
|---|---|---|
| `saves_dir` | Server saves folder. | folder path |
| `engine_dir` | Game code folder. | folder path |
| `sims` | Sims per matchup. | 1 to 2000 |
| `top` | Rows shown on arena tabs. | 1 to 500 |
| `workers` | Parallel simulation processes. | 1 to 64 |

*New random seeds each run* is not saved; it starts off each time.

### 13.5 Files in the folder

| File | Purpose |
|---|---|
| `RunChallengeFinder.bat` | Launcher. |
| `challenge_finder.py` | Main window, arena tabs, sample-fight window, settings. |
| `cf_lab.py` | Loadout Lab (including the Saved builds sub-tab). |
| `cf_plan.py` | Team Planner tab and its assignment solver. |
| `cf_builds.py` | Saved builds storage (`builds.json`). |
| `cf_fetch.py` | Downloads the server's utility bundle into `server_data`. |
| `server_data/` | Data fetched from the server (created by Fetch). |
| `builds.json` | Your saved builds (created on first save). |
| `cf_core.py` | Core logic (saves, target rules, simulation). |
| `cf_pick.py` | Manager > Team > Warrior grouping and type-to-jump. |
| `cf_theme.py` | Colours, fonts, styles, title strip, window icon. |
| `make_logo.py` | Draws the emblem and writes `assets/`. |
| `assets/` | Logo PNGs and `ChallengeFinder.ico`. |
| `settings.json` | Your remembered settings. |
| `README.md`, `GUIDE.md`, `ARCHITECTURE.md` | Documentation. |

---

## 14. Troubleshooting and FAQ

### Start-up and settings

| Symptom | Cause and fix |
|---|---|
| The Settings tab opens with a red message. | A folder is missing or wrong. Fix the path and click **Reload saves**. |
| "Folder does not exist." | The saves path is mistyped or the drive isn't available. |
| "No teams/, elite/ or veteran/ folder in there." | You chose the wrong level. Choose the folder that *contains* those folders. |
| "Game folder must contain combat.py and warrior.py." | Choose the game's code folder. |
| "Restart the app to switch to a different engine folder." | The engine loads once per session. Close and reopen. |
| "Could not load the engine: ..." | The game code raised an error on import. Check that the game folder is complete and that Python can run it. |
| An arena tab says no teams with living warriors. | That arena has none in the saves you chose. |

### Running

| Symptom | Cause and fix |
|---|---|
| "Nobody in range to challenge." | No valid targets: everyone is the same manager, out of tier range, or on idle teams. Set *Opponents from* to *(All managers)*. For a "what if", use **Single opponent** with *Any warrior in this arena*. |
| A row says "sim error: ...". | The engine raised an error for that opponent. The rest of the scan completes. The first 120 characters of the error are shown. |
| Compare says the loadout is invalid. | Armor too heavy (BLOCKED note), a strategy set missing its "Always" row, or the Standard set is empty. |
| The window freezes or a run seems stuck. | Use **Stop & refresh data**. Finished sweep results are kept; use **Resume sweep**. |
| Compare shows no difference at all. | Check that you changed something that matters. Strategy edits to the *Challenge* set do nothing while "Use challenge strategies in challenge fights" is off. Also read the verdict: a small change can be within noise. |
| Results change between runs. | *New random seeds each run* is on. Turn it off in Settings for repeatable results. |
| Run is slower than expected. | Lower sims, choose fewer opponents, or raise CPU workers up to your core count. |

### Appearance

| Symptom | Cause and fix |
|---|---|
| Text looks different from the screenshots. | The app prefers Bahnschrift, Georgia and Consolas. If Bahnschrift is missing it uses Segoe UI. |
| The logo is missing from the title strip. | The `assets` folder is missing. Run `python make_logo.py` to recreate it. |

### FAQ

**Does a high win % mean I should always issue that challenge?** No. Check Accept %, your deaths, and the noise (section 5). Remember the opponent has to accept.

**Why does the same warrior rank differently at 50 and 200 sims?** Small samples are noisy. The 200-sim ranking is more trustworthy.

**Why can't I put a shield in my primary hand?** The game's rule is mirrored here: shields are choices for the off-hand only.

**Can I try two changes together?** Yes: change both in the editors and **Compare**. Auto-sweeps vary one thing at a time; stack results as in 8.4.

**Does Compare change my saved warrior?** Never. Edits live only in the Lab. **Reset to original** discards them.

**Why did my sweep use 50 sims when I set 200?** Sweeps are capped at 50 fights per matchup to stay fast. Confirm winners with Compare.

**What is the difference between Cancel and Stop & refresh data?** Cancel is polite: running builds finish first. Stop & refresh kills the workers immediately and re-reads the saves.

**Can I run it against live production saves?** Yes. It only reads. Point *Saves folder* at the production saves, and keep the engine folder matching the production game version.

**The numbers disagree with the game's own results.** The tool simulates with the engine you point it at. If the engine folder is a different version from the live game, results will differ. Make sure the engine folder matches the live game's code.
