# Bloodspire Arena / Agony Amphitheatre - notes for Claude

This is a **PRODUCTION** turn-based gladiator league. The owner (Brian) is the
league manager and is very risk-averse about anything the server runs.

## Ground rules (read first)
- **Do not edit turn-processing code unless the user explicitly approves that
  exact change.** Turn path: `league_server.py`, `team.py`, `combat.py`,
  `matchmaking.py`, `save.py`, `autopilot.py`, `auto_replace.py`,
  `file_protection.py`, `upload_guard.py`, `warrior.py`, `strategy.py`.
- Work one step at a time, explain in plain English (what it does, an example,
  which files change), and wait for approval before the next step.
- Before changing any live file: make a `<file>.bak_<yyyymmdd>` copy.
- When asked, prove what changed: `sha256sum` before/after and `git diff`.
- Never move or delete the old backup folders (`Prod_Backups_*`,
  `GameFileBackups*`, `*Backupfiles*`, `FilesBackUp*`, `* - Copy.py`) without
  the user's approval.
- Never post/send anything for the user (announcements are drafts only).

## The server
- `league_server.py` (~12.9k lines), port 8766. **Any Python change needs a
  server restart** (user does it via `START_LEAGUE_SERVER.bat`). Client changes
  (`bloodspire_client.html`) need a client reload only.
- Regular arena turns: **Tue and Sat 21:00**. Elite Spire / Soul Spire
  ("veteran" / immortal) turns: separate, Wed and Sun 21:00
  (`_run_immortal_turn`).
- Autopilot: `autopilot.py` + `saves/league/autopilot.json`. The loader is
  strict JSON and **silently falls back to defaults on any error** (a trailing
  comma once switched it off for a turn). Always validate after editing.
- Auto-replace of dead/open slots: `auto_replace.py` (`run()` after the fights,
  `fill_before_turn()` before them).
- Auto-carry: server reuses the last upload; `AUTO_RUN_TURN_LIMIT = 3` in
  `team.py` pauses a team ("Run Next Turn" off) after 3 auto-carried turns.
  Teams with fewer than 5 active warriors are skipped by the server.
- Promotion (`_check_promotion_eligibility`): wins+losses >= 40, win rate
  >= 65%, trains >= 45; flagged at the end of turn N, promoted at the end of N+1.
- Backups: `backup_saves.py` (incremental mirror to OneDrive\BloodspireBackup,
  config in `backup_config.json`); Windows scheduled task
  "Bloodspire Nightly Backup" runs it at 02:00. `_start_cloud_backup()` runs it
  after turns.

## Saves are protected - never hand-edit them
- `saves/**` JSON files have a sibling `.checksum`. A hand edit makes the server
  treat the file as tampered. Change them only from Python through
  `file_protection.save_json_protected` / `load_json_protected` or
  `save.save_team` / `save.load_team`, after a backup (past example:
  `saves/teams/_bak_20261211/`).
- A hook (`.claude/hooks/guard_edit.py`) blocks Edit/Write on checksummed save
  files and asks before touching anything else under `saves/`. It does not see
  Bash/PowerShell writes, so be careful there too.
- `saves/league/autopilot.json` has no checksum (still edit with care, keep a
  `.bak_<date>`).

## Line endings - match the file you are editing
Mixed endings in one file are a bug. A hook warns about them after each edit.
| LF | CRLF |
|----|------|
| `league_server.py`, `team_roster.py`, `backup_saves.py`, `ManagerTools/**/*.py`, `ManagerTools/ManagerHub/hub_tools.json`, `saves/league/autopilot.json` | `team.py`, `combat.py`, `matchmaking.py`, `save.py`, `file_protection.py`, `warrior.py`, `strategy.py`, `ai_league_teams.py`, `upload_guard.py`, `newsletter.py`, `autopilot.py`, `auto_replace.py`, `soul_spire_report.py`, `bloodspire_client.html`, `saves/league/config.json` |
When a CRLF file must be patched with a multi-line string: normalise to LF in
memory, apply the change, write back with CRLF (the Edit tool with LF strings
fails or mixes endings on these files).

## Environment quirks
- Windows 10; Python 3.14 at `C:\Users\Brian\AppData\Local\Programs\Python\Python314\`
  (`python` works in Git Bash). No `jq`, no `node` on PATH.
- GUI tools launched from the Manager Hub run under `pythonw`, which hides
  crashes - test with `python` first. (A function named like an imported module
  once crashed the hub silently.)
- Chrome for headless JS tests: `C:\Program Files (x86)\Google\Chrome\Application\chrome.exe`.
- Hub / tools live in `ManagerTools/` (Manager Hub, PromotionWatch,
  SoulSpireWatch, TurnWatchdog, PlayerDoctor). They are read-only report tools;
  keep them that way. PlayerDoctor shows other players' account data: host
  only, refuses to run without the real server saves, and its output is never
  for public posts. `deploy_tools.py` copies all of `ManagerTools/` to other PCs.

## Hooks in this repo (`.claude/settings.json`)
- `guard_edit.py` (PreToolUse, Edit|Write): deny checksummed saves, ask for the
  rest of `saves/`.
- `check_edit.py` (PostToolUse, Edit|Write): strict JSON check for `*.json`,
  `compile()` check for `*.py`, mixed-line-ending warning. Read-only.
