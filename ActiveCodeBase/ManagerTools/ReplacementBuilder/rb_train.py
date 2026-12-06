"""rb_train.py - the game's training rules and the game-derived value of every attribute level.

Training (from warrior.py): each warrior gets 3 training sessions a turn. A skill session succeeds with a chance set by INT
(base 28% at INT 3 rising to 90% at INT 25, multiplied by 1.00 down to 0.25 as the skill level climbs); an attribute session
succeeds with a chance set by CON in the same way. Humans and Gnomes get +7, Half-Orcs +3. A success adds one level.
So INT and CON are worth more than their fight effect: they decide how fast a new warrior grows.

Prior = what the game says an attribute level is worth for a new warrior of a race:
    value(race, attribute, level) = combat worth of that level (measured in the combat engine, rb_curves.py)
                                    + career worth of the training it allows (INT and CON only; this module's planner).
Everything is in win-probability units (0.01 = one percentage point).
"""
import json
import math

STAT_MIN, STAT_MAX = 3, 25
ATTRS = ["strength", "dexterity", "constitution", "intelligence", "presence", "size"]
TRAINABLE = ["strength", "dexterity", "constitution", "intelligence", "presence"]       # SIZE cannot be trained
SKILL_NAMES = ["dodge", "parry", "throw", "charge", "lunge", "disarm", "initiative", "feint", "brawl", "sweep", "cleave", "bash",
               "acrobatics", "riposte", "slash", "strike"]


class Training:
    """Chance of a successful training session, as the game computes it."""

    def __init__(self, game=None):
        self.game = game
        t = (game.data.get("train") if game else None) or {}
        self.base = {int(k): v for k, v in t.get("base", {}).items()}
        self.mult = t.get("mult") or []
        if not self.base:                                        # the game's formula, used only when no snapshot data is present
            for s in range(STAT_MIN, STAT_MAX + 1):
                x = (s - STAT_MIN) / (STAT_MAX - STAT_MIN)
                self.base[s] = round(28 + 62 * (x ** 1.6))
        if not self.mult:
            self.mult = [max(0.25, 1.0 - g * (0.75 / 8)) for g in range(9)]

    def bonus(self, race):
        return self.game.train_bonus(race) if self.game else 0.0

    def chance(self, stat, level, race):
        """Probability (0-1) that one session succeeds, for a skill or attribute that has already gained `level` times."""
        lv = max(0, min(8, int(level)))
        c = int(self.base[max(STAT_MIN, min(STAT_MAX, int(stat)))] * self.mult[lv])
        if level >= 8 and stat >= 15:
            c += int((stat - 14) * 1.5)
        b = self.bonus(race)
        if b:
            c = min(90, c + int(b))
        return max(5, min(90, c)) / 100.0

    def p(self, stat, level, race):
        """Chance with a fractional (expected) level, by interpolation."""
        lo = int(math.floor(level))
        f = level - lo
        a = self.chance(stat, lo, race)
        return a if f <= 1e-9 else a * (1 - f) + self.chance(stat, lo + 1, race) * f

    def plan(self, race, int_, con, skill_value, attr_value, turns, per_turn=3, weapon_label="weapon skill"):
        """Greedy training plan using expected progress.

        skill_value / attr_value: win-rate points per level gained. Each session goes where chance x value is highest.
        Returns {"career": mean win-rate points gained over the career, "log": [[option,...] per turn], "levels": {...}}."""
        opts = {}
        for k, v in skill_value.items():
            opts[k] = ("skill", v)
        for k, v in attr_value.items():
            opts[k] = ("attr", v)
        lv = {k: 0.0 for k in opts}
        log, total = [], 0.0
        for _t in range(turns):
            picks = []
            for _ in range(per_turn):
                best, bv = None, -1.0
                for k, (kind, val) in opts.items():
                    if kind == "skill":
                        if lv[k] >= 9:
                            continue
                        p = self.p(int_, lv[k], race)
                    else:
                        p = self.p(con, lv[k], race)
                    if p * val > bv:
                        best, bv = k, p * val
                if best is None:
                    break
                kind = opts[best][0]
                p = self.p(int_ if kind == "skill" else con, lv[best], race)
                lv[best] = min(9.0, lv[best] + p)
                picks.append(best)
            log.append(picks)
            total += sum(lv[k] * opts[k][1] for k in opts)
        return {"career": total / max(1, turns), "log": log, "levels": lv, "turns": turns}


class Prior:
    """Game-derived value of attribute levels for a new warrior (see module docstring)."""

    TAU = 1.0                                  # win-rate points: how far a race's own curve may stray from the all-race curve

    def __init__(self, curves_path, game=None, turns=20, ref=None, weapon="weapon"):
        with open(curves_path, encoding="utf-8") as f:
            d = json.load(f)
        self.levels = [int(x) for x in d["levels"]]
        self.curves = d["curves"]
        self.skills = d.get("skills", {})
        self.game = game
        self.train = Training(game)
        self.turns = turns
        self.ref = ref or {"intelligence": 10, "constitution": 13}
        self.means = {a: 12 for a in ATTRS}
        self._cache = {}
        self._extra = {}
        self._plans = {}

    # ---- combat curve of a level
    def _points(self, race, attr):
        allv = self.curves["all"].get(attr, {})
        rv = (self.curves["races"].get(race) or {}).get(attr, {}) if race else {}
        pts = {}
        for lv in self.levels:
            a = allv.get(str(lv))
            r = rv.get(str(lv))
            if a is None and r is None:
                continue
            if r is None:
                pts[lv] = a["rel"]
            elif a is None:
                pts[lv] = r["rel"]
            else:
                pr = 1.0 / max(r["se"], 0.3) ** 2
                pt = 1.0 / self.TAU ** 2
                pts[lv] = (pr * r["rel"] + pt * a["rel"]) / (pr + pt)
        return pts

    def combat(self, race, attr):
        """{level 3..25: win-rate points}, piecewise linear through the measured levels, extended with the end slopes."""
        key = (race, attr)
        if key in self._cache:
            return self._cache[key]
        pts = self._points(race, attr)
        xs = sorted(pts)
        out = {}
        if len(xs) < 2:
            out = {v: 0.0 for v in range(STAT_MIN, STAT_MAX + 1)}
        else:
            for v in range(STAT_MIN, STAT_MAX + 1):
                if v <= xs[0]:
                    sl = (pts[xs[1]] - pts[xs[0]]) / (xs[1] - xs[0])
                    out[v] = pts[xs[0]] + sl * (v - xs[0])
                elif v >= xs[-1]:
                    sl = (pts[xs[-1]] - pts[xs[-2]]) / (xs[-1] - xs[-2])
                    out[v] = pts[xs[-1]] + sl * (v - xs[-1])
                else:
                    for i in range(len(xs) - 1):
                        if xs[i] <= v <= xs[i + 1]:
                            f = (v - xs[i]) / (xs[i + 1] - xs[i])
                            out[v] = pts[xs[i]] * (1 - f) + pts[xs[i + 1]] * f
                            break
        self._cache[key] = out
        return out

    # ---- training worth
    def _values(self, race):
        """(skill value per level, attribute value per level) in win-rate points, for the planner."""
        sv = {k: max(0.0, self.skills[k]["per_level"]) for k in SKILL_NAMES if k in self.skills}
        if "weapon" in self.skills:
            sv["weapon"] = max(0.0, self.skills["weapon"]["per_level"])
        av = {}
        for a in TRAINABLE:
            t = self.combat(race, a)
            av[a] = max(0.0, (t[18] - t[9]) / 9.0)               # worth of one extra point around a typical build
        return sv, av

    def career(self, race, int_, con):
        key = (race, int_, con)
        if key not in self._plans:
            sv, av = self._values(race)
            self._plans[key] = self.train.plan(race, int_, con, sv, av, self.turns)
        return self._plans[key]["career"]

    def extra(self, race, attr, v):
        """Career worth (win-rate points) of the training that INT or CON at level v allows, relative to a typical build."""
        if attr not in ("intelligence", "constitution"):
            return 0.0
        key = (race, attr)
        if key not in self._extra:
            ri, rc = self.ref["intelligence"], self.ref["constitution"]
            base = self.career(race, ri, rc)
            if attr == "intelligence":
                self._extra[key] = {x: self.career(race, x, rc) - base for x in range(STAT_MIN, STAT_MAX + 1)}
            else:
                self._extra[key] = {x: self.career(race, ri, x) - base for x in range(STAT_MIN, STAT_MAX + 1)}
        return self._extra[key][max(STAT_MIN, min(STAT_MAX, v))]

    def value(self, race, attr, v):
        """Win-probability units (0.01 = one point) for this attribute level."""
        r = race if race in (self.curves["races"] or {}) else None
        v = max(STAT_MIN, min(STAT_MAX, int(v)))
        return (self.combat(r, attr)[v] + self.extra(race, attr, v)) / 100.0

    def slope(self, race):
        """Win-rate points per attribute point around a typical build (for the tables and notes that quote one number)."""
        return {a: (self.value(race, a, 15) - self.value(race, a, 9)) / 6.0 * 100.0 for a in ATTRS}

    def combat_slope(self, race):
        r = race if race in (self.curves["races"] or {}) else None
        return {a: (self.combat(r, a)[15] - self.combat(r, a)[9]) / 6.0 for a in ATTRS}

    def training_plan(self, race, final, weapon_label):
        """Plan for a new warrior with these final stats: which sessions to spend first, expected levels, and success chances."""
        sv, av = self._values(race)
        wl = weapon_label or "weapon skill"
        sv = dict(sv)
        if "weapon" in sv:
            sv[wl] = sv.pop("weapon")
        res = self.train.plan(race, final["intelligence"], final["constitution"], sv, av, self.turns)
        res["skill_chance"] = self.train.chance(final["intelligence"], 0, race)
        res["attr_chance"] = self.train.chance(final["constitution"], 0, race)
        res["skill_values"] = sv
        res["attr_values"] = av
        return res


def random_roll(rng):
    """A random starting roll the way the game makes one (warrior.generate_base_stats): 55 points, each 3-21."""
    names = ATTRS
    stats = {a: 3 for a in names}
    rem = 55 - 18
    while rem > 0:
        avail = [a for a in names if stats[a] < 21]
        if not avail:
            break
        stats[rng.choice(avail)] += 1
        rem -= 1
    for _ in range(12):
        a, b = rng.sample(names, 2)
        shift = rng.randint(1, 3)
        actual = min(shift, stats[a] - 3, 21 - stats[b])
        if actual > 0:
            stats[a] -= actual
            stats[b] += actual
    return stats
