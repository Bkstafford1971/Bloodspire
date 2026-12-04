"""
backup_saves.py - incremental, compressed backup of the Bloodspire save data to a cloud-synced
folder (OneDrive, Google Drive, ...). Standard library only.

How it works
  * MIRROR: every file under the saves folder is stored once, gzip-compressed, as
    <destination>/<server_name>/mirror/<path>.gz. A manifest (path, size, mtime, sha256) records what
    is already backed up, so each run copies only files that are new or changed. When a turn runs, its
    result files land in the turn folder that already holds the uploads, and only they are sent.
    Files deleted from the game are never deleted from the backup.
  * SNAPSHOTS: after a turn, the state files that change every turn (everything except the older
    per-turn folders and the logs), plus that turn's own folder (its uploads and results), are zipped
    to snapshots/after_turn_NNNN.zip. That is the restore point for the turn, and it keeps the
    original results even if the turn is later re-run.
  * Never harms the game: run_backup() catches everything and logs to backup_log.txt (next to this
    script). A lock file stops two backups running at once.

Usage (from the game folder)
  python backup_saves.py                 back up now (new / changed files only)
  python backup_saves.py --dry-run       show what would be copied and the sizes; writes nothing
  python backup_saves.py --turn 75       also write the snapshot "after_turn_0075"
  python backup_saves.py --verify        re-hash the backup against its manifest
  python backup_saves.py --restore DIR [--at-turn N]
                                         rebuild the saves into an EMPTY folder DIR (optionally
                                         overlaying snapshot N on top)

Settings: backup_config.json next to this script
  {"server_name": "test", "source": "saves", "destination": "~/OneDrive/BloodspireBackup"}
  server_name is required: it picks the sub-folder, so test and prod can never mix.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import shutil
import sys
import re
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "backup_config.json")
LOG_PATH = os.path.join(HERE, "backup_log.txt")

# Never backed up: caches, temp files, and our own log.
EXCLUDE_DIRS = {"__pycache__"}
EXCLUDE_SUFFIXES = (".tmp", ".lock", ".pyc")
# Not part of the per-turn snapshot (large, append-only, or already safe in the mirror).
SNAPSHOT_SKIP_PREFIXES = ("league/turn_", "admin_logs/", "server_logs/", "league/activity_logs/",
                          "league/newsletters/", "league/reports/")
LOCK_STALE_SECONDS = 2 * 3600
# Records the game keeps in its own folder rather than in saves/.
DEFAULT_EXTRA_FILES = ["manager_records.json", "team_records.json"]
EXTRA_PREFIX = "__root__/"
# Folders a live restore leaves alone: the running server keeps its log file in here open (Windows will
# not move a folder holding an open file), and old logs are not worth rolling back anyway.
LIVE_ONLY_DIRS = ("server_logs/",)


# --------------------------------------------------------------------------- helpers
def _log(msg: str) -> None:
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    print(line)


def load_config(path: str = CONFIG_PATH) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    name = str(cfg.get("server_name", "")).strip()
    if not name or any(c in name for c in '\\/:*?"<>|'):
        raise ValueError("backup_config.json needs a plain 'server_name' (e.g. test or prod)")
    src = cfg.get("source", "saves")
    src = os.path.expanduser(src)
    if not os.path.isabs(src):
        src = os.path.join(HERE, src)
    dest = os.path.expanduser(cfg.get("destination", ""))
    if not dest:
        raise ValueError("backup_config.json needs a 'destination'")
    # Files that live next to the game scripts instead of inside saves/. Backed up under "__root__/".
    extras = cfg.get("extra_files", DEFAULT_EXTRA_FILES)
    extra_abs = [os.path.normpath(e if os.path.isabs(e) else os.path.join(HERE, e)) for e in extras]
    return {"server_name": name, "source": os.path.normpath(src), "destination": os.path.normpath(dest),
            "extra_files": extra_abs}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _iter_files(source: str):
    """Yield (relative path with forward slashes, absolute path) for every file to back up."""
    for root, dirs, files in os.walk(source):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
        for name in files:
            if name.endswith(EXCLUDE_SUFFIXES):
                continue
            ap = os.path.join(root, name)
            rel = os.path.relpath(ap, source).replace(os.sep, "/")
            yield rel, ap


def _iter_all(source: str, extras=()):
    """Everything in saves/, plus the extra files that live outside it (when they exist)."""
    yield from _iter_files(source)
    for ap in extras:
        if os.path.isfile(ap):
            yield EXTRA_PREFIX + os.path.basename(ap), ap


def _load_manifest(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except Exception:
        # A damaged manifest must not silently trigger a wrong "nothing to do": keep the bad copy.
        shutil.copy2(path, path + ".damaged-" + time.strftime("%Y%m%d%H%M%S"))
        return {}


def _write_atomic(path: str, data: bytes) -> None:
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


class _Lock:
    def __init__(self, path: str):
        self.path = path
        self.held = False

    def __enter__(self):
        try:
            if os.path.exists(self.path) and time.time() - os.path.getmtime(self.path) > LOCK_STALE_SECONDS:
                os.remove(self.path)
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            self.held = True
        except FileExistsError:
            self.held = False
        return self

    def __exit__(self, *a):
        if self.held:
            try:
                os.remove(self.path)
            except OSError:
                pass


class _NoLock:
    held = True

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def _fmt(n: float) -> str:
    return "%.1f MB" % (n / 1e6)


# --------------------------------------------------------------------------- backup
def run_backup(cfg: dict | None = None, dry_run: bool = False, snapshot_turn: int | None = None) -> dict:
    """Back up now. Returns a summary dict; never raises."""
    summary = {"ok": False, "copied": 0, "bytes_raw": 0, "bytes_stored": 0, "skipped": 0,
               "failed": 0, "snapshot": None, "error": ""}
    try:
        cfg = cfg or load_config()
        source = cfg["source"]
        if not os.path.isdir(source):
            raise FileNotFoundError("saves folder not found: " + source)
        dest_base = cfg["destination"]
        if not os.path.isdir(dest_base):
            # Do not invent a cloud folder: a missing one usually means the sync app is not set up.
            parent = os.path.dirname(dest_base.rstrip("\\/"))
            if not dry_run and not os.path.isdir(parent):
                raise FileNotFoundError("destination folder not found: " + dest_base)
        root = os.path.join(dest_base, cfg["server_name"])
        mirror = os.path.join(root, "mirror")
        manifest_path = os.path.join(root, "manifest.json")
        if not dry_run:
            os.makedirs(mirror, exist_ok=True)
            os.makedirs(os.path.join(root, "snapshots"), exist_ok=True)

        # a dry run writes nothing, not even a lock file
        with (_NoLock() if dry_run else _Lock(os.path.join(root, ".backup.lock"))) as lock:
            if not dry_run and not lock.held:
                summary["error"] = "another backup is already running"
                _log("backup skipped: " + summary["error"])
                return summary

            manifest = _load_manifest(manifest_path)
            started_ns = time.time_ns()
            todo = []
            total_raw = 0
            for rel, ap in _iter_all(source, cfg.get("extra_files", ())):
                try:
                    st = os.stat(ap)
                except OSError:
                    continue
                total_raw += st.st_size
                m = manifest.get(rel)
                if m and m.get("size") == st.st_size and m.get("mtime") == st.st_mtime_ns:
                    summary["skipped"] += 1
                    continue
                todo.append((rel, ap, st))

            if dry_run:
                raw = sum(t[2].st_size for t in todo)
                _log("DRY RUN: %d files to copy (%s raw), %d already backed up. Saves folder total: %s"
                     % (len(todo), _fmt(raw), summary["skipped"], _fmt(total_raw)))
                summary.update(ok=True, copied=len(todo), bytes_raw=raw)
                return summary

            for rel, ap, st in todo:
                try:
                    with open(ap, "rb") as f:
                        data = f.read()
                    sha = _sha256_bytes(data)
                    old = manifest.get(rel)
                    if old and old.get("sha256") == sha:
                        manifest[rel] = dict(old, size=st.st_size, mtime=st.st_mtime_ns)  # touched only
                        summary["skipped"] += 1
                        continue
                    out = os.path.join(mirror, *rel.split("/")) + ".gz"
                    os.makedirs(os.path.dirname(out), exist_ok=True)
                    blob = gzip.compress(data, compresslevel=6, mtime=0)
                    _write_atomic(out, blob)
                    manifest[rel] = {"size": st.st_size, "mtime": st.st_mtime_ns, "sha256": sha,
                                     "stored": len(blob), "backed_up": time.strftime("%Y-%m-%d %H:%M:%S")}
                    summary["copied"] += 1
                    summary["bytes_raw"] += st.st_size
                    summary["bytes_stored"] += len(blob)
                except Exception as e:                      # one bad file must not stop the rest
                    summary["failed"] += 1
                    _log("  FAILED %s: %s" % (rel, e))
            _write_atomic(manifest_path, json.dumps(manifest, indent=0).encode("utf-8"))

            # Coverage check: every file that exists now must be in the backup with its current size, and
            # the files kept outside saves/ must match by content. Anything else is reported, not ignored.
            missing = []
            for rel, ap in _iter_all(source, cfg.get("extra_files", ())):
                try:
                    st = os.stat(ap)
                except OSError:
                    continue
                m = manifest.get(rel)
                if st.st_mtime_ns >= started_ns and not rel.startswith(EXTRA_PREFIX):
                    continue            # changed while we were copying (a live log): the next run takes it
                if not m or m.get("size") != st.st_size:
                    missing.append(rel)
                elif rel.startswith(EXTRA_PREFIX):
                    with open(ap, "rb") as f:
                        if _sha256_bytes(f.read()) != m.get("sha256"):
                            missing.append(rel)
            if missing:
                summary["failed"] += len(missing)
                _log("  WARNING: %d file(s) are NOT correctly backed up: %s%s"
                     % (len(missing), ", ".join(missing[:5]), " ..." if len(missing) > 5 else ""))
            summary["extras_ok"] = sum(1 for e in cfg.get("extra_files", ()) if os.path.isfile(e))                 - sum(1 for r in missing if r.startswith(EXTRA_PREFIX))

            if snapshot_turn is not None:
                summary["snapshot"] = _write_snapshot(source, root, int(snapshot_turn), cfg.get("extra_files", ()))

            summary["ok"] = summary["failed"] == 0
            _log("backup %s: %d copied (%s raw, %s stored), %d unchanged, %d failed%s"
                 % ("done" if summary["ok"] else "finished with errors", summary["copied"],
                    _fmt(summary["bytes_raw"]), _fmt(summary["bytes_stored"]), summary["skipped"],
                    summary["failed"], (", snapshot " + summary["snapshot"]) if summary["snapshot"] else "")
                 + ", record files %d/%d" % (summary.get("extras_ok", 0), len(cfg.get("extra_files", ()))))
    except Exception as e:
        summary["error"] = str(e)
        _log("backup FAILED: %s" % e)
    return summary


def _write_snapshot(source: str, root: str, turn: int, extras=()) -> str:
    name = "after_turn_%04d.zip" % turn
    path = os.path.join(root, "snapshots", name)
    tmp = path + ".part"
    own_turn = "league/turn_%04d/" % turn      # this turn's uploads and results travel with its snapshot
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for rel, ap in _iter_all(source, extras):
            if not rel.startswith(own_turn) and any(rel.startswith(p) for p in SNAPSHOT_SKIP_PREFIXES):
                continue
            try:
                z.write(ap, rel)
            except OSError:
                pass
    os.replace(tmp, path)
    return name


# --------------------------------------------------------------------------- verify / restore
def verify(cfg: dict | None = None, fix: bool = False) -> int:
    """Check every backed-up file. With fix=True, forget damaged/missing ones and re-copy them from
    the live saves folder (possible only while the source file still has the same content)."""
    cfg = cfg or load_config()
    root = os.path.join(cfg["destination"], cfg["server_name"])
    manifest_path = os.path.join(root, "manifest.json")
    manifest = _load_manifest(manifest_path)
    bad = missing = 0
    broken = []
    for rel, m in manifest.items():
        p = os.path.join(root, "mirror", *rel.split("/")) + ".gz"
        if not os.path.exists(p):
            missing += 1
            broken.append(rel)
            _log("MISSING " + rel)
            continue
        try:
            with gzip.open(p, "rb") as f:
                ok = _sha256_bytes(f.read()) == m["sha256"]
        except Exception:
            ok = False
        if not ok:
            bad += 1
            broken.append(rel)
            _log("CORRUPT " + rel)
    _log("verify: %d files checked, %d missing, %d corrupt" % (len(manifest), missing, bad))
    if fix and broken:
        for rel in broken:
            manifest.pop(rel, None)
        _write_atomic(manifest_path, json.dumps(manifest, indent=0).encode("utf-8"))
        res = run_backup(cfg)
        # Anything still absent from the manifest no longer exists in the live saves: it cannot be fixed.
        left = [r for r in broken if r not in _load_manifest(manifest_path)]
        _log("repair: %d of %d damaged files re-copied%s"
             % (len(broken) - len(left), len(broken), "; %d could not be repaired (source changed or gone)" % len(left) if left else ""))
        return len(left)
    return missing + bad


_TURN_RE = re.compile(r"^league/turn_(\d+)/")


def snapshot_turns(cfg: dict | None = None) -> list:
    """Turn numbers that have a restore-point snapshot, newest first."""
    cfg = cfg or load_config()
    d = os.path.join(cfg["destination"], cfg["server_name"], "snapshots")
    out = []
    try:
        for n in os.listdir(d):
            m = re.match(r"^after_turn_(\d+)\.zip$", n)
            if m:
                out.append(int(m.group(1)))
    except OSError:
        pass
    return sorted(out, reverse=True)


def _restore_files(saves_out: str, extras_out: str, cfg: dict, at_turn: int | None, progress=None,
                   skip=()) -> int:
    """Write the backed-up files out: saves files into saves_out, the __root__ files into extras_out.
    With at_turn, turn folders newer than that turn are left out and the snapshot is laid over the top.
    Returns 0 on success, 2 when a backup file is damaged or missing."""
    root = os.path.join(cfg["destination"], cfg["server_name"])
    manifest = _load_manifest(os.path.join(root, "manifest.json"))
    items = list(manifest.items())
    for k, (rel, m) in enumerate(items):
        if skip and rel.startswith(skip):
            continue
        if at_turn is not None:
            t = _TURN_RE.match(rel)
            if t and int(t.group(1)) > at_turn:
                continue
        src = os.path.join(root, "mirror", *rel.split("/")) + ".gz"
        if rel.startswith(EXTRA_PREFIX):
            dst = os.path.join(extras_out, rel[len(EXTRA_PREFIX):])
        else:
            dst = os.path.join(saves_out, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        try:
            with gzip.open(src, "rb") as f:
                data = f.read()
            if _sha256_bytes(data) != m["sha256"]:
                raise ValueError("checksum mismatch")
        except Exception as e:
            _log("restore stopped: backup file for %s is damaged or missing (%s). "
                 "Run  python backup_saves.py --verify --fix  first." % (rel, e))
            return 2
        with open(dst, "wb") as out:
            out.write(data)
        if progress and k % 200 == 0:
            progress("Restoring files %d of %d" % (k, len(items)))
    if at_turn is not None:
        snap = os.path.join(root, "snapshots", "after_turn_%04d.zip" % at_turn)
        with zipfile.ZipFile(snap) as z:
            for name in z.namelist():
                if name.startswith(EXTRA_PREFIX):
                    z.extract(name, os.path.join(extras_out, "_x"))
                    os.replace(os.path.join(extras_out, "_x", name), os.path.join(extras_out, name[len(EXTRA_PREFIX):]))
                else:
                    z.extract(name, saves_out)
            shutil.rmtree(os.path.join(extras_out, "_x"), ignore_errors=True)
        _log("restore: snapshot after turn %d applied over the mirror" % at_turn)
    return 0


def restore(target: str, cfg: dict | None = None, at_turn: int | None = None) -> int:
    """Command-line restore into a new, empty folder (saves files there; the __root__ files in a
    __root__ subfolder)."""
    cfg = cfg or load_config()
    if os.path.exists(target) and os.listdir(target):
        _log("restore refused: %s is not empty. Restore into a new, empty folder." % target)
        return 1
    rc = _restore_files(target, os.path.join(target, "__root__"), cfg, at_turn)
    if rc == 0:
        _log("restore: files written to %s" % target)
    return rc


def restore_live(game_dir: str, saves_dir: str, cfg: dict | None = None, at_turn: int | None = None,
                 progress=None) -> dict:
    """Restore into the LIVE game from the admin panel. The caller must already have checked the
    password and that no turn is running. Nothing live is touched until every file has been restored
    and checked in a staging folder. Then the current saves and records are MOVED (not deleted) into
    a 'saves_before_restore_<time>' folder and the staged copy takes their place. If a move fails
    the swap is undone and the live saves are left as they were."""
    res = {"ok": False, "error": "", "kept_as": ""}
    progress = progress or (lambda m: None)
    try:
        cfg = cfg or load_config()
        root = os.path.join(cfg["destination"], cfg["server_name"])
        if at_turn is not None and not os.path.exists(
                os.path.join(root, "snapshots", "after_turn_%04d.zip" % at_turn)):
            raise ValueError("no restore point for turn %s" % at_turn)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        while os.path.exists(os.path.join(game_dir, "saves_before_restore_" + stamp)):
            stamp += "b"
        # enough room for a second copy of the saves?
        try:
            need = sum(os.path.getsize(ap) for _, ap in _iter_files(saves_dir)) * 1.2
            free = shutil.disk_usage(game_dir).free
            if free < need:
                raise OSError("not enough free disk space for the restore (%.1f GB needed, %.1f GB free)"
                              % (need / 1e9, free / 1e9))
        except OSError as e:
            if "free disk space" in str(e):
                raise
        with _Lock(os.path.join(root, ".backup.lock")) as lock:
            if not lock.held:
                raise RuntimeError("a backup is running right now - try again in a few minutes")
            stage = os.path.join(game_dir, "_restore_staging_" + stamp)
            st_saves, st_extra = os.path.join(stage, "saves"), os.path.join(stage, "extras")
            os.makedirs(st_saves)
            os.makedirs(st_extra)
            progress("Restoring files into a staging folder...")
            rc = _restore_files(st_saves, st_extra, cfg, at_turn, progress, skip=LIVE_ONLY_DIRS)
            if rc != 0:
                shutil.rmtree(stage, ignore_errors=True)
                raise RuntimeError("a backup file is damaged or missing; nothing was changed. "
                                   "Run  python backup_saves.py --verify --fix  and try again")
            if not os.path.isfile(os.path.join(st_saves, "league", "config.json")):
                shutil.rmtree(stage, ignore_errors=True)
                raise RuntimeError("the backup has no league/config.json; nothing was changed")
            progress("Swapping in the restored saves...")
            keep = os.path.join(game_dir, "saves_before_restore_" + stamp)
            os.makedirs(keep)
            moved = []       # (from, to) pairs, to undo on failure
            try:
                os.makedirs(os.path.join(keep, "saves"))
                skipnames = {d.rstrip("/") for d in LIVE_ONLY_DIRS}
                for name in os.listdir(saves_dir):          # move the old contents aside, item by item
                    if name in skipnames:
                        continue
                    os.rename(os.path.join(saves_dir, name), os.path.join(keep, "saves", name))
                    moved.append((os.path.join(saves_dir, name), os.path.join(keep, "saves", name)))
                for name in os.listdir(st_saves):           # then move the restored contents in
                    os.rename(os.path.join(st_saves, name), os.path.join(saves_dir, name))
                    moved.append((os.path.join(st_saves, name), os.path.join(saves_dir, name)))
                os.makedirs(os.path.join(keep, "extras"), exist_ok=True)
                for name in os.listdir(st_extra):
                    live = os.path.join(game_dir, name)
                    if os.path.exists(live):
                        os.rename(live, os.path.join(keep, "extras", name))
                        moved.append((live, os.path.join(keep, "extras", name)))
                    os.rename(os.path.join(st_extra, name), live)
                    moved.append((os.path.join(st_extra, name), live))
            except OSError as e:
                for a, b in reversed(moved):       # undo, newest move first
                    try:
                        os.rename(b, a)
                    except OSError:
                        pass
                shutil.rmtree(stage, ignore_errors=True)
                shutil.rmtree(keep, ignore_errors=True)     # holds only what was moved back
                raise RuntimeError("could not swap the folders (%s). Close any window or program that has "
                                   "the saves folder open and try again. Nothing was changed." % e)
            shutil.rmtree(stage, ignore_errors=True)
            res.update(ok=True, kept_as=os.path.basename(keep))
            _log("RESTORE DONE: live saves replaced from backup%s. Old saves kept in %s"
                 % ("" if at_turn is None else " (state after turn %d)" % at_turn, keep))
    except Exception as e:
        res["error"] = str(e)
        _log("restore FAILED: %s" % e)
    return res


def last_log_lines(n: int = 6) -> list:
    try:
        with open(LOG_PATH, "r", encoding="utf-8") as f:
            return [l.rstrip("\n") for l in f.readlines()[-n:]]
    except OSError:
        return []


# --------------------------------------------------------------------------- command line
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Incremental cloud backup of the Bloodspire saves.")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--turn", type=int, default=None, help="also write the snapshot after this turn")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--fix", action="store_true", help="with --verify: re-copy damaged backup files")
    ap.add_argument("--restore", metavar="DIR")
    ap.add_argument("--at-turn", type=int, default=None)
    ap.add_argument("--config", default=CONFIG_PATH)
    a = ap.parse_args(argv)
    try:
        cfg = load_config(a.config)
    except Exception as e:
        _log("config error: %s" % e)
        return 2
    if a.verify:
        return 1 if verify(cfg, fix=a.fix) else 0
    if a.restore:
        return restore(a.restore, cfg, a.at_turn)
    res = run_backup(cfg, dry_run=a.dry_run, snapshot_turn=a.turn)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
