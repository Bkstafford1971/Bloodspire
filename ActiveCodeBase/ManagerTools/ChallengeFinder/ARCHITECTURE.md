# Bloodspire Warrior Optimizer: Architecture and Developer Reference

This document explains how the tool is built: the modules, the data that flows between them, the threading and process model, the algorithms, and the places where the code relies on assumptions you should know about before changing it. For how to *use* the tool, read `GUIDE.md`.

> The folder is named `ChallengeFinder` and the main script `challenge_finder.py` for historical reasons. The product name is **Bloodspire Warrior Optimizer**.

---

## Contents

1. [System overview](#1-system-overview)
2. [Module map](#2-module-map)
3. [Start-up and the load sequence](#3-start-up-and-the-load-sequence)
4. [Data model](#4-data-model)
5. [Core algorithms](#5-core-algorithms)
6. [Concurrency model](#6-concurrency-model)
7. [UI structure](#7-ui-structure)
8. [Loadout Lab state machine](#8-loadout-lab-state-machine)
9. [Theme, pickers and the logo](#9-theme-pickers-and-the-logo)
10. [The engine contract](#10-the-engine-contract)
11. [Error handling](#11-error-handling)
12. [Known quirks and assumptions](#12-known-quirks-and-assumptions)
13. [Extending the tool](#13-extending-the-tool)
14. [Testing and verification](#14-testing-and-verification)
15. [Function index](#15-function-index)

---

## 1. System overview

The tool is a tkinter desktop application with a small, UI-free core.

```
                         +--------------------------------------------+
                         |                tkinter UI                  |
                         |  challenge_finder.py   cf_lab.py           |
                         |  App, ArenaTab,        LabTab              |
                         |  FightWindow           (4 working tabs)    |
                         |  cf_theme.py  cf_pick.py  assets/          |
                         +--------------------+-----------------------+
                                              | plain dicts / lists
                         +--------------------v-----------------------+
                         |                 cf_core.py                 |
                         |  read saves, build_pool, describe,         |
                         |  simulate, simulate_many, sample_fight     |
                         +---------+------------------------+---------+
                                   | read-only JSON         | import
                         +---------v----------+   +---------v--------------------+
                         | server saves folder|   | game engine (separate folder)|
                         |  teams/ elite/ ... |   | warrior combat armor weapons |
                         +--------------------+   | strategy narrative           |
                                                  +------------------------------+
```

Design principles:

1. **The engine is the source of truth.** The tool imports the game's modules instead of re-implementing rules, so balance changes need no change here.
2. **Saves are read-only.** The only files the tool writes are its own `settings.json`, strategy templates you explicitly export (section 5.12), and `assets/` when you run `make_logo.py`.
3. **Never mutate source data.** Every warrior is deep-copied before a fight or an edit.
4. **The UI thread never simulates.** Fights run in worker processes; the UI polls queues.
5. **Plain data between layers.** Warriors and teams are the same dicts the saves contain. Nothing converts them into custom classes until the engine's `Warrior.from_dict` inside a worker.

---

## 2. Module map

| File | Lines (approx.) | Role | Depends on |
|---|---|---|---|
| `challenge_finder.py` | 850 | Entry point. `App` window (sized to fit the screen), three `ArenaTab`s, `FightWindow`, the scrolling Settings page (folders, Server fetch, simulation), settings persistence. | `cf_core`, `cf_fetch`, `cf_help`, `cf_lab`, `cf_plan`, `cf_pick`, `cf_theme`, tkinter |
| `cf_lab.py` | 1,700 | `LabTab`: loadout editors, compare, auto-sweep, style grid, run control. | `cf_core`, `cf_pick`, `cf_theme`, engine modules |
| `cf_plan.py` | 1,240 | `PlanTab`: whole-manager turn planner. Pure functions `solve`, `hungarian_min`, `cand_value`, `double_booked`, `fights_of`, `is_untested`, `allowed_gap` (no UI); two-stage simulation (quick screen, then finalists) on a `ProcessPoolExecutor`; locks, sit-outs, left-out managers, the 0-0-0 rule and the experience gap re-solve without new sims. See section 5.13. | `cf_core`, `cf_help`, `cf_pick`, `cf_theme` |
| `cf_help.py` | 460 | Hover tooltips (`Tip`, `tip`, `auto_tips`), the tooltip text tables (`TIPS`, `TEXT_TIPS`, `FIELD_TIPS`), the in-app 'How to use this tab' page (`PLANNER_HELP`, `help_pane`) and `ScrollFrame` (a scrolling container used by Settings). Plain text, easy to edit. | `cf_theme` |
| `cf_fetch.py` | 210 | Fetch client: POSTs the host password to `/api/admin/utility_bundle`, validates and safely unpacks the ZIP (allowed folders only, no path escapes) into a staging folder, then swaps it into `server_data` (keeps `.prev`). Server side: `_build_utility_bundle` and the endpoint in `league_server.py`; config.json is sanitized. | `cf_core`, standard library |
| `cf_builds.py` | 130 | Saved builds: load/save `builds.json` atomically, corrupt file is copied to `.corrupt`; `fingerprint` ties a Compare result to the exact loadout. UI-free. | standard library |
| `cf_core.py` | 340 | UI-free logic: saves loading, challenge pool, simulation. | standard library, engine (`warrior`, `combat`, `narrative`) |
| `cf_pick.py` | 70 | `manager_index` grouping and `type_ahead` for read-only comboboxes. | standard library |
| `cf_theme.py` | 235 | Palette, named fonts, ttk styles, row tints, heat-map colours, `Masthead`, window icon. | tkinter |
| `make_logo.py` | 210 | Standalone generator for the emblem PNGs and `.ico`. | standard library |
| `assets/` | n/a | Generated logo files. | n/a |
| `settings.json` | n/a | Persisted settings. | n/a |
| `RunChallengeFinder.bat` | 4 | `cd` to its folder, run `python challenge_finder.py`, pause on error. | n/a |

Import graph (no cycles):

```
challenge_finder -> cf_core, cf_fetch, cf_help, cf_lab, cf_plan, cf_pick, cf_theme
cf_plan          -> cf_core, cf_help, cf_pick, cf_theme
cf_lab           -> cf_core, cf_builds, cf_help, cf_pick, cf_theme   (engine modules imported lazily inside methods)
cf_fetch         -> cf_core
cf_help          -> cf_theme
cf_core          -> (engine, lazily)
cf_theme, cf_pick, cf_builds -> (nothing local)
```

The Lab reaches the arena tabs through `app.tabs[...]` rather than importing them, which avoids a circular import with `challenge_finder`. `FightWindow` is exposed to the Lab as `app.FightWindow`.

---

## 3. Start-up and the load sequence

```
python challenge_finder.py
  mp.freeze_support()                      # required for multiprocessing on Windows
  App()
    tk.Tk.__init__
    title, geometry
    theme.apply(self)                      # clam theme, fonts, option_add defaults
    theme.set_window_icon(self)            # assets/logo_{256,48,32,16}.png via iconphoto
    read settings.json -> StringVars       # saves_dir, engine_dir, sims, top, workers, templates_dir, server_url
    window size = min(1320 x 860, screen usable area)      # so the bottom edge is never off-screen
    Masthead, error label (hidden), Notebook
      ArenaTab x3  (one per cf_core.ARENAS)
      PlanTab      (Team Planner)
      LabTab
      Settings page (cf_help.ScrollFrame)
    cf_help.auto_tips(self)                # hover help on every control not already covered
    after(200, App.reload)

App.reload()
  engine folder valid?   cf_core.find_engine_dir(engine) == abspath(engine)
  load once              cf_core.load_engine(engine)  ->  self.W, self.C
  saves folder valid?    cf_core.validate_saves_dir(saves)
  save_settings(...)
  for each ArenaTab: tab.reload()          # load_arena + manager grouping + restore selection
  planner.reload()                         # clears the plan, re-reads the arena's managers
  lab.reload()                             # engine-derived lists + _arena_changed(keep=True)
```

Ordering matters: **the Lab reads its teams and data from the arena tabs** (`self._tab().data`, `.teams`), so `LabTab.reload` must run after the arena tabs have reloaded. `App.reload` guarantees this.

Errors in the load path call `App._fail(text)`, which shows the red message label and selects the Settings tab. A successful reload hides the label.

`App.on_close` saves settings, sets each arena tab's `cancel` event, destroys the window and calls `os._exit(0)` so that worker processes cannot keep the app alive.

---

## 4. Data model

The tool uses the saves' own JSON shapes. Only the fields below are read.

### 4.1 Saves layout

```
saves/
|-- teams/team_*.json            Regular Arena teams
|-- elite/teams/team_*.json      Elite Spire teams
|-- veteran/teams/team_*.json    Soul Spire teams
|-- champion.json                 champion (Regular); also elite/champion.json
`-- league/
    |-- config.json               current_turn, ai_manager_count
    `-- ai_teams.json             AI teams (list), each with ai_slot or manager_id "ai_<n>"
```

`champion.json` may be a dict or a one-element list; `champion_name` handles both. The Soul Spire (`"veteran"`) has no champion.

### 4.2 Team (raw, as read)

| Field | Use |
|---|---|
| `team_id` | Identity. AI teams in `ai_teams.json` take precedence over a same-id file in `teams/`. |
| `team_name`, `manager_name` | Display, grouping, same-manager exclusion. |
| `last_turn_ran` | Idle-team rule (Regular Arena). |
| `avoid_managers` | Lower-cased and compared to the challenger's manager. |
| `warriors`, `archived_warriors` | Source of living warriors (see 5.1). |

### 4.3 Team summary (`cf_core._summ`)

```python
{"team_id": int, "team_name": str, "manager_name": str, "is_ai": bool,
 "last_turn_ran": int, "avoid_managers": [str, ...],   # lower-cased
 "warriors": [warrior_dict, ...]}                      # living, in this arena
```

### 4.4 Arena data (`cf_core.load_arena`)

```python
{"teams": [team_summary, ...], "turn": int, "champion": "NAME" or ""}
```

### 4.5 Warrior dict (fields the tool touches)

| Field | Used for |
|---|---|
| `name`, `race`, `strength` | Display, armor limits, same-name handling, dwarf rule. |
| `recognition` | Tier (via `warrior.get_warrior_tier`). |
| `presence` | Accept %. |
| `wins`, `losses`, `kills`, `total_fights` | Display (W-L-K, Fights). |
| `armor`, `helm` | Gear. |
| `primary_weapon`, `secondary_weapon`, `backup_weapon` | Gear (`backup_weapon` may be null). |
| `skills` | Dict of weapon skill key to level. |
| `strategies`, `challenge_strategies` | Lists of strategy-row dicts. |
| `challenge_strategy_enabled` | Whether the Challenge set is used for challenge fights. |
| `avoid_warriors` | Avoid-list check. |
| `is_dead`, `is_retired`, `current_arena` | Living-warrior filter. |

A strategy row: `{"trigger", "style", "activity", "aim_point", "defense_point"}`.

### 4.6 Pool entry (`cf_core.build_pool`)

```python
{"warrior": warrior_dict, "team": team_summary, "tier": "RECRUITS" | ... | "CHAMPION",
 "is_champion": bool, "accept_pct": int, "avoids": ["warrior"?, "manager"?]}
```

`build_pool` returns the pair `(entries, my_tier)`.

### 4.7 Description (`cf_core.describe`)

A flat dict for display: `name, team, manager, race, tier (title case), rec, fights, record ("W-L-K"), weapon, champion, accept_pct, avoids ("warrior,manager")`.

### 4.8 Task and result dicts

```python
# arena scan, Lab compare (one matchup)
task   = {"key": ..., "me": warrior, "opp": warrior, "n": int, "arena": str, "salt": int}
result = {"key": ..., "n": done, "wins": int, "kills": int, "deaths": int,
          "avg_min": float, "error": str}

# Lab sweep (one build against all opponents)
task   = {"key": ("s", vi), "me": warrior, "opps": [warrior, ...], "n": int, "arena": str, "salt": int}
result = {"key": ("s", vi), "per": [result_dict, ...]}      # one per opponent, same order
```

Keys: arena scan uses the entry's index; Lab compare uses `("b"|"m", entry_index)`; sweep uses `("s", variant_index)` where `-1` is the unmodified reference build.

---

## 5. Core algorithms

### 5.1 Loading living warriors (`_team_warriors`)

- **Regular Arena:** `warriors` entries that are not dead, not retired, and whose `current_arena` (default `"normal"`) is `"normal"`.
- **Elite / Soul Spire:** all non-dead, non-retired `warriors`, plus `archived_warriors` entries that are dicts and are not dead (`is_dead` defaulting to dead).

### 5.2 Building the challenge pool (`build_pool`)

```
turn         = data.turn
champ        = lower(data.champion)
my_manager   = lower(my_team.manager_name)
my_tier      = tier(my_warrior)

cand = []
for team in data.teams:
    skip if team.team_id == my_team.team_id or lower(team.manager_name) == my_manager
    skip if arena == "normal" and not ignore_inactive and turn > 0 and team.last_turn_ran > 0
            and turn - team.last_turn_ran > 3
    for w in team.warriors: cand.append((w, team))

tiers_present = { tier(w) for w,_ in cand if tier(w) != CHAMPION }
top2          = the two highest tiers in tiers_present   (by W.TIER_ORDER)

for (w, team) in cand:
    is_champ = champ and lower(w.name) == champ
    if is_champ:
        skip unless include_champion and my_tier in top2
        base, shown = 100, CHAMPION
    else:
        skip unless W.challenge_tier_allowed(my_tier, tier(w))   # own tier or one above
        base, shown = 75, tier(w)
    accept = clamp(base + my_presence - their_presence, 5, 95)
    avoids = ["warrior" if lower(my_name) in lower(w.avoid_warriors)]
           + ["manager" if my_manager in team.avoid_managers]
    emit entry
```

Note that `top2` is computed from the *candidate* set after the manager and idle filters, not from the whole arena.

### 5.3 Tiers

`warrior.get_warrior_tier(obj)` reads `obj.recognition`. The tool builds a throwaway object carrying just `recognition` (`cf_core._tier`) so it never needs a full `Warrior`. Thresholds live in the engine (`TIER_THRESHOLDS`: 87 Elites, 71 Experts, 56 Veterans, 41 Adepts, 26 Initiates, 13 Rookies, else Recruits). `challenge_tier_allowed(c, t)` is true when `index(c) - 1 <= index(t) <= index(c)` in `TIER_ORDER` (highest tier first).

### 5.4 Simulating a matchup (`simulate`)

```
opp = deepcopy(task.opp)
if opp.name == me.name: opp.name += " (opp)"          # avoid a name clash inside the engine
base = crc32(me.name + "|" + opp.name) % 1000003 + salt * 7919
for i in range(n):
    _reset_narrative()                                 # narrative.reset_narrative_history()
    random.seed(base + i)
    A = Warrior.from_dict(deepcopy(me)); B = Warrior.from_dict(deepcopy(opp))
    r = combat.run_fight(A, B, "CHALLENGER", "DEFENDER", "MGR A", "MGR B",
                         fight_type="challenge", challenger_name=A.name, arena=arena)
    won = r.winner is A
    wins += won; minutes += r.minutes_elapsed
    if r.loser_died: kills += won; deaths += (not won)
on any exception: record error (first 120 chars) and stop this matchup (keep what completed)
```

Properties:

- **Deterministic.** The seed depends only on the two names, the fight index and `salt` (0 unless "New random seeds each run" is on).
- **Common random numbers.** In Lab compare and sweeps, the original and modified builds share names with the opponent, so they use identical seeds; build differences are not swamped by luck of the draw.
- **The narrative-history reset.** The engine keeps a "recently used lines" memory that it never clears between fights. That memory consumes randomness, so identical seeds would otherwise diverge. Resetting before every fight restores repeatability.
- **A failing warrior cannot kill a scan.** The exception is captured per matchup.

`simulate_many` runs `simulate` sequentially for each opponent and returns the list.

`sample_fight(engine_dir, me, opp, arena, seed=None)` runs one fight in the *calling* process (loading the engine there) and returns `(won, narrative_text)`.

### 5.5 Ranking (`ArenaTab._ranked`)

```
sort key = (-win_pct, -kills, deaths, -accept_pct, name)
```

`describe()` supplies the display fields; `wins`, `n`, `pct`, `kills`, `deaths`, `avg_min`, `error` and the pool `key` are added.

### 5.6 Compare noise verdict (`LabTab._render`)

```
pb = bw/bn,  pm = mw/mn             # pooled over all opponents
diff   = 100 * (pm - pb)
se     = 100 * sqrt(pb(1-pb)/bn + pm(1-pm)/mn)
margin = 1.96 * se
if |diff| < margin:  "Within simulation noise"
else:                "Likely a real improvement" / "Likely worse than the original"
```

Pooling is across *all fights against all selected opponents*, so the margin shrinks as the opponent count grows.

### 5.7 Sweep variants (`LabTab._variants`)

Given the categories to try and the modified warrior `mod`:

| Category | Rule |
|---|---|
| Armor / Helm | for each option `a` in the tier lists (plus `"None"`): include if `a != mod[field]` and `armor.can_wear_armor(a, strength, is_dwarf)[0]`. |
| Primary weapon | every weapon in `w_primary` (no shields) except the current. |
| Off-hand | every weapon in `w_off` (all weapons) except the current. |
| Default style / Default activity | on the *default row* (`_default_row_idx`: the last row whose trigger starts with `"Always"`) of the effective key (`strategies` or `challenge_strategies`): every other style / every other activity 0 to 9. |
| Grid | for each of 15 styles x 10 activities: set style and activity on the target row, or insert a new row (trigger from the dropdown, aim/defense `"None"`) just above the default row. |

If "assume same skill" is on, a swept weapon's skill is raised to `max(current, primary skill)`. Each variant is `(category, label, warrior_dict, (category, value))`; `value` is what `_apply_variant` later needs to put the change back into the editors (for the grid it is `(style, activity, target)`).

### 5.8 Sweep execution and resume

- `sweep()` validates: warrior present, at least one category, a valid modified build, opponents, and (for the grid) a valid target row.
- Sims per matchup are capped: `n = min(app.sims(), SWEEP_MAX_SIMS)` where `SWEEP_MAX_SIMS = 50`.
- Cost = `(len(variants) + 1) x len(entries) x n`; above 150,000 the user must confirm.
- A **context** `_sw_ctx = {n, salt, opps, sig}` is stored, where `sig = json.dumps([base, [variant warriors], opps, n, salt, arena], sort_keys=True, default=str)`.
- Tasks are `core.simulate_many`, one per build index in `range(-1, len(variants))` (`-1` is the reference build).
- `_poll` stores each result as `sw_res[vi] = {"wins", "n", "err"}` where wins and n are summed over opponents.
- **Resume** recomputes the variants from the *current* editors, rebuilds `sig`, and compares it with the stored one. Equal means the same sweep, so only indexes missing from `sw_res` are launched. Any difference (loadout, categories, opponents, sims, seed, arena, or changed saves data) is refused with a message.

### 5.9 Progress and ETA (`_progress_text`)

```
elapsed = now - t0
fresh   = done - start                      # builds finished in this run
eta     = elapsed / fresh * (total - done)  # only when fresh > 0
idle    = now - time of last change in `done`; if idle > 30 s, append a "stuck?" hint
```

`_tick` refreshes the display every 250 ms; `_poll` drains the queue every 150 ms.

### 5.10 Gear checks (`_gear_changed`)

For armor and helm: `ok, why = armor.can_wear_armor(name, strength, is_dwarf)`. `not ok` is a **BLOCKED** note and sets `_armor_blocked`; `ok` with `"under-strength"` in the reason is a **Warning**. For changed non-default weapons whose skill is 0 and "assume same skill" is off, a skill-0 note is added. `build_modified` refuses when `_armor_blocked`.

### 5.11 Building the modified warrior (`build_modified`)

```
m = deepcopy(base)
armor, helm, primary_weapon, secondary_weapon from the gear boxes
backup_weapon = None if the box says "(none)"
each non-empty strategy set must contain a trigger starting with "Always"; Standard must be non-empty
m.strategies = deepcopy(Standard); m.challenge_strategies = deepcopy(Challenge)
m.challenge_strategy_enabled = chal_on and Challenge non-empty
if same_skill: for each changed weapon (not none/Open Hand): skills[key] = max(current, primary skill)
return (m, "")   or   (None, error message)
```

### 5.12 Row limit and client template export

**Row rules** (`cf_lab.MAX_ROWS = 6`, `MAX_NUMBERED = 5`, `DEFAULT_TRIGGER = "Always (Default Loop)"`), mirroring the client's table of 5 numbered rows plus a locked default row. `_row_limit_error(lst, new_row, replacing=None)` returns a reason string or `""`:

- adding when `len(lst) >= 6` is refused;
- a second default ("Always...") row is refused;
- more than 5 non-default rows is refused;
- an update may not turn the only default row into a non-default one.

`_row_add` places numbered rows at most as low as the default row and a default row last; `_row_delete` refuses to remove the default row while others exist; `_row_move` refuses any move involving the default row. `build_modified` rejects sets over 6 rows. The sweep (`sweep`) refuses a grid "new row" target on a full table, and `_apply_variant` refuses to insert one.

**Template export** (`template_dict(name, set_name)`, `export_template()`). Output matches what the client's `doSaveTemplate` writes:

```json
{"name": "...", "armor": "...", "helm": "...", "primary_weapon": "...", "secondary_weapon": "...",
 "backup_weapon": "None" | "<weapon>",
 "strategies": [ {"trigger","style","activity":int,"aim_point","defense_point"}, ... ]}
```

Numbered rows come first in editor order, then the single default row with its trigger normalised to `Always (Default Loop)`. Missing style/aim/defense fall back to `Strike`/`None`/`None`, activity to 5. The Lab's `(none)` backup becomes `"None"`. The set exported is the one shown in the set dropdown; the gear is whatever is in the editors. `export_template` asks for a path (starting in `templates_dir`), uses the file's base name as the template `name`, writes `<file>.tmp` then `os.replace`, and remembers the folder via `App.templates_var` / `save_now`. The client reads templates from `<manager folder>/strategy_templates/<name>.json` and, on apply, splits rows by `isDefaultTrigger` (`Always` or `Always (Default Loop)`), so the format must stay compatible with that.

### 5.13 Team planner (`cf_plan.py`)

The planner chooses one target for each of a manager's warriors so that no target is used twice and the team's total expected wins is as high as possible. Single-warrior scans stay on the arena tabs; the planner reuses the same pool rules (`build_pool`) and the same simulator (`simulate`).

```
gather()      for every warrior in the plan: build_pool, then drop
                 - opponents who avoid me (option)
                 - managers on the "Leave out managers" list
                 - 0-0-0 opponents, unless my warrior is 0-0-0 (option)
estimate      screen fights = pool x quick-screen sims; finalist fights = k x sims per matchup
stage 1       quick screen: every opponent gets a few fights (skipped when sims <= screen sims or pool <= k)
stage 2       finalists: each warrior's k best (rank_key: win rate, kills, fewer deaths) get the full sims
              -> cands_all {wid: [cand]},  cand = {tid, entry, wins, n, kills, deaths, accept, ...}
_filtered()   instant rules applied to cands_all (no new fights):
                 managers left out, 0-0-0 targets, and the experience gap
_resolve()    solve(cands, min_pct, locks, weighted, penalize) -> plan {wid: cand | None}
```

**Experience gap.** Experience is `fights_of(w) = max(wins + losses, total_fights)`. The allowed difference depends on the challenger's tier: `allowed_gap` returns the *upper* gap (default 8) for Veterans and above and the *lower* gap (default 4) below that. `excess = max(0, |fights difference| - allowed)`. Modes: **Off** ignores it; **Prefer** sets `xpen = 0.03` so each excess fight lowers the score by 3 points; **Require** removes candidates with excess > 0. The champion is exempt. `_filtered` writes `gap`, `excess` and `xpen` onto each candidate so the table, alternatives list and scoring all agree.

**Rotating opponents.** `recent_targets(team, warrior, lookback)` reads the warrior's saved `fight_history` and returns the `(opponent_team_id, name)` of every `fight_type == "challenge"` within the last `lookback` turns (reference turn: the team's `last_turn_ran`). `_filtered` sets `repeat` and `rpen` on each candidate: **Prefer** subtracts `REPEAT_PEN` (0.08) in `cand_value`; **Require** drops repeats unless that would leave the warrior with no target. Settings keys: `planner_rot_mode`, `planner_rot_turns`. Fetch fresh server data first so last turn is included.

**Scoring.** `cand_value = wins/n`, times `accept/100` when *Weigh by accept chance* is on, minus `0.5 x deaths/n` when *Count my deaths* is on, minus `xpen x excess`, plus tiny tie-breakers (`1e-3 x accept/100`, `1e-4 x kills/n`) so equal win rates go to the more likely acceptor, then to more kills.

**Assignment (`solve`).**

1. Locks are applied first: a locked pairing is fixed and its target is removed from everyone else; a `None` lock sits the warrior out.
2. For the free warriors, allowed targets are those not taken and with win % >= *Minimum win %*.
3. Build a cost matrix with one row per warrior and one column per allowed target plus one "sit out" column per warrior. A target costs `-(value + BONUS)` with `BONUS = 1.0`, so any allowed target beats sitting out; disallowed cells cost `BIG`.
4. `hungarian_min` solves the assignment exactly (the Hungarian algorithm, O(n^2 m), no external libraries). Rows assigned to a sit-out column get `None`.

`double_booked` counts targets that would have been claimed by two or more warriors if each simply took its own favourite; the headline note reports it as "double-booked targets avoided".

**State and instant updates.** `cands_all` holds the simulated results; `cands` is the filtered view. Changing the minimum win %, the scoring checkboxes, the left-out managers, the 0-0-0 rule or the experience settings calls `_resolve`, which re-filters and re-solves without simulating. Options that decide *who is simulated* (champion, avoid list, screen sims, finalists, and putting a left-out manager or 0-0-0 opponent back) need **Build plan** again. A lock on a target that has been filtered out is dropped.

**Persistence.** Planner choices are stored in `settings.json` through `App._s`, which `save_now` merges so unknown keys survive: `planner_arena`, `planner_manager`, `planner_min_pct`, `planner_exclude`, `planner_skip_new`, `planner_xp_mode`, `planner_gap_low`, `planner_gap_high`.

**Output.** `_rows_out` feeds the clipboard sheet (`_sheet_text`), the `.txt` and `.csv` files, with default names from `_default_name`, for example `turn_sheet_Ilneval_normal_turn71.txt`.

### 5.14 Using the server away from home (`cf_fetch.py`)

The server exposes a host-only endpoint, `POST /api/admin/utility_bundle` (and a **Download utility data** button on `/admin`). `_build_utility_bundle` in `league_server.py` returns a ZIP laid out like the saves folder: every team file for the three arenas, `league/ai_teams.json`, the champion files, the newest turn's uploads, results and newsletter per arena, a `UTILITY_MANIFEST.json`, and a **sanitized** `league/config.json` that keeps only `current_turn` and `ai_manager_count`. It never includes `managers.json`, password hashes, logs or scouting data. The endpoint checks the host password (a bad password waits one second and is logged) and refuses while a turn is being processed.

`cf_fetch.fetch_bundle(url, password, dest, progress, cancel)`:

1. POSTs the password in the request body; a non-ZIP reply is turned into a readable message (401 means a wrong password; `processing` means a turn is running).
2. Streams the download to a temporary file, checks the length against `Content-Length`, and opens it as a ZIP.
3. Requires a manifest with `kind == "bloodspire_utility_bundle"`, then extracts into a **staging folder**, accepting only `teams/`, `elite/`, `veteran/`, `league/`, `champion.json` and the manifest. `safe_member` rejects absolute paths, drive letters and `..`, and a real-path check guards against escapes (zip-slip).
4. Runs `core.validate_saves_dir` on the staging folder, writes `fetched.json`, then swaps it into `server_data`, keeping the previous copy as `server_data.prev`. Any failure leaves the existing copy untouched.

The Settings tab runs the fetch on a worker thread and polls a queue. The password lives only in a `StringVar` and is never written to disk; `server_url` is the only fetch setting persisted.

---

## 6. Concurrency model

Three kinds of execution contexts:

| Context | Runs | Talks to UI via |
|---|---|---|
| **UI thread** | All tkinter code, rendering, event handlers. | n/a |
| **Run thread** (daemon) | Creates the `ProcessPoolExecutor`, submits tasks, waits with `as_completed`, pushes results to a queue. | `queue.Queue` |
| **Worker processes** | `cf_core.simulate` / `simulate_many`; engine loaded once per process by `_init_worker`. | Return values to the run thread |

```
UI thread                   run thread                          worker processes
---------                   ----------                          ----------------
start_scan / compare ----> thread.start()
after(100, _poll)           ProcessPoolExecutor(workers,        _init_worker(engine_dir)
                              initializer=_init_worker)          (silences stdout, loads engine)
                            submit(task) x N  ------------->     simulate(task)
                            as_completed(f):  <-------------     result dict
                              q.put(("row", result))
_poll every 150 ms  <-----  q.put(("done" | "cancelled" | "error", ...))
  drain queue -> state
  re-render table
```

Details:

- **Per-run queues.** In the Lab each run owns its own `{"stop", "ex", "q", "thread"}` dict (`self.run`). `_poll(run)` returns immediately if `run is not self.run`, so an abandoned run can never leak results into the next one.
- **Cancel.** Setting the tab's `threading.Event` makes the run thread stop collecting, put `("cancelled", None)`, and shut the executor down with `cancel_futures=True`. Futures already executing finish first.
- **Hard stop** (`LabTab._hard_stop`, used by *Stop & refresh data*): marks the run stopped, **kills the worker processes** by iterating the executor's private `_processes` mapping, calls `shutdown(wait=False, cancel_futures=True)`, clears `self.run` and `self.run_thread`, and re-enables the buttons. This is what recovers from a hung worker.
- **Granularity of parallelism.** Arena scan and Lab compare submit one task per *matchup* (`opponents` tasks, or `2 x opponents`). A sweep submits one task per *build* and each task loops over the opponents, so with very few builds the parallelism is limited by the number of builds.
- **Windows start method.** Windows uses `spawn`, which re-imports the entry module in each worker. The entry script therefore guards with `if __name__ == "__main__": mp.freeze_support(); App().mainloop()`. Any script that imports `challenge_finder` and starts the app (for example a test harness) must use the same guard or the workers will raise a bootstrapping error.
- **Worker output.** `_init_worker` redirects `sys.stdout` to `os.devnull` because the engine prints.
- **Single opponent** uses a one-worker pool and a thread, and reads the result from `self.q_single`.

---

## 7. UI structure

### 7.1 Window

```
App (tk.Tk)
|-- Masthead (Canvas)                 emblem, "Bloodspire", "Warrior Optimizer", red rule
|-- msg (ttk.Label, Warn.TLabel)      packed only while an error is showing
`-- nb (ttk.Notebook)
    |-- ArenaTab "Regular Arena"
    |-- ArenaTab "Elite Spire"
    |-- ArenaTab "Soul Spire"
    |-- PlanTab   "Team Planner"
    |-- LabTab    "Loadout Lab"
    `-- Settings page (ScrollFrame)
```

### 7.2 ArenaTab

```
ArenaTab (ttk.Frame)
|-- pick (LabelFrame "Challenger")
|     cmgr_cb  team_cb  war_cb        Manager > Team > Warrior (cf_pick.type_ahead on each)
|     mgr_cb                          "Opponents from" filter (opponent manager)
|     champ_var, sims, top spinboxes
|     info (summary line)
|-- bar: go_btn(Accent) cancel_btn fight_btn Send-to-Lab export_btn  prog status
`-- Notebook (Sub.TNotebook)
      "Ranked targets":  tree (Treeview) + vertical and horizontal scrollbars
      "Single opponent": one_cb, one_btn, any_var, one_res
```

State: `data`, `teams`, `mgr_labels`, `mgr_groups`, `mteams` (the selected manager's teams), `team`, `warrior`, `pool`, `my_tier`, `entries` (the list being simulated), `rows` (result rows keyed by entry index), `ranked` (rendered list), `single_entries`, `run_thread`, `cancel`, `q`.

Selection chain: `_cmgr_changed` -> `_team_changed` -> `_warrior_changed`. `_warrior_changed` recomputes `pool` via `core.build_pool`, rebuilds the *Opponents from* list from the pool's managers, refreshes the info line, clears results and refills the single-opponent list. `_manager_changed` is the *Opponents from* handler (clears results, refreshes the scope text).

`pick(team_id, warrior_name)` selects a specific team and warrior (walks the manager groups).

### 7.3 LabTab

```
LabTab (ttk.Frame)
|-- pick (LabelFrame): arena_cb cmgr_cb team_cb war_cb mgr_cb opp_cb sims-spinbox info
|-- bar: go_btn(Accent) cancel_btn Reset Stop&refresh View-fight  prog status
`-- res_nb (Notebook, Sub.TNotebook)
    |-- ld_page   "Loadout"          gear{key:(StringVar, Combobox)}, orig_lbl, skill_lbl, gear_note,
    |                                 set_cb, chal_on, st_tree, e_vars/e_cbs, row buttons
    |-- cmp_page  "Compare results"   summary, verdict, sort controls, tree
    |-- sw_page   "Auto-sweep"        sw_cats, grid_row_cb, grid_trig_cb, sw_opp_cb,
    |                                 sw_btn, sw_resume_btn, sw_prog, sw_stat, sw_note,
    |                                 filter/sort, Apply button, sw_sum, sw_tree
    `-- (grid)    "Style grid"        grid_title, pop-out button, grid_canvas + grid_box
```

`self.opp_var` is shared by `opp_cb` and `sw_opp_cb`, so the two dropdowns always agree.

### 7.4 Tables and tags

All Treeviews use `theme.tag_rows`, which defines the tags `good`/`up` (moss tint), `bad`/`down` (oxblood tint) and `champ` (brass text). Tag names are reused deliberately so that colour semantics live in one place. The sweep table also defines `ref` for the reference row.

Treeview column definitions must match the tuples passed to `insert`. In the arena table the order of `COLS` and of the values tuple in `ArenaTab._render` must be identical.

### 7.5 Dialogs

Message boxes (`messagebox.showinfo/showerror/askyesno`) are used for: missing selections, invalid loadouts, no opponents, large sweeps, resume refusals, and worker failures.

`FightWindow(tab, entry)` is a `Toplevel` that reads `tab.warrior`, `tab.arena` and `tab.app`. The Lab sets `self.warrior = self.mod` just before opening it, so the Lab *tab object* temporarily masquerades as a tab whose warrior is the modified build.

---

## 8. Loadout Lab state machine

Key attributes:

| Attribute | Meaning |
|---|---|
| `arena`, `data`, `teams`, `mgr_labels`, `mgr_groups`, `mteams` | Picker state, copied from the arena tab. |
| `team`, `base` | Selected team and the **original** warrior dict (never edited). |
| `my_tier`, `pool`, `scope` | Tier, full challenge pool, and the pool after *Opponents from*. |
| `gear` | `{key: (StringVar, Combobox)}` for armor, helm, primary, secondary, backup. |
| `sets` | `{"Standard": [...], "Challenge": [...]}`, the editable strategy tables (deep copies). |
| `chal_on`, `set_var` | Challenge-strategy switch and the set currently shown. |
| `mod` | Last modified build used in a compare (for *View sample fight*). |
| `entries` | Opponent entries of the current run. |
| `base_res`, `mod_res` | Compare results keyed by entry index. |
| `sw_variants`, `sw_res`, `_sw_ctx`, `sw_target_desc` | Sweep builds, results (`-1` is the reference), context for resume, and the grid-target text. |
| `run`, `run_thread`, `cancel`, `mode` | Active run dict, its thread, the cancel event, and `"compare"` or `"sweep"`. |
| `_pg` | Progress bookkeeping while a run is active. |
| `_armor_blocked` | Set by `_gear_changed`. |

Main transitions:

```
reload() --> _arena_changed --> _cmgr_changed --> _team_changed --> _warrior_changed
                                                                      |-- build_pool
                                                                      |-- fill "Opponents from"/"Opponent" (_scope_changed)
                                                                      `-- _load_editor (gear, sets, info, clear results)

Compare:  build_modified -> tasks (b/m per opponent) -> _start -> _poll -> _render
Sweep:    build_modified -> _variants -> (confirm if large) -> _launch_sweep -> _start -> _poll -> _render_sweep
Apply:    _apply_variant(vi): set gear box or edit/insert strategy row, refresh editors
Stop&refresh: snapshot editors -> _hard_stop -> app.reload() -> restore editors if same warrior
```

`_snapshot_editor` / `_restore_editor` capture and reapply the arena, team id, warrior name, gear, both strategy sets, the challenge switch, grid choices, the manager filter and the chosen opponent. Restore is skipped when the warrior no longer matches.

The editors always apply to **a copy**; `base` is replaced only when the selection changes or when the saves are reloaded.

---

## 9. Theme, pickers and the logo

### 9.1 `cf_theme.py`

- **Palette constants:** `PIT`, `SLAB`, `STONE`, `STONE_HI`, `EDGE`, `BONE`, `DUST`, `BRASS`, `BRASS_DK`, `BLOOD`, `BLOOD_HI`, `BLOOD_TXT`, `GOOD_BG`, `BAD_BG`, `SELECT`.
- **`apply(root)`**
  - picks the UI font (Bahnschrift SemiCondensed, then Bahnschrift, then Segoe UI) with `_pick`;
  - configures Tk's named default fonts;
  - creates the named fonts `CFBody`, `CFBold`, `CFSerif`, `CFSerifSmall`, `CFMono`;
  - switches to the `clam` ttk theme and styles frames, labels, buttons (including `Accent.TButton`), inputs, comboboxes (and their dropdown lists via `option_add`), checkbuttons, notebooks (`TNotebook` and `Sub.TNotebook`), treeviews, scrollbars, progress bars, separators and paned windows;
  - sets `option_add` defaults for plain tk widgets (Text, Canvas, Label, Toplevel, Listbox).
- **Style names defined for reuse:** `Accent.TButton`, `Sub.TNotebook`, `Hint.TLabel`, `Warn.TLabel`, `Big.TLabel`, `Tight.Treeview`.
- **`heat(p)`** maps a win percentage to `(background, foreground)`: `t = clamp((p - 30) / 40, 0, 1)`, interpolated red (`#B0352B`) to yellow (`#D9B83F`) to green (`#3F9B4A`), with dark or light text chosen by luminance.
- **`Masthead`** is a `Canvas` that draws the emblem (`assets/logo_64.png`), the title text and the red rule on `<Configure>`.
- **`set_window_icon`** calls `root.iconphoto(True, ...)` with the 256, 48, 32 and 16 px PNGs.

**Two gotchas worth remembering:**

1. Tk deletes a *named font* when its Python `Font` object is garbage-collected. `apply` therefore stores every `Font` (and every `PhotoImage` for the icon) in the module-level `_KEEP` list.
2. `ttk` style options such as `font=` behave unreliably with named-font strings in this setup, so `apply` passes explicit tuples to `Style.configure`, and uses the named fonts only for plain tk widgets and tags.

### 9.2 `cf_pick.py`

- `manager_index(teams)` -> `(labels, groups)`: groups teams by `manager_name` (default `"(no manager)"`), sorts managers case-insensitively, tags AI-only managers with `[AI]`, sorts each manager's teams by name. `labels[i]` and `groups[i]` are parallel.
- `type_ahead(cb)`:
  - Binds `<KeyPress>` on the combobox. A printable character extends a prefix buffer that expires after 1 second; the first value starting with the buffer is selected (`cb.current`) and `<<ComboboxSelected>>` is generated so dependent dropdowns update. If extending finds nothing, it retries with just the new character.
  - Also binds `<KeyPress>` on the open dropdown's listbox, found at `<combobox>.popdown.f.l`. That widget path is created lazily by Tk's ttk combobox, so the binding is made 20 ms after each `postcommand`. In the listbox it moves the highlight; the user confirms with Enter.

### 9.3 Logo pipeline (`make_logo.py`)

- `emblem()` returns an ordered list of `(polygon, colour)` in a 256 x 256 unit square: sword outlines, swords (steel with a shaded half, brass crossguard, leather grip, brass pommel), a shield outline, brass rim, blood-red field, a darker half, and a bone spire with a brass base.
- `render(size)` rasterizes with a scanline fill: 4 sub-rows per pixel with exact horizontal coverage, source-over compositing into RGBA floats.
- `png_bytes` writes a PNG (IHDR, IDAT via `zlib`, IEND, CRC). `ico_bytes` wraps PNGs in an ICO container (PNG-in-ICO, Vista and later).
- `main()` writes `assets/logo_{16,24,32,48,56,64,128,256}.png` and `assets/ChallengeFinder.ico`.

Re-run `python make_logo.py` after editing shapes or colours.

---

## 10. The engine contract

The tool depends on these names from the game folder. If the engine changes any of them, this is where things break.

| Module | Names used | Used for |
|---|---|---|
| `warrior` | `Warrior.from_dict`, `get_warrior_tier`, `challenge_tier_allowed`, `TIER_CHAMPION`, `TIER_ORDER`, `AIM_DEFENSE_POINTS` | Building fighters, tiers and the target rules, aim/defense choices. |
| `combat` | `run_fight(A, B, "CHALLENGER", "DEFENDER", "MGR A", "MGR B", fight_type="challenge", challenger_name=..., arena=...)` returning an object with `winner`, `loser_died`, `minutes_elapsed`, `narrative` | Running a fight. |
| `armor` | `ARMOR_TIERS`, `HELM_TIERS`, `can_wear_armor(name, strength, is_dwarf)` -> `(bool, str)` | Gear lists and strength limits. |
| `weapons` | `WEAPONS` (values with `.display` and `.is_shield`), `get_weapon(name).skill_key` | Weapon lists and skill lookups. |
| `strategy` | `ALL_STRATEGY_TRIGGERS`, `STYLE_PROPERTIES` | Strategy editor choices and the sweep. |
| `narrative` | `reset_narrative_history()` (optional; failures are ignored) | Repeatable seeds. |

`cf_core.find_engine_dir` accepts a folder (or one of its parents, up to four levels) containing `combat.py` and `warrior.py`.

---

## 11. Error handling

| Situation | Behaviour |
|---|---|
| Missing or invalid folder | `App._fail` shows the message and opens Settings. |
| Unreadable JSON file | `_read_json` returns `None`; the file is treated as missing and skipped. |
| Engine exception inside one matchup | Caught in `simulate`; recorded in the result's `error`; the scan continues. Shown as `sim error:` in Notes or `[sim error]` in a sweep. |
| Exception in the run thread | Put on the queue as `("error", text)`; `_poll` shows a "Simulation failed" dialog and re-enables the controls. |
| Worker process hangs | The user clicks *Stop & refresh data* (hard stop). |
| Invalid loadout | `build_modified` returns an error string; the Lab shows a dialog and does not start. |
| Resume mismatch | Refused with an explanation; nothing is run. |
| Settings I/O errors | Silently ignored (`load_settings` returns `{}`; `save_settings` does nothing). |
| Missing logo assets | `_logo` returns `None`; the masthead draws without the emblem and the window uses the default icon. |

---

## 12. Known quirks and assumptions

1. **`build_pool` returns a tuple.** Its docstring says it returns a list of entries; it returns `(entries, my_tier)`.
2. **The six-row limit is enforced only in the Lab.** Saves loaded with more than 6 rows are shown as they are; `build_modified` then refuses to run until rows are deleted (section 5.12).
3. **`_hard_stop` relies on a private attribute.** It iterates `ProcessPoolExecutor._processes` to kill workers. A future Python version could rename it; the surrounding `try/except` would then make the kill a no-op while `shutdown(wait=False, cancel_futures=True)` still runs.
4. **Type-ahead in the open list relies on Tk internals.** The listbox path `<combo>.popdown.f.l` is how Tk's ttk combobox names it. A failed bind is swallowed.
5. **Sweep parallelism is per build.** One build against many opponents is sequential inside its task.
6. **`top2` for the champion rule** uses the filtered candidate set, not the whole arena.
7. **Single-opponent "any warrior" mode** applies the normal accept formula (base 75, no avoid check), ignores the idle-team rule, and marks no one as champion.
8. **`View sample fight` in the Lab** reuses `FightWindow` by assigning `LabTab.warrior`; that attribute exists only for this purpose.
9. **Resume signatures** serialize every variant's full warrior dict with `json.dumps`; large sweeps pay that cost when Resume is clicked.
10. **Settings persist on reload, close and (for planner options) every change.** *New random seeds each run* and the server password are not persisted.
11. **Name clashes.** If the opponent has the same name as the challenger, the opponent is renamed `"<name> (opp)"` for the fight only.
12. **Fights use the warrior as saved.** Whether the engine honours stored injuries or fatigue is outside this tool's control.

---

## 13. Extending the tool

### Add a column to Ranked targets
1. Add `(key, heading, width, anchor)` to `COLS` in `challenge_finder.py` at the position you want.
2. If it needs new data, add it to `cf_core.describe`.
3. Add the value at the **same position** in the tuple passed to `tree.insert` in `ArenaTab._render`.
4. Optionally add it to `export_csv`.

### Add a sweep category
1. Add the name to `SWEEP_CATS` in `cf_lab.py` (and a default tick state in `_build`).
2. In `_variants`, generate `(category, label, warrior_dict, (category, value))` tuples.
3. In `_apply_variant`, handle the category so that selecting a result updates the editors.

### Add an arena
1. Add it to `ARENAS` and `ARENA_LABEL` in `cf_core.py`.
2. Teach `_arena_team_dir` and `champion_name` where its files live (and `_team_warriors` if it differs).
3. A tab is created automatically from `ARENAS`.

### Change the target rules
Edit `cf_core.build_pool`. It is the only place that decides who may be challenged. Keep it aligned with the server's `/api/challenge/targets` and the client's "Available to Challenge" list.

### Change the look
Edit constants and `apply()` in `cf_theme.py`. Do not hard-code colours or fonts elsewhere; use the palette constants, the style names (`Accent.TButton`, `Hint.TLabel`, ...) and the named fonts.

### Change the logo
Edit `emblem()` (and the palette at the top) in `make_logo.py`, then run `python make_logo.py`.

### Use the logic without the UI
`cf_core.py` has no tkinter dependency:

```python
import cf_core as core
W, C = core.load_engine(r"C:\path\to\game")
core._init_worker(r"C:\path\to\game")            # load the engine into this process for simulate()
data = core.load_arena(r"C:\path\to\saves", "normal")
team = data["teams"][0]; me = team["warriors"][0]
pool, tier = core.build_pool(W, data, "normal", team, me)
res = core.simulate({"key": 0, "me": me, "opp": pool[0]["warrior"], "n": 50, "arena": "normal", "salt": 0})
```

(`_init_worker` also redirects stdout to the null device, which is what you want for a quiet batch run.)

---

## 14. Testing and verification

There is no automated test suite. The approach used during development:

- **Compile check:** `python -m py_compile challenge_finder.py cf_lab.py cf_core.py cf_pick.py cf_theme.py make_logo.py`.
- **Smoke test:** launch the app with a small `Sims per matchup` (for example 4), run a scan and a Compare, and confirm the tables fill and the buttons re-enable.
- **Scripted UI checks:** a short script can import `challenge_finder`, create `App()`, drive it with `after()` callbacks (select tabs, call `tab.start_scan()` or `lab.compare()`, call `event_generate("<KeyPress>", keysym="i")` on a focused combobox), and write results to a log or capture a screenshot. Remember the `if __name__ == "__main__": mp.freeze_support()` guard (section 6).
- **Determinism check:** run the same scan twice with *New random seeds each run* off; the result tables should be identical.
- **Compare sanity check:** compare a build against itself (no edits). It should report a change of exactly `+0.0` because the seeds are shared.
- **Planner solver:** `report/planner_sim.js` is a line-for-line JavaScript port of `solve`, `hungarian_min`, `cand_value` and `double_booked`; it was checked against the Python functions on 300 random cases (locks, sit-outs, minimum win %, accept weighting, death penalty, experience penalty) with identical plans. The interactive example in the HTML report uses that port.
- **Fetch client:** tested against a stub HTTP server: good bundle, wrong password, turn in progress, a ZIP containing `../evil`, a truncated download, an unreachable server. The existing copy must be intact after every failure.
- **Window fit:** the app sizes itself to the screen's usable area, so on a 1536 x 864 display (816 px usable) it opens at about 1320 x 754.

---

## 15. Function index

### `cf_core.py`

| Function | Summary |
|---|---|
| `find_engine_dir(start)` | Locate the engine folder from `start` or its parents. |
| `load_engine(engine_dir)` | Import `warrior` and `combat`; returns both modules. |
| `_read_json(path)` | JSON or `None`. |
| `validate_saves_dir(saves)` | `""` if valid, else a message. |
| `_arena_team_dir(saves, arena)` | Team folder for an arena. |
| `current_turn(saves)` | Turn from `league/config.json`. |
| `_ai_teams(saves)` | Active AI teams (limited by `ai_manager_count`). |
| `champion_name(saves, arena)` | Champion's name or `""`. |
| `_team_warriors(tdata, arena)` | Living warriors for the arena. |
| `load_arena(saves, arena)` | All teams plus turn and champion. |
| `_summ(t, arena, is_ai)` | Team summary dict. |
| `_tier(W, w)`, `_lbl(tier)` | Tier from recognition; title-case label. |
| `build_pool(...)` | Challenge pool and challenger tier. |
| `describe(W, entry)` | Flat display dict. |
| `_init_worker(engine_dir)` | Worker initializer. |
| `_reset_narrative()` | Clear the engine's narrative history. |
| `_seed_for(me, opp, salt)` | Base seed. |
| `simulate(task)` | One matchup. |
| `simulate_many(task)` | One build against many opponents. |
| `sample_fight(engine_dir, me, opp, arena, seed=None)` | One narrated fight. |

### `challenge_finder.py`

| Item | Summary |
|---|---|
| `load_settings`, `save_settings`, `App.save_now`, `App.pick_templates` | Read and write `settings.json` (including `templates_dir`). |
| `COLS` | Ranked-table columns. |
| `ArenaTab._build` | Builds the Challenger card, action bar and sub-tabs. |
| `ArenaTab.reload` | Loads the arena, builds manager groups, restores the selection. |
| `ArenaTab._cmgr_changed`, `_team_changed`, `_warrior_changed` | The Manager > Team > Warrior chain; the last recomputes the pool. |
| `ArenaTab.pick` | Select a team and warrior programmatically. |
| `ArenaTab._manager_changed`, `_refresh_scope`, `_in_scope`, `scoped_pool` | The *Opponents from* filter. |
| `ArenaTab._fill_single` | Populate the Single opponent dropdown. |
| `ArenaTab._tasks`, `_guard`, `_set_running` | Task building, preconditions, button state. |
| `ArenaTab.start_scan`, `_scan_worker`, `_poll`, `_ranked`, `_render` | The scan pipeline and table rendering. |
| `ArenaTab.export_csv` | Save all ranked rows. |
| `ArenaTab.run_single`, `_poll_single` | Single-opponent simulation. |
| `ArenaTab.send_to_lab`, `view_fight` | Hand-off to the Lab; sample fight window. |
| `FightWindow` | Narrative viewer with a Win/Loss badge and *Roll another*. |
| `App.__init__` | Builds the window and loads settings. |
| `App._build_settings` | Settings page. |
| `App._fail` | Show an error and open Settings. |
| `App._int`, `sims`, `top_n`, `workers`, `salt` | Validated option accessors. |
| `App.pick_saves`, `pick_engine`, `reload`, `on_close` | Folder pickers, reload sequence, shutdown. |

### `cf_lab.py` (`LabTab`)

| Group | Methods |
|---|---|
| Layout | `_build` |
| Selection chain | `reload`, `_tab`, `_arena_changed`, `_cmgr_changed`, `_team_changed`, `select`, `_warrior_changed`, `_opp_changed`, `_pick_opp_label`, `_scope_changed` |
| Gear and editors | `_combo_values`, `_orig_gear`, `_load_editor`, `_skill`, `_gear_changed` |
| Strategies | `_cur_list`, `_show_set`, `_refresh_rows`, `_sel`, `_row_to_editor`, `_editor_row`, `_is_default`, `_row_limit_error`, `_row_update`, `_row_add`, `_row_delete`, `_row_move`, `template_dict`, `export_template` |
| Building a build | `build_modified` |
| Compare | `compare`, `_pct`, `_tier_rank`, `_render`, `view_fight` |
| Run control | `_start`, `_worker`, `_poll`, `_hard_stop`, `_snapshot_editor`, `_restore_editor`, `refresh_data`, `_cancel` |
| Progress | `_begin_progress`, `_mmss`, `_progress_text`, `_tick`, `_end_progress` |
| Sweep | `_effective_key`, `_default_row_idx`, `_skill_label`, `_variants`, `sweep`, `_sweep_sig`, `_launch_sweep`, `_render_sweep`, `sw_apply`, `_apply_variant` |
| Grid | `_eff_name`, `_refresh_row_choices`, `_select_default_grid_row`, `_grid_target`, `_grid_target_text`, `_render_grid`, `_draw_grid`, `pop_grid` |

### `cf_pick.py`, `cf_theme.py`, `make_logo.py`

| File | Items |
|---|---|
| `cf_pick.py` | `manager_index`, `type_ahead` |
| `cf_theme.py` | palette constants, `apply`, `heat`, `tag_rows`, `set_window_icon`, `_logo`, `Masthead`, helpers `_pick`, `_lerp`, `_rgb` |
| `make_logo.py` | `sword`, `bezier`, `shield`, `emblem`, `_clip_half`, `render`, `png_bytes`, `ico_bytes`, `main` |
