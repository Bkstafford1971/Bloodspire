# Practice area (tests/)

Run a turn on a **throwaway copy** of the game, never on the real league.
Nothing here is loaded by the live server.

```
python tests/practice_turn.py                  # regular arena: copy of the current real state -> run the turn -> report
python tests/practice_turn.py --arena veteran  # Soul Spire   (--arena elite = Elite Spire)
python tests/practice_turn.py --keep           # keep the copy afterwards (path is printed)
python tests/practice_turn.py --prep my.py     # my.py defines prepare(sandbox, league_server) to stage a scenario
python tests/practice_turn.py --selftest       # prove the safety tripwire still works
```

## How it stays safe
1. The copy goes to your Windows temp folder: all game `*.py`, a few data files, and `saves/` minus logs and old
   turn folders (newest 8 kept). `llm.json`, `github_pages.json` and recovery codes are **not** copied.
2. `newsletter.py` hard-codes `C:\BPClone_Claude\saves\league`; in the **copy only** that line is re-pointed.
3. The turn runs in its own Python process with a **tripwire** (`sandbox_runner.py`): any access to the real project
   folder, any write outside the copy/temp, starting a program, or a network connection is blocked and written to
   `_violations.log`. A violation makes the run FAIL even if the game code swallowed the error.
4. Before/after listing of the real `saves/` is shown for information (if players use the live server while the
   practice runs, those live changes show up there; the tripwire log is the proof about the practice run itself).

## Reading the report
- `VERDICT: PASS` = the turn completed in the copy and the tripwire never fired.
- "Log scan" counts `[AUTO-REPLACE]`, `[AUTOPILOT]`, `SKIP`, `Traceback`, `WARNING` lines. The last 400 log lines are
  saved in `tests/last_practice_report.txt`.
- The practice uses the real *current* uploads, so it is also a forecast of the next real turn.

Differences from the real server: output is forced to UTF-8, no browser / network / cloud backup / GitHub push /
AI-written newsletter text (no keys in the copy).
