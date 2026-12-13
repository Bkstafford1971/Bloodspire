# =============================================================================
# combat.py, BLOODSPIRE Combat Engine v2
# =============================================================================
# CORE MECHANICS:
#   All rolls: d100 (1-100).
#   Every warrior has a permanent luck factor (1-30); each roll has a 25% chance
#   of adding it (_apply_conditional_luck).
#
# INITIATIVE (per-action within each minute):
#   Before each action slot, both warriors roll initiative.
#   d100 + DEX_bonus + initiative_skill*3 (x4 at level 5+) + luck + style_mod
#        + activity_mod.
#   Higher roll = attacker for that slot.
#
# ATTACK vs DEFENSE:
#   Attacker: d100 + DEX + weapon_skill*5 + feint*2 + luck + style_mod
#             + Lunge (Lunge style), Charge, Throw (Opportunity Throw) and
#             Brawl (Martial Combat, unarmed) skill bonuses
#   Parry:    d100 + STR + parry_skill*4 + weapon_skill*3 + luck + style + activity
#   Dodge:    d100 + DEX + dodge_skill*4 + weapon_skill*2 + acrobatics*2 + luck + style
#   margin = attack_roll - defense_roll
#     margin <= 0:     miss / parry / dodge
#     margin  1-9:     graze (3 HP, no other effects)
#     margin >= 10:    hit
#
# DAMAGE (HYBRID):
#   Ceiling  = weapon top + STR + weapon skill + Charge/Throw/Brawl bonuses
#   Floor    = weapon base + 30% of those bonuses
#   Fraction = min(1.0, margin / 55.0)
#   Raw      = floor + (ceiling - floor) * fraction, then race/weapon modifiers
#   Net      = raw reduced 4% per point of effective armor defense (cap 76%).
#              Strike skill, finesse weapons and critical hits ignore part of it.
#
# CONCEDE SYSTEM:
#   Triggered at <=18% HP, or immediately on the blow that drops a warrior to
#   <=0 HP (on the blow that drops a warrior to <=0 HP the DEATH CHECK is
#   rolled first; only a survivor then gets the appeal). d100 + PRE_bonus + pop_bonus + luck//2 +
#   desperation_bonus (+5 per prior failed appeal this fight, cap +15) +
#   underdog_bonus (+20 flat for the outmatched challenger in a bullying
#   Blood Challenge - the crowd is behind them) vs threshold = max(30, 58 - PRE//3).
#   Presence determines how often the Pitmaster grants mercy.
#   Monster fights: no concede, always to the death.
#
# DEATH CHECK:
#   Rolled FIRST on the blow that drops a warrior to <=0 HP, before the concede
#   appeal; a warrior who survives it then makes the concede appeal.
#   overshoot = max(0, -new_hp); automatic death if overshoot >= max HP.
#   death_chance = 10% (overshoot <= 10), 20% (<= 25), 30% (<= 40), else 40%.
#   Halved in the Elite Spire and Soul Spire (SPIRE_DEATH_CHANCE_MULT).
#
# NO DRAWS: 30-minute limit -> judge awards decision to higher HP% warrior.
# =============================================================================

from __future__ import annotations
import random
from dataclasses import dataclass, field
from typing import Optional, List, Tuple

from combat_debug_logger import CombatDebugLogger

# The only flat damage bonus a fighting style gives (Slash style). Other styles have none.
SLASH_STYLE_DAMAGE_BONUS = 8

from warrior  import Warrior, Strategy, ATTRIBUTES
from strategy import (
    FighterState, evaluate_triggers, get_style_advantage,
    get_style_props, get_active_battle_cries, AGGRESSIVE_STYLES as _AGGRESSIVE_STYLES,
    _check_trigger, _is_weaponless, _throwable_count,
)

# Gnome tactician_edge — opponents using these styles trigger the bonus/penalty.
_TACTICIAN_FAVORED    = frozenset({
    "Total Kill", "Wall of Steel", "Lunge", "Bash", "Slash", "Strike", "Martial Combat",
})
_TACTICIAN_DISFAVORED = frozenset({
    "Parry", "Defend", "Sure Strike", "Calculated Attack", "Counterstrike", "Engage & Withdraw",
})
from weapons  import get_weapon, strength_penalty, OPEN_HAND, Weapon, get_effective_strength_for_weapons, min_str_for_weight, get_race_adjusted_strength
from weapons  import offhand_misuse, two_hand_class
from armor    import (
    effective_dex, total_defense_value, is_ap_vulnerable,
    get_effective_dex_for_race, get_effective_defense_for_race,
    armor_penalty_factor, get_armor,
    get_lizardfolk_armor_penalties,
    ARMOR_PIECES,
)
import narrative as N


def _strat_switch_label(strats, idx):
    """Display label for a switched-to strategy. The catch-all default loop
    (trigger 'Always'/'Always (Default Loop)') is shown in the strategy table as
    'D', so narrate it as 'strategy D' rather than its raw 1-based index, which
    the player never sees as a numbered row."""
    try:
        trig = (strats[idx - 1].trigger or "").strip()
    except (IndexError, TypeError, AttributeError):
        return idx
    return "D" if trig in ("Always", "Always (Default Loop)") else idx


# =============================================================================
# FEATURE FLAGS & GLOBALS
# =============================================================================

# Global flags: control debug/test visibility of hidden mechanics
# These can be toggled via the admin panel for testing purposes
SHOW_FAVORITE_WEAPON = False  # Show favorite weapon flavor text in fight narratives
SHOW_LUCK_FACTOR = False      # Show lucky rolls in fight narratives
SHOW_MAX_HP = False           # Show warrior max HP at fight start

# Finesse precision bypass tuning knobs
# These are used to compute how much armor a finesse hit can bypass based
# on attacker Dexterity, Intelligence, and weapon skill. These defaults
# reflect the conservative tuning validated by simulation.
FINESSE_DEX_MULT = 0.035
FINESSE_INT_MULT = 0.015
FINESSE_SKILL_MULT = 0.015
FINESSE_BYPASS_CAP = 0.45

def set_show_favorite_weapon(enabled: bool):
    """Update the feature flag for showing favorite weapon flavor text."""
    global SHOW_FAVORITE_WEAPON
    SHOW_FAVORITE_WEAPON = enabled

def set_show_luck_factor(enabled: bool):
    """Update the feature flag for showing luck factor rolls."""
    global SHOW_LUCK_FACTOR
    SHOW_LUCK_FACTOR = enabled

def set_show_max_hp(enabled: bool):
    """Update the feature flag for showing max HP."""
    global SHOW_MAX_HP
    SHOW_MAX_HP = enabled


# ---------------------------------------------------------------------------
# WEAPON CATEGORIZATION FOR NEW SKILLS
# ---------------------------------------------------------------------------

CLEAVE_WEAPONS = {
    "great_sword", "halberd", "great_axe", "battle_axe", "pole_axe",
    "bastard_sword", "scimitar", "scythe", "pick_axe"
}

BASH_WEAPONS = {
    "ball_and_chain", "club", "great_pick", "military_pick", "great_staff",
    "great_sword", "halberd", "hammer", "mace", "maul", "morningstar",
    "quarterstaff", "target_shield", "tower_shield", "war_hammer",
    "flail", "bladed_flail", "war_flail", "battle_flail"
}

SLASH_WEAPONS = {
    "short_sword", "long_sword", "broad_sword", "bastard_sword", "battle_axe",
    "great_axe", "hatchet", "francisca", "dagger", "epee", "knife",
    "scimitar", "scythe", "swordbreaker", "net"
}

STRIKE_WEAPONS = {
    "stiletto", "dagger", "epee", "small_pick", "military_pick", "pick_axe",
    "great_pick", "short_spear", "boar_spear", "long_spear", "trident", "javelin",
    # Straight swords all have a point and can thrust (the curved scimitar cannot)
    "short_sword", "long_sword", "broad_sword", "bastard_sword", "great_sword",
}

OPEN_HAND_WEAPONS = {
    "open_hand"
}

FINESSE_WEAPONS = {
    "stiletto", "knife", "dagger", "short_sword", "epee", "scimitar",
    "hatchet", "francisca", "hammer", "short_spear", "flail",
    "cestus", "javelin", "swordbreaker", "bola"
}

VERSATILE_WEAPONS = {
    "bastard_sword", "short_spear", "boar_spear", "javelin",
    "military_pick", "club", "trident"
}

# Weapons that use finesse/precision damage calculation (small weapon skill bonus)
FINESSE_DAMAGE_WEAPONS = {
    "stiletto", "knife", "dagger", "short_sword", "epee", "scimitar",
    "hatchet", "francisca", "hammer", "short_spear", "flail",
    "cestus", "javelin", "swordbreaker", "bola"
}


# ---------------------------------------------------------------------------
# PROBABILISTIC LUCK SYSTEM
# ---------------------------------------------------------------------------

def _should_apply_luck(threshold: int = 25) -> bool:
    """
    Determine if luck should be applied to this roll.
    Returns True with <threshold>% probability (default 25%).
    Each roll independently has a chance to trigger luck for that specific warrior.
    """
    return random.randint(1, 100) <= threshold


def _apply_conditional_luck(base_value: int, warrior, threshold: int = 25) -> int:
    """
    Apply luck bonus to a roll value only if the random check passes.
    Returns: base_value + warrior.luck if luck triggers, else base_value
    """
    if _should_apply_luck(threshold):
        return base_value + warrior.luck
    return base_value


# ---------------------------------------------------------------------------
# ATTRIBUTE-DRIVEN PENALTY SCALING (Half-Orc DEX tiers)
# ---------------------------------------------------------------------------

def _get_dex_penalty_reduction(warrior, tier_dict: dict) -> int:
    """
    Calculate penalty reduction based on DEX tiers.
    Returns the amount to reduce the penalty by (0 if no tier applies).
    Example: tier_dict = {15: 3, 18: 4} means:
      - DEX < 15: reduction = 0
      - DEX 15-17: reduction = 3
      - DEX 18+: reduction = 4 (highest applicable)
    """
    if not tier_dict or not hasattr(warrior, 'dexterity'):
        return 0
    dex = warrior.dexterity
    applicable = [reduction for threshold, reduction in tier_dict.items() if dex >= threshold]
    return max(applicable) if applicable else 0


def _weapon_skill_key(weapon_name: str) -> str:
    """
    Skill key for a weapon, read from the weapon's own skill_key so display names
    that differ from their skill (e.g. Heavy Barbed Whip -> heavy_whip, Hand Axe -> francisca)
    still find the right skill. Falls back to the snake_case display name if unknown.
    """
    try:
        return get_weapon(weapon_name).skill_key
    except ValueError:
        return weapon_name.lower().replace(" ", "_").replace("&", "and")


def _is_cleave_weapon(weapon_key: str) -> bool:
    """Check if weapon qualifies for Cleave skill bonuses."""
    return weapon_key in CLEAVE_WEAPONS


def _is_bash_weapon(weapon_key: str) -> bool:
    """Check if weapon qualifies for Bash skill bonuses."""
    return weapon_key in BASH_WEAPONS


def _is_slash_weapon(weapon_key: str) -> bool:
    """Check if weapon qualifies for Slash skill bonuses."""
    return weapon_key in SLASH_WEAPONS


# Disarm: chance that a hard-driven attack disarms the defender who parried it.
DISARM_BASE_CHANCE      = 3     # % with no training and no disarming weapon
DISARM_PER_LEVEL        = 3     # % per Disarm skill level (30% total at level 9)
# Flat bonus (percentage points) for weapons flagged can_disarm. The best of the
# attacking weapon and the off-hand weapon counts, so a Swordbreaker works in the off-hand.
DISARM_WEAPON_BONUS = {
    "swordbreaker":   10,
    "epee":            5,
    "heavy_whip":      5,
    "scythe":          5,
    "net":             5,
    "ball_and_chain":  5,
}


SWORDBREAKER_MAX_WEIGHT = 5.0   # only catches bladed weapons lighter than this


def _swordbreaker_catches(weapon_name: str) -> bool:
    """
    The Swordbreaker's disarm bonus only works against one-handed bladed weapons
    (Sword/Knife family) under SWORDBREAKER_MAX_WEIGHT. Two-handers such as the
    Bastard Sword and Great Sword, and anything that isn't a blade, are not caught.
    """
    try:
        w = get_weapon(weapon_name)
    except ValueError:
        return False
    return w.category == "Sword/Knife" and w.weight < SWORDBREAKER_MAX_WEIGHT and not w.two_hand


def _disarm_weapon_bonus(weapon_name: str, target_weapon: Optional[str]) -> int:
    key = _weapon_skill_key(weapon_name)
    bonus = DISARM_WEAPON_BONUS.get(key, 0)
    if key == "swordbreaker" and not (target_weapon and _swordbreaker_catches(target_weapon)):
        return 0
    return bonus


def _disarm_chance(attacker: Warrior, weapon_name: str, target_weapon: Optional[str] = None) -> int:
    weapon_bonus = max(
        _disarm_weapon_bonus(weapon_name, target_weapon),
        _disarm_weapon_bonus(attacker.secondary_weapon or "Open Hand", target_weapon),
    )
    return DISARM_BASE_CHANCE + attacker.skills.get("disarm", 0) * DISARM_PER_LEVEL + weapon_bonus


def _is_strike_weapon(weapon_key: str) -> bool:
    """Check if weapon qualifies for Strike (armor-piercing) skill bonuses."""
    return weapon_key in STRIKE_WEAPONS


def _is_open_hand_weapon(weapon_key: str) -> bool:
    """Check if weapon qualifies for Open Hand skill bonuses."""
    return weapon_key in OPEN_HAND_WEAPONS


def _is_finesse_weapon(weapon_key: str) -> bool:
    """Check if weapon qualifies as a finesse weapon for dual-wielding bonuses."""
    return weapon_key in FINESSE_WEAPONS


def _is_versatile_two_handed(weapon_key: str, attacker: "Warrior") -> bool:
    """Check if weapon is versatile and being used two-handed (secondary=Open Hand)."""
    if weapon_key not in VERSATILE_WEAPONS:
        return False
    # Versatile weapons get 1.15x bonus when secondary is Open Hand (two-handed use)
    return attacker.secondary_weapon == "Open Hand"


def _offhand_misuse(attacker: "Warrior", weapon_name: Optional[str]):
    """Penalty for swinging a two-handed weapon with the other hand occupied (shield or second weapon).
    Returns (damage_mult, attack_roll_pen, parry_roll_pen, str_points_short); (1.0, 0, 0, 0) when it does not apply.
    See weapons.offhand_misuse for the rules and tuning constants."""
    try:
        w = get_weapon(weapon_name or "Open Hand")
    except ValueError:
        return 1.0, 0, 0, 0
    if not w.two_hand:
        return 1.0, 0, 0, 0
    if weapon_name == attacker.primary_weapon:
        other = attacker.secondary_weapon or "Open Hand"
    else:
        other = attacker.primary_weapon or "Open Hand"       # two-hander held in the off-hand slot
    return offhand_misuse(w, get_effective_strength_for_weapons(attacker), other != "Open Hand")


def _weapon_strain(attacker: "Warrior", weapon_name: Optional[str]):
    """Narrative only: None, or (kind, severity) when the weapon is unsuited to the wielder.
    kind 'heavy' = weight penalty (too heavy for STR); 'awkward' = two-hander with the other hand occupied.
    Mirrors the damage code (weight check + _offhand_misuse) so the text always matches the numbers."""
    if not weapon_name or weapon_name == "Open Hand" or _is_shield_weapon(weapon_name):
        return None
    try:
        w = get_weapon(weapon_name)
    except ValueError:
        return None
    if w.skill_key == "empty_hand":
        return None
    other = (attacker.secondary_weapon if weapon_name == attacker.primary_weapon else attacker.primary_weapon) or "Open Hand"
    two_handed = w.two_hand and other == "Open Hand"
    pen = strength_penalty(w.weight, get_effective_strength_for_weapons(attacker),
                           two_handed or two_hand_class(w) is not None)
    if pen > 0:
        return ("heavy", "severe" if pen >= 0.20 else "mild")
    if _offhand_misuse(attacker, weapon_name)[0] < 1.0:
        return ("awkward", "mild")
    return None


def _offhand_parry_pen(defender: "Warrior") -> int:
    """Parry roll penalty when the defender parries with a two-hander while holding something in the other hand."""
    return _offhand_misuse(defender, defender.primary_weapon)[2]


def _is_elf_dual_wielding_finesse(attacker: Warrior) -> bool:
    """Check if an Elf is wielding two finesse weapons (dual-wielding)."""
    if attacker.race.name != "Elf":
        return False
    if not attacker.race.modifiers.dual_weapon_bonus:
        return False

    # Both primary and secondary must be weapons (not shields or Open Hand)
    if not attacker.primary_weapon or not attacker.secondary_weapon:
        return False

    # Both must be finesse weapons
    primary_key = _weapon_skill_key(attacker.primary_weapon)
    secondary_key = _weapon_skill_key(attacker.secondary_weapon)

    if not _is_finesse_weapon(primary_key):
        return False
    if not _is_finesse_weapon(secondary_key):
        return False

    # Neither can be a shield
    try:
        primary_wpn = get_weapon(attacker.primary_weapon)
        secondary_wpn = get_weapon(attacker.secondary_weapon)
        if primary_wpn.is_shield or secondary_wpn.is_shield:
            return False
    except ValueError:
        return False

    return True


def _calculate_elf_extra_attack_chance(attacker: Warrior, defender: Warrior = None) -> int:
    """
    Calculate the percentage chance (0-100) for an Elf extra attack from dual-wielding.

    Base (15-30%): Secondary weapon skill (required for dual-wield)
    Bonuses:
      - Riposte: +0.5% per skill level (up to +4.5%)
      - Feint: +0.3% per skill level (up to +2.7%)
      - Initiative: +0.4% per skill level (up to +3.6%)

    Total range: 15% (skill 0 in all) to 40% (skill 9 in all)
    """
    if not _is_elf_dual_wielding_finesse(attacker):
        return 0

    secondary_key = _weapon_skill_key(attacker.secondary_weapon)
    secondary_skill = attacker.skills.get(secondary_key, 0)

    # Base from secondary weapon: 15% (skill 0) to 30% (skill 9)
    base_chance = 15 + (secondary_skill / 9.0) * 15

    # Bonuses from complementary skills
    riposte_skill = attacker.skills.get("riposte", 0)
    feint_skill = attacker.skills.get("feint", 0)
    initiative_skill = attacker.skills.get("initiative", 0)

    riposte_bonus = (riposte_skill / 9.0) * 4.5    # Up to +4.5%
    feint_bonus = (feint_skill / 9.0) * 2.7       # Up to +2.7%
    initiative_bonus = (initiative_skill / 9.0) * 3.6  # Up to +3.6%

    chance = base_chance + riposte_bonus + feint_bonus + initiative_bonus

    # Apply skill differential modifier if defender is provided
    if defender:
        primary_key = _weapon_skill_key(defender.primary_weapon)
        defender_skill = defender.skills.get(primary_key, 0)
        differential_modifier = _calculate_skill_differential_modifier(secondary_skill, defender_skill)
        chance *= (1.0 + differential_modifier)

    # Cap at 40%
    return int(max(15, min(40, chance)))


def _has_martial_combat_bonus(warrior: Warrior) -> bool:
    """Check if warrior has martial_combat_bonus from their race."""
    return warrior.race.modifiers.martial_combat_bonus


def _is_using_martial_combat(warrior: Warrior) -> bool:
    """Check if warrior is currently fighting unarmed (Open Hand)."""
    return warrior.primary_weapon == "Open Hand"


def _is_martial_ready(warrior: Warrior, style: str = "") -> bool:
    """
    Martial Combat applies when fighting unarmed, or when armed with an mc_compatible
    weapon (stiletto, knife, dagger, quarterstaff, great staff, cestus, net) under the
    Martial Combat style. Armed fighters in other styles get nothing.
    """
    if warrior.primary_weapon == "Open Hand":
        return True
    if style != "Martial Combat":
        return False
    try:
        return get_weapon(warrior.primary_weapon).mc_compatible
    except ValueError:
        return False


def _martial_skill(warrior: Warrior) -> int:
    """Skill that scales Martial Combat bonuses: Open Hand when unarmed, else the weapon's own skill."""
    if warrior.primary_weapon == "Open Hand":
        return warrior.skills.get("open_hand", 0)
    return warrior.skills.get(_weapon_skill_key(warrior.primary_weapon), 0)


def _is_claw_attack(warrior: Warrior) -> bool:
    """Check if warrior has claws and is using Open Hand (for flavor text)."""
    return warrior.primary_weapon == "Open Hand" and warrior.race.name in ("Lizardfolk", "Tabaxi")


def _get_halfling_weapon_weight_damage_modifier(weapon_weight: float) -> int:
    """
    Halflings excel with light weapons and struggle with heavy ones.
    Light (0.0-3.9):   +3 damage bonus
    Medium (4.0-5.9):   0 damage (neutral)
    Heavy (6.0+):      -2 damage penalty
    """
    if weapon_weight < 4.0:
        return 3
    elif weapon_weight < 6.0:
        return 0
    else:
        return -2


def _get_martial_attack_type(warrior: Warrior, defender_name: str) -> str:
    """
    Determine the type of martial attack (claw, kick, tail) for Lizardfolk/Tabaxi.
    Uses defender name for deterministic selection so all narrative lines match.
    Returns: "claw", "kick", "tail", or None
    """
    if warrior.primary_weapon != "Open Hand":
        return None

    if warrior.race.name == "Lizardfolk":
        attack_types = ["claw", "kick", "tail"]
        return attack_types[sum(ord(c) for c in defender_name) % len(attack_types)]
    elif warrior.race.name == "Tabaxi":
        attack_types = ["claw", "kick"]
        return attack_types[sum(ord(c) for c in defender_name) % len(attack_types)]

    return None


def _calculate_martial_combat_extra_attack_chance(attacker: Warrior, defender: Warrior = None, style: str = "") -> int:
    """
    Calculate the percentage chance for a Halfling/Lizardfolk extra attack from martial combat.
    Halflings: 5% base → 12% at skill level 9
    Lizardfolk: 4% base → 10% at skill level 9
    Adjusted by skill differential: +/- 2.5% per skill point difference.
    """
    if not _has_martial_combat_bonus(attacker) or not _is_martial_ready(attacker, style):
        return 0

    open_hand_skill = _martial_skill(attacker)

    if attacker.race.name == "Halfling":
        base_chance = 5
        max_chance = 12
    elif attacker.race.name == "Lizardfolk":
        base_chance = 4
        max_chance = 10
    else:
        return 0

    chance_per_level = (max_chance - base_chance) / 9.0
    chance = base_chance + (open_hand_skill * chance_per_level)

    # Apply skill differential modifier if defender is provided
    if defender:
        primary_key = _weapon_skill_key(defender.primary_weapon)
        defender_skill = defender.skills.get(primary_key, 0)
        differential_modifier = _calculate_skill_differential_modifier(open_hand_skill, defender_skill)
        chance *= (1.0 + differential_modifier)

    return int(max(base_chance, min(max_chance, chance)))


def _can_trigger_tabaxi_frenzy(attacker: Warrior, state: _CState) -> bool:
    """Check if Tabaxi can trigger frenzy (race check, not yet used, has ability)."""
    if attacker.race.name != "Tabaxi":
        return False
    if not attacker.race.modifiers.frenzy_ability:
        return False
    if state.frenzy_used:
        return False
    return True


def _is_at_frenzy_threshold(state: _CState) -> bool:
    """Check if warrior is at or below 30% HP threshold."""
    max_hp = state.warrior.max_hp
    threshold_hp = int(max_hp * 0.30)
    return state.current_hp <= threshold_hp


def _calculate_skill_differential_modifier(attacker_skill: int, defender_skill: int) -> float:
    """
    Calculate percentage modifier based on skill differential.
    For every 1 point advantage: +2.5%
    For every 1 point disadvantage: -2.5%
    Returns modifier as decimal (e.g., 0.05 for +5%, -0.05 for -5%)
    """
    skill_diff = attacker_skill - defender_skill
    modifier = (skill_diff * 2.5) / 100.0
    return modifier


def _get_elf_dual_wield_damage_bonus(attacker: Warrior) -> int:
    """
    Get Elf dual-wielding damage bonus based on secondary weapon skill.
    Scales from +3 (skill 0) to +7 (skill 9)
    """
    if not _is_elf_dual_wielding_finesse(attacker):
        return 0
    secondary_key = _weapon_skill_key(attacker.secondary_weapon)
    secondary_skill = attacker.skills.get(secondary_key, 0)
    # Scale from 3 to 7: base 3 + (4 * skill/9)
    bonus = 3 + int((4.0 * secondary_skill) / 9.0)
    return bonus


def _get_elf_dual_wield_parry_bonus(attacker: Warrior) -> int:
    """
    Get Elf dual-wielding parry bonus based on secondary weapon skill.
    Scales from +10 (skill 0) to +20 (skill 9)
    """
    if not _is_elf_dual_wielding_finesse(attacker):
        return 0
    secondary_key = _weapon_skill_key(attacker.secondary_weapon)
    secondary_skill = attacker.skills.get(secondary_key, 0)
    # Scale from 10 to 20: base 10 + (10 * skill/9)
    bonus = 10 + int((10.0 * secondary_skill) / 9.0)
    return bonus


def _is_shield_weapon(weapon_name: str) -> bool:
    """True when the named weapon is a shield (Buckler, Target Shield, Tower Shield)."""
    try:
        return get_weapon(weapon_name).is_shield
    except ValueError:
        return False


def _get_shield_attack_type(warrior: Warrior) -> str:
    """
    Flavour only: rush if Charge skill >= 4, otherwise bash.
    Damage for a shield is figured the same way as any other weapon.
    """
    charge_skill = warrior.skills.get("charge", 0)
    return "rush" if charge_skill >= 4 else "bash"


def _get_shield_attack_narrative(warrior: Warrior, defender: Warrior) -> str:
    """Pick a rush or bash line for a shield attack. Flavour text only."""
    name = warrior.name.upper()
    if _get_shield_attack_type(warrior) == "rush":
        lines = [
            f"{name} charges forward with shield raised high",
            f"{name} launches forward in a powerful shield charge",
            f"{name} rushes ahead with shield held firm",
            f"{name} surges forward, leading with their shield",
            f"{name} propels themselves forward behind their shield",
            f"{name} hurls themselves forward, shield first",
            f"{name} advances aggressively with shield raised",
            f"{name} charges in with shield leading the way",
            f"{name} explodes forward in a shield rush",
            f"{name} bolts forward with shield at the ready",
        ]
    else:
        lines = [
            f"{name} swings their shield in a wide defensive arc",
            f"{name} brings their shield around in a powerful swing",
            f"{name} raises their shield and delivers a sharp bash",
            f"{name} swings their shield at {defender.name.upper()}",
            f"{name} strikes with their shield in a controlled swing",
            f"{name} swings their shield up and outward",
            f"{name} brings their shield to bear with force",
            f"{name} delivers a solid shield bash",
            f"{name} swings their shield with focused intensity",
            f"{name} raises their shield and bashes forward",
        ]
    return random.choice(lines)


def _get_offhand_parry_bonus(defender: Warrior) -> int:
    """
    Off-hand skill helps parry: skill * 5 // 8 (0 at skill 0-1, +5 at skill 9).
    Applies to any off-hand weapon or shield. Open Hand gives nothing.
    """
    sec = defender.secondary_weapon
    if not isinstance(sec, str) or sec.strip().lower() in ("none", "open hand", ""):
        return 0
    sec_key = _weapon_skill_key(sec)
    return defender.skills.get(sec_key, 0) * 5 // 8


def _can_parry(defender: Warrior) -> bool:
    """
    A warrior can parry with a real main-hand weapon, or - when disarmed or
    otherwise empty-handed - with any off-hand weapon or shield. Only a truly
    bare-handed warrior (nothing in either hand) is limited to dodging.
    """
    if defender.primary_weapon != "Open Hand":
        return True
    sec = defender.secondary_weapon
    return isinstance(sec, str) and sec.strip().lower() not in ("none", "open hand", "")


def _parry_weapon_skill(defender: Warrior) -> int:
    """Skill level of the item the defender parries with (off-hand item when the main hand is empty)."""
    if defender.primary_weapon == "Open Hand" and _can_parry(defender):
        return defender.skills.get(_weapon_skill_key(defender.secondary_weapon), 0)
    return defender.skills.get(_weapon_skill_key(defender.primary_weapon), 0)


def _get_lizardfolk_natural_weapon_bonus(attacker: Warrior) -> int:
    """
    Get Lizardfolk natural weapon damage bonus based on Open Hand skill.
    Scales from +2 (skill 0) to +5 (skill 9)
    """
    if attacker.race.name != "Lizardfolk" or not _is_using_martial_combat(attacker):
        return 0
    open_hand_skill = attacker.skills.get("open_hand", 0)
    # Scale from 2 to 5: base 2 + (3 * skill/9)
    bonus = 2 + int((3.0 * open_hand_skill) / 9.0)
    return bonus


def _get_martial_combat_accuracy_bonus(attacker: Warrior, style: str = "") -> int:
    """
    Get martial combat accuracy bonus based on Open Hand (or mc weapon) skill.
    Scales from +2 (skill 0) to +6 (skill 9)
    """
    if not _has_martial_combat_bonus(attacker) or not _is_martial_ready(attacker, style):
        return 0
    open_hand_skill = _martial_skill(attacker)
    # Scale from 2 to 6: base 2 + (4 * skill/9)
    bonus = 2 + int((4.0 * open_hand_skill) / 9.0)
    return bonus


def _get_martial_combat_parry_bonus(attacker: Warrior, style: str = "") -> int:
    """
    Get martial combat parry bonus based on Open Hand (or mc weapon) skill.
    Scales from +4 (skill 0) to +8 (skill 9)
    """
    if not _has_martial_combat_bonus(attacker) or not _is_martial_ready(attacker, style):
        return 0
    open_hand_skill = _martial_skill(attacker)
    # Scale from 4 to 8: base 4 + (4 * skill/9)
    bonus = 4 + int((4.0 * open_hand_skill) / 9.0)
    return bonus


def _gnome_cs_line(defender_name: str, attacker_name: str) -> str:
    """Flavor line for a Gnome counterstrike_mastery riposte."""
    return random.choice([
        f"{defender_name.upper()} reads the attack perfectly and snaps a precise counter!",
        f"Turning the blow aside, {defender_name.upper()} drives a surgical riposte at {attacker_name.upper()}!",
        f"{defender_name.upper()} barely deflects the blow and then exploits the gap with expert precision!",
        f"The parry flows into a seamless counter as {defender_name.upper()} punishes the overextension!",
        f"{defender_name.upper()} uses {attacker_name.upper()}'s own momentum against them with a swift riposte!",
    ])


def _get_tabaxi_frenzy_damage_bonus(attacker: Warrior) -> int:
    """
    Get Tabaxi frenzy damage bonus based on primary weapon skill.
    Scales from +5 (skill 0) to +7 (skill 9)
    """
    wpn_key = _weapon_skill_key(attacker.primary_weapon)
    wpn_skill = attacker.skills.get(wpn_key, 0)
    # Scale from 5 to 7: base 5 + (2 * skill/9)
    bonus = 5 + int((2.0 * wpn_skill) / 9.0)
    return bonus


def _calculate_tabaxi_frenzy_trigger_chance(attacker: Warrior, defender: Warrior = None) -> int:
    """
    Calculate the percentage chance (0-100) for Tabaxi frenzy to trigger.
    Base 50% (natural feline instincts), scaled by primary weapon skill.
    Adjusted by skill differential: +/- 2.5% per skill point difference.
    """
    wpn_key = _weapon_skill_key(attacker.primary_weapon)
    wpn_skill = attacker.skills.get(wpn_key, 0)

    chance = 50

    # Apply skill differential modifier if defender is provided
    if defender:
        primary_key = _weapon_skill_key(defender.primary_weapon)
        defender_skill = defender.skills.get(primary_key, 0)
        differential_modifier = _calculate_skill_differential_modifier(wpn_skill, defender_skill)
        chance *= (1.0 + differential_modifier)

    return int(max(20, min(60, chance)))  # Clamp between 20% and 60%


def _get_defender_primary_defense_skill(defender: Warrior, defender_style: Strategy) -> tuple[int, str]:
    """
    Get defender's primary defense skill based on their style preference.
    Returns (skill_level, defense_type) where defense_type is 'parry' or 'dodge'
    """
    props = get_style_props(defender_style.style)
    uses_parry = props.parry_bonus >= props.dodge_bonus

    if uses_parry:
        return defender.skills.get("parry", 0), "parry"
    else:
        return defender.skills.get("dodge", 0), "dodge"


# Counterstrike: the foe defends this much worse (they have just swung and failed), and a
# defended riposte within this margin reads as "goes wide" rather than a dodge or parry.
COUNTERSTRIKE_DEFENSE_PENALTY = 50
COUNTERSTRIKE_WIDE_MARGIN     = 10


# --- weapon / style mismatch (attack roll only) -------------------------------------------
MISMATCH_ATTACK_PEN   = 10     # attack-roll penalty at weapon skill 0
MISMATCH_PEN_PER_SKILL = 2     # the penalty a skilled warrior shrugs off, per weapon skill level
LARGE_WEAPON_WEIGHT   = 7.0    # two-handers this heavy never learn to place a Calculated Attack
_AWKWARD_CALC_WEAPONS = frozenset({"long_spear", "trident"})
_SPEAR_KEYS = frozenset({"short_spear", "boar_spear", "long_spear", "javelin", "trident"})


def _is_blunt_weapon(weapon) -> bool:
    """Hammers, maces, flails and the ball & chain: not lunging weapons."""
    return weapon.category in ("Hammer/Mace", "Flail") or weapon.skill_key == "ball_and_chain"


def _is_large_weapon(weapon) -> bool:
    return bool(weapon.two_hand) and weapon.weight >= LARGE_WEAPON_WEIGHT


def _mismatch_attack_pen(attacker, weapon_name: str, style: str, penalty_factor: float, is_compatible: bool) -> int:
    """Attack-roll penalty for a poor weapon/style pairing.

    Lunge with a blunt weapon, and Calculated Attack with a large (7.0+) two-hander, are permanent.
    Any other Calculated Attack penalty starts at MISMATCH_ATTACK_PEN and falls by
    MISMATCH_PEN_PER_SKILL per weapon skill level, gone at skill 5: repetition teaches the
    warrior to put the weapon where it is aimed. Other mismatches keep their flat penalty.
    """
    if is_compatible:
        return 0
    flat = int((1.0 - penalty_factor) * 25)
    if style != "Calculated Attack":
        if style == "Lunge":
            try:
                if _is_blunt_weapon(get_weapon(weapon_name)):
                    return MISMATCH_ATTACK_PEN
            except ValueError:
                pass
        return flat
    try:
        weapon = get_weapon(weapon_name)
    except ValueError:
        return flat
    if _is_large_weapon(weapon) or weapon.skill_key in ("great_sword", "battle_flail"):
        return MISMATCH_ATTACK_PEN
    skill = attacker.skills.get(_weapon_skill_key(weapon_name), 0)
    return max(0, MISMATCH_ATTACK_PEN - MISMATCH_PEN_PER_SKILL * skill)


def _check_weapon_style_compatibility(weapon_name: str, style: str) -> tuple[bool, float]:
    """
    Check if a weapon and fighting style are compatible.
    Returns (is_compatible, penalty_factor).
    
    penalty_factor ranges from 1.0 (no penalty) to 0.6 (severe mismatch).
    This is used to reduce both damage and attack accuracy for awkward combos.
    """
    try:
        weapon = get_weapon(weapon_name)
    except ValueError:
        # Unknown weapon, assume compatible
        return True, 1.0
    
    # Halberd and Pole Axe have both a spear tip and an axe head: Lunge and Bash suit them.
    if weapon.skill_key in ("halberd", "pole_axe") and style in ("Lunge", "Bash"):
        return True, 1.0

    # Spears are thrusting weapons: Bash and Slash are awkward with them (Total Kill suits anything).
    if weapon.skill_key in _SPEAR_KEYS and style in ("Bash", "Slash"):
        return False, 0.60

    # Blunt weapons are not lunging weapons, and big or awkward weapons are hard to place for a
    # Calculated Attack (the size of the penalty is set by _mismatch_attack_pen).
    if _is_blunt_weapon(weapon) and style == "Lunge":
        return False, 0.60
    if style == "Calculated Attack" and (_is_blunt_weapon(weapon) or weapon.skill_key in _AWKWARD_CALC_WEAPONS
                                         or _is_large_weapon(weapon)):
        return False, 0.60

    # Check if the style is in the weapon's weak_styles list
    if style in weapon.weak_styles:
        # Severe incompatibility (e.g., Bash with Stiletto)
        return False, 0.60

    # A style the weapon was designed for overrides all generic category rules
    if style in weapon.preferred_styles:
        return True, 1.0

    # Check broader incompatibilities based on weapon category and style
    # These are thematic mismatches that aren't explicitly in weak_styles
    
    # Light weapons (weight < 2.5) with Bash (Shields are exempt)
    if weapon.weight < 2.5 and style == "Bash" and not weapon.is_shield:
        return False, 0.70
    
    # Heavier weapons (weight >= 4.0) with Lunge/Calculated Attack
    if weapon.weight >= 4.0 and style in ("Lunge", "Calculated Attack"):
        return False, 0.70

    # Throwable-only checks (Net)
    if weapon.can_disarm and not weapon.throwable and style == "Opportunity Throw":
        return False, 0.80
    
    # All checks passed
    return True, 1.0


# ---------------------------------------------------------------------------
# FIGHT RESULT
# ---------------------------------------------------------------------------

@dataclass
class FightResult:
    """Summary of a completed fight. No draws exist."""
    winner          : Optional[Warrior]
    loser           : Optional[Warrior]
    loser_died      : bool
    minutes_elapsed : int
    narrative       : str
    training_results: dict  = field(default_factory=dict)
    # Per-fighter combat metrics, used by update_recognition v2
    winner_hp_pct    : float = 1.0   # winner's HP fraction at fight end
    loser_hp_pct     : float = 0.0   # loser's HP fraction at fight end
    winner_knockdowns: int   = 0     # knockdowns delivered by winner
    loser_knockdowns : int   = 0     # knockdowns delivered by loser
    winner_near_kills: int   = 0     # times winner reduced opponent below 20% HP
    loser_near_kills : int   = 0     # times loser reduced opponent below 20% HP
    exhaustion_end   : bool  = False # fight ended because a warrior's endurance hit 0
    winner_end_pct   : float = 1.0   # winner's endurance fraction at fight end
    loser_end_pct    : float = 0.0   # loser's endurance fraction at fight end


# ---------------------------------------------------------------------------
# COMBAT STATE
# ---------------------------------------------------------------------------

@dataclass
class _CState:
    """Mutable in-fight state for one warrior."""
    warrior            : Warrior
    current_hp         : int
    endurance          : float
    is_on_ground       : bool    = False
    active_strat_idx   : int     = 1
    active_strategy    : Strategy = None
    is_weapon_dropped  : bool    = False
    dropped_weapon_name: str     = ""
    retrieve_attempts  : int     = 0     # failed grabs at the dropped weapon (max 2 before falling back)
    concede_attempts   : int     = 0
    hp_at_last_concede : int     = 9999
    death_saves_survived : int    = 0    # Number of times this warrior survived a death check
    knockdowns_dealt   : int     = 0   # knockdowns inflicted on opponent
    near_kills_dealt   : int     = 0   # times this warrior reduced opponent below 20% HP
    used_favorite_weapon_this_fight : bool = False  # Tracks if favorite weapon flavor already shown
    bleeding_wounds    : int     = 0   # Cumulative bleeding damage (tracked each round)
    triggered_injuries : dict    = field(default_factory=dict) # {location: level}
    triggered_battle_cries: set  = field(default_factory=set)  # indices of battle cries that have fired
    charge_ready       : bool    = True    # spear charge opener not yet used
    prev_damage_category: str    = "none"  # track damage state transitions for battle cry triggers
    phase2_entered     : bool    = False  # True once warrior has crossed the 25% endurance threshold
    frenzy_used        : bool    = False  # Tabaxi: frenzy ability has been used this fight
    armor_penalty      : float   = 0.0    # fraction 0.0-1.0 from over-weight armor
    perm_injuries_this_fight: int = 0    # cap at 2 per fight to prevent injury avalanche
    thrown_pool        : list    = field(default_factory=list)  # Goblin scavenger: weapons thrown this fight
    scavenger_scan_next: bool    = True   # Goblin scavenger: alternates scan(True)/roll(False)
    guard_damage       : int     = 0      # Cleave: stacks of damage to this warrior's guard (parry penalty)

    def to_fighter_state(self) -> FighterState:
        return FighterState(
            warrior             = self.warrior,
            current_hp          = self.current_hp,
            max_hp              = self.warrior.max_hp,
            endurance           = self.endurance,
            is_on_ground        = self.is_on_ground,
            active_strategy_idx = self.active_strat_idx,
            active_strategy     = self.active_strategy,
        )

    @property
    def hp_pct(self) -> float:
        return self.current_hp / max(1, self.warrior.max_hp)

    @property
    def wants_to_concede(self) -> bool:
        """True when at <=18% HP (or at/below 0) and HP has dropped since last appeal.
        Note: the blow that first drops a warrior to <=0 HP is handled by an explicit
        appeal inside _handle_zero_hp, which also stamps hp_at_last_concede - so this
        only re-fires here on a *further* drop, not a second time for the same blow."""
        if self.hp_pct > 0.18 and self.current_hp > 0:
            return False
        return self.current_hp < self.hp_at_last_concede


def _apply_bleeding_damage(state: "_CState") -> int:
    """Apply accumulated bleeding damage to the warrior."""
    if state.bleeding_wounds <= 0:
        return 0
    # Bleeding damage increases slightly as it accumulates
    damage = int(state.bleeding_wounds * 0.5)
    return max(1, damage)


# ---------------------------------------------------------------------------
# CORE ROLL FUNCTIONS
# ---------------------------------------------------------------------------

def _d100() -> int:
    return random.randint(1, 100)


def _initiative_roll(warrior: Warrior, strategy: Strategy, state: _CState) -> int:
    """d100 + DEX_bonus + initiative_skill*3 (*4 at level 5+) + luck + style_mod + activity_mod"""
    roll = _d100()
    dex = get_effective_dex_for_race(
        warrior.dexterity,
        warrior.armor or "None",
        warrior.helm or "None",
        warrior.race.name)
    dex_bonus    = max(-10, min(10, (dex - 10) * 2))
    # Skill scaling: higher initiative skill is more impactful
    init_val     = warrior.skills.get("initiative", 0)
    skill_bonus  = init_val * 4 if init_val >= 5 else init_val * 3

    # Probabilistic luck: 25% chance to apply luck bonus to this roll
    luck_bonus   = _apply_conditional_luck(0, warrior, threshold=25)
    # Apply DEX-based penalty reduction for Half-Orc initiative
    r = warrior.race.modifiers
    race_init_bonus = r.initiative_bonus + _get_dex_penalty_reduction(warrior, r.dex_initiative_tiers)
    props        = get_style_props(strategy.style)
    style_mod    = props.initiative_bonus
    activity_mod = (strategy.activity - 5) * 2
    _phase2    = state.warrior.max_endurance * 0.25
    endurance_pen = int(max(0, (_phase2 - state.endurance) / max(1.0, _phase2) * 12)) if state.endurance < _phase2 else 0

    # Injury Penalties
    injury_pen = 0
    if "head" in state.triggered_injuries:
        injury_pen += state.triggered_injuries["head"] * 5
    if "primary_leg" in state.triggered_injuries or "secondary_leg" in state.triggered_injuries:
        injury_pen += 10

    if state.is_on_ground:
        return max(1, roll // 2)

    total = max(1, roll + dex_bonus + skill_bonus + luck_bonus + race_init_bonus
                + style_mod + activity_mod - endurance_pen - injury_pen)

    # Overencumbrance penalty to Initiative
    if state.armor_penalty > 0:
        total = int(total * (1.0 - state.armor_penalty))

    if warrior.race.name == "Lizardfolk":
        init_pct = get_lizardfolk_armor_penalties(warrior.armor or "None")["initiative_pct"]
        if init_pct > 0:
            total = max(1, int(total * (1.0 - init_pct)))
    return total


def _weapon_size_class(weapon_name: str) -> int:
    """0 = small (weight ≤ 2.5), 1 = medium (≤ 5.0), 2 = large (> 5.0)."""
    try:
        w = get_weapon(weapon_name)
        if w.weight <= 2.5:
            return 0
        elif w.weight <= 5.0:
            return 1
        else:
            return 2
    except ValueError:
        return 1


def _is_thrust_weapon(weapon_name: str) -> bool:
    """Thrusting weapons: swords, knives, daggers, stilettos and spears/polearms."""
    try:
        w = get_weapon(weapon_name)
    except ValueError:
        return False
    return (not w.is_shield) and w.category in ("Sword/Knife", "Polearm/Spear")


def _charge_attack_bonus(attacker: Warrior, weapon_name: str) -> int:
    """
    Charge skill on the attack roll, scaled like Lunge (+3 per level). Applies to
    every thrust, to shield rushes and bashes, and to Martial Combat unarmed attacks.
    """
    lvl = attacker.skills.get("charge", 0)
    if lvl <= 0:
        return 0
    if _is_thrust_weapon(weapon_name) or _is_shield_weapon(weapon_name) or _is_using_martial_combat(attacker):
        return 3 * lvl
    return 0


# A weapon skill adds +1 to the damage ceiling per level. Charge adds 1/3 of that
# on thrusts, shield attacks and Martial Combat unarmed attacks.
CHARGE_DAMAGE_PER_LEVEL = 1.0 / 3.0


def _charge_damage_bonus(attacker: Warrior, weapon_name: str) -> float:
    lvl = attacker.skills.get("charge", 0)
    if lvl <= 0:
        return 0.0
    if _is_thrust_weapon(weapon_name) or _is_shield_weapon(weapon_name) or _is_using_martial_combat(attacker):
        return lvl * CHARGE_DAMAGE_PER_LEVEL
    return 0.0


CHARGE_PARRY_PEN_PER_LEVEL = 1   # was 3; at 3 a Charge 5 spear crushed pure Parry (78% wins)


def _charge_parry_penalty(attacker: Warrior) -> int:
    """A spear thrust drives through a parry: CHARGE_PARRY_PEN_PER_LEVEL off the defender's parry roll per Charge level."""
    lvl = attacker.skills.get("charge", 0)
    if lvl <= 0:
        return 0
    return CHARGE_PARRY_PEN_PER_LEVEL * lvl if _has_charge_attack(attacker.primary_weapon) else 0


# Spear charge: the first attack a charge_attack weapon makes in a fight is a running
# charge, with a flat bonus plus extra for each Charge level.
SPEAR_CHARGE_OPENER_BASE      = 8
SPEAR_CHARGE_OPENER_PER_LEVEL = 2


def _has_charge_attack(weapon_name: str) -> bool:
    """True when the named weapon carries the charge_attack flag (spears, polearms, trident, javelin)."""
    try:
        return get_weapon(weapon_name).charge_attack
    except ValueError:
        return False


def _spear_charge_active(attacker: Warrior, strategy: Strategy, state: "_CState") -> bool:
    """The opening charge is still unspent, and the attacker is swinging the flagged weapon (not throwing it)."""
    return (state.charge_ready
            and strategy.style != "Opportunity Throw"
            and _has_charge_attack(attacker.primary_weapon))


def _spear_charge_opener(attacker: Warrior, strategy: Strategy, state: "_CState", weapon: Optional[str]) -> int:
    if weapon is not None or not _spear_charge_active(attacker, strategy, state):
        return 0
    return SPEAR_CHARGE_OPENER_BASE + SPEAR_CHARGE_OPENER_PER_LEVEL * attacker.skills.get("charge", 0)


# Flails wrap around a block: a parry against one is harder, and a shield's
# bonuses (flat shield bonus, Defend-style shield bonus, off-hand shield skill) are lost.
FLAIL_PARRY_PENALTY = 3


def _flail_bypass(attacker: Warrior) -> bool:
    """True when the attacker's primary weapon carries the flail_bypass flag."""
    try:
        return get_weapon(attacker.primary_weapon).flail_bypass
    except ValueError:
        return False


def _flail_parry_penalty(attacker: Warrior) -> int:
    return FLAIL_PARRY_PENALTY if _flail_bypass(attacker) else 0


def _flail_wraps_shield(attacker: Warrior, defender: Warrior) -> bool:
    """A flail swings around the defender's shield, so the shield adds nothing."""
    return _flail_bypass(attacker) and _is_shield_weapon(defender.secondary_weapon or "Open Hand")


def _throw_attack_bonus(attacker: Warrior, strategy: Strategy) -> int:
    """Throw skill: +3 per level on the attack roll, Opportunity Throw only (scaled like Lunge)."""
    if strategy.style != "Opportunity Throw":
        return 0
    return attacker.skills.get("throw", 0) * 3


def _throw_damage_bonus(attacker: Warrior, strategy: Strategy) -> float:
    """Throw skill: +0.5 per level on the damage ceiling, Opportunity Throw only.
    Thrown STR is halved and capped, so skill is the main way throws keep scaling."""
    if strategy.style != "Opportunity Throw":
        return 0.0
    return attacker.skills.get("throw", 0) * 0.5


STRIKE_BYPASS_PER_LEVEL = 0.04   # armor ignored per Strike level (36% at level 9)


def _strike_armor_bypass(attacker: Warrior, weapon_key: str) -> float:
    """Strike skill: piercing weapons ignore a fraction of the target's armor."""
    lvl = attacker.skills.get("strike", 0)
    if lvl <= 0 or not _is_strike_weapon(weapon_key):
        return 0.0
    return lvl * STRIKE_BYPASS_PER_LEVEL


def _is_martial_stance(warrior: Warrior, strategy: Strategy) -> bool:
    """The karate case: Martial Combat style while unarmed or holding an mc_compatible weapon."""
    return strategy.style == "Martial Combat" and _is_martial_ready(warrior, strategy.style)


# Brawl skill: Martial Combat unarmed only. Ground recovery (all styles) is handled elsewhere.
BRAWL_ATTACK_PER_LEVEL = 1       # attack roll
BRAWL_DAMAGE_PER_LEVEL = 0.35    # damage ceiling


def _brawl_attack_bonus(attacker: Warrior, strategy: Strategy) -> int:
    if not _is_martial_stance(attacker, strategy):
        return 0
    return attacker.skills.get("brawl", 0) * BRAWL_ATTACK_PER_LEVEL


def _brawl_damage_bonus(attacker: Warrior, strategy: Strategy) -> float:
    if not _is_martial_stance(attacker, strategy):
        return 0.0
    return attacker.skills.get("brawl", 0) * BRAWL_DAMAGE_PER_LEVEL


# Cleave: each cleave through a parry splits the defender's guard (stacking parry penalty).
GUARD_DAMAGE_STACK_CAP = 4       # max stacks
PARRY_PENETRATION_DAMAGE_PER_LEVEL = 2   # flat damage per Cleave/Bash level when a parry is broken through
GUARD_DAMAGE_PARRY_PEN = 3       # parry roll penalty per stack (-12 at the cap)


def _guard_damage_penalty(state: "_CState") -> int:
    return min(GUARD_DAMAGE_STACK_CAP, state.guard_damage) * GUARD_DAMAGE_PARRY_PEN


# Bash: a bash through a parry knocks the wind out of the defender and may drop them.
BASH_ENDURANCE_DRAIN_PER_LEVEL = 0.01    # of max endurance per level (9% at level 9)
BASH_KNOCKDOWN_PER_LEVEL       = 2       # % chance per level (18% at level 9)


def _check_bash_knockdown(level: int, defender: Warrior, state: "_CState") -> bool:
    """Same resistances as Sweep: -1% per size point above 12, halved for Tabaxi."""
    if level <= 0 or state.is_on_ground:
        return False
    chance = level * BASH_KNOCKDOWN_PER_LEVEL - max(0, defender.size - 12)
    if defender.race.modifiers.acrobatic_advantage:
        chance = chance // 2
    return random.randint(1, 100) <= max(0, chance)


SWEEP_KNOCKDOWN_PER_LEVEL = 3    # % chance per level with a sweeping weapon (27% at level 9)
SWEEP_MARTIAL_PER_LEVEL   = 4    # % chance per level in Martial Combat, unarmed (36% at level 9)


def _check_sweep(attacker: Warrior, defender: Warrior, state: _CState,
                 weapon: Optional[Weapon], strategy: Strategy) -> bool:
    """
    Sweep skill: a landed hit can take the target's legs, either with a sweeping weapon
    (3% per level) or unarmed under Martial Combat (4% per level).
    Halved for Tabaxi, reduced by 1 per point of target size above 12.
    """
    lvl = attacker.skills.get("sweep", 0)
    martial = _is_martial_stance(attacker, strategy)
    if lvl <= 0 or state.is_on_ground:
        return False
    if not martial and not (weapon and weapon.can_sweep):
        return False
    chance = lvl * (SWEEP_MARTIAL_PER_LEVEL if martial else SWEEP_KNOCKDOWN_PER_LEVEL)
    chance -= max(0, defender.size - 12)
    if defender.race.modifiers.acrobatic_advantage:
        chance = chance // 2
    return random.randint(1, 100) <= max(0, chance)


# --- Lizardfolk racial traits (balance round 2026-12-13) -------------------------------------
LIZ_FURY_HP_PCT       = 0.50   # Wounded Fury applies at or below this fraction of max HP
LIZ_FURY_ATTACK_BONUS = 2
LIZ_FURY_DAMAGE_BONUS = 2
LIZ_RELENTLESS_BURN   = 0.15   # fraction of endurance burn removed
LIZ_EXHAUST_ATK_PEN   = 8      # exhaustion attack penalty for Relentless (normal races: 15)

# --- Human racial traits (balance round 2026-12-13) -------------------------------------------
HUMAN_ADAPT_STEP     = 2   # attack and defense bonus per full minute fought
HUMAN_ADAPT_CAP      = 6   # maximum Adaptable Fighter bonus
HUMAN_UNDERDOG_BONUS = 4   # dodge and parry bonus while behind on HP

# --- Half-Orc racial traits (balance round 2026-12-13) -----------------------------------------
ORC_BLOODRAGE_STEP  = 0.10   # one damage point per this fraction of max HP lost
ORC_BLOODRAGE_CAP   = 8      # maximum Bloodrage damage bonus
ORC_BRUTE_ARMOR_PEN = 2      # points of the foe's armor defense ignored on every hit

# --- Goblin racial traits (balance round 2026-12-13) -------------------------------------------
GOB_DIRTY_FOE_HP_PCT  = 0.50   # Dirty Fighter applies while the foe is below this fraction of max HP
GOB_DIRTY_ATTACK      = 6
GOB_DIRTY_DAMAGE      = 4
GOB_CORNERED_HP_PCT   = 0.50   # Cornered Rat applies at or below this fraction of the Goblin's own max HP
GOB_CORNERED_DODGE    = 6

# --- Half-Elf racial traits (balance round 2026-12-13) ------------------------------------------
HALF_ELF_SAVANT_ATTACK = 4   # Weapon Savant: attack bonus with a preferred weapon

# Fight context for race traits that need live fight state inside the roll functions.
# Rebuilt every action in CombatEngine just before endurance is updated. Missing key = no bonus.
#   "st"     : {id(warrior): _CState} for both fighters
#   "foe"    : {id(warrior): the OTHER fighter's _CState}
#   "minute" : current fight minute
_TRAIT_CTX = {"st": {}, "foe": {}, "minute": 1}


def _bloodrage_bonus(warrior: Warrior, state) -> int:
    """Half-Orc Bloodrage: +1 damage per ORC_BLOODRAGE_STEP of max HP lost, up to ORC_BLOODRAGE_CAP."""
    if not warrior.race.modifiers.bloodrage or state is None:
        return 0
    lost = max(0.0, 1.0 - state.hp_pct)
    return min(ORC_BLOODRAGE_CAP, int(lost / ORC_BLOODRAGE_STEP + 1e-9))


def _dirty_foe_wounded(warrior: Warrior, foe_state) -> bool:
    """Goblin Dirty Fighter condition: the foe is below GOB_DIRTY_FOE_HP_PCT of max HP."""
    return bool(warrior.race.modifiers.dirty_fighter and foe_state is not None
                and foe_state.hp_pct < GOB_DIRTY_FOE_HP_PCT)


def _is_dual_heritage_active(warrior: Warrior) -> bool:
    """Half-Elf Dual Heritage: wielding two finesse weapons (same rule as the Elf; no shields)."""
    if not warrior.race.modifiers.dual_heritage:
        return False
    if not warrior.primary_weapon or not warrior.secondary_weapon:
        return False
    if not _is_finesse_weapon(_weapon_skill_key(warrior.primary_weapon)):
        return False
    if not _is_finesse_weapon(_weapon_skill_key(warrior.secondary_weapon)):
        return False
    try:
        if get_weapon(warrior.primary_weapon).is_shield or get_weapon(warrior.secondary_weapon).is_shield:
            return False
    except ValueError:
        return False
    return True


def _dual_heritage_damage(warrior: Warrior) -> int:
    """Same scale as the Elf: +3 (secondary skill 0) to +7 (skill 9)."""
    if not _is_dual_heritage_active(warrior):
        return 0
    skill = warrior.skills.get(_weapon_skill_key(warrior.secondary_weapon), 0)
    return 3 + int((4.0 * skill) / 9.0)


def _dual_heritage_parry(warrior: Warrior) -> int:
    """Same scale as the Elf: +10 (secondary skill 0) to +20 (skill 9)."""
    if not _is_dual_heritage_active(warrior):
        return 0
    skill = warrior.skills.get(_weapon_skill_key(warrior.secondary_weapon), 0)
    return 10 + int((10.0 * skill) / 9.0)


def _adapt_bonus(warrior: Warrior) -> int:
    """Human Adaptable Fighter: grows by HUMAN_ADAPT_STEP for each full minute fought (minute 1 = 0)."""
    if not warrior.race.modifiers.adaptable_fighter:
        return 0
    return min(HUMAN_ADAPT_CAP, max(0, _TRAIT_CTX["minute"] - 1) * HUMAN_ADAPT_STEP)


def _underdog_bonus(warrior: Warrior, state, foe: Warrior) -> int:
    """Human Underdog's Grit: bonus to dodge and parry while the warrior has a lower HP fraction than the foe."""
    if not warrior.race.modifiers.underdogs_grit:
        return 0
    foe_state = _TRAIT_CTX["st"].get(id(foe))
    if foe_state is not None and state.hp_pct < foe_state.hp_pct:
        return HUMAN_UNDERDOG_BONUS
    return 0


def _fury_active(warrior: Warrior, state) -> bool:
    return bool(warrior.race.modifiers.wounded_fury and state is not None
                and state.hp_pct <= LIZ_FURY_HP_PCT)


def _attack_roll(attacker: Warrior, strategy: Strategy, state: _CState, foe_style: str = "",
                 weapon: Optional[str] = None, foe_race: str = "") -> int:
    """d100 + DEX + weapon_skill*5 + luck + style_mod + feint + lunge bonuses + favorite_weapon bonus.
    `weapon` selects whose skill/favorite bonus applies (default: primary)."""
    roll  = _d100()
    dex   = get_effective_dex_for_race(attacker.dexterity, attacker.armor or "None", attacker.helm or "None", attacker.race.name)
    dex_b = max(-8, min(8, (dex - 10)))

    wpn_name  = weapon or attacker.primary_weapon
    wpn_key   = _weapon_skill_key(wpn_name)
    wpn_skill = attacker.skills.get(wpn_key, 0)
    wpn_b     = wpn_skill * 5

    # Probabilistic luck: 25% chance to apply luck bonus to this attack roll
    luck_b    = _apply_conditional_luck(0, attacker, threshold=25)
    props     = get_style_props(strategy.style)
    style_b   = 0  # Speed no longer affects accuracy with fixed 10 APM
    feint_b   = attacker.skills.get("feint", 0) * 2
    lunge_b   = attacker.skills.get("lunge", 0) * 3 if strategy.style == "Lunge" else 0
    charge_b  = _charge_attack_bonus(attacker, wpn_name) + _spear_charge_opener(attacker, strategy, state, weapon)
    throw_b   = _throw_attack_bonus(attacker, strategy)
    brawl_b   = _brawl_attack_bonus(attacker, strategy)
    sure_strike_b = 15 if strategy.style == "Sure Strike" else 0
    _phase2   = state.warrior.max_endurance * 0.25
    end_pen   = 15 if state.endurance < _phase2 and strategy.style in _AGGRESSIVE_STYLES else 0
    if end_pen and attacker.race.modifiers.relentless:
        end_pen = LIZ_EXHAUST_ATK_PEN
    hp0_pen   = 30 if state.current_hp <= 0 else 0

    # Favorite weapon bonus: +5 to hit when using favorite weapon
    fav_bonus = 0
    if attacker.favorite_weapon and wpn_name == attacker.favorite_weapon:
        fav_bonus = 5

    # Martial Combat bonus: scales +2 to +6 accuracy based on skill (racial bonus)
    # +1 style bonus when using Martial Combat style while unarmed
    martial_bonus = 0
    if _has_martial_combat_bonus(attacker) and _is_martial_ready(attacker, strategy.style):
        martial_bonus = _get_martial_combat_accuracy_bonus(attacker, strategy.style)
    if strategy.style == "Martial Combat" and _is_martial_ready(attacker, strategy.style):
        martial_bonus += 1  # Style bonus: +1 when Martial Combat + unarmed/mc weapon

    # Thrown mastery bonus: +10 to hit on Opportunity Throw (Goblin racial)
    thrown_mastery_b = 0
    if strategy.style == "Opportunity Throw" and attacker.race.modifiers.thrown_mastery:
        thrown_mastery_b = 10

    # Tactician's edge: +4 vs aggressive opponents, -6 vs methodical ones (Gnome racial)
    # Tactician's edge: +8 vs aggressive, -6 vs methodical
    # Reduced to +4 vs Half-Orc only (brute force is unpredictable)
    tactician_b = 0
    if attacker.race.modifiers.tactician_edge and foe_style:
        if foe_style in _TACTICIAN_FAVORED:
            tactician_b = 4 if foe_race == "Half-Orc" else 6   # foe_race fix: was testing the attacker's own race
        elif foe_style in _TACTICIAN_DISFAVORED:
            tactician_b = -6

    # Injury Penalties
    injury_pen = 0
    if "head" in state.triggered_injuries:
        injury_pen += state.triggered_injuries["head"] * 4
    if "primary_arm" in state.triggered_injuries:
        injury_pen += state.triggered_injuries["primary_arm"] * 3
    if state.is_weapon_dropped:
        injury_pen += 20 # Fighting unarmed unexpectedly is hard

    # Ground penalty: attacking from the floor is desperate and inaccurate
    ground_pen = 25 if state.is_on_ground else 0

    # Heavy weapon penalty for Goblins & Tabaxi
    heavy_pen = 0
    if attacker.race.modifiers.heavy_weapon_penalty:
        try:
            weapon = get_weapon(attacker.primary_weapon)
            two_handed = (attacker.secondary_weapon == "Open Hand" and weapon.two_hand)
            is_heavy = weapon.weight >= 4.0 or (weapon.two_hand and two_handed)
            if is_heavy and not (attacker.race.modifiers.spear_exception and weapon.category == "Polearm/Spear"):
                heavy_pen = 10  # -10 accuracy penalty equiv
        except ValueError:
            pass

    # Halfling inherent accuracy bonus: +4 to hit (precision/nimbleness)
    halfling_acc_b = 0
    if attacker.race.name == "Halfling":
        halfling_acc_b = 4

    # Two-handed weapon used with the other hand occupied (shield / second weapon)
    misuse_atk = _offhand_misuse(attacker, wpn_name)[1] if strategy.style != "Opportunity Throw" else 0

    total = roll + dex_b + wpn_b + luck_b + style_b + feint_b + lunge_b + charge_b + throw_b + brawl_b \
               - end_pen - hp0_pen + fav_bonus + martial_bonus + thrown_mastery_b \
               + tactician_b + halfling_acc_b + sure_strike_b - injury_pen - ground_pen - heavy_pen - misuse_atk

    if attacker.race.name == "Lizardfolk":
        # Intended: Lizardfolk armor penalties (dodge_parry_pct) also reduce the ATTACK roll.
        atk_pct = get_lizardfolk_armor_penalties(attacker.armor or "None")["dodge_parry_pct"]
        if atk_pct > 0:
            total = int(total * (1.0 - atk_pct))

    if state.armor_penalty > 0:
        total = int(total * (1.0 - state.armor_penalty))

    if _fury_active(attacker, state):
        total += LIZ_FURY_ATTACK_BONUS

    total += _adapt_bonus(attacker)

    if _dirty_foe_wounded(attacker, _TRAIT_CTX["foe"].get(id(attacker))):
        total += GOB_DIRTY_ATTACK

    if (attacker.race.modifiers.weapon_savant
            and attacker.primary_weapon in attacker.race.modifiers.preferred_weapons):
        total += HALF_ELF_SAVANT_ATTACK

    return max(1, total)


def _defense_roll(
    defender  : Warrior,
    strategy  : Strategy,
    state     : _CState,
    attacker  : Warrior,
    aim_point : str,
    atk_style : str,
    is_parry  : bool = True,
) -> int:
    """
    Parry: d100 + STR_bonus + parry_skill*4 + weapon_skill*3 + luck + style + activity
    Dodge: d100 + DEX_bonus + dodge_skill*4 + weapon_skill*2 + luck + style + size_bonus
    Weapon skill helps both: knowing your weapon improves both blocking and evasion.
    """
    roll      = _d100()
    # Probabilistic luck: 25% chance to apply luck bonus to this defense roll
    luck_b    = _apply_conditional_luck(0, defender, threshold=25)
    props     = get_style_props(strategy.style)
    # Intended: the dodge weapon-skill term uses the PRIMARY weapon's skill even when the
    # defender has been disarmed (the skill is then Open Hand's). Parry uses the item held.
    wpn_skill = _parry_weapon_skill(defender) if is_parry else defender.skills.get(_weapon_skill_key(defender.primary_weapon), 0)

    # DEX training bonus: each trained DEX point adds to defense rolls
    # +2.5 per point for dodge (rounded), +2 per point for parry.
    dex_trained = defender.attribute_gains.get("dexterity", 0)

    r = defender.race.modifiers
    if is_parry:
        str_b    = max(-5, min(5, (get_race_adjusted_strength(defender) - 10) // 2))
        skill_b  = defender.skills.get("parry", 0) * 4
        wpn_b    = wpn_skill * 3
        style_b  = props.parry_bonus * 3
        act_mod  = (5 - strategy.activity) * 2
        dex_train_parry = int(dex_trained * 2)   # +2 per trained DEX point
        race_parry_bonus = r.parry_bonus * 3  # Apply race parry bonus
        # Defend style shield bonus: +2 parry when using a shield
        defend_shield_bonus = 0
        if strategy.style == "Defend" and defender.secondary_weapon in ("Buckler", "Target Shield", "Tower Shield"):
            defend_shield_bonus = 2 * 3  # Scale by 3 like other parry bonuses
        # Apply DEX-based penalty reduction for Half-Orc parry
        effective_parry_penalty = r.parry_penalty - _get_dex_penalty_reduction(defender, r.dex_parry_tiers)
        offhand_parry_b = _get_offhand_parry_bonus(defender)  # off-hand weapon/shield skill
        if _flail_wraps_shield(attacker, defender):
            defend_shield_bonus = 0
            offhand_parry_b = 0
        total    = roll + str_b + skill_b + wpn_b + style_b + act_mod + luck_b + dex_train_parry + race_parry_bonus + defend_shield_bonus + offhand_parry_b - effective_parry_penalty * 3 - _charge_parry_penalty(attacker) - _flail_parry_penalty(attacker) - _guard_damage_penalty(state) - _offhand_parry_pen(defender)
    else:
        dex      = get_effective_dex_for_race(defender.dexterity, defender.armor or "None", defender.helm or "None", defender.race.name)
        dex_b    = max(-8, min(8, (dex - 10)))
        skill_b  = defender.skills.get("dodge", 0) * 4
        wpn_b    = wpn_skill * 2
        style_b  = props.dodge_bonus * 2
        act_mod  = (strategy.activity - 5) * 2
        size_diff= attacker.size - defender.size
        size_b   = 5 if size_diff >= 3 else (-5 if size_diff <= -3 else 0)

        dex_train_dodge = int(dex_trained * 2.5) # +2.5 per trained DEX point
        race_dodge_bonus = r.dodge_bonus * 2  # Apply race dodge bonus
        # Apply DEX-based penalty reduction for Half-Orc dodge
        effective_dodge_penalty = r.dodge_penalty - _get_dex_penalty_reduction(defender, r.dex_dodge_tiers)

        # Acrobatics skill bonus to dodge
        acrobatics_level = defender.skills.get("acrobatics", 0)
        acrobatics_b = acrobatics_level * 2 if acrobatics_level > 0 else 0

        # Tabaxi gain +1 additional acrobatics bonus per level (natural agility synergy)
        if defender.race.name == "Tabaxi" and acrobatics_level > 0:
            acrobatics_b += acrobatics_level

        # Tabaxi natural engagement/withdrawal bonus: bonus dodge when using Engage or Withdraw styles
        engage_withdraw_bonus = 0
        if defender.race.name == "Tabaxi":
            if strategy.style == "Engage & Withdraw":
                engage_withdraw_bonus = acrobatics_level  # Bonus dodge equal to acrobatics skill level

        total    = roll + dex_b + skill_b + wpn_b + style_b + act_mod + size_b + luck_b + dex_train_dodge + race_dodge_bonus - effective_dodge_penalty * 2 + acrobatics_b + engage_withdraw_bonus

        # Heavy weapon dodge penalty for Goblins & Tabaxi
        if defender.race.modifiers.heavy_weapon_penalty:
            try:
                weapon = get_weapon(defender.primary_weapon)
                two_handed = (defender.secondary_weapon == "Open Hand" and weapon.two_hand)
                is_heavy = weapon.weight >= 4.0 or (weapon.two_hand and two_handed)
                if is_heavy and not (defender.race.modifiers.spear_exception and weapon.category == "Polearm/Spear"):
                    total -= 10  # -1 dodge penalty equiv
            except ValueError:
                pass

    # Elf dual-wielding parry bonus: scales +10 to +20 based on skill
    if is_parry and _is_elf_dual_wielding_finesse(defender):
        elf_bonus = _get_elf_dual_wield_parry_bonus(defender)
        if elf_bonus > 0:
            total += elf_bonus

    # Martial Combat bonus: scales +4 to +8 parry/dodge based on skill
    if _has_martial_combat_bonus(defender) and _is_martial_ready(defender, strategy.style):
        mc_bonus = _get_martial_combat_parry_bonus(defender, strategy.style)
        if mc_bonus > 0:
            total += mc_bonus

    # Decoy baits the defender into committing to the guarded spot, so the
    # defense_point bonus is cancelled when the attacker is using Decoy.
    if (strategy.defense_point != "None"
            and strategy.defense_point == aim_point
            and atk_style != "Decoy"):
        total += 15

    try:
        sec_w = get_weapon(defender.secondary_weapon or "Open Hand")
        if sec_w.is_shield and not _flail_wraps_shield(attacker, defender):
            shield_val = 10 if defender.race.modifiers.shield_bonus else 5
            total += shield_val
    except ValueError:
        pass

    if props.total_kill_mode:
        return max(1, roll // 3)

    _phase2 = state.warrior.max_endurance * 0.25
    if state.endurance < _phase2 and strategy.style in _AGGRESSIVE_STYLES:
        total -= 15
    if state.is_on_ground:
        total -= 25
    if state.current_hp <= 0:
        total -= 30

    # Injury Penalties
    if "head" in state.triggered_injuries:
        total -= state.triggered_injuries["head"] * 4
    if not is_parry and ("primary_leg" in state.triggered_injuries or "secondary_leg" in state.triggered_injuries):
        total -= 15
    if is_parry and "primary_arm" in state.triggered_injuries:
        total -= state.triggered_injuries["primary_arm"] * 3

    if defender.race.name == "Lizardfolk":
        dp_pct = get_lizardfolk_armor_penalties(defender.armor or "None")["dodge_parry_pct"]
        if dp_pct > 0:
            total = int(total * (1.0 - dp_pct))

    # Overencumbrance penalty applies to final defensive effort (Parry and Dodge)
    if state.armor_penalty > 0:
        total = int(total * (1.0 - state.armor_penalty))

    # Tactician's edge: +5 defense vs aggressive attackers, -4 vs methodical (Gnome racial)
    # Reduced to +2 vs Half-Orc only (brute force is unpredictable)
    if defender.race.modifiers.tactician_edge and atk_style:
        if atk_style in _TACTICIAN_FAVORED:
            total += 2 if attacker.race.name == "Half-Orc" else 4
        elif atk_style in _TACTICIAN_DISFAVORED:
            total -= 4

    total += _adapt_bonus(defender) + _underdog_bonus(defender, state, attacker)

    if (not is_parry and defender.race.modifiers.cornered_rat
            and state.hp_pct <= GOB_CORNERED_HP_PCT):
        total += GOB_CORNERED_DODGE

    if is_parry:
        total += _dual_heritage_parry(defender)

    return max(1, total)


# ---------------------------------------------------------------------------
# DECOY FEINT
# ---------------------------------------------------------------------------
# Defender-penalty when a Decoy feint lands on the defender this action.
DECOY_FEINT_PENALTY = 20


def _attempt_feint(attacker: Warrior, defender: Warrior, def_style: str) -> bool:
    """
    Decoy pre-attack misdirection roll.

    Chance = 25 + feint_skill*5 + DEX_bonus + luck//3, capped at 85%.
    Counterstrike defenders have a strong chance to read the feint and
    negate it entirely (their whole style is waiting for the tell).
    """
    if def_style == "Counterstrike":
        read_chance = 55 + defender.skills.get("parry", 0) * 3
        if random.randint(1, 100) <= read_chance:
            return False

    feint_skill = attacker.skills.get("feint", 0)
    dex_bonus   = max(0, (attacker.dexterity - 10) // 2)
    chance      = 25 + feint_skill * 5 + dex_bonus + attacker.luck // 3
    chance      = min(85, chance)
    return random.randint(1, 100) <= chance


# ---------------------------------------------------------------------------
# CALCULATED ATTACK PRECISION
# ---------------------------------------------------------------------------
# When a Calculated Attack strike lands a precision roll, the attacker
# threads the blow through a seam in the defender's guard or armor.
CA_PRECISION_DAMAGE_BONUS = 3      # flat damage bonus on precision hits
CA_PRECISION_ARMOR_BYPASS = 0.60   # fraction of armor DV ignored on precision hits
CA_PROBE_EMIT_CHANCE      = 25     # % chance to flavor a failed CA probe on a miss


def _attempt_precision_strike(
    attacker : Warrior,
    defender : Warrior,
    weapon   : "Weapon",
    def_style: str,
) -> bool:
    """
    Pre-attack precision roll for Calculated Attack.

    Big/clunky weapons cannot finesse a seam. The style still delivers its
    baseline +2 damage modifier on every hit, but no precision bonus fires.

    Chance = 20 + weapon_skill*3 + DEX_bonus + luck/3
             - max(def_parry, def_dodge)*4
             - weight-class penalty
             - small buffer for actively defensive styles
    Clamped to [0, 75].
    """
    # Weight gate: very heavy weapons cannot precision-strike at all
    if weapon.weight >= 6.0:
        return False
    if "Calculated Attack" in (weapon.weak_styles or []):
        return False

    wpn_skill = attacker.skills.get(weapon.skill_key, 0)
    dex_bonus = max(0, (attacker.dexterity - 10) // 2)
    chance    = 20 + wpn_skill * 3 + dex_bonus + attacker.luck // 3

    # Heavier weapons erode precision chance. Calibrated so the "precise"
    # weapon tier (< 3.5 wt - stilettos, daggers, short swords, epees) takes
    # no penalty, mid-weight weapons take a small bite, and anything near
    # great-weapon weight is penalized severely.
    if weapon.weight >= 4.5:
        chance -= 25
    elif weapon.weight >= 3.5:
        chance -= 10

    # Defender's best of parry/dodge is the primary counter
    best_def_skill = max(
        defender.skills.get("parry", 0),
        defender.skills.get("dodge", 0),
    )
    chance -= best_def_skill * 4

    # Actively defensive styles get a small additional buffer - they aren't
    # guaranteed to shut down the probe, but they're harder to finesse
    if def_style in ("Parry", "Defend", "Wall of Steel", "Counterstrike"):
        chance -= 5

    chance = max(0, min(75, chance))
    return random.randint(1, 100) <= chance


# ---------------------------------------------------------------------------
# STRENGTH DAMAGE BONUS
# ---------------------------------------------------------------------------

def _str_damage_bonus(weapon: Weapon, attacker: Warrior, two_handed: bool = False,
                      eff_str_override: int = None) -> float:
    """Bonus damage multiplier from having strength above the weapon's minimum requirement.

    Open Hand (natural weapon, req STR 3): 5% per point above 3, capped at 100%.
    Small weapons  (weight ≤ 3.9 lbs):    5% per point above req, capped at  30%.
    Medium weapons (weight 4.0–5.9 lbs):  3% per point above req, capped at  20%.
    Heavy weapons  (weight ≥ 6.0 lbs):    no bonus.

    Light's cap was trimmed from 40% since raw DPS math alone made it look
    like it could out-damage heavy's whole ceiling on attack speed. But
    controlled sims (same stats/skills, only weapon class differs, full
    Strength investment) showed heavy was never actually behind in win rate
    despite its lower theoretical DPS ceiling - big, infrequent hits have
    their own edge (easier knockdowns, injury-threshold crossings, faster
    concede/death-check triggers) that raw DPS doesn't capture. Giving heavy
    ANY positive Strength bonus on top of that (even a small capped one)
    measurably tipped it into a clear favorite in those sims; 0% bonus is
    what actually produced a ~50/50 result against both other tiers.

    eff_str_override: pass a pre-capped effective STR (used for Opportunity Throw
    to enforce the STR-14 throw-damage ceiling).

    Returns a float 0.0–1.0 that callers add to 1.0 before multiplying raw damage.
    """
    weight = weapon.weight
    req_str = min_str_for_weight(weight, two_handed)
    eff_str = eff_str_override if eff_str_override is not None \
              else get_effective_strength_for_weapons(attacker)
    pts_above = max(0, eff_str - req_str)

    if _is_open_hand_weapon(weapon.skill_key):
        return min(1.00, pts_above * 0.05)
    if weight <= 3.9:
        return min(0.30, pts_above * 0.05)
    if weight <= 5.9:
        return min(0.20, pts_above * 0.03)
    return 0.0


def _ot_eff_str(attacker: Warrior) -> int:
    """Effective STR for Opportunity Throw damage, capped at base STR 14.
    STR above 14 adds no throw damage — further gains come from skill only.
    """
    eff = get_effective_strength_for_weapons(attacker)
    _adj_str = get_race_adjusted_strength(attacker)
    if _adj_str > 14:
        eff -= (_adj_str - 14)   # remove excess above cap
    return max(0, eff)


# ---------------------------------------------------------------------------
# DAMAGE (HYBRID)
# ---------------------------------------------------------------------------

def _calc_damage_hybrid(
    attacker        : Warrior,
    atk_strategy    : Strategy,
    weapon_name     : str,
    defender        : Warrior,
    margin          : int,
    precision_bypass: float = 0.0,
    style_compat_penalty: float = 1.0,   # intentionally unused: weapon/style mismatch only affects the attack roll
) -> Tuple[int, str]:
    """
    Simple damage system: baseline damage scaled by stats/skills, margin-based range,
    1.15x multiplier for versatile two-handed weapons, percentage-based armor reduction.
    """
    try:
        weapon = get_weapon(weapon_name)
    except ValueError:
        weapon = OPEN_HAND

    wpn_key = _weapon_skill_key(weapon_name)
    two_handed = (attacker.secondary_weapon == "Open Hand" and weapon.two_hand)
    wpn_skill = attacker.skills.get(wpn_key, 0)

    # Opportunity Throw: strength contributes less to thrown damage than to melee.
    # Technique and timing matter more than raw muscle when releasing a weapon.
    # Rules for OT damage:
    #   1. STR contribution is halved (technique > muscle for throws).
    #   2. STR above base 14 adds NO additional throw damage — further gains
    #      come from weapon skill and Throw skill (+0.5 ceiling per level).
    _is_ot = (atk_strategy.style == "Opportunity Throw")

    # Simple stat and skill scaling: STR bonus + weapon skill bonus
    _str_for_ot  = min(get_race_adjusted_strength(attacker), 14) if _is_ot else get_race_adjusted_strength(attacker)
    str_bonus    = (_str_for_ot - 10) * (0.5 if _is_ot else 1.0)
    skill_bonus  = wpn_skill * 1.0
    charge_dmg   = _charge_damage_bonus(attacker, weapon_name)
    throw_dmg    = _throw_damage_bonus(attacker, atk_strategy)
    brawl_dmg    = _brawl_damage_bonus(attacker, atk_strategy)
    bonus        = max(-10, str_bonus + skill_bonus + charge_dmg + throw_dmg + brawl_dmg)

    # Generic dual-wielding bonus
    dual_wield_bonus = 0
    if attacker.secondary_weapon != "Open Hand":
        try:
            secondary_wpn_obj = get_weapon(attacker.secondary_weapon)
            primary_wpn_obj = get_weapon(attacker.primary_weapon)
            if not secondary_wpn_obj.is_shield and not primary_wpn_obj.is_shield:
                dual_wield_bonus = 2 # Small flat bonus for dual-wielding non-finesse
        except ValueError:
            pass

    base_ceiling = weapon.damage_top + bonus + dual_wield_bonus
    base_floor = weapon.damage_base + max(0, (bonus + dual_wield_bonus) * 0.3)

    # Calculate raw damage based on margin (0 = floor, high margin = ceiling)
    fraction = max(0.0, min(1.00, margin / 55.0))
    raw = max(1, int(base_floor + (base_ceiling - base_floor) * fraction))

    # Versatile weapon two-handed bonus: 1.15x damage multiplier
    if _is_versatile_two_handed(wpn_key, attacker):
        raw = int(raw * 1.15)

    # Strength-above-minimum bonus.
    # OT: use STR-14-capped effective STR, then halve the result.
    if _is_ot:
        _eff_str_ot    = _ot_eff_str(attacker)
        str_bonus_mult = _str_damage_bonus(weapon, attacker, two_handed,
                                           eff_str_override=_eff_str_ot) * 0.5
        weight_pen     = strength_penalty(weapon.weight, _eff_str_ot, two_handed) * 0.5
    else:
        effective_str  = get_effective_strength_for_weapons(attacker)
        str_bonus_mult = _str_damage_bonus(weapon, attacker, two_handed)
        # Weight check uses the two-handed capacity for two-handers (the off-hand penalty below replaces the old
        # one-handed weight shortfall, so the two do not stack).
        weight_pen     = strength_penalty(weapon.weight, effective_str, two_handed or two_hand_class(weapon) is not None)

    if str_bonus_mult > 0.0:
        raw = int(raw * (1.0 + str_bonus_mult))
    if weight_pen > 0:
        raw = int(raw * (1.0 - weight_pen))
    if not _is_ot:
        _misuse_mult = _offhand_misuse(attacker, weapon_name)[0]
        if _misuse_mult < 1.0:
            raw = max(1, int(raw * _misuse_mult))

    # Finesse weapon precision bonus (parity with verbose path)
    if wpn_key in FINESSE_DAMAGE_WEAPONS and margin >= 10:
        raw += wpn_skill

    # Favorite weapon damage bonus: +1 raw damage
    if attacker.favorite_weapon and weapon_name == attacker.favorite_weapon:
        raw += 1

    # Lizardfolk natural weapon bonus: +2 to +5 for Open Hand style
    if attacker.race.modifiers.natural_weapon_bonus:
        natural_bonus = _get_lizardfolk_natural_weapon_bonus(attacker)
        raw += natural_bonus

    # Racial damage flat bonus/penalty (e.g. Half-Orc +8, Halfling -6)
    race_dmg_net = attacker.race.modifiers.damage_bonus - attacker.race.modifiers.damage_penalty
    if race_dmg_net != 0:
        raw += race_dmg_net

    # Elf dual-wield finesse damage bonus (+3 at off-hand skill 0 .. +7 at skill 9)
    raw += _get_elf_dual_wield_damage_bonus(attacker)

    # Halfling weapon-weight-based damage modifier
    if attacker.race.name == "Halfling":
        halfling_dmg_mod = _get_halfling_weapon_weight_damage_modifier(weapon.weight)
        if halfling_dmg_mod != 0:
            raw += halfling_dmg_mod

    if _fury_active(attacker, _TRAIT_CTX["st"].get(id(attacker))):
        raw += LIZ_FURY_DAMAGE_BONUS
    raw += _bloodrage_bonus(attacker, _TRAIT_CTX["st"].get(id(attacker)))
    if _dirty_foe_wounded(attacker, _TRAIT_CTX["st"].get(id(defender))):
        raw += GOB_DIRTY_DAMAGE
    raw += _dual_heritage_damage(attacker)

    # Calculate armor reduction
    armor_nm = defender.armor or "None"
    helm_nm = defender.helm or "None"
    defense = get_effective_defense_for_race(armor_nm, helm_nm, defender.race.name)
    if attacker.race.modifiers.brute_force:
        defense = max(0, defense - ORC_BRUTE_ARMOR_PEN)

    # Armor-piercing weapons reduce defense effectiveness
    if weapon.armor_piercing and is_ap_vulnerable(armor_nm):
        defense = max(0, defense // 2)

    # Calculated Attack precision hits thread a seam in the armor, bypassing
    # a fraction of the defender's defense value for this strike only.
    # Allow finesse (small, high-DEX/intelligence) builds to gain a small
    # precision bypass based on Dexterity, Intelligence, and weapon skill.
    finesse_bypass = 0.0
    try:
        if wpn_key in FINESSE_DAMAGE_WEAPONS:
            finesse_bypass = min(FINESSE_BYPASS_CAP, max(0.0,
                (attacker.dexterity - 12) * FINESSE_DEX_MULT +
                max(0, attacker.intelligence - 10) * FINESSE_INT_MULT +
                (wpn_skill * FINESSE_SKILL_MULT)
            ))
    except Exception:
        finesse_bypass = 0.0

    strike_bypass = _strike_armor_bypass(attacker, wpn_key)
    total_bypass = min(1.0, precision_bypass + finesse_bypass + strike_bypass)
    if total_bypass > 0.0:
        defense = max(0, int(defense * (1.0 - total_bypass)))

    # Apply percentage-based armor reduction (4% per defense point, capped at 76%)
    armor_reduction = min(0.76, defense * 0.04)
    final_damage = int(raw * (1.0 - armor_reduction))

    # Half-Orc Armor Penetration: 15% of raw damage bypasses armor
    if attacker.race.name == "Half-Orc":
        penetrating_damage = int(raw * 0.15)
        final_damage += penetrating_damage

    # Slash style damage bonus: +8 damage when using Slash style
    if atk_strategy.style == "Slash":
        final_damage += SLASH_STYLE_DAMAGE_BONUS

    return max(1, final_damage), weapon.category


# ---------------------------------------------------------------------------
# VERBOSE ROLL FUNCTIONS  (used only when debug_logger is active)
# Each function mirrors its normal counterpart exactly but also returns a
# components dict so the admin log can show the full calculation breakdown.
# ---------------------------------------------------------------------------

def _initiative_roll_verbose(warrior: "Warrior", strategy: "Strategy", state: "_CState"):
    roll         = _d100()
    dex = get_effective_dex_for_race(
        warrior.dexterity,
        warrior.armor or "None",
        warrior.helm or "None",
        warrior.race.name)
    dex_bonus    = max(-10, min(10, (dex - 10) * 2))
    # Mirror _initiative_roll exactly: x4 per level at level 5+, x3 below
    init_val     = warrior.skills.get("initiative", 0)
    skill_bonus  = init_val * 4 if init_val >= 5 else init_val * 3
    luck_bonus   = _apply_conditional_luck(0, warrior, threshold=25)
    r            = warrior.race.modifiers
    race_init    = r.initiative_bonus + _get_dex_penalty_reduction(warrior, r.dex_initiative_tiers)
    props        = get_style_props(strategy.style)
    style_mod    = props.initiative_bonus
    activity_mod = (strategy.activity - 5) * 2
    _phase2  = state.warrior.max_endurance * 0.25
    end_pen  = int(max(0, (_phase2 - state.endurance) / max(1.0, _phase2) * 12)) if state.endurance < _phase2 else 0
    injury_pen = 0
    if "head" in state.triggered_injuries:
        injury_pen += state.triggered_injuries["head"] * 5
    if "primary_leg" in state.triggered_injuries or "secondary_leg" in state.triggered_injuries:
        injury_pen += 10
    if state.is_on_ground:
        result = max(1, roll // 2)
        return result, {"d100": roll, "on_ground_halved": "(÷2)"}
    result = max(1, roll + dex_bonus + skill_bonus + luck_bonus + race_init + style_mod + activity_mod - end_pen - injury_pen)
    comps = {
        "d100": roll,
        "dex_bonus": dex_bonus,
        "init_skill": skill_bonus,
        "luck": luck_bonus,
        "race_init": race_init,
        "style_mod": style_mod,
        "activity_mod": activity_mod,
        "end_pen": -end_pen if end_pen else 0,
        "injury_pen": -injury_pen if injury_pen else 0,
    }

    if state.armor_penalty > 0:
        result = int(result * (1.0 - state.armor_penalty))
        comps["overencumbrance_pen"] = -int(state.armor_penalty * 100)

    if warrior.race.name == "Lizardfolk":
        init_pct = get_lizardfolk_armor_penalties(warrior.armor or "None")["initiative_pct"]
        if init_pct > 0:
            result = max(1, int(result * (1.0 - init_pct)))
            comps["lizard_armor_init_pct"] = -int(init_pct * 100)
    return result, comps


def _attack_roll_verbose(attacker: "Warrior", strategy: "Strategy", state: "_CState", foe_style: str = "",
                         weapon: Optional[str] = None, foe_race: str = ""):
    roll    = _d100()
    dex = get_effective_dex_for_race(
        attacker.dexterity,
        attacker.armor or "None",
        attacker.helm or "None",
        attacker.race.name)
    dex_b   = max(-8, min(8, (dex - 10)))
    wpn_name = weapon or attacker.primary_weapon
    wpn_key = _weapon_skill_key(wpn_name)
    wpn_sk  = attacker.skills.get(wpn_key, 0)
    wpn_b   = wpn_sk * 5
    luck_b  = _apply_conditional_luck(0, attacker, threshold=25)
    props   = get_style_props(strategy.style)
    style_b = 0  # Speed no longer affects accuracy with fixed 10 APM
    feint_b = attacker.skills.get("feint", 0) * 2
    lunge_b = attacker.skills.get("lunge", 0) * 3 if strategy.style == "Lunge" else 0
    charge_b = _charge_attack_bonus(attacker, wpn_name) + _spear_charge_opener(attacker, strategy, state, weapon)
    sure_strike_b = 15 if strategy.style == "Sure Strike" else 0
    _phase2 = state.warrior.max_endurance * 0.25
    end_pen = 15 if state.endurance < _phase2 and strategy.style in _AGGRESSIVE_STYLES else 0
    hp0_pen = 30 if state.current_hp <= 0 else 0
    fav_b   = 5 if (attacker.favorite_weapon and wpn_name == attacker.favorite_weapon) else 0
    martial_b = 0
    if _has_martial_combat_bonus(attacker) and _is_martial_ready(attacker, strategy.style):
        martial_b = _get_martial_combat_accuracy_bonus(attacker, strategy.style)
    if strategy.style == "Martial Combat" and _is_martial_ready(attacker, strategy.style):
        martial_b += 1  # Style bonus: +1 when Martial Combat + unarmed/mc weapon
    thrown_b = 10 if (strategy.style == "Opportunity Throw" and attacker.race.modifiers.thrown_mastery) else 0
    tactician_b = 0
    if attacker.race.modifiers.tactician_edge and foe_style:
        if foe_style in _TACTICIAN_FAVORED:
            # Reduced to +4 vs Half-Orc only (brute force is unpredictable)
            tactician_b = 4 if foe_race == "Half-Orc" else 6   # foe_race fix: was testing the attacker's own race
        elif foe_style in _TACTICIAN_DISFAVORED: tactician_b = -6

    ground_pen = 25 if state.is_on_ground else 0

    # Heavy weapon penalty for Goblins & Tabaxi
    heavy_pen = 0
    if attacker.race.modifiers.heavy_weapon_penalty:
        try:
            weapon = get_weapon(attacker.primary_weapon)
            two_handed = (attacker.secondary_weapon == "Open Hand" and weapon.two_hand)
            is_heavy = weapon.weight >= 4.0 or (weapon.two_hand and two_handed)
            if is_heavy and not (attacker.race.modifiers.spear_exception and weapon.category == "Polearm/Spear"):
                heavy_pen = 10  # -10 accuracy penalty equiv
        except ValueError:
            pass

    throw_b = _throw_attack_bonus(attacker, strategy)
    brawl_b = _brawl_attack_bonus(attacker, strategy)

    # Injury penalties (mirror _attack_roll)
    injury_pen = 0
    if "head" in state.triggered_injuries:
        injury_pen += state.triggered_injuries["head"] * 4
    if "primary_arm" in state.triggered_injuries:
        injury_pen += state.triggered_injuries["primary_arm"] * 3
    if state.is_weapon_dropped:
        injury_pen += 20  # Fighting unarmed unexpectedly is hard

    # Halfling inherent accuracy bonus (mirror _attack_roll)
    halfling_acc_b = 4 if attacker.race.name == "Halfling" else 0

    misuse_atk = _offhand_misuse(attacker, wpn_name)[1] if strategy.style != "Opportunity Throw" else 0

    result  = roll + dex_b + wpn_b + luck_b + style_b + feint_b + lunge_b + charge_b + throw_b + brawl_b - end_pen - hp0_pen + fav_b + martial_b + thrown_b + tactician_b + halfling_acc_b + sure_strike_b - injury_pen - ground_pen - heavy_pen - misuse_atk
    comps = {
        "d100": roll,
        "dex_bonus": dex_b,
        f"wpn_skill(lv{wpn_sk})x5": wpn_b,
        "luck": luck_b,
        "style_mod": style_b,
        "feint": feint_b,
        "lunge": lunge_b,
        "charge": charge_b,
        "throw": throw_b,
        "brawl": brawl_b,
        "fav_bonus": fav_b,
        "martial_combat": martial_b,
        "thrown_mastery": thrown_b,
        "tactician_edge": tactician_b,
        "halfling_accuracy": halfling_acc_b,
        "injury_pen": -injury_pen if injury_pen else 0,
        "ground_pen": -ground_pen if ground_pen else 0,
        "end_pen": -end_pen if end_pen else 0,
        "hp0_pen": -hp0_pen if hp0_pen else 0,
        "heavy_weapon_pen": -heavy_pen if heavy_pen else 0,
        "two_hander_offhand_pen": -misuse_atk if misuse_atk else 0,
    }

    if attacker.race.name == "Lizardfolk":
        # Intended: Lizardfolk armor penalties (dodge_parry_pct) also reduce the ATTACK roll.
        atk_pct = get_lizardfolk_armor_penalties(attacker.armor or "None")["dodge_parry_pct"]
        if atk_pct > 0:
            result = int(result * (1.0 - atk_pct))
            comps["lizard_armor_atk_pct"] = -int(atk_pct * 100)

    if state.armor_penalty > 0:
        result = int(result * (1.0 - state.armor_penalty))
        comps["overencumbrance_pen"] = -int(state.armor_penalty * 100)
    result = max(1, result)
    return result, comps


def _defense_roll_verbose(
    defender: "Warrior", strategy: "Strategy", state: "_CState",
    attacker: "Warrior", aim_point: str, atk_style: str, is_parry: bool = True,
):
    roll      = _d100()
    # Probabilistic luck: 25% chance to apply luck bonus to this defense roll
    luck_b    = _apply_conditional_luck(0, defender, threshold=25)
    props     = get_style_props(strategy.style)
    # Intended: the dodge weapon-skill term uses the PRIMARY weapon's skill even when the
    # defender has been disarmed (the skill is then Open Hand's). Parry uses the item held.
    wpn_skill = _parry_weapon_skill(defender) if is_parry else defender.skills.get(_weapon_skill_key(defender.primary_weapon), 0)
    dex_trained = defender.attribute_gains.get("dexterity", 0)
    comps ={"d100": roll, "luck": luck_b}

    if is_parry:
        str_b         = max(-5, min(5, (get_race_adjusted_strength(defender) - 10) // 2))
        skill_b       = defender.skills.get("parry", 0) * 4
        wpn_b         = wpn_skill * 3
        style_b       = props.parry_bonus * 3
        act_mod       = (5 - strategy.activity) * 2
        dex_train     = int(dex_trained * 2)
        race_parry    = defender.race.modifiers.parry_bonus * 3
        _rm = defender.race.modifiers
        # Mirror _defense_roll: Half-Orc DEX tiers reduce the race parry penalty
        race_parry_pen = (_rm.parry_penalty - _get_dex_penalty_reduction(defender, _rm.dex_parry_tiers)) * 3
        # Defend style shield bonus: +2 parry when using a shield
        defend_shield_bonus = 0
        if strategy.style == "Defend" and defender.secondary_weapon in ("Buckler", "Target Shield", "Tower Shield"):
            defend_shield_bonus = 2 * 3  # Scale by 3 like other parry bonuses
        offhand_parry_b = _get_offhand_parry_bonus(defender)  # off-hand weapon/shield skill
        if _flail_wraps_shield(attacker, defender):
            defend_shield_bonus = 0
            offhand_parry_b = 0
        charge_pen    = _charge_parry_penalty(attacker)
        flail_pen     = _flail_parry_penalty(attacker)
        guard_pen     = _guard_damage_penalty(state)
        misuse_pen    = _offhand_parry_pen(defender)
        total         = roll + str_b + skill_b + wpn_b + style_b + act_mod + luck_b + dex_train + race_parry + defend_shield_bonus + offhand_parry_b - race_parry_pen - charge_pen - flail_pen - guard_pen - misuse_pen
        comps.update({
            "offhand_parry_skill": offhand_parry_b,
            "two_hander_offhand_pen": -misuse_pen if misuse_pen else 0,
            "str_bonus": str_b,
            f"parry_skill(lv{defender.skills.get('parry',0)})x4": skill_b,
            f"wpn_skill(lv{wpn_skill})x3": wpn_b,
            "style_parry": style_b,
            "activity_mod": act_mod,
            "dex_trained_x2": dex_train,
            "race_parry_x3": race_parry,
            "defend_shield_bonus": defend_shield_bonus,
            "race_parry_pen_x3": -race_parry_pen,
            "charge_spear_thrust_pen": -charge_pen,
            "flail_wraps_parry_pen": -flail_pen,
            "cleave_guard_damage_pen": -guard_pen,
        })
    else:
        dex      = get_effective_dex_for_race(defender.dexterity, defender.armor or "None", defender.helm or "None", defender.race.name)
        dex_b    = max(-8, min(8, (dex - 10)))
        skill_b  = defender.skills.get("dodge", 0) * 4
        wpn_b    = wpn_skill * 2
        style_b  = props.dodge_bonus * 2
        act_mod  = (strategy.activity - 5) * 2
        size_diff= attacker.size - defender.size
        size_b   = 5 if size_diff >= 3 else (-5 if size_diff <= -3 else 0)

        dex_train= int(dex_trained * 2.5)
        race_dg  = defender.race.modifiers.dodge_bonus * 2
        _rm = defender.race.modifiers
        # Mirror _defense_roll: Half-Orc DEX tiers reduce the race dodge penalty
        race_dg_pen = (_rm.dodge_penalty - _get_dex_penalty_reduction(defender, _rm.dex_dodge_tiers)) * 2
        acro_lv  = defender.skills.get("acrobatics", 0)
        acro_b   = acro_lv * 2 if acro_lv > 0 else 0

        # Tabaxi gain +1 additional acrobatics bonus per level
        tabaxi_acro_bonus = 0
        if defender.race.name == "Tabaxi" and acro_lv > 0:
            tabaxi_acro_bonus = acro_lv
            acro_b += tabaxi_acro_bonus

        # Tabaxi engage/withdraw bonus
        engage_withdraw_bonus = 0
        if defender.race.name == "Tabaxi" and strategy.style == "Engage & Withdraw":
            engage_withdraw_bonus = acro_lv

        total    = roll + dex_b + skill_b + wpn_b + style_b + act_mod + size_b + luck_b + dex_train + race_dg - race_dg_pen + acro_b + engage_withdraw_bonus

        heavy_pen = 0
        if defender.race.modifiers.heavy_weapon_penalty:
            try:
                _w = get_weapon(defender.primary_weapon)
                _2h = (defender.secondary_weapon == "Open Hand" and _w.two_hand)
                if (_w.weight >= 4.0 or (_w.two_hand and _2h)) and not (defender.race.modifiers.spear_exception and _w.category == "Polearm/Spear"):
                    total -= 10
                    heavy_pen = -10
            except ValueError:
                pass
        comps.update({
            "dex_bonus": dex_b,
            f"dodge_skill(lv{defender.skills.get('dodge',0)})x4": skill_b,
            f"wpn_skill(lv{wpn_skill})x2": wpn_b,
            "style_dodge": style_b,
            "activity_mod": act_mod,
            "size_diff": size_b,
            "dex_trained_x2.5": dex_train,
            "race_dodge_x2": race_dg,
            "race_dodge_pen_x2": -race_dg_pen,
            "acrobatics_x2": acro_lv * 2 if acro_lv > 0 else 0,
            "tabaxi_acro_bonus": tabaxi_acro_bonus if tabaxi_acro_bonus else 0,
            "tabaxi_engage_withdraw": engage_withdraw_bonus if engage_withdraw_bonus else 0,
            "heavy_wpn_pen": heavy_pen if heavy_pen else 0,
        })

    elf_dual_bonus = 0
    if is_parry and _is_elf_dual_wielding_finesse(defender):
        elf_dual_bonus = _get_elf_dual_wield_parry_bonus(defender)
        if elf_dual_bonus > 0:
            total += elf_dual_bonus
    if elf_dual_bonus:
        comps["elf_dual_wielding_parry"] = elf_dual_bonus

    martial_bonus = 0
    if _has_martial_combat_bonus(defender) and _is_martial_ready(defender, strategy.style):
        martial_bonus = _get_martial_combat_parry_bonus(defender, strategy.style)
        if martial_bonus > 0:
            total += martial_bonus
    if martial_bonus:
        comps["martial_combat"] = martial_bonus

    def_pt_bonus = 0
    if strategy.defense_point != "None" and strategy.defense_point == aim_point and atk_style != "Decoy":
        total += 15
        def_pt_bonus = 15
    comps["def_point_bonus"] = def_pt_bonus

    shield_b = 0
    try:
        sec_w = get_weapon(defender.secondary_weapon or "Open Hand")
        if sec_w.is_shield and not _flail_wraps_shield(attacker, defender):
            shield_b = 10 if defender.race.modifiers.shield_bonus else 5
            total += shield_b
    except ValueError:
        pass
    if shield_b:
        comps["shield_bonus"] = shield_b

    if props.total_kill_mode:
        total = max(1, roll // 3)
        comps["total_kill_mode_override"] = True
        return total, comps

    _phase2 = state.warrior.max_endurance * 0.25
    end_pen = 15 if state.endurance < _phase2 and strategy.style in _AGGRESSIVE_STYLES else 0
    if end_pen:
        total -= end_pen
    if state.is_on_ground:
        total -= 25
        comps["ground_pen"] = -25
    if state.current_hp <= 0:
        total -= 30
        comps["hp0_pen"] = -30
    if end_pen:
        comps["end_pen"] = -end_pen

    # Injury penalties (mirror _defense_roll)
    injury_pen = 0
    if "head" in state.triggered_injuries:
        injury_pen += state.triggered_injuries["head"] * 4
    if not is_parry and ("primary_leg" in state.triggered_injuries or "secondary_leg" in state.triggered_injuries):
        injury_pen += 15
    if is_parry and "primary_arm" in state.triggered_injuries:
        injury_pen += state.triggered_injuries["primary_arm"] * 3
    if injury_pen:
        total -= injury_pen
        comps["injury_pen"] = -injury_pen

    if defender.race.name == "Lizardfolk":
        dp_pct = get_lizardfolk_armor_penalties(defender.armor or "None")["dodge_parry_pct"]
        if dp_pct > 0:
            total = int(total * (1.0 - dp_pct))
            comps["lizard_armor_dp_pct"] = -int(dp_pct * 100)

    # Overencumbrance penalty applies to final defensive effort
    if state.armor_penalty > 0:
        total = int(total * (1.0 - state.armor_penalty))
        comps["overencumbrance_pen"] = -int(state.armor_penalty * 100)

    # Tactician's edge (mirror _defense_roll)
    if defender.race.modifiers.tactician_edge and atk_style:
        _tac = 0
        if atk_style in _TACTICIAN_FAVORED:
            _tac = 2 if attacker.race.name == "Half-Orc" else 4
        elif atk_style in _TACTICIAN_DISFAVORED:
            _tac = -4
        if _tac:
            total += _tac
            comps["tactician_edge"] = _tac

    return max(1, total), comps


def _calc_damage_verbose(
    attacker, atk_strategy, weapon_name: str, defender,
    margin: int, precision_bypass: float = 0.0, style_compat_penalty: float = 1.0,
):
    """Mirrors _calc_damage_hybrid but also returns a steps dict for the debug log."""
    try:
        weapon = get_weapon(weapon_name)
    except ValueError:
        weapon = OPEN_HAND

    two_handed = (attacker.secondary_weapon == "Open Hand" and weapon.two_hand)
    wpn_key = _weapon_skill_key(weapon_name)
    is_small   = wpn_key in FINESSE_DAMAGE_WEAPONS
    wpn_skill = attacker.skills.get(wpn_key, 0)
    steps: dict = {}

    # Generic dual-wielding bonus
    dual_wield_bonus = 0
    if attacker.secondary_weapon != "Open Hand":
        try:
            secondary_wpn_obj = get_weapon(attacker.secondary_weapon)
            primary_wpn_obj = get_weapon(attacker.primary_weapon)
            if not secondary_wpn_obj.is_shield and not primary_wpn_obj.is_shield:
                dual_wield_bonus = 2
        except ValueError:
            pass

    # Mirror _calc_damage_hybrid exactly (OT: halved + STR 14 cap)
    _is_ot       = (atk_strategy.style == "Opportunity Throw")
    _str_for_ot  = min(get_race_adjusted_strength(attacker), 14) if _is_ot else get_race_adjusted_strength(attacker)
    str_bonus    = (_str_for_ot - 10) * (0.5 if _is_ot else 1.0)
    skill_bonus = wpn_skill * 1.0
    charge_dmg = _charge_damage_bonus(attacker, weapon_name)
    throw_dmg = _throw_damage_bonus(attacker, atk_strategy)
    brawl_dmg = _brawl_damage_bonus(attacker, atk_strategy)
    bonus = max(-10, str_bonus + skill_bonus + charge_dmg + throw_dmg + brawl_dmg)

    base_ceiling = weapon.damage_top + bonus + dual_wield_bonus
    base_floor = weapon.damage_base + max(0, (bonus + dual_wield_bonus) * 0.3)

    steps["damage_base"] = weapon.damage_base
    steps["damage_top"] = weapon.damage_top
    steps["str_bonus"] = str_bonus
    steps["ot_str_scale"] = "0.5x (throw)" if _is_ot else "1.0x (melee)"
    steps["skill_bonus"] = skill_bonus
    steps["charge_bonus"] = charge_dmg
    steps["throw_bonus"] = throw_dmg
    steps["brawl_bonus"] = brawl_dmg
    steps["bonus"] = bonus
    steps["dual_wield_bonus"] = dual_wield_bonus
    steps["base_floor"] = round(base_floor, 2)
    steps["base_ceiling"] = round(base_ceiling, 2)

    fraction = max(0.0, min(1.00, margin / 55.0))
    raw = max(1, int(base_floor + (base_ceiling - base_floor) * fraction))
    steps["fraction"] = round(fraction, 3)

    # Versatile weapon two-handed bonus: 1.15x damage multiplier
    if _is_versatile_two_handed(wpn_key, attacker):
        raw = int(raw * 1.15)
        steps["two_hand_mult"] = 1.15
    else:
        steps["two_hand_mult"] = 1.0

    # Strength-above-minimum bonus (OT: capped at STR 14, then halved)
    if _is_ot:
        _eff_str_ot   = _ot_eff_str(attacker)
        str_dmg_bonus = _str_damage_bonus(weapon, attacker, two_handed,
                                          eff_str_override=_eff_str_ot) * 0.5
        str_pen       = strength_penalty(weapon.weight, _eff_str_ot, two_handed) * 0.5
        steps["ot_eff_str_capped"] = _eff_str_ot
    else:
        effective_str = get_effective_strength_for_weapons(attacker)
        str_dmg_bonus = _str_damage_bonus(weapon, attacker, two_handed)
        str_pen       = strength_penalty(weapon.weight, effective_str, two_handed or two_hand_class(weapon) is not None)

    if str_dmg_bonus > 0.0:
        raw = int(raw * (1.0 + str_dmg_bonus))
        steps["str_above_req_bonus"] = round(str_dmg_bonus, 3)
    if str_pen > 0:
        raw = int(raw * (1.0 - str_pen))
        steps["str_penalty_factor"] = round(str_pen, 3)
    if not _is_ot:
        _misuse_mult = _offhand_misuse(attacker, weapon_name)[0]
        if _misuse_mult < 1.0:
            raw = max(1, int(raw * _misuse_mult))
            steps["two_hander_offhand_mult"] = round(_misuse_mult, 3)

    # Finesse weapon precision bonus
    prec_b = 0
    if is_small and margin >= 10:
        raw += wpn_skill
        prec_b = wpn_skill
    steps["prec_bonus"] = prec_b

    # Favorite weapon damage bonus
    fav_b = 0
    if attacker.favorite_weapon and weapon_name == attacker.favorite_weapon:
        raw += 1
        fav_b = 1
    steps["fav_bonus"] = fav_b

    # Lizardfolk natural weapon bonus: +2 to +5 for Open Hand style
    nat_b = 0
    if attacker.race.modifiers.natural_weapon_bonus:
        nat_b = _get_lizardfolk_natural_weapon_bonus(attacker)
        raw += nat_b
    steps["natural_weapon_bonus"] = nat_b

    # Racial damage flat bonus/penalty (e.g. Half-Orc +8, Halfling -6)
    race_dmg_net = attacker.race.modifiers.damage_bonus - attacker.race.modifiers.damage_penalty
    if race_dmg_net != 0:
        raw += race_dmg_net
    steps["race_damage"] = race_dmg_net

    # Elf dual-wield finesse damage bonus (+3 at off-hand skill 0 .. +7 at skill 9)
    elf_dual_dmg = _get_elf_dual_wield_damage_bonus(attacker)
    raw += elf_dual_dmg
    steps["elf_dual_wield_damage"] = elf_dual_dmg

    # Halfling weapon-weight-based damage modifier
    halfling_dmg_mod = 0
    if attacker.race.name == "Halfling":
        halfling_dmg_mod = _get_halfling_weapon_weight_damage_modifier(weapon.weight)
        if halfling_dmg_mod != 0:
            raw += halfling_dmg_mod
    steps["halfling_weight_damage"] = halfling_dmg_mod

    steps["raw"] = raw - fav_b - prec_b - nat_b - race_dmg_net - halfling_dmg_mod
    steps["raw_with_fav"] = raw

    # Armor calculation (percentage-based, mirroring _calc_damage_hybrid)
    armor_nm  = defender.armor or "None"
    helm_nm   = defender.helm  or "None"
    defense   = get_effective_defense_for_race(armor_nm, helm_nm, defender.race.name)
    armor_def = defense

    ap = False
    if weapon.armor_piercing and is_ap_vulnerable(armor_nm):
        defense = max(0, defense // 2)
        ap = True

    armor_after_ap = defense

    finesse_bypass = 0.0
    try:
        if is_small:
            finesse_bypass = min(FINESSE_BYPASS_CAP, max(0.0,
                (attacker.dexterity - 12) * FINESSE_DEX_MULT +
                max(0, attacker.intelligence - 10) * FINESSE_INT_MULT +
                (wpn_skill * FINESSE_SKILL_MULT)
            ))
    except Exception:
        finesse_bypass = 0.0

    strike_bypass = _strike_armor_bypass(attacker, wpn_key)
    if strike_bypass > 0.0:
        steps["strike_bonus"] = round(strike_bypass, 3)
    total_bypass = min(1.0, precision_bypass + finesse_bypass + strike_bypass)
    if total_bypass > 0.0:
        steps["finesse_precision_bypass"] = round(finesse_bypass, 3)
        steps["total_precision_bypass"] = round(total_bypass, 3)
        defense = max(0, int(defense * (1.0 - total_bypass)))

    armor_reduction = min(0.76, defense * 0.04)
    final_damage = max(1, int(raw * (1.0 - armor_reduction)))

    # Half-Orc Armor Penetration: 15% of raw damage bypasses armor
    half_orc_penetration = 0
    if attacker.race.name == "Half-Orc":
        half_orc_penetration = int(raw * 0.15)
        final_damage += half_orc_penetration

    # Slash style damage bonus: +8 damage when using Slash style
    slash_style_bonus = 0
    if atk_strategy.style == "Slash":
        slash_style_bonus = SLASH_STYLE_DAMAGE_BONUS
        final_damage += slash_style_bonus

    steps.update({
        "armor_name": armor_nm,
        "armor_def": armor_def,
        "armor_piercing": ap,
        "armor_after_ap": armor_after_ap,
        "precision_bypass": precision_bypass,
        "final_armor": defense,
        "armor_reduction": round(armor_reduction, 3),
        "net_pre_mods": final_damage,
        "half_orc_penetration": half_orc_penetration,
        "slash_style_bonus": slash_style_bonus,
    })
    return final_damage, weapon.category, steps


def _concede_check_verbose(warrior: "Warrior", state: "_CState", is_monster_fight: bool = False,
                            underdog_bonus: int = 0, death_saves_survived: int = 0):
    if is_monster_fight:
        return False, {"monster_fight": True, "d100": 0, "PRE_bonus": 0, "popularity_bonus": 0, "luck_half": 0, "desperation_bonus": 0, "death_save_bonus": 0, "underdog_bonus": 0, "total": 0, "threshold": 0}
    roll      = _d100()
    presence  = warrior.presence
    pre_b     = max(-6, min(10, presence - 10))

    # Popularity bonus to concede odds (fans cheer for their favorites, capped at +15)
    pop_bonus = 0
    if warrior.popularity >= 91:
        pop_bonus = 15
    elif warrior.popularity >= 81:
        pop_bonus = 10
    elif warrior.popularity >= 71:
        pop_bonus = 6

    # Desperation bonus: each prior failed appeal this fight makes the crowd/Pitmaster
    # more inclined to call it, capped at +15 (concede_attempts is 1-indexed at call time).
    desperation_bonus = min(15, max(0, (state.concede_attempts - 1) * 5))

    # Death save bonus: Warriors who survive death checks accumulate trauma and
    # become progressively more likely to give up.
    death_save_bonus = 0
    if death_saves_survived == 1:
        death_save_bonus = 25
    elif death_saves_survived == 2:
        death_save_bonus = 50
    elif death_saves_survived >= 3:
        death_save_bonus = 75

    # Probabilistic luck: 25% chance to apply luck//2 bonus to this concede roll
    luck_contribution = _apply_conditional_luck(0, warrior, threshold=25)
    luck_half = luck_contribution // 2
    total     = roll + pre_b + pop_bonus + luck_half + desperation_bonus + death_save_bonus + underdog_bonus
    threshold = max(30, 58 - (presence // 3))
    granted   = total >= threshold
    return granted, {
        "d100": roll, "PRE_bonus": pre_b, "popularity_bonus": pop_bonus, "luck_half": luck_half,
        "desperation_bonus": desperation_bonus, "death_save_bonus": death_save_bonus, "underdog_bonus": underdog_bonus, "total": total, "threshold": threshold,
    }


def _death_check_verbose(prev_hp: int, damage: int, max_hp: int = None, arena: str = None):
    new_hp    = prev_hp - damage
    if new_hp > 0:
        return False, {"new_hp": new_hp, "overshoot": 0, "death_chance": 0.0}
    overshoot    = abs(min(new_hp, 0))

    if max_hp and overshoot >= max_hp:
        return True, {"new_hp": new_hp, "overshoot": overshoot, "death_chance": 100.0, "catastrophic": True}

    death_chance = _overshoot_death_chance(overshoot, arena)
    died = random.random() * 100 < death_chance
    return died, {"new_hp": new_hp, "overshoot": overshoot, "death_chance": death_chance}


def _check_knockdown_verbose(warrior: "Warrior", state: "_CState", damage: int, cat: str):
    if state.is_on_ground:
        return False, 0, 0
    chance = int((damage / max(1, warrior.max_hp)) * 12)
    if cat in ("Hammer/Mace", "Flail"):
        chance += 5
    if cat == "Polearm/Spear":
        chance += 3
    chance -= max(0, (warrior.size - 12)) * 2
    if warrior.race.modifiers.acrobatic_advantage:
        chance = chance // 2  # 50% knockdown resistance for Tabaxi
    final  = max(1, chance)
    roll   = random.randint(1, 100)
    # Probabilistic luck: 25% chance to apply luck subtraction (lower roll = better for knockdown resistance)
    luck_reduction = _apply_conditional_luck(0, warrior, threshold=25)
    adjusted_roll = max(1, roll - luck_reduction)
    return adjusted_roll <= final, final, roll


def _check_perm_injury_verbose(warrior: "Warrior", damage: int, aim_point: str):
    threshold = int(warrior.max_hp * 0.30)
    if damage < warrior.max_hp * 0.30:
        return None, threshold, 0, 0
    chance = max(5, min(80, int((damage / warrior.max_hp) * 100) - 20))
    if warrior.race.modifiers.fewer_perms:
        chance = int(chance * 0.80)
    roll = random.randint(1, 100)
    # Probabilistic luck: 25% chance to apply luck subtraction (lower roll = better for injury resistance)
    luck_reduction = _apply_conditional_luck(0, warrior, threshold=25)
    adjusted_roll = max(1, roll - luck_reduction)
    if adjusted_roll > chance:
        return None, threshold, chance, roll
    if aim_point and aim_point != "None":
        loc_map = {
            "Head": "head", "Chest": "chest", "Abdomen": "abdomen",
            "Primary Arm": "primary_arm", "Secondary Arm": "secondary_arm",
            "Primary Leg": "primary_leg", "Secondary Leg": "secondary_leg",
        }
        location = loc_map.get(aim_point, random.choice(_BODY_LOCATION_POOL))
    else:
        location = random.choice(_BODY_LOCATION_POOL)
    pct    = damage / warrior.max_hp
    levels = 3 if pct > 0.65 else (2 if pct > 0.45 else 1)
    return (location, levels), threshold, chance, roll


# ---------------------------------------------------------------------------
# PERM INJURY
# ---------------------------------------------------------------------------

# Used when no aim point is set (generic "body" strike) - head and legs excluded
# since the narrative already describes the hit as targeting the torso/midsection.
_BODY_LOCATION_POOL = [
    "chest", "chest", "chest", "abdomen", "abdomen",
    "primary_arm", "secondary_arm",
]


def _check_perm_injury(
    warrior   : Warrior,
    damage    : int,
    aim_point : str,
) -> Optional[Tuple[str, int]]:
    # NOTE (documented behaviour): a permanent injury that is added DURING a fight
    # is NOT put into state.triggered_injuries, so it does not penalise any roll in
    # that same fight (only a fatal level-9 injury has an immediate effect). Injuries
    # only affect rolls when an EXISTING injury flares up (_check_injury_flare_up).
    if damage < warrior.max_hp * 0.30:
        return None
    chance = max(5, min(80, int((damage / warrior.max_hp) * 100) - 20))
    if warrior.race.modifiers.fewer_perms:
        chance = int(chance * 0.80)
    roll = random.randint(1, 100)
    # Probabilistic luck: 25% chance to apply luck subtraction (lower roll = better for injury resistance)
    luck_reduction = _apply_conditional_luck(0, warrior, threshold=25)
    adjusted_roll = max(1, roll - luck_reduction)
    if adjusted_roll > chance:
        return None
    if aim_point and aim_point != "None":
        # Map targeting to actual injury locations
        loc_map = {
            "Head":"head","Chest":"chest","Abdomen":"abdomen",
            "Primary Arm":"primary_arm","Secondary Arm":"secondary_arm",
            "Primary Leg":"primary_leg","Secondary Leg":"secondary_leg",
        }
        location = loc_map.get(aim_point, random.choice(_BODY_LOCATION_POOL))
    else:
        # No aim point - generic body strike, restrict to torso/arm locations
        location = random.choice(_BODY_LOCATION_POOL)
    pct    = damage / warrior.max_hp
    levels = 3 if pct > 0.65 else (2 if pct > 0.45 else 1)
    return location, levels


def _check_injury_flare_up(warrior: Warrior, state: _CState, damage: int, aim_point: str) -> Optional[str]:
    """Check if taking damage to an existing injury causes it to flare up."""
    if damage < warrior.max_hp * 0.10: # Must be a decent blow
        return None
        
    loc_map = {
            "Head":"head","Chest":"chest","Abdomen":"abdomen",
            "Primary Arm":"primary_arm","Secondary Arm":"secondary_arm",
            "Primary Leg":"primary_leg","Secondary Leg":"secondary_leg",
        }
    
    target_loc = loc_map.get(aim_point, "none")
    if target_loc == "none": return None
    
    lvl = warrior.injuries.get(target_loc)
    if lvl <= 0: return None
    
    # Chance to flare up: 15% per level of injury
    chance = lvl * 15
    if random.randint(1, 100) <= chance:
        state.triggered_injuries[target_loc] = lvl
        return target_loc
    return None


# ---------------------------------------------------------------------------
# FAVORITE WEAPON FLAVOR
# ---------------------------------------------------------------------------

def _get_favorite_weapon_flavor(warrior: Warrior, weapon_name: str, state: _CState,
                                recent_text: str = None) -> Optional[str]:
    """
    Generate a narrative line for using a favorite weapon.
    Returns None if weapon is not favorite, already used this fight, no flavor line exists,
    or if the SHOW_FAVORITE_WEAPON feature flag is disabled.
    Modifies state to mark that favorite was used.
    """
    if not warrior.favorite_weapon or weapon_name != warrior.favorite_weapon:
        return None
    if state.used_favorite_weapon_this_fight:
        return None
    
    # Mark that we've already used the favorite weapon flavor this fight
    state.used_favorite_weapon_this_fight = True
    
    # Import here to avoid circular imports
    from weapons import FAVORITE_WEAPON_LINES
    
    # Get the flavor lines for this weapon
    lines = FAVORITE_WEAPON_LINES.get(weapon_name)
    if not lines:
        return None
    
    # Many favorite lines reuse phrasing from the weapon's attack lines, so skip any
    # that repeat 4+ words of the attack line just shown (fall back if all do).
    if recent_text:
        import re
        # Leave the warrior's and weapon's names out, so "NAME's ball and chain"
        # alone doesn't count as a repeat
        _nm = warrior.name.upper()
        _wn = [weapon_name.lower(), weapon_name.lower().replace("&", "and")]
        def _words(s):
            s = s.replace(_nm, " ").lower()
            for n in _wn:
                s = s.replace(n, " ")
            return re.findall(r"[a-z']+", s)
        _recent = _words(recent_text)
        _seen = {" ".join(_recent[i:i + 4]) for i in range(len(_recent) - 3)}
        def _repeats(tmpl):
            w = _words(tmpl.format(name=_nm))
            return any(" ".join(w[i:i + 4]) in _seen for i in range(len(w) - 3))
        lines = [l for l in lines if not _repeats(l)] or lines

    # Select a random flavor line and format with warrior name
    line = random.choice(lines)
    return line.format(name=warrior.name.upper())


# ---------------------------------------------------------------------------
# KNOCKDOWN
# ---------------------------------------------------------------------------

HEAVY_WHIP_ENTANGLE_BASE      = 30   # % chance on a landed hit with no Heavy Whip skill
HEAVY_WHIP_ENTANGLE_PER_LEVEL = 4    # added per skill level (50% at level 5, 66% at level 9)
NET_ENTANGLE_BASE      = 5    # % chance on a landed hit with no Net skill
NET_ENTANGLE_PER_LEVEL = 2    # added per Net skill level (23% at level 9)


def _check_entangle(warrior: Warrior, state: _CState, weapon: Weapon, was_thrown: bool,
                    attacker: Optional[Warrior] = None) -> Tuple[bool, Optional[str]]:
    """
    Check if a bola, heavy whip or net entangles the opponent's legs, causing them to trip.
    Returns (entangled, narrative_line).
    """
    if state.is_on_ground:
        return False, None
    
    if weapon.skill_key == "bola":
        if was_thrown:
            # Bola thrown: 70% chance to entangle and trip
            if random.randint(1, 100) <= 70:
                msg = f"The bola wraps around {warrior.name.upper()}'s legs and trips them to the ground!"
                return True, msg
        else:
            # Bola swung in melee: 35% chance to entangle
            if random.randint(1, 100) <= 35:
                msg = f"The swinging bola tangles {warrior.name.upper()}'s legs!"
                return True, msg
    
    elif weapon.skill_key == "heavy_whip":
        # Heavy whip: chance to entangle on a landed hit, scaling with whip skill
        # (50% at level 5, as the old flat rate). It's never thrown.
        whip_lvl = attacker.skills.get("heavy_whip", 0) if attacker else 0
        if random.randint(1, 100) <= HEAVY_WHIP_ENTANGLE_BASE + HEAVY_WHIP_ENTANGLE_PER_LEVEL * whip_lvl:
            msg = f"The barbed whip wraps around {warrior.name.upper()}'s legs, dragging them to the ground!"
            return True, msg

    elif weapon.skill_key == "net":
        # Net: a landed hit snares the legs. Skill makes the cast cleaner.
        net_lvl = attacker.skills.get("net", 0) if attacker else 0
        if random.randint(1, 100) <= NET_ENTANGLE_BASE + NET_ENTANGLE_PER_LEVEL * net_lvl:
            msg = random.choice([
                f"The net settles over {warrior.name.upper()}'s legs and pulls them off their feet!",
                f"{warrior.name.upper()} tangles in the net and crashes to the ground!",
                f"The weighted net wraps {warrior.name.upper()}'s legs, dragging them down!",
            ])
            return True, msg

    return False, None


def _check_knockdown(warrior: Warrior, state: _CState, damage: int, cat: str) -> bool:
    if state.is_on_ground:
        return False
    chance  = int((damage / max(1, warrior.max_hp)) * 30)
    if cat in ("Hammer/Mace","Flail"):  chance += 5
    if cat == "Polearm/Spear":          chance += 3
    chance -= max(0, (warrior.size - 12)) * 2
    if warrior.race.modifiers.acrobatic_advantage:
        chance = chance // 2  # 50% knockdown resistance for Tabaxi
    roll = random.randint(1, 100)
    # Probabilistic luck: 25% chance to apply luck subtraction (lower roll = better for knockdown resistance)
    luck_reduction = _apply_conditional_luck(0, warrior, threshold=25)
    adjusted_roll = max(1, roll - luck_reduction)
    return adjusted_roll <= max(1, chance)


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# DEATH CHECK
# ---------------------------------------------------------------------------

# Spire death-chance multipliers, keyed by arena ("elite" = Elite Spire,
# "veteran" = Soul Spire). Applied to the overshoot-based chance only; a
# catastrophic blow (overshoot >= max HP) is still an automatic death.
# league_server overwrites the live values each turn from
# saves/<arena>/config.json -> arena_rules.death_chance_multiplier;
# the defaults are used when that key is missing or invalid.
SPIRE_DEATH_CHANCE_MULT_DEFAULTS = {"elite": 0.5, "veteran": 0.5}
SPIRE_DEATH_CHANCE_MULT = dict(SPIRE_DEATH_CHANCE_MULT_DEFAULTS)


def _overshoot_death_chance(overshoot: int, arena: str = None) -> float:
    """Base death chance for a given overshoot, scaled for the Spires."""
    if overshoot <= 10:
        death_chance = 10.0
    elif overshoot <= 25:
        death_chance = 20.0
    elif overshoot <= 40:
        death_chance = 30.0
    else:
        death_chance = 40.0
    return death_chance * SPIRE_DEATH_CHANCE_MULT.get(arena, 1.0)


def _death_check(prev_hp: int, damage: int, max_hp: int = None, arena: str = None) -> bool:
    """
    Death probability on reaching 0 HP with damage-scaled chance.
    If damage overshoot >= max_hp (catastrophic damage), automatic death.
    Otherwise, death chance scales with overshoot severity:
      0 to -10 HP: 10%
      -11 to -25 HP: 20%
      -26 to -40 HP: 30%
      -41+ HP: 40%
    Halved in the Elite Spire and Soul Spire (see SPIRE_DEATH_CHANCE_MULT).
    """
    new_hp    = prev_hp - damage
    if new_hp > 0:
        return False
    overshoot = abs(min(new_hp, 0))

    if max_hp and overshoot >= max_hp:
        return True

    return random.random() * 100 < _overshoot_death_chance(overshoot, arena)


# ---------------------------------------------------------------------------
# CONCEDE CHECK
# ---------------------------------------------------------------------------

def _concede_check(warrior: Warrior, state: _CState, is_monster_fight: bool = False,
                    underdog_bonus: int = 0, death_saves_survived: int = 0) -> bool:
    """
    d100 + PRE_bonus + popularity_bonus + luck//2 + desperation_bonus + death_save_bonus + underdog_bonus
    vs threshold (max(30, 58 - PRE//3)).
    High Presence = lower threshold = easier to get mercy.
    High Popularity = further bonus to roll (star athletes get mercy, capped at +15).
    Popular warriors (71-80): +6 to roll
    Very popular (81-90): +10 to roll
    Legendary (91-100): +15 to roll (capped - death remains possible)
    Desperation bonus: +5 per prior failed appeal this fight, capped at +15.
    Death save bonus: Warriors who survive death checks get progressively more desperate:
      1 death save survived: ~40% concede chance (+25 bonus)
      2 death saves survived: ~60% concede chance (+50 bonus)
      3+ death saves survived: ~80% concede chance (+75 bonus)
    Underdog bonus: +20 flat when this warrior is the outmatched challenger in
    a bullying blood challenge - the crowd is behind them.
    Luck is probabilistic: 25% chance to apply luck//2 bonus to concede roll.
    """
    if is_monster_fight:
        return False
    roll      = _d100()
    presence  = warrior.presence
    pre_b     = max(-6, min(10, presence - 10))

    # Popularity bonus to concede odds (fans cheer for their favorites, capped at +15)
    pop_bonus = 0
    if warrior.popularity >= 91:
        pop_bonus = 15
    elif warrior.popularity >= 81:
        pop_bonus = 10
    elif warrior.popularity >= 71:
        pop_bonus = 6

    # Desperation bonus: each prior failed appeal this fight makes the crowd/Pitmaster
    # more inclined to call it, capped at +15 (concede_attempts is 1-indexed at call time).
    desperation_bonus = min(15, max(0, (state.concede_attempts - 1) * 5))

    # Death save bonus: Warriors who survive death checks accumulate trauma and
    # become progressively more likely to give up.
    death_save_bonus = 0
    if death_saves_survived == 1:
        death_save_bonus = 25
    elif death_saves_survived == 2:
        death_save_bonus = 50
    elif death_saves_survived >= 3:
        death_save_bonus = 75

    # Probabilistic luck: 25% chance to apply luck//2 bonus to this concede roll
    luck_contribution = _apply_conditional_luck(0, warrior, threshold=25) // 2
    total     = roll + pre_b + pop_bonus + luck_contribution + desperation_bonus + death_save_bonus + underdog_bonus
    threshold = max(30, 58 - (presence // 3))
    return total >= threshold


# ---------------------------------------------------------------------------
# ENDURANCE
# ---------------------------------------------------------------------------

def _update_endurance(
    state: _CState, strategy: Strategy, foe: _CState, apm: int = 5, minute: int = 1
) -> Tuple[List[str], float]:
    lines   = []
    warrior = state.warrior
    props   = get_style_props(strategy.style)

    # Weapon weight (game scale 0–7.5)
    try:
        wpn_wt = get_weapon(warrior.primary_weapon).weight
    except Exception:
        wpn_wt = 0.0

    # Armor and helm contribution via defense value (0–10 / 0–5)
    armor_def = ARMOR_PIECES.get(warrior.armor or "None", ARMOR_PIECES["None"]).defense_value
    helm_def  = ARMOR_PIECES.get(warrior.helm  or "None", ARMOR_PIECES["None"]).defense_value

    # Mitigators: DEX −1% per 2 pts over 10; INT −1.5% per 2 pts over 10
    dex_mit = max(0, (warrior.dexterity    - 10) // 2) * 0.01
    int_mit = max(0, (warrior.intelligence - 10) // 2) * 0.015
    mit     = min(0.50, dex_mit + int_mit)

    # Action-centric burn logic:
    # Use the base endurance_burn defined in strategy.py (e.g. 1.0 for Parry, 10.0 for Total Kill)
    base_burn = props.endurance_burn
    
    # Activity multiplier: act 1 = 60%, act 5 = 100%, act 9 = 140% of base burn
    act_mult = 0.5 + (strategy.activity * 0.1)
    
    # Gear weight tax: added per action. Reduced slightly to prevent gear from 
    # completely drowning out style-based costs.
    gear_tax = (wpn_wt * 0.12) + ((armor_def + helm_def) * 0.08)
    
    # Mastery bonus: weapon mastery reduces friction
    wpn_key        = _weapon_skill_key(warrior.primary_weapon)
    wpn_skill_lv   = warrior.skills.get(wpn_key, 0)
    mastery_reduction = wpn_skill_lv * 0.05 # up to 45% reduction of gear tax

    burn = (base_burn * act_mult) + (gear_tax * (1.0 - mastery_reduction))
    burn *= (1.0 - mit)
    if warrior.race.modifiers.relentless:
        burn *= (1.0 - LIZ_RELENTLESS_BURN)

    # Overencumbrance burn penalty
    if state.armor_penalty > 0:
        burn *= (1.0 + state.armor_penalty)

    # Heavy armor endurance burn penalty (Chain and heavier)
    heavy_armor_burn_multipliers = {
        "Chain": 1.12,
        "Half-Plate": 1.18,
        "Full Plate": 1.25,
    }
    if warrior.armor in heavy_armor_burn_multipliers:
        burn *= heavy_armor_burn_multipliers[warrior.armor]

    # Phase II feedback spiral: already exhausted → reserves drain 25% faster
    phase2 = warrior.max_endurance * 0.25
    if state.endurance < phase2:
        burn *= 1.25

    # Acrobatics efficiency for Lunge / Engage & Withdraw.
    # Without acrobatics training these mobile styles cost an extra 10% per action;
    # each acrobatics level shaves 1% off that penalty (Level 9 → only 1% extra).
    if strategy.style in ("Engage & Withdraw", "Lunge"):
        acro_lv = warrior.skills.get("acrobatics", 0)
        burn += max(1, 10 - acro_lv) * 0.01

    # Per-minute passive drain: cumulative fatigue past minute 5
    # +0.5 per minute over 5, spread across actions (÷ apm)
    if minute > 5:
        passive_pm = (minute - 5) * 0.5
        burn += passive_pm / max(1, apm)

    old_endurance   = state.endurance
    state.endurance = max(0.0, state.endurance - burn)

    # Phase II transition narrative - fires exactly once per fight per warrior.
    if not state.phase2_entered and old_endurance > phase2 >= state.endurance:
        state.phase2_entered = True
        w = warrior
        if strategy.style in _AGGRESSIVE_STYLES:
            lines.append(
                f"{w.name.upper()} is EXHAUSTED! Pushing on sheer aggression, "
                f"{w.gender_possessive} attack form is starting to crumble!"
            )
        else:
            lines.append(
                f"{w.name.upper()} finds a SECOND WIND! Fatigue narrows "
                f"{w.gender_possessive} focus into cold, efficient precision!"
            )

    # Anxiously-awaits drain on foe
    if props.anxiously_awaits and strategy.activity < 6:
        foe.endurance = max(0.0, foe.endurance - (6 - strategy.activity) * 0.5)
        if random.random() < 0.20:
            ln = N.anxious_line(warrior.name, warrior.gender, foe.warrior.name)
            if ln and random.random() < 0.5:
                ln = N.endurance_drain_line(warrior.name, warrior.gender, foe.warrior.name, foe.warrior.gender)
            if ln:
                lines.append(ln)

    # Intimidation drain on foe
    if props.intimidate and strategy.activity >= 5:
        drain = (strategy.activity - 4) * 1.0
        foe.endurance = max(0.0, foe.endurance - drain)
        ln = N.intimidate_line(warrior.name, foe.warrior.name)
        if ln and random.random() < 0.4:
            ln = N.endurance_drain_line(warrior.name, warrior.gender, foe.warrior.name, foe.warrior.gender,
                                        aggressive=True)
        if ln:
            lines.append(ln)

    # Fatigue narrative (proportional thresholds)
    phase2 = warrior.max_endurance * 0.25
    _is_aggressive = strategy.style in _AGGRESSIVE_STYLES
    if state.endurance < phase2 and random.random() < 0.40:
        lines.append(N.fatigue_line(warrior.name, warrior.gender, True, _is_aggressive))
    elif state.endurance < warrior.max_endurance * 0.50 and random.random() < 0.20:
        lines.append(N.fatigue_line(warrior.name, warrior.gender, False))

    return lines, burn


# ---------------------------------------------------------------------------
# APM
# ---------------------------------------------------------------------------

def _calc_apm_with_fraction(warrior: Warrior, strategy: Strategy, state: _CState) -> tuple:
    """
    Calculate APM for a warrior with fractional component.
    Returns: (base_apm, fraction) where fraction is 0.0-0.99

    All warriors have fixed 10 actions per minute.
    Speed differences are handled entirely through initiative_bonus on d100 rolls.
    """
    return (10, 0.0)


def _resolve_fractional_apm(base_apm: int, fraction: float) -> int:
    """
    Given a base APM and a fraction (0.0-0.99), roll to determine if the
    warrior gets a bonus action that minute.

    fraction is converted to a percentage chance (0-99%).
    Returns the actual APM for this minute (either base_apm or base_apm + 1).
    """
    if fraction <= 0.0:
        return base_apm
    chance_pct = int(fraction * 100)
    if random.randint(1, 100) <= chance_pct:
        return base_apm + 1
    return base_apm


def _calc_apm(warrior: Warrior, strategy: Strategy, state: _CState) -> int:
    """
    Backward-compatible APM calculation. Calls _calc_apm_with_fraction
    and immediately rolls for the bonus, returning final APM for this minute.
    This is used for old code that expects a simple integer return.
    """
    base_apm, fraction = _calc_apm_with_fraction(warrior, strategy, state)
    return _resolve_fractional_apm(base_apm, fraction)


# ---------------------------------------------------------------------------
# REFEREE INTERVENTION NARRATIVE POOLS
# ---------------------------------------------------------------------------

_REF_STONE_EVENTS = [
    ("The Ref hurls a large rock at {n}",
     "The rock connects with {n}'s temple, {n} staggers, eyes glazed."),
    ("The Ref scoops up a fist-sized stone and flings it at {n}",
     "It cracks hard against {n}'s ribs. {n} doubles over with a grunt."),
    ("The Ref hurls a jagged chunk of stone at {n}",
     "It opens a gash above {n}'s eye, {n} blinks through the blood, vision blurring."),
    ("The Ref seizes a heavy stone and hurls it at {n}",
     "The stone thuds into {n}'s chest. {n} gasps, the air driven from their lungs."),
    ("The Ref flings a sharp-edged rock at {n}",
     "It catches {n} across the shoulder, {n} winces and nearly drops their guard."),
    ("The Ref grabs a handful of gravel and hurls it straight at {n}'s face",
     "{n} recoils, blinded for a moment, eyes streaming."),
    ("The Ref hurls a stone at the back of {n}'s head",
     "{n} lurches forward, stumbling to keep their footing."),
    ("The Ref snatches up a loose cobble and sends it spinning at {n}",
     "It clips {n} across the jaw. {n} spits blood and shakes their head."),
]

_REF_WEAPON_EVENTS = [
    ("The Ref snatches up a length of chain and lashes it hard across {n}'s back",
     "{n} arches in agony, a ragged cry escaping them."),
    ("The Ref grabs a discarded wooden staff and drives it into {n}'s ribs",
     "The crack of wood on bone rings out, {n} bends double, wheezing."),
    ("The Ref seizes a blunted club and crashes it across {n}'s shoulders",
     "{n} staggers forward, knees buckling under the blow."),
    ("The Ref picks up a short iron rod and swings it hard into {n}'s thigh",
     "{n} stumbles badly, leg trembling, nearly losing their footing."),
    ("The Ref grabs a training sword and slaps the flat of it hard across {n}'s back",
     "The smack echoes across the pit, {n} flinches and lurches forward."),
]

_REF_FOLLOWUP_EVENTS = [
    ("Still unsatisfied, the Ref hurls another stone at {n}",
     "It clips {n} across the ear. {n} is visibly shaken."),
    ("The Ref shouts at {n} to fight, then flings a second stone",
     "The stone drives into {n}'s ribs. The crowd jeers."),
    ("The Ref storms forward and drives the butt of a spear into {n}'s back",
     "{n} pitches forward with a cry, barely keeping their feet."),
    ("Furious with {n}'s passivity, the Ref heaves another stone",
     "It strikes {n} hard in the kidney. {n} nearly goes down."),
    ("The crowd howls as the Ref hurls a second stone at {n}",
     "It catches {n} glancing across the jaw. {n} spits blood and staggers."),
]


# ---------------------------------------------------------------------------
# COMBAT ENGINE
# ---------------------------------------------------------------------------

# Soul Spire death limit; league_server overwrites this from the arena config each turn.
SOUL_SPIRE_MAX_DEATHS = 2


class CombatEngine:

    def __init__(
        self,
        warrior_a       : Warrior,
        warrior_b       : Warrior,
        team_a_name     : str  = "Team A",
        team_b_name     : str  = "Team B",
        manager_a_name  : str  = "Manager A",
        manager_b_name  : str  = "Manager B",
        pos_a           : int  = 1,
        pos_b           : int  = 1,
        is_monster_fight: bool = False,
        challenger_name : str  = None,
        fight_type      : str  = "standard",
        debug_logger    : Optional[CombatDebugLogger] = None,
        bully_info      : Optional[dict] = None,
        scouting_info   : Optional[dict] = None,
        arena           : str  = "normal",
    ):
        self.warrior_a        = warrior_a
        self.warrior_b        = warrior_b
        self.team_a_name      = team_a_name
        self.team_b_name      = team_b_name
        self.manager_a_name   = manager_a_name
        self.manager_b_name   = manager_b_name
        self.pos_a            = pos_a
        self.pos_b            = pos_b
        self.is_monster_fight = is_monster_fight
        self.challenger_name  = challenger_name
        self.fight_type       = fight_type
        self.debug_logger     = debug_logger
        self.bully_info       = bully_info
        self.arena            = arena
        # Soul Spire combatants are the reanimated dead; drives corpse-themed
        # wound narration instead of the living-flesh/blood descriptions.
        self._undead          = (arena == "veteran")
        self.scouting_info    = scouting_info

        self.state_a = _CState(warrior=warrior_a, current_hp=warrior_a.max_hp, endurance=float(warrior_a.max_endurance))
        self.state_b = _CState(warrior=warrior_b, current_hp=warrior_b.max_hp, endurance=float(warrior_b.max_endurance))

        # Blood-challenge bullying/underdog crowd-interference setup. The
        # challenger is always warrior_a/state_a (see run_fight callers), so
        # the flagged side is determined purely by bully_info["zone"].
        self._crowd_zone       = None   # "bully" or "underdog", or None
        self._crowd_chance     = 0.0    # per-action trigger probability
        self._crowd_roll_delta = 0      # signed roll adjustment when triggered (+/-)
        self._crowd_procs_this_minute = 0
        if self.bully_info and not self.is_monster_fight:
            zone = self.bully_info.get("zone")
            point_gap = abs(self.bully_info.get("point_gap", 0))
            if zone in ("mismatch", "severe"):
                self._crowd_zone       = "bully"
                self._crowd_chance     = min(0.35, 0.08 + point_gap * 0.003)
                self._crowd_roll_delta = -min(18, 6 + point_gap * 0.12)
            elif zone == "underdog":
                self._crowd_zone       = "underdog"
                self._crowd_chance     = min(0.30, 0.08 + point_gap * 0.0025)
                self._crowd_roll_delta = min(14, 5 + point_gap * 0.08)

        # Calculate overencumbrance penalties
        for st in (self.state_a, self.state_b):
            # NOTE: the Dwarf armor exception is keyed on the race NAME; the armor_capacity_bonus flag is not read.
            is_dw = st.warrior.race.name == "Dwarf"
            # Body armor check
            p_body = armor_penalty_factor(get_armor(st.warrior.armor).weight, get_race_adjusted_strength(st.warrior), is_dw, False)
            # Helm check
            p_helm = armor_penalty_factor(get_armor(st.warrior.helm).weight, get_race_adjusted_strength(st.warrior), is_dw, True)
            # Take the worst penalty
            st.armor_penalty = max(p_body, p_helm)

        # Select strategy: use challenge_strategies if this is a challenge/blood_challenge fight
        # and the warrior has challenge_strategy_enabled set
        _is_challenge = fight_type in ('challenge', 'blood_challenge')
        def get_warrior_strategies(warrior):
            cse = getattr(warrior, 'challenge_strategy_enabled', False)
            cs  = getattr(warrior, 'challenge_strategies', [])
            if _is_challenge and cse and cs:
                return cs
            return warrior.strategies

        strats_a = get_warrior_strategies(warrior_a)
        strats_b = get_warrior_strategies(warrior_b)

        # Store chosen strategy lists for use throughout the fight so every
        # strategy re-evaluation uses the same set (challenge or regular).
        self._strats_a = strats_a
        self._strats_b = strats_b

        if strats_a:
            self.state_a.active_strategy  = strats_a[-1]
            self.state_a.active_strat_idx = len(strats_a)
        if strats_b:
            self.state_b.active_strategy  = strats_b[-1]
            self.state_b.active_strat_idx = len(strats_b)

        # Track which taunts have fired this fight (one per trigger per warrior)
        self._fired_taunts = {
            warrior_a.name: set(),
            warrior_b.name: set()
        }

        self._lines: List[str] = []
        self._prev_attacks_a: int = 0
        self._prev_attacks_b: int = 0
        # Damage received by each fighter during the previous minute. This drives
        # the "who's winning" momentum component: who actually hurt whom recently,
        # NOT who swung more often (a parry/counter build wins by acting less).
        self._prev_dmg_to_a: float = 0.0
        self._prev_dmg_to_b: float = 0.0
        self._used_adv_phrases: set = set()
        self._last_adv_tier: str = "even"
        self._last_adv_winner: str = ""
        self._debug_action_counter: int = 0

    # =========================================================================
    # TAUNT/JEER SYSTEM
    # =========================================================================

    def _fire_taunt_if_available(self, warrior: Warrior, trigger_key: str):
        """Check if warrior has a taunt for this trigger and fire it (once per fight)."""
        if not hasattr(warrior, 'taunts_jeers') or not warrior.taunts_jeers:
            return
        if trigger_key not in warrior.taunts_jeers:
            return
        if trigger_key in self._fired_taunts.get(warrior.name, set()):
            return  # Already fired this trigger this fight

        taunt_text = warrior.taunts_jeers[trigger_key]
        if taunt_text and taunt_text.strip():
            self._emit(f'{warrior.name.upper()} shouts: "{taunt_text.strip()}"')
            self._fired_taunts[warrior.name].add(trigger_key)

    def _fire_matching_taunts(self, warrior: Warrior, self_state: FighterState,
                              foe_state: FighterState, minute: int):
        """
        Fire every taunt whose trigger currently matches, once per fight.

        Taunts use the same trigger vocabulary as combat strategies, so the
        strategy evaluator is reused here rather than duplicating the
        conditions -- that is what keeps damage/fatigue/armor taunts working
        instead of only the minute-based ones.
        """
        taunts = getattr(warrior, "taunts_jeers", None)
        if not taunts:
            return
        already = self._fired_taunts.get(warrior.name, set())
        for trigger_key in list(taunts.keys()):
            if trigger_key in already:
                continue
            try:
                if _check_trigger(trigger_key, self_state, foe_state, minute):
                    self._fire_taunt_if_available(warrior, trigger_key)
            except Exception:
                continue   # a malformed trigger must never break the fight

    # =========================================================================
    # STRATEGY RE-EVALUATION (MID-MINUTE)
    # =========================================================================

    def _check_and_switch_strategies(self, as_: _CState, ds_: _CState, minute: int):
        # Check attacker's strategy
        fs_a = as_.to_fighter_state()
        fs_b = ds_.to_fighter_state() # Foe state for attacker
        _is_chal = self.fight_type in ('challenge', 'blood_challenge')
        strats_a = (getattr(as_.warrior, 'challenge_strategies', None) or as_.warrior.strategies) if (_is_chal and getattr(as_.warrior, 'challenge_strategy_enabled', False)) else as_.warrior.strategies
        new_strat_a, new_idx_a = evaluate_triggers(strats_a, fs_a, fs_b, minute)
        if new_idx_a != as_.active_strat_idx:
            self._emit(N.strategy_switch_line(as_.warrior.name, _strat_switch_label(strats_a, new_idx_a)))
            if self.debug_logger:
                self.debug_logger.log_strategy_switch(as_.warrior.name, as_.active_strat_idx, new_idx_a)
            as_.active_strategy = new_strat_a
            as_.active_strat_idx = new_idx_a

        # Check defender's strategy
        fs_b_for_def = ds_.to_fighter_state()
        fs_a_for_def = as_.to_fighter_state() # Foe state for defender
        strats_b = (getattr(ds_.warrior, 'challenge_strategies', None) or ds_.warrior.strategies) if (_is_chal and getattr(ds_.warrior, 'challenge_strategy_enabled', False)) else ds_.warrior.strategies
        new_strat_b, new_idx_b = evaluate_triggers(strats_b, fs_b_for_def, fs_a_for_def, minute)
        if new_idx_b != ds_.active_strat_idx:
            self._emit(N.strategy_switch_line(ds_.warrior.name, _strat_switch_label(strats_b, new_idx_b)))
            if self.debug_logger:
                self.debug_logger.log_strategy_switch(ds_.warrior.name, ds_.active_strat_idx, new_idx_b)
            ds_.active_strategy = new_strat_b
            ds_.active_strat_idx = new_idx_b

        # Emit any active battle cries (trigger on state transitions)
        cries_a, new_dmg_a = get_active_battle_cries(as_.warrior, fs_a, fs_b, minute, as_.triggered_battle_cries, as_.prev_damage_category)
        for msg, idx in cries_a:
            self._emit(f'{as_.warrior.name.upper()} Shouts "{msg}"')
            as_.triggered_battle_cries.add(idx)
        as_.prev_damage_category = new_dmg_a

        cries_b, new_dmg_b = get_active_battle_cries(ds_.warrior, fs_b_for_def, fs_a_for_def, minute, ds_.triggered_battle_cries, ds_.prev_damage_category)
        for msg, idx in cries_b:
            self._emit(f'{ds_.warrior.name.upper()} Shouts "{msg}"')
            ds_.triggered_battle_cries.add(idx)
        ds_.prev_damage_category = new_dmg_b

    def _check_defender_strategy_only(self, ds_: _CState, as_: _CState, minute: int):
        """
        Check only the defender's strategy after they take damage.
        The attacker's strategy should not be re-evaluated when they deal damage,
        only when they themselves take damage.
        """
        fs_defender = ds_.to_fighter_state()
        fs_attacker = as_.to_fighter_state()

        # Emit battle cries first (right after damage is taken)
        # Evaluate defender's cries about their own state
        cries, new_dmg = get_active_battle_cries(ds_.warrior, fs_defender, fs_attacker, minute, ds_.triggered_battle_cries, ds_.prev_damage_category)
        for msg, idx in cries:
            self._emit(f'{ds_.warrior.name.upper()} Shouts "{msg}"')
            ds_.triggered_battle_cries.add(idx)
        ds_.prev_damage_category = new_dmg

        # Evaluate attacker's cries about the defender's state
        cries_att, new_dmg_att = get_active_battle_cries(as_.warrior, fs_attacker, fs_defender, minute, as_.triggered_battle_cries, as_.prev_damage_category)
        for msg, idx in cries_att:
            self._emit(f'{as_.warrior.name.upper()} Shouts "{msg}"')
            as_.triggered_battle_cries.add(idx)
        as_.prev_damage_category = new_dmg_att

        # Check defender's strategy
        new_strat, new_idx = evaluate_triggers(self._get_strats(ds_), fs_defender, fs_attacker, minute)
        if new_idx != ds_.active_strat_idx:
            self._emit(N.strategy_switch_line(ds_.warrior.name, _strat_switch_label(self._get_strats(ds_), new_idx)))
            if self.debug_logger:
                self.debug_logger.log_strategy_switch(ds_.warrior.name, ds_.active_strat_idx, new_idx)
            ds_.active_strategy = new_strat
            ds_.active_strat_idx = new_idx

    def _get_strats(self, state: "_CState") -> list:
        """Return the stored strategy list for this fighter (challenge or regular)."""
        return self._strats_a if state is self.state_a else self._strats_b

    # =========================================================================
    # MAIN LOOP
    # =========================================================================

    def resolve_fight(self) -> FightResult:
        N.reset_narrative_history()   # fresh no-repeat memory for every fight
        # Soul Spire: pin each combatant's transcendence-baseline injuries before
        # any new damage lands this fight (captured once, on the first bout).
        if self.arena == "veteran":
            self._capture_soul_spire_baseline()
        # Elite Spire: injuries suffered in this bout last only for the bout.
        # Snapshot what each combatant walks in with, restore it afterwards.
        if self.arena == "elite":
            self._capture_elite_prefight_injuries()

        if self.debug_logger:
            self.debug_logger.log_header(
                self.warrior_a, self.warrior_b,
                self.team_a_name, self.team_b_name,
                self.manager_a_name, self.manager_b_name,
            )

        self._lines.append(N.build_fight_header(
            self.warrior_a, self.warrior_b,
            self.team_a_name, self.team_b_name,
            self.manager_a_name, self.manager_b_name,
            self.pos_a, self.pos_b,
            challenger_name=self.challenger_name,
            strats_a=self._strats_a,
        ))
        self._lines.append("")

        # Challenge flavor line - shown under the header but before action starts
        challenge_line = N.get_challenge_flavor_line(
            self.warrior_a.name, self.warrior_b.name,
            self.challenger_name, self.fight_type,
            bully_zone=(self.bully_info.get("zone") if self.bully_info else None)
        )
        if challenge_line:
            self._emit(challenge_line)
            self._emit("")

        # Scout attendance flavor line - who's watching this fight, if anyone
        scout_line = N.get_scout_flavor_line(
            self.scouting_info.get("scouts") if self.scouting_info else None
        )
        if scout_line:
            self._emit(scout_line)
            self._emit("")

        # Arena-specific flavor line for immortal arenas (Elite/Soul Spire)
        arena_line = N.get_arena_flavor_line(self.warrior_a.name, self.arena)
        if arena_line:
            self._emit(arena_line)
            self._emit("")

        minute = 0
        result = None
        # PRE hesitation check: high-presence warrior may drain 15 endurance from the opponent
        self._apply_presence_hesitation()
        while True:
            minute += 1
            # Referee intervention: occasional from minute 7 (not every minute).
            # Fires ~40% of the time so it's an event, not the fight's engine.
            if minute >= 7 and random.random() < 0.40:
                self._throw_stones(minute)
            result  = self._run_minute(minute)
            if result:
                break
            # 30-minute limit: judge awards decision, but NOT in monster fights,
            # which must always end in death (no time limit, no mercy).
            if minute >= 30 and not self.is_monster_fight:
                pct_a   = self.state_a.current_hp / max(1, self.warrior_a.max_hp)
                pct_b   = self.state_b.current_hp / max(1, self.warrior_b.max_hp)
                win_w   = self.warrior_a if pct_a >= pct_b else self.warrior_b
                los_w   = self.warrior_b if pct_a >= pct_b else self.warrior_a
                self._emit("")
                self._emit(f"The Blood Master calls time, {win_w.name.upper()} wins on judges' decision!")
                result = self._make_result(win_w, los_w, False, minute)
                break
            # Safety valve for monster fights: after 60 minutes the monster
            # finishes it, a player warrior cannot outlast a monster forever.
            if minute >= 60 and self.is_monster_fight:
                # Monster wins; player warrior dies from exhaustion
                dw = self.state_a.warrior  # player is always warrior_a
                kw = self.state_b.warrior
                dw.is_dead = True
                self._emit("")
                self._emit(f"{dw.name.upper()} collapses from sheer exhaustion, the monster is relentless!")
                self._emit(N.death_line(dw.name, dw.gender))
                self._emit_victory(kw.name, dw.name, blank_before=True)
                result = self._make_result(kw, dw, True, minute, exhaustion_end=True)
                break

        training = {}
        if self.arena != "veteran":
            self._emit("")   # blank line between fight outcome and training block

        # Peasants (and monsters) are arena NPCs, not persistent warriors: they never
        # die in the narrative, so no resurrection line is written for them.
        _loser_is_npc = (getattr(getattr(result.loser, "race", None), "name", None) in ("Peasant", "Monster")
                         or (result.loser is self.warrior_b and self.fight_type in ("peasant", "monster")))

        # Add Soul Spire resurrection line if warrior died (appears before training)
        # Skipped when this death reaches the limit: the server appends the final-death
        # line instead, so the reader never sees both "will return" and "never return".
        if self.arena == "veteran" and result.loser_died and not _loser_is_npc:
            _prior_deaths = int(getattr(result.loser, "soul_spire_deaths", 0) or 0)
            if _prior_deaths + 1 < SOUL_SPIRE_MAX_DEATHS:
                resurrection_line = N.soul_spire_resurrection_line(result.loser.name)
                self._emit(resurrection_line)

        # Soul Spire: one closing line to end the bout, then the one blank line before training
        if self.arena == "veteran":
            self._emit(N.soul_spire_closing())
            self._emit("")

        # Soul Spire: permanent injuries taken DURING the bout affect only that
        # bout. After every fight both combatants reset to the injuries they
        # carried when they transcended into the Spire (their baseline), so new
        # damage never accumulates across turns here. (Baseline captured at the
        # first Soul Spire fight in _run; see _restore_soul_spire_injuries.)
        if self.arena == "veteran":
            self._restore_soul_spire_injuries()

        # Elite Spire: the gods resurrect the fallen, and in-bout injuries are
        # reverted to whatever each combatant carried into the fight.
        if self.arena == "elite":
            if result.loser_died and not _loser_is_npc:
                self._emit(N.elite_spire_resurrection_line(result.loser.name))
                self._emit("")
            self._restore_elite_prefight_injuries()

        for w, opp, is_opp, pos_key in [
            (self.warrior_a, self.warrior_b, False, "warrior_a"),
            (self.warrior_b, self.warrior_a, True,  "warrior_b"),
        ]:
            # Dead warriors do not train, they're carried out on a shield.
            # NPC opponents (peasants, monsters) have no persistent stats and
            # never train - skip their line entirely.
            # Deliberately leave the key ABSENT (not set to []) so that
            # _make_mirror_narrative can distinguish "died, no line emitted"
            # from "alive but trained in nothing, 'nothing' line emitted".
            if result.loser_died and result.loser is w:
                continue
            if is_opp and self.fight_type in ("peasant", "monster"):
                continue
            if self.debug_logger:
                res, _detail = self._apply_training_verbose(w, opponent=opp)
                self.debug_logger.log_training(w.name, _detail)
            else:
                res = self._apply_training(w, opponent=opp)
            # Key by position ("warrior_a"/"warrior_b") to avoid collision when
            # both fighters share the same name.  Callers that need the training
            # list for warrior_a (always the player warrior) use "warrior_a".
            training[pos_key] = res
            self._emit(N.training_summary(w.name, res, is_opponent=is_opp))

        result.training_results = training
        result.narrative        = "\n".join(self._lines)

        if self.debug_logger and result.winner and result.loser:
            self.debug_logger.log_result(
                result.winner.name, result.loser.name,
                result.loser_died, result.minutes_elapsed,
                result.winner_hp_pct, result.loser_hp_pct,
            )
        return result

    # =========================================================================
    # SINGLE MINUTE
    # =========================================================================

    # =========================================================================
    # RESULT BUILDER
    # =========================================================================

    def _make_result(self, winner: Warrior, loser: Warrior,
                     loser_died: bool, minutes_elapsed: int,
                     exhaustion_end: bool = False) -> FightResult:
        """Build a FightResult populated with per-fighter combat metrics."""
        if winner is self.warrior_a:
            ws, ls = self.state_a, self.state_b
        else:
            ws, ls = self.state_b, self.state_a
        return FightResult(
            winner=winner,
            loser=loser,
            loser_died=loser_died,
            minutes_elapsed=minutes_elapsed,
            narrative="\n".join(self._lines),
            winner_hp_pct=max(0.0, ws.current_hp / max(1, winner.max_hp)),
            loser_hp_pct=max(0.0, ls.current_hp / max(1, loser.max_hp)),
            winner_knockdowns=ws.knockdowns_dealt,
            loser_knockdowns=ls.knockdowns_dealt,
            winner_near_kills=ws.near_kills_dealt,
            loser_near_kills=ls.near_kills_dealt,
            exhaustion_end=exhaustion_end,
            winner_end_pct=max(0.0, ws.endurance / max(1, winner.max_endurance)),
            loser_end_pct=max(0.0, ls.endurance / max(1, loser.max_endurance)),
        )

    # =========================================================================
    # MINUTE ADVANTAGE
    # =========================================================================

    _END_BRINK_THRESHOLD = 0.25   # fraction of max_endurance; below this = potential exhaustion brink

    def _calc_minute_advantage(self) -> tuple:
        """
        Returns (tier, winner_name, loser_name) describing the current fight state.

        tier is one of: "even", "slight", "clear", "dominating", "brink", "brink_exhaustion"
        winner_name / loser_name are empty strings when tier == "even".
        """
        hp_a = self.state_a.current_hp
        hp_b = self.state_b.current_hp
        end_a = self.state_a.endurance
        end_b = self.state_b.endurance

        total_hp = max(1, hp_a + hp_b)
        hp_ratio = hp_a / total_hp   # 0–1; > 0.5 means warrior_a leads

        # Recent momentum = who dealt more damage last minute. We use damage
        # TAKEN by each side: damage dealt by A is the damage B received.
        # Initiative-win counts were used here before, but that rewarded whoever
        # simply swung more often — exactly backwards for a defensive
        # parry/counter build that wins by acting less and hitting harder.
        total_dmg = self._prev_dmg_to_a + self._prev_dmg_to_b
        if total_dmg <= 0:
            # No damage last minute (or first assessment): momentum is neutral,
            # so the tier is decided on HP alone.
            momentum_ratio = 0.5
        else:
            momentum_ratio = self._prev_dmg_to_b / total_dmg  # >0.5: A out-damaged B

        # Weight the components: 60% HP, 40% recent damage dealt.
        # This makes the tier reflect both cumulative health AND the latest swing.
        score = (hp_ratio * 0.60) + (momentum_ratio * 0.40)

        # Small endurance nudge (max ±0.05 shift on the score), normalized by max_endurance
        max_end_a = max(1, self.state_a.warrior.max_endurance)
        max_end_b = max(1, self.state_b.warrior.max_endurance)
        end_adj = (end_a / max_end_a - end_b / max_end_b) * 0.05
        score = score + end_adj
        score = max(0.0, min(1.0, score))

        if score >= 0.5:
            winner, loser = self.warrior_a, self.warrior_b
            winner_state, loser_state = self.state_a, self.state_b
            magnitude = score
        else:
            winner, loser = self.warrior_b, self.warrior_a
            winner_state, loser_state = self.state_b, self.state_a
            magnitude = 1.0 - score

        # Endurance brink override: loser is too gassed to continue effectively
        # Only fires when the loser isn't already winning (magnitude < 0.55 means
        # the HP difference alone wouldn't call it in the winner's favour clearly)
        loser_end = loser_state.endurance
        loser_phase2 = loser_state.warrior.max_endurance * self._END_BRINK_THRESHOLD
        if loser_end <= loser_phase2 and magnitude < 0.80:
            return ("brink_exhaustion", winner.name, loser.name)

        # Map magnitude → tier using the user-specified confidence bands
        if magnitude < 0.56:
            return ("even", "", "")
        elif magnitude < 0.66:
            return ("slight", winner.name, loser.name)
        elif magnitude < 0.81:
            return ("clear", winner.name, loser.name)
        elif magnitude < 0.95:
            return ("dominating", winner.name, loser.name)
        else:
            return ("brink", winner.name, loser.name)

    def _execute_tabaxi_frenzy(self, fst: _CState, ost: _CState,
                               fstrat: Strategy, ostrat: Strategy,
                               minute: int) -> Optional[FightResult]:
        """Execute the Tabaxi frenzy burst - 4 rapid attacks with escalating defense penalties (blur of claws and speed)."""
        fst.frenzy_used = True
        att = fst.warrior
        dfr = ost.warrior

        self._emit(N.tabaxi_frenzy_intro_line(att.name, att.gender))

        defense_penalties = [10, 25, 40, 50]
        _pre_frenzy = ost.current_hp

        try:
            _frenzy_wpn = get_weapon(att.primary_weapon)
            _frenzy_cat = _frenzy_wpn.category
        except ValueError:
            _frenzy_wpn = OPEN_HAND
            _frenzy_cat = "Oddball"

        for attack_num in range(4):
            def_penalty = defense_penalties[attack_num]

            # Per-attack setup line — shows each of the 4 strikes distinctly
            self._emit(N.tabaxi_frenzy_strike_line(att.name, attack_num))

            self._emit(N.attack_line(
                att.name, dfr.name, att.primary_weapon, _frenzy_cat,
                fstrat.style, fstrat.aim_point, att.gender, attacker_race=att.race.name,
            ))

            atk = _attack_roll(att, fstrat, fst)
            dfn = _defense_roll(dfr, ostrat, ost, att, fstrat.aim_point, fstrat.style,
                                is_parry=_can_parry(dfr))
            dfn = max(1, dfn - def_penalty)
            margin = atk - dfn

            if margin <= 0:
                self._emit(N.miss_line(att.name, att.primary_weapon))
            elif margin < 10:
                self._emit(f"   {att.name.upper()}'s strike barely grazes {dfr.name.upper()}!")
                ost.current_hp -= 3
                self._check_defender_strategy_only(ost, fst, minute)
            else:
                for ln in N.hit_line(
                    att.name, dfr.name, att.primary_weapon, _frenzy_cat,
                    fstrat.aim_point, "normal", attacker_race=att.race.name, style=fstrat.style,
                ):
                    self._emit(ln)

                dmg, _ = _calc_damage_hybrid(att, fstrat, att.primary_weapon, dfr, margin)
                dmg += _get_tabaxi_frenzy_damage_bonus(att)

                # Tabaxi frenzy uses Open Hand, determine if claw or kick
                attack_type = _get_martial_attack_type(att, dfr.name)
                is_claw = attack_type == "claw"
                self._emit(N.damage_line(dmg, dfr.max_hp, _frenzy_cat, is_claw_attack=is_claw, undead=self._undead))
                _pre_frenzy = ost.current_hp
                ost.current_hp -= dmg

                if self.debug_logger:
                    self.debug_logger.log_hp_update(dfr.name, _pre_frenzy, dmg, ost.current_hp, dfr.max_hp, "frenzy")
                self._check_defender_strategy_only(ost, fst, minute)

            if ost.current_hp <= 0:
                return self._handle_zero_hp(
                    ost, fst,
                    _pre_frenzy if margin >= 10 else ost.current_hp + 1,
                    dmg if margin >= 10 else 1,
                    minute,
                )

        return None

    def _run_minute(self, minute: int) -> Optional[FightResult]:
        self._crowd_procs_this_minute = 0
        self._emit(f"\nMINUTE {minute}")
        _lead_name = ""
        if minute == 1:
            self._emit(random.choice(N.FIGHT_OPENERS))
            self._emit(random.choice(N.FIGHT_ENGAGEMENT_LINES))
            for st in (self.state_a, self.state_b):
                if st.armor_penalty >= 0.10:
                    self._emit(N.overencumbered_prefight_line(st.warrior.name, st.warrior.gender))
            for st in (self.state_a, self.state_b):
                _strain = _weapon_strain(st.warrior, st.warrior.primary_weapon)
                if _strain:
                    self._emit(N.weapon_strain_prefight_line(st.warrior.name, st.warrior.gender,
                                                             st.warrior.primary_weapon, _strain[0]))
            for _w in (self.warrior_a, self.warrior_b):
                _cry = getattr(_w, "battle_cry", None)
                if _cry:
                    self._emit(f'{_w.name.upper()} shouts: "{_cry}"')
                    break
        else:
            tier, winner_name, loser_name = self._calc_minute_advantage()
            adv_line = N.minute_status_line(
                winner_name, loser_name,
                tier, self._last_adv_tier, self._last_adv_winner,
                self._used_adv_phrases,
            )
            self._emit(adv_line)
            self._emit("")
            self._last_adv_tier = tier
            self._last_adv_winner = winner_name
            _lead_name = winner_name
            if random.random() < 0.15:
                self._emit(N.crowd_line(self.warrior_a.race.name, self.warrior_b.race.name))

        fs_a = self.state_a.to_fighter_state()
        fs_b = self.state_b.to_fighter_state()
        strat_a, idx_a = evaluate_triggers(self._strats_a, fs_a, fs_b, minute)
        strat_b, idx_b = evaluate_triggers(self._strats_b, fs_b, fs_a, minute)

        # Elite Spire: one line of noble-crowd commentary per minute, about whoever is ahead
        # (random at minute 1 or when even), naming the style they are using this minute.
        if self.arena == "elite":
            _lead = str(_lead_name or "").upper()
            if _lead and _lead == self.warrior_a.name.upper():
                _el_w, _el_s = self.warrior_a, strat_a
            elif _lead and _lead == self.warrior_b.name.upper():
                _el_w, _el_s = self.warrior_b, strat_b
            else:
                _el_w, _el_s = random.choice([(self.warrior_a, strat_a), (self.warrior_b, strat_b)])
            self._emit(N.elite_spire_fight_line(_el_w.name, _el_s.style))

        if idx_a != self.state_a.active_strat_idx:
            self._emit(N.strategy_switch_line(self.warrior_a.name, _strat_switch_label(self._strats_a, idx_a)))
            if self.debug_logger:
                self.debug_logger.log_strategy_switch(self.warrior_a.name, self.state_a.active_strat_idx, idx_a)
        if idx_b != self.state_b.active_strat_idx:
            self._emit(N.strategy_switch_line(self.warrior_b.name, _strat_switch_label(self._strats_b, idx_b)))
            if self.debug_logger:
                self.debug_logger.log_strategy_switch(self.warrior_b.name, self.state_b.active_strat_idx, idx_b)
        self.state_a.active_strategy  = strat_a;  self.state_a.active_strat_idx = idx_a
        self.state_b.active_strategy  = strat_b;  self.state_b.active_strat_idx = idx_b

        # Fire any taunt whose trigger matches this minute. Every configured
        # trigger is evaluated -- damage, fatigue, ground, weapons, armor --
        # not just the minute-based ones. Note the self/foe orientation must
        # match evaluate_triggers above, or "Your foe ..." taunts invert.
        self._fire_matching_taunts(self.warrior_a, fs_a, fs_b, minute)
        self._fire_matching_taunts(self.warrior_b, fs_b, fs_a, minute)

        # Emit any active battle cries (trigger on state transitions)
        cries_a, new_dmg_a = get_active_battle_cries(self.warrior_a, fs_a, fs_b, minute, self.state_a.triggered_battle_cries, self.state_a.prev_damage_category)
        for msg, idx in cries_a:
            self._emit(f'{self.warrior_a.name.upper()} Shouts "{msg}"')
            self.state_a.triggered_battle_cries.add(idx)
        self.state_a.prev_damage_category = new_dmg_a

        cries_b, new_dmg_b = get_active_battle_cries(self.warrior_b, fs_b, fs_a, minute, self.state_b.triggered_battle_cries, self.state_b.prev_damage_category)
        for msg, idx in cries_b:
            self._emit(f'{self.warrior_b.name.upper()} Shouts "{msg}"')
            self.state_b.triggered_battle_cries.add(idx)
        self.state_b.prev_damage_category = new_dmg_b

        # Overencumbrance flavor
        for st in (self.state_a, self.state_b):
            if st.armor_penalty >= 0.10 and random.random() < 0.25:
                self._emit(N.overencumbered_line(st.warrior.name, st.warrior.gender))

        # --- Recovery and Ground Logic ---
        # Apply injury recovery for both warriors at the start of the minute
        self._apply_injury_recovery(self.state_a)
        self._apply_injury_recovery(self.state_b)

        for st in (self.state_a, self.state_b): # Only ground logic remains in this loop
            if st.is_weapon_dropped and not st.is_on_ground:
                # Spending an action to pick up weapon happens during the action phase,
                # but we handle the state check here.
                pass
            # Ground recovery is handled per-action inside _resolve_action so that
            # getting up costs an action rather than being free at minute start.

        apm_a = _calc_apm(self.warrior_a, strat_a, self.state_a)
        apm_b = _calc_apm(self.warrior_b, strat_b, self.state_b)

        if self.debug_logger:
            self._debug_action_counter = 0
            self.debug_logger.log_minute_start(
                minute, self.state_a, self.state_b,
                apm_a, apm_b, strat_a, strat_b,
            )

        # Fixed 10 total actions per minute, split by initiative
        actions_this_minute = 0
        act_a = act_b = crowd = 0
        old_end_a = self.state_a.endurance
        old_end_b = self.state_b.endurance
        old_hp_a = self.state_a.current_hp
        old_hp_b = self.state_b.current_hp

        while actions_this_minute < 10:
            end = self._check_fatal_injury()
            if end:
                return end

            crowd += 1
            if crowd >= 5 and random.random() < 0.35:
                self._emit(N.crowd_line(self.warrior_a.race.name, self.warrior_b.race.name))
                crowd = 0

            # Initiative roll determines who gets this action
            _dbg_init = None
            if self.debug_logger:
                ia, ia_comps = _initiative_roll_verbose(self.warrior_a, strat_a, self.state_a)
                ib, ib_comps = _initiative_roll_verbose(self.warrior_b, strat_b, self.state_b)
            else:
                ia = _initiative_roll(self.warrior_a, strat_a, self.state_a)
                ib = _initiative_roll(self.warrior_b, strat_b, self.state_b)
                ia_comps = ib_comps = None

            if ia >= ib:
                as_, ds_ = self.state_a, self.state_b
                ax, dx   = strat_a, strat_b
                act_a += 1
                if self.debug_logger:
                    self._debug_action_counter += 1
                    _dbg_init = (self._debug_action_counter, ia, ia_comps, ib, ib_comps)
            else:
                as_, ds_ = self.state_b, self.state_a
                ax, dx   = strat_b, strat_a
                act_b += 1
                if self.debug_logger:
                    self._debug_action_counter += 1
                    _dbg_init = (self._debug_action_counter, ib, ib_comps, ia, ia_comps)

            actions_this_minute += 1

            # --- Req 4: Weapon Retrieval Logic ---
            # When a warrior is disarmed this action is spent dealing with it:
            #   1. A backup weapon on the belt is drawn at once - no scrambling.
            #   2. Otherwise the warrior scrambles for the dropped weapon, up to
            #      2 attempts (each attempt costs an action; chance scales with DEX).
            #   3. If both grabs fail, fall back to the off-hand weapon, else unarmed.
            if as_.is_weapon_dropped:
                _backup = as_.warrior.backup_weapon
                _has_backup = (isinstance(_backup, str)
                               and _backup.strip().lower() not in ("none", "open hand", ""))

                if _has_backup:
                    as_.is_weapon_dropped = False
                    as_.retrieve_attempts = 0
                    as_.warrior.primary_weapon = _backup
                    as_.warrior.backup_weapon = None
                    self._emit(f"{as_.warrior.name.upper()} draws {as_.warrior.gender_possessive} backup {as_.warrior.primary_weapon.lower()}!")
                    if self.debug_logger:
                        self.debug_logger.log_weapon_retrieval(
                            as_.warrior.name, "backup", weapon=as_.warrior.primary_weapon)

                elif as_.dropped_weapon_name:
                    _wpn = as_.dropped_weapon_name.lower()
                    _ok, _chance, _roll = self._roll_weapon_retrieval(as_.warrior)
                    _attempt_no = as_.retrieve_attempts + 1
                    if self.debug_logger:
                        self.debug_logger.log_weapon_retrieval(
                            as_.warrior.name, "attempt", weapon=_wpn,
                            attempt=_attempt_no, chance=_chance, roll=_roll, success=_ok)
                    if _ok:
                        as_.is_weapon_dropped = False
                        as_.retrieve_attempts = 0
                        as_.warrior.primary_weapon = as_.dropped_weapon_name
                        as_.dropped_weapon_name = ""
                        self._emit(f"{as_.warrior.name.upper()} lunges to the sand and retrieves {as_.warrior.gender_possessive} {_wpn}!")
                    else:
                        as_.retrieve_attempts += 1
                        if as_.retrieve_attempts < 2:
                            # Missed grab - the warrior will try once more next action.
                            self._emit(f"{as_.warrior.name.upper()} grasps for {as_.warrior.gender_possessive} {_wpn} in the sand but can't reach it!")
                        else:
                            # Out of attempts - abandon the weapon and fall back.
                            as_.is_weapon_dropped = False
                            as_.retrieve_attempts = 0
                            self._emit(f"{as_.warrior.name.upper()} gives up on the {_wpn} lying in the sand!")
                            _fb = self._fall_back_from_dropped_weapon(as_)
                            if self.debug_logger:
                                self.debug_logger.log_weapon_retrieval(
                                    as_.warrior.name, "giveup", weapon=_wpn, fallback=_fb)

                else:
                    # No backup and nothing on the sand to recover: fall back now.
                    as_.is_weapon_dropped = False
                    as_.retrieve_attempts = 0
                    _fb = self._fall_back_from_dropped_weapon(as_)
                    if self.debug_logger:
                        self.debug_logger.log_weapon_retrieval(
                            as_.warrior.name, "fallback", fallback=_fb)

                # Dealing with the disarm counts as the action for this slot
                continue

            # --- TABAXI FRENZY ABILITY ---
            # Checked every action slot for both warriors so a mid-minute threshold
            # crossing is caught on the very next slot, regardless of who won initiative
            # or whether the Tabaxi has action slots remaining.
            _frenzy_end = None
            _frenzy_triggered = False
            for fst, ost, fstrat, ostrat in (
                (as_, ds_, ax, dx),
                (ds_, as_, dx, ax),
            ):
                if not (_can_trigger_tabaxi_frenzy(fst.warrior, fst) and _is_at_frenzy_threshold(fst)):
                    continue
                frenzy_chance = _calculate_tabaxi_frenzy_trigger_chance(fst.warrior, ost.warrior)
                frenzy_roll   = random.randint(1, 100)
                frenzy_fired  = frenzy_roll <= frenzy_chance
                if self.debug_logger:
                    self.debug_logger.log_tabaxi_frenzy_check(
                        fst.warrior.name, fst.current_hp, fst.warrior.max_hp,
                        frenzy_chance, frenzy_roll, frenzy_fired,
                    )
                if frenzy_fired:
                    _frenzy_triggered = True
                    _frenzy_end = self._execute_tabaxi_frenzy(fst, ost, fstrat, ostrat, minute)
                else:
                    self._emit(N.tabaxi_frenzy_resist_line(fst.warrior.name))
                break  # only one frenzy check per slot
            if _frenzy_end:
                return _frenzy_end
            if _frenzy_triggered:
                continue  # frenzy consumed this action slot; skip normal attack

            r = self._resolve_action(as_, ds_, ax, dx, minute, _dbg_init,
                                     apm_as=(apm_a if as_ is self.state_a else apm_b))
            if r:
                return r

            # Re-sync strategy references: mid-action events (throws, weapon drops,
            # knockdowns) call _check_and_switch_strategies which updates active_strategy
            # on the state, but strat_a/strat_b are local and don't see those changes.
            # Refreshing here ensures the next action in this minute uses the correct strategy.
            strat_a = self.state_a.active_strategy
            strat_b = self.state_b.active_strategy

            # Re-check taunts now that this action's damage has landed. The
            # start-of-minute pass only sees pre-combat state, so damage- and
            # fatigue-based triggers would never match in a fight that ends
            # before the next minute begins. Firing is still once per trigger
            # per fight, so this cannot produce repeats.
            _tfs_a = self.state_a.to_fighter_state()
            _tfs_b = self.state_b.to_fighter_state()
            self._fire_matching_taunts(self.warrior_a, _tfs_a, _tfs_b, minute)
            self._fire_matching_taunts(self.warrior_b, _tfs_b, _tfs_a, minute)

            for cst, ost in [(self.state_a, self.state_b), (self.state_b, self.state_a)]:
                if cst.wants_to_concede:
                    cst.hp_at_last_concede = cst.current_hp
                    r = self._attempt_concede(cst, ost, minute)
                    if r:
                        return r

        if self.debug_logger:
            self.debug_logger.log_minute_end(
                self.state_a, self.state_b,
                old_end_a, old_end_b,
                act_a, act_b, strat_a, strat_b,
            )

        self._prev_attacks_a = act_a
        self._prev_attacks_b = act_b
        # Damage each fighter took this minute (clamped: ignore any HP regen).
        self._prev_dmg_to_a = max(0.0, old_hp_a - self.state_a.current_hp)
        self._prev_dmg_to_b = max(0.0, old_hp_b - self.state_b.current_hp)
        return None

    @staticmethod
    def _roll_weapon_retrieval(warrior: Warrior) -> tuple:
        """
        Roll whether a disarmed warrior grabs the weapon off the sand this action.
        Base 50%, shifted by effective dexterity (+/-2% per point away from 10,
        capped at +/-20) so nimble fighters recover more reliably.

        Returns (success, chance, roll) so the result can be shown in debug logs.
        """
        eff_dex = get_effective_dex_for_race(
            warrior.dexterity,
            warrior.armor or "None",
            warrior.helm or "None",
            warrior.race.name)
        dex_bonus = max(-20, min(20, (eff_dex - 10) * 2))
        chance = 50 + dex_bonus
        roll = random.randint(1, 100)
        return (roll <= chance, chance, roll)

    def _fall_back_from_dropped_weapon(self, st: "_CState") -> str:
        """
        Resolve a disarmed warrior who will not recover the dropped weapon: shift a
        usable off-hand weapon into the main hand, otherwise fight unarmed. The
        dropped weapon is left in the sand for the rest of the fight.

        Returns a short label describing the fallback taken (for debug logs).
        """
        w = st.warrior
        if self._offhand_is_usable_weapon(w):
            old_offhand = w.secondary_weapon
            w.primary_weapon = old_offhand
            w.secondary_weapon = "Open Hand"
            self._emit(f"{w.name.upper()} shifts {w.gender_possessive} off-hand {old_offhand.lower()} to {w.gender_possessive} main hand!")
            return f"off-hand {old_offhand.lower()}"
        w.primary_weapon = "Open Hand"
        self._emit(f"{w.name.upper()} adjusts {w.gender_possessive} stance, ready to fight unarmed!")
        return "unarmed"

    def _capture_soul_spire_baseline(self) -> None:
        """Snapshot each combatant's injuries as their Soul Spire baseline, the
        first time they fight here. Captured only once (never overwritten), so it
        reflects the injuries they transcended in with, not damage taken in the
        Spire - which is reset to this baseline after every bout."""
        for w in (self.warrior_a, self.warrior_b):
            if w is not None and getattr(w, "soul_spire_injury_baseline", None) is None:
                w.soul_spire_injury_baseline = w.injuries.to_dict()

    def _capture_elite_prefight_injuries(self) -> None:
        """Snapshot each combatant's injuries as they enter this Elite Spire bout."""
        self._elite_prefight_injuries = {}
        for w in (self.warrior_a, self.warrior_b):
            if w is not None:
                self._elite_prefight_injuries[id(w)] = w.injuries.to_dict()

    def _restore_elite_prefight_injuries(self) -> None:
        """Revert both combatants to the injuries they carried into the bout,
        discarding anything gained during it (e.g. level 4 head -> 6 -> back to 4)."""
        for w in (self.warrior_a, self.warrior_b):
            base = getattr(self, "_elite_prefight_injuries", {}).get(id(w)) if w is not None else None
            if base is not None:
                w.injuries.from_dict(base)

    def _restore_soul_spire_injuries(self) -> None:
        """After a Soul Spire bout, reset both combatants to their transcendence
        baseline, discarding any permanent injuries taken during the fight."""
        for w in (self.warrior_a, self.warrior_b):
            base = getattr(w, "soul_spire_injury_baseline", None) if w is not None else None
            if base is not None:
                w.injuries.from_dict(base)

    @staticmethod
    def _offhand_is_usable_weapon(warrior: Warrior) -> bool:
        """
        True when the warrior's off-hand (secondary) slot holds a real weapon that
        can be shifted to the main hand after a disarm. Shields and empty hands
        don't count — a shield is not something you attack with.
        """
        sec = warrior.secondary_weapon
        if not isinstance(sec, str) or sec.strip().lower() in ("none", "open hand", ""):
            return False
        try:
            return not get_weapon(sec).is_shield
        except ValueError:
            return False

    # =========================================================================
    # WEAPON MANAGEMENT FOR OPPORTUNITY THROW
    # =========================================================================

    def _handle_opportunity_throw_loss(self, warrior: Warrior, state: _CState, thrown_wpn: str) -> Optional[str]:
        """
        The thrown weapon is consumed from inventory (it's in the air regardless of hit/miss).
        Dispatches on which slot held the thrown weapon so inventory always reflects reality.
        Returns a narrative message only when the primary hand changes; None otherwise.
        """
        # Goblin scavenger: track every thrown weapon for potential recovery
        if warrior.race.modifiers.scavenger:
            state.thrown_pool.append(thrown_wpn)

        if warrior.primary_weapon == thrown_wpn:
            # Primary was thrown — find the next weapon to fill the primary hand.
            # 1. Backup of same type (drawn as a ready replacement)
            if warrior.backup_weapon and warrior.backup_weapon == thrown_wpn:
                warrior.backup_weapon = None
                return f"{warrior.name.upper()} draws {warrior.gender_possessive} backup {thrown_wpn.lower()}!"
            # 2. Secondary promoted to primary
            if warrior.secondary_weapon and warrior.secondary_weapon != "Open Hand":
                old_secondary = warrior.secondary_weapon
                warrior.primary_weapon = warrior.secondary_weapon
                warrior.secondary_weapon = "Open Hand"
                return f"{warrior.name.upper()} switches to {warrior.gender_possessive} {old_secondary.lower()}!"
            # 3. Empty-handed — style override at the call site handles fallback silently
            warrior.primary_weapon = "Open Hand"
            return None

        elif warrior.secondary_weapon == thrown_wpn:
            # Off-hand weapon was thrown — no draw needed, just clear the slot
            warrior.secondary_weapon = "Open Hand"
            return None

        elif warrior.backup_weapon == thrown_wpn:
            # Backup was drawn and thrown as a bonus action — clear the slot
            warrior.backup_weapon = None
            return None

        return None

    # =========================================================================
    # GOBLIN SCAVENGER
    # =========================================================================

    def _try_goblin_scavenge(self, as_: _CState, ds_: _CState, minute: int) -> Optional[FightResult]:
        """
        Goblin racial scavenger check.  Fires at the top of each action when the
        Goblin is in a weapon-related strategy (not OT itself).

        Alternates between a scan turn (flavor only, normal attack continues) and
        a roll turn (attempt to retrieve a throwable).  On a successful roll the
        retrieved weapon is thrown immediately as a bonus action (-8 attack) and
        the weapon is added to the thrown_pool — never kept in hand permanently.

        Returns FightResult if the fight ends from the scavenge throw.
        Returns True when the normal attack should be suppressed (retrieval fired but fight continues).
        Returns False when the normal attack should proceed as usual.
        """
        att = as_.warrior

        if not att.race.modifiers.scavenger:
            return False
        if not as_.active_strategy:
            return False
        _weaponless = _is_weaponless(att)
        # Skip scavenging while the warrior can actually throw -- i.e. in Opportunity
        # Throw WITH a throwable still in hand. A warrior disarmed/thrown down to no
        # throwable is left with OT degenerating to bare fists, so they SHOULD scavenge
        # for something to hurl instead of punching.
        if as_.active_strategy.style == "Opportunity Throw" and _throwable_count(att) > 0:
            return False
        # Otherwise scavenge when the warrior needs a weapon: either they are weaponless
        # (last/only weapon lost), or the active strategy is explicitly weapon-related.
        trigger_lower = as_.active_strategy.trigger.lower()
        if not _weaponless and not any(kw in trigger_lower for kw in ("weapon", "weaponless", "throwable")):
            return False

        # Alternate scan / roll turns
        as_.scavenger_scan_next = not as_.scavenger_scan_next
        if as_.scavenger_scan_next:
            # Scan turn: brief flavor, normal attack continues
            self._emit(random.choice([
                f"   {att.name.upper()}'s eyes sweep the arena floor between exchanges!",
                f"   Between strikes, {att.name.upper()} scans the sand for a discarded weapon!",
                f"   {att.name.upper()} glances across the pit, always watching for something useful!",
            ]))
            return False

        # ── Roll turn ────────────────────────────────────────────────────────
        base_chance = 0.55 + (att.luck - 15) * 0.01   # 41% – 70% by luck
        if random.random() > base_chance:
            # Miss: occasional flavor (30% to avoid spam)
            if random.random() < 0.30:
                self._emit(f"   {att.name.upper()} lunges for a discarded weapon but pulls back; the angle is wrong!")
            return False

        # ── Success: determine weapon ─────────────────────────────────────────
        _TIER2 = ["Stiletto", "Knife", "Dagger", "Hatchet", "Bola"]
        tier1 = list(as_.thrown_pool)   # own previously-thrown weapons

        if tier1 and random.random() < 0.70:
            wpn_name = random.choice(tier1)
            as_.thrown_pool.remove(wpn_name)   # remove one copy
            self._emit(random.choice([
                f"   {att.name.upper()} darts to the sand and snatches up {att.gender_possessive} {wpn_name.lower()}!",
                f"   With a sharp eye, {att.name.upper()} reclaims {att.gender_possessive} thrown {wpn_name.lower()} from the arena floor!",
                f"   {att.name.upper()} skids to the dirt and comes up with {att.gender_possessive} {wpn_name.lower()}, back in business!",
            ]))
        elif tier1:
            # Had own weapons but RNG picked tier 2
            wpn_name = random.choice(_TIER2)
            self._emit(random.choice([
                f"   A gleam of metal catches {att.name.upper()}'s eye as {att.gender_subject} snatches a {wpn_name.lower()} from the sand!",
                f"   {att.name.upper()} spots a stray {wpn_name.lower()} near the wall and grabs it in one fluid motion!",
            ]))
        else:
            # No own weapons: smaller chance to find arena debris
            if random.random() > 0.30:
                if random.random() < 0.30:
                    self._emit(f"   {att.name.upper()} scans the floor desperately; nothing useful within reach!")
                return False
            wpn_name = random.choice(_TIER2)
            self._emit(random.choice([
                f"   {att.name.upper()} spots a {wpn_name.lower()} half-buried in the sand; the arena always provides!",
                f"   A forgotten {wpn_name.lower()} in the dirt catches {att.name.upper()}'s eye and {att.gender_subject} darts in and grabs it!",
            ]))

        # ── Bonus throw: grab-and-hurl in one motion ─────────────────────────
        # Action is consumed by retrieval; the bonus throw is the payoff.
        # The weapon is temporarily equipped, thrown at -8 accuracy, then
        # added to thrown_pool (never kept in hand).
        saved_primary = att.primary_weapon
        att.primary_weapon = wpn_name

        strat_ot = Strategy(
            trigger       = "Scavenger bonus throw",
            style         = "Opportunity Throw",
            activity      = as_.active_strategy.activity,
            aim_point     = as_.active_strategy.aim_point,
            defense_point = as_.active_strategy.defense_point,
        )

        self._emit(random.choice([
            f"   In the same motion, {att.name.upper()} hurls the {wpn_name.lower()} with deadly intent!",
            f"   Without breaking stride, {att.name.upper()} sends the {wpn_name.lower()} flying across the pit!",
            f"   The grab becomes a throw in one explosive burst of movement!",
        ]))

        atk = _attack_roll(att, strat_ot, as_) - 8   # hurried throw penalty
        dfs = _defense_roll(ds_.warrior, ds_.active_strategy, ds_,
                            att, aim_point=strat_ot.aim_point,
                            atk_style="Opportunity Throw", is_parry=False)

        if atk > dfs:
            margin = atk - dfs
            dmg, cat = _calc_damage_hybrid(att, strat_ot, wpn_name, ds_.warrior, margin)
            if att.race.modifiers.thrown_mastery:
                dmg += 4
            # Only use claw descriptions if this is an Open Hand throw (unlikely but possible)
            attack_type = _get_martial_attack_type(att, ds_.warrior.name)
            is_claw = attack_type == "claw"
            self._emit(N.damage_line(dmg, ds_.warrior.max_hp, cat, is_claw_attack=is_claw, undead=self._undead, weapon_name=wpn_name))
            prev_hp        = ds_.current_hp
            ds_.current_hp -= dmg
            if ds_.current_hp <= 0:
                result = self._handle_zero_hp(ds_, as_, prev_hp, dmg, minute)
                if result:
                    att.primary_weapon = saved_primary
                    return result   # fight ended; return the FightResult
        else:
            self._emit(random.choice([
                f"   The hurried throw flies wide and {ds_.warrior.name.upper()} barely flinches!",
                f"   The desperate hurl lacks accuracy as {ds_.warrior.name.upper()} sidesteps!",
            ]))

        # Weapon goes into pool — never back into permanent inventory
        as_.thrown_pool.append(wpn_name)
        att.primary_weapon = saved_primary

        # Strategy re-evaluates naturally next action — no forced switch
        return True   # normal attack suppressed; bonus throw was the action

    # =========================================================================
    # BLOOD CHALLENGE BULLYING / UNDERDOG CROWD INTERFERENCE
    # =========================================================================

    def _apply_crowd_interference(self, att: Warrior, dfr: Warrior, atk_r: int, def_r: int, minute: int) -> Tuple[int, int]:
        """
        For a bullying or underdog blood challenge (see __init__), the
        flagged side (always warrior_a - the challenger) has a per-action
        chance of crowd interference: a roll penalty for a bully, a roll
        bonus for an underdog. Capped at 2 procs/minute, tuned so the
        average lands near 1.5/minute.

        Only applies the roll modifier here - does NOT emit the narrative
        line, since whether the crowd's interference actually "worked" (a
        miss for a bully, a hit for an underdog) isn't known until margin
        is computed. Sets self._crowd_fired_this_action/_role so the caller
        can emit the correct flavor line once the outcome is known (see
        _resolve_action, right after margin is computed).
        """
        self._crowd_fired_this_action = False
        self._crowd_fired_role = None

        if self._crowd_zone is None:
            return atk_r, def_r

        flagged = self.warrior_a
        if att is not flagged and dfr is not flagged:
            return atk_r, def_r

        if self._crowd_procs_this_minute >= 2:
            if self.debug_logger:
                self.debug_logger.log_crowd_interference(
                    flagged.name, self._crowd_zone, self._crowd_chance,
                    None, False, 0, minute, capped=True,
                )
            return atk_r, def_r

        roll = random.random()
        fired = roll < self._crowd_chance
        if self.debug_logger:
            self.debug_logger.log_crowd_interference(
                flagged.name, self._crowd_zone, self._crowd_chance,
                roll, fired, int(self._crowd_roll_delta) if fired else 0, minute,
            )
        if not fired:
            return atk_r, def_r

        self._crowd_procs_this_minute += 1
        self._crowd_fired_this_action = True
        self._crowd_fired_role = "attacker" if att is flagged else "defender"
        if att is flagged:
            atk_r = max(1, int(atk_r + self._crowd_roll_delta))
        else:
            def_r = max(1, int(def_r + self._crowd_roll_delta))
        return atk_r, def_r

    def _emit_crowd_interference_result(self, margin: int) -> None:
        """Emit the deferred crowd-interference flavor line (see
        _apply_crowd_interference) now that margin is known. margin >= 10 is
        a solid hit per the game's own hit threshold (see header docstring).
        "Effective" means the roll modifier actually changed the outcome in
        the direction it was meant to: worse for a bully, better for an
        underdog."""
        if not self._crowd_fired_this_action:
            return
        solid_hit = margin >= 10
        if self._crowd_zone == "bully":
            # Penalty applied to the flagged warrior - effective if it hurt them:
            # a miss/graze if they were attacking, a hit taken if they were defending.
            effective = (not solid_hit) if self._crowd_fired_role == "attacker" else solid_hit
        else:  # underdog
            # Bonus applied to the flagged warrior - effective if it helped them:
            # a solid hit if they were attacking, avoiding one if they were defending.
            effective = solid_hit if self._crowd_fired_role == "attacker" else (not solid_hit)
        self._emit(N.crowd_interference_line(self.warrior_a.name, self._crowd_zone, effective))

    # =========================================================================
    # ACTION
    # =========================================================================

    def _resolve_action(self, as_: _CState, ds_: _CState, ax: Strategy, dx: Strategy, minute: int, _dbg_init=None, apm_as: int = 5) -> Optional[FightResult]:
        att = as_.warrior;  dfr = ds_.warrior
        wpn = att.primary_weapon;  aim = ax.aim_point

        # ── Opportunity Throw: Swap to throwable weapon if primary isn't ────
        # If on Opportunity Throw strategy but primary weapon isn't throwable,
        # try to use secondary or backup weapon instead for the throw.
        _throw_from_backup = False
        if ax.style == "Opportunity Throw":
            try:
                wpn_obj = get_weapon(wpn)
                if not wpn_obj.throwable or wpn_obj.skill_key == "empty_hand":
                    # Primary is not throwable, try secondary
                    if att.secondary_weapon and att.secondary_weapon != "Open Hand":
                        try:
                            sec_wpn_obj = get_weapon(att.secondary_weapon)
                            if sec_wpn_obj.throwable and sec_wpn_obj.skill_key != "empty_hand":
                                wpn = att.secondary_weapon
                        except ValueError:
                            pass
                    # If secondary didn't work, try backup
                    if wpn == att.primary_weapon and att.backup_weapon:
                        try:
                            bak_wpn_obj = get_weapon(att.backup_weapon)
                            if bak_wpn_obj.throwable and bak_wpn_obj.skill_key != "empty_hand":
                                wpn = att.backup_weapon
                                _throw_from_backup = True
                        except ValueError:
                            pass
            except ValueError:
                pass

        # ── Ground Recovery: Attacker on ground ────────────────────────────
        # The warrior acting has WON the initiative. If they're on the ground,
        # they get a good chance to get up (60-80% base). Success consumes
        # the action (no attack). Failure emits a struggle line and continues
        # the attack at a heavy penalty (already baked into _attack_roll).
        if as_.is_on_ground:
            brawl_lv = att.skills.get("brawl", 0)
            acro_lv = att.skills.get("acrobatics", 0)
            # Won initiative: high recovery chance
            recovery_chance = max(60 + brawl_lv * 6, min(85, acro_lv * 15) if acro_lv > 0 else 0)
            if att.race.modifiers.acrobatic_advantage:
                recovery_chance = min(95, recovery_chance + 15)
            if random.randint(1, 100) <= recovery_chance:
                # Success: got up
                as_.is_on_ground = False
                if att.race.modifiers.acrobatic_advantage:
                    self._emit(f"{att.name.upper()} springs lightly to their feet with feline agility!")
                elif acro_lv > 0 and min(85, acro_lv * 15) > 60 + brawl_lv * 6:
                    self._emit(f"{att.name.upper()} quickly rolls back to their feet with acrobatic precision!")
                else:
                    self._emit(N.getup_line(att.name, att.gender))
                self._check_and_switch_strategies(as_, ds_, minute)
                return None  # action consumed by getting up; no attack
            else:
                # Failure: still on ground, but trying
                self._emit(N.ground_struggle_line(att.name, att.gender))
                if random.random() < 0.6:
                    self._emit(N.ground_attack_line(att.name, att.gender))

        # If a warrior is on Opportunity Throw strategy but their current weapon is
        # not throwable (e.g. Open Hand), check if they have a throwable secondary weapon.
        # If they do, allow the Opportunity Throw to proceed (will use secondary weapon).
        # If not, override to a sensible melee fallback to prevent "hurls his open hand at..." narrative.
        if ax.style == "Opportunity Throw":
            try:
                _wpn_check = get_weapon(wpn)
                if not _wpn_check.throwable:
                    # Check if secondary weapon is throwable
                    _has_throwable_secondary = False
                    try:
                        _sec_wpn_check = get_weapon(att.secondary_weapon)
                        if _sec_wpn_check.throwable:
                            _has_throwable_secondary = True
                    except ValueError:
                        pass

                    # Only override style if no throwable secondary weapon available
                    if not _has_throwable_secondary:
                        import copy as _copy
                        ax = _copy.copy(ax)
                        ax.style = "Martial Combat" if wpn == "Open Hand" else "Strike"
            except ValueError:
                import copy as _copy
                ax = _copy.copy(ax)
                ax.style = "Strike"

        # Goblin scavenger: attempt to retrieve a throwable weapon.
        # Fires before the normal attack; returns FightResult if fight ended,
        # True if action was consumed (but fight continues), or False otherwise.
        if as_.warrior.race.modifiers.scavenger:
            scav_result = self._try_goblin_scavenge(as_, ds_, minute)
            if isinstance(scav_result, FightResult):
                return scav_result   # fight ended from scavenge throw
            if scav_result:
                return None   # bonus throw already handled; advance to next action

        # Track throw state — inventory update is deferred until after the pre-attack
        # strategy re-evaluation so fatigue triggers fire against the old (unmodified)
        # inventory. The actual weapon consumption happens just before the attack roll.
        _weapon_thrown_away = False
        _weapon_loss_msg    = None

        # Backup draw: warrior is pulling the backup weapon from their belt to throw.
        # Emit before the throw intent so the sequence reads draw → aim → throw.
        if _throw_from_backup:
            self._emit(f"{att.name.upper()} draws {att.gender_possessive} backup {wpn.lower()} from {att.gender_possessive} belt!")

        # Check weapon/style compatibility
        is_compatible, penalty_factor = _check_weapon_style_compatibility(wpn, ax.style)
        _compat_pen = _mismatch_attack_pen(att, wpn, ax.style, penalty_factor, is_compatible)
        if not is_compatible and _compat_pen <= 0:
            is_compatible, penalty_factor = True, 1.0   # a skilled warrior has mastered the pairing

        # Use appropriate intent line (normal or awkward)
        _weak_attack_intent = not is_compatible  # awkward flavor was used - suppress "barely" on parry
        if _is_shield_weapon(wpn):
            # Shield in the primary slot: rush/bash flavour. Damage is still figured as a weapon.
            intent = _get_shield_attack_narrative(att, dfr)
        elif is_compatible:
            intent = N.style_intent_line(att.name, dfr.name, ax.style, wpn, att.gender, foe_armor=dfr.armor,
                                         attack_type=_get_martial_attack_type(att, dfr.name))
        else:
            intent = N.awkward_style_intent_line(att.name, dfr.name, ax.style, wpn, att.gender)

        # Weapon too heavy for the wielder (or a two-hander held one-handed): sometimes say so instead of the style intent.
        if is_compatible and not _is_shield_weapon(wpn) and ax.style != "Opportunity Throw":
            _strain = _weapon_strain(att, wpn)
            if _strain and random.random() < 0.35:
                intent = N.weapon_strain_line(att.name, att.gender, wpn, _strain[0], _strain[1])

        if intent:
            self._emit(intent)

        try:    weapon = get_weapon(wpn);  cat = weapon.category
        except: weapon = OPEN_HAND;        cat = "Oddball"

        # Suppress the generic attack_line when an awkward intent already described the attempt;
        # the two lines together are redundant and the second often contradicts the first.
        if not _weak_attack_intent:
            is_fav_wpn = att.favorite_weapon == wpn
            self._emit(N.attack_line(att.name, dfr.name, wpn, cat, ax.style, aim, att.gender, attacker_race=att.race.name, is_favorite_weapon=is_fav_wpn))

        # Defense reaction line, defender's posture before the result is known
        # Lower probability for awkward attacks - the setup already signals struggle,
        # so adding a crisp defensive read makes hits feel even more contradictory.
        _defense_intent_emitted = False
        _defense_intent_is_parry = False
        _defensive_narrative_emitted = False  # Track actual defense RESULTS (parry/dodge/crit), NOT intents
        if random.random() < (0.20 if _weak_attack_intent else 0.55):
            props_dx = get_style_props(dx.style)
            _uses_parry = props_dx.parry_bonus >= props_dx.dodge_bonus
            # Bare-handed warriors (nothing in either hand) can only dodge
            if not _can_parry(dfr):
                _uses_parry = False
            # Emit defense intent before attack roll - doesn't count as "defensive narrative emitted"
            # because the result is unknown. This allows parry/dodge/etc to be shown after the roll.
            self._emit(N.defense_intent_line(dfr.name, dfr.gender, _uses_parry))
            _defense_intent_emitted = True
            _defense_intent_is_parry = _uses_parry

        # --- Update attacker's endurance for this action ---
        # This needs to happen before strategy re-evaluation for fatigue triggers
        _TRAIT_CTX["st"] = {id(as_.warrior): as_, id(ds_.warrior): ds_}
        _TRAIT_CTX["foe"] = {id(as_.warrior): ds_, id(ds_.warrior): as_}
        _TRAIT_CTX["minute"] = minute
        _end_lines, _self_burn = _update_endurance(as_, ax, ds_, apm_as, minute)
        for ln in _end_lines:
            self._emit(ln)
        if self.debug_logger:
            self.debug_logger.log_action_burn(as_.warrior.name, ax.style, _self_burn)

        # Re-evaluate both warriors' strategies after endurance update (fatigue triggers).
        # The throw weapon is still in inventory here, so no throw-based trigger fires yet.
        self._check_and_switch_strategies(as_, ds_, minute)

        # Opportunity Throw: consume the weapon now — after fatigue-based re-evaluation
        # but before the attack roll. The weapon is in the air regardless of outcome;
        # the trigger-based strategy switch fires later via post-resolution checks.
        if ax.style == "Opportunity Throw":
            try:
                wpn_obj = get_weapon(wpn)
                if wpn_obj.skill_key != "empty_hand":
                    _weapon_thrown_away = True
                    _weapon_loss_msg = self._handle_opportunity_throw_loss(att, as_, wpn)
            except ValueError:
                pass

        # --- Phase III: endurance collapse ---
        if as_.endurance <= 0:
            self._emit(f"{att.name.upper()} collapses to the sand, utterly exhausted and unable to fight on!")
            self._emit(N.victory_line(dfr.name, att.name))
            return self._make_result(dfr, att, False, minute, exhaustion_end=True)

        # --- ATTACK ROLL ---
        _style_adv = get_style_advantage(ax.style, dx.style) * 6
        # By design: a poor weapon/style pairing costs ATTACK ROLL only (up to -10). It does not
        # reduce damage; style_compat_penalty is accepted by the damage functions but unused.
        if self.debug_logger:
            _atk_base, _atk_comps = _attack_roll_verbose(att, ax, as_, foe_style=dx.style, foe_race=dfr.race.name)
            atk_r = _atk_base + _style_adv - _compat_pen
        else:
            atk_r = _attack_roll(att, ax, as_, foe_style=dx.style, foe_race=dfr.race.name)
            atk_r += _style_adv
            if not is_compatible:
                atk_r = int(atk_r - _compat_pen)
            _atk_base = atk_r; _atk_comps = None

        # Spear charge: the opening attack with a charge_attack weapon was a running charge
        if _spear_charge_active(att, ax, as_):
            as_.charge_ready = False
            self._emit(random.choice([
                f"{att.name.upper()} lowers the {wpn.lower()} and charges in!",
                f"{att.name.upper()} drives forward behind the point of the {wpn.lower()}!",
                f"{att.name.upper()} rushes {dfr.name.upper()} with the {wpn.lower()} leveled!",
            ]))

        # --- DECOY FEINT (pre-attack misdirection) ---
        decoy_feint_landed = False
        if ax.style == "Decoy":
            if _attempt_feint(att, dfr, dx.style):
                decoy_feint_landed = True
                self._emit(N.decoy_feint_line(att.name, dfr.name))
            elif dx.style == "Counterstrike":
                if not _defensive_narrative_emitted:
                    self._emit(N.decoy_feint_read_line(att.name, dfr.name))

        # --- CALCULATED ATTACK PRECISION ---
        ca_precision_landed = False
        if ax.style == "Calculated Attack":
            ca_precision_landed = _attempt_precision_strike(att, dfr, weapon, dx.style)

        # --- DEFENSE ROLL ---
        props_d = get_style_props(dx.style)
        use_p   = props_d.parry_bonus >= props_d.dodge_bonus
        # Bare-handed warriors (nothing in either hand) can only dodge; a disarmed
        # warrior with an off-hand weapon or shield still parries with it
        if not _can_parry(dfr):
            use_p = False
        _decoy_pen_applied = DECOY_FEINT_PENALTY if decoy_feint_landed else 0
        if self.debug_logger:
            _def_base, _def_comps = _defense_roll_verbose(dfr, dx, ds_, att, aim, ax.style, is_parry=use_p)
            def_r = max(1, _def_base - _decoy_pen_applied) if decoy_feint_landed else _def_base
        else:
            def_r = _defense_roll(dfr, dx, ds_, att, aim, ax.style, is_parry=use_p)
            if decoy_feint_landed:
                def_r = max(1, def_r - DECOY_FEINT_PENALTY)
            _def_base = def_r; _def_comps = None

        atk_r, def_r = self._apply_crowd_interference(att, dfr, atk_r, def_r, minute)

        margin = atk_r - def_r
        self._emit_crowd_interference_result(margin)

        # --- LIZARDFOLK HEAVY ARMOR FLAVOR ---
        # Defensive: fires when the Lizardfolk's defense failed AND the armor
        # penalty was the deciding factor (without it they would have succeeded).
        if (margin > 0
                and dfr.race.name == "Lizardfolk"
                and dfr.armor in N._LIZARD_HEAVY_ARMORS
                and random.random() < 0.40):
            _lz_dp = get_lizardfolk_armor_penalties(dfr.armor or "None")["dodge_parry_pct"]
            if _lz_dp > 0:
                _def_without_armor = def_r / (1.0 - _lz_dp)
                if atk_r - _def_without_armor <= 0:
                    _lz_ln = N.lizard_armor_line(dfr.name, dfr.armor, defensive=True)
                    if _lz_ln:
                        self._emit(_lz_ln)

        # Offensive: fires when the Lizardfolk is the attacker, their attack
        # missed (margin <= 0), and they're wearing armor with an attack penalty.
        if (margin <= 0
                and att.race.name == "Lizardfolk"
                and att.armor in N._LIZARD_HEAVY_ARMORS
                and random.random() < 0.30):
            _lz_atk_pct = get_lizardfolk_armor_penalties(att.armor or "None")["attack_pct"]
            if _lz_atk_pct > 0:
                _lz_ln = N.lizard_armor_line(att.name, att.armor, defensive=False)
                if _lz_ln:
                    self._emit(_lz_ln)

        # --- CRITICAL FORTUNE DICE ---
        # One per action; determine whether a critical opportunity opens.
        _crit_atk_fortune = random.randint(1, 100)
        _crit_def_fortune = random.randint(1, 100)

        # --- DEBUG: log action header + rolls + margin ---
        if self.debug_logger:
            _an = _dbg_init[0] if _dbg_init else self._debug_action_counter
            _ia     = _dbg_init[1] if _dbg_init else None
            _ia_c   = _dbg_init[2] if _dbg_init else None
            _ib     = _dbg_init[3] if _dbg_init else None
            _ib_c   = _dbg_init[4] if _dbg_init else None
            self.debug_logger.log_action_start(
                _an, att.name, dfr.name, wpn, ax.style, aim,
                is_compatible, penalty_factor,
                _ia, _ia_c, _ib, _ib_c,
            )
            self.debug_logger.log_attack_roll(
                att.name, _atk_base, _atk_comps, _style_adv, _compat_pen, atk_r,
            )
            self.debug_logger.log_defense_roll(
                dfr.name, _def_comps, use_p,
                props_d.parry_bonus, props_d.dodge_bonus,
                _def_base, _decoy_pen_applied, def_r,
            )
            if margin <= 0:
                _outcome = ("MISS" if margin == 0
                            else ("PARRY" if use_p else "DODGE") + f" (margin {margin})")
            elif margin < 10:
                _outcome = f"GRAZE (margin {margin}, 3 HP)"
            else:
                _outcome = f"HIT (margin {margin})"
            self.debug_logger.log_margin(atk_r, def_r, margin, _outcome)

        if margin <= 0:
            # Critical defense: fortune roll ≥ 95 on defense side → skill contest
            _crit_def = False
            if _crit_def_fortune >= 95 and margin < 0:
                _def_skill_lv = dfr.skills.get("parry" if use_p else "dodge", 0)
                if random.randint(1, 100) + dfr.luck + _def_skill_lv * 2 >= 85:
                    _crit_def = True
                    if not _defensive_narrative_emitted:
                        if use_p:
                            self._emit(N.critical_parry_line(dfr.name, att.name))
                        else:
                            self._emit(N.critical_dodge_line(dfr.name, att.name))
                        _defensive_narrative_emitted = True

            if margin == 0:
                # Calculated Attack probe flavor - occasional line when a CA
                # probe fails to find a gap in the defender's guard.
                if (ax.style == "Calculated Attack" and not ca_precision_landed
                        and random.randint(1, 100) <= CA_PROBE_EMIT_CHANCE):
                    self._emit(N.calculated_probe_line(att.name, att.gender, dfr.name))
                elif ax.style == "Opportunity Throw":
                    self._emit(N.throw_miss_line(att.name, wpn, dfr.name))
                else:
                    self._emit(N.miss_line(att.name, wpn))
            elif margin <= -30:
                if use_p:
                    barely = (-margin < 20) and not _weak_attack_intent
                    if not _crit_def and not _defensive_narrative_emitted:
                        self._emit(N.parry_line(dfr.name, dfr.gender, att.name, barely=barely, defense_point_active=(dx.defense_point == aim)))
                        _defensive_narrative_emitted = True
                    
                    # --- CLEAVE/BASH PARRY PENETRATION ---
                    wpn_key_std = _weapon_skill_key(wpn)
                    cleave_level = att.skills.get("cleave", 0) if _is_cleave_weapon(wpn_key_std) else 0
                    bash_level = att.skills.get("bash", 0) if _is_bash_weapon(wpn_key_std) else 0
                    penetration_level = max(cleave_level, bash_level)
                    
                    if penetration_level > 0:
                        # Weapons in both lists (Great Sword, Halberd) use whichever skill is higher
                        _is_bash = bash_level >= cleave_level
                        penetrate_chance = penetration_level * 5  # 5% × level
                        # Bash style boosts penetration chance by 15% (Bash penetrations only)
                        _style_boost = ax.style == "Bash" and _is_bash
                        if _style_boost:
                            penetrate_chance = int(penetrate_chance * 1.15)
                        _pen_roll = random.randint(1, 100)
                        if self.debug_logger:
                            self.debug_logger.log_parry_penetration_check(
                                att.name, "Bash" if _is_bash else "Cleave", penetration_level,
                                penetrate_chance, _pen_roll, _style_boost, _pen_roll <= penetrate_chance)
                        if _pen_roll <= penetrate_chance:
                            # Parry penetrated! Apply base damage only
                            try:
                                weapon = get_weapon(wpn)
                                # A break-through is a real hit: the normal damage calculation (stats,
                                # weapon skill, armor) at minimum margin, plus extra for the skill that
                                # broke the parry.
                                base_dmg, _ = _calc_damage_hybrid(att, ax, wpn, dfr, 0)
                                _pen_normal = base_dmg
                                _pen_bonus = penetration_level * PARRY_PENETRATION_DAMAGE_PER_LEVEL
                                base_dmg += _pen_bonus
                                _pen_prev_hp = ds_.current_hp
                                ds_.current_hp -= base_dmg
                                if self.debug_logger:
                                    self.debug_logger.log_parry_penetration(
                                        att.name, dfr.name, "Bash" if _is_bash else "Cleave",
                                        penetration_level, _pen_normal, _pen_bonus, base_dmg)
                                    self.debug_logger.log_hp_update(
                                        dfr.name, _pen_prev_hp, base_dmg, ds_.current_hp, dfr.max_hp, "penetrate")
                                _aim_flavor = {
                                    "head":  "skull",
                                    "chest": "chest",
                                    "legs":  "legs",
                                    "arms":  "arms",
                                    "gut":   "gut",
                                }.get(aim, "body") if aim else "body"
                                _pen_line = N.parry_penetration_line(
                                    "bash" if _is_bash else "cleave", dfr.name, _aim_flavor)
                                self._emit(_pen_line)
                                # Describe the wound itself, matched to the weapon. Penetration is a heavy
                                # hit however little the base damage, so the wording is never below Medium.
                                self._emit(N.damage_line(max(base_dmg, 19), dfr.max_hp, weapon.category,
                                                         undead=self._undead, weapon_name=wpn))
                                if _is_bash:
                                    # Bash: knocks the wind out of the defender, and may drop them
                                    ds_.endurance = max(0.0, ds_.endurance - dfr.max_endurance * BASH_ENDURANCE_DRAIN_PER_LEVEL * bash_level)
                                    self._emit(N.parry_penetration_line("wind", dfr.name, ""))
                                    if _check_bash_knockdown(bash_level, dfr, ds_):
                                        ds_.is_on_ground = True
                                        as_.knockdowns_dealt += 1
                                        self._emit(f"   {dfr.name.upper()} is driven to the sand!")
                                else:
                                    # Cleave: splits the defender's guard, weakening later parries
                                    if ds_.guard_damage < GUARD_DAMAGE_STACK_CAP:
                                        ds_.guard_damage += 1
                                        self._emit(N.parry_penetration_line("guard", dfr.name, ""))
                                self._check_defender_strategy_only(ds_, as_, minute)  # victim reacts to HP drop
                                self._check_defender_strategy_only(as_, ds_, minute)  # attacker reacts to foe HP
                                return None
                            except ValueError:
                                pass
                    
                    # --- RIPOSTE / COUNTERSTRIKE MASTERY ---
                    riposte_level   = dfr.skills.get("riposte", 0)
                    _gnome_mastery  = dfr.race.modifiers.counterstrike_mastery
                    _cleave_reduce  = max(0, (cleave_level - 2) * 15) if cleave_level >= 3 else 0

                    if not ds_.is_on_ground:
                        if _gnome_mastery:
                            # Gnome mastery fires FIRST as an extra chance on a strong parry.
                            # 10% base (no skill required), +4% per riposte level, +6% CS style (cap 65).
                            # If mastery doesn't fire, the standard paths below still run —
                            # mastery is an addition, not a replacement.
                            _cs_chance = 10 + (riposte_level * 4)
                            if dx.style == "Counterstrike":
                                _cs_chance = min(65, _cs_chance + 6)
                            _cs_chance = max(5, _cs_chance - _cleave_reduce)
                            _cs_roll = random.randint(1, 100)
                            self._log_counter_check(dfr.name, f"Gnome counterstrike mastery, strong parry (riposte lv{riposte_level})", _cs_chance, _cs_roll)
                            if _cs_roll <= _cs_chance:
                                self._emit(_gnome_cs_line(dfr.name, att.name))
                                if _weapon_loss_msg: self._emit(_weapon_loss_msg)
                                if _weapon_thrown_away: self._check_and_switch_strategies(as_, ds_, minute)
                                return self._counterstrike(ds_, as_, dx, ax, minute)

                        # Standard riposte skill path (all races)
                        if riposte_level > 0:
                            _rip_chance = max(5, 40 + (riposte_level * 5) - _cleave_reduce)
                            _rip_roll = random.randint(1, 100)
                            self._log_counter_check(dfr.name, f"Riposte skill lv{riposte_level}, strong parry", _rip_chance, _rip_roll)
                            if _rip_roll <= _rip_chance:
                                self._emit(N.counterstrike_line(dfr.name, dfr.gender, att.name))
                                if _weapon_loss_msg: self._emit(_weapon_loss_msg)
                                if _weapon_thrown_away: self._check_and_switch_strategies(as_, ds_, minute)
                                return self._counterstrike(ds_, as_, dx, ax, minute)

                        # Counterstrike style path (all races)
                        if dx.style == "Counterstrike":
                            _csty_chance = 30 + dfr.skills.get("parry", 0) * 5
                            _csty_roll = random.randint(1, 100)
                            self._log_counter_check(dfr.name, f"Counterstrike style, strong parry (parry lv{dfr.skills.get('parry', 0)})", _csty_chance, _csty_roll)
                            if _csty_roll <= _csty_chance:
                                self._emit(N.counterstrike_line(dfr.name, dfr.gender, att.name))
                                if _weapon_loss_msg: self._emit(_weapon_loss_msg)
                                if _weapon_thrown_away: self._check_and_switch_strategies(as_, ds_, minute)
                                return self._counterstrike(ds_, as_, dx, ax, minute)
                else:
                    if not _crit_def and not _defensive_narrative_emitted:
                        self._emit(N.dodge_line(dfr.name))
                        _defensive_narrative_emitted = True
            else:
                # Weak parry (margin -1 to -29) or weak dodge
                if use_p:
                    if not _crit_def and not _defensive_narrative_emitted:
                        self._emit(N.parry_line(dfr.name, dfr.gender, att.name, barely=not _weak_attack_intent, defense_point_active=(dx.defense_point == aim)))
                        _defensive_narrative_emitted = True

                    # Gnome counterstrike mastery: weak parries open a small window.
                    # 5% base + 2% per riposte level. No style bonus — weak parries
                    # are barely openings; only practice (riposte skill) improves them.
                    has_counterstrike = dfr.race.modifiers.counterstrike_mastery
                    if has_counterstrike and not ds_.is_on_ground:
                        _riposte_lv  = dfr.skills.get("riposte", 0)
                        _weak_chance = 4 + (_riposte_lv * 2)
                        _weak_roll = random.randint(1, 100)
                        self._log_counter_check(dfr.name, f"Gnome counterstrike mastery, weak parry (riposte lv{_riposte_lv})", _weak_chance, _weak_roll)
                        if _weak_roll <= _weak_chance:
                            self._emit(_gnome_cs_line(dfr.name, att.name))
                            if _weapon_loss_msg: self._emit(_weapon_loss_msg)
                            if _weapon_thrown_away: self._check_and_switch_strategies(as_, ds_, minute)
                            return self._counterstrike(ds_, as_, dx, ax, minute)
                else:
                    if not _crit_def and not _defensive_narrative_emitted:
                        self._emit(N.dodge_line(dfr.name))
                        _defensive_narrative_emitted = True

            # --- Req 4: Heavy Parry Disarm Check ---
            # If it was a parry and the attack subtotal was huge, might drop weapon.
            # Cestus and Open Hand fighters cannot be disarmed - emit numbness instead.
            # Skip if the defense point was actively covering this aim location — a
            # "particularly strong" defense should not result in losing the weapon.
            _dp_shielded = dx.defense_point not in (None, "None") and dx.defense_point == aim
            # Only a real parry can knock the weapon loose. An exact tie (margin 0) is a plain miss
            # with no contact, so there is no "impact" to disarm anyone.
            if use_p and margin < 0 and atk_r > (get_race_adjusted_strength(dfr) * 4) and not _dp_shielded:
                disarm_chance = _disarm_chance(att, wpn, dfr.primary_weapon)
                if random.randint(1, 100) <= disarm_chance:
                    _unarmed = dfr.primary_weapon.lower() in ("open hand", "cestus")
                    if _unarmed:
                        self._emit(N.unarmed_impact_lines(dfr.name, dfr.gender))
                    else:
                        ds_.is_weapon_dropped = True
                        ds_.dropped_weapon_name = dfr.primary_weapon
                        dfr.primary_weapon = "Open Hand"
                        if att.primary_weapon.lower() == "open hand" and _is_martial_stance(att, ax):
                            self._emit(N.martial_disarm_line(att.name, dfr.name, ds_.dropped_weapon_name))
                        else:
                            self._emit(N.weapon_drop_lines(dfr.name, ds_.dropped_weapon_name, dfr.gender, is_forceful=True))
                        self._check_defender_strategy_only(ds_, as_, minute)  # disarmed warrior reacts
                        self._check_defender_strategy_only(as_, ds_, minute)  # attacker: "your foe is weaponless"

            # --- CRITICAL DEFENSE SECONDARY EFFECTS ---
            if _crit_def:
                if use_p:
                    _unarmed_att = att.primary_weapon.lower() in ("open hand", "cestus")
                    if not _unarmed_att and not as_.is_weapon_dropped:
                        _crit_sec_roll = random.random()
                        if _crit_sec_roll < 0.04:
                            # Disarm: 4%
                            if dfr.primary_weapon.lower() == "open hand" and _is_martial_stance(dfr, dx):
                                self._emit(N.martial_critical_disarm_line(dfr.name, att.name, att.primary_weapon, att.gender))
                            else:
                                self._emit(N.critical_disarm_line(dfr.name, att.name, att.primary_weapon))
                            as_.is_weapon_dropped = True
                            as_.dropped_weapon_name = att.primary_weapon
                            att.primary_weapon = "Open Hand"
                            self._check_and_switch_strategies(as_, ds_, minute)
                        elif _crit_sec_roll < 0.055:
                            # Weapon break: 1.5% - only when defender's weapon ≥ attacker's size
                            def_wpn = dfr.secondary_weapon or dfr.primary_weapon
                            if _weapon_size_class(def_wpn) >= _weapon_size_class(att.primary_weapon):
                                self._emit(N.critical_break_line(dfr.name, att.name, att.primary_weapon))
                                as_.is_weapon_dropped = True
                                as_.dropped_weapon_name = att.primary_weapon
                                att.primary_weapon = "Open Hand"
                                self._check_and_switch_strategies(as_, ds_, minute)
                else:
                    # Critical dodge: double counterstrike at 1.5%
                    if random.random() < 0.015:
                        self._log_counter_check(dfr.name, "Critical dodge - double counterstrike", None, None)
                        self._emit(N.critical_double_counter_line(dfr.name, att.name))
                        result = self._counterstrike(ds_, as_, dx, ax, minute)
                        if result:
                            return result
                        result = self._counterstrike(ds_, as_, dx, ax, minute)
                        if result:
                            return result

            # Weapon swap message: after the miss/parry/dodge result is clear
            if _weapon_loss_msg:
                self._emit(_weapon_loss_msg)
            if _weapon_thrown_away:
                self._check_and_switch_strategies(as_, ds_, minute)

            # Primary missed/was parried - Elf may still find an opening with the off-hand
            return self._try_elf_extra_attack(as_, ds_, ax, dx, minute)

        if margin < 10:
            self._emit(f"{att.name.upper()}'s blow barely grazes {dfr.name.upper()}!")
            prev_hp_graze = ds_.current_hp
            ds_.current_hp -= 3
            if self.debug_logger:
                self.debug_logger.log_hp_update(dfr.name, prev_hp_graze, 3, ds_.current_hp, dfr.max_hp, "graze")
            self._check_defender_strategy_only(ds_, as_, minute)
            if _weapon_loss_msg:
                self._emit(_weapon_loss_msg)
            if _weapon_thrown_away:
                self._check_and_switch_strategies(as_, ds_, minute)
            # Graze - Elf may still follow with the off-hand
            return self._try_elf_extra_attack(as_, ds_, ax, dx, minute)

        precision = "precise" if margin >= 50 else ("barely" if margin < 20 else "normal")

        # --- CRITICAL / SIGNATURE HIT ---
        wpn_key_sig   = _weapon_skill_key(wpn)
        wpn_skill_lvl = att.skills.get(wpn_key_sig, 0)
        sig = None
        if wpn_skill_lvl >= 5 and random.random() < 0.25 and not ca_precision_landed:
            sig = N.signature_line(att.name, wpn)

        # Critical hit: fortune roll ≥ 95 on attack → skill contest
        _crit_hit = False
        if _crit_atk_fortune >= 95 and not ca_precision_landed:
            if random.randint(1, 100) + att.luck + wpn_skill_lvl * 2 >= 85:
                _crit_hit = True

        # When a defense intent was shown but the attack still lands, bridge the gap
        # so the narrative doesn't jump from "raises guard" directly to the hit.
        if _defense_intent_emitted:
            self._emit(N.defense_fail_line(dfr.name, dfr.gender, _defense_intent_is_parry))

        _attack_text = []   # the attack line(s) just emitted, so the favorite line can't repeat them
        if _crit_hit:
            _dmg_type = N.get_damage_type(wpn_key_sig)
            _attack_text.append(N.critical_hit_line(att.name, att.gender, dfr.name, wpn, _dmg_type))
        elif ca_precision_landed:
            _attack_text.append(N.calculated_precision_line(att.name, dfr.name, wpn, aim, att.gender))
        elif sig:
            _attack_text.append(sig)
        else:
            _attack_text.extend(N.hit_line(att.name, dfr.name, wpn, cat, aim, precision, attacker_race=att.race.name, style=ax.style))
        for ln in _attack_text:
            self._emit(ln)

        _pbypass = CA_PRECISION_ARMOR_BYPASS if (_crit_hit or ca_precision_landed) else 0.0
        if self.debug_logger:
            dmg, wcats, _dmg_steps = _calc_damage_verbose(
                att, ax, wpn, dfr, margin,
                precision_bypass=_pbypass, style_compat_penalty=penalty_factor,
            )
        else:
            dmg, wcats = _calc_damage_hybrid(
                att, ax, wpn, dfr, margin,
                precision_bypass=_pbypass, style_compat_penalty=penalty_factor,
            )
            _dmg_steps = None

        _sig_floor = int(dfr.max_hp * 0.12) if (sig and not _crit_hit) else None
        if _crit_hit:
            # Critical hit: 2× base damage, minimum 15% of defender's max HP
            _crit_floor = max(15, int(dfr.max_hp * 0.15))
            dmg = max(_crit_floor, dmg * 2)
        elif sig:
            dmg = max(dmg, int(dfr.max_hp * 0.12))
        _ca_bonus = CA_PRECISION_DAMAGE_BONUS if ca_precision_landed else 0
        if ca_precision_landed:
            dmg += _ca_bonus

        # Thrown mastery damage bonus: +4 on Opportunity Throw hits (Goblin racial)
        if ax.style == "Opportunity Throw" and att.race.modifiers.thrown_mastery:
            dmg += 4

        # Favorite weapon flavor - emitted after attack line, before damage line
        # Skip if weapon was thrown away - doesn't make sense to praise a weapon that's already gone
        if not _weapon_thrown_away:
            fav_flavor = _get_favorite_weapon_flavor(att, wpn, as_, recent_text=" ".join(_attack_text))
            if fav_flavor:
                self._emit(fav_flavor)

        # Determine if this is a claw attack (vs kick or tail which are crushing)
        attack_type = _get_martial_attack_type(att, dfr.name)
        is_claw = attack_type == "claw"
        self._emit(N.damage_line(dmg, dfr.max_hp, cat, is_claw_attack=is_claw, undead=self._undead, weapon_name=wpn))

        if self.debug_logger:
            self.debug_logger.log_damage(
                att.name, dfr.name, margin, _dmg_steps,
                _sig_floor, _ca_bonus, dmg,
            )
            self.debug_logger.log_hit_severity(dfr.name, dmg, dfr.max_hp)

        prev_hp        = ds_.current_hp
        ds_.current_hp -= dmg
        self._emit_crowd_gore(dmg, dfr, att, ds_.current_hp, _crit_hit)

        if self.debug_logger:
            self.debug_logger.log_hp_update(dfr.name, prev_hp, dmg, ds_.current_hp, dfr.max_hp)

        # Critical hit endurance shock: the impact disrupts the receiver's reserves
        if _crit_hit:
            ds_.endurance = max(0.0, ds_.endurance - ds_.warrior.max_endurance * 0.15)

        # --- Bleeding Wounds (slash skill) ---
        wpn_key_std = _weapon_skill_key(wpn)
        if _is_slash_weapon(wpn_key_std):
            slash_level = att.skills.get("slash", 0)
            if slash_level > 0:
                bleed_chance = slash_level * 5
                if random.randint(1, 100) <= bleed_chance:
                    ds_.bleeding_wounds += 1

        # --- Bleeding Damage ---
        if ds_.bleeding_wounds > 0 and random.randint(1, 100) <= 40:
            bleed_dmg = _apply_bleeding_damage(ds_)
            if bleed_dmg > 0:
                _pre_bleed_hp = ds_.current_hp
                ds_.current_hp -= bleed_dmg
                self._emit(N.bleed_tick_line(dfr.name, bleed_dmg, undead=self._undead))
                if self.debug_logger:
                    self.debug_logger.log_bleed(
                        dfr.name, ds_.bleeding_wounds, bleed_dmg,
                        _pre_bleed_hp, ds_.current_hp, dfr.max_hp,
                    )

        # SIMULTANEOUS STRATEGY CHECKS
        # Both warriors' triggers that depend on this damage event should fire and emit together.
        # We check and collect both switches BEFORE emitting, ensuring they appear consecutively.
        fs_defender = ds_.to_fighter_state()
        fs_attacker = as_.to_fighter_state()

        # Check defender's strategy
        new_strat_def, new_idx_def = evaluate_triggers(self._get_strats(ds_), fs_defender, fs_attacker, minute)
        # Check attacker's strategy
        new_strat_att, new_idx_att = evaluate_triggers(self._get_strats(as_), fs_attacker, fs_defender, minute)

        # Emit both switches together (if they occur)
        if new_idx_def != ds_.active_strat_idx:
            self._emit(N.strategy_switch_line(ds_.warrior.name, _strat_switch_label(self._get_strats(ds_), new_idx_def)))
            if self.debug_logger:
                self.debug_logger.log_strategy_switch(ds_.warrior.name, ds_.active_strat_idx, new_idx_def)
            ds_.active_strategy = new_strat_def
            ds_.active_strat_idx = new_idx_def

        if new_idx_att != as_.active_strat_idx:
            self._emit(N.strategy_switch_line(as_.warrior.name, _strat_switch_label(self._get_strats(as_), new_idx_att)))
            if self.debug_logger:
                self.debug_logger.log_strategy_switch(as_.warrior.name, as_.active_strat_idx, new_idx_att)
            as_.active_strategy = new_strat_att
            as_.active_strat_idx = new_idx_att

        # Low-HP status commentary
        hp_pct = ds_.current_hp / max(1, dfr.max_hp)
        if ds_.current_hp > 0:
            status_ln = N.low_hp_line(dfr.name, dfr.gender, hp_pct)
            if status_ln:
                self._emit(status_ln)
                
        # --- Req 2: Existing Injury Flare-up Check ---
        flare_loc = _check_injury_flare_up(dfr, ds_, dmg, aim)
        if flare_loc:
            for ln in N.injury_flare_up_lines(dfr.name, flare_loc, dfr.gender):
                self._emit(ln)
            
            # --- Req 4: Arm Injury Fumble ---
            # Cestus is strapped to the hand and cannot be fumbled loose.
            if flare_loc == "primary_arm" and dfr.primary_weapon.lower() not in ("open hand", "cestus"):
                # Level 5+ injury has scaling fumble chance on flare up
                # Lvl 5: 15%, Lvl 9: 35% (approx 5% per level above 4)
                fumble_lvl = dfr.injuries.get("primary_arm")
                if fumble_lvl >= 5:
                    fumble_chance = 10 + (fumble_lvl - 4) * 5
                    if random.randint(1, 100) <= fumble_chance:
                        ds_.is_weapon_dropped = True
                        ds_.dropped_weapon_name = dfr.primary_weapon
                        dfr.primary_weapon = "Open Hand"
                        self._emit(N.weapon_drop_lines(dfr.name, ds_.dropped_weapon_name, dfr.gender, is_fumble=True))
                        self._check_defender_strategy_only(ds_, as_, minute)  # fumbled warrior reacts
                        self._check_defender_strategy_only(as_, ds_, minute)  # attacker: "your foe is weaponless"

        # Near-kill tracking
        nk_threshold = int(dfr.max_hp * 0.20)
        if prev_hp > nk_threshold >= ds_.current_hp:
            as_.near_kills_dealt += 1

        # Entangle/trip (Bola, Heavy Whip, Net)
        was_thrown = ax.style == "Opportunity Throw"
        try:
            weapon = get_weapon(wpn)
            entangled, entangle_msg = _check_entangle(dfr, ds_, weapon, was_thrown, att)
            if entangled and entangle_msg:
                self._emit(entangle_msg)
                ds_.is_on_ground = True
                as_.knockdowns_dealt += 1
                fall_dmg = random.randint(1, 3)
                _pre_fall = ds_.current_hp
                ds_.current_hp -= fall_dmg
                self._emit(f"{dfr.name.upper()} hits the ground hard!")
                if self.debug_logger:
                    self.debug_logger.log_hp_update(
                        dfr.name, _pre_fall, fall_dmg, ds_.current_hp, dfr.max_hp, "entangle fall"
                    )
                self._check_defender_strategy_only(ds_, as_, minute)  # defender now on ground
                self._check_defender_strategy_only(as_, ds_, minute)  # attacker: "your foe is on the ground"
        except ValueError:
            pass

        # Sweep skill: a sweeping weapon can take the target's legs out from under them
        if not was_thrown:
            try:
                _swp_wpn = get_weapon(wpn)
            except ValueError:
                _swp_wpn = None
            if _check_sweep(att, dfr, ds_, _swp_wpn, ax):
                if _is_martial_stance(att, ax):
                    self._emit(f"{att.name.upper()} drops low and sweeps {dfr.name.upper()}'s legs out from under them!")
                else:
                    self._emit(f"{att.name.upper()}'s {wpn.lower()} sweeps {dfr.name.upper()}'s legs out from under them!")
                ds_.is_on_ground = True
                as_.knockdowns_dealt += 1
                self._check_defender_strategy_only(ds_, as_, minute)  # defender now on ground
                self._check_defender_strategy_only(as_, ds_, minute)  # attacker: "your foe is on the ground"

        # Weapon draw: emit after entangle so the throw's full effect (trip + fall) resolves
        # before showing that the attacker drew a replacement weapon
        if _weapon_loss_msg:
            self._emit(_weapon_loss_msg)

        # Knockdown
        if self.debug_logger:
            _kd, _kd_chance, _kd_roll = _check_knockdown_verbose(dfr, ds_, dmg, wcats)
            self.debug_logger.log_knockdown(dfr.name, dmg, dfr.max_hp, wcats, _kd_chance, _kd_roll, _kd)
        else:
            _kd = _check_knockdown(dfr, ds_, dmg, wcats)
        if _kd:
            self._emit(N.knockdown_line(dfr.name, dfr.gender))
            ds_.is_on_ground = True
            as_.knockdowns_dealt += 1
            self._check_and_switch_strategies(as_, ds_, minute)

        # Perm injury
        if self.debug_logger:
            _perm_result, _perm_thresh, _perm_chance, _perm_roll = _check_perm_injury_verbose(dfr, dmg, aim)
            _perm_label = f"{_perm_result[0]} ({_perm_result[1]} level(s))" if _perm_result else None
            self.debug_logger.log_perm_injury(dfr.name, dmg, dfr.max_hp, _perm_chance, _perm_roll, _perm_label)
            perm = _perm_result
        else:
            perm = _check_perm_injury(dfr, dmg, aim)

        if perm and ds_.perm_injuries_this_fight < 2:
            loc, lvls = perm
            ds_.perm_injuries_this_fight += 1
            fatal = dfr.injuries.add(loc, lvls)
            for ln in N.perm_injury_lines(dfr.name, loc, lvls, dfr.gender):
                self._emit(ln)
            if fatal:
                self._emit(N.death_line(dfr.name, dfr.gender))
                self._emit(N.race_kill_line(att.name, att.race.name, att.gender))
                self._emit_victory(att.name, dfr.name, blank_before=True)
                return self._make_result(att, dfr, True, minute)

        if ds_.current_hp <= 0:
            return self._handle_zero_hp(ds_, as_, prev_hp, dmg, minute)

        # --- ELF EXTRA ATTACK FROM DUAL-WIELDING ---
        end = self._try_elf_extra_attack(as_, ds_, ax, dx, minute)
        if end:
            return end

        # --- MARTIAL COMBAT EXTRA ATTACK (Halfling/Lizardfolk) ---
        # After a normal attack, Halfling/Lizardfolk may get an extra unarmed strike
        mc_extra_chance = _calculate_martial_combat_extra_attack_chance(att, dfr, ax.style)
        if mc_extra_chance > 0 and random.randint(1, 100) <= mc_extra_chance:
            # Extra attack triggers - use Open Hand
            try:
                mc_weapon = get_weapon("Open Hand")
                mc_cat = mc_weapon.category
            except ValueError:
                mc_weapon = OPEN_HAND
                mc_cat = "Oddball"

            # Emit narrative for the extra attack
            if att.race.name == "Halfling":
                self._emit(N.halfling_martial_strike_line(att.name, dfr.name, att.gender))
            elif att.race.name == "Lizardfolk":
                self._emit(N.lizardfolk_martial_strike_line(att.name, dfr.name, att.gender))

            # Roll attack with Open Hand (slightly reduced accuracy)
            mc_atk = _attack_roll(att, ax, as_) - 15  # Smaller penalty than off-hand weapons
            mc_def = _defense_roll(dfr, dx, ds_, att, ax.aim_point, ax.style, is_parry=_can_parry(dfr))
            mc_margin = mc_atk - mc_def

            if mc_margin > 0:
                if mc_margin < 10:
                    # Graze
                    self._emit(f"{att.name.upper()}'s follow-up strike barely grazes {dfr.name.upper()}!")
                    ds_.current_hp -= 3
                    self._check_defender_strategy_only(ds_, as_, minute)
                else:
                    # Hit with Open Hand
                    mc_dmg, _ = _calc_damage_hybrid(att, ax, "Open Hand", dfr, mc_margin)
                    # Determine if claw or kick for damage description
                    attack_type = _get_martial_attack_type(att, dfr.name)
                    is_claw = attack_type == "claw"
                    self._emit(N.damage_line(mc_dmg, dfr.max_hp, mc_cat, is_claw_attack=is_claw, undead=self._undead))
                    _pre_mc = ds_.current_hp
                    ds_.current_hp -= mc_dmg
                    self._emit_crowd_gore(mc_dmg, dfr, att, ds_.current_hp, False)
                    if self.debug_logger:
                        self.debug_logger.log_hp_update(dfr.name, _pre_mc, mc_dmg, ds_.current_hp, dfr.max_hp, "martial_extra")
                    self._check_defender_strategy_only(ds_, as_, minute)
            else:
                # Extra attack misses
                self._emit(N.miss_line(att.name, "Open Hand"))

            # Check if defender dies from extra attack
            if ds_.current_hp <= 0:
                return self._handle_zero_hp(ds_, as_, _pre_mc if mc_margin >= 10 else ds_.current_hp + 1, mc_dmg if mc_margin >= 10 else 1, minute)

        # ── Ground Recovery: Defender on ground (lost this action) ──────────
        # The defender lost the initiative for this action. If they're on the
        # ground, they get a MUCH lower chance to recover (15-25%) because they
        # were just attacked or couldn't get an action off. They'll try again
        # when they win the next initiative roll.
        if ds_.is_on_ground:
            brawl_lv = dfr.skills.get("brawl", 0)
            acro_lv = dfr.skills.get("acrobatics", 0)
            # Lost initiative: low recovery chance (being attacked/missed action)
            recovery_chance = max(15 + brawl_lv * 3, min(40, acro_lv * 8) if acro_lv > 0 else 0)
            if random.randint(1, 100) <= recovery_chance:
                # Success: got up despite the barrage
                ds_.is_on_ground = False
                if random.random() < 0.5:
                    self._emit(f"{dfr.name.upper()} fights through the onslaught and regains their footing!")
                else:
                    self._emit(N.getup_line(dfr.name, dfr.gender))
            else:
                # Failure: still struggling
                self._emit(N.ground_struggle_line(dfr.name, dfr.gender))

        return None

    def _try_elf_extra_attack(self, as_: _CState, ds_: _CState,
                              ax: Strategy, dx: Strategy,
                              minute: int) -> Optional[FightResult]:
        """
        Attempt the Elf dual-wield off-hand attack.  Fires regardless of whether
        the primary attack hit, missed, or grazed - the Elf plans the off-hand
        strike independently as a racial ability, not as a reward for landing.
        Returns a FightResult if the extra attack kills the defender, else None.
        """
        att = as_.warrior;  dfr = ds_.warrior
        elf_extra_chance = _calculate_elf_extra_attack_chance(att, dfr)
        if elf_extra_chance <= 0:
            return None
        _trigger_roll = random.randint(1, 100)
        if self.debug_logger:
            self.debug_logger.log_offhand_check(att.name, elf_extra_chance, _trigger_roll,
                                                _trigger_roll <= elf_extra_chance)
        if _trigger_roll > elf_extra_chance:
            return None

        secondary_wpn = att.secondary_weapon
        try:
            sec_weapon = get_weapon(secondary_wpn)
            sec_cat = sec_weapon.category
        except ValueError:
            sec_weapon = OPEN_HAND
            sec_cat = "Oddball"

        same_weapon = att.primary_weapon.lower() == secondary_wpn.lower()
        self._emit(N.elf_dual_strike_line(att.name, dfr.name, secondary_wpn, att.gender,
                                          off_hand=same_weapon))
        # The intro line only announces the follow-up; the off-hand swing still needs its
        # own attack line (and a hit line on a solid hit) like any other attack.
        _sec_attack_type = _get_martial_attack_type(att, dfr.name)
        self._emit(N.attack_line(att.name, dfr.name, secondary_wpn, sec_cat, ax.style,
                                 ax.aim_point, att.gender, attacker_race=att.race.name,
                                 attack_type=_sec_attack_type))

        _, penalty_sec = _check_weapon_style_compatibility(secondary_wpn, ax.style)
        # Off-hand accuracy scales with the off-hand weapon's own skill: its skill and
        # favorite bonus drive the roll, and the off-hand penalty shrinks from -20
        # (skill 0) to -10 (skill 9). Style advantage applies as on the main attack.
        sec_key   = _weapon_skill_key(secondary_wpn)
        sec_skill = att.skills.get(sec_key, 0)
        off_pen   = round(20 - 10 * sec_skill / 9)
        style_adv = get_style_advantage(ax.style, dx.style) * 6
        sec_base  = _attack_roll(att, ax, as_, foe_style=dx.style, weapon=secondary_wpn, foe_race=dfr.race.name)
        sec_atk   = sec_base + style_adv - off_pen
        is_parry  = _can_parry(dfr)
        sec_def = _defense_roll(dfr, dx, ds_, att, ax.aim_point, ax.style, is_parry=is_parry)
        sec_margin = sec_atk - sec_def
        graze_dmg = 3

        if self.debug_logger:
            self.debug_logger.log_offhand_strike(att.name, dfr.name, secondary_wpn, sec_skill,
                                                 sec_base, style_adv, off_pen, sec_atk,
                                                 is_parry, sec_def, sec_margin)

        _pre_extra = ds_.current_hp
        sec_dmg = 0
        if sec_margin <= 0:
            self._emit(N.miss_line(att.name, secondary_wpn))
        elif sec_margin < 10:
            self._emit(f"{att.name.upper()}'s follow-up blow barely grazes {dfr.name.upper()}!")
            ds_.current_hp -= graze_dmg
            if self.debug_logger:
                self.debug_logger.log_hp_update(dfr.name, _pre_extra, graze_dmg,
                                                ds_.current_hp, dfr.max_hp, "graze")
            self._check_defender_strategy_only(ds_, as_, minute)
        else:
            if self.debug_logger:
                # Deterministic mirror of _calc_damage_hybrid (same result) plus a breakdown.
                sec_dmg, _, _dmg_steps = _calc_damage_verbose(att, ax, secondary_wpn, dfr, sec_margin,
                                                              style_compat_penalty=penalty_sec)
                self.debug_logger.log_damage(att.name, dfr.name, sec_margin, _dmg_steps, None, 0, sec_dmg)
                self.debug_logger.log_hit_severity(dfr.name, sec_dmg, dfr.max_hp)
            else:
                sec_dmg, _ = _calc_damage_hybrid(att, ax, secondary_wpn, dfr, sec_margin,
                                                 style_compat_penalty=penalty_sec)
            # Determine if claw attack (for secondary weapon Open Hand only)
            attack_type = _sec_attack_type
            is_claw = attack_type == "claw"
            for ln in N.hit_line(att.name, dfr.name, secondary_wpn, sec_cat, ax.aim_point,
                                 attacker_gender=att.gender, hit_precision="normal",
                                 attacker_race=att.race.name, style=ax.style,
                                 attack_type=attack_type):
                self._emit(ln)
            self._emit(N.damage_line(sec_dmg, dfr.max_hp, sec_cat, is_claw_attack=is_claw, undead=self._undead, weapon_name=secondary_wpn))
            _pre_extra = ds_.current_hp
            ds_.current_hp -= sec_dmg
            self._emit_crowd_gore(sec_dmg, dfr, att, ds_.current_hp, False)
            if self.debug_logger:
                self.debug_logger.log_hp_update(dfr.name, _pre_extra, sec_dmg,
                                                ds_.current_hp, dfr.max_hp, "off-hand")
            self._check_defender_strategy_only(ds_, as_, minute)
            self._check_defender_strategy_only(ds_, as_, minute)

        if ds_.current_hp <= 0:
            if sec_margin >= 10:
                prev_hp, dealt = _pre_extra, sec_dmg
            elif sec_margin > 0:
                prev_hp, dealt = _pre_extra, graze_dmg
            else:
                prev_hp, dealt = ds_.current_hp + 1, 1
            return self._handle_zero_hp(ds_, as_, prev_hp, dealt, minute)
        return None

    # =========================================================================
    # COUNTERSTRIKE
    # =========================================================================

    def _log_counter_check(self, defender_name: str, source: str, chance, roll) -> None:
        if self.debug_logger:
            fired = chance is None or roll <= chance
            self.debug_logger.log_counterstrike_check(defender_name, source, chance, roll, fired)

    def _counterstrike(self, as_: _CState, ds_: _CState, ax: Strategy, dx: Strategy, minute: int) -> Optional[FightResult]:
        att = as_.warrior;  dfr = ds_.warrior;  wpn = att.primary_weapon

        # Check weapon/style compatibility for counterstrike
        is_compatible, penalty_factor = _check_weapon_style_compatibility(wpn, ax.style)

        try:    cat = get_weapon(wpn).category
        except: cat = "Oddball"

        # --- COUNTERSTRIKE CONTEST ---
        # The riposte is aimed at a foe who has just swung and failed. The counterer rolls
        # to hit with advantage (two attack rolls, the higher counts); the foe defends
        # slightly off balance. The riposte can still be dodged, parried or go wide.
        _cs_r1 = _attack_roll(att, ax, as_, foe_style=dx.style, foe_race=dfr.race.name)
        _cs_r2 = _attack_roll(att, ax, as_, foe_style=dx.style, foe_race=dfr.race.name)
        _cs_atk = max(_cs_r1, _cs_r2)
        _cs_props = get_style_props(dx.style)
        _cs_use_p = _cs_props.parry_bonus >= _cs_props.dodge_bonus
        if not _can_parry(dfr):
            _cs_use_p = False
        _cs_def = max(1, _defense_roll(dfr, dx, ds_, att, ax.aim_point, ax.style, is_parry=_cs_use_p)
                      - COUNTERSTRIKE_DEFENSE_PENALTY)
        _cs_gap = _cs_atk - _cs_def
        if self.debug_logger:
            self.debug_logger.log_counterstrike_attack_rolls(att.name, _cs_r1, _cs_r2, 1 if _cs_r1 >= _cs_r2 else 2, _cs_atk)
            self.debug_logger.log_margin(_cs_atk, _cs_def, _cs_gap, "COUNTER HIT" if _cs_gap > 0 else "COUNTER DEFENDED")
        if _cs_gap <= 0:
            if _cs_gap > -COUNTERSTRIKE_WIDE_MARGIN:
                self._emit(N.counterstrike_missed_line(att.name, att.gender, dfr.name))
            elif _cs_use_p:
                self._emit(N.counterstrike_parried_line(att.name, att.gender, dfr.name))
            else:
                self._emit(N.counterstrike_evaded_line(att.name, att.gender, dfr.name))
            return None

        for ln in N.hit_line(att.name, dfr.name, wpn, cat, ax.aim_point, "precise", attacker_race=att.race.name):
            self._emit(ln)
        # Gnome counterstrike mastery: higher margin (50 vs 40) — more decisive hit.
        has_cs_mastery = att.race.modifiers.counterstrike_mastery
        _cs_margin = 50 if has_cs_mastery else 40
        if self.debug_logger:
            # Deterministic mirror of _calc_damage_hybrid (same result) plus a breakdown.
            dmg, _, _dmg_steps = _calc_damage_verbose(att, ax, wpn, dfr, _cs_margin, style_compat_penalty=penalty_factor)
            self.debug_logger.log_counterstrike(att.name, dfr.name, wpn, ax.style, _cs_margin,
                                                is_compatible, penalty_factor)
            self.debug_logger.log_damage(att.name, dfr.name, _cs_margin, _dmg_steps, None, 0, dmg)
            self.debug_logger.log_hit_severity(dfr.name, dmg, dfr.max_hp)
        else:
            dmg, _ = _calc_damage_hybrid(att, ax, wpn, dfr, _cs_margin, style_compat_penalty=penalty_factor)
        # Determine if claw attack (for counterstrike with Open Hand only)
        attack_type = _get_martial_attack_type(att, dfr.name)
        is_claw = attack_type == "claw"
        self._emit(N.damage_line(dmg, dfr.max_hp, cat, is_claw_attack=is_claw, undead=self._undead, weapon_name=wpn))
        prev       = ds_.current_hp
        ds_.current_hp -= dmg
        if self.debug_logger:
            self.debug_logger.log_hp_update(dfr.name, prev, dmg, ds_.current_hp, dfr.max_hp, "counter")

        # Near-kill tracking for counterstrike damage
        nk_threshold = int(dfr.max_hp * 0.20)
        if prev > nk_threshold >= ds_.current_hp:
            as_.near_kills_dealt += 1

        self._check_defender_strategy_only(ds_, as_, minute)  # defender (original attacker) reacts to their HP drop
        self._check_defender_strategy_only(as_, ds_, minute)  # counter-attacker reacts to foe's HP

        if ds_.current_hp <= 0:
            return self._handle_zero_hp(ds_, as_, prev, dmg, minute)
        return None

    # =========================================================================
    # ZERO HP
    # =========================================================================

    def _handle_zero_hp(self, dying: _CState, killer: _CState, prev: int, dmg: int, minute: int) -> Optional[FightResult]:
        dw = dying.warrior;  kw = killer.warrior
        if self.is_monster_fight:
            dw.is_dead = True
            self._emit(f"{dw.name.upper()} collapses, the monster shows no mercy!")
            self._emit(N.death_line(dw.name, dw.gender))
            self._emit_killing_gore(kw, dw)
            self._emit(N.race_kill_line(kw.name, kw.race.name, kw.gender))
            self._emit_victory(kw.name, dw.name, blank_before=True)
            return self._make_result(kw, dw, True, minute)

        # MODIFIED: Death check comes first. A warrior who takes a blow that
        # drops them to 0 HP first faces a mortality check. Only if they survive
        # that blow do they get a chance to concede.
        if self.debug_logger:
            died, _dc = _death_check_verbose(prev, dmg, dw.max_hp, arena=self.arena)
            _overshoot    = _dc.get("overshoot", 0)
            _death_chance = _dc.get("death_chance", 0.0)
            self.debug_logger.log_death_check(dw.name, prev, dmg, _overshoot, _death_chance, died)
        else:
            died = _death_check(prev, dmg, dw.max_hp, arena=self.arena)
        if died:
            dw.is_dead = True
            self._emit(N.death_line(dw.name, dw.gender))
            self._emit_killing_gore(kw, dw)
            self._emit(N.race_kill_line(kw.name, kw.race.name, kw.gender))
            self._emit_victory(kw.name, dw.name, blank_before=True)
            return self._make_result(kw, dw, True, minute)

        # Death check passed; warrior survives the blow. Increment death saves and
        # give them a chance to concede if they want to yield.
        if dmg > 33:
            self._emit(N.crowd_gore_line("Heavy", kw.name, dw.name))
        dying.death_saves_survived += 1
        dying.hp_at_last_concede = dying.current_hp
        r = self._attempt_concede(dying, killer, minute)
        if r:
            return r

        # Survived: outer-loop concede system continues to watch this warrior
        # in case they take further damage before the fight ends.
        return None

    # =========================================================================
    # CONCEDE
    # =========================================================================

    def _attempt_concede(self, dying: _CState, killer: _CState, minute: int) -> Optional[FightResult]:
        dw = dying.warrior;  kw = killer.warrior
        self._emit(N.appeal_line(dw.name, gender=dw.gender, undead=self._undead))
        dying.concede_attempts += 1
        # Underdog crowd favor: the outmatched challenger in a bullying blood
        # challenge gets a flat +20 to their own concede rolls - the crowd
        # wants to see them live to fight another day.
        underdog_bonus = 20 if (self._crowd_zone == "underdog" and dw is self.warrior_a) else 0
        if self.debug_logger:
            granted, _cc = _concede_check_verbose(dw, dying, self.is_monster_fight, underdog_bonus=underdog_bonus, death_saves_survived=dying.death_saves_survived)
            self.debug_logger.log_concede(
                dw.name,
                _cc.get("d100", 0), _cc.get("PRE_bonus", 0),
                _cc.get("luck_half", 0), _cc.get("total", 0),
                _cc.get("threshold", 0), granted,
                _cc.get("desperation_bonus", 0),
                _cc.get("underdog_bonus", 0),
            )
        else:
            granted = _concede_check(dw, dying, self.is_monster_fight, underdog_bonus=underdog_bonus, death_saves_survived=dying.death_saves_survived)
        self._emit(N.mercy_result_line(dw.name, granted, warrior_gender=dw.gender, undead=self._undead))
        if granted:
            self._emit_victory(kw.name, dw.name, blank_before=True)
            return self._make_result(kw, dw, False, minute)
        return None

    # =========================================================================
    # FATAL INJURY CHECK
    # =========================================================================

    def _check_fatal_injury(self, minute: int = 0) -> Optional[FightResult]:
        for d, k in [(self.state_a, self.state_b), (self.state_b, self.state_a)]:
            if d.warrior.injuries.is_fatal():
                if self.debug_logger:
                    self.debug_logger.log_fatal_injury_end(d.warrior.name, d.warrior.injuries.active_injuries())

                return self._make_result(k.warrior, d.warrior, True, minute)
        return None

    # =========================================================================
    # INJURY RECOVERY (PER-MINUTE)
    # =========================================================================

    def _apply_injury_recovery(self, state: _CState):
        """Apply injury recovery at the start of each minute."""
        if state.triggered_injuries:
            to_remove = []
            for loc, lvl in state.triggered_injuries.items():
                chance = state.warrior.intelligence + state.warrior.constitution - (lvl * 2)
                if random.randint(1, 100) <= max(10, chance):
                    to_remove.append(loc)
            for loc in to_remove:
                del state.triggered_injuries[loc]
                self._emit(f"{state.warrior.name.upper()} shakes off the pain of the {loc.replace('_',' ')} injury!")

    # =========================================================================
    # TRAINING
    # =========================================================================

    def _apply_training(self, w: Warrior, opponent: Optional[Warrior] = None) -> List[str]:
        """
        Apply training. If w is alive and has INT >= 15, there is a chance
        they pick up a 4th bonus skill observed from the opponent's combat style.
        """
        w.reset_training_session()  # Reset message tracking for this training turn
        res = []
        for sk in w.trains[:3]:
            msg = w.train_skill(sk)
            if msg:  # Only add non-empty messages
                res.append(msg)

        # INT 4th train: learn a skill from opponent
        # Chance = max(3, (intelligence - 14) * 4%), triggered when INT >= 15
        if opponent and w.intelligence >= 15:
            bonus_chance = max(3, (w.intelligence - 14) * 4)
            if random.randint(1, 100) <= bonus_chance:
                # Derive what skills the opponent actually used this fight
                candidate_skills = []
                opp_strats = opponent.strategies or []
                for s in opp_strats:
                    if s.style in ("Parry", "Counterstrike"):
                        candidate_skills.append("parry")
                    if s.style in ("Strike", "Bash", "Total Kill", "Counterstrike"):
                        candidate_skills.append("initiative")
                    if s.style in ("Dodge",):
                        candidate_skills.append("dodge")
                # Always include weapon skill and basic skills as observables
                opp_wpn = (opponent.primary_weapon or "Short Sword").lower().replace(" ","_").replace("&","and")
                candidate_skills += [opp_wpn, "dodge", "parry", "initiative", "feint"]
                # Pick one and attempt training (will show "already mastered" if at max)
                random.shuffle(candidate_skills)
                for sk in candidate_skills:
                    sk_key = sk.lower().replace(" ","_")
                    if sk_key in w.skills:
                        bonus_result = w.train_skill(sk_key)
                        # Only show successful trainings with [OBSERVED] tag (must contain "trained:")
                        # Skip "no progress" messages and empty strings
                        if bonus_result and "trained:" in bonus_result.lower():
                            res.append(f"[OBSERVED] {bonus_result}")
                        break

        w.recalculate_derived()
        return res

    def _apply_training_verbose(self, w: Warrior, opponent: Optional[Warrior] = None):
        """Verbose version of _apply_training; returns (result_strings, detail_dicts)."""
        w.reset_training_session()
        res    = []
        detail = []

        for sk in w.trains[:3]:
            msg, roll, chance = w.train_skill(sk, verbose=True)
            if msg:
                res.append(msg)
            detail.append({
                "skill":   sk,
                "roll":    roll,
                "chance":  chance,
                "success": roll > 0 and roll <= chance,
                "msg":     msg,
                "source":  "train",
            })

        # INT 4th train: chance to learn a skill from opponent
        if opponent and w.intelligence >= 15:
            bonus_chance  = max(3, (w.intelligence - 14) * 4)
            trigger_roll  = random.randint(1, 100)
            if trigger_roll <= bonus_chance:
                candidate_skills = []
                for s in (opponent.strategies or []):
                    if s.style in ("Parry", "Counterstrike"):
                        candidate_skills.append("parry")
                    if s.style in ("Strike", "Bash", "Total Kill", "Counterstrike"):
                        candidate_skills.append("initiative")
                    if s.style in ("Dodge",):
                        candidate_skills.append("dodge")
                opp_wpn = _weapon_skill_key(opponent.primary_weapon or "Short Sword")
                candidate_skills += [opp_wpn, "dodge", "parry", "initiative", "feint"]
                random.shuffle(candidate_skills)
                for sk in candidate_skills:
                    sk_key = sk.lower().replace(" ", "_")
                    if sk_key in w.skills:
                        msg, roll, chance = w.train_skill(sk_key, verbose=True)
                        success = roll > 0 and roll <= chance
                        # Only show [OBSERVED] for successful trainings
                        if msg and success:
                            res.append(f"[OBSERVED] {msg}")
                        detail.append({
                            "skill":         sk_key,
                            "roll":          roll,
                            "chance":        chance,
                            "success":       success,
                            "msg":           f"[OBSERVED] {msg}" if msg and success else "",
                            "source":        "observed",
                            "trigger_roll":  trigger_roll,
                            "trigger_chance": bonus_chance,
                        })
                        break
            else:
                detail.append({
                    "skill":   "observed_learning",
                    "roll":    trigger_roll,
                    "chance":  bonus_chance,
                    "success": False,
                    "msg":     "",
                    "source":  "observed_trigger",
                })

        w.recalculate_derived()
        return res, detail

    def _apply_presence_hesitation(self):
        """
        If warrior_a has high Presence, warrior_b may hesitate at the start
        of the fight (and vice versa). The hesitation drains 15 endurance from the
        hesitating opponent; it does not skip an action.
        Presence 14 = 0%, 16 = 6%, 18 = 12%, 20 = 18%, 25 = 33%
        """
        for attacker_state, defender_state in [
            (self.state_a, self.state_b),
            (self.state_b, self.state_a),
        ]:
            chance = attacker_state.warrior.presence_hesitate_chance
            if chance > 0 and random.randint(1, 100) <= chance:
                defender_state.endurance = max(0.0, defender_state.endurance - 15)
                self._emit(N.presence_hesitation_line(
                    attacker_state.warrior.name, defender_state.warrior.name))
        # NOTE: Do not re-evaluate strategies at minute 0. All strategy evaluations,
        # including initial ones triggered by presence hesitation, must occur inside
        # _run_minute() so they appear within the minute block, not in the reserved
        # challenge-flavor space between the strategy table and "MINUTE 1".
        # The minute 1 evaluation will catch any initial switches.

    def _throw_stones(self, minute: int):
        """
        From minute 7 onward the referee intervenes to pressure whichever warrior
        is doing the least to end the fight, not necessarily the one losing.

        Activity score per warrior (higher = more aggressive / more likely to end it):
          + attacks made last minute  (primary driver)
          + HP advantage fraction     (winning = less urgent to act)
          - defensive style penalty   (Parry/Defend styles are passive)
          - high-HP-pct penalty       (winning comfortably and still stalling)

        The warrior with the LOWER activity score gets targeted.
        Tiebreak: the one with higher HP% (the one with less urgency to fight).

        - Damage: (minute - 6) * 2, but the Ref never kills, floor at 1 HP.
        - Follow-up throw if the target attacked ≤1 times last minute (~55% chance).
        """
        if self.is_monster_fight:
            return

        pct_a = self.state_a.current_hp / max(1, self.warrior_a.max_hp)
        pct_b = self.state_b.current_hp / max(1, self.warrior_b.max_hp)

        # Defensive styles that the Ref frowns on
        _passive_styles = {"Parry", "Defend"}

        def _activity_score(attacks: int, hp_pct: float, style: str) -> float:
            score = attacks                                  # raw attacks last minute
            score -= 1.5 if style in _passive_styles else 0 # passive style penalty
            score -= max(0.0, (hp_pct - 0.60)) * 3         # penalty for sitting on a big lead
            return score

        score_a = _activity_score(
            self._prev_attacks_a, pct_a,
            self.state_a.active_strategy.style if self.state_a.active_strategy else "Strike",
        )
        score_b = _activity_score(
            self._prev_attacks_b, pct_b,
            self.state_b.active_strategy.style if self.state_b.active_strategy else "Strike",
        )

        if score_a < score_b:
            target_state = self.state_a
        elif score_b < score_a:
            target_state = self.state_b
        else:
            # True tie: go after whoever has the bigger HP cushion (less urgency)
            target_state = self.state_a if pct_a >= pct_b else self.state_b

        dmg = (minute - 6) * 2
        n = target_state.warrior.name.upper()

        # Primary intervention, 20% chance the Ref grabs a weapon instead of a stone
        if random.random() < 0.20:
            action, effect = random.choice(_REF_WEAPON_EVENTS)
        else:
            action, effect = random.choice(_REF_STONE_EVENTS)

        target_state.current_hp = max(1, target_state.current_hp - dmg)
        self._emit("")
        self._emit(action.format(n=n))
        self._emit(effect.format(n=n))
        self._check_and_switch_strategies(self.state_a, self.state_b, minute)

        # Follow-up if the target was passive last minute (≤1 attacks)
        target_attacks = (
            self._prev_attacks_a if target_state is self.state_a
            else self._prev_attacks_b
        )
        if target_attacks <= 1 and random.random() < 0.30:
            action2, effect2 = random.choice(_REF_FOLLOWUP_EVENTS)
            target_state.current_hp = max(1, target_state.current_hp - dmg)
            self._emit(action2.format(n=n))
            self._emit(effect2.format(n=n))
            self._check_and_switch_strategies(self.state_a, self.state_b, minute)

    def _emit_crowd_gore(self, dmg: int, dfr, att, hp_after: int, crit: bool) -> None:
        """
        Crowd reaction to a big hit: a killing blow, a critical (devastating) hit,
        or heavy damage (same 34+ threshold as damage_line). Living arenas only.
        """
        if self._undead:
            return
        if hp_after <= 0:
            # A blow that reaches 0 HP is not necessarily a kill: the death check and
            # the concede appeal decide that in _handle_zero_hp, which emits the
            # "Killing" crowd line only when the warrior actually dies.
            return
        if crit:
            kind = "Devastating"
        elif dmg > 33:
            kind = "Heavy"
        else:
            return
        self._emit(N.crowd_gore_line(kind, att.name, dfr.name))

    def _emit_killing_gore(self, killer, dying) -> None:
        if self._undead:
            return
        self._emit(N.crowd_gore_line("Killing", killer.name, dying.name))

    def _emit_victory(self, winner_name: str, loser_name: str, blank_before: bool = False) -> None:
        """The declared-winner line. The blank line before it is skipped in the Soul Spire."""
        if blank_before and self.arena != "veteran":
            self._emit("")
        self._emit(N.victory_line(winner_name, loser_name))

    def _emit(self, line: str):
        # In the Soul Spire the arena arbiter is the Soul Keeper, not the Blood
        # Master. The mercy/surrender lines already have dedicated Soul Spire
        # pools; this catches the remaining shared lines (fight openers, the
        # victory arm-raise, judges' calls, kill reactions) so the dead arena
        # never names the Blood Master.
        if self._undead and line and "Master" in line:
            line = line.replace("Blood Master", "Soul Keeper").replace("BLOOD MASTER", "SOUL KEEPER")
        self._lines.append(line)


# ---------------------------------------------------------------------------
# CONVENIENCE
# ---------------------------------------------------------------------------

def run_fight(
    warrior_a       : Warrior,
    warrior_b       : Warrior,
    team_a_name     : str  = "Team A",
    team_b_name     : str  = "Team B",
    manager_a_name  : str  = "Manager A",
    manager_b_name  : str  = "Manager B",
    is_monster_fight: bool = False,
    fight_type      : str  = "standard",
    challenger_name : str  = None,
    debug_logger    : Optional[CombatDebugLogger] = None,
    pos_a           : int  = 1,
    pos_b           : int  = 1,
    bully_info      : Optional[dict] = None,
    scouting_info   : Optional[dict] = None,
    arena           : str  = "normal",
) -> FightResult:
    engine = CombatEngine(
        warrior_a, warrior_b,
        team_a_name, team_b_name,
        manager_a_name, manager_b_name,
        pos_a=pos_a,
        pos_b=pos_b,
        is_monster_fight=is_monster_fight,
        challenger_name=challenger_name,
        fight_type=fight_type,
        debug_logger=debug_logger,
        bully_info=bully_info,
        scouting_info=scouting_info,
        arena=arena,
    )
    result = engine.resolve_fight()
    if result.winner and result.loser:
        # Only update records for player-team warriors.
        # Monsters: always show 0-0-0.  Peasants: same, they are arena fodder.
        npc_races = {"Monster", "Peasant"}
        if result.winner.race.name not in npc_races:
            result.winner.record_result("win", killed_opponent=result.loser_died)
        if result.loser.race.name not in npc_races:
            result.loser.record_result("loss")
    return result
