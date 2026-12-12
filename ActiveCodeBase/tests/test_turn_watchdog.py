"""Fault-injection test for ManagerTools/TurnWatchdog/turn_watchdog.py.   python tests/test_turn_watchdog.py

Copies a slice of the real saves into a TEMP folder, breaks it in specific ways (one at a time) and checks that the
watchdog raises the right alarm - and stays quiet when nothing is wrong. The real saves are only read.
"""
import datetime as dt
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REAL = os.path.dirname(HERE)
WD = os.path.join(REAL, "ManagerTools", "TurnWatchdog", "turn_watchdog.py")


def build(tmp):
    game, saves = os.path.join(tmp, "game"), os.path.join(tmp, "game", "saves")
    os.makedirs(os.path.join(saves, "league"))
    rs = os.path.join(REAL, "saves")
    for rel in ("league/config.json", "league/config.checksum", "league/managers.json", "league/managers.checksum",
                "league/standings.json", "league/standings.checksum", "league/autopilot.json", "league/ai_teams.json",
                "elite/config.json", "veteran/config.json", "league_settings.json", "game_state.json", "game_state.checksum"):
        if os.path.exists(os.path.join(rs, rel)):
            os.makedirs(os.path.dirname(os.path.join(saves, rel)), exist_ok=True)
            shutil.copy2(os.path.join(rs, rel), os.path.join(saves, rel))
    shutil.copytree(os.path.join(rs, "teams"), os.path.join(saves, "teams"), ignore=shutil.ignore_patterns("_bak*"))
    os.makedirs(os.path.join(saves, "server_logs"))
    logs = sorted(glob.glob(os.path.join(rs, "server_logs", "turn_00*.log")))[-6:]
    for p in logs:
        shutil.copy2(p, os.path.join(saves, "server_logs"))
    cur = json.load(open(os.path.join(rs, "league", "config.json"), encoding="utf-8"))["current_turn"]
    os.makedirs(os.path.join(saves, "league", "turn_%04d" % cur))
    for p in glob.glob(os.path.join(rs, "league", "turn_%04d" % cur, "upload_*.json")):
        shutil.copy2(p, os.path.join(saves, "league", "turn_%04d" % cur))
    os.makedirs(os.path.join(saves, "league", "reports"))
    for p in glob.glob(os.path.join(rs, "league", "reports", "soul_spire_watch_turn_*.html"))[-3:]:
        shutil.copy2(p, os.path.join(saves, "league", "reports"))
    for f in ("backup_log.txt", "backup_config.json"):
        shutil.copy2(os.path.join(REAL, f), game)
    return game, saves


def save_protected(path, data):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    cs = path[:-5] + ".checksum"
    if os.path.exists(cs):
        os.chmod(cs, 0o666)
        with open(cs, "w") as fh:
            fh.write(hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest())


def run(game, saves, tmp):
    out = os.path.join(tmp, "out")
    shutil.rmtree(out, ignore_errors=True)
    r = subprocess.run([sys.executable, WD, "--game", game, "--saves", saves, "--out", out, "--quiet"],
                       capture_output=True, text=True, timeout=120)
    hist = [json.loads(l) for l in open(os.path.join(out, "history.jsonl"), encoding="utf-8")][-1]
    return r.returncode, hist


def now_s(delta_min=0):
    return (dt.datetime.now() + dt.timedelta(minutes=delta_min)).strftime("%Y-%m-%d %H:%M:%S")


def main():
    tmp = tempfile.mkdtemp(prefix="bs_wd_test_")
    results = []
    try:
        game, saves = build(tmp)
        league = os.path.join(saves, "league")
        pristine = {}

        def snap():
            for rel in ("league/config.json", "league/config.checksum", "league/autopilot.json", "backup_log.txt", "elite/config.json"):
                base = game if rel == "backup_log.txt" else saves
                pristine[rel] = open(os.path.join(base, rel), "rb").read()

        def restore():
            for rel, b in pristine.items():
                base = game if rel == "backup_log.txt" else saves
                p = os.path.join(base, rel)
                if os.path.exists(p):
                    os.chmod(p, 0o666)
                open(p, "wb").write(b)
            for f in glob.glob(os.path.join(saves, "server_logs", "*.injected")):
                os.remove(f)
            for f in glob.glob(os.path.join(saves, "teams", "team_9999.json")):
                os.remove(f)

        snap()

        def case(name, mutate, expect_level, needle):
            restore()
            if mutate:
                mutate()
            rc, h = run(game, saves, tmp)
            titles = " | ".join(h["red"] + h["yellow"])
            hit = re.search(needle, titles, re.I) is not None if needle else True
            lvl_ok = {"RED": h["status"] == "RED", "YELLOW": h["status"] in ("YELLOW", "RED"), None: True}[expect_level]
            ok = hit and lvl_ok
            results.append(ok)
            print("[%s] %-52s -> %s%s" % ("PASS" if ok else "FAIL", name, h["status"], "" if ok else "   (looking for /%s/ in: %s)" % (needle, titles[:200])))

        # control: nothing injected must not raise any NEW alarm kind (only the genuine turn-76 notes are allowed)
        restore()
        rc, base = run(game, saves, tmp)
        allowed = re.compile(r"skipped|did nothing", re.I)
        clean = all(allowed.search(t) for t in base["red"] + base["yellow"])
        results.append(clean)
        print("[%s] %-52s -> %s (only known turn-76 notes: %s)" % ("PASS" if clean else "FAIL", "control - untouched copy", base["status"],
                                                                      "; ".join(base["red"] + base["yellow"])[:120]))

        def ap_comma():
            p = os.path.join(league, "autopilot.json")
            t = open(p, encoding="utf-8").read().rstrip()
            i = t.rindex("]") if '"managers": [' in t else t.rindex("}")
            open(p, "w", encoding="utf-8").write(t[:i].rstrip() + ",\n" + t[i:])
        case("autopilot.json with a trailing comma", ap_comma, "RED", r"autopilot\.json is not valid JSON")

        def stuck():
            c = json.load(open(os.path.join(league, "config.json"), encoding="utf-8"))
            c["turn_state"] = "processing"
            c["processing_started_at"] = (dt.datetime.now() - dt.timedelta(hours=1)).isoformat()
            save_protected(os.path.join(league, "config.json"), c)
        case("regular turn stuck 'processing' for an hour", stuck, "RED", r"processing.*minutes")

        def missed():
            c = json.load(open(os.path.join(league, "config.json"), encoding="utf-8"))
            old = (dt.datetime.now() - dt.timedelta(days=9)).strftime("%Y-%m-%d %H:%M:%S")
            for s in c["schedule_slots"]:
                s["last_run_at"] = old
            # make every slot due earlier today so the grace period has passed
            now = dt.datetime.now() - dt.timedelta(hours=2)
            for s in c["schedule_slots"]:
                s["day"], s["time"] = now.strftime("%A"), now.strftime("%H:%M")
            c["schedule_enabled"] = True
            save_protected(os.path.join(league, "config.json"), c)
        case("scheduled turn due 2 hours ago never started", missed, "RED", r"scheduled regular turn did not start")

        def old_backup():
            p = os.path.join(game, "backup_log.txt")
            old = (dt.datetime.now() - dt.timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
            open(p, "w").write("%s backup done: 5 copied (1 MB raw, 0.1 MB stored), 100 unchanged, 0 failed, record files 2/2\n" % old)
        case("last backup 3 days old", old_backup, "RED", r"Last backup finished")

        def failed_backup():
            p = os.path.join(game, "backup_log.txt")
            open(p, "a").write("%s backup done: 5 copied (1 MB raw, 0.1 MB stored), 100 unchanged, 3 failed, record files 2/2\n" % now_s(-5))
        case("backup finished with failed files", failed_backup, "RED", r"Backup problems")

        def traceback():
            logs = sorted(glob.glob(os.path.join(saves, "server_logs", "turn_00??.log")))
            open(logs[-1], "a", encoding="utf-8").write("\nTraceback (most recent call last):\n  File x\nValueError: boom\n")
        case("Python traceback in the newest turn log", traceback, "RED", r"error trace")

        def dup_team():
            src = json.load(open(os.path.join(saves, "teams", "team_0038.json"), encoding="utf-8"))
            save_protected(os.path.join(saves, "teams", "team_9999.json"), src)       # claims id 38 again
        case("two team files claiming the same team id", dup_team, "RED", r"Duplicate team ids")

        def pause_ap_team():
            ap = json.load(open(os.path.join(league, "autopilot.json"), encoding="utf-8"))
            mg = json.load(open(os.path.join(league, "managers.json"), encoding="utf-8"))
            mid = str(list(ap["managers"])[0] if isinstance(ap["managers"], list) else list(ap["managers"])[0])
            tid = mg[mid]["team_ids"][0]
            p = os.path.join(saves, "teams", "team_%04d.json" % tid)
            t = json.load(open(p, encoding="utf-8"))
            t["auto_upload_enabled"] = False
            os.chmod(p, 0o666)
            save_protected(p, t)
            for u in glob.glob(os.path.join(league, "turn_*", "upload_*_team%d.json" % tid)):
                os.remove(u)
        case("autopilot team switched to 'Run Next Turn: off'", pause_ap_team, "YELLOW", r"paused and will NOT play")

        print()
        print("RESULT: %d of %d checks behaved correctly" % (sum(results), len(results)))
        return 0 if all(results) else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
