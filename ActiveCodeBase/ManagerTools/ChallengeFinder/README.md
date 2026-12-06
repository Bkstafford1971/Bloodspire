# Bloodspire Warrior Optimizer

Optimizes a warrior two ways: it finds the best challenge targets by simulating the warrior against everyone it may challenge, and it finds the best gear and strategy with the Loadout Lab's compare and auto-sweep.

(The folder and file names still say "ChallengeFinder" / `challenge_finder.py`; only the app's name changed.)

**Run:** double-click `RunChallengeFinder.bat` (or `python challenge_finder.py`). Python 3 with tkinter, nothing else.

**Documentation:** `GUIDE.md` is the full user manual (concepts, step-by-step workflows, how to read results, every control, troubleshooting). `ARCHITECTURE.md` is the developer reference (code structure, data formats, algorithms, concurrency, function index). This README is the short version.

**Picking a warrior:** choose a Manager, then one of that manager's Teams, then a Warrior from that team (same on every arena tab and in the Loadout Lab). Click any dropdown (or just focus it) and type to jump: "i" goes to the first entry starting with I, and "il" typed quickly narrows it further. "Opponents from" filters who the challenger can fight.

**Layout:** the window has one tab per arena, the Loadout Lab, and a **Settings** tab. The folders, CPU workers and the random-seed option live in Settings (the app opens it automatically if a folder is wrong). Sims per matchup and Show top sit next to the warrior pickers. Each arena tab has sub-tabs for *Ranked targets* and *Single opponent*; the Loadout Lab has *Loadout*, *Compare results*, *Auto-sweep* and *Style grid* tabs, and jumps to the results tab when you run Compare or a sweep. The style grid colours cells red (30% or less, a bad matchup), yellow (50%, neutral) and green (70% or more, a good matchup). Colours and fonts are all in `cf_theme.py`.

1. **Saves folder** - the server's `saves` folder (the one holding `teams/`, `elite/`, `veteran/`, `league/`). Remembered in `settings.json`; nothing is hard-coded, so point it at the prod saves on another machine.
2. **Game folder (engine)** - the folder with `combat.py` / `warrior.py`. Auto-detected as the parent of this folder; change it if the app lives elsewhere. The real combat engine is used, so balance changes apply automatically.
3. One tab per arena (Regular, Elite Spire, Soul Spire). Each tab only uses that arena's warriors.
4. Pick a team and warrior, click **Find best challenges**. Every eligible target is simulated (default 50 fights, challenge fight type, your warrior as challenger) across CPU cores. Ranked by win rate; ties broken by kills, then fewer of your deaths, then accept %.

**Who is a valid target** (mirrors the server's `/api/challenge/targets` and the client's "Available to Challenge"):
living warriors of that arena, from other managers (every team sharing the selected team's manager name is excluded), same tier or one tier above; Regular Arena teams idle more than 3 turns are skipped. The champion is included when the challenger's tier is one of the two highest tiers present (tick/untick **Include champion**; Soul Spire has no champion challenge).

**Columns:** Accept % = chance the challenge is accepted (75 + your PRE - their PRE, 5-95; champion base 100). "avoids you" means the target has your warrior or manager on an avoid list (their avoid roll can still block the challenge).

**Other controls:** Sims per matchup, Show top N, CPU workers, "New random seeds each run" (off = repeatable results), **Single opponent** (any pool warrior, or any warrior in the arena), **View a sample fight**, **Export all to CSV**.

Opponents are read straight from the server saves (full stats, skills, strategies), so nothing is estimated. Keep this tool private: it loads game source.

## Help inside the app

Hover over any button, check box or input field, on every tab, for a short explanation of what it does. The Team Planner has a **How to use this tab** page (shown until you build your first plan) with a worked example. Full detail, with examples, is in `GUIDE.md` section 3.5.

## Using it away from the server

Settings > **Server**: enter your website's `https://` address and the host password, then **Fetch latest from server**. This downloads the current turn's data (via the admin panel's new *Utility Data* endpoint) into `server_data` and loads it. The admin page also has a **Download utility data** button for a plain ZIP. The password is never stored. The machine still needs the game folder (engine).

## Team Planner tab

Pick an arena and a manager; the planner covers every team that manager owns and gives each warrior one target, never the same target twice (exact assignment, solved with the Hungarian method). Untick warriors to leave them out, lock or sit out individual warriors and the plan re-solves instantly. Copy a turn sheet or export CSV; double-click a row to open it in the arena tab's single-opponent view. Single-warrior scanning on the arena tabs is unchanged.

## Loadout Lab tab

Pick arena / team / warrior (or click **Send to Loadout Lab** on an arena tab). The warrior's current armor, helm, primary / off-hand / backup weapons and strategy rows load into editors. Change any of them, choose who to test against (everyone in range, one manager, or one opponent), and click **Compare vs original**. **Save build...** keeps the loadout (with its Compare result) under a name in `builds.json`; the **Saved builds** sub-tab loads it back onto any warrior. Original and modified builds fight the same opponents with the same seeds; the table shows both win rates per opponent and the change, with a note on whether the difference is bigger than simulation noise.

- New weapons use the warrior's real skill in them (usually 0 - shown next to each weapon). Tick "Assume new weapons have the same skill as the current primary" to ask "what if I trained it".
- Strategies: edit the Standard set or the Challenge set. Challenge fights use the Challenge set only when "Use challenge strategies" is on.
- Armor too heavy for the warrior's STR is blocked; under-strength gear shows a warning.
- Nothing is saved to the game files; it only changes the simulated copy. **Reset to original** reloads the warrior.

Note: the engine's `narrative.reset_narrative_history()` is never called by the game, so repeated fights with the same seed drift. The Finder resets it before every simulated fight, so results are repeatable.

### Sorting and auto-sweep (Loadout Lab)

- **Sort by** (Compare results): Change, Manager, Tier, Original win %, Modified win %, Opponent name, plus a Reverse checkbox. Re-sorts instantly, no re-simulation. Columns: Opponent, Team, Manager, Tier, Original, Modified, Change.
- **Auto-sweep** tab: tick categories (Armor, Helm, Primary weapon, Off-hand, Default style, Default activity), then **Run auto-sweep**. Every option is tried one at a time on top of whatever is in the editors now, against the chosen opponents, using the same seeds as the original. Results show wins, win % and the change vs the original; filter by category, sort by change / win % / category. **Apply selected option to editor** puts a result into the editors so you can stack options and then run Compare. Sweeps over 150,000 fights ask for confirmation (about 1,200 fights per second, so ~2 minutes); Cancel works any time.

### Style/activity grid (Auto-sweep)

Tick **Style/activity grid** to try every combination of the 15 styles and activity levels 0-9 (150 builds) on ONE strategy row, with gear and everything else left as it is in the editors. Choose the row in the dropdown on the sweep tab: your default "Always" row (pre-selected), any existing trigger row, or "add a NEW row" with a trigger you pick (it is inserted just above the default row). The **Style grid** tab shows the result as a heat map (rows = style, columns = activity, best cell starred); click a cell, or use *Apply selected option to editor* on the sweep table, to load that combination into the strategy editor. Like all sweeps it uses at most 50 fights per matchup, so pick one opponent for a quick pass, then confirm with Compare at a higher sims count.

### Stuck sweep? (Loadout Lab)
- **Stop & refresh data** (button bar): kills the running simulation immediately, re-reads the saves folder, and keeps your loadout edits, opponent selection and any sweep results already finished.
- **Resume sweep** (Auto-sweep tab): runs only the builds that did not finish, with the same seeds, so the result matches an uninterrupted sweep. If the warrior, loadout, categories, opponents or saves changed, it asks you to run a fresh sweep instead.
- While running, the progress line shows "no new result for…" after 30 s of silence.
