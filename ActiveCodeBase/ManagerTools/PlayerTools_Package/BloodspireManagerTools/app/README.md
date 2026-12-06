# Bloodspire Manager Tools (private)

Personal analysis tools for managing a team. They read the files in your local save folder
(the one that contains `teams`, `results`, `newsletters`) and write an HTML report; a what-if
combat simulator runs the real combat engine from a frozen copy in `engine/`.

**Run:** double-click `RunManagerTools.bat` (or `python app.py`), pick your save folder, click **Analyze**.
The report opens in your browser at a local address (127.0.0.1); keep the app window open while you use it.
The **Simulator** tab (what-if labs) and the **Refresh data** button only work in that served page, not in a report opened as a plain file.
Headless: `python app.py --folder "D:\path\to\ManagerFiles"` writes `output/BloodspireReport.html`; add `--serve` to also serve it with the simulator.

**Tabs:** Overview - Promotion & Career - Training Planner - Fights & Strategy - Opponents & League - Simulator.

**Keep it private.** `engine/` contains game source code. Do not give this folder to players or put it in an installer.

## When the game changes: update checklist

**Needs: Python 3 with tkinter, nothing else. Everything is inside this folder; the game source is only needed to refresh it.**

1. **Balance-only change** (numbers in weapons, armor, races, styles, combat, training formula):
   run `python refresh_engine.py` on the machine that has the game source, then **Analyze** again.
   It re-copies `engine/`, regenerates `rules_data.json` and stamps the game version. The Overview tab warns when the
   engine snapshot and the save folder's client version differ.
2. **Not updated by `refresh_engine.py`** (typed into the tools, so edit them by hand or ask for the change):
   - Promotion thresholds (40 fights / 65% / 45 trains / 10 Soul Spire fights): `refresh_engine.py` (`promotion_defaults`) and `rules_data.json`.
   - Tier REC cutoffs and the per-arena tier names (Regular, Elite Spire, Soul Spire): `refresh_engine.py` (`tiers`) and `Rules.ARENA_TIER_NAMES` in `bsdata/rules.py`.
   - Matchmaking and challenge rules (valid-opponent filter, 75 + PRE odds, blood challenge rules): `tools/simserver.py`, `tools/intel_view.py`, `RULES_KNOWLEDGE.md`.
   - `style_skills.json` (style to skill guide) is kept by hand.
3. **Format changes** (how fight logs, newsletters, scout reports or result/team files are written or laid out):
   update the readers: `bsdata/fightlog.py` (fight text), `tools/intel.py` (newsletter ladder, scout reports), `bsdata/loader.py` (file layout).
4. **After any change, re-check** (`RULES_KNOWLEDGE.md` section 9): the Overview tab shows fight logs parsed N of N;
   the Training Planner "formula check" shows all lines matching; every tab loads with no "This section failed" box; run one simulator duel.
5. **Moving to another computer:** copy this folder without `cache/`, `output/` and `__pycache__/`. Never give it to players
   (`engine/` is game source).

Rules and data layouts are documented in `RULES_KNOWLEDGE.md`.
