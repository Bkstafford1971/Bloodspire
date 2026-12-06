"""This Turn (tool 0): what happened since the last turn and what needs a decision.

Reads only the manager's own files: the newest result record of each team (its fights, training lines and warrior snapshot)
against the one before it, plus the current team files. Nothing is simulated.
"""
import json

from report import html as H
from tools import training
from tools.promotion import pick_live_records, is_shown, ARENA_LABEL

STATS = ("strength", "dexterity", "constitution", "intelligence", "presence", "size")
SEV = {"alert": 0, "watch": 1, "info": 2}
PILL = {"alert": ("ACT", "bad"), "watch": ("WATCH", "amber"), "info": ("NOTE", "good")}


def _true(x):
    return x is True or str(x).strip().lower() == "true"


def _is_win(r):
    return str(r).strip().upper().startswith("W")


def _index(ds):
    by = {}
    for r in ds.results:
        by.setdefault((r["arena"], r["team_id"]), {})[r["turn"]] = r
    return by


def _streak(w):
    """(kind, length) of the current win or loss streak from the fight history."""
    res = [f.get("result") for f in (w.get("fight_history") or []) if isinstance(f, dict) and f.get("result")]
    if not res:
        return "", 0
    last = _is_win(res[-1])
    n = 0
    for r in reversed(res):
        if _is_win(r) != last:
            break
        n += 1
    return ("W" if last else "L"), n


def _form(w, n=5):
    out = ""
    for f in (w.get("fight_history") or [])[-n:]:
        out += "W" if _is_win(f.get("result", "")) else "L"
    return out


def _injury_total(inj):
    return sum(v for v in (inj or {}).values() if isinstance(v, (int, float)))


def _injury_text(inj):
    return ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in (inj or {}).items() if isinstance(v, (int, float)) and v)


def _train_text(events):
    bits = []
    for t in events:
        nm = str(t.get("key", "")).replace("_", " ")
        if t.get("success"):
            before = t.get("level", t.get("value"))
            bits.append(f"{nm} {before}&rarr;{t.get('after')}")
        else:
            bits.append(f"<span class='dim'>{H.esc(nm)} no progress</span>")
    return "; ".join(b if "<span" in b else b for b in bits)


def analyze(ds, rules, opts=None):
    by = _index(ds)
    items, rows = [], []
    turns = set()
    current = max((r["turn"] for r in ds.results), default=0)
    for tid, arena, section, w in pick_live_records(ds):
        if w.get("race") == "Monster" or not is_shown(arena, section, w):
            continue
        name = w.get("name")
        recs = by.get((arena, tid)) or by.get(("normal", tid)) or {}
        if not recs:
            continue
        turn = max(recs)
        stale = turn < current                       # this arena's result files stop before the newest turn
        turns.add(turn)
        now = recs[turn]
        before = recs[max(t for t in recs if t < turn)] if any(t < turn for t in recs) else None
        wnow = {x["name"]: x for x in now["warriors"]}.get(name) or {}
        wprev = ({x["name"]: x for x in before["warriors"]}.get(name) if before else None) or {}
        bouts = [b for b in now["bouts"] if b.get("warrior_name") == name]
        events = [t for t in now["training"] if t.get("warrior") == name]
        label = f"{name} ({w.get('race')}, {ARENA_LABEL.get(arena, arena)})"

        def add(sev, text):
            items.append((SEV[sev], sev, label, text, arena))

        # --- what happened
        for b in bouts:
            if _true(b.get("warrior_slain")) and not stale:
                add("alert", f"was slain by {b.get('opponent_name')} in turn {turn}.")
        fights_txt = "; ".join(
            f"{'W' if _is_win(b.get('result')) else 'L'} vs {b.get('opponent_name')}" + (" (killed)" if _true(b.get("opponent_slain")) else "") for b in bouts) or "no fight"
        if stale:
            fights_txt, events, wprev = f"no result file after turn {turn}", [], {}
        # --- state of the warrior
        kind, n = _streak(w)
        if kind == "L" and n >= 5:
            add("alert", f"is on a {n}-fight losing streak. Check the strategy and gear.")
        elif kind == "L" and n >= 3:
            add("watch", f"has lost {n} fights in a row.")
        elif kind == "W" and n >= 5:
            add("info", f"is on a {n}-fight winning streak.")
        tf = w.get("total_fights") or (w.get("wins", 0) + w.get("losses", 0))
        promoted = bool(w.get("is_promoted")) or bool(w.get("pending_promotion"))
        if tf >= 50 and not promoted:
            add("watch", f"has {tf} fights and can retire now (the game allows retirement from 50).")
        elif 40 <= tf < 50 and not promoted:
            add("info", f"has {tf} fights: {50 - tf} more until retirement unlocks.")
        pend = w.get("pending_promotion")
        if pend and pend != (w.get("current_arena") or "normal") and not w.get("is_promoted"):
            add("alert", f"is ready for promotion to the {ARENA_LABEL.get(pend, pend)}.")
        inj_now, inj_prev = wnow.get("injuries") or w.get("injuries") or {}, wprev.get("injuries") or {}
        if wprev and _injury_total(inj_now) > _injury_total(inj_prev):
            add("watch", f"took new injuries this turn ({_injury_text(inj_now)}).")
        elif _injury_total(inj_now) >= 4:
            add("info", f"carries injuries: {_injury_text(inj_now)}.")
        # --- training queue
        queue = w.get("trains") or []
        if len(queue) < 3:
            add("alert", f"has only {len(queue)} of 3 training sessions queued.")
        else:
            qw = training.queue_worth(rules, w, queue)
            mp = training.measured_plan(rules, w)
            if qw is not None and mp and mp["total"] - qw >= 0.5:
                best = ", ".join(training._name(rules, r["key"]) + (f" x{r['times']}" if r["times"] > 1 else "") for r in mp["rows"])
                add("watch", f"queue is worth about {qw:+.1f} win-rate points; the measured best ({best}) is worth {mp['total']:+.1f}.")
        # --- changes since the previous turn
        gains = []
        for k in STATS:
            if wprev and wnow.get(k) is not None and wprev.get(k) is not None and wnow[k] != wprev[k]:
                gains.append(f"{k[:3].upper()} {wprev[k]}&rarr;{wnow[k]}")
        for sk, lvl in (wnow.get("skills") or {}).items():
            if wprev and lvl != (wprev.get("skills") or {}).get(sk, 0):
                gains.append(f"{sk.replace('_', ' ')} {(wprev.get('skills') or {}).get(sk, 0)}&rarr;{lvl}")
        rows.append([f"{H.esc(name)}<br><span class='dim'>{H.esc(w.get('race') or '')}, {H.esc(ARENA_LABEL.get(arena, arena))}</span>",
                     (turn, turn), H.esc(fights_txt) if not stale else f"<span class='dim'>{H.esc(fights_txt)}</span>", _train_text(events) or "<span class='dim'>none logged</span>",
                     f"{w.get('wins', 0)}-{w.get('losses', 0)}-{w.get('kills', 0)}", _form(w) or "-", arena])
    # --- empty slots
    for arena, teams in ds.teams.items():
        for tid, t in teams.items():
            for x in t.get("warriors") or []:
                if isinstance(x, dict) and (x.get("is_dead") or x.get("is_retired")):
                    why = "was slain" if x.get("is_dead") else "retired"
                    items.append((0, "alert", f"Team {t.get('team_name', tid)} ({ARENA_LABEL.get(arena, arena)})",
                                  f"slot of {x.get('name')} is empty ({why}): it needs a replacement (open the Replacement Builder and pick this slot)."
                                  + (f" Killed by {x.get('killed_by')}." if x.get("killed_by") else ""), arena))
    items.sort(key=lambda i: (i[0], i[2]))
    return {"items": items, "rows": rows, "turns": sorted(turns)}


def render(data, ds, rules=None):
    items, rows = data["items"], data["rows"]
    t = data["turns"]
    out = ["<h2>This Turn</h2>",
           f"<p class='dim'>What happened in your newest turn ({'turn ' + str(t[-1]) if t else 'no turn found'}) and what needs a decision. "
           "Compares each team's newest result record with the one before it. Nothing is simulated.</p>"]
    if not items and not rows:
        return "".join(out) + H.card("No result records found for your teams yet.", "warn")
    n_act = sum(1 for i in items if i[1] == "alert")
    n_watch = sum(1 for i in items if i[1] == "watch")
    out.append(H.card(f"<b>{n_act}</b> need action, <b>{n_watch}</b> to watch, {len(rows)} warriors reviewed.", "warn" if n_act else ""))
    out.append(H.arena_bar())
    if items:
        body = [[H.pill(*PILL[i[1]]), H.esc(i[2]), H.esc(i[3]) if "&rarr;" not in i[3] else i[3]] for i in items]
        out.append("<h3>Needs your attention</h3>" + H.table(["", "Warrior / team", "What"], body, raw_cols=(0, 1, 2), sortable=False, explain=False,
                                                              row_attrs=[f'data-arena="{i[4]}"' for i in items]))
    out.append("<h3>Last turn, warrior by warrior</h3>" + H.table(
        ["Warrior", "Turn", "Fights", "Training", "W-L-K", "Form"], [r[:6] for r in rows], numeric=(1, 4), raw_cols=(0, 2, 3), sortable=True, explain=False,
        row_attrs=[f'data-arena="{r[6]}"' for r in rows]))
    out.append("<p class='dim'>Training lines show what was gained (for example <i>parry 3&rarr;4</i>) or that nothing was gained. "
               "Form is the last five fights, oldest first. The training-queue warning uses the measured skill values in <code>skill_values.json</code>.</p>")
    return "".join(out)
