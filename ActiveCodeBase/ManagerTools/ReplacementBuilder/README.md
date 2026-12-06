# Bloodspire Replacement Builder

Enter the random 55-point roll for a replacement warrior. Pick a race, or tick "Any race" and let the tool choose it. The tool learns from the warriors in your saves
folder and suggests up to three builds, each with a race and a way to spend the 16 extra points, with a grade (A to E:
how good) and a confidence score (0-100: how far to trust it), best first.

Run: double-click `RUN_ReplacementBuilder.bat` (or `python replacement_builder.py`). Standard library only.

* **Settings tab**: choose the saves folder (the one containing `teams`), your manager name(s), whose warriors to learn
  from (blend / everyone / mine) and what counts as success. Settings are stored in `settings.json` next to the program,
  so each PC keeps its own folder.
* **Files**: `rb_data.py` reads the saves, `rb_model.py` learns and suggests, `replacement_builder.py` is the window,
  `rb_theme.py` is the Challenge Finder look.
* **Rules enforced**: roll 3-21 per stat summing to 55; add exactly 16; at most 7 to one stat; no stat above 25.
* **Known limits**: the raw roll is not saved in warrior files, so the tool learns from finished creation builds
  (`initial_stats`); the weapon shown is each warrior's current primary weapon; race effects have fewer samples.

* **Race rules**: the tool reads the game's own race benefits from `races.py` / `weapons.py` (Settings > Game code folder) and
  falls back to `game_snapshot.json`. Refresh the snapshot with `python rb_game.py --snapshot <game folder>`.

* **Hybrid learning**: `rb_simulate.py <saves> <game folder>` replays real warriors of every race in the game's combat engine with one
  attribute changed and writes `game_effects.json` (win-rate value of each attribute point, per race). The builder starts from those
  values and lets the history of real warriors adjust them. Re-run it when the combat rules change (about 6 minutes).

* **Armor and helm**: suggested from similar warriors' history, limited to what the build's STR can carry (rules from `armor.py`, bundled in the snapshot).

* **Armor values from the game**: `python rb_simulate.py gear <saves> <game folder>` (about 4 minutes) writes `game_gear.json`, the net combat worth of each armor and helm. Re-run after combat or armor rule changes.

* **Level curves and training**: `python rb_curves.py <saves> <game folder>` (about 15 minutes) writes `game_curves.json`: the combat worth of each attribute level per race and of each skill. `rb_train.py` adds the game's training rules (skills on INT, attributes on CON). The tool also gives a keep-or-re-roll verdict for the roll and a training plan per build. These simulations only calibrate numbers; the app never tests or replays an existing warrior.
