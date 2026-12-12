"""doctor_core.py - the brains of Player Doctor.  STRICTLY READ-ONLY.

Looks at one manager's account and teams in the server's saves folder and works out, with the same rules the server
uses, whether each team will play the next turn and what is wrong if it will not.  It never writes anything, imports no
game code, and never returns passwords, hashes, salts or e-mail addresses.

    diagnose(saves, manager_id, activity=None)  -> dict   (everything about one manager)
    overview(saves)                             -> list   (one short line per human manager, worst first)
    find_manager(saves, text)                   -> (id or None, [matches])
    render_text(diag)                           -> str    (the plain-text report)
    player_message(diag)                        -> str    (a friendly draft the host can paste to the player)

Levels used everywhere:  "bad" (a team will not play / account blocked), "warn" (look at this), "info" (fine, but
worth knowing), "ok".

This tool is for the league host.  It refuses to run unless the saves folder is the real server's (it has the manager
registry with login records), so a copy of the tools on a player's PC shows nothing.
"""
import datetime
import hashlib
import json
import os

AUTO_RUN_TURN_LIMIT = 3          # mirrors team.py (display only)
MAX_SOUL_DEATHS_DEFAULT = 2      # fallback if veteran/config.json cannot be read
LEVEL_ORDER = {"ok": 0, "info": 1, "warn": 2, "bad": 3}


# ------------------------------------------------------------------------------------------------ small helpers
def read_json(path, default=None):
    """Plain strict-JSON read.  Never raises."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def read_protected(path):
    """(data, status): status is 'ok', 'missing', 'unreadable' or 'tampered' - the same check the server makes
    (sha256 of the compact, key-sorted JSON must equal the sibling .checksum file)."""
    if not os.path.exists(path):
        return None, "missing"
    data = read_json(path)
    if data is None:
        return None, "unreadable"
    cs = os.path.splitext(path)[0] + ".checksum"
    try:
        with open(cs, "r", encoding="utf-8") as f:
            want = f.read().strip()
        got = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        return data, ("ok" if want == got else "tampered")
    except FileNotFoundError:
        return data, "ok"
    except Exception:
        return data, "unreadable"


def parse_ts(s):
    try:
        return datetime.datetime.strptime(str(s)[:19], "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def ver_tuple(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except Exception:
        return None


def is_active(w):
    """Mirror of team.active_warriors: a warrior who is there, not dead and not retired."""
    return isinstance(w, dict) and not w.get("is_dead") and not w.get("is_retired")


def worst(levels):
    best = "ok"
    for lv in levels:
        if LEVEL_ORDER.get(lv, 0) > LEVEL_ORDER[best]:
            best = lv
    return best


def league_dir(saves):
    return os.path.join(saves, "league")


def load_managers(saves):
    """The manager registry, or None.  Raises nothing."""
    m = read_json(os.path.join(league_dir(saves), "managers.json"))
    return m if isinstance(m, dict) else None


def is_server_saves(saves):
    """True only for the real server's saves: the registry exists and holds login records."""
    m = load_managers(saves)
    if not m:
        return False
    return any(isinstance(v, dict) and "password_hash" in v for v in m.values())


def human_managers(saves):
    m = load_managers(saves) or {}
    return {k: v for k, v in m.items() if not str(k).startswith("ai_") and isinstance(v, dict)}


def find_manager(saves, text):
    """Resolve typed text (id, exact name, or part of a name) to a human manager.  Returns (id or None, [ids])."""
    humans = human_managers(saves)
    q = (text or "").strip()
    if not q:
        return None, []
    if q in humans:
        return q, [q]
    hits = [k for k, m in humans.items() if q.lower() in str(m.get("manager_name", "")).lower()]
    exact = [k for k in hits if str(humans[k].get("manager_name", "")).lower() == q.lower()]
    if len(exact) == 1:
        return exact[0], hits
    if len(hits) == 1:
        return hits[0], hits
    return None, hits


def load_activity(saves, days=7):
    """{manager_id: [(datetime, event dict), ...]} for the last `days` days, read in one pass."""
    out = {}
    path = os.path.join(league_dir(saves), "activity_logs", "activity.jsonl")
    cutoff = datetime.datetime.now() - datetime.timedelta(days=days)
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"manager_id"' not in line:
                    continue
                try:
                    e = json.loads(line)
                except Exception:
                    continue
                t = parse_ts(e.get("timestamp"))
                if t and t >= cutoff:
                    out.setdefault(str(e.get("manager_id")), []).append((t, e))
    except OSError:
        pass
    return out


def _autopilot_view(saves):
    """(config or None, globally_active, auto_replace_active).  Strict JSON, like the server's loader."""
    apc = read_json(os.path.join(league_dir(saves), "autopilot.json"))
    if not isinstance(apc, dict):
        return None, False, False
    active = bool(apc.get("enabled")) and not bool(apc.get("dry_run", True))
    return apc, active, bool(apc.get("auto_replace", False)) and bool(apc.get("enabled"))


# ------------------------------------------------------------------------------------------------ the diagnosis
def real_arena(idx, team_id, w):
    """'elite', 'veteran', 'fallen' or None for a warrior flagged for an immortal arena in the regular team file."""
    key = (team_id, w.get("name"))
    if key in idx["fallen"]:
        return "fallen"
    if key in idx["elite"]:
        return "elite"
    if key in idx["veteran"]:
        return "veteran"
    return None


def spire_entries(idx, team_id, flagged, max_soul):
    """The team's Spire warriors, placed by where they really are (see load_spire_index)."""
    out, seen = [], set()
    try:
        tid = int(team_id)
    except (TypeError, ValueError):
        tid = team_id
    for (ktid, name), e in idx["fallen"].items():
        if ktid == tid and name not in seen:
            seen.add(name)
            out.append({"arena": "Soul Spire", "name": name, "state": "fallen", "alive": False, "deaths": None,
                        "lives_left": 0, "final_flag": True,
                        "note": "fell for good in turn %s (killed by %s)" % (e.get("turn", "?"), e.get("killed_by", "?"))})
    for arena, label in (("elite", "Elite Spire"), ("veteran", "Soul Spire")):
        for (ktid, name), w in idx[arena].items():
            if ktid != tid or name in seen:
                continue
            seen.add(name)
            if arena == "elite":
                out.append({"arena": label, "name": name, "state": "retired" if w.get("is_retired") else
                            ("dead" if w.get("is_dead") else "alive"), "alive": not w.get("is_dead")})
            else:
                sd = w.get("soul_spire_deaths", 0) or 0
                out.append({"arena": label, "name": name, "state": "retired" if w.get("is_retired") else
                            ("dead" if w.get("is_dead") else "alive"), "alive": not w.get("is_dead"),
                            "deaths": sd, "lives_left": max(0, max_soul - sd), "final_flag": bool(w.get("soul_spire_final_death"))})
    for w in flagged:        # flagged in the regular file but in neither arena folder yet
        if isinstance(w, dict) and w.get("current_arena") in ("veteran", "elite") and w.get("name") not in seen \
                and not w.get("is_dead") and not w.get("is_retired"):
            seen.add(w.get("name"))
            out.append({"arena": "Soul Spire" if w["current_arena"] == "veteran" else "Elite Spire", "name": w.get("name", "?"),
                        "state": "waiting", "alive": True, "deaths": None, "lives_left": None,
                        "note": "flagged for the arena but not in its team files yet (the server adds them before the Spire turn)"})
    return out


def spire_line(s):
    """One plain-English line for a Spire warrior entry from spire_entries()."""
    if s.get("state") in ("fallen", "waiting"):
        return "%s: %s - %s" % (s["arena"], s["name"], s.get("note", s["state"]))
    if s["arena"] == "Soul Spire":
        return "Soul Spire: %s - %s, %s death(s), %s life/lives left%s" % (
            s["name"], s.get("state", "alive"), s.get("deaths"), s.get("lives_left"),
            " (final-death flag set)" if s.get("final_flag") else "")
    return "Elite Spire: %s - %s" % (s["name"], s.get("state", "alive"))


def load_spire_index(saves):
    """Where each immortal-arena warrior REALLY is.  The arena folders are the truth: the copy in the regular team
    file keeps an old `current_arena` flag after a Soul Spire warrior graduates to the Elite Spire.
    Returns {"elite": {(team_id, name): warrior}, "veteran": {...}, "fallen": {(team_id, name): entry}}."""
    out = {"elite": {}, "veteran": {}, "fallen": {}}
    for arena in ("elite", "veteran"):
        tdir = os.path.join(saves, arena, "teams")
        try:
            names = os.listdir(tdir)
        except OSError:
            continue
        for fn in names:
            if not (fn.startswith("team_") and fn.endswith(".json") and fn[5:-5].isdigit()):
                continue
            td = read_json(os.path.join(tdir, fn))
            if not isinstance(td, dict):
                continue
            tid = td.get("team_id", int(fn[5:-5]))
            for sec in ("warriors", "archived_warriors"):
                for w in td.get(sec) or []:
                    if isinstance(w, dict) and w.get("name"):
                        out[arena][(tid, w["name"])] = w
    fallen = read_json(os.path.join(saves, "veteran", "fallen_warriors.json"), []) or []
    for e in fallen if isinstance(fallen, list) else []:
        if isinstance(e, dict):
            out["fallen"][(e.get("team_id"), e.get("name"))] = e
    return out


def diagnose(saves, mid, activity=None, days=7, spire=None):
    """Everything about one manager, as plain data (see the keys used in render_text)."""
    mid = str(mid)
    managers = human_managers(saves)
    m = managers.get(mid)
    if m is None:
        return {"error": "No human manager with id %s." % mid}
    cfg = read_json(os.path.join(league_dir(saves), "config.json"), {}) or {}
    cur = cfg.get("current_turn")
    state = cfg.get("turn_state")
    last_done = (cur - 1) if isinstance(cur, int) else None
    now = datetime.datetime.now()
    findings = []        # {"level","text","fix"}

    def finding(level, text, fix="", player=""):
        findings.append({"level": level, "text": text, "fix": fix, "player": player or text})

    d = {"manager_id": mid, "name": m.get("manager_name", "?"), "turn": cur, "turn_state": state,
         "last_done": last_done, "made_at": now.strftime("%Y-%m-%d %H:%M")}

    # ---- account
    lu = parse_ts(m.get("last_upload_timestamp"))
    cv = (read_json(os.path.join(league_dir(saves), "client_versions.json"), {}) or {}).get(mid, {})
    minv = cfg.get("min_client_version")
    acct = {"registered": m.get("registered_at"), "last_upload": m.get("last_upload_timestamp"),
            "days_since_upload": round((now - lu).total_seconds() / 86400.0, 1) if lu else None,
            "client_version": cv.get("client_version"), "min_client_version": minv,
            "enforced": bool(cfg.get("enforce_client_version")), "last_downloaded_turn": m.get("last_downloaded_turn"),
            "reset_unacknowledged": False, "rerun_unacknowledged": False}
    a, b = ver_tuple(cv.get("client_version")), ver_tuple(minv)
    if a and b and a < b:
        finding("bad" if acct["enforced"] else "warn",
                "Their client (%s) is older than the league minimum (%s)." % (cv.get("client_version"), minv),
                "Ask them to download the current client from the league's download link.",
                "Your game client (%s) is out of date, so uploads will be refused." % cv.get("client_version"))
    ldt = m.get("last_downloaded_turn")
    if isinstance(ldt, int) and isinstance(last_done, int) and ldt < last_done:
        acct["turns_behind"] = last_done - ldt
        finding("info", "They have not downloaded the results of turn %s yet (last downloaded: turn %s)."
                % (last_done, ldt), "Remind them to download their results.",
                "You haven't downloaded your turn %s results yet." % last_done)
    ar, ac = m.get("acknowledged_reset_count"), cfg.get("reset_count")
    arr, acr = m.get("acknowledged_rerun_count"), cfg.get("rerun_count")
    acct["reset_unacknowledged"] = ar is not None and ac is not None and ar != ac
    acct["rerun_unacknowledged"] = arr is not None and acr is not None and arr != acr
    d["account"] = acct

    # ---- autopilot
    apc, ap_on, auto_replace_on = _autopilot_view(saves)
    mcfg = ((apc or {}).get("managers") or {}).get(mid) if apc else None
    ap = {"readable": apc is not None, "on_list": mcfg is not None, "globally_active": ap_on,
          "auto_replace": auto_replace_on, "notes": []}
    if apc is None:
        ap["notes"].append("autopilot.json cannot be read as strict JSON, so the server falls back to autopilot OFF.")
    elif mcfg is not None:
        if not ap_on:
            ap["notes"].append("Autopilot is switched off (or in dry run) league-wide, so it is doing nothing.")
        if mcfg.get("hold") or mcfg.get("enabled") is False:
            ap["notes"].append("This manager is on hold / disabled in autopilot.json.")
        if mcfg.get("hold_teams"):
            ap["notes"].append("Held teams: %s." % ", ".join(str(t) for t in mcfg["hold_teams"]))
        if mcfg.get("teams"):
            ap["notes"].append("Autopilot is limited to teams: %s." % ", ".join(str(t) for t in mcfg["teams"]))
    d["autopilot"] = ap

    def autopilot_covers(tid):
        if apc is None or mcfg is None or not ap_on:
            return False
        if not mcfg.get("enabled", True) or mcfg.get("hold"):
            return False
        if str(tid) in [str(t) for t in mcfg.get("hold_teams", [])]:
            return False
        tl = mcfg.get("teams")
        return (not tl) or str(tid) in [str(t) for t in tl]

    # ---- teams
    spire_idx = spire if spire is not None else load_spire_index(saves)
    vcfg = read_json(os.path.join(saves, "veteran", "config.json"), {}) or {}
    max_soul = ((vcfg.get("arena_rules") or {}).get("max_soul_deaths")) or MAX_SOUL_DEATHS_DEFAULT
    turn_dir = os.path.join(league_dir(saves), "turn_%04d" % cur) if isinstance(cur, int) else None
    teams = []
    for tid in m.get("team_ids", []):
        t = {"id": tid, "name": "?", "file_status": "missing", "roster": [], "active": 0, "run_next": True,
             "streak": 0, "last_run": None, "history": [], "spire": [], "upload": {"exists": False},
             "verdict": "UNKNOWN", "level": "info", "reasons": [], "autopilot": autopilot_covers(tid)}
        teams.append(t)
        try:
            tpath = os.path.join(saves, "teams", "team_%04d.json" % int(tid))
        except (TypeError, ValueError):
            t.update(verdict="TEAM FILE PROBLEM", level="bad", reasons=["Team id %r is not a number." % (tid,)])
            continue
        team, tstat = read_protected(tpath)
        t["file_status"] = tstat
        if team is None or tstat == "tampered":
            msg = {"missing": "The team file does not exist.", "unreadable": "The team file cannot be read.",
                   "tampered": "The team file fails its checksum (the server treats it as tampered)."}[tstat]
            t.update(verdict="TEAM FILE PROBLEM", level="bad", reasons=[msg])
            finding("bad", "Team %s: %s" % (tid, msg), "Do not edit it by hand; restore it from a backup.")
            if team is None:
                continue
        t["name"] = team.get("team_name", "?")
        wl = team.get("warriors", []) or []
        for slot, w in enumerate(wl):
            if w is None:
                t["roster"].append({"slot": slot, "name": "(open slot)", "w": "", "l": "", "tags": ["open"],
                                    "active": False})
                continue
            tags = []
            for key, label in (("is_dead", "dead"), ("is_retired", "retired"), ("ascended_to_monster", "ascended"),
                               ("is_promoted", "promoted"), ("pending_promotion", "promotion pending"),
                               ("want_retire", "wants to retire")):
                if w.get(key):
                    tags.append(label)
            if w.get("current_arena", "normal") != "normal":
                real = real_arena(spire_idx, tid, w)
                tags.append({"elite": "Elite Spire", "veteran": "Soul Spire", "fallen": "fell in the Soul Spire"}.get(
                    real, "flagged for the %s" % {"elite": "Elite Spire", "veteran": "Soul Spire"}.get(w.get("current_arena"), "Spire")))
            t["roster"].append({"slot": slot, "name": w.get("name", "?"), "w": w.get("wins", 0), "l": w.get("losses", 0),
                                "tags": tags, "active": is_active(w)})
        t["active"] = len([w for w in wl if is_active(w)])
        t["open_slots"] = [r["slot"] for r in t["roster"] if not r["active"]]
        t["run_next"] = bool(team.get("auto_upload_enabled", True))
        t["streak"] = team.get("auto_carry_streak", 0) or 0
        t["last_run"] = team.get("last_turn_ran")
        t["history"] = [(x.get("turn"), x.get("w"), x.get("l")) for x in (team.get("turn_history") or [])[-6:]]
        t["pending_replacements"] = team.get("pending_replacements") or {}
        t["spire"] = spire_entries(spire_idx, t["id"], list(wl) + list(team.get("archived_warriors", []) or []), max_soul)

        # ---- will it play?  the same rules the server uses
        up_path = os.path.join(turn_dir, "upload_%s_team%s.json" % (mid, tid)) if turn_dir else None
        up, ustat = read_protected(up_path) if up_path else (None, "missing")
        verdict, level, reasons, fix = "UNKNOWN", "info", [], ""
        if up is not None and ustat in ("tampered", "unreadable"):
            t["upload"] = {"exists": True, "status": ustat}
            verdict, level = "WON'T PLAY", "bad"
            reasons.append("This turn's upload file %s, so the server ignores it." %
                           ("fails its checksum" if ustat == "tampered" else "cannot be read"))
            fix = "They need to upload this team again."
        elif up is not None:
            uteam = up.get("team") or {}
            uw = uteam.get("warriors") or []
            u_active = len([w for w in uw if is_active(w)])
            kind = "auto-carry" if up.get("auto_uploaded") else "manual upload"
            t["upload"] = {"exists": True, "status": "ok", "kind": kind, "when": up.get("uploaded_at"),
                           "active": u_active}
            if u_active != 5:
                if auto_replace_on and autopilot_covers(tid) and uteam.get("auto_upload_enabled", True):
                    verdict, level = "PLAYS (autopilot fills slot)", "info"
                    reasons.append("The upload has %d of 5 active warriors, but autopilot fills open slots just "
                                   "before the turn." % u_active)
                else:
                    verdict, level = "WILL BE SKIPPED", "bad"
                    reasons.append("The upload has only %d active warriors; a team needs exactly 5." % u_active)
                    fix = "They need a replacement warrior in the open slot, then upload."
            elif not uteam.get("auto_upload_enabled", True):
                verdict, level = "WON'T PLAY", "bad"
                reasons.append("'Run Next Turn' is unchecked in the upload.")
                fix = "They need to tick 'Run Next Turn' and upload."
            else:
                verdict, level = "PLAYS", "ok"
                if up.get("auto_uploaded"):
                    nxt = (t["streak"] or 0) + 1
                    if autopilot_covers(tid):
                        reasons.append("Auto-carried (autopilot team).")
                    else:
                        reasons.append("Auto-carried: the server reused their last upload.")
                        if nxt >= AUTO_RUN_TURN_LIMIT:
                            level = "warn"
                            reasons.append("This is auto-carried turn %d of %d, so the server will PAUSE the team "
                                           "after it." % (nxt, AUTO_RUN_TURN_LIMIT))
                            fix = "They should upload this team before the turn to keep it running."
                        elif nxt == AUTO_RUN_TURN_LIMIT - 1:
                            level = "info"
                            reasons.append("Auto-carried turn %d of %d - one more and it pauses." % (nxt, AUTO_RUN_TURN_LIMIT))
        else:
            t["upload"] = {"exists": False}
            if not t["run_next"]:
                verdict, level = "WON'T PLAY", "bad"
                reasons.append("'Run Next Turn' is OFF and there is no upload for this turn.")
                fix = "They need to tick 'Run Next Turn' and upload."
                if t["open_slots"]:
                    reasons.append("It also has open slot(s) %s." % ", ".join(str(s) for s in t["open_slots"]))
                    fix = "They need to replace the dead or missing warrior(s) (slot %s), tick 'Run Next Turn' and upload." % \
                          ", ".join(str(s) for s in t["open_slots"])
            elif t["active"] != 5:
                if auto_replace_on and autopilot_covers(tid):
                    verdict, level = "PLAYS (autopilot fills slot)", "info"
                    reasons.append("%d of 5 active warriors; autopilot fills open slots just before the turn." % t["active"])
                else:
                    verdict, level = "WON'T PLAY", "bad"
                    reasons.append("Only %d of 5 active warriors and no upload; the server does not auto-carry a team "
                                   "with an open, dead or retired slot." % t["active"])
                    fix = "They need to replace the dead or missing warrior(s) (slot %s), then upload." % ", ".join(str(s) for s in t["open_slots"])
            elif state == "open":
                verdict, level = "NO UPLOAD", "warn"
                reasons.append("Full roster and Run Next Turn is ON, but nothing is saved for turn %s. The server only "
                               "plays teams that have an upload." % cur)
                fix = "They should upload this team before the turn."
            else:
                reasons.append("The turn state is '%s'." % state)
        t["verdict"], t["level"], t["reasons"], t["fix"] = verdict, level, reasons, fix
        label = "%s (team %s)" % (t["name"], tid)
        slots = ", ".join(str(x) for x in t.get("open_slots", []))
        if verdict == "WON'T PLAY" and not t["run_next"]:
            friendly = "%s has 'Run Next Turn' switched off, so it will sit this turn out." % label
            if slots:
                friendly += " It also has an empty or dead slot (slot %s) that needs a new warrior." % slots
        elif verdict in ("WON'T PLAY", "WILL BE SKIPPED") and t["active"] != 5:
            friendly = ("%s only has %d active warriors, so it can't fight until the empty or dead slot "
                        "(slot %s) is replaced." % (label, t["active"], slots))
        elif verdict == "NO UPLOAD":
            friendly = "I don't see an upload for %s for this turn." % label
        elif level == "warn":
            friendly = ("%s has been running on auto-carry (your last upload reused) and the server will pause it "
                        "after this turn." % label)
        else:
            friendly = "%s won't play this turn: %s" % (label, " ".join(reasons))
        if level in ("bad", "warn"):
            finding(level, "Team %s (%s): %s - %s" % (tid, t["name"], verdict, " ".join(reasons)), fix, friendly)
        elif level == "info" and "autopilot" in verdict.lower():
            finding("info", "Team %s (%s): open slot, autopilot will fill it before the turn." % (tid, t["name"]), "")
    d["teams"] = teams

    # ---- recent activity
    events = list((activity or {}).get(mid, [])) if activity is not None else load_activity(saves, days).get(mid, [])
    counts, problem = {}, []
    for tt, e in events:
        counts[e.get("action")] = counts.get(e.get("action"), 0) + 1
        if e.get("action") in ("upload_failed", "upload_tampering", "download_failed", "upload_removed"):
            problem.append((tt.strftime("%m-%d %H:%M"), e.get("action"), str(e.get("details", ""))[:140]))
    recent = [(tt.strftime("%m-%d %H:%M"), e.get("action"), str(e.get("details", ""))[:140]) for tt, e in events[-12:]]
    inactive = (not events) and (lu is None or (now - lu).days >= 14)
    d["inactive"] = bool(inactive)
    d["activity"] = {"days": days, "counts": counts, "problems": problem[-12:], "recent": recent, "total": len(events)}
    fails = [p for p in problem if p[1] == "upload_failed"]
    if fails:
        finding("warn", "%d failed upload attempt(s) in the last %d days (latest: %s)." % (len(fails), days, fails[-1][2][:80]),
                "Check what error they saw; a wrong password or old client are the usual causes.")
    guard = [p for p in problem if p[1] == "upload_tampering"]
    if guard:
        # The server's upload guard quietly discards client values that differ from its own (often just stale data
        # in an old client).  It is a note for the host, not an accusation, so it is never a problem by itself.
        finding("info", "The server's upload guard corrected %d field(s) in this player's uploads in the last %d days "
                "(client values that differed from the server's were discarded; latest: %s)." % (len(guard), days, guard[-1][2][:90]), "")
    if not events and (lu is None or (now - lu).days >= days):
        finding("info", "No activity from this manager in the last %d days." % days, "")

    findings.sort(key=lambda f: -LEVEL_ORDER[f["level"]])
    d["findings"] = findings
    d["level"] = worst([f["level"] for f in findings] + [t["level"] for t in teams])
    return d


def overview(saves, days=7):
    """One short row per human manager, worst first: {id, name, level, bad, warn, teams}."""
    activity = load_activity(saves, days)
    spire = load_spire_index(saves)
    rows = []
    for mid in human_managers(saves):
        dg = diagnose(saves, mid, activity=activity, days=days, spire=spire)
        if "error" in dg:
            continue
        fl = dg["findings"]
        rows.append({"id": mid, "name": dg["name"], "level": dg["level"], "teams": len(dg["teams"]), "inactive": dg["inactive"],
                     "bad": len([f for f in fl if f["level"] == "bad"]),
                     "warn": len([f for f in fl if f["level"] == "warn"]), "diag": dg})
    rows.sort(key=lambda r: (r["inactive"], -LEVEL_ORDER[r["level"]], -r["bad"], -r["warn"], r["name"].lower()))
    return rows


# ------------------------------------------------------------------------------------------------ text output
def render_text(d):
    if "error" in d:
        return d["error"]
    L = []
    add = L.append

    def head(t):
        add("")
        add(t)
        add("-" * len(t))

    add("PLAYER DOCTOR (read-only)   %s" % d["made_at"])
    add("Manager: %s   (id %s)" % (d["name"], d["manager_id"]))
    add("League is on turn %s (%s). Last finished turn: %s." % (d["turn"], d["turn_state"], d["last_done"]))
    a = d["account"]
    head("Account")
    add("Registered:   %s" % a["registered"])
    add("Last upload:  %s%s" % (a["last_upload"] or "never",
                               "  (%s days ago)" % a["days_since_upload"] if a["days_since_upload"] is not None else ""))
    add("Client:       %s  (league minimum %s%s)" % (a["client_version"] or "not recorded", a["min_client_version"],
                                                   ", enforced" if a["enforced"] else ""))
    add("Downloaded:   results up to turn %s" % a["last_downloaded_turn"])
    if a["reset_unacknowledged"]:
        add("Has not yet acknowledged the latest league reset notice.")
    if a["rerun_unacknowledged"]:
        add("Has not yet acknowledged the latest turn re-run notice.")
    ap = d["autopilot"]
    head("Autopilot")
    add("On the autopilot list." if ap["on_list"] else "Not on autopilot.")
    for n in ap["notes"]:
        add("  " + n)
    head("Teams and turn %s" % d["turn"])
    for t in d["teams"]:
        add("")
        add("Team %s  %s%s" % (t["id"], t["name"], "   [autopilot]" if t["autopilot"] else ""))
        for r in t["roster"]:
            add("   slot %d: %-22s %3s-%-3s %s" % (r["slot"], r["name"], r["w"], r["l"],
                                                  "(" + ", ".join(r["tags"]) + ")" if r["tags"] else ""))
        add("   active %d of 5 | Run Next Turn %s | auto-carried in a row %s of %d | last turn run %s" % (
            t["active"], "ON" if t["run_next"] else "OFF", t["streak"], AUTO_RUN_TURN_LIMIT, t["last_run"]))
        if t["history"]:
            add("   recent: " + "  ".join("T%s %s-%s" % h for h in t["history"]))
        u = t["upload"]
        add("   upload for turn %s: %s" % (d["turn"], ("%s, %s" % (u.get("kind", u.get("status")), u.get("when", ""))
                                                         if u.get("exists") else "none")))
        add("   >>> %s  %s" % (t["verdict"], " ".join(t["reasons"])))
        for s in t["spire"]:
            add("   " + spire_line(s))
    act = d["activity"]
    head("Activity, last %d days" % act["days"])
    add("Counts: " + (", ".join("%s %d" % kv for kv in sorted(act["counts"].items(), key=lambda kv: -kv[1])) or "none"))
    if act["problems"]:
        add("Problem events:")
        for when, what, det in act["problems"]:
            add("   %s  %-16s %s" % (when, what, det))
    for when, what, det in act["recent"][-8:]:
        add("   %s  %-16s %s" % (when, what, det))
    head("Summary")
    shown = [f for f in d["findings"] if f["level"] != "ok"]
    if not shown:
        add(" No problems found.")
    for f in shown:
        add(" [%s] %s" % (f["level"].upper(), f["text"]))
        if f["fix"]:
            add("        -> %s" % f["fix"])
    add("")
    add("Read-only report. Nothing was changed. It shows one player's private account data.")
    return "\n".join(L)


def _to_player(fix):
    """Turn a host-facing instruction ("They need to ...") into one addressed to the player; drop host-only advice."""
    for pre in ("They need to ", "They should ", "Ask them to ", "Remind them to "):
        if fix.startswith(pre):
            rest = fix[len(pre):].replace("download their results", "download your results")
            if pre == "They should ":
                return "You should " + rest
            return rest[0].upper() + rest[1:] if pre in ("Ask them to ", "Remind them to ") else "You need to " + rest
    return ""


def player_message(d):
    """A friendly draft the host can paste to the player.  It names only this player's own teams."""
    if "error" in d:
        return ""
    todo = [f for f in d["findings"] if f["level"] in ("bad", "warn") or (f["level"] == "info" and f["fix"])]
    lines = ["Hi %s," % d["name"], ""]
    if not todo:
        lines.append("I had a look at your account for turn %s and everything looks fine - all your teams are set to "
                     "play." % d["turn"])
    else:
        lines.append("I had a look at your account for turn %s and found a few things:" % d["turn"])
        lines.append("")
        for f in todo:
            lines.append("- %s" % (f.get("player") or f["text"]))
            fx = _to_player(f["fix"])
            if fx:
                lines.append("  To fix: %s" % fx)
        lines.append("")
        lines.append("Let me know if anything is unclear.")
    lines.append("")
    lines.append("- the league host")
    return "\n".join(lines)
