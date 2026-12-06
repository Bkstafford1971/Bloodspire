"""Opponent Intel - shared profile module (no UI).

Reads a server `saves` folder and builds a profile for every manager and warrior, using the Warrior Optimizer's own
loader helpers (cf_core) so both tools agree on where data lives. Used by the Rival Dossier and the Strategy Advisor.

    world = load_world(saves_dir)          # raw teams + warriors from every arena
    profiles = build_profiles(world)       # {manager name (lower case): ManagerProfile}

Self-check:  python oi_profiles.py <saves folder>
"""
import os
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "ChallengeFinder"))
import cf_core as core  # noqa: E402

CHALLENGE_TYPES = ("challenge", "blood_challenge", "champion")


def _low(s):
    return str(s or "").strip().lower()


# ----------------------------------------------------------------------------- data classes
@dataclass
class WarriorProfile:
    name: str
    race: str
    team_id: int
    team_name: str
    manager: str
    arena: str                    # normal / elite / veteran
    recognition: int
    presence: int
    wins: int
    losses: int
    kills: int
    total_fights: int
    primary_weapon: str
    armor: str
    helm: str
    styles: list                  # style of each strategy rule, in order
    default_style: str            # style of the 'Always (Default Loop)' row: what the warrior falls back to
    raw: dict = field(repr=False, default_factory=dict)

    @property
    def win_pct(self):
        n = self.wins + self.losses
        return 100.0 * self.wins / n if n else 0.0


@dataclass
class TeamProfile:
    team_id: int
    team_name: str
    manager: str
    is_ai: bool
    last_turn_ran: int
    avoid_managers: list
    turn_history: list
    blood_challenges: list
    fallen: int = 0
    warriors: list = field(default_factory=list)      # living warriors, every arena
    archive: list = field(default_factory=list)       # raw dicts of retired / dead / promoted warriors with history


@dataclass
class ManagerProfile:
    name: str
    is_ai: bool
    teams: list
    warriors: list                # living warriors (all arenas)
    fallen: int
    wins: int                     # lifetime record of the current living roster
    losses: int
    kills: int
    recent_w: int                 # team results summed over the turns still in turn_history
    recent_l: int
    recent_k: int
    recent_turns: int
    last_turn_ran: int
    turns_idle: int
    style_mix: Counter            # opening style of each living warrior
    weapon_mix: Counter
    armor_mix: Counter
    avoids_managers: list         # managers this manager avoids
    avoided_by: list              # managers that avoid this manager
    avoids_warriors: Counter      # warrior name -> times named on this manager's warrior avoid lists
    challenges_made: Counter      # opponent manager -> challenges this manager's warriors issued
    challenges_received: Counter  # manager -> challenges they issued against this manager
    challenge_results: Counter    # 'win'/'loss' of challenges this manager issued
    fight_types: Counter          # every fight type in recorded history
    blood_challenges: int
    trend: list                   # [(turn, wins, losses, kills)] summed over teams, ascending turn

    @property
    def win_pct(self):
        n = self.wins + self.losses
        return 100.0 * self.wins / n if n else 0.0

    @property
    def recent_pct(self):
        n = self.recent_w + self.recent_l
        return 100.0 * self.recent_w / n if n else 0.0

    @property
    def challenges_issued(self):
        return sum(self.challenges_made.values())


# ----------------------------------------------------------------------------- loading
def load_world(saves):
    """Raw read of a saves folder -> {"turn", "teams": [TeamProfile], "ai_ids": set}.

    Team files for each arena share team ids; the regular-arena file carries the team-level fields (avoid lists,
    turn history). Spire files add that team's Spire warriors. Active AI teams come from league/ai_teams.json."""
    turn = core.current_turn(saves)
    teams = {}
    ai = core._ai_teams(saves)
    ai_ids = {t.get("team_id") for t in ai if t.get("team_id")}

    def make(t, is_ai):
        return TeamProfile(
            team_id=t.get("team_id", 0), team_name=t.get("team_name", "?"), manager=t.get("manager_name", "?"),
            is_ai=is_ai, last_turn_ran=t.get("last_turn_ran", 0) or 0,
            avoid_managers=[str(x) for x in (t.get("avoid_managers") or [])],
            turn_history=[h for h in (t.get("turn_history") or []) if isinstance(h, dict)],
            blood_challenges=[b for b in (t.get("blood_challenges") or []) if isinstance(b, dict)],
            fallen=len([w for w in (t.get("fallen_warriors") or []) if isinstance(w, dict)]))

    for arena in core.ARENAS:
        d = core._arena_team_dir(saves, arena)
        try:
            names = sorted(os.listdir(d))
        except OSError:
            names = []
        sources = []
        for fn in names:
            if fn.startswith("team_") and fn.endswith(".json"):
                t = core._read_json(os.path.join(d, fn))
                if isinstance(t, dict):
                    sources.append(t)
        if arena == "normal":
            sources = [t for t in sources if t.get("team_id") not in ai_ids] + list(ai)
        else:
            sources = [t for t in sources if t.get("team_id") not in ai_ids]
        for t in sources:
            tid = t.get("team_id", 0)
            team = teams.get(tid)
            if team is None:
                team = teams[tid] = make(t, tid in ai_ids)
            for w in core._team_warriors(t, arena):
                team.warriors.append(_warrior(w, team, arena))
            for w in (t.get("archived_warriors") or []):
                if isinstance(w, dict) and w.get("fight_history"):
                    team.archive.append(w)
    return {"turn": turn, "teams": list(teams.values()), "ai_ids": ai_ids}


def _default_style(w):
    """Style of the 'Always' row of the table a challenge would use (same rule as the Strategy Advisor)."""
    key = "challenge_strategies" if (w.get("challenge_strategy_enabled") and w.get("challenge_strategies")) else "strategies"
    rows = [r for r in (w.get(key) or []) if isinstance(r, dict)]
    for r in reversed(rows):
        if str(r.get("trigger", "")).startswith("Always"):
            return r.get("style") or "?"
    return (rows[0].get("style") or "?") if rows else "?"


def _warrior(w, team, arena):
    strat = [s for s in (w.get("strategies") or []) if isinstance(s, dict)]
    styles = [s.get("style") or "?" for s in strat]
    return WarriorProfile(
        name=w.get("name", "?"), race=w.get("race", "?"), team_id=team.team_id, team_name=team.team_name,
        manager=team.manager, arena=arena, recognition=w.get("recognition", 0) or 0,
        presence=w.get("presence", 0) or 0, wins=w.get("wins", 0) or 0, losses=w.get("losses", 0) or 0,
        kills=w.get("kills", 0) or 0, total_fights=w.get("total_fights", 0) or 0,
        primary_weapon=w.get("primary_weapon") or "?", armor=w.get("armor") or "None", helm=w.get("helm") or "None",
        styles=styles, default_style=_default_style(w), raw=w)


# ----------------------------------------------------------------------------- challenge ledger
def challenge_ledger(teams):
    """Every recorded challenge fight, counted once: {key: (issuer manager, target manager, result for the issuer)}.

    The same fight is stored in both warriors' histories (and the histories of warriors who have since died or
    retired are in archived_warriors), so each side only sees part of the picture. Merging them gives one list in
    which 'issued by A against B' and 'received by B from A' are the same number."""
    ledger = {}
    for t in teams:
        for raw in [w.raw for w in t.warriors] + list(t.archive):
            wname = _low(raw.get("name"))
            for h in (raw.get("fight_history") or []):
                if h.get("fight_type") not in CHALLENGE_TYPES or not h.get("challenger_name"):
                    continue
                key = (h.get("turn"), h.get("fight_id"), frozenset((wname, _low(h.get("opponent_name")))))
                if key in ledger:
                    continue
                other = h.get("opponent_manager_name") or "?"
                res = h.get("result")
                if _low(h.get("challenger_name")) == wname:
                    ledger[key] = (t.manager, other, res)
                else:
                    ledger[key] = (other, t.manager, {"win": "loss", "loss": "win"}.get(res, res))
    return ledger


# ----------------------------------------------------------------------------- profiles
def build_profiles(world):
    """-> {manager name (lower case): ManagerProfile}."""
    teams = world["teams"]
    by_mgr = defaultdict(list)
    for t in teams:
        by_mgr[_low(t.manager)].append(t)

    avoided_by = defaultdict(set)
    for t in teams:
        for a in t.avoid_managers:
            avoided_by[_low(a)].add(t.manager)

    made_by, got_by, res_by = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
    for issuer, target, res in challenge_ledger(teams).values():
        made_by[_low(issuer)][target] += 1
        got_by[_low(target)][issuer] += 1
        res_by[_low(issuer)][res] += 1

    prof = {}
    for key, tl in by_mgr.items():
        name = tl[0].manager
        ws = [w for t in tl for w in t.warriors]

        recent = [0, 0, 0]
        per_turn = defaultdict(lambda: [0, 0, 0])
        for t in tl:
            for h in t.turn_history:
                recent[0] += h.get("w", 0) or 0
                recent[1] += h.get("l", 0) or 0
                recent[2] += h.get("k", 0) or 0
                row = per_turn[h.get("turn", 0)]
                row[0] += h.get("w", 0) or 0
                row[1] += h.get("l", 0) or 0
                row[2] += h.get("k", 0) or 0

        ftypes = Counter()
        avoid_w = Counter()
        seen = set()
        for w in ws:
            for a in (w.raw.get("avoid_warriors") or []):
                avoid_w[str(a)] += 1
            wname = _low(w.name)
            for h in (w.raw.get("fight_history") or []):
                fid = (h.get("fight_id"), wname)
                if fid in seen:
                    continue
                seen.add(fid)
                ft = h.get("fight_type")
                ftypes[ft] += 1

        last_ran = max((t.last_turn_ran for t in tl), default=0)
        turn = world["turn"]
        prof[key] = ManagerProfile(
            name=name, is_ai=all(t.is_ai for t in tl), teams=tl, warriors=ws,
            fallen=sum(t.fallen for t in tl), wins=sum(w.wins for w in ws), losses=sum(w.losses for w in ws),
            kills=sum(w.kills for w in ws), recent_w=recent[0], recent_l=recent[1], recent_k=recent[2],
            recent_turns=len(per_turn), last_turn_ran=last_ran,
            turns_idle=max(0, turn - last_ran) if turn and last_ran else 0,
            style_mix=Counter(w.default_style for w in ws), weapon_mix=Counter(w.primary_weapon for w in ws),
            armor_mix=Counter(w.armor for w in ws),
            avoids_managers=sorted({a for t in tl for a in t.avoid_managers}, key=str.lower),
            avoided_by=sorted(avoided_by.get(key, set()), key=str.lower), avoids_warriors=avoid_w,
            challenges_made=made_by[key], challenges_received=got_by[key], challenge_results=res_by[key],
            fight_types=ftypes,
            blood_challenges=sum(len(t.blood_challenges) for t in tl),
            trend=[(tn, *v) for tn, v in sorted(per_turn.items())])

    return prof


def trend_series(mgr, team_id=None, window=1):
    """Per-turn results for a manager, with the detail needed to explain every point.

    team_id: None for all of the manager's teams, or one team id.
    window: 1 = each turn on its own; 5 = each point adds up that turn and the 4 before it
            (the same idea as the newsletter's 'last 5 turns' standings).
    Returns [{turn, label, w, l, k, fights, pct, teams_reporting, teams_total, breakdown}] ascending by turn.
    breakdown = [(team name, team id, w, l, k)] for the teams that have a record in that window.
    Turn records are only kept for roughly the last 20 turns of each team, so older turns can cover fewer teams."""
    teams = [t for t in mgr.teams if team_id is None or t.team_id == team_id]
    per = {}                                        # turn -> {team_id: (w, l, k)}
    for t in teams:
        for h in t.turn_history:
            tn = h.get("turn", 0)
            per.setdefault(tn, {})[t.team_id] = (h.get("w", 0) or 0, h.get("l", 0) or 0, h.get("k", 0) or 0)
    names = {t.team_id: t.team_name for t in teams}
    out = []
    for tn in sorted(per):
        acc = {}
        used = []
        for u in range(tn - window + 1, tn + 1):
            for tid, (w, l, k) in per.get(u, {}).items():
                a = acc.setdefault(tid, [0, 0, 0])
                a[0] += w
                a[1] += l
                a[2] += k
                if u not in used:
                    used.append(u)
        w = sum(a[0] for a in acc.values())
        l = sum(a[1] for a in acc.values())
        k = sum(a[2] for a in acc.values())
        lo, hi = (min(used), max(used)) if used else (tn, tn)
        label = f"Turn {tn}" if window == 1 else f"Turns {lo}-{hi}"
        out.append({"turn": tn, "label": label, "w": w, "l": l, "k": k, "fights": w + l,
                    "pct": 100.0 * w / (w + l) if w + l else 0.0, "teams_reporting": len(acc),
                    "teams_total": len(teams), "turns_used": len(used),
                    "breakdown": sorted(((names[tid], tid, a[0], a[1], a[2]) for tid, a in acc.items()),
                                        key=lambda r: -(r[2] + r[3]))})
    return out


def manager_of(profiles, name):
    return profiles.get(_low(name))


# ----------------------------------------------------------------------------- self-check
def _main(saves):
    msg = core.validate_saves_dir(saves)
    if msg:
        print(msg)
        return 1
    world = load_world(saves)
    prof = build_profiles(world)
    nw = sum(len(t.warriors) for t in world["teams"])
    print(f"turn {world['turn']}: {len(world['teams'])} teams, {len(prof)} managers "
          f"({sum(p.is_ai for p in prof.values())} AI), {nw} living warriors")
    for p in sorted(prof.values(), key=lambda p: -len(p.warriors))[:8]:
        top = ", ".join(f"{s} {n}" for s, n in p.style_mix.most_common(3))
        print(f"  {p.name:<22} teams {len(p.teams)} warriors {len(p.warriors):>2} W-L {p.wins}-{p.losses} recent {p.recent_w}-{p.recent_l} "
              f"K {p.kills} idle {p.turns_idle} challenges issued {p.challenges_issued} "
              f"avoided by {len(p.avoided_by)}  [{top}]")
    return 0


if __name__ == "__main__":
    default = os.path.join(os.path.dirname(HERE), "ChallengeFinder", "server_data")
    sys.exit(_main(sys.argv[1] if len(sys.argv) > 1 else default))
