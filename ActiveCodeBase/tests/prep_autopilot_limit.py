"""Staging for tests/practice_turn.py --prep: puts two autopilot teams and two ordinary teams one auto-carried turn
away from the 3-turn auto-run limit (streak 2), so the practice turn shows what the limit does to each.
Runs inside the sandbox copy only."""

AUTOPILOT_TEAMS = (118, 129)      # The Punisher (on autopilot), auto-carried upload for the turn
ORDINARY_TEAMS = (79, 41)         # D-man / Ilneval style accounts, not on autopilot


def prepare(sandbox, ls):
    turn = int(ls._load_config()["current_turn"])
    uploads = ls._load_uploads(turn)
    done = []
    for key, up in uploads.items():
        tid = int(up.get("team_id") or 0)
        if tid in AUTOPILOT_TEAMS + ORDINARY_TEAMS:
            up["team"]["auto_carry_streak"] = 2
            up["team"]["auto_upload_enabled"] = True
            up["auto_uploaded"] = True          # make sure it counts as an auto-carried turn
            up["auto_upload_enabled"] = True
            ls._save_upload(turn, up["manager_id"], up)
            done.append((tid, up["manager_id"], "autopilot" if tid in AUTOPILOT_TEAMS else "ordinary"))
    print("[PREP] staged streak=2 on auto-carried uploads: %s" % done)
