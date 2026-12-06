"""rb_game.py - the game's own race rules (from races.py and weapons.py), with a bundled fallback.

The tool reads `races.py` and `weapons.py` from the game code folder when it can find them, so it always follows the
current rules. If the folder is not available (for example on another PC) it uses `game_snapshot.json`, a copy made from
the game code with `python rb_game.py --snapshot <game folder>`.

Everything here is standard library only.
"""
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SNAPSHOT = os.path.join(HERE, "game_snapshot.json")

# plain-language names for the numbers the game keeps per race
MOD_LABELS = [
    ("hp_bonus", "Hit points"), ("damage", "Damage per hit"), ("initiative", "Initiative"),
    ("dodge", "Dodge"), ("parry", "Parry"),
]
FLAG_TEXT = {
    "armor_capacity_bonus": "can carry heavier armor than STR alone allows", "shield_bonus": "extra bonus when a shield is used",
    "dual_weapon_bonus": "bonus when both hands hold weapons", "martial_combat_bonus": "stronger bare-handed fighting",
    "trains_stats_faster": "attributes improve faster with training", "fewer_perms": "fewer permanent injuries",
    "bigger_weapons_bonus": "counts as 1 STR higher for weapon weight", "thrown_mastery": "better with thrown weapons",
    "scavenger": "picks up dropped weapons", "heavy_weapon_penalty": "penalised for very heavy or two-handed weapons",
    "counterstrike_mastery": "strong bonus on successful parries and ripostes", "tactician_edge": "better against aggressive opponents",
    "natural_armor": "scales act as armor", "natural_weapon_bonus": "extra damage bare-handed (claws, tail)",
    "acrobatic_advantage": "resists knockdowns", "frenzy_ability": "once per fight at low HP, a burst of 4 attacks with no initiative roll",
    "spear_exception": "spears do not count as heavy",
}
TIER_FIELDS = ("dex_initiative_tiers", "dex_dodge_tiers", "dex_parry_tiers")


def _load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod            # dataclasses need the module registered
    spec.loader.exec_module(mod)
    return mod


def _extract(engine_dir):
    """Read race and weapon data from the game's own modules. Raises on any problem."""
    races = _load_module(os.path.join(engine_dir, "races.py"), "_bs_races")
    out = {"races": {}, "weapons": {}}
    for name, r in races.RACES.items():
        if not r.is_playable:
            continue
        m = r.modifiers
        out["races"][name] = {
            "hp_bonus": m.hp_bonus, "damage_bonus": m.damage_bonus, "damage_penalty": m.damage_penalty,
            "initiative_bonus": m.initiative_bonus, "dodge_bonus": m.dodge_bonus, "dodge_penalty": m.dodge_penalty,
            "parry_bonus": m.parry_bonus, "parry_penalty": m.parry_penalty,
            "tiers": {f: {str(k): v for k, v in getattr(m, f).items()} for f in TIER_FIELDS},
            "flags": [f for f in FLAG_TEXT if getattr(m, f, False)],
            "preferred_weapons": list(m.preferred_weapons), "weak_weapons": list(m.weak_weapons),
            "description": r.description,
        }
    ap = os.path.join(engine_dir, "armor.py")
    if os.path.exists(ap):
        try:
            if engine_dir not in sys.path:
                sys.path.append(engine_dir)               # armor.py imports weapons.py
            sys.modules.pop("weapons", None)
            am = _load_module(ap, "_bs_armor")
            out["armor"] = {k: {"name": p.name, "weight": float(p.weight), "defense": int(p.defense_value), "helm": bool(p.is_helm),
                                "ap": bool(p.ap_vulnerable), "dex": int(p.dex_penalty)} for k, p in am.ARMOR_PIECES.items()}
            out["armor_tiers"] = list(am.ARMOR_TIERS)
            out["helm_tiers"] = list(am.HELM_TIERS)
            out["armor_cap"] = {str(k): float(v) for k, v in am.ARMOR_STR_CAPACITY.items()}
        except Exception:
            pass
    try:                                                        # the game's own training chances
        if engine_dir not in sys.path:
            sys.path.append(engine_dir)
        wm_ = _load_module(os.path.join(engine_dir, "warrior.py"), "_bs_warrior")
        out["train"] = {"base": {str(k): wm_.base_training_chance(k) for k in range(3, 26)},
                        "mult": [wm_.skill_level_multiplier(g) for g in range(9)]}
    except Exception:
        pass
    wp = os.path.join(engine_dir, "weapons.py")
    if os.path.exists(wp):
        try:
            wm = _load_module(wp, "_bs_weapons")
            for key, w in wm.WEAPONS.items():
                out["weapons"][str(w.display).lower()] = {"name": w.display, "weight": float(w.weight), "two_hand": bool(w.two_hand), "category": str(w.category)}
            out["min_str"] = {str(k): wm.min_str_for_weight(k / 2.0) for k in range(0, 41)}            # one-handed, per half-point
            out["min_str_two"] = {str(k): wm.min_str_for_weight(k / 2.0, True) for k in range(0, 41)}   # two-handed
        except Exception:
            out["weapons"] = {}
    return out


class Game:
    def __init__(self, data, source):
        self.data, self.source = data, source
        self.races = data["races"]
        self.weapons = data.get("weapons", {})
        self.armor = data.get("armor", {})
        self._acap = {int(k): v for k, v in data.get("armor_cap", {}).items()}
        self._min_str = {int(k): v for k, v in data.get("min_str", {}).items()}
        self._min_str_two = {int(k): v for k, v in data.get("min_str_two", {}).items()}

    # ---- numbers
    def net(self, race):
        m = self.races.get(race)
        if not m:
            return None
        return {"hp_bonus": m["hp_bonus"], "damage": m["damage_bonus"] - m["damage_penalty"],
                "initiative": m["initiative_bonus"],
                "dodge": m["dodge_bonus"] - m["dodge_penalty"], "parry": m["parry_bonus"] - m["parry_penalty"]}

    def train_bonus(self, race):
        m = self.races.get(race, {})
        return 7.0 if "trains_stats_faster" in m.get("flags", []) else (3.0 if race == "Half-Orc" else 0.0)

    def tier_reduction(self, race, field, dex):
        """The DEX-tier penalty reduction the game gives this race at this DEX (highest tier reached)."""
        tiers = self.races.get(race, {}).get("tiers", {}).get(field, {})
        best = 0
        for threshold, val in tiers.items():
            if dex >= int(threshold):
                best = max(best, val)
        return best

    def dex_tier_total(self, race, dex):
        return sum(self.tier_reduction(race, f, dex) for f in TIER_FIELDS)

    def max_hp(self, race, strength, con, size):
        import math
        return math.ceil((size + strength + con * 2.5) * 1.8) + self.races.get(race, {}).get("hp_bonus", 0)

    def weapon_weight(self, name):
        w = self.weapons.get(str(name).lower())
        return w["weight"] if w else None

    def heavy_penalty(self, race, weapon):
        """True when the game penalises this race for this weapon (combat.py: Goblins and Tabaxi with weapons of weight 4.0 or more,
        or two-handed weapons used two-handed; spears are exempt for Tabaxi). The penalty is -10 to hit and -10 dodge."""
        m = self.races.get(race, {})
        w = self.weapons.get(str(weapon).lower())
        if not w or "heavy_weapon_penalty" not in m.get("flags", []):
            return False
        heavy = w["weight"] >= 4.0 or w.get("two_hand", False)
        if heavy and "spear_exception" in m.get("flags", []) and w.get("category") == "Polearm/Spear":
            return False
        return heavy

    def under_strength(self, race, weapon, strength):
        need = self.min_strength(weapon)
        if need is None:
            return False
        eff = strength + (1 if "bigger_weapons_bonus" in self.races.get(race, {}).get("flags", []) else 0)
        return eff < need

    # ---- armor and helms
    def armor_capacity(self, strength):
        return self._acap.get(max(3, min(25, int(strength))), 0.0)

    def armor_penalty(self, name, race, strength):
        """Under-strength penalty fraction for a piece (0 = none, 1 = unusable); mirrors armor.armor_penalty_factor."""
        p = self.armor.get(name)
        if not p or p["name"] == "None":
            return 0.0
        cap = self.armor_capacity(strength)
        if p["weight"] <= cap:
            return 0.0
        if race == "Dwarf" and not p["helm"]:
            idx = -1
            tiers = self.data.get("armor_tiers", [])
            for i, t in enumerate(tiers):
                if self.armor[t]["weight"] <= cap:
                    idx = i
            nxt = tiers[min(len(tiers) - 1, idx + 1)]
            if p["weight"] <= self.armor[nxt]["weight"]:
                return 0.0
        if cap <= 0:
            return 1.0
        return min(1.0, (p["weight"] - cap) / cap)

    def armor_note(self, name, race, strength):
        p = self.armor.get(name)
        if not p:
            return ""
        pen = self.armor_penalty(name, race, strength)
        bits = ["defense %d" % p["defense"], "weighs %g (STR %d carries %g)" % (p["weight"], strength, self.armor_capacity(strength))]
        if p["dex"]:
            bits.append("costs %d DEX for dodge and initiative" % p["dex"])
        if p["ap"]:
            bits.append("armor-piercing weapons do extra damage against it")
        if pen > 0:
            bits.append("UNDER-STRENGTH, %d%% penalty" % int(pen * 100))
        elif race == "Dwarf" and p["weight"] > self.armor_capacity(strength):
            bits.append("allowed by the Dwarf armor bonus")
        return ", ".join(bits)

    def min_strength(self, name):
        """Smallest STR that wields this weapon with no penalty (two-handed weapons use the two-handed table)."""
        w = self.weapons.get(str(name).lower())
        if not w or not self._min_str:
            return None
        key = min(40, max(0, int(round(w["weight"] * 2))))
        table = self._min_str_two if w.get("two_hand") else self._min_str
        return table.get(key)

    # ---- text for the window
    def benefit_lines(self, race, final):
        """Plain-language list of what the game gives this race, and how the build interacts with it."""
        m, n = self.races.get(race), self.net(race)
        if not m:
            return []
        out = []
        parts = []
        for key, label in MOD_LABELS:
            v = n[key]
            if v:
                parts.append("%s %+d" % (label.lower(), v))
        if parts:
            out.append("Built-in: " + ", ".join(parts) + ".")
        hp = self.max_hp(race, final["strength"], final["constitution"], final["size"])
        out.append("Hit points for this build: about %d (formula: (SIZ + STR + 2.5 x CON) x 1.8, plus the race bonus of %+d)." %
                   (hp, m["hp_bonus"]))
        for f in m["flags"]:
            out.append("Ability: " + FLAG_TEXT[f] + ".")
        steps = sorted({int(k) for f in TIER_FIELDS for k in m["tiers"].get(f, {})})
        if steps:
            dex = final["dexterity"]
            reached = [t for t in steps if dex >= t]
            ahead = [t for t in steps if dex > 0 and t > dex]
            txt = "DEX steps: %s gets better dodge, parry and initiative at DEX %s. This build's DEX %d has reached %s" % (
                race, ", ".join(str(t) for t in steps), dex, ("the step at %d" % reached[-1]) if reached else "no step yet")
            if ahead:
                txt += "; the next step is at DEX %d" % ahead[0]
            out.append(txt + ".")
        return out

    def weapon_note(self, race, weapon, final):
        """Short remark on how well a weapon suits this race and this build's strength."""
        m = self.races.get(race, {})
        bits = []
        low = str(weapon).lower()
        if self.heavy_penalty(race, weapon):
            bits.append("HEAVY WEAPON PENALTY: a %s loses 10 to hit and 10 dodge with this weapon" % race)
        gw = self.weapons.get(low)
        if (gw and "spear_exception" in m.get("flags", []) and gw.get("category") == "Polearm/Spear"
                and (gw["weight"] >= 4.0 or gw.get("two_hand"))):
            bits.append("a spear, so the heavy-weapon penalty does not apply to a %s" % race)
        if any(low == w.lower() for w in m.get("preferred_weapons", [])):
            bits.append("favoured by the race")
        if any(low == w.lower() for w in m.get("weak_weapons", [])):
            bits.append("a weak choice for the race")
        need = self.min_strength(weapon)
        if need is not None:
            eff = final["strength"] + (1 if "bigger_weapons_bonus" in m.get("flags", []) else 0)
            bits.append("needs STR %d, this build has %d%s" % (need, eff, "" if eff >= need else " (under-strength penalty)"))
        return ", ".join(bits)


_cache = {}


def load(engine_dir=None):
    """The game rules: from the game code folder if it has races.py, otherwise from the bundled snapshot."""
    key = os.path.normcase(os.path.abspath(engine_dir)) if engine_dir else ""
    if key in _cache:
        return _cache[key]
    game = None
    if engine_dir and os.path.exists(os.path.join(engine_dir, "races.py")):
        try:
            game = Game(_extract(engine_dir), "game code in %s" % engine_dir)
        except Exception:
            game = None
    if game is None and os.path.exists(SNAPSHOT):
        try:
            with open(SNAPSHOT, encoding="utf-8") as f:
                game = Game(json.load(f), "bundled copy of the race rules")
        except (OSError, ValueError):
            game = None
    _cache[key] = game
    return game


def default_engine_dir():
    for rel in (("..",), ("..", "..")):
        p = os.path.normpath(os.path.join(HERE, *rel))
        if os.path.exists(os.path.join(p, "races.py")):
            return p
    return ""


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--snapshot":
        data = _extract(sys.argv[2])
        with open(SNAPSHOT, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        print("wrote", SNAPSHOT, len(data["races"]), "races,", len(data["weapons"]), "weapons")
