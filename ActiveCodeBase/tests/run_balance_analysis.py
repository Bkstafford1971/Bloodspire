"""Run tools/weapon_balance_analysis.py SAFELY and keep just the report.

    python tests/run_balance_analysis.py                       # 100 fights per weapon, seed 1234 (a few minutes)
    python tests/run_balance_analysis.py --fights 20           # quick look
    python tests/run_balance_analysis.py --category Swords     # one weapon category
    python tests/run_balance_analysis.py --seed 99

Why a wrapper: the tool saves its report to <game folder>/saves/admin_logs/simulations, i.e. inside the real saves.
This wrapper runs it in a throwaway copy of the game code (same tripwire as tests/practice_turn.py - nothing in the real
project can be read or written, no network, no other programs) and copies only the finished report to
tests/balance_reports/.  The real saves are never touched.  Same --seed = same numbers, so runs can be compared.
"""
import argparse
import datetime as dt
import glob
import os
import runpy
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REAL_ROOT = os.path.dirname(HERE)


def inner(sandbox, real_root, tool_args):
    sys.path.insert(0, HERE)
    import sandbox_runner
    sandbox_runner.install_tripwire(sandbox, real_root)
    os.chdir(sandbox)
    sys.path.insert(0, sandbox)
    tool = os.path.join(sandbox, "tools", "weapon_balance_analysis.py")
    sys.argv = [tool] + tool_args
    runpy.run_path(tool, run_name="__main__")
    return 0


def main():
    if len(sys.argv) > 3 and sys.argv[1] == "--inner":
        return inner(sys.argv[2], sys.argv[3], sys.argv[4:])

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fights", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument("--category", default=None)
    a = ap.parse_args()

    sandbox = tempfile.mkdtemp(prefix="bs_balance_")
    try:
        for name in os.listdir(REAL_ROOT):
            src = os.path.join(REAL_ROOT, name)
            if os.path.isfile(src) and (name.endswith(".py") or name == "game_data.json"):
                shutil.copy2(src, os.path.join(sandbox, name))
        os.makedirs(os.path.join(sandbox, "tools"))
        shutil.copy2(os.path.join(REAL_ROOT, "tools", "weapon_balance_analysis.py"), os.path.join(sandbox, "tools"))
        targs = ["--fights", str(a.fights), "--seed", str(a.seed)] + (["--category", a.category] if a.category else [])
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, "-X", "utf8", os.path.join(HERE, "run_balance_analysis.py"),
                            "--inner", sandbox, REAL_ROOT] + targs,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, cwd=sandbox)
        print(r.stdout)
        if r.returncode != 0:
            print("The analysis did not finish.\n" + r.stderr[-1500:])
            return 1
        reports = sorted(glob.glob(os.path.join(sandbox, "saves", "admin_logs", "simulations", "weapon_balance_*.txt")))
        if not reports:
            print("No report was produced.")
            return 1
        out_dir = os.path.join(HERE, "balance_reports")
        os.makedirs(out_dir, exist_ok=True)
        dest = os.path.join(out_dir, "weapon_balance_seed%d_f%d%s_%s.txt" % (
            a.seed, a.fights, ("_" + a.category.lower()) if a.category else "", dt.datetime.now().strftime("%Y%m%d_%H%M%S")))
        shutil.copy2(reports[-1], dest)
        print("Report kept: " + os.path.relpath(dest, REAL_ROOT))
        return 0
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
