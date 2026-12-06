"""Access to rules_data.json / style_skills.json (generated/hand-kept knowledge, see RULES_KNOWLEDGE.md)."""
import json
import os

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Rules:
    def __init__(self, root=_ROOT):
        with open(os.path.join(root, "rules_data.json"), encoding="utf-8") as f:
            self.d = json.load(f)
        with open(os.path.join(root, "style_skills.json"), encoding="utf-8") as f:
            self.style_skills = json.load(f)
        try:
            with open(os.path.join(root, "engine", "ENGINE_VERSION.json"), encoding="utf-8") as f:
                self.engine = json.load(f)
        except OSError:
            self.engine = {}
        self.weapons = self.d["weapons"]
        self._by_display = {w["display"].lower(): k for k, w in self.weapons.items()}
        self.skill_keys = list(self.d["non_weapon_skills"]) + [w["skill_key"] for w in self.weapons.values()]
        self.attributes = [a for a in self.d["attributes"] if a != "size"]
        self.promo = dict(self.d["promotion_defaults"])
        self.tiers = self.d["tiers"]

    # ---- weapons -----------------------------------------------------------------
    def weapon_key(self, name):
        """'Hand Axe' / 'hand_axe' / 'francisca' -> weapon dict key (skill key == dict key here)."""
        if not name:
            return None
        n = str(name).strip().lower()
        if n in self.weapons:
            return n
        n2 = n.replace(" ", "_").replace("&", "and")
        if n2 in self.weapons:
            return n2
        return self._by_display.get(n)

    def weapon_skill(self, name):
        k = self.weapon_key(name)
        return self.weapons[k]["skill_key"] if k else None

    def weapon_display(self, key):
        w = self.weapons.get(key)
        return w["display"] if w else key

    def in_family(self, family, weapon_name):
        k = self.weapon_key(weapon_name)
        return bool(k and k in self.d["weapon_families"].get(family, []))

    # ---- tiers -------------------------------------------------------------------
    # Display names of the ladder tiers per arena (same thresholds everywhere, only the names differ).
    # Order: champion, then highest ... lowest. Source: league_server.py newsletter tier definitions.
    ARENA_TIER_NAMES = {
        "normal": ["CHAMPION", "ELITES", "EXPERTS", "VETERANS", "ADEPTS", "INITIATES", "ROOKIES", "RECRUITS"],
        "elite": ["SOVEREIGN", "DEMIGODS", "TITANS", "SPIRELORDS", "SPIREBLADES", "SPIREGUARD", "SPIREBORN", "NEWBLOOD"],
        "veteran": ["WRAITHLORD", "DEATHLORDS", "SOULREAVERS", "SOULWARDENS", "SOULBLADES", "SOULGUARD", "SOULBOUND", "NEWDEAD"],
    }

    def tier_of(self, recognition, arena="normal"):
        """-> (tier display name for that arena, (next tier name, REC still needed) or None)."""
        order = self.tiers["order"]            # internal keys: CHAMPION first ... RECRUITS last
        names = self.ARENA_TIER_NAMES.get(arena, self.ARENA_TIER_NAMES["normal"])
        th = self.tiers["thresholds"]
        r = recognition or 0
        for t in order:
            if t == "CHAMPION":
                continue
            if t in th and r >= th[t]:
                idx = order.index(t)
                nxt = None
                if idx > 1:                    # tier above (skip CHAMPION)
                    above = order[idx - 1]
                    nxt = (names[idx - 1], th[above] - r)
                return names[idx], nxt
        return names[-1], (names[-2], th["ROOKIES"] - r)

    def race_mods(self, race):
        return (self.d["races"].get(race) or {}).get("modifiers", {})
