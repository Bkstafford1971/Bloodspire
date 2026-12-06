"""ta_model.py - the Training Advisor's brain (no UI).

For one warrior it works out what every training session is actually worth, and what is wasted.

HOW IT KNOWS WHAT HELPS (it reads the game, it does not keep its own rule list)
  * Which weapon is a Strike / Slash / Cleave / Bash / thrust / shield weapon comes from combat.py's own predicates
    (_is_strike_weapon, _is_bash_weapon, ...), so a dagger gets Strike and Slash but never Bash, a Battle Axe gets
    Cleave and Slash but never Strike, and a balance change to those lists is picked up automatically.
  * Whether a fighting style defends by parry or dodge, and whether it is Total Kill, comes from strategy.py
    (get_style_props) with the same rule combat.py uses (parry_bonus >= dodge_bonus).
  * Training odds are the game's own (warrior.base_training_chance / skill_level_multiplier + racial bonus).
  * Weapon strength limits come from weapons.py.

HOW IT SCORES A SESSION
  value of a session = P(success) x (worth of one more level)
  "Worth of one level" is measured in roll points (one point = +1 on a d100 attack/defense roll), taken from the formulas
  in combat.py, then multiplied by how much of the warrior's fighting that skill actually applies to (the share of the
  strategy table that dodges, parries, uses Lunge, and so on). A skill that cannot fire for this build is worth exactly 0
  and is reported as wasted. The numbers are a ranking aid, not a win-rate prediction.
"""
import copy
import math
import os
import sys
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "ChallengeFinder"))
import cf_core as core  # noqa: E402

SKILL_DECAY = 0.90      # modelling assumption: d100 contests saturate, so each level gained is worth ~10% less than the last
ATTR_DECAY = 0.95       # STR / CON / INT / PRE fade more slowly; DEX fades like a skill, since its bonus is a flat roll bonus too
PER_TURN = 3                      # the game applies the first 3 queued trains each turn (combat._apply_training: trains[:3])
SKILL_CAP, ATTR_CAP = 9, 25
OPEN_HAND_NAMES = ("", "none", "open hand")

# status labels, best first
TRAIN_NOW, WORTH_IT, LOW, WASTED, MAXED = "Train now", "Worth it", "Low value", "Wasted", "Maxed"

SCORING_NOTES = """\
How the Training Advisor decides
--------------------------------
Every number comes from the game files you point it at (combat.py, strategy.py, weapons.py, warrior.py).

Two levels of answer
   - Rule-based (instant): the estimate described below. Good at ruling out training that cannot work, rougher at ranking
     the options that can.
   - Tested by fighting (press "Measure"): the warrior gets +2 levels in each promising option, and the real combat engine
     runs thousands of seeded fights for the current build and for each variant, against opponents the warrior can really
     challenge. Same seeds and opponents every time, so the win-rate difference is the training's effect. Those measured
     gains then replace the estimates in the ranking ("Won by fights" column, with its error margin). In a test, +2 Bash on
     a dagger warrior changed the win rate by exactly 0.0%, which is what the rules say. Use the tested answer to decide.
     INT and CON also get credit for speeding up all later training, which a fight cannot show.

1. What can work for this warrior
   - Strike, Slash, Cleave and Bash only count if the weapon you attack with is in that family (combat.py's own lists).
     A Dagger is a Strike + Slash + thrust weapon, so Strike/Slash/Charge count and Bash/Cleave do nothing.
   - Lunge only works in the Lunge style. Throw only works in Opportunity Throw with a throwable weapon.
   - Brawl's attack bonus and the 4% Sweep need Martial Combat with fists or a martial weapon.
   - Parry and Riposte only matter in styles that parry; Dodge only in styles that dodge. Total Kill uses neither.
     Which styles dodge or parry is read from strategy.py, and your strategy table sets how much each one counts:
     the default (Always) row counts half the time, the other rows split the rest.

2. What a level is worth (roll points; +1 = one point on a d100 roll). From combat.py:
   - Attack weapon skill: +5 attack, +1 damage; also +3 to parry rolls and +2 to dodge rolls
   - Parry +4 (parry rolls)          - Dodge +4 (dodge rolls)         - Initiative x3 turn order (x4 from level 5)
   - Feint +2 attack (more in Decoy)  - Lunge +3 attack (Lunge only)   - Charge +3 attack, +1/3 damage (thrust, shields, MC)
   - Acrobatics +2 dodge (+3 Tabaxi), ground recovery, no Lunge/E&W endurance penalty
   - Riposte: counter chance on parries     - Slash: 5%/level bleed      - Strike: ignores 4%/level of armor
   - Cleave / Bash: 5%/level to break a parry (plus damage / knockdown)   - Sweep: 3%/level knockdown (4% in MC)
   - Off-hand shield or weapon skill: only skill x5/8 added to parries (a small effect)
   - DEX: +1 attack/dodge per point up to 18, and every TRAINED point adds +2 parry / +2.5 dodge with no cap
   - STR: matters most while you are under the weapon's strength limit (damage penalty), a little after that
   - INT / CON: valued by how much faster they make your future skill / attribute training

3. What a session is worth = chance of success x value of the next level.
   Chance falls as a skill climbs (x1.00 at level 0 down to x0.25 at level 8). The value of a level also fades about 10%
   per level already gained (STR/CON/INT/PRE 5%), because a flat bonus on a d100 contest helps less and less.
   That fade is the advisor's own modelling assumption, not a game rule. It is what makes the plan spread sessions over
   weapon skill, defense and Initiative instead of putting everything into one skill.
   Skills that cannot work for this build are worth 0 and shown as Wasted.

4. Ranking labels compare each option with the best one for that warrior:
   Train now >= 60% of the best, Worth it 30-60%, Low value under 30%, Wasted = cannot work for this build.

Limits: untested, the model ranks options and does not predict win rate; tested gains are true only for the opponents sampled. The strategy table is read as written; if you often fight
with different tables (challenge strategies), judge those cases yourself. Run the Loadout Lab / Strategy Advisor to
confirm a big change with real simulated fights.
"""


# ----------------------------------------------------------------------------- engine access
class Engine:
    """The game's own modules, imported from the game folder."""

    def __init__(self, engine_dir):
        self.dir = engine_dir
        self.W, self.C = core.load_engine(engine_dir)
        import weapons as K
        import strategy as S
        self.K, self.S = K, S

    def weapon(self, name):
        try:
            return self.K.get_weapon(name or "Open Hand")
        except Exception:
            return self.K.OPEN_HAND

    def skill_key(self, name):
        return self.C._weapon_skill_key(name or "Open Hand")

    def props(self, style):
        try:
            return self.S.get_style_props(style)
        except Exception:
            return None

    def normalize(self, text):
        """The same key normalisation Warrior.train_skill does, including weapon display names."""
        key = str(text).lower().replace(" ", "_").replace("&", "and")
        if key not in self.W.ALL_SKILLS and key not in self.W.ATTRIBUTES:
            for wk, wo in self.K.WEAPONS.items():
                if key == wo.display.lower().replace(" ", "_").replace("&", "and") or key == wk:
                    return wo.skill_key
        return key

    def chance(self, race_name, stat, gains, trains_faster=False):
        """Percent chance one session succeeds: Warrior.train_skill's formula (INT for skills, CON for attributes)."""
        c = int(self.W.base_training_chance(int(stat)) * self.W.skill_level_multiplier(int(gains)))
        if gains >= 8 and stat >= 15:
            c += int((stat - 14) * 1.5)
        if trains_faster:
            c = min(90, c + 7)
        elif race_name == "Half-Orc":
            c = min(90, c + 3)
        return max(5, min(90, c))


# ----------------------------------------------------------------------------- data classes
@dataclass
class Item:
    key: str
    label: str
    kind: str                     # "skill" or "attr"
    level: int                    # skill level, or attribute value
    gains: int                    # levels gained so far through training (drives the chance)
    value: float                  # worth of one more level, roll points
    why: list = field(default_factory=list)
    chance: float = 0.0           # percent, this session
    score: float = 0.0            # chance x value
    status: str = ""
    group: str = ""               # Weapon / Defense / Offense / Attribute ...
    sunk: float = 0.0             # for wasted items: sessions already spent
    measured: float = None        # win-rate points per level measured by simulated fights (None = not tested)
    se: float = 0.0               # standard error of that measurement
    ref: int = 0                  # level count the value was measured at (0 = value is for a level-0 skill)
    decay: float = 1.0            # each level already gained makes the next one worth this fraction as much

    def worth(self, progress):
        """Value of the next level once `progress` levels have been gained."""
        return self.value * (self.decay ** (progress - self.ref))

    @property
    def maxed(self):
        return self.level >= (SKILL_CAP if self.kind == "skill" else ATTR_CAP)


@dataclass
class Analysis:
    name: str
    race: str
    primary: str
    secondary: str
    int_: int
    con: int
    styles: dict                  # style -> weight
    shares: dict                  # parry / dodge / total_kill / lunge / martial / throw / decoy ...
    items: list
    queue: list                   # [(raw name, Item or None, verdict)]
    best_queue: list              # recommended 3 sessions [(Item, expected level before)]
    roadmap: list                 # [{"item", "sessions", "start", "end"}]
    wasted: list                  # Items with levels already spent that cannot work
    notes: list
    simulated: bool = False


# ----------------------------------------------------------------------------- strategy table
def style_weights(raw):
    """{style: weight}. The default (Always) row counts half, the other rows share the other half."""
    rows = [r for r in (raw.get("strategies") or []) if isinstance(r, dict) and r.get("style")]
    if not rows:
        return {}
    default = None
    for i in range(len(rows) - 1, -1, -1):
        if str(rows[i].get("trigger", "")).startswith("Always"):
            default = i
            break
    if default is None:
        default = len(rows) - 1
    others = [i for i in range(len(rows)) if i != default]
    out = {}

    def add(i, wt):
        out[rows[i]["style"]] = out.get(rows[i]["style"], 0.0) + wt

    if not others:
        add(default, 1.0)
    else:
        add(default, 0.5)
        for i in others:
            add(i, 0.5 / len(others))
    return out


def style_shares(eng, w, weights):
    """How much of the warrior's fighting each mechanic applies to, from the engine's own style properties."""
    s = {k: 0.0 for k in ("parry", "dodge", "total_kill", "lunge", "martial", "throw", "decoy", "bash_style", "ew")}
    can_parry = eng.C._can_parry(w)
    for style, wt in weights.items():
        p = eng.props(style)
        if p is None:
            continue
        if style == "Lunge":
            s["lunge"] += wt
        if style == "Engage & Withdraw":
            s["ew"] += wt
        if style == "Opportunity Throw":
            s["throw"] += wt
        if style == "Decoy":
            s["decoy"] += wt
        if style == "Bash":
            s["bash_style"] += wt
        if style == "Martial Combat":
            try:
                if eng.C._is_martial_ready(w, style):
                    s["martial"] += wt
            except Exception:
                pass
        if p.total_kill_mode:
            s["total_kill"] += wt
        elif p.parry_bonus >= p.dodge_bonus and can_parry:
            s["parry"] += wt
        else:
            s["dodge"] += wt
    return s


# ----------------------------------------------------------------------------- the model
def _family_names(eng, key):
    """Which skill families (Strike/Slash/Cleave/Bash) a weapon skill key belongs to, from combat.py."""
    C = eng.C
    fam = []
    for name, fn in (("Strike", C._is_strike_weapon), ("Slash", C._is_slash_weapon),
                     ("Cleave", C._is_cleave_weapon), ("Bash", C._is_bash_weapon)):
        try:
            if fn(key):
                fam.append(name)
        except Exception:
            pass
    return fam


def analyze(eng, raw, turns=10, overrides=None, measured=None):
    """Full training analysis of one saved warrior record."""
    W, C, K = eng.W, eng.C, eng.K
    w = W.Warrior.from_dict(copy.deepcopy(raw))
    race = w.race.name
    faster = bool(getattr(w.race.modifiers, "trains_stats_faster", False))
    INT, CON = int(w.intelligence), int(w.constitution)
    skills = {k: int(v) for k, v in (raw.get("skills") or {}).items()}
    gains = {k: int(v) for k, v in (raw.get("attribute_gains") or {}).items()}

    prim_name = w.primary_weapon or "Open Hand"
    sec_name = w.secondary_weapon or "Open Hand"
    back_name = w.backup_weapon or ""
    prim, sec = eng.weapon(prim_name), eng.weapon(sec_name)
    pk, sk = eng.skill_key(prim_name), eng.skill_key(sec_name)
    bk = eng.skill_key(back_name) if back_name else ""
    prim_open = prim_name.strip().lower() in OPEN_HAND_NAMES
    sec_open = sec_name.strip().lower() in OPEN_HAND_NAMES
    sec_shield = (not sec_open) and C._is_shield_weapon(sec_name)
    sec_attacks = (not sec_open) and not sec_shield          # a second real weapon swings too
    pfam = _family_names(eng, pk)
    sfam = _family_names(eng, sk) if sec_attacks else []

    weights = style_weights(raw)
    sh = style_shares(eng, w, weights)
    parry, dodge, tk = sh["parry"], sh["dodge"], sh["total_kill"]
    notes = []
    if not weights:
        notes.append("No strategy table found, so style-dependent skills could not be judged.")
    if raw.get("challenge_strategy_enabled") and raw.get("challenge_strategies"):
        notes.append("This warrior uses a separate challenge strategy table; this analysis reads the normal table.")

    items = {}

    def put(key, label, kind, level, gain, value, why, group):
        items[key] = Item(key=key, label=label, kind=kind, level=level, gains=gain, value=round(value, 2),
                          why=why, group=group,
                          decay=(SKILL_DECAY if (kind == "skill" or key == "dexterity") else ATTR_DECAY))

    def lbl(k):
        return k.replace("_", " ").title()

    # ---- weapon skills
    held = {}
    held[pk] = held.get(pk, 0) + 1
    prim_disp = prim.display if prim else prim_name
    v = 5.0 + 1.0 + 3.0 * parry + 2.0 * dodge
    put(pk, f"{prim_disp} (main weapon)", "skill", skills.get(pk, 0), skills.get(pk, 0), v,
        ["+5 attack and +1 damage on every swing", f"+3 to parries ({parry:.0%} of your fighting) and +2 to dodges ({dodge:.0%})"],
        "Weapon")
    if not sec_open and sk != pk:
        if sec_shield:
            put(sk, f"{sec.display} (off-hand shield)", "skill", skills.get(sk, 0), skills.get(sk, 0), 0.625 * parry,
                ["A shield only adds skill x5/8 to parries, so a level is a small gain"], "Weapon")
        else:
            put(sk, f"{sec.display} (off-hand weapon)", "skill", skills.get(sk, 0), skills.get(sk, 0),
                2.5 + 0.625 * parry, ["Your off-hand weapon also attacks (about half the swings) and adds skill x5/8 to parries"],
                "Weapon")
    if bk and bk not in (pk, sk) and bk in W.ALL_SKILLS:
        put(bk, f"{lbl(bk)} (backup weapon)", "skill", skills.get(bk, 0), skills.get(bk, 0), 0.4,
            ["Only used after a throw or a disarm"], "Weapon")

    # ---- non-weapon skills
    def addn(key, value, why, group):
        put(key, lbl(key), "skill", skills.get(key, 0), skills.get(key, 0), value, why, group)

    # defense
    if parry > 0:
        addn("parry", 4.0 * parry, [f"+4 per level on parry rolls; your styles parry {parry:.0%} of the time"], "Defense")
    else:
        why = ["Total Kill gives up all defense"] if tk >= 0.99 else ["None of your styles parry (they dodge or are Total Kill)"]
        addn("parry", 0.0, why, "Defense")
    if dodge > 0:
        addn("dodge", 4.0 * dodge, [f"+4 per level on dodge rolls; your styles dodge {dodge:.0%} of the time"], "Defense")
    else:
        why = ["Total Kill gives up all defense"] if tk >= 0.99 else ["None of your styles dodge (they parry)"]
        addn("dodge", 0.0, why, "Defense")
    tab = 3.0 if getattr(w.race.modifiers, "acrobatic_advantage", False) else 2.0
    lunge_ew = sh["lunge"] + sh["ew"]
    addn("acrobatics", tab * dodge + 0.8 + 1.5 * lunge_ew,
         [f"+{tab:.0f} per level on dodges ({dodge:.0%} of fights)", "Faster recovery from the ground in every style"]
         + (["Removes the extra endurance cost of Lunge / Engage & Withdraw"] if lunge_ew else []), "Defense")
    ripo = 3.0 * parry
    addn("riposte", ripo, ["Counterattack chance after a strong parry"] if parry else
         ["Riposte only fires off a parry, and none of your styles parry"], "Defense")

    addn("initiative", 5.0, ["Wins turn order (x3 per level, x4 from level 5) in every style"], "Offense")
    addn("feint", 2.0 + 2.0 * sh["decoy"], ["+2 on every attack" + (" and powers Decoy's pre-attack feint" if sh["decoy"] else "")],
         "Offense")

    # family skills: judged on the weapons that actually swing (main hand, plus an attacking off-hand weapon)
    def family(skill, fam, base, per, extra=0.0):
        main = fam in pfam
        off = fam in sfam
        if main:
            addn(skill, base + extra, [per + f" ({prim_disp} is a {fam.lower()} weapon)"], "Offense")
        elif off:
            addn(skill, base * 0.5 + extra, [per + f" (only your off-hand {sec.display} qualifies, so about half the swings)"], "Offense")
        else:
            mine = ", ".join(pfam) if pfam else "none of Strike/Slash/Cleave/Bash"
            addn(skill, 0.0, [f"{prim_disp} is not a {fam.lower()} weapon, so {lbl(skill)} does nothing "
                              f"(it is: {mine})"], "Offense")

    family("strike", "Strike", 3.0, "Ignores 4% of armor per level")
    family("slash", "Slash", 3.0, "5% per level for a hit to cause bleeding")
    family("cleave", "Cleave", 3.5, "5% per level to break through a parry and splinter the guard")
    family("bash", "Bash", 3.5, "5% per level to break through a parry, drain endurance, knock down", 1.5 * sh["bash_style"])

    # charge
    thrust = C._is_thrust_weapon(prim_name)
    shield_main = C._is_shield_weapon(prim_name)
    mc = sh["martial"]
    if thrust or shield_main:
        spear = bool(getattr(prim, "charge_attack", False))
        addn("charge", 3.5 + (1.5 if spear else 0.0),
             [f"+3 attack and +1/3 damage per level with {prim_disp}" + (
                 "; spear charge also lowers the foe's parry and boosts your opening charge" if spear else "")], "Offense")
    elif mc > 0:
        addn("charge", 3.5 * mc, [f"Charge adds to unarmed Martial Combat attacks ({mc:.0%} of your fighting)"], "Offense")
    else:
        addn("charge", 0.0, [f"{prim_disp} is not a thrust weapon or shield, and you are not fighting unarmed in Martial Combat, "
                             "so Charge does nothing"], "Offense")

    # lunge / throw / brawl / sweep / disarm
    if sh["lunge"] > 0:
        why = [f"+3 attack per level, Lunge style only ({sh['lunge']:.0%} of your fighting)"]
        if prim.weight >= 4.0 and not getattr(prim, "charge_attack", False):
            why.append(f"Warning: {prim_disp} weighs {prim.weight} lb; 4 lb or more takes a Lunge style penalty")
        addn("lunge", 3.0 * sh["lunge"], why, "Offense")
    else:
        addn("lunge", 0.0, ["Lunge only works in the Lunge style, and you do not use it"], "Offense")
    throwable = any(getattr(eng.weapon(n), "throwable", False) for n in (prim_name, sec_name, back_name) if n)
    if sh["throw"] > 0 and throwable:
        addn("throw", 3.5 * sh["throw"], [f"+3 attack, +0.5 damage per level in Opportunity Throw ({sh['throw']:.0%})"], "Offense")
    elif sh["throw"] > 0:
        addn("throw", 0.0, ["You use Opportunity Throw but carry nothing throwable"], "Offense")
    else:
        addn("throw", 0.0, ["Throw only works in the Opportunity Throw style, and you do not use it"], "Offense")
    addn("brawl", 0.4 + 1.8 * mc, ["Faster recovery from the ground in every style"]
         + ([f"+1 attack, +0.35 damage per level in unarmed Martial Combat ({mc:.0%})"] if mc else
            ["The attack and damage bonus needs Martial Combat with fists or a martial weapon"]), "Offense")
    if getattr(prim, "can_sweep", False):
        addn("sweep", max(2.0, 2.7 * mc), [f"3% per level to knock the foe down; {prim_disp} sweeps"], "Offense")
    elif mc > 0:
        addn("sweep", 2.7 * mc, [f"4% per level to knock the foe down in Martial Combat ({mc:.0%})"], "Offense")
    else:
        addn("sweep", 0.0, [f"{prim_disp} cannot sweep and you are not in Martial Combat"], "Offense")
    dis = 1.2 * (1.5 if getattr(prim, "can_disarm", False) else 1.0)
    addn("disarm", dis, ["Chance to knock the weapon from a parrying foe's hand" + (
        f"; {prim_disp} gets a bonus" if getattr(prim, "can_disarm", False) else "")], "Offense")

    # unheld weapon skills that already have levels
    for k, lv in skills.items():
        if k in items or k not in W.WEAPON_SKILLS or lv <= 0:
            continue
        put(k, f"{lbl(k)} (not carried)", "skill", lv, lv, 0.0,
            [f"You do not carry a {lbl(k)}; that skill is not used"], "Weapon")

    # ---- attributes
    def attr_value(a):
        return int(getattr(w, a))

    eff_dex = C.get_effective_dex_for_race(w.dexterity, w.armor or "None", w.helm or "None", w.race.name)
    d_atk = 1.0 if eff_dex < 18 else 0.0
    dex_v = d_atk + d_atk * dodge + 2.0 * parry + 2.5 * dodge
    two = bool(getattr(prim, "two_hand", False)) and sec_open
    est = K.get_effective_strength_for_weapons(w)
    pen_now = K.strength_penalty(prim.weight, est, two)
    pen_next = K.strength_penalty(prim.weight, est + 1, two)
    str_why = []
    str_v = 1.0
    if pen_now > 0:
        str_v += 60.0 * (pen_now - pen_next)
        str_why.append(f"You are under {prim_disp}'s strength limit: damage is cut {pen_now:.0%}; each point recovers {pen_now - pen_next:.0%}")
    else:
        str_why.append("Over the weapon's strength limit already; more STR is damage and HP only")
    if (est - 10) // 2 < 5:
        str_v += 0.5 * parry
        str_why.append("+1 parry per 2 STR up to STR 20")

    top_skills = sorted([i for i in items.values() if i.kind == "skill" and i.value > 0 and i.level < SKILL_CAP],
                        key=lambda i: -i.value)[:3]
    avg_skill_v = sum(i.value for i in top_skills) / len(top_skills) if top_skills else 0.0
    mean_gain = int(round(sum(i.gains for i in top_skills) / len(top_skills))) if top_skills else 0
    sk_sessions = turns * PER_TURN * 0.75      # assume about 3 in 4 sessions go to skills, 1 in 4 to attributes
    at_sessions = turns * PER_TURN * 0.25

    def d_chance(stat, g):
        return (eng.chance(race, min(stat + 1, 25), g, faster) - eng.chance(race, stat, g, faster)) / 100.0

    int_v = d_chance(INT, mean_gain) * avg_skill_v * sk_sessions
    int_why = ["Governs the chance of every skill session from now on"]
    if INT >= 14:
        int_why.append("INT 15+ also gives a chance of a free bonus skill session after fights")
    attr_avg = (dex_v + str_v) / 2
    con_v = 2.0 + d_chance(CON, 2) * attr_avg * at_sessions

    def aput(key, level, value, why):
        put(key, lbl(key), "attr", level, gains.get(key, 0), value, why, "Attribute")

    aput("dexterity", attr_value("dexterity"), dex_v,
         [f"Every trained point adds +2 parry / +2.5 dodge (uncapped); parry {parry:.0%}, dodge {dodge:.0%} of your fighting"]
         + (["Also +1 attack and +1 dodge per point up to effective DEX 18"] if d_atk else []))
    aput("strength", attr_value("strength"), str_v, str_why)
    aput("constitution", attr_value("constitution"), con_v,
         ["+4.5 HP per point and more endurance", "Governs the chance of every attribute session"])
    aput("intelligence", attr_value("intelligence"), int_v, int_why)
    aput("presence", attr_value("presence"), 0.6,
         ["Chance to make the foe hesitate at the start of a fight; small effect"])

    # ---- simulation results replace the rule-of-thumb values (ta_sim.measure / ta_sim.blend); impossible options stay 0
    for k, (g, se_) in (measured or {}).items():
        if k in items:
            items[k].measured, items[k].se = g, se_
    for k, v in (overrides or {}).items():
        if k in items and items[k].value > 0:
            items[k].value = v
            if k in (measured or {}):
                items[k].ref = items[k].gains          # measured at today's level, so the fade is already in the number

    # ---- chances, scores, status
    for it in items.values():
        if it.maxed:
            it.status, it.chance, it.score = MAXED, 0.0, 0.0
            continue
        stat = INT if it.kind == "skill" else CON
        it.chance = float(eng.chance(race, stat, it.gains, faster))
        it.score = round(it.chance / 100.0 * it.worth(it.gains), 3)
    live = [i for i in items.values() if not i.maxed and i.value > 0]
    top = max((i.score for i in live), default=0.0)
    for it in items.values():
        if it.maxed:
            continue
        if it.value <= 0:
            it.status = WASTED
        elif top and it.score >= 0.6 * top:
            it.status = TRAIN_NOW
        elif top and it.score >= 0.3 * top:
            it.status = WORTH_IT
        else:
            it.status = LOW

    wasted = []
    for it in items.values():
        if it.value <= 0 and it.level > 0 and it.kind == "skill":
            it.sunk = round(sum(100.0 / eng.chance(race, INT, g, faster) for g in range(it.level)), 1)
            wasted.append(it)
    wasted.sort(key=lambda i: -i.sunk)

    ordered = sorted(items.values(), key=lambda i: (-i.score, i.label))

    # ---- the recommended next queue and the multi-turn roadmap (expected progress, greedy)
    def plan(n_turns):
        lv = {k: float(i.gains) for k, i in items.items()}
        start = dict(lv)
        count = {k: 0 for k in items}
        picks = []
        for _t in range(n_turns):
            turn = []
            for _s in range(PER_TURN):
                best, bs = None, 0.0
                for k, i in items.items():
                    if i.value <= 0 or i.maxed:
                        continue
                    lim = SKILL_CAP if i.kind == "skill" else ATTR_CAP
                    cur = i.level + (lv[k] - start[k])
                    if cur >= lim - 1e-9:
                        continue
                    stat = INT if i.kind == "skill" else CON
                    lo = int(math.floor(lv[k]))
                    frac = lv[k] - lo
                    c = eng.chance(race, stat, lo, faster) * (1 - frac) + eng.chance(race, stat, lo + 1, faster) * frac
                    s_ = c / 100.0 * i.worth(lv[k])
                    if s_ > bs:
                        best, bs = k, s_
                if best is None:
                    break
                stat = INT if items[best].kind == "skill" else CON
                lo = int(math.floor(lv[best]))
                frac = lv[best] - lo
                c = (eng.chance(race, stat, lo, faster) * (1 - frac) + eng.chance(race, stat, lo + 1, faster) * frac) / 100.0
                turn.append((best, round(items[best].level + (lv[best] - start[best]), 1)))
                lv[best] += c
                count[best] += 1
            picks.append(turn)
        road = []
        for k, n in sorted(count.items(), key=lambda kv: -kv[1]):
            if n:
                road.append({"item": items[k], "sessions": n, "start": items[k].level,
                             "end": round(items[k].level + (lv[k] - start[k]), 1)})
        return picks, road

    picks, road = plan(turns)
    best_queue = [(items[k], lvl) for k, lvl in (picks[0] if picks else [])]

    # ---- grade the queue the warrior has right now
    queue = []
    for t in (raw.get("trains") or [])[:PER_TURN]:
        key = eng.normalize(t)
        it = items.get(key)
        if it is None and key in W.ALL_SKILLS:
            it = Item(key=key, label=lbl(key) + " (not carried)", kind="skill", level=skills.get(key, 0),
                      gains=skills.get(key, 0), value=0.0, why=["Not a weapon you carry"], status=WASTED)
        if it is None:
            queue.append((str(t), None, "Unknown item"))
        elif it.maxed:
            queue.append((it.label, it, "Already maxed: this session does nothing"))
        elif it.status == WASTED:
            queue.append((it.label, it, "Wasted: " + it.why[0]))
        elif it.status == LOW:
            queue.append((it.label, it, "Low value: better uses exist"))
        else:
            queue.append((it.label, it, it.status))

    return Analysis(name=w.name, race=race, primary=prim_name, secondary=sec_name, int_=INT, con=CON, styles=weights,
                    shares=sh, items=ordered, simulated=bool(overrides), queue=queue, best_queue=best_queue, roadmap=road, wasted=wasted, notes=notes)


# ----------------------------------------------------------------------------- text report
def render_text(a, turns=10):
    L = []
    if a.simulated:
        L.append("(Ranked by simulated fights against opponents this warrior can challenge.)")
    L.append(f"TRAINING PLAN: {a.name}  ({a.race}, INT {a.int_} / CON {a.con})")
    L.append(f"Main weapon {a.primary}; off-hand {a.secondary}")
    L.append("Styles used: " + (", ".join(f"{s} {w:.0%}" for s, w in sorted(a.styles.items(), key=lambda kv: -kv[1])) or "none"))
    sh = a.shares
    L.append(f"Fights by parry {sh['parry']:.0%}, by dodge {sh['dodge']:.0%}, Total Kill {sh['total_kill']:.0%}")
    for n in a.notes:
        L.append("Note: " + n)
    L.append("")
    L.append("TRAIN THIS TURN (3 sessions):")
    if a.best_queue:
        for i, (it, lvl) in enumerate(a.best_queue, 1):
            L.append(f"  {i}. {it.label}  (now level {lvl:g}, {it.chance:.0f}% chance)")
            L.append(f"       {it.why[0]}")
    else:
        L.append("  Nothing worth training: everything useful is maxed.")
    L.append("")
    L.append("CURRENT QUEUE:")
    if a.queue:
        for name, it, verdict in a.queue:
            L.append(f"  - {name}: {verdict}")
    else:
        L.append("  (empty)")
    if a.wasted:
        L.append("")
        L.append("ALREADY WASTED (cannot work for this build):")
        for it in a.wasted:
            L.append(f"  - {it.label} level {it.level}: about {it.sunk:.0f} sessions spent. {it.why[0]}")
    if a.roadmap:
        L.append("")
        L.append(f"ROADMAP, next {turns} turns ({turns * PER_TURN} sessions, expected levels):")
        for r in a.roadmap:
            L.append(f"  {r['item'].label}: {r['sessions']} sessions, level {r['start']} to about {r['end']:g}")
    return "\n".join(L)


def self_check(engine_dir, raw):
    """Compare this module's training chance with the game's own Warrior.train_skill on a copy."""
    eng = Engine(engine_dir)
    bad = []
    for key, stat_attr in (("parry", "intelligence"), ("dexterity", "constitution")):
        for lvl in (0, 3, 8):
            w = eng.W.Warrior.from_dict(copy.deepcopy(raw))
            if key in w.skills:
                w.skills[key] = lvl
            else:
                w.attribute_gains[key] = lvl
            _msg, _roll, chance = w.train_skill(key, verbose=True)
            mine = eng.chance(w.race.name, getattr(w, stat_attr), lvl, bool(w.race.modifiers.trains_stats_faster))
            if chance and chance != mine:
                bad.append((key, lvl, chance, mine))
    return bad


if __name__ == "__main__":
    import json
    eng_dir = sys.argv[1] if len(sys.argv) > 1 else core.find_engine_dir(HERE)
    saves = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(HERE), "ChallengeFinder", "server_data")
    e = Engine(eng_dir)
    n = 0
    for fn in sorted(os.listdir(os.path.join(saves, "teams"))):
        t = core._read_json(os.path.join(saves, "teams", fn))
        for raw in (t or {}).get("warriors", []):
            if raw.get("race") == "Monster":
                continue
            print(render_text(analyze(e, raw)))
            print("=" * 78)
            n += 1
            if n >= 3:
                sys.exit(0)
