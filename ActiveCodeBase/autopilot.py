# =============================================================================
# autopilot.py - AI "autopilot" for human-owned manager accounts
# =============================================================================
# Lets a real manager account (e.g. one of the arena-filler accounts) run itself.
# The account keeps its identity, its warriors and its themes. The owner still
# creates replacement warriors by hand. The autopilot only touches the settings a
# manager is allowed to change (strategies, training, gear blanks), never stats.
#
# What it does, once per turn, on each enabled team's upload:
#   1. NEW warriors (a fresh replacement still on the default one-row strategy
#      and an empty training queue): pick the closest-fitting ai_brain archetype
#      for the warrior's real race/stats/weapon, then set strategies and training.
#      Gear is only filled where it was left blank (the owner's choices stand).
#   2. EXISTING warriors (only when the upload is an auto-carry, i.e. the owner
#      did not upload by hand this turn): make sure the fatigue rows exist,
#      fill an empty training queue, and rework a warrior that is losing, using
#      the brain's league-wide evidence (strategy package / armor tier / training).
#      Weapons are never swapped.
#
# Safety:
#   * (Updated) Autopilot teams are fully managed even when the owner uploads by hand:
#     the owner only builds replacements (attributes, race/gender, name); the AI sets
#     their strategies, training and whole loadout, and keeps every warrior's strategy,
#     training slots, armor and weapons tuned from then on.
#   * (old note, superseded) A manual upload wins. On a manually uploaded team only brand-new warriors
#     are configured.
#   * "hold" (whole manager, or per team) freezes the AI completely.
#   * dry_run logs what WOULD change and changes nothing.
#   * Every decision is appended to saves/league/autopilot_log.jsonl.
#   * Nothing here can fail a turn: the server wraps run() in try/except.
#
# Config: saves/league/autopilot.json (hand-editable, see DEFAULT_CONFIG).
# Per-warrior memory: saves/league/autopilot_state.json.
# =============================================================================

import copy
import json
import math
import os
import random
import time
from typing import Dict, List, Optional

BASE_DIR     = os.path.dirname(os.path.abspath(__file__))
LEAGUE_DIR   = os.path.join(BASE_DIR, "saves", "league")
CONFIG_FILE  = os.path.join(LEAGUE_DIR, "autopilot.json")
STATE_FILE   = os.path.join(LEAGUE_DIR, "autopilot_state.json")
LOG_FILE     = os.path.join(LEAGUE_DIR, "autopilot_log.jsonl")

DEFAULT_CONFIG = {
    "enabled": False,      # master switch
    "dry_run": True,       # log only, change nothing
    "new_warrior_max_fights": 0,   # a default-setup, empty-training warrior with <= this many fights
                                   # still gets the full new-warrior setup (0 = never fought only)
    "rebuild_default": True,       # a warrior that comes back at the default setup (one default row, empty
                                   # training), e.g. from a stale client upload, is rebuilt at ANY fight count.
                                   # Overrides new_warrior_max_fights. Set false to turn this off.
    "auto_replace": False,         # after each turn, fill the empty slots of these accounts' teams by itself (race, stats,
                                   # name; see auto_replace.py). Honours dry_run. Per-manager override: "auto_replace": false.
    "challenges": True,            # the AI also issues challenges for these accounts
    "challenges_per_manager": 3,   # challenges per manager per turn, spread over their teams (max 1 per warrior).
                                   # Per-manager override: "challenges_per_turn": N, or "challenges": false to switch off.
    "managers": {
        # "36": {"name": "Cyrus The Virus", "enabled": true, "hold": false,
        #        "teams": [100, 143],          # optional; default = all of the manager's teams
        #        "hold_teams": [],             # teams the AI must leave alone
        #        "archetype_pool": []}         # optional theme: restrict to these archetype keys
    },
}

MAX_SKILL_LEVEL = 9


# ---------------------------------------------------------------------------
# config / state / log
# ---------------------------------------------------------------------------

def _read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def load_config() -> dict:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg.update(_read_json(CONFIG_FILE, {}) or {})
    return cfg


def _log(entry: dict):
    try:
        os.makedirs(LEAGUE_DIR, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception as e:
        print(f"  [AUTOPILOT] could not write log: {e}")


# ---------------------------------------------------------------------------
# archetype inference for a warrior the owner built
# ---------------------------------------------------------------------------

_STATS = ("strength", "dexterity", "constitution", "intelligence", "presence", "size")


def infer_archetype(w: dict, pool_keys: Optional[List[str]] = None) -> dict:
    """Closest ai_brain archetype to a real warrior (race, stat shape, weapon class)."""
    from ai_brain import ARCHETYPES, _WEAPON_CLASS
    cands = [a for k, a in ARCHETYPES.items() if not pool_keys or k in pool_keys] or list(ARCHETYPES.values())
    vec = [float(w.get(s, 0) or 0) for s in _STATS]
    nv = math.sqrt(sum(x * x for x in vec)) or 1.0
    primary = w.get("primary_weapon") or ""
    best, best_score = None, -1e9
    for a in cands:
        wt = [float(a["stat_weights"].get(s, 1)) for s in _STATS]
        nw = math.sqrt(sum(x * x for x in wt)) or 1.0
        cos = sum(x * y for x, y in zip(vec, wt)) / (nv * nw)
        score = 4.0 * cos
        if w.get("race") in a["races"]:
            score += 2.0
        if primary in _WEAPON_CLASS.get(a["weapon_class"], []):
            score += 1.5
        if score > best_score:
            best, best_score = a, score
    return best


def _is_default_row(r: dict) -> bool:
    return ((r.get("trigger") or "").strip() in ("Always", "Always (Default Loop)")
            and r.get("style") == "Strike" and int(r.get("activity", 5)) == 5)


def is_unconfigured(w: dict, max_fights: int = 0) -> bool:
    """A freshly created replacement: default one-row strategy, empty training, and at most
    `max_fights` fights (0 = never fought; config "new_warrior_max_fights" raises it so a warrior
    that already fought a turn on the default setup can still be set up). A warrior the owner
    configured (non-default strategy or any training) never qualifies."""
    strats = w.get("strategies") or []
    default_strats = (not strats) or (len(strats) == 1 and _is_default_row(strats[0]))
    return bool(default_strats and not (w.get("trains") or [])
                and int(w.get("total_fights", 0) or 0) <= max(0, int(max_fights or 0)))


# ---------------------------------------------------------------------------
# changes (all return a list of human-readable descriptions)
# ---------------------------------------------------------------------------

def _pick_trains(w: dict, arch: dict) -> List[str]:
    from ai_brain import _weapon_skill_key
    skills = w.get("skills") or {}
    out = []
    wk = _weapon_skill_key(w.get("primary_weapon")) if w.get("primary_weapon") not in (None, "Open Hand") else None
    for k in ([wk] if wk else []) + list(arch.get("train", [])):
        if not k or k in out:
            continue
        if k in skills and int(skills.get(k, 0) or 0) >= MAX_SKILL_LEVEL:
            continue
        out.append(k)
        if len(out) == 3:
            break
    return out


def _refresh_trains(w: dict, arch: dict) -> List[str]:
    """Keep the 3 training slots useful: drop skills already at max level, then refill
    from the weapon skill + the archetype's focus list. Returns descriptions of changes."""
    from ai_brain import _weapon_skill_key
    skills = w.get("skills") or {}
    cur = [k for k in (w.get("trains") or []) if k]
    keep = []
    for k in cur:
        if k not in keep and not (k in skills and int(skills.get(k, 0) or 0) >= MAX_SKILL_LEVEL):
            keep.append(k)
    wk = _weapon_skill_key(w.get("primary_weapon")) if w.get("primary_weapon") not in (None, "Open Hand") else None
    for k in ([wk] if wk else []) + list(arch.get("train", [])):
        if len(keep) >= 3:
            break
        if not k or k in keep:
            continue
        if k in skills and int(skills.get(k, 0) or 0) >= MAX_SKILL_LEVEL:
            continue
        keep.append(k)
    if keep != cur and keep:
        w["trains"] = keep
        return [f"training slots updated {cur} -> {keep}"]
    return []


def _fill_gear(w: dict, arch: dict, force: bool = False) -> List[str]:
    """Fill blank gear. With force=True (a brand-new replacement the owner only built
    attributes for) the whole loadout is chosen by the AI; otherwise owner picks stand."""
    from armor import ARMOR_TIERS, HELM_TIERS, can_wear_armor
    changes = []
    is_dw = (w.get("race") == "Dwarf")
    if force:
        w["armor"] = "None"
        w["helm"] = "None"
        w["primary_weapon"] = "Open Hand"
        w["secondary_weapon"] = "Open Hand"
    if (w.get("armor") or "None") == "None":
        order = list(ARMOR_TIERS)
        pref = arch.get("armor", "Leather")
        start = order.index(pref) if pref in order else 1
        for i in range(start, -1, -1):
            if can_wear_armor(order[i], w.get("strength", 10), is_dw)[0]:
                w["armor"] = order[i]
                changes.append(f"armor -> {order[i]}")
                break
    if (w.get("helm") or "None") == "None":
        w["helm"] = HELM_TIERS[min(1, len(HELM_TIERS) - 1)]
        changes.append(f"helm -> {w['helm']}")
    if (w.get("primary_weapon") or "Open Hand") == "Open Hand":
        try:
            from warrior import Warrior
            from ai import _best_wieldable_weapon
            from ai_brain import _WEAPON_CLASS
            wo = Warrior.from_dict(copy.deepcopy(w))
            prim = _best_wieldable_weapon(wo, _WEAPON_CLASS.get(arch["weapon_class"], _WEAPON_CLASS["medium"]))
            if prim != "Open Hand":
                w["primary_weapon"] = prim
                changes.append(f"primary weapon -> {prim}")
                from weapons import get_weapon
                if (w.get("secondary_weapon") or "Open Hand") == "Open Hand" and not get_weapon(prim).two_hand:
                    from ai_brain import _SECONDARY_CLASS
                    sec = _best_wieldable_weapon(
                        wo, _SECONDARY_CLASS.get(arch.get("secondary_class", "none"), ["Open Hand"]),
                        allow_open_hand=True)
                    if sec != "Open Hand":
                        w["secondary_weapon"] = sec
                        changes.append(f"secondary weapon -> {sec}")
        except Exception as e:
            changes.append(f"(weapon fill skipped: {e})")
    return changes


def setup_new_warrior(w: dict, rng: random.Random, pool_keys=None, arch_key=None) -> List[str]:
    """Fit strategies/training/blank gear. arch_key reuses the archetype this warrior was given
    before (so a rebuild keeps the same identity) instead of inferring it again."""
    from ai_brain import _package, ARCHETYPES, fit_styles_to_weapon
    arch = ARCHETYPES.get(arch_key) if arch_key else None
    arch = arch or infer_archetype(w, pool_keys)
    pack = arch["style_package"]
    changes = [f"new warrior: fitted archetype '{arch['key']}', strategy package '{pack}'"]
    w["strategies"] = _package(pack, rng)
    trains = _pick_trains(w, arch)
    if trains:
        w["trains"] = trains
        changes.append(f"trains -> {trains}")
    changes += _fill_gear(w, arch, force=int(w.get("total_fights", 0) or 0) == 0)
    # styles are fitted AFTER the weapon is chosen, so they match what the warrior carries
    fixed = fit_styles_to_weapon(w["strategies"], w.get("primary_weapon"))
    if fixed:
        changes.append(f"styles fitted to {w.get('primary_weapon')}: " + ", ".join(fixed))
    return changes


def _swap_weapon(w: dict, arch: dict, ws: dict, brain) -> Optional[str]:
    """Move a losing warrior to a different weapon he can wield (best trained skill and
    best league evidence first). Fixes the secondary and the training queue to match."""
    from warrior import Warrior
    from ai_brain import _WEAPON_CLASS, _SECONDARY_CLASS, _wieldable_candidates, _weapon_skill_key
    from ai import _best_wieldable_weapon
    from weapons import get_weapon
    wo = Warrior.from_dict(copy.deepcopy(w))
    cur = w.get("primary_weapon") or "Open Hand"
    tried = set(ws.get("tried_weapons", [])) | {cur}
    own = _WEAPON_CLASS.get(arch["weapon_class"], [])
    prefs = list(dict.fromkeys(own + [x for c in _WEAPON_CLASS.values() for x in c]))
    cands = [c for c in _wieldable_candidates(wo, prefs) if c not in tried]
    if not cands:
        return None
    skills = w.get("skills") or {}

    def score(n):
        est, _ = brain._estimate("aw", arch["key"], n)
        return int(skills.get(_weapon_skill_key(n), 0) or 0) * 0.05 + est + (0.1 if n in own else 0.0)

    new = max(cands, key=score)
    old_key = _weapon_skill_key(cur) if cur != "Open Hand" else None
    w["primary_weapon"] = new
    ws["tried_weapons"] = list(tried | {new})
    note = f"weapon {cur} -> {new}"
    try:
        if get_weapon(new).two_hand:
            w["secondary_weapon"] = "Open Hand"
        elif (w.get("secondary_weapon") or "Open Hand") == "Open Hand":
            sec = _best_wieldable_weapon(wo, _SECONDARY_CLASS.get(arch.get("secondary_class", "none"), ["Open Hand"]),
                                         allow_open_hand=True)
            if sec != "Open Hand":
                w["secondary_weapon"] = sec
                note += f", secondary -> {sec}"
    except Exception:
        pass
    new_key = _weapon_skill_key(new)
    tr = [k for k in (w.get("trains") or []) if k != old_key]
    if new_key and new_key not in tr and not (int(skills.get(new_key, 0) or 0) >= MAX_SKILL_LEVEL):
        tr.insert(0, new_key)
    w["trains"] = tr[:3]
    return note


def _refit_styles(w: dict) -> str:
    """After a weapon change, swap any strategy style the new weapon does not suit."""
    from ai_brain import fit_styles_to_weapon
    fixed = fit_styles_to_weapon(w.get("strategies") or [], w.get("primary_weapon"))
    return ("; styles refitted to the new weapon (" + ", ".join(fixed) + ")") if fixed else ""


def tune_existing_warrior(w: dict, state: dict, rng: random.Random, pool_keys=None) -> List[str]:
    """Light-touch maintenance. Returns descriptions of what changed."""
    from ai_brain import (get_brain, ensure_fatigue_rows, _package, _weapon_skill_key,
                          ALL_PACKAGES, TRAIN_VARIANTS, ADAPT_MIN_FIGHTS, ADAPT_COOLDOWN,
                          ADAPT_LOSING_BELOW, ADAPT_MARGIN, ADAPT_MIN_EVIDENCE)
    from armor import ARMOR_TIERS, can_wear_armor
    changes = []
    wid = str(w.get("warrior_id"))
    ws = state.setdefault(wid, {})
    if "archetype" not in ws:
        ws["archetype"] = infer_archetype(w, pool_keys)["key"]
    arch_key = ws["archetype"]

    # 1. fatigue rows (endurance 0 = a lost fight)
    rows = w.get("strategies") or []
    if rows and ensure_fatigue_rows(rows):
        changes.append("added/fixed the fatigue (very tired) strategy row")
    w["strategies"] = rows or w.get("strategies")

    # 1b. every turn: swap any style the current weapon does not suit (Bash with a spear,
    # Lunge with a mace...). Only mismatched rows change, so this is a no-op when all is well.
    fixed = _refit_styles(w)
    if fixed:
        changes.append("styles fitted to " + str(w.get("primary_weapon")) + fixed.replace("; styles refitted to the new weapon", ""))

    # 2. training slots: refill empties, replace skills that hit max level
    from ai_brain import ARCHETYPES
    changes += _refresh_trains(w, ARCHETYPES[arch_key])

    # 3. rework a losing warrior (same thresholds as AIBrain.adapt_team)
    fights = int(w.get("total_fights", 0) or 0)
    wins, losses = int(w.get("wins", 0) or 0), int(w.get("losses", 0) or 0)
    if (fights < ADAPT_MIN_FIGHTS or (wins + losses) == 0
            or wins / (wins + losses) >= ADAPT_LOSING_BELOW
            or fights - int(ws.get("adapted_at", -99)) < ADAPT_COOLDOWN):
        return changes
    brain = get_brain()
    arch = ARCHETYPES[arch_key]
    options = []
    cur_pack = ws.get("stratpack")
    if cur_pack:
        cur_est, _ = brain._estimate("ap", arch_key, cur_pack)
        for pk in ALL_PACKAGES + ("berserker",):
            if pk != cur_pack:
                est, n = brain._estimate("ap", arch_key, pk)
                if n >= ADAPT_MIN_EVIDENCE and est - cur_est >= ADAPT_MARGIN:
                    options.append((est - cur_est, "pack", pk, f"strategy package {cur_pack} -> {pk}"))
    order = list(ARMOR_TIERS)
    cur_arm = w.get("armor")
    is_dw = (w.get("race") == "Dwarf")
    if cur_arm in order:
        ci = order.index(cur_arm)
        cur_est, _ = brain._estimate("ar", arch_key, cur_arm)
        for j in (ci - 1, ci + 1):
            if 0 <= j < len(order) and can_wear_armor(order[j], w.get("strength", 10), is_dw)[0]:
                est, n = brain._estimate("ar", arch_key, order[j])
                if n >= ADAPT_MIN_EVIDENCE and est - cur_est >= ADAPT_MARGIN:
                    options.append((est - cur_est, "armor", order[j], f"armor {cur_arm} -> {order[j]}"))
    cur_tr = ws.get("train", "base")
    cur_est, _ = brain._estimate("tr", arch_key, cur_tr)
    for tv in TRAIN_VARIANTS:
        if tv != cur_tr:
            est, n = brain._estimate("tr", arch_key, tv)
            if n >= ADAPT_MIN_EVIDENCE and est - cur_est >= ADAPT_MARGIN:
                options.append((est - cur_est, "train", tv, f"training focus {cur_tr} -> {tv}"))
    cw = w.get("primary_weapon") or "Open Hand"
    cur_est, _ = brain._estimate("aw", arch_key, cw)
    from ai_brain import _wieldable_candidates, _WEAPON_CLASS
    try:
        from warrior import Warrior
        _wo = Warrior.from_dict(copy.deepcopy(w))
        for n_ in _wieldable_candidates(_wo, _WEAPON_CLASS.get(arch["weapon_class"], [])):
            if n_ != cw and n_ not in ws.get("tried_weapons", []):
                est, n = brain._estimate("aw", arch_key, n_)
                if n >= ADAPT_MIN_EVIDENCE and est - cur_est >= ADAPT_MARGIN:
                    options.append((est - cur_est, "weapon", n_, f"weapon {cw} -> {n_}"))
    except Exception:
        pass
    options.sort(key=lambda o: -o[0])
    # No league evidence strong enough: still do SOMETHING, rotating through the levers
    # (strategy package -> armor -> weapon -> training) so a losing warrior is never left alone.
    fallback = ["pack", "armor", "weapon", "train"]
    k0 = int(ws.get("adapt_n", 0)) % len(fallback)
    plan = [(o[1], o[2], o[3]) for o in options] + [(k, None, None) for k in fallback[k0:] + fallback[:k0]]

    def apply(kind, val, text):
        if kind == "pack":
            if val is None:
                tried = [p for p in ws.get("tried_packs", []) if p != cur_pack]
                cands = [p for p in ALL_PACKAGES if p != cur_pack and p not in tried]
                if not cands:
                    tried, cands = [], [p for p in ALL_PACKAGES if p != cur_pack]
                val = max(cands, key=lambda p: brain._estimate("ap", arch_key, p)[0])
                ws["tried_packs"] = tried + [val]
                text = f"strategy package {cur_pack or 'custom'} -> {val}"
            w["strategies"] = _package(val, rng, weapon=w.get("primary_weapon"))
            ws["stratpack"] = val
            return text
        if kind == "armor":
            if val is None:
                if cur_arm not in order:
                    return None
                ci = order.index(cur_arm)
                tried = set(ws.get("tried_armor", []))
                cands = [order[j] for j in (ci + 1, ci - 1)
                         if 0 <= j < len(order) and order[j] not in tried
                         and can_wear_armor(order[j], w.get("strength", 10), is_dw)[0]]
                if not cands:
                    ws["tried_armor"] = []
                    return None
                val = cands[0]
                ws["tried_armor"] = list(tried | {cur_arm})
                text = f"armor {cur_arm} -> {val}"
            w["armor"] = val
            return text
        if kind == "weapon":
            if val is None:
                note = _swap_weapon(w, arch, ws, brain)
                return (note + _refit_styles(w)) if note else note
            old_w = dict(w)
            ws["tried_weapons"] = list(set(ws.get("tried_weapons", [])) | {cw})
            w["primary_weapon"] = val
            return text + _swap_weapon_fix(w, old_w, arch) + _refit_styles(w)
        if kind == "train":
            tr = list(w.get("trains") or [])
            skills = w.get("skills") or {}
            variants = [val] if val else [v for v in TRAIN_VARIANTS if v not in (cur_tr, "base")]
            for tv in variants:
                new = _weapon_skill_key(w.get("primary_weapon")) if tv == "wpn" else (None if tv == "base" else tv)
                if not new or new in tr or int(skills.get(new, 0) or 0) >= MAX_SKILL_LEVEL:
                    continue
                w["trains"] = (tr[:2] + [new]) if len(tr) >= 3 else tr + [new]
                ws["train"] = tv
                return text or f"training focus {cur_tr} -> {tv}"
            return None
        return None

    for kind, val, text in plan:
        done = apply(kind, val, text)
        if done:
            ws["adapted_at"] = fights
            ws["adapt_n"] = int(ws.get("adapt_n", 0)) + 1
            changes.append(f"losing ({wins}-{losses}): {done}")
            break
    return changes


def _swap_weapon_fix(w: dict, old: dict, arch: dict) -> str:
    """After the primary weapon was set directly (evidence-based swap), fix secondary/training."""
    from ai_brain import _weapon_skill_key, _SECONDARY_CLASS
    from ai import _best_wieldable_weapon
    from weapons import get_weapon
    from warrior import Warrior
    note = ""
    new = w["primary_weapon"]
    try:
        if get_weapon(new).two_hand:
            w["secondary_weapon"] = "Open Hand"
        elif (w.get("secondary_weapon") or "Open Hand") == "Open Hand":
            sec = _best_wieldable_weapon(Warrior.from_dict(copy.deepcopy(w)),
                                         _SECONDARY_CLASS.get(arch.get("secondary_class", "none"), ["Open Hand"]),
                                         allow_open_hand=True)
            if sec != "Open Hand":
                w["secondary_weapon"] = sec
                note = f", secondary -> {sec}"
    except Exception:
        pass
    ok = _weapon_skill_key(old.get("primary_weapon")) if old.get("primary_weapon") not in (None, "Open Hand") else None
    nk = _weapon_skill_key(new)
    skills = w.get("skills") or {}
    tr = [k for k in (w.get("trains") or []) if k != ok]
    if nk and nk not in tr and int(skills.get(nk, 0) or 0) < MAX_SKILL_LEVEL:
        tr.insert(0, nk)
    w["trains"] = tr[:3]
    return note


# ---------------------------------------------------------------------------
# validation: every field we touch must pass the same cleaner the upload guard uses
# ---------------------------------------------------------------------------

def _validate(w: dict, original: dict, lookups: dict):
    from upload_guard import clean_settings
    keys = ("armor", "helm", "primary_weapon", "secondary_weapon", "trains", "strategies")
    cleaned = clean_settings({k: w.get(k) for k in keys if k in w}, original, lookups)
    for k, v in cleaned.items():
        w[k] = v


# ---------------------------------------------------------------------------
# challenges
# ---------------------------------------------------------------------------

def _load_target_pool() -> List[dict]:
    """Every living normal-arena warrior that may fight this turn (human teams from
    saves/teams plus the league's AI teams), as light dicts with a Warrior object."""
    import glob
    from warrior import Warrior, get_warrior_tier
    pool = []

    def add(team: dict):
        if not isinstance(team, dict) or team.get("auto_upload_enabled") is False:
            return
        for w in (team.get("warriors") or []):
            if (not isinstance(w, dict) or w.get("is_dead") or w.get("is_retired")
                    or w.get("is_promoted") or w.get("ascended_to_monster")
                    or (w.get("current_arena") or "normal") != "normal" or not w.get("name")):
                continue
            try:
                wo = Warrior.from_dict(copy.deepcopy(w))
                pool.append({"name": w["name"], "manager": str(team.get("manager_name", "")).lower(),
                             "team_name": str(team.get("team_name", "")).lower(),
                             "team_id": team.get("team_id"), "obj": wo, "tier": get_warrior_tier(wo)})
            except Exception:
                continue

    for fp in glob.glob(os.path.join(BASE_DIR, "saves", "teams", "team_*.json")):
        add(_read_json(fp, None))
    try:
        from ai_league_teams import _load_all
        for t in _load_all():
            add(t)
    except Exception:
        pass
    return pool


def _plan_challenges(manager_teams: List[dict], budget: int, pool: List[dict],
                     rng: random.Random) -> List[tuple]:
    """Pick up to `budget` (team_dict, slot_key, warrior_dict, target_name) for one manager.
    One challenge per warrior, never against the manager's own other teams, each
    target used once. Warriors the owner already gave challenges are left alone."""
    from warrior import Warrior, get_warrior_tier, challenge_tier_allowed
    from matchmaking import _warrior_rating
    # Matchmaking finds a target by SUBSTRING of warrior, team or manager name, so only name
    # warriors whose name appears nowhere else (otherwise the challenge could hit someone else).
    all_names = [t["name"].lower() for t in pool] + [t["team_name"] for t in pool] + [t["manager"] for t in pool]
    ambiguous = {t["name"] for t in pool
                 if sum(1 for n in all_names if t["name"].lower() in n) > 1}
    mgr_names = {str(t.get("manager_name", "")).lower() for t in manager_teams}
    mgr_team_ids = {t.get("team_id") for t in manager_teams}
    cands = []
    for team in manager_teams:
        chal = team.get("challenges") if isinstance(team.get("challenges"), dict) else {}
        for slot, w in enumerate(team.get("warriors") or []):
            if (not isinstance(w, dict) or w.get("is_dead") or w.get("is_retired")
                    or w.get("is_promoted") or (w.get("current_arena") or "normal") != "normal"):
                continue
            key = str(w.get("slot_index", slot))
            if chal.get(key) or chal.get(str(slot)):
                continue          # the owner already set a challenge for this warrior
            try:
                wo = Warrior.from_dict(copy.deepcopy(w))
            except Exception:
                continue
            cands.append((team, key, w, wo))
    rng.shuffle(cands)
    used_targets, plan = set(), []
    for team, key, w, wo in cands:
        if len(plan) >= budget:
            break
        mytier, myrate = get_warrior_tier(wo), _warrior_rating(wo)
        scored = []
        for t in pool:
            if (t["manager"] in mgr_names or t["team_id"] in mgr_team_ids
                    or t["name"] in used_targets or t["name"] in ambiguous or not challenge_tier_allowed(mytier, t["tier"])):
                continue
            tw = t["obj"]
            # fair and winnable: similar rating/experience; our Presence helps it go through
            score = (-abs(_warrior_rating(tw) - myrate) / 10.0
                     - 0.3 * abs(int(tw.total_fights) - int(wo.total_fights)) / 5.0
                     + 0.05 * (wo.presence - tw.presence) + rng.uniform(-1.0, 1.0))
            scored.append((score, t))
        if not scored:
            continue
        scored.sort(key=lambda x: -x[0])
        target = scored[0][1]
        used_targets.add(target["name"])
        plan.append((team, key, w, target["name"]))
    return plan


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

def _team_enabled(mcfg: dict, team_id) -> bool:
    if not mcfg.get("enabled", True) or mcfg.get("hold"):
        return False
    tid = str(team_id)
    if tid in [str(t) for t in mcfg.get("hold_teams", [])]:
        return False
    teams = mcfg.get("teams")
    return (not teams) or tid in [str(t) for t in teams]


def is_autopilot_team(manager_id, team_id) -> bool:
    """True when this manager/team is currently run by the live (non dry-run) autopilot.
    The server tags the turn result with it so the client adopts the AI's settings."""
    try:
        cfg = load_config()
        if not cfg.get("enabled") or cfg.get("dry_run", True):
            return False
        mcfg = (cfg.get("managers") or {}).get(str(manager_id))
        return bool(mcfg is not None and _team_enabled(mcfg, team_id))
    except Exception:
        return False


def run(uploads: Dict[str, dict], turn_num: int, save_upload=None) -> List[str]:
    """Apply the autopilot to the human uploads in `uploads` (mutated in place).
    save_upload(turn_num, manager_id, data) persists a changed upload.
    Returns a summary line per changed warrior."""
    cfg = load_config()
    if not cfg.get("enabled"):
        return []
    dry = bool(cfg.get("dry_run", True))
    managers = cfg.get("managers") or {}
    if not managers:
        return []

    from upload_guard import build_lookups
    lookups = build_lookups()
    state = _read_json(STATE_FILE, {})
    summary = []

    for key, up in list(uploads.items()):
        mid = str(up.get("manager_id") or "")
        if mid.startswith("ai_") or mid not in managers:
            continue
        team = up.get("team")
        if not isinstance(team, dict):
            continue
        mcfg = managers[mid]
        tid = up.get("team_id") or team.get("team_id")
        if not _team_enabled(mcfg, tid):
            continue

        pool_keys = mcfg.get("archetype_pool") or None
        # Per-manager override, else the global value (default 0 = only never-fought warriors).
        new_max_fights = mcfg.get("new_warrior_max_fights", cfg.get("new_warrior_max_fights", 0))
        if mcfg.get("rebuild_default", cfg.get("rebuild_default", True)):
            new_max_fights = 10 ** 9   # any fight count: a default, untrained warrior is rebuilt
        work = copy.deepcopy(team) if dry else team
        touched = False

        for slot, w in enumerate(work.get("warriors") or []):
            if not isinstance(w, dict) or w.get("is_dead") or w.get("is_retired"):
                continue
            original = copy.deepcopy(w)
            rng = random.Random(f"autopilot:{turn_num}:{w.get('warrior_id')}")
            try:
                if is_unconfigured(w, new_max_fights):
                    st = state.setdefault(str(w.get("warrior_id")), {})
                    prev_arch = st.get("archetype")
                    changes = setup_new_warrior(w, rng, pool_keys, prev_arch)
                    from ai_brain import ARCHETYPES
                    arch = ARCHETYPES.get(prev_arch) or infer_archetype(w, pool_keys)
                    if prev_arch and int(w.get("total_fights", 0) or 0) > 0:
                        changes.insert(0, "came back at the default setup (stale upload?): rebuilt")
                    st.update({"archetype": arch["key"], "stratpack": arch["style_package"],
                               "train": "base", "adapted_at": int(w.get("total_fights", 0) or 0)})
                else:
                    # Autopilot does everything a manager would, on manual uploads too:
                    # the owner only creates replacements.
                    changes = tune_existing_warrior(w, state, rng, pool_keys)
                if changes:
                    _validate(w, original, lookups)
            except Exception as e:
                changes = []
                w.clear(); w.update(original)
                _log({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "turn": turn_num, "manager": mid,
                      "team_id": tid, "warrior": original.get("name"), "error": str(e)})
                print(f"  [AUTOPILOT] {original.get('name')}: skipped ({e})")
            if changes:
                touched = True
                for c in changes:
                    _log({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "turn": turn_num, "manager": mid,
                          "team_id": tid, "slot": slot, "warrior": original.get("name"),
                          "change": c, "dry_run": dry})
                summary.append(f"{team.get('team_name', tid)} / {original.get('name')}: " + "; ".join(changes))

        if touched and not dry:
            # Counts as an owner-style upload so the 3-turn auto-run pause never trips.
            up["auto_uploaded"] = False
            up["autopilot"] = True
            up["uploaded_at"] = time.strftime("%Y-%m-%d %H:%M:%S") + " (AI autopilot)"
            if save_upload:
                try:
                    save_upload(turn_num, mid, up)
                except Exception as e:
                    print(f"  [AUTOPILOT] could not save upload for team {tid}: {e}")

    # ---- challenges (one pass per manager, across all of their uploaded teams) ----
    if cfg.get("challenges", True):
        try:
            by_mgr: Dict[str, list] = {}
            for key, up in uploads.items():
                mid = str(up.get("manager_id") or "")
                team = up.get("team")
                if mid.startswith("ai_") or mid not in managers or not isinstance(team, dict):
                    continue
                mcfg = managers[mid]
                if mcfg.get("challenges", True) is False or not _team_enabled(mcfg, up.get("team_id") or team.get("team_id")):
                    continue
                by_mgr.setdefault(mid, []).append(up)
            if by_mgr:
                pool = _load_target_pool()
                for mid, ups in by_mgr.items():
                    mcfg = managers[mid]
                    budget = int(mcfg.get("challenges_per_turn", cfg.get("challenges_per_manager", 3)) or 0)
                    if budget <= 0:
                        continue
                    work_ups = [(up, copy.deepcopy(up["team"]) if dry else up["team"]) for up in ups]
                    rng = random.Random(f"autopilot-ch:{turn_num}:{mid}")
                    plan = _plan_challenges([t for _, t in work_ups], budget, pool, rng)
                    changed_teams = set()
                    for team, slot_key, w, target in plan:
                        if not isinstance(team.get("challenges"), dict):
                            team["challenges"] = {}
                        team["challenges"][slot_key] = [target]
                        changed_teams.add(id(team))
                        _log({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "turn": turn_num, "manager": mid,
                              "team_id": team.get("team_id"), "warrior": w.get("name"),
                              "change": f"challenge -> {target}", "dry_run": dry})
                        summary.append(f"{team.get('team_name')} / {w.get('name')}: challenge -> {target}")
                    if not dry:
                        for up, t in work_ups:
                            if id(t) in changed_teams:
                                up["auto_uploaded"] = False
                                up["autopilot"] = True
                                up["uploaded_at"] = time.strftime("%Y-%m-%d %H:%M:%S") + " (AI autopilot)"
                                if save_upload:
                                    try:
                                        save_upload(turn_num, mid, up)
                                    except Exception as e:
                                        print(f"  [AUTOPILOT] could not save challenges for team {t.get('team_id')}: {e}")
        except Exception as e:
            print(f"  [AUTOPILOT] challenges skipped: {e}")

    if not dry:
        try:
            _write_json(STATE_FILE, state)
        except Exception as e:
            print(f"  [AUTOPILOT] could not save state: {e}")
    for line in summary:
        print(f"  [AUTOPILOT{' DRY-RUN' if dry else ''}] {line}")
    return summary
