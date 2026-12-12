"""Runs ONE practice turn inside a throwaway copy of the game.  (tests/ only - the live server never loads this.)

Started by tests/practice_turn.py as:  python sandbox_runner.py <sandbox> <real_root> <password> <arena> <prep|-> [--selftest]

Before any game code is imported it installs a TRIPWIRE (an audit hook) that makes it impossible for this
process to touch the real league:
  * any file/folder access at all under the real project folder           -> blocked + recorded
  * any write/delete/rename outside the sandbox folder or the temp folder  -> blocked + recorded
  * starting another program (only the copy's own rb_suggest.py helper is allowed), opening a browser,
    any network connection                                                  -> blocked + recorded
Game code often wraps work in try/except, so a blocked action could be swallowed. That is why every
violation is also written to <sandbox>/_violations.log; the parent run FAILS if that file is not empty.
"""
import json
import os
import sys
import tempfile
import traceback

MARK = "@@PRACTICE_RESULT@@"


def install_tripwire(sandbox, real_root):
    sandbox = os.path.normcase(os.path.abspath(sandbox))
    real_root = os.path.normcase(os.path.abspath(real_root))
    temp_root = os.path.normcase(os.path.abspath(tempfile.gettempdir()))
    vfd = os.open(os.path.join(sandbox, "_violations.log"), os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    busy = {"x": False}
    seen = set()

    def under(p, root):
        return p == root or p.startswith(root + os.sep)

    def norm(p):
        if isinstance(p, int) or p is None:
            return None
        try:
            p = os.fsdecode(os.fspath(p))
        except Exception:
            return None
        if not p:
            return None
        return os.path.normcase(os.path.abspath(p))

    def violation(event, detail):
        line = "%s %s" % (event, detail)
        if line not in seen:
            seen.add(line)
            try:
                os.write(vfd, (line + "\n").encode("utf-8", "replace"))
            except Exception:
                pass
        raise PermissionError("PRACTICE TRIPWIRE blocked: " + line)

    def check_path(event, raw, write):
        p = norm(raw)
        if p is None:
            return
        if under(p, real_root):
            violation(event, "touches the REAL project folder: " + p)
        if write and not (under(p, sandbox) or under(p, temp_root)):
            violation(event, "writes outside the sandbox: " + p)

    WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
    # event -> positions of path arguments that are modified
    MODIFY = {"os.remove": (0,), "os.rmdir": (0,), "os.mkdir": (0,), "os.chmod": (0,), "os.truncate": (0,),
              "os.utime": (0,), "os.rename": (0, 1), "os.link": (0, 1), "os.symlink": (0, 1),
              "shutil.copyfile": (1,), "shutil.copymode": (1,), "shutil.copystat": (1,),
              "shutil.copytree": (1,), "shutil.move": (0, 1), "shutil.rmtree": (0,)}
    READ = {"os.listdir", "os.scandir", "shutil.copyfile", "shutil.copytree", "glob.glob", "os.chdir"}
    FORBIDDEN = {"subprocess.Popen", "os.system", "os.startfile", "webbrowser.open", "socket.connect",
                 "socket.bind", "socket.getaddrinfo", "socket.gethostbyname", "urllib.Request"}

    helper = os.path.normcase(os.path.join(sandbox, "ManagerTools", "ReplacementBuilder", "rb_suggest.py"))
    py_exe = os.path.normcase(os.path.abspath(sys.executable))

    def allowed_helper(args):
        """The ONLY program a practice turn may start: the copy's own read-only Replacement Builder helper,
        run by this same Python (exactly how auto_replace.py starts it on the real server).
        On Windows Python reports the command as one text string, elsewhere as a list - accept both."""
        try:
            cmd = args[1]
            if isinstance(cmd, (list, tuple)):
                parts = [os.path.normcase(os.path.abspath(os.fsdecode(a))) for a in cmd[:2]]
                return len(parts) == 2 and parts[0] == py_exe and parts[1] == helper
            text = os.path.normcase(os.fsdecode(cmd)).lstrip()
            for exe in (py_exe, '"' + py_exe + '"'):
                if text.startswith(exe + " "):
                    rest = text[len(exe):].lstrip()
                    for h in (helper, '"' + helper + '"'):
                        if rest == h or rest.startswith(h + " "):
                            return True
            return False
        except Exception:
            return False

    def hook(event, args):
        if busy["x"]:
            return
        busy["x"] = True
        try:
            if event == "open":
                path, mode, flags = args[0], args[1], args[2]
                writing = False
                if isinstance(mode, str) and any(c in mode for c in "wax+"):
                    writing = True
                if isinstance(flags, int) and flags & WRITE_FLAGS:
                    writing = True
                check_path(event, path, writing)
            elif event in MODIFY:
                for i in MODIFY[event]:
                    if i < len(args):
                        check_path(event, args[i], True)
                if event in ("shutil.copyfile", "shutil.copytree") and args:
                    check_path(event, args[0], False)
            elif event in READ:
                if args:
                    check_path(event, args[0], False)
            elif event == "subprocess.Popen" and allowed_helper(args):
                return
            elif event.startswith(("os.exec", "os.spawn", "os.posix_spawn")) or event in FORBIDDEN:
                violation(event, "not allowed in a practice turn: %r" % (args[:2],))
        finally:
            busy["x"] = False

    sys.addaudithook(hook)


def selftest(sandbox, real_root):
    """Prove the tripwire blocks what it should and allows what it should."""
    results = []

    def attempt(name, fn, should_block):
        try:
            fn()
            blocked = False
        except PermissionError:
            blocked = True
        except Exception:
            blocked = False
        results.append((name, should_block, blocked))

    target = os.path.join(real_root, "_tripwire_selftest.tmp")
    attempt("write a file in the REAL project folder", lambda: open(target, "w").write("x"), True)
    attempt("read the real saves folder", lambda: os.listdir(os.path.join(real_root, "saves")), True)
    # Deliberately a file that does not exist: if the tripwire works this raises PermissionError (blocked);
    # if it did not, it would raise FileNotFoundError (counted as "not blocked"). Nothing real can ever be deleted.
    attempt("delete a file in the real project folder", lambda: os.remove(os.path.join(real_root, "_tripwire_nonexistent.tmp")), True)
    attempt("write a file outside sandbox/temp", lambda: open(os.path.join(os.path.expanduser("~"), "_tripwire_selftest.tmp"), "w").write("x"), True)
    attempt("start another program", lambda: __import__("subprocess").Popen(["cmd", "/c", "echo", "x"]), True)
    attempt("start the REAL project's helper script", lambda: __import__("subprocess").Popen(
        [sys.executable, os.path.join(real_root, "ManagerTools", "ReplacementBuilder", "rb_suggest.py"), "--help"]), True)
    attempt("open a network connection", lambda: __import__("socket").create_connection(("127.0.0.1", 9), 1), True)
    p = os.path.join(sandbox, "ok.txt")

    def ok_write():
        with open(p, "w") as fh:
            fh.write("ok")
        os.remove(p)
    attempt("write/delete inside the sandbox (must be ALLOWED)", ok_write, False)
    attempt("read a Python standard-library file (must be ALLOWED)", lambda: open(os.__file__).read(10), False)
    return results


def main():
    sandbox, real_root, pw, arena, prep = sys.argv[1:6]
    sandbox = os.path.abspath(sandbox)
    install_tripwire(sandbox, real_root)

    if "--selftest" in sys.argv:
        res = selftest(sandbox, real_root)
        bad = [r for r in res if r[1] != r[2]]
        print(MARK + json.dumps({"selftest": [[n, sb, b] for n, sb, b in res], "ok": not bad}))
        return 0 if not bad else 1

    os.chdir(sandbox)
    sys.path.insert(0, sandbox)
    out = {"ok": False}
    try:
        import league_server as ls
        if os.path.normcase(os.path.abspath(ls.BASE_DIR)) != os.path.normcase(sandbox):
            raise RuntimeError("league_server is not running from the sandbox: " + ls.BASE_DIR)

        cfg = ls._load_config()
        out["turn_before"] = cfg.get("current_turn")
        cfg["host_password_salt"] = "practice"
        cfg["host_password_hash"] = ls._hash_pw(pw, "practice")
        cfg["cloud_backup_enabled"] = False
        cfg["github_push_enabled"] = False
        cfg["schedule_enabled"] = False
        ls._save_config(cfg)

        if prep and prep != "-":
            import importlib.util
            spec = importlib.util.spec_from_file_location("practice_prep", prep)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.prepare(sandbox, ls)

        if arena == "normal":
            res = ls._run_turn(pw)
        else:
            res = ls._run_immortal_turn(arena, pw)
        out["result"] = res if isinstance(res, dict) else {"raw": repr(res)[:300]}
        out["ok"] = bool(isinstance(res, dict) and res.get("success", True) is not False)
        out["turn_after"] = ls._load_config().get("current_turn")
    except BaseException as exc:  # noqa
        out["error"] = "%s: %s" % (type(exc).__name__, exc)
        out["traceback"] = traceback.format_exc()[-3000:]
    print(MARK + json.dumps(out, default=str))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
