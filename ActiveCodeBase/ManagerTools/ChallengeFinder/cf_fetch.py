"""Fetch the server's utility data bundle (admin endpoint /api/admin/utility_bundle) and unpack it into a local
saves-style folder that Challenge Finder can read. Standard library only; no UI.

Safety rules
  - The host password is only sent in the request body and is never written to disk.
  - Only known folders are extracted (teams, elite, veteran, league, champion.json) and every path is checked
    so a hostile ZIP cannot write outside the target folder.
  - The new data is built in a staging folder and swapped in only when it is complete and valid, so a failed or
    partial download never damages the copy you already have. The previous copy is kept as <folder>.prev.
"""
import http.client
import json
import os
import shutil
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

import cf_core as core

ALLOWED_TOP = ("teams", "elite", "veteran", "league")
ALLOWED_FILES = ("champion.json", "UTILITY_MANIFEST.json")
MAX_BYTES = 400 * 1024 * 1024          # refuse anything absurdly large
MAX_FILES = 20000


class FetchError(Exception):
    """A problem worth showing to the user as plain text."""


def default_dest():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "server_data")


def normalize_url(url):
    u = (url or "").strip().rstrip("/")
    if not u:
        raise FetchError("Enter the server's web address first.")
    if "://" not in u:
        u = "https://" + u
    if not u.lower().startswith(("http://", "https://")):
        raise FetchError("The address must start with http:// or https://.")
    for tail in ("/admin", "/api"):
        if u.lower().endswith(tail):
            u = u[: -len(tail)]
    return u


def is_insecure(url):
    """True for plain http to anything other than this machine (the password would travel unencrypted)."""
    u = (url or "").lower()
    if not u.startswith("http://"):
        return False
    host = u[7:].split("/")[0].split(":")[0]
    return host not in ("localhost", "127.0.0.1", "::1", "[::1]")


def safe_member(name):
    """Normalised relative path for a ZIP member, or None if it is not allowed."""
    n = name.replace("\\", "/")
    if not n or n.startswith("/") or n.endswith("/") or "\0" in n or ":" in n.split("/")[0]:
        return None
    parts = n.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    if len(parts) == 1:
        return n if n in ALLOWED_FILES else None
    return n if parts[0] in ALLOWED_TOP else None


def _post(url, password, timeout, progress, cancel):
    body = json.dumps({"host_password": password}).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "User-Agent": "BloodspireChallengeFinder"})
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        resp = e
    except urllib.error.URLError as e:
        raise FetchError(f"Could not reach the server: {e.reason}")
    except (TimeoutError, OSError) as e:
        raise FetchError(f"Could not reach the server: {e}")
    return resp


def fetch_bundle(base_url, password, dest=None, progress=None, cancel=None, timeout=60, post=None):
    """Download and unpack the bundle. Returns {"turn": int, "dir": str, "fetched": str, "files": int, "bytes": int}.
    progress(text) is called with short status strings; cancel() may return True to stop."""
    say = progress or (lambda t: None)
    stop = cancel or (lambda: False)
    if not password:
        raise FetchError("Enter the host password.")
    url = normalize_url(base_url) + "/api/admin/utility_bundle"
    dest = os.path.abspath(dest or default_dest())
    parent = os.path.dirname(dest)
    os.makedirs(parent, exist_ok=True)

    tmp_zip = None
    stage = None
    try:
        say("Contacting the server...")
        resp = (post or _post)(url, password, timeout, say, stop)
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "zip" not in ctype:
            raw = resp.read(65536)
            try:
                msg = json.loads(raw.decode("utf-8", "replace")).get("error") or ""
            except Exception:
                msg = ""
            status = getattr(resp, "status", None) or getattr(resp, "code", 0)
            if status == 401:
                raise FetchError("The host password was not accepted.")
            raise FetchError(msg or f"The server did not return a data file (HTTP {status}). "
                                    "Check the web address and that the server has been restarted with the new version.")
        total = int(resp.headers.get("Content-Length") or 0)
        fd, tmp_zip = tempfile.mkstemp(prefix="bs_bundle_", suffix=".zip", dir=parent)
        got = 0
        with os.fdopen(fd, "wb") as out:
            while True:
                if stop():
                    raise FetchError("Cancelled.")
                try:
                    chunk = resp.read(65536)
                except (http.client.IncompleteRead, OSError) as e:
                    raise FetchError(f"The connection dropped during the download ({type(e).__name__}). Try again.")
                if not chunk:
                    break
                got += len(chunk)
                if got > MAX_BYTES:
                    raise FetchError("The download is larger than expected. Stopped.")
                out.write(chunk)
                say(f"Downloading... {got // 1024:,} KB" + (f" of {total // 1024:,} KB" if total else ""))
        if total and got != total:
            raise FetchError(f"The download was cut short ({got:,} of {total:,} bytes). Try again.")

        say("Checking the download...")
        try:
            zf = zipfile.ZipFile(tmp_zip)
        except zipfile.BadZipFile:
            raise FetchError("The download is not a valid ZIP file. Try again.")
        with zf:
            names = zf.namelist()
            if len(names) > MAX_FILES:
                raise FetchError("The bundle has too many files. Stopped.")
            if "UTILITY_MANIFEST.json" not in names:
                raise FetchError("This ZIP is not a Bloodspire utility bundle.")
            try:
                manifest = json.loads(zf.read("UTILITY_MANIFEST.json").decode("utf-8"))
            except Exception:
                raise FetchError("The bundle's manifest is unreadable.")
            if manifest.get("kind") != "bloodspire_utility_bundle":
                raise FetchError("This ZIP is not a Bloodspire utility bundle.")
            stage = tempfile.mkdtemp(prefix="bs_stage_", dir=parent)
            n = 0
            for info in zf.infolist():
                if info.is_dir():
                    continue
                rel = safe_member(info.filename)
                if rel is None:
                    raise FetchError(f"The bundle contains an unexpected path ({info.filename!r}). Nothing was installed.")
                target = os.path.join(stage, *rel.split("/"))
                if os.path.commonpath([os.path.realpath(target), os.path.realpath(stage)]) != os.path.realpath(stage):
                    raise FetchError("The bundle tried to write outside its folder. Nothing was installed.")
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                n += 1
                if n % 50 == 0:
                    say(f"Unpacking... {n} files")
        problem = core.validate_saves_dir(stage)
        if problem:
            raise FetchError("The bundle does not look like server data: " + problem)

        say("Installing...")
        stamp = {"turn": int(manifest.get("current_turn") or 0), "fetched": time.strftime("%Y-%m-%d %H:%M:%S"),
                 "server_generated": manifest.get("generated", ""), "files": n, "bytes": got,
                 "turns": manifest.get("turns", {})}
        with open(os.path.join(stage, "fetched.json"), "w", encoding="utf-8") as f:
            json.dump(stamp, f, indent=2)
        prev = dest + ".prev"
        if os.path.isdir(prev):
            shutil.rmtree(prev, ignore_errors=True)
        if os.path.isdir(dest):
            os.replace(dest, prev)
        try:
            os.replace(stage, dest)
        except OSError:
            if os.path.isdir(prev) and not os.path.isdir(dest):
                os.replace(prev, dest)          # put the old copy back
            raise
        stage = None
        stamp["dir"] = dest
        return stamp
    finally:
        if tmp_zip and os.path.exists(tmp_zip):
            try:
                os.remove(tmp_zip)
            except OSError:
                pass
        if stage and os.path.isdir(stage):
            shutil.rmtree(stage, ignore_errors=True)


def last_fetch(dest=None):
    """Contents of fetched.json for the folder, or None."""
    p = os.path.join(os.path.abspath(dest or default_dest()), "fetched.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None
