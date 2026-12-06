#!/usr/bin/env python3
"""
refresh_engine.py  -  DEV-ONLY.  Run this from the PlayerTools folder on the machine that has
the game source (D:\\BloodspireTestEnv).  It:

  1. copies the engine modules into PlayerTools/engine/  (a frozen snapshot used by the simulator),
  2. regenerates PlayerTools/rules_data.json (weapon/armor/race/style tables, formulas' constants),
  3. stamps engine/ENGINE_VERSION.json with the game version, date and a hash of the modules.

Run it again after every balance change, then re-validate (see RULES_KNOWLEDGE.md).

    python refresh_engine.py [path-to-game-source]      (default: the parent folder)
"""
import dataclasses
import hashlib
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(HERE))
ENGINE_DIR = os.path.join(HERE, "engine")

MODULES = ["warrior", "races", "weapons", "armor", "strategy", "combat", "narrative", "combat_debug_logger"]


def jsonable(o):
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        return {k: jsonable(v) for k, v in dataclasses.asdict(o).items()}
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set, frozenset)):
        return [jsonable(v) for v in (sorted(o) if isinstance(o, (set, frozenset)) else o)]
    if isinstance(o, (int, float, str, bool)) or o is None:
        return o
    return str(o)


def game_version():
    try:
        html = open(os.path.join(SRC, "bloodspire_client.html"), encoding="utf-8").read()
        m = re.search(r'const CLIENT_VERSION\s*=\s*"([^"]+)"', html)
        return m.group(1) if m else "unknown"
    except OSError:
        return "unknown"


def main():
    if not os.path.exists(os.path.join(SRC, "combat.py")):
        sys.exit(f"Game source not found in {SRC}")
    os.makedirs(ENGINE_DIR, exist_ok=True)
    h = hashlib.sha256()
    for m in MODULES:
        s = os.path.join(SRC, m + ".py")
        d = os.path.join(ENGINE_DIR, m + ".py")
        shutil.copy2(s, d)
        h.update(open(d, "rb").read())
    sys.path.insert(0, ENGINE_DIR)          # import the COPIED modules so the data matches the snapshot
    import warrior as W, races as R, weapons as WP, armor as A, strategy as S  # noqa: E402
    import combat as C  # noqa: E402

    rules = {
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "game_version": game_version(),
        "weapons": jsonable(WP.WEAPONS),
        "armor_pieces": jsonable(A.ARMOR_PIECES),
        "armor_tiers": list(A.ARMOR_TIERS),
        "helm_tiers": list(A.HELM_TIERS),
        "armor_str_capacity": jsonable(A.ARMOR_STR_CAPACITY),
        "races": jsonable(R.RACES),
        "playable_races": list(R.list_playable_races()),
        "weapon_families": {"slash": sorted(C.SLASH_WEAPONS), "cleave": sorted(C.CLEAVE_WEAPONS),
                            "bash": sorted(C.BASH_WEAPONS), "strike": sorted(C.STRIKE_WEAPONS)},
        "non_weapon_skills": [k for k in W.ALL_SKILLS if k not in {x.skill_key for x in WP.WEAPONS.values()}],
        "attributes": list(W.ATTRIBUTES),
        "styles": list(W.FIGHTING_STYLES),
        "triggers": list(W.TRIGGERS),
        "aim_defense_points": jsonable(W.AIM_DEFENSE_POINTS),
        "style_counter_matrix": jsonable(S.STYLE_COUNTER_MATRIX),
        "style_properties": jsonable(S.STYLE_PROPERTIES),
        "aggressive_styles": jsonable(S.AGGRESSIVE_STYLES),
        "tactical_styles": jsonable(S.TACTICAL_STYLES),
        "skill_level_names": jsonable(W.SKILL_LEVEL_NAMES),
        "training": {
            "stat_min": W.STAT_MIN, "stat_max": W.STAT_MAX,
            "max_trains_per_turn": getattr(W, "MAX_TRAINS", 3),
            "base_chance_by_stat": {str(s): W.base_training_chance(s) for s in range(W.STAT_MIN, W.STAT_MAX + 1)},
            "skill_level_multiplier_by_gains": {str(g): W.skill_level_multiplier(g) for g in range(0, 9)},
        },
        "promotion_defaults": {"min_fights": 40, "min_win_rate": 0.65, "min_trains": 45,
                               "min_soul_fights_for_elite": 10, "retire_min_fights": 50},
        "tiers": {"order": ["CHAMPION", "ELITES", "EXPERTS", "VETERANS", "ADEPTS", "INITIATES", "ROOKIES", "RECRUITS"],
                  "thresholds": {"ELITES": 87, "EXPERTS": 71, "VETERANS": 56, "ADEPTS": 41, "INITIATES": 26, "ROOKIES": 13}},
    }
    with open(os.path.join(HERE, "rules_data.json"), "w", encoding="utf-8") as f:
        json.dump(rules, f, indent=1)
    stamp = {"game_version": rules["game_version"], "generated": rules["generated"],
             "modules": MODULES, "sha256": h.hexdigest()}
    with open(os.path.join(ENGINE_DIR, "ENGINE_VERSION.json"), "w", encoding="utf-8") as f:
        json.dump(stamp, f, indent=1)
    print(f"Engine refreshed from {SRC}: game {stamp['game_version']}, {len(MODULES)} modules, "
          f"{len(rules['weapons'])} weapons, {len(rules['races'])} races.")


if __name__ == "__main__":
    main()
