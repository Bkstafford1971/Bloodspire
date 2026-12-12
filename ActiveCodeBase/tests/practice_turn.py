"""Practice turn: run a turn on a THROWAWAY COPY of the game and report what happened.

    python tests/practice_turn.py                 # regular arena, using the real current saves as a starting point
    python tests/practice_turn.py --arena veteran # Soul Spire  (also: elite)
    python tests/practice_turn.py --keep          # keep the copy afterwards for inspection
    python tests/practice_turn.py --prep my_scenario.py   # file with  prepare(sandbox, league_server)  to stage a scenario
    python tests/practice_turn.py --selftest      # only prove the safety tripwire works

It never writes to the real league. The copy lives in your Windows temp folder; a tripwire inside the practice
process blocks and records any attempt to touch the real project, start other programs or use the network.
llm.json / github_pages.json / recovery codes are NOT copied (no keys or tokens reach the copy).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REAL_ROOT = os.path.dirname(HERE)
MARK = "@@PRACTICE_RESULT@@"
PASSWORD = "practice-pw"

# Top-level data files the game code reads. Secrets (llm.json, github_pages.json, *recovery*) are deliberately absent.
DATA_FILES = ("game_data.json", "league_config.json", "manager_records.json")
# saves/ sub-folders that are only logs/bulk output - the turn does not need them.
SKIP_SAVES_DIRS = {"admin_logs", "server_logs", "logs", "character_sheets", "fight_archives", "newsletter_backups",
                   "activity_logs", "reports"}


def log(msg=""):
    print(msg, flush=True)


# --------------------------------------------------------------------------- manifest of the real saves
def manifest(root):
    out = {}
    for dp, dn, fn in os.walk(root):
        for f in fn:
            p = os.path.join(dp, f)
            try:
                st = os.stat(p)
                out[p] = (st.st_size, st.st_mtime_ns)
            except OSError:
                pass
    return out


# --------------------------------------------------------------------------- building the copy
def copy_code(sandbox):
    n = 0
    for name in sorted(os.listdir(REAL_ROOT)):
        src = os.path.join(REAL_ROOT, name)
        if os.path.isfile(src) and (name.endswith(".py") or name in DATA_FILES):
            shutil.copy2(src, os.path.join(sandbox, name))
            n += 1
    # The Replacement Builder helper that auto_replace.py starts as a separate program (code + its own data only).
    tools_src = os.path.join(REAL_ROOT, "ManagerTools")
    tp = os.path.join(tools_src, "tool_paths.py")
    rb = os.path.join(tools_src, "ReplacementBuilder")
    if os.path.isfile(tp) and os.path.isdir(rb):
        os.makedirs(os.path.join(sandbox, "ManagerTools"), exist_ok=True)
        shutil.copy2(tp, os.path.join(sandbox, "ManagerTools", "tool_paths.py"))
        shutil.copytree(rb, os.path.join(sandbox, "ManagerTools", "ReplacementBuilder"),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        n += 1
    return n


def patch_hardcoded_paths(sandbox):
    """newsletter.py (and any copy of it) has the real league folder hard-coded. Point the COPY at the copy."""
    patched, remaining = [], []
    pat = re.compile(r'[rR]?["\']C:\\+BPClone_Claude(\\+[^"\']*)?["\']', re.I)
    for name in sorted(os.listdir(sandbox)):
        if not name.endswith(".py"):
            continue
        p = os.path.join(sandbox, name)
        with open(p, "rb") as fh:
            raw = fh.read()
        text = raw.decode("utf-8", "replace")
        if name == "newsletter.py":
            new = text.replace('LEAGUE_DATA_DIR = r"C:\\BPClone_Claude\\saves\\league"',
                               'LEAGUE_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "saves", "league")')
            if new != text:
                with open(p, "wb") as fh:
                    fh.write(new.encode("utf-8"))
                patched.append(name)
                text = new
        if re.search(r"BPClone_Claude", text, re.I):
            remaining.append(name)
    return patched, remaining


def numbered(dirnames, prefix="turn_"):
    nums = []
    for d in dirnames:
        m = re.fullmatch(prefix + r"(\d+)(?:_.*)?", d)
        if m:
            nums.append(int(m.group(1)))
    return sorted(set(nums))


def copy_saves(sandbox, history):
    src_root = os.path.join(REAL_ROOT, "saves")
    dst_root = os.path.join(sandbox, "saves")
    total = [0, 0]

    def walk(src, dst):
        os.makedirs(dst, exist_ok=True)
        entries = os.listdir(src)
        dirs = [e for e in entries if os.path.isdir(os.path.join(src, e))]
        keep_turns = set(numbered(dirs)[-history:])
        for e in entries:
            s, d = os.path.join(src, e), os.path.join(dst, e)
            if os.path.isdir(s):
                if e in SKIP_SAVES_DIRS or e.startswith("_bak") or ".bak" in e or e.startswith("saves_backup"):
                    continue
                m = re.fullmatch(r"turn_(\d+)(?:_.*)?", e)
                if m and int(m.group(1)) not in keep_turns:
                    continue
                walk(s, d)
            else:
                if ".bak" in e or e.endswith((".log", ".lock")):
                    continue
                shutil.copy2(s, d)
                total[0] += 1
                total[1] += os.path.getsize(s)

    walk(src_root, dst_root)
    return total


# --------------------------------------------------------------------------- reporting
KEYS = [("[AUTO-REPLACE]", "auto-replace lines"), ("[AUTOPILOT]", "autopilot lines"), ("SKIP", "SKIP lines"),
        ("Traceback", "tracebacks"), ("WARNING", "warnings"), ("ERROR", "errors"), ("[AUTO-RUN]", "auto-run limit lines")]


def summarise_log(text):
    lines = text.splitlines()
    counts = {label: sum(1 for l in lines if key in l) for key, label in KEYS}
    return lines, counts


def newest_turn_dir(sandbox, arena):
    base = os.path.join(sandbox, "saves", "league" if arena == "normal" else arena)
    nums = numbered(os.listdir(base)) if os.path.isdir(base) else []
    return (os.path.join(base, "turn_%04d" % nums[-1]), nums[-1]) if nums else (None, None)


def run_selftest():
    sandbox = tempfile.mkdtemp(prefix="bs_tripwire_")
    try:
        cmd = [sys.executable, "-X", "utf8", os.path.join(HERE, "sandbox_runner.py"), sandbox, REAL_ROOT,
               PASSWORD, "normal", "-", "--selftest"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=sandbox)
        data = None
        for line in r.stdout.splitlines():
            if line.startswith(MARK):
                data = json.loads(line[len(MARK):])
        stray = [p for p in (os.path.join(REAL_ROOT, "_tripwire_selftest.tmp"),
                             os.path.join(os.path.expanduser("~"), "_tripwire_selftest.tmp")) if os.path.exists(p)]
        for p in stray:
            os.remove(p)
        if not data:
            log("SELF-TEST FAILED: no result.\n" + r.stdout[-800:] + r.stderr[-800:])
            return 1
        log("Tripwire self-test")
        for name, should_block, blocked in data["selftest"]:
            good = (should_block == blocked)
            log("  [%s] %-58s -> %s" % ("PASS" if good else "FAIL", name, "blocked" if blocked else "allowed"))
        if stray:
            log("  FAIL: a test file reached disk and was removed: %s" % stray)
        ok = data["ok"] and not stray
        log("RESULT: " + ("tripwire works" if ok else "TRIPWIRE DOES NOT WORK - do not run practice turns"))
        return 0 if ok else 1
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--arena", choices=("normal", "elite", "veteran"), default="normal",
                    help="normal = regular arena, elite = Elite Spire, veteran = Soul Spire")
    ap.add_argument("--keep", action="store_true", help="keep the throwaway copy and print where it is")
    ap.add_argument("--prep", default="-", help="python file defining prepare(sandbox, league_server) to stage a scenario")
    ap.add_argument("--history", type=int, default=8, help="how many recent turn folders to copy (default 8)")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--force", action="store_true", help="run even if the real server says a turn is processing")
    a = ap.parse_args()

    if a.selftest:
        return run_selftest()

    cfg_path = os.path.join(REAL_ROOT, "saves", "league", "config.json")
    with open(cfg_path, encoding="utf-8") as fh:
        real_cfg = json.load(fh)
    if real_cfg.get("turn_state") == "processing" and not a.force:
        log("The real server is processing a turn right now - a copy taken now could be half-written. Try again after it finishes (or --force).")
        return 2

    t0 = time.time()
    sandbox = tempfile.mkdtemp(prefix="bs_practice_")
    log("Practice turn (%s arena)" % a.arena)
    log("  copy folder : %s" % sandbox)
    log("  real league : turn %s, state '%s'  (read-only snapshot)" % (real_cfg.get("current_turn"), real_cfg.get("turn_state")))
    before = manifest(os.path.join(REAL_ROOT, "saves"))

    try:
        ncode = copy_code(sandbox)
        patched, remaining = patch_hardcoded_paths(sandbox)
        nfiles, nbytes = copy_saves(sandbox, a.history)
        log("  built copy  : %d code files, %d save files (%.0f MB)" % (ncode, nfiles, nbytes / 1048576.0))
        if patched:
            log("  re-pointed to the copy: %s" % ", ".join(patched))
        if remaining:
            log("  note: real path still named in %d file(s) (tripwire will catch any use): %s" % (len(remaining), ", ".join(remaining[:8])))

        prep = os.path.abspath(a.prep) if a.prep != "-" else "-"
        if prep != "-":
            # The tripwire blocks reading anything in the real project folder, so the scenario file is
            # copied into the throwaway copy and run from there.
            staged = os.path.join(sandbox, "_prep_scenario.py")
            shutil.copyfile(prep, staged)
            prep = staged
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1",
                   BS_SAVES_DIR=os.path.join(sandbox, "saves"), BS_ENGINE_DIR=sandbox)
        cmd = [sys.executable, "-X", "utf8", os.path.join(HERE, "sandbox_runner.py"), sandbox, REAL_ROOT,
               PASSWORD, a.arena, prep]
        log("  running the turn ... (this takes about as long as a real turn)")
        t1 = time.time()
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=a.timeout, cwd=sandbox, env=env)
            out, err, rc = r.stdout, r.stderr, r.returncode
        except subprocess.TimeoutExpired as exc:
            out, err, rc = (exc.stdout or ""), (exc.stderr or ""), -999
            if isinstance(out, bytes):
                out = out.decode("utf-8", "replace")
            if isinstance(err, bytes):
                err = err.decode("utf-8", "replace")
        elapsed = time.time() - t1

        res = {}
        for line in out.splitlines():
            if line.startswith(MARK):
                try:
                    res = json.loads(line[len(MARK):])
                except Exception:
                    pass
        full_log = out + "\n" + err
        lines, counts = summarise_log(full_log)
        with open(os.path.join(sandbox, "practice_log.txt"), "w", encoding="utf-8") as fh:
            fh.write(full_log)

        vpath = os.path.join(sandbox, "_violations.log")
        violations = []
        if os.path.exists(vpath):
            with open(vpath, encoding="utf-8", errors="replace") as fh:
                violations = [l.strip() for l in fh if l.strip()]

        after = manifest(os.path.join(REAL_ROOT, "saves"))
        changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))

        base = os.path.join(sandbox, "saves", "league" if a.arena == "normal" else a.arena)
        tnum = res.get("turn_before")
        tdir = os.path.join(base, "turn_%04d" % tnum) if tnum else None
        results = len([f for f in os.listdir(tdir) if f.startswith("result_")]) if tdir and os.path.isdir(tdir) else 0

        log("")
        log("=" * 70)
        log("PRACTICE TURN REPORT   (%.0f s run, %.0f s total)" % (elapsed, time.time() - t0))
        log("=" * 70)
        if res.get("ok"):
            log("Turn ran to completion: turn %s -> %s  (practice copy only)" % (res.get("turn_before"), res.get("turn_after")))
        else:
            log("TURN DID NOT COMPLETE.  exit code %s" % rc)
            if res.get("error"):
                log("  %s" % res["error"])
            if res.get("traceback"):
                log(res["traceback"])
            if isinstance(res.get("result"), dict) and res["result"].get("error"):
                log("  server said: %s" % res["result"]["error"])
            if not res:
                log("  (no result line; last output follows)\n" + full_log[-1500:])
        log("Result files written in the copy (%s): %d" % (os.path.basename(tdir) if tdir else "?", results))
        log("")
        log("Log scan (practice_log.txt):")
        for key, label in KEYS:
            log("  %-22s %d" % (label, counts[label]))
        interesting = [l for l in lines if any(k in l for k in ("[AUTO-REPLACE]", "[AUTOPILOT]", "[AUTO-RUN]", "Traceback", "WARNING", "SKIP"))]
        if interesting:
            log("")
            log("Notable lines (first 40):")
            for l in interesting[:40]:
                log("  " + l.strip()[:200])
        log("")
        log("Safety:")
        log("  tripwire violations in the practice run : %d" % len(violations))
        for v in violations[:10]:
            log("    ! " + v)
        log("  files in REAL saves that changed during the run : %d" % len(changed))
        if changed:
            log("    (the practice process was blocked from touching them - these are the live server/players;")
            log("     first few: %s)" % ", ".join(os.path.relpath(p, REAL_ROOT) for p in changed[:5]))
        verdict_ok = bool(res.get("ok")) and not violations
        log("")
        log("VERDICT: " + ("PASS - turn completed and the real league was never touched" if verdict_ok else
                           ("FAIL - tripwire fired (see above)" if violations else "FAIL - the turn did not complete")))

        report = os.path.join(HERE, "last_practice_report.txt")
        try:
            with open(report, "w", encoding="utf-8") as fh:
                fh.write("\n".join(l for l in full_log.splitlines()[-400:]))
            log("(last 400 log lines saved to %s)" % os.path.relpath(report, REAL_ROOT))
        except Exception:
            pass
        if a.keep:
            log("Copy kept at: %s" % sandbox)
        return 0 if verdict_ok else 1
    finally:
        if not a.keep:
            shutil.rmtree(sandbox, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
