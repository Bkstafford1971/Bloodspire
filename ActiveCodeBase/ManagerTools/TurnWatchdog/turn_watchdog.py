"""turn_watchdog.py - READ-ONLY health check for the league, written for the league host.

Looks at the logs and save files AFTER a turn and writes a one-page report (turn_health.html):
  GREEN = all good, YELLOW = look at this, RED = something is wrong.

It never changes a game file: it only OPENS FILES TO READ THEM, and its single output is its own report
folder (refuses to write anywhere inside saves/). The league server does not start it and never loads it.
It gives up by itself after 3 minutes.

  python turn_watchdog.py                 write the report, print a short summary
  python turn_watchdog.py --open          ...and open the report in the browser
  python turn_watchdog.py --open-on-red   open the report only when something is RED
  python turn_watchdog.py --turn 76       judge the log of an older regular turn
  python turn_watchdog.py --saves D --game D2   point at another copy of the game

Exit code: 0 green, 1 yellow, 2 red (shows as "Last Run Result" in Windows Task Scheduler).
"""
import argparse
import datetime as dt
import glob
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
try:
    import tool_paths  # ManagerTools/tool_paths.py (same locator the other tools use)
except Exception:  # pragma: no cover
    tool_paths = None

GRACE_MIN = 20          # minutes after a scheduled start before "did not run" is raised
STUCK_MIN = 15          # a turn "processing" longer than this is stuck
BACKUP_MAX_H = 26       # nightly backup must be newer than this
NOISE = ("TURN CALC WARNING", "Fight count mismatch", "[DEBUG_PVP] WARNING", "AI Arena Happenings enabled but llm.json")
RANK = {"RED": 0, "YELLOW": 1, "INFO": 2, "OK": 3}


# ----------------------------------------------------------------------------------------------- helpers
class Finding:
    def __init__(self, level, area, title, detail="", action=""):
        self.level, self.area, self.title, self.detail, self.action = level, area, title, detail, action


FINDINGS = []


def add(level, area, title, detail="", action=""):
    FINDINGS.append(Finding(level, area, title, detail, action))


def _bad_const(name):
    raise ValueError("non-standard JSON constant %s" % name)


def read_text(path):
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8-sig", "replace")


def read_json(path, retry=True):
    """Strict JSON read (the way a careful loader would). One retry in case the server is mid-write."""
    for attempt in (0, 1):
        try:
            return json.loads(read_text(path), parse_constant=_bad_const), None
        except (ValueError, OSError) as exc:
            err = exc
            if attempt == 0 and retry:
                import time
                time.sleep(1.0)
    return None, "%s: %s" % (type(err).__name__, err)


def checksum_ok(path, data):
    """Same rule as file_protection.verify_checksum (no checksum file = fine)."""
    cs = path[:-5] + ".checksum" if path.endswith(".json") else path + ".checksum"
    if not os.path.exists(cs):
        return True
    try:
        want = read_text(cs).strip()
    except OSError:
        return True
    got = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return got == want


def parse_ts(s):
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return dt.datetime.strptime(str(s).strip(), fmt)
        except (ValueError, TypeError):
            pass
    return None


def fmt(t):
    return t.strftime("%a %b %d %H:%M") if t else "?"


def last_due(day, hhmm, now):
    names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    try:
        idx = names.index(str(day).strip().lower())
        h, m = [int(x) for x in str(hhmm).split(":")[:2]]
    except (ValueError, TypeError):
        return None
    cand = now.replace(hour=h, minute=m, second=0, microsecond=0) - dt.timedelta(days=(now.weekday() - idx) % 7)
    if cand > now:
        cand -= dt.timedelta(days=7)
    return cand


def newest_numbered(folder, pattern):
    best = None
    for p in glob.glob(os.path.join(folder, "*")):
        m = re.fullmatch(pattern, os.path.basename(p))
        if m and (best is None or int(m.group(1)) > best[0]):
            best = (int(m.group(1)), p)
    return best


# ----------------------------------------------------------------------------------------------- checks
def check_config_files(saves, game):
    files = [("league/config.json", True), ("league/autopilot.json", False), ("league/managers.json", False),
             ("league/standings.json", True), ("league/ai_teams.json", False), ("elite/config.json", False),
             ("veteran/config.json", False), ("league_settings.json", False), ("game_state.json", False)]
    bad, mism, ok = [], [], 0
    cache = {}
    for rel, tamper_ok in files:
        p = os.path.join(saves, *rel.split("/"))
        if not os.path.exists(p):
            continue
        data, err = read_json(p)
        if err:
            bad.append((rel, err))
            continue
        cache[rel] = data
        ok += 1
        if not checksum_ok(p, data):
            mism.append(rel)
    bc = os.path.join(game, "backup_config.json")
    if os.path.exists(bc):
        d, err = read_json(bc)
        if err:
            bad.append(("backup_config.json", err))
        else:
            ok += 1
    for rel, err in bad:
        extra = ""
        if rel.endswith("autopilot.json"):
            extra = " The game reads this file strictly and, if it cannot, quietly falls back to defaults - autopilot and auto-replace would do NOTHING."
        add("RED", "Config files", "%s is not valid JSON" % rel, err + extra,
            "Open the file and fix the syntax (a stray comma is the usual cause). Restore from the .bak copy if unsure.")
    for rel in mism:
        add("YELLOW", "Config files", "%s does not match its checksum" % rel,
            "Either it was edited by hand (allowed for config/standings) or it was damaged.",
            "If you did not edit it, restore it from the latest backup.")
    if not bad and not mism:
        add("OK", "Config files", "All %d config/state files read cleanly and match their checksums" % ok)
    return cache


def autopilot_state(saves, cache):
    ap = cache.get("league/autopilot.json")
    if ap is None:
        return {"effective": False, "dry": False, "managers": {}, "replace": False}
    mgrs = ap.get("managers", {})
    if isinstance(mgrs, list):
        mgrs = {str(m): {} for m in mgrs}
    else:
        mgrs = {str(k): (v if isinstance(v, dict) else {}) for k, v in mgrs.items()}
    return {"effective": bool(ap.get("enabled")) and not bool(ap.get("dry_run")), "dry": bool(ap.get("dry_run")),
            "enabled": bool(ap.get("enabled")), "replace": bool(ap.get("auto_replace")), "managers": mgrs}


def load_teams(saves):
    teams, problems = {}, []
    for p in sorted(glob.glob(os.path.join(saves, "teams", "team_*.json"))):
        if not re.fullmatch(r"team_\d+\.json", os.path.basename(p)):
            continue                                   # e.g. team_0069.backup.json is a hand-made copy, not a team
        data, err = read_json(p)
        if err:
            problems.append((os.path.basename(p), err))
            continue
        if not checksum_ok(p, data):
            problems.append((os.path.basename(p), "does not match its checksum"))
        teams[os.path.basename(p)] = data
    return teams, problems


def check_teams_integrity(saves, teams, problems, cache):
    if problems:
        add("RED", "Teams", "%d team file(s) unreadable or tampered" % len(problems),
            "; ".join("%s (%s)" % p for p in problems[:6]), "Restore those team files from backup before the next turn.")
    ids, dup, mismatch = {}, [], []
    for fn, t in teams.items():
        tid = t.get("team_id")
        m = re.match(r"team_(\d+)\.json", fn)
        if m and tid is not None and int(m.group(1)) != tid:
            mismatch.append("%s holds team_id %s" % (fn, tid))
        if tid in ids:
            dup.append("team_id %s in %s and %s" % (tid, ids[tid], fn))
        ids[tid] = fn
    if dup:
        add("RED", "Teams", "Duplicate team ids", "; ".join(dup[:5]), "Two files claim the same team - stop and check before the next turn.")
    if mismatch:
        add("YELLOW", "Teams", "File name and team id disagree", "; ".join(mismatch[:5]))
    mg = cache.get("league/managers.json") or {}
    missing = []
    for mid, m in mg.items():
        for tid in (m.get("team_ids") or []):
            if tid not in ids:
                missing.append("manager %s (%s) lists team %s but there is no file" % (mid, m.get("manager_name"), tid))
    if missing:
        add("YELLOW", "Teams", "%d team(s) listed by managers have no team file" % len(missing), "; ".join(missing[:5]))
    if not (problems or dup or mismatch or missing):
        add("OK", "Teams", "%d team files: ids unique, names match, every manager's teams exist" % len(teams))
    # standings with no team name (cosmetic: the roster page now falls back to the team file)
    st = cache.get("league/standings.json") or {}
    noname = [k for k, v in st.items() if isinstance(v, dict) and (not v.get("team_name") or v.get("team_name") == "?")]
    if noname:
        add("INFO", "Teams", "%d standings entries have no team name" % len(noname),
            "e.g. " + ", ".join(noname[:5]) + ". The roster page fills these from the team file, so players do not see '?'.")


def needs_replacing(w):
    if not w:
        return True
    return bool(w.get("is_dead") or w.get("is_retired") or w.get("ascended_to_monster") or w.get("is_promoted")
                or (w.get("current_arena") or "normal") in ("elite", "veteran"))


def check_autopilot_and_slots(saves, teams, cache, ap, cur_turn):
    mg = cache.get("league/managers.json") or {}
    by_id = {t.get("team_id"): t for t in teams.values()}
    tdir = os.path.join(saves, "league", "turn_%04d" % cur_turn) if cur_turn else ""
    uploaded = set()
    for p in glob.glob(os.path.join(tdir, "upload_*_team*.json")) if tdir else []:
        m = re.search(r"_team(\d+)\.json$", p)
        if m:
            uploaded.add(int(m.group(1)))
    if ap["dry"]:
        add("YELLOW", "Autopilot", "Autopilot is in DRY-RUN mode", "It only logs what it would do; nothing is changed.",
            'Set "dry_run": false in autopilot.json when you want it live.')
    elif not ap.get("enabled"):
        add("INFO", "Autopilot", "Autopilot is switched off in autopilot.json")
    rows, paused, openn = [], [], []
    for mid, opts in ap["managers"].items():
        if opts.get("enabled") is False:
            continue
        held = set(opts.get("hold_teams") or [])
        for tid in (mg.get(mid, {}).get("team_ids") or []):
            if tid in held or opts.get("hold"):
                continue
            if opts.get("teams") and tid not in opts["teams"]:
                continue
            t = by_id.get(tid)
            if not t:
                continue
            ws = t.get("warriors") or []
            slots = [ws[i] if i < len(ws) else None for i in range(5)]
            open_slots = [i for i, w in enumerate(slots) if needs_replacing(w)]
            is_paused = t.get("auto_upload_enabled") is False and tid not in uploaded
            if is_paused:
                paused.append(t.get("team_name"))
            if open_slots:
                openn.append("%s (%d)" % (t.get("team_name"), len(open_slots)))
            rows.append(t)
    if rows:
        if paused:
            add("YELLOW", "Autopilot", "%d autopilot team(s) are paused and will NOT play next turn" % len(paused),
                ", ".join(paused) + ". 'Run Next Turn' is off and there is no upload for turn %s." % cur_turn,
                "Switch Run Next Turn back on for those teams (or let the 3-turn limit change handle it).")
        if openn:
            msg = "Open slot(s) on: " + ", ".join(openn)
            if ap["effective"] and ap["replace"]:
                add("INFO", "Autopilot", "%d autopilot team(s) have open slots - they will be filled before the turn" % len(openn), msg)
            else:
                add("YELLOW", "Autopilot", "Autopilot teams have open slots but auto-replace is not active", msg,
                    "Check enabled / dry_run / auto_replace in autopilot.json.")
        if not paused and not (openn and not (ap["effective"] and ap["replace"])):
            add("OK", "Autopilot", "%d autopilot teams are ready for turn %s" % (len(rows), cur_turn))
    # everyone else, for information
    ap_tids = {t.get("team_id") for t in rows}
    other_paused = [t for t in teams.values() if t.get("team_id") not in ap_tids and t.get("auto_upload_enabled") is False
                    and t.get("team_id") not in uploaded]
    if other_paused:
        add("INFO", "Other teams", "%d non-autopilot team(s) have Run Next Turn off and no upload for turn %s" % (len(other_paused), cur_turn),
            ", ".join(sorted("%s (%s)" % (t.get("team_name"), t.get("manager_name")) for t in other_paused)[:12]))


LOG_DIR_NAMES = ("server_logs",)


def check_regular_turn(saves, cfg, ap, want_turn):
    logs = os.path.join(saves, "server_logs")
    found = None
    if want_turn:
        p = os.path.join(logs, "turn_%04d.log" % want_turn)
        found = (want_turn, p) if os.path.exists(p) else None
    else:
        found = newest_numbered(logs, r"turn_(\d{4})\.log")
    if not found:
        add("YELLOW", "Last regular turn", "No turn log found in saves/server_logs")
        return None
    n, path = found
    text = read_text(path)
    lines = text.splitlines()
    mtime = dt.datetime.fromtimestamp(os.path.getmtime(path))
    m = re.search(r"Turn %d complete - (\d+) manager\(s\), (\d+) fight\(s\)" % n, text)
    started = re.search(r"started (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", text)
    area = "Last regular turn (%d)" % n
    if not m:
        age = (dt.datetime.now() - mtime).total_seconds() / 60
        if age > STUCK_MIN:
            add("RED", area, "Turn %d started but never finished" % n,
                "The log stopped growing %d minutes ago with no 'Turn %d complete' line." % (age, n),
                "Check the server console; the turn may have crashed. Do not re-run until you know why.")
        else:
            add("INFO", area, "Turn %d looks like it is still running" % n)
    else:
        add("OK", area, "Turn %d finished: %s managers, %s fights" % (n, m.group(1), m.group(2)),
            "Started %s." % (started.group(1) if started else "?"))
    tb = [i for i, l in enumerate(lines) if "Traceback (most recent call last)" in l]
    if tb:
        sample = [lines[i + 1].strip() if i + 1 < len(lines) else "" for i in tb[:3]]
        add("RED", area, "%d Python error trace(s) in the turn log" % len(tb), " | ".join(sample)[:300],
            "Open saves/server_logs/turn_%04d.log and search for 'Traceback'." % n)
    warn = [l.strip() for l in lines if ("WARNING" in l or "ERROR" in l) and not any(k in l for k in NOISE) and "FATES WARNING" not in l]
    warn = [w for w in warn if not w.startswith("[") or "AUTO" in w or "ERROR" in w or "WARNING" in w]
    if warn:
        add("YELLOW", area, "%d warning/error line(s) in the turn log" % len(warn), " | ".join(sorted(set(warn))[:4])[:400])
    skips = [l.strip() for l in lines if l.strip().startswith("SKIP:")]
    if skips:
        add("YELLOW", area, "%d team(s) were skipped" % len(skips), " | ".join(s[5:].strip() for s in skips[:8]),
            "Skipped teams had fewer than 5 active warriors (open slots). They need replacements before the next turn.")
    ap_lines = [l for l in lines if "[AUTOPILOT]" in l]
    if "[AUTOPILOT] disabled for this turn" in text:
        add("RED", area, "Autopilot crashed and switched itself off for this turn",
            [l.strip() for l in ap_lines if "disabled" in l][0][:250], "Fix the cause shown, then restart the server.")
    elif ap["managers"] and ap["effective"] and not ap_lines:
        changed = None
        try:
            changed = dt.datetime.fromtimestamp(os.path.getmtime(os.path.join(saves, "league", "autopilot.json")))
        except OSError:
            pass
        title = "Autopilot is ON in autopilot.json but did nothing in turn %d" % n
        why = ("No [AUTOPILOT] lines in the log. The file may have been unreadable when the turn ran (a stray comma does this), "
               "or the server was not restarted after a change.")
        if changed and changed > mtime:
            add("YELLOW", area, title, why + " NOTE: autopilot.json was edited after that turn (%s), so this may already be fixed - the next turn will confirm." % fmt(changed),
                "Check the [AUTOPILOT] lines appear in the next turn's log (this report will say).")
        else:
            add("RED", area, title, why, "Check autopilot.json is valid JSON, then restart the server.")
    elif ap_lines:
        add("OK", area, "Autopilot acted %d times" % len(ap_lines))
    rep = [l.strip() for l in lines if "[AUTO-REPLACE]" in l]
    if rep:
        fails = [r for r in rep if "fail" in r.lower() and "fallback" not in r.lower()]
        add("YELLOW" if fails else "INFO", area, "%d auto-replace line(s)%s" % (len(rep), " - some FAILED" if fails else ""),
            " | ".join((fails or rep)[:3])[:350])
    paused = [l.strip() for l in lines if "[AUTO-RUN]" in l]
    if paused:
        add("YELLOW", area, "%d team(s) paused by the 3-turn auto-run limit" % len(paused), " | ".join(paused[:4])[:350],
            "Those managers must switch Run Next Turn back on.")
    return {"turn": n, "end": mtime, "path": path}


def check_schedule_and_spires(saves, cfg, now, ap):
    out = {"spire_ends": []}
    st = cfg.get("turn_state")
    if st == "processing":
        started = parse_ts(str(cfg.get("processing_started_at", "")).replace("T", " ")[:19])
        age = (now - started).total_seconds() / 60 if started else 999
        if age > STUCK_MIN:
            add("RED", "Schedule", "Regular arena says 'processing' for %d minutes" % age,
                "A turn is stuck, or the server stopped while processing.", "Check the server console / restart; the server allows a re-run after 10 minutes.")
        else:
            add("INFO", "Schedule", "A regular turn is processing right now")
    if cfg.get("schedule_enabled"):
        bad = []
        for s in cfg.get("schedule_slots", []):
            due = last_due(s.get("day"), s.get("time"), now)
            ran = parse_ts(s.get("last_run_at"))
            if due and (now - due).total_seconds() > GRACE_MIN * 60 and (not ran or ran < due - dt.timedelta(minutes=2)):
                bad.append("%s %s (due %s, last ran %s)" % (s.get("day"), s.get("time"), fmt(due), fmt(ran)))
        if bad:
            add("RED", "Schedule", "A scheduled regular turn did not start", "; ".join(bad),
                "Was the server running at that time? Run the turn from the admin page if needed.")
        else:
            add("OK", "Schedule", "Regular-arena schedule is on and the last due turn started on time")
    else:
        add("INFO", "Schedule", "Regular-arena automatic schedule is OFF (turns run only when you start them)")
    # Spires
    if cfg.get("immortal_arenas_enabled"):
        for arena, label in (("elite", "Elite Spire"), ("veteran", "Soul Spire")):
            p = os.path.join(saves, arena, "config.json")
            ac, err = read_json(p)
            if err or not ac:
                continue
            sched = ac.get("scheduler", {})
            ast = ac.get("turn_state")
            if ast == "processing":
                add("RED", "Schedule", "%s says 'processing' - may be stuck" % label, "", "Check the server console.")
            if sched.get("enabled"):
                bad = []
                for s in sched.get("schedule_slots", []):
                    due = last_due(s.get("day"), s.get("time"), now)
                    ran = parse_ts(s.get("last_run_at"))
                    if due and (now - due).total_seconds() > GRACE_MIN * 60 and (not ran or ran < due - dt.timedelta(minutes=2)):
                        bad.append("%s %s (last ran %s)" % (s.get("day"), s.get("time"), fmt(ran)))
                if bad:
                    add("RED", "Schedule", "%s: a scheduled turn did not start" % label, "; ".join(bad))
                else:
                    add("OK", "Schedule", "%s schedule on time (turn %s)" % (label, ac.get("turn_counter")))
            last = parse_ts(ac.get("last_run_at"))
            if last:
                out["spire_ends"].append((label, ac.get("turn_counter"), last))
            # Soul Spire writes its watch report after every turn
            if arena == "veteran" and ac.get("turn_counter"):
                rp = os.path.join(saves, "league", "reports", "soul_spire_watch_turn_%04d.html" % int(ac["turn_counter"]))
                if not os.path.exists(rp) and last and (now - last).total_seconds() > 30 * 60:
                    add("YELLOW", "Schedule", "Soul Spire watch report for turn %s was not written" % ac["turn_counter"])
        # tracebacks in the newest Spire logs
        for arena in ("elite", "veteran"):
            f = newest_numbered(os.path.join(saves, "server_logs"), r"turn_(\d{4})_%s\.log" % arena)
            if f and "Traceback (most recent call last)" in read_text(f[1]):
                add("RED", "Schedule", "Python error trace in the newest %s log" % arena, os.path.basename(f[1]),
                    "Open that log and search for 'Traceback'.")
    return out


def check_backups(game, saves, last_turn, spire_ends, now):
    log = os.path.join(game, "backup_log.txt")
    if not os.path.exists(log):
        add("YELLOW", "Backups", "No backup_log.txt found")
        return
    done, failed_recent = [], []
    for l in read_text(log).splitlines():
        t = parse_ts(l[:19])
        if not t:
            continue
        if "backup done" in l:
            mm = re.search(r"(\d+) failed", l)
            done.append(t)
            if mm and int(mm.group(1)) > 0 and (now - t).days < 4:
                failed_recent.append(l[:140])
        elif ("fail" in l.lower() or "error" in l.lower()) and (now - t).days < 4:
            failed_recent.append(l[:140])
    if not done:
        add("RED", "Backups", "No completed backup recorded", "", "Run BACKUP_SAVES.bat and check backup_config.json.")
        return
    age_h = (now - max(done)).total_seconds() / 3600
    if age_h > BACKUP_MAX_H:
        add("RED", "Backups", "Last backup finished %.0f hours ago" % age_h, "Newest: %s. The 2:00 AM task should run every night." % fmt(max(done)),
            "Check the 'Bloodspire Nightly Backup' scheduled task (is the PC signed in at 2:00 AM?).")
    else:
        add("OK", "Backups", "Last backup finished %s (%.0f h ago)" % (fmt(max(done)), age_h))
    if failed_recent:
        add("RED", "Backups", "Backup problems in the last 4 days", " | ".join(failed_recent[:3]), "Open backup_log.txt.")
    ends = []
    if last_turn:
        ends.append(("Turn %d" % last_turn["turn"], last_turn["end"]))
    ends += [("%s turn %s" % (lab, n), t) for lab, n, t in spire_ends]
    for label, t in ends:
        if (now - t).total_seconds() < 30 * 60:
            continue                                   # too soon to judge
        if not any(t - dt.timedelta(minutes=1) <= d <= t + dt.timedelta(minutes=90) for d in done):
            add("YELLOW", "Backups", "No backup recorded after %s (%s)" % (label, fmt(t)),
                "A backup should start right after every turn.", "Run BACKUP_SAVES.bat to be safe.")
    if last_turn:
        try:
            cfg, _ = read_json(os.path.join(game, "backup_config.json"))
            dest = os.path.join(os.path.expanduser(cfg.get("destination", "")), cfg.get("server_name", ""), "snapshots")
            zipf = os.path.join(dest, "after_turn_%04d.zip" % last_turn["turn"])
            if os.path.isdir(dest) and not os.path.exists(zipf) and (now - last_turn["end"]).total_seconds() > 30 * 60:
                add("YELLOW", "Backups", "No restore snapshot for turn %d" % last_turn["turn"], zipf)
        except Exception:
            pass


def check_machine(saves, game, now, port=8766):
    try:
        free = shutil.disk_usage(saves).free / 1e9
        lvl = "RED" if free < 3 else ("YELLOW" if free < 10 else "OK")
        add(lvl, "This PC", "%.0f GB free on the saves drive" % free)
    except OSError:
        pass
    # Is the league server up? Ask Windows which program is LISTENING on the game port (passive: we never connect to it).
    try:
        r = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True, timeout=20)
        pid = None
        for line in r.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[3] == "LISTENING" and parts[1].endswith(":%d" % port):
                pid = parts[4]
                break
        if pid:
            add("OK", "This PC", "League server is listening on port %d (pid %s)" % (port, pid))
        else:
            add("YELLOW", "This PC", "Nothing is listening on port %d - the league server may be stopped" % port,
                "Scheduled turns only run while the server is open.", "Check that the server window is running.")
    except Exception:
        pass


# ----------------------------------------------------------------------------------------------- report
CSS = """body{background:#14110f;color:#e8e0d4;font:15px/1.45 Segoe UI,Arial,sans-serif;margin:0;padding:24px}
h1{margin:0 0 4px;font-size:24px}.sub{color:#a89a88;margin-bottom:18px}
.banner{border-radius:10px;padding:16px 20px;font-size:20px;font-weight:600;margin-bottom:18px}
.GREEN{background:#1d3a24;border:1px solid #3f8f55}.YELLOW{background:#41361a;border:1px solid #c9a227}.RED{background:#4a1d1d;border:1px solid #d9534f}
.card{background:#201b18;border:1px solid #4a3b30;border-radius:8px;padding:12px 16px;margin:10px 0;border-left-width:6px}
.card.RED{border-left-color:#d9534f}.card.YELLOW{border-left-color:#c9a227}.card.INFO{border-left-color:#5b8fb9}.card.OK{border-left-color:#3f8f55}
.t{font-weight:600}.a{color:#a89a88;font-size:12px;text-transform:uppercase;letter-spacing:.06em}.d{color:#cfc5b6;margin-top:3px}.do{margin-top:5px;color:#e9c46a}
details{margin-top:18px;color:#a89a88}"""


def build_html(status, summary, now):
    order = sorted(FINDINGS, key=lambda f: RANK[f.level])
    banner = {"GREEN": "All good", "YELLOW": "Look at this", "RED": "Something is wrong"}[status]
    out = ["<!doctype html><meta charset=utf-8><title>Turn health</title><style>%s</style>" % CSS,
           "<h1>Turn health report</h1><div class=sub>Checked %s &middot; read-only, nothing in the game was changed</div>" % html.escape(now.strftime("%A %B %d, %Y %I:%M %p")),
           "<div class='banner %s'>%s &mdash; %s</div>" % (status, status, html.escape(banner + ". " + summary))]
    for f in order:
        if f.level == "OK":
            continue
        out.append("<div class='card %s'><div class=a>%s &middot; %s</div><div class=t>%s</div>%s%s</div>" % (
            f.level, f.level, html.escape(f.area), html.escape(f.title),
            "<div class=d>%s</div>" % html.escape(f.detail) if f.detail else "",
            "<div class=do>What to do: %s</div>" % html.escape(f.action) if f.action else ""))
    oks = [f for f in order if f.level == "OK"]
    if oks:
        out.append("<details open><summary>%d checks passed</summary>" % len(oks))
        for f in oks:
            out.append("<div class='card OK'><div class=a>%s</div><div class=t>%s</div>%s</div>" % (
                html.escape(f.area), html.escape(f.title), "<div class=d>%s</div>" % html.escape(f.detail) if f.detail else ""))
        out.append("</details>")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--saves")
    ap.add_argument("--game")
    ap.add_argument("--turn", type=int)
    ap.add_argument("--out", help="report folder (default: ManagerTools/TurnWatchdog/reports)")
    ap.add_argument("--open", action="store_true")
    ap.add_argument("--open-on-red", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    t = threading.Timer(180, lambda: os._exit(3))   # never hang around
    t.daemon = True
    t.start()

    game = a.game or (tool_paths.game_dir() if tool_paths else "") or os.path.dirname(os.path.dirname(HERE))
    saves = a.saves or (tool_paths.saves_dir() if tool_paths else "") or os.path.join(game, "saves")
    out_dir = os.path.abspath(a.out or os.path.join(HERE, "reports"))
    if os.path.normcase(out_dir).startswith(os.path.normcase(os.path.abspath(saves)) + os.sep):
        print("Refusing to write the report inside the saves folder.")
        return 3
    now = dt.datetime.now()

    cache = check_config_files(saves, game)
    cfg = cache.get("league/config.json") or {}
    apst = autopilot_state(saves, cache)
    teams, prob = load_teams(saves)
    check_teams_integrity(saves, teams, prob, cache)
    cur = cfg.get("current_turn") or 0
    check_autopilot_and_slots(saves, teams, cache, apst, cur)
    sched = check_schedule_and_spires(saves, cfg, now, apst)
    last = check_regular_turn(saves, cfg, apst, a.turn)
    check_backups(game, saves, last, sched["spire_ends"], now)
    check_machine(saves, game, now)

    reds = [f for f in FINDINGS if f.level == "RED"]
    yel = [f for f in FINDINGS if f.level == "YELLOW"]
    status = "RED" if reds else ("YELLOW" if yel else "GREEN")
    status_word = {"RED": "RED", "YELLOW": "YELLOW", "GREEN": "GREEN"}[status]
    summary = "%d problem(s), %d to look at, %d checks passed." % (len(reds), len(yel), sum(1 for f in FINDINGS if f.level == "OK"))
    os.makedirs(out_dir, exist_ok=True)
    rp = os.path.join(out_dir, "turn_health.html")
    with open(rp, "w", encoding="utf-8") as fh:
        fh.write(build_html(status_word, summary, now))
    with open(os.path.join(out_dir, "history.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": now.strftime("%Y-%m-%d %H:%M:%S"), "status": status, "red": [f.title for f in reds],
                             "yellow": [f.title for f in yel]}) + "\n")
    if not a.quiet:
        print("TURN HEALTH: %s - %s" % (status, summary))
        for f in sorted(FINDINGS, key=lambda f: RANK[f.level]):
            if f.level in ("RED", "YELLOW"):
                print("  [%s] %s: %s%s" % (f.level, f.area, f.title, (" - " + f.detail[:160]) if f.detail else ""))
        print("Report: %s" % rp)
    if a.open or (a.open_on_red and status == "RED"):
        try:
            os.startfile(rp)
        except Exception:
            pass
    return {"GREEN": 0, "YELLOW": 1, "RED": 2}[status]


if __name__ == "__main__":
    sys.exit(main())
