"""Promotion Watch - who in the regular arena is close to being promoted to the Elite Spire?

Writes an HTML report (reports/promotion_watch.html next to this file) and opens it in your browser.

It reads the server's saves folder (teams/ plus league/ai_teams.json) and applies the rules the server uses
(league_server._check_promotion_eligibility), with the thresholds taken from saves/league/config.json:

    fights    wins + losses            >= min_fights    (default 40)
    win rate  wins / (wins + losses)   >= min_win_rate  (default 65%)
    trains    skill levels + attribute gains (lifetime) >= min_trains (default 45)

The server flags a warrior at the END of a turn once all three are met, and promotes them at the end of the NEXT
turn. So a warrior who meets everything after turn N is promoted when turn N+1 is processed.

For everyone not yet flagged, the turn count is a best case: the warrior wins every fight and trains 3 times a turn
(the most the server applies). Real life is slower, so read it as "no sooner than".

Run:   python promotion_watch.py                      HTML report, opens in the browser
       python promotion_watch.py --turns 8            pre-select a wider window (the page can switch it too)
       python promotion_watch.py --manager ilneval    only that manager's teams
       python promotion_watch.py --text               plain text in the console instead
       python promotion_watch.py --saves C:\\path\\to\\saves
The Manager Hub passes your manager name (BS_MANAGER) so your own warriors are highlighted. Standard library only.
"""
import argparse
import html
import json
import math
import os
import sys
import webbrowser
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                      # the ManagerTools folder
TRAINS_PER_TURN = 3                               # combat._apply_training applies w.trains[:3]
REPORT_DIR = os.path.join(HERE, "reports")
REPORT = os.path.join(REPORT_DIR, "promotion_watch.html")
MAX_WINDOW = 12                                   # the page can show anyone promoted within this many turns


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def find_saves(arg):
    if arg:
        return arg
    sys.path.insert(0, ROOT)
    try:
        import tool_paths
        return tool_paths.saves_dir()
    except Exception:
        return ""


def load_teams(saves):
    """[(team dict, is_ai)], config. Same sources as the Challenge Finder: teams/*.json, then active AI teams."""
    cfg = read_json(os.path.join(saves, "league", "config.json")) or {}
    try:
        ai_count = max(1, min(20, int(cfg.get("ai_manager_count", 16))))
    except (TypeError, ValueError):
        ai_count = 16
    ai = []
    for t in read_json(os.path.join(saves, "league", "ai_teams.json")) or []:
        slot = t.get("ai_slot")
        if not isinstance(slot, int):
            digits = "".join(c for c in str(t.get("manager_id", "")).split("_")[-1] if c.isdigit())
            slot = int(digits) if digits else 0
        if slot < ai_count:
            ai.append(t)
    ai_ids = {t.get("team_id") for t in ai}

    out, seen = [], set()
    tdir = os.path.join(saves, "teams")
    try:
        names = sorted(os.listdir(tdir))
    except OSError:
        names = []
    for fn in names:
        if fn.startswith("team_") and fn.endswith(".json"):
            t = read_json(os.path.join(tdir, fn))
            if isinstance(t, dict) and t.get("team_id") not in ai_ids:
                out.append((t, False))
                seen.add(t.get("team_id"))
    for t in ai:
        if t.get("team_id") not in seen:
            out.append((t, True))
    return out, cfg


def total_trains(w):
    return sum((w.get("skills") or {}).values()) + sum((w.get("attribute_gains") or {}).values())


def evaluate(w, crit):
    """Work out what a warrior still needs. Returns a dict."""
    wins, losses = int(w.get("wins", 0)), int(w.get("losses", 0))
    fights = wins + losses
    trains = total_trains(w)
    rate = Fraction(wins, fights) if fights else Fraction(0)

    need_fights = max(0, crit["fights"] - fights)
    need_trains = max(0, crit["trains"] - trains)
    # Straight wins needed so that (wins+k)/(fights+k) >= the required rate (a loss only pushes this further out).
    req = crit["rate"]
    if fights and rate >= req:
        wr_wins = 0
    else:
        wr_wins = math.ceil((req * fights - wins) / (1 - req)) if req < 1 else 10 ** 6
    wr_wins = max(0, wr_wins)
    train_turns = math.ceil(need_trains / TRAINS_PER_TURN)

    k = max(need_fights, wr_wins, train_turns)          # turns until all three are met (best case)
    pending = bool(w.get("pending_promotion"))
    if pending:
        promoted_in, status = 1, "Flagged: promoted when the next turn is processed"
    elif k == 0:
        promoted_in, status = 2, "Meets everything: flagged after the next turn, promoted the turn after"
    else:
        promoted_in, status = k + 1, ""

    needs = []
    if need_fights:
        needs.append(f"{need_fights} more fight{'s' if need_fights != 1 else ''}")
    if wr_wins and not pending:
        needs.append(f"win rate is {float(rate):.1%}: {wr_wins} straight win{'s' if wr_wins != 1 else ''}")
    if need_trains:
        needs.append(f"{need_trains} more train{'s' if need_trains != 1 else ''} ({train_turns} turn{'s' if train_turns != 1 else ''})")
    return {"wins": wins, "losses": losses, "kills": int(w.get("kills", 0)), "fights": fights, "rate": rate,
            "trains": trains, "k": k, "promoted_in": promoted_in, "pending": pending, "status": status,
            "needs": needs, "binding": _binding(need_fights, wr_wins, train_turns, k)}


def _binding(need_fights, wr_wins, train_turns, k):
    if k == 0:
        return ""
    tags = [name for name, n in (("fights", need_fights), ("win rate", wr_wins), ("trains", train_turns)) if n == k]
    return " / ".join(tags)


def collect(saves, manager_filter="", no_ai=False):
    """All regular-arena warriors with their evaluation. Returns (rows, crit, cfg)."""
    teams, cfg = load_teams(saves)
    pc = cfg.get("promotion_criteria") or {}
    crit = {"fights": int(pc.get("min_fights", 40)), "rate": Fraction(str(pc.get("min_win_rate", 0.65))),
            "trains": int(pc.get("min_trains", 45))}
    rows = []
    for t, is_ai in teams:
        mgr = t.get("manager_name", "?")
        if no_ai and is_ai:
            continue
        if manager_filter and manager_filter.lower() not in str(mgr).lower():
            continue
        for w in t.get("warriors") or []:
            if not w or w.get("is_dead") or w.get("is_retired"):
                continue
            if (w.get("current_arena") or "normal") != "normal":
                continue
            if str(w.get("race")) == "Monster" or w.get("ascended_to_monster"):
                continue
            r = evaluate(w, crit)
            r.update(name=w.get("name", "?"), team=t.get("team_name", "?"), manager=str(mgr), ai=is_ai,
                     race=str(w.get("race", "")))
            rows.append(r)
    rows.sort(key=lambda r: (r["promoted_in"], -float(r["rate"]), r["name"]))
    return rows, crit, cfg


# ----------------------------------------------------------------------------- plain text
def text_report(rows, crit, cfg, saves, turns):
    shown = [r for r in rows if r["promoted_in"] <= turns]
    print(f"Elite Spire promotion watch  (saves: {saves}, league turn {cfg.get('current_turn', '?')})")
    print(f"Requirements: {crit['fights']}+ fights, {float(crit['rate']):.0%}+ win rate, {crit['trains']}+ trains.")
    print(f"{len(rows)} regular-arena warriors checked. Turn counts are a best case (every fight won, "
          f"{TRAINS_PER_TURN} trains a turn).\n")
    if not shown:
        print(f"Nobody is within {turns} turns.")
        return
    last = None
    for r in shown:
        if r["promoted_in"] != last:
            last = r["promoted_in"]
            print(f"--- {'NEXT TURN' if last == 1 else '%d TURNS' % last} ---")
        print(f"  {r['name']} ({r['team']}{', AI' if r['ai'] else ''}, {r['manager']})")
        print(f"      {r['wins']}-{r['losses']}-{r['kills']}  {float(r['rate']):.1%}  {r['fights']} fights  {r['trains']} trains")
        if r["status"]:
            print(f"      {r['status']}")
        if r["needs"]:
            print("      needs: " + "; ".join(r["needs"]) + (f"   [slowest: {r['binding']}]" if r["binding"] else ""))
    print(f"\n{len(shown)} warrior(s) within {turns} turns.")


# ----------------------------------------------------------------------------- HTML
CSS = """
:root{--pit:#17120F;--slab:#221B17;--stone:#2E2520;--edge:#40342D;--bone:#E6DCC8;--dust:#A0937E;--brass:#CFA23A;
--blood:#B3261E;--bloodtxt:#E8725F;--good:#6DBB63;--goodbg:#1F2D1E}
*{box-sizing:border-box}
body{margin:0;background:var(--pit);color:var(--bone);font:15px/1.45 "Segoe UI",system-ui,sans-serif}
.wrap{max-width:1100px;margin:0 auto;padding:28px 22px 60px}
h1{margin:0 0 4px;font-size:26px;letter-spacing:.5px;color:var(--brass)}
.sub{color:var(--dust);margin:0 0 18px}
.rules{display:flex;flex-wrap:wrap;gap:10px;margin:0 0 14px}
.rule{background:var(--slab);border:1px solid var(--edge);border-radius:8px;padding:8px 14px}
.rule b{color:var(--brass);font-size:18px}
.note{color:var(--dust);font-size:13px;margin:0 0 18px}
.bar{display:flex;flex-wrap:wrap;gap:14px;align-items:center;background:var(--slab);border:1px solid var(--edge);
border-radius:8px;padding:10px 14px;margin:0 0 20px}
.bar label{color:var(--dust);font-size:13px}
select,input[type=checkbox]{accent-color:var(--brass)}
select{background:var(--stone);color:var(--bone);border:1px solid var(--edge);border-radius:5px;padding:4px 8px}
.count{margin-left:auto;color:var(--dust)}
h2{margin:26px 0 10px;font-size:17px;color:var(--brass);border-bottom:1px solid var(--edge);padding-bottom:5px}
h2 small{color:var(--dust);font-weight:normal;margin-left:8px}
.card{background:var(--slab);border:1px solid var(--edge);border-left:4px solid var(--edge);border-radius:8px;
padding:12px 16px;margin:0 0 10px}
.card.mine{border-left-color:var(--brass)}
.card.flag{border-left-color:var(--good)}
.top{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:baseline}
.name{font-size:17px;font-weight:600}
.who{color:var(--dust);font-size:13px}
.tag{font-size:11px;border-radius:10px;padding:1px 8px;border:1px solid var(--edge);color:var(--dust)}
.tag.mine{color:var(--brass);border-color:var(--brass)}
.tag.ai{color:var(--dust)}
.rec{margin-left:auto;color:var(--dust);font-size:13px}
.meters{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin:10px 0 6px}
@media(max-width:700px){.meters{grid-template-columns:1fr}}
.m .lbl{display:flex;justify-content:space-between;font-size:12px;color:var(--dust);margin-bottom:3px}
.m .lbl b{color:var(--bone);font-weight:600}
.track{height:9px;background:var(--stone);border-radius:5px;overflow:hidden}
.fill{height:100%;background:var(--brass)}
.m.ok .fill{background:var(--good)}
.m.ok .lbl b{color:var(--good)}
.need{font-size:14px;margin-top:6px}
.need span{color:var(--bloodtxt)}
.slow{color:var(--dust);font-size:12px;margin-left:6px}
.stat{color:var(--good);font-size:14px;margin-top:6px}
.empty{color:var(--dust);padding:20px;text-align:center;background:var(--slab);border:1px dashed var(--edge);border-radius:8px}
"""

JS = """
const sel=document.getElementById('win'), mine=document.getElementById('mine'), ai=document.getElementById('ai');
function apply(){
  const n=+sel.value; let shown=0;
  document.querySelectorAll('.card').forEach(c=>{
    const ok=(+c.dataset.in<=n)&&(!mine.checked||c.dataset.mine==='1')&&(!ai||ai.checked||c.dataset.ai!=='1');
    c.style.display=ok?'':'none'; if(ok) shown++;
  });
  document.querySelectorAll('section.grp').forEach(s=>{
    s.style.display=(+s.dataset.in<=n && [...s.querySelectorAll('.card')].some(c=>c.style.display!=='none'))?'':'none';
  });
  document.getElementById('cnt').textContent=shown+' warrior'+(shown===1?'':'s');
  document.getElementById('none').style.display=shown?'none':'';
}
[sel,mine,ai].forEach(e=>e&&e.addEventListener('change',apply)); apply();
"""


def _meter(label, shown, frac, ok, goal):
    pct = max(0.0, min(1.0, frac)) * 100
    return (f'<div class="m{" ok" if ok else ""}"><div class="lbl"><span>{label}</span>'
            f'<span><b>{html.escape(shown)}</b> / {html.escape(goal)}</span></div>'
            f'<div class="track"><div class="fill" style="width:{pct:.0f}%"></div></div></div>')


def _card(r, crit, me):
    mine = bool(me) and me.lower() == r["manager"].lower()
    rate_ok = r["rate"] >= crit["rate"] and r["fights"] > 0
    meters = (
        _meter("Fights", str(r["fights"]), r["fights"] / crit["fights"], r["fights"] >= crit["fights"], str(crit["fights"]))
        + _meter("Win rate", f"{float(r['rate']):.1%}", float(r["rate"] / crit["rate"]) if crit["rate"] else 1, rate_ok,
                 f"{float(crit['rate']):.0%}")
        + _meter("Trains", str(r["trains"]), r["trains"] / crit["trains"], r["trains"] >= crit["trains"], str(crit["trains"])))
    if r["status"]:
        foot = f'<div class="stat">{html.escape(r["status"])}</div>'
    else:
        slow = f'<span class="slow">slowest: {html.escape(r["binding"])}</span>' if r["binding"] else ""
        foot = f'<div class="need">Still needs: <span>{html.escape("; ".join(r["needs"]))}</span>{slow}</div>'
    tags = ('<span class="tag mine">YOURS</span>' if mine else "") + ('<span class="tag ai">AI</span>' if r["ai"] else "")
    return (f'<div class="card{" mine" if mine else ""}{" flag" if r["pending"] else ""}" data-in="{r["promoted_in"]}" '
            f'data-mine="{1 if mine else 0}" data-ai="{1 if r["ai"] else 0}">'
            f'<div class="top"><span class="name">{html.escape(r["name"])}</span>{tags}'
            f'<span class="who">{html.escape(r["team"])} &middot; {html.escape(r["manager"])}'
            f'{" &middot; " + html.escape(r["race"]) if r["race"] else ""}</span>'
            f'<span class="rec">{r["wins"]}-{r["losses"]}-{r["kills"]} (W-L-K)</span></div>'
            f'<div class="meters">{meters}</div>{foot}</div>')


def html_report(rows, crit, cfg, saves, turns, me):
    pool = [r for r in rows if r["promoted_in"] <= MAX_WINDOW]
    groups = {}
    for r in pool:
        groups.setdefault(r["promoted_in"], []).append(r)
    body = []
    for n in sorted(groups):
        title = "Promoted when the next turn is processed" if n == 1 else f"Promoted in {n} turns"
        if n == 2 and any(not r["pending"] and r["k"] == 0 for r in groups[n]):
            title += " (earliest possible for those not flagged yet)"
        body.append(f'<section class="grp" data-in="{n}"><h2>{title}<small>{len(groups[n])}</small></h2>'
                    + "".join(_card(r, crit, me) for r in groups[n]) + "</section>")
    opts = "".join(f'<option value="{n}"{" selected" if n == turns else ""}>within {n} turns</option>'
                   for n in sorted({3, 5, 8, MAX_WINDOW, min(max(turns, 1), MAX_WINDOW)}))
    has_ai = any(r["ai"] for r in pool)
    has_me = bool(me) and any(r["manager"].lower() == me.lower() for r in pool)
    controls = (f'<label>Show <select id="win">{opts}</select></label>'
                + (f'<label><input type="checkbox" id="mine"> Only {html.escape(me)}\'s warriors</label>' if has_me
                   else '<input type="checkbox" id="mine" hidden>')
                + ('<label><input type="checkbox" id="ai" checked> Include AI teams</label>' if has_ai else "")
                + '<span class="count" id="cnt"></span>')
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Promotion Watch - Elite Spire</title>
<style>{CSS}</style></head><body><div class="wrap">
<h1>Promotion Watch</h1>
<p class="sub">Regular-arena warriors close to promotion to the Elite Spire &middot; league turn {html.escape(str(cfg.get('current_turn', '?')))}
&middot; {len(rows)} warriors checked</p>
<div class="rules"><div class="rule"><b>{crit['fights']}+</b> fights</div>
<div class="rule"><b>{float(crit['rate']):.0%}+</b> win rate</div>
<div class="rule"><b>{crit['trains']}+</b> trains (skill levels + attribute gains)</div></div>
<p class="note">A warrior who meets all three after a turn is flagged, then promoted at the end of the following turn.
Turn counts for warriors not yet flagged are a best case: every fight won and {TRAINS_PER_TURN} trains a turn (the most the
server applies). Read them as &ldquo;no sooner than&rdquo;. Teams are assumed to run every turn.</p>
<div class="bar">{controls}</div>
{"".join(body)}
<div class="empty" id="none" style="display:none">Nobody matches. Try a wider window.</div>
<p class="note" style="margin-top:30px">Read from {html.escape(saves)}</p>
</div><script>{JS}</script></body></html>"""


def error_page(msg):
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>Promotion Watch</title><style>{CSS}</style></head>'
            f'<body><div class="wrap"><h1>Promotion Watch</h1><div class="empty">{html.escape(msg)}</div></div></body></html>')


def write_and_open(page, open_it=True):
    os.makedirs(REPORT_DIR, exist_ok=True)
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write(page)
    if open_it:
        webbrowser.open("file:///" + REPORT.replace("\\", "/"))
    return REPORT


def main():
    try:
        sys.stdout.reconfigure(errors="replace")      # odd characters in a name must not crash a console report
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Warriors close to Elite Spire promotion.")
    ap.add_argument("--saves", help="server saves folder (default: auto-detected)")
    ap.add_argument("--turns", type=int, default=5, help="window to show first, in turns (default 5)")
    ap.add_argument("--manager", help="only teams whose manager name contains this text")
    ap.add_argument("--no-ai", action="store_true", help="leave out AI teams")
    ap.add_argument("--text", action="store_true", help="print a plain-text report instead of opening the HTML one")
    ap.add_argument("--no-open", action="store_true", help="write the HTML file but do not open the browser")
    a = ap.parse_args()

    saves = find_saves(a.saves)
    if not saves or not os.path.isdir(os.path.join(saves, "teams")):
        msg = "Could not find the saves folder (it needs a teams folder). Run with --saves <folder>, or set it in the Manager Hub."
        if a.text:
            print(msg)
        else:
            write_and_open(error_page(msg), not a.no_open)
        return 1
    rows, crit, cfg = collect(saves, a.manager or "", a.no_ai)
    if a.text:
        text_report(rows, crit, cfg, saves, a.turns)
        return 0
    me = os.environ.get("BS_MANAGER", "").strip()
    path = write_and_open(html_report(rows, crit, cfg, saves, a.turns, me), not a.no_open)
    print("Report written to", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
