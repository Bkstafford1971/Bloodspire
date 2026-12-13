# =============================================================================
# races.py - BLOODSPIRE Race Definitions
# =============================================================================
# Contains all 10 playable races and 2 NPC races with their modifiers.
#
# DESIGN PHILOSOPHY (Zero-Sum):
#   - Median warrior (all stats = 12) is true baseline
#   - Every bonus has a proportional penalty
#   - Luck (1-30) is universal and naturally amplifies strengths/weaknesses
#   - No "super race" - all are viable but require different playstyles
# =============================================================================

import math
from dataclasses import dataclass, field
from typing import List, Optional


# ---------------------------------------------------------------------------
# RACIAL MODIFIER DATACLASS
# ---------------------------------------------------------------------------

@dataclass
# NOTE ON FLAGS: some boolean flags below are decorative. The combat/armor code identifies a few
# races BY NAME (Dwarf, Lizardfolk, Elf, Half-Elf, Halfling, Tabaxi, Half-Orc) rather than by flag.
# Where a flag is marked 'NOT READ' or 'AND race.name', adding the flag to a new race is not enough:
# the name check in combat.py / armor.py / weapons.py must also be extended.
class RacialModifiers:
    """
    Numeric combat modifiers applied to a warrior based on race.
    These are applied at combat time, not baked into base stats,
    so the raw stat values always reflect the warrior's true attributes.
    """

    # --- Hit Points ---
    hp_bonus: int = 0           # Flat bonus/penalty to max HP

    # --- Damage ---
    damage_bonus: int = 0       # Flat bonus to damage dealt per hit
    damage_penalty: int = 0     # Flat penalty to damage dealt per hit

    # --- Attack Rate & Initiative ---
    # Stored as a modifier to "actions per minute" on a 0-100 internal scale.
    # APPROX: Each point ≈ roughly 0.1 attacks/minute at base dex.
    attack_rate_bonus: int = 0
    attack_rate_penalty: int = 0
    initiative_bonus: int = 0   # Bonus to initiative rolls (new)
    
    # --- Attributes ---
    strength_penalty: int = 0   # Flat penalty to STR (for races that are physically weak)

    # --- Defense ---
    dodge_bonus: int = 0
    dodge_penalty: int = 0
    parry_bonus: int = 0
    parry_penalty: int = 0

    # --- Attribute-Driven Scaling Tiers (DEX-based penalty reduction for Half-Orc) ---
    # Maps DEX threshold -> penalty reduction. Applied only when attribute >= threshold.
    # Example: {15: -3, 18: -2} means "at DEX 15+, reduce penalty by 3; at DEX 18+, by 2"
    dex_attack_rate_tiers: dict = field(default_factory=dict)
    dex_initiative_tiers: dict = field(default_factory=dict)
    dex_dodge_tiers: dict = field(default_factory=dict)
    dex_parry_tiers: dict = field(default_factory=dict)

    # --- Special Flags (True/False abilities) ---
    armor_capacity_bonus: bool = False   # Dwarf: can carry heavier armor than STR alone allows. NOTE: NOT READ by the engine; combat.py checks race.name == "Dwarf" instead
    shield_bonus: bool = False           # Dwarf: extra bonus when a shield is equipped
    dual_weapon_bonus: bool = False      # Elf: bonus when both hands hold weapons. NOTE: engine requires this flag AND race.name == "Elf"
    martial_combat_bonus: bool = False   # Halfling: extra MC effectiveness
    trains_stats_faster: bool = False    # Human/Gnome: +7 flat to skill and attribute training chance (not a percentage)
    fewer_perms: bool = False            # Human: lower permanent injury chance
    bigger_weapons_bonus: bool = False   # Half-Elf: counts as 1 STR higher for weapon weight reqs. NOTE: engine requires this flag AND race.name == "Half-Elf"
    
    # --- New Race Abilities ---
    thrown_mastery: bool = False         # Goblin: Opportunity Throw gets +10 attack and +4 damage (also on scavenged throws)
    scavenger: bool = False              # Goblin: high chance to notice and pick up dropped weapons
    heavy_weapon_penalty: bool = False   # Goblin & Tabaxi: suffer penalties for weight 4.0+ or two-handed
    counterstrike_mastery: bool = False  # Gnome: strong bonus on successful parries + ripostes
    tactician_edge: bool = False         # Gnome: better vs aggressive opponents, worse vs methodical
    natural_armor: bool = False          # Lizardfolk: scales = Scale armor protection, layering rules. NOTE: NOT READ by the engine; armor.py uses _NATURAL_ARMOR_RACES = {"Lizardfolk"} (by name)
    natural_weapon_bonus: bool = False   # Lizardfolk: +3 damage with Martial Combat / claws / tail
    acrobatic_advantage: bool = False    # Tabaxi: high resist to knockdowns, acrobatic maneuvers on good rolls
    frenzy_ability: bool = False         # Tabaxi: +3 attack rate burst once per fight for 3-4 actions
    spear_exception: bool = False        # Tabaxi: spears exempt from heavy weapon penalty
    relentless: bool = False             # Lizardfolk: cold-blooded stamina - 15% lower endurance burn, softer exhaustion attack penalty (read by combat.py)
    wounded_fury: bool = False           # Lizardfolk: at or below 50% HP, +2 attack and +2 damage (read by combat.py)
    adaptable_fighter: bool = False      # Human: +2 attack and +2 defense per full minute fought, capped at +6 (read by combat.py)
    underdogs_grit: bool = False         # Human: +4 dodge and parry while their HP is below the foe's (read by combat.py)
    bloodrage: bool = False              # Half-Orc: +1 damage per 10% of max HP lost, capped at +8 (read by combat.py)
    brute_force: bool = False            # Half-Orc: hits ignore 2 points of the foe's armor defense (read by combat.py)
    dirty_fighter: bool = False          # Goblin: +6 attack and +4 damage against foes below 50% HP (read by combat.py)
    cornered_rat: bool = False           # Goblin: +6 dodge while at or below 50% HP (read by combat.py)
    weapon_savant: bool = False          # Half-Elf: +4 attack with a preferred weapon (read by combat.py)
    dual_heritage: bool = False          # Half-Elf: full Elf dual-wield damage and parry bonus with two finesse weapons (read by combat.py)

    # --- Flavor / Soft Mechanics ---
    preferred_weapons: List[str] = field(default_factory=list)
    weak_weapons: List[str] = field(default_factory=list)
    favored_opponents: str = ""
    disfavored_opponents: str = ""


# ---------------------------------------------------------------------------
# RACE DATACLASS
# ---------------------------------------------------------------------------

@dataclass
class Race:
    """Defines a single race in BLOODSPIRE."""

    name: str
    is_playable: bool
    description: str
    modifiers: RacialModifiers

    # Physical baselines at average SIZE (12-13), male.
    # Female gets ~97% height, ~90% weight (guide mentions cosmetic differences).
    base_height_in: int    # inches
    base_weight_lbs: int   # pounds

    # Favored/weak enemy races - deliberately None here so discovery is gameplay.
    # The guide says: "discovering this is part of the fun for a new player."
    favored_enemy_race: Optional[str] = None
    weak_against_race: Optional[str] = None

    def calculate_max_hp(self, strength: int, constitution: int, size: int) -> int:
        """
        Calculates the maximum hit points for a warrior of this race.
        Formula: ceil((SIZ + STR + CON * 2.5) * 1.8) + racial_hp_bonus.
        """
        base_hp = math.ceil((size + strength + (constitution * 2.5)) * 1.8)
        return base_hp + self.modifiers.hp_bonus


# ---------------------------------------------------------------------------
# ALL RACE DEFINITIONS
# ---------------------------------------------------------------------------

RACES: dict[str, Race] = {

    # =========================================================================
    "Human": Race(
        name="Human",
        is_playable=True,
        description=(
            "The adaptable everyman. No extreme strengths or weaknesses, "
            "but supremely adaptable. Humans train attributes more easily "
            "and suffer fewer permanent injuries. In a fight they learn their "
            "opponent as it goes on, and fight harder when behind."
        ),
        base_height_in=67,    # 5'7" male SIZE-12 midpoint (range 5'2"–6'4")
        base_weight_lbs=165,
        modifiers=RacialModifiers(
            trains_stats_faster=True,   # +7 flat to the training success chance (skills and attributes; cap 90)
            fewer_perms=True,           # -20% permanent injury chance
            adaptable_fighter=True,     # Balance round 2026-12-13
            underdogs_grit=True,        # Balance round 2026-12-13
            damage_bonus=1,             # New combat edge (balance round 2026-11)
            dodge_bonus=3,              # New combat edge (balance round 2026-11)
            parry_bonus=3,              # New combat edge (balance round 2026-11)
            preferred_weapons=[],
            favored_opponents="All races - Humans fight well against everyone.",
            disfavored_opponents="None in particular.",
        ),
    ),

    # =========================================================================
    "Half-Orc": Race(
        name="Half-Orc",
        is_playable=True,
        description=(
            "Pure brute force. Devastating damage and high durability, "
            "but slow, clumsy, and easy to outmaneuver. DEX investment unlocks penalties. "
            "The more hurt they are the harder they hit, and their blows punch through armor."
        ),
        base_height_in=75,    # 6'3" male SIZE-12 midpoint (range 5'5"–7'6")
        base_weight_lbs=259,
        modifiers=RacialModifiers(
            damage_bonus=5,              # Significant offensive advantage (reduced from 8)
            bloodrage=True,              # Balance round 2026-12-13
            brute_force=True,            # Balance round 2026-12-13
            hp_bonus=6,                  # Very tough
            attack_rate_penalty=0,       # No penalty (heavy weapons already slow them down)
            initiative_bonus=-2,         # Reduced from -3
            dodge_penalty=3,             # Harsh baseline (DEX scaling reduces this)
            parry_penalty=2,             # Reduced from 3 (parry penalty from large weapons)
            # DEX-based penalty reduction/bonus tiers
            # DEX < 15: full harsh penalties (struggling)
            # DEX 15-17: moderate reduction (competitive baseline)
            # DEX 18-21: full removal (strong without bonuses)
            # DEX 22+: actual bonuses (dominating in speed archetype)
            dex_attack_rate_tiers={15: 3, 18: 4, 22: 5},       # DEX 15->-1, 18->0, 22->+2
            dex_initiative_tiers={15: 1, 18: 3, 22: 4},        # DEX 15->-2, 18->0, 22->+2
            dex_dodge_tiers={15: 2, 18: 3, 22: 5},             # DEX 15->-1, 18->0, 22->+2
            dex_parry_tiers={15: 2, 18: 2, 22: 4},             # DEX 15->0, 18->0, 22->+2
            preferred_weapons=[
                "War Flail", "Great Axe", "Great Sword", "War Hammer",
                "Battle Flail", "Halberd", "Great Pick", "Tower Shield",
            ],
            favored_opponents="Very small opponents.",
            disfavored_opponents="Quick warriors with thrusting weapons and good dodge.",
        ),
    ),

    # =========================================================================
    "Halfling": Race(
        name="Halfling",
        is_playable=True,
        description=(
            "Infuriatingly hard to hit. Extremely fast and mobile, "
            "but extremely fragile with very light damage output."
        ),
        base_height_in=46,    # 3'10" male SIZE-12 midpoint (range 3'1"–5'1")
        base_weight_lbs=49,
        modifiers=RacialModifiers(
            dodge_bonus=7,               # Hardest to hit in the game
            initiative_bonus=16,         # Converted from 4 APM: 4 APM * 4 = +16 initiative
            attack_rate_bonus=4,         # Matches "extremely fast" theme; lighter than Goblin (5)
            martial_combat_bonus=True,
            parry_penalty=3,             # Reduced from 5 (balance round 2026-11)
            damage_bonus=1,              # New (balance round 2026-11)
            hp_bonus=0,                  # Raised from -3 (balance round 2026-11)
            preferred_weapons=[
                "Short Sword", "Stiletto", "Hatchet", "Quarterstaff",
                "Javelin", "Bladed Flail", "Hammer",
            ],
            weak_weapons=[
                "Maul", "Great Axe", "Great Sword", "Halberd",
                "Battle Flail", "Ball & Chain",
            ],
            favored_opponents="Most opponents - Halflings are balanced offensively and defensively.",
            disfavored_opponents="Warriors who specifically fight small opponents well (e.g. Dwarves).",
        ),
    ),

    # =========================================================================
    "Dwarf": Race(
        name="Dwarf",
        is_playable=True,
        description=(
            "The ultimate tank. Absorbs massive punishment and parries "
            "masterfully, but very slow and poor at dodging."
        ),
        base_height_in=50,    # 4'2" male SIZE-12 midpoint (range 3'6"–5'2")
        base_weight_lbs=195,  # Dense - notably heavier than height implies
        modifiers=RacialModifiers(
            hp_bonus=8,                  # Reduced from 12 for balance
            damage_bonus=2,              # Reduced from 3 (balance round 2026-11)
            parry_bonus=3,               # Reduced from 6
            armor_capacity_bonus=True,
            shield_bonus=True,
            attack_rate_penalty=2,       # Reduced from 3
            dodge_penalty=4,             # Very poor dodge
            preferred_weapons=[
                "Battle Axe", "Hand Axe", "Great Axe", "Morningstar",
                "War Hammer", "Boar Spear", "Target Shield", "Net", "Trident",
            ],
            weak_weapons=["Halberd", "Pole Axe"],
            favored_opponents="Very small and very large opponents - Dwarves have something to prove against both.",
            disfavored_opponents="Mid-sized opponents with average stats.",
        ),
    ),

    # =========================================================================
    "Half-Elf": Race(
        name="Half-Elf",
        is_playable=True,
        description=(
            "Versatile and capable. Slight edge in weapon handling "
            "with no major weaknesses or strengths. Skilled with their favored weapons, "
            "and able to wield two finesse weapons with an Elf's grace."
        ),
        base_height_in=64,    # 5'4" male SIZE-12 midpoint (range 5'0"–6'0")
        base_weight_lbs=144,
        modifiers=RacialModifiers(
            bigger_weapons_bonus=True,   # Can use slightly heavier weapons
            weapon_savant=True,          # Balance round 2026-12-13
            dual_heritage=True,          # Balance round 2026-12-13
            attack_rate_bonus=2,         # Raised from 1 (balance round 2026-11)
            initiative_bonus=4,          # 2026-11-25: attack-rate 2 converted to initiative (half the Halfling x4 rate)
            dodge_bonus=4,               # Raised from 2 (balance round 2026-11)
            parry_bonus=3,               # New (balance round 2026-11)
            damage_bonus=4,              # Raised from 1 (balance round 2026-11)
            preferred_weapons=[
                "Pole Axe", "Bastard Sword", "Long Sword", "Scimitar",
                "Battle Flail", "Scythe", "Javelin", "Broadsword",
            ],
            weak_weapons=[],
            favored_opponents="Average, mid-tier opponents.",
            disfavored_opponents=(
                "Warriors who can take and dish out a lot of damage - "
                "Half-Elves share this weakness with most non-tanks."
            ),
        ),
    ),

    # =========================================================================
    "Elf": Race(
        name="Elf",
        is_playable=True,
        description=(
            "Elusive speed demons. Masters of dual-wielding and evasion, "
            "but extremely fragile."
        ),
        base_height_in=62,    # 5'2" male SIZE-12 midpoint (range 4'8"–5'11")
        base_weight_lbs=129,
        modifiers=RacialModifiers(
            dodge_bonus=4,               # Reduced from 5 (balance round 2026-11)
            parry_bonus=5,
            attack_rate_bonus=5,
            initiative_bonus=10,         # 2026-11-25: attack-rate 5 converted to initiative (half the Halfling x4 rate)
            dual_weapon_bonus=True,
            hp_bonus=-4,
            preferred_weapons=[
                "Dagger", "Short Sword", "Scimitar", "Scythe", "Flail",
                "Javelin", "Stiletto", "Epee",
            ],
            favored_opponents="Light and medium opponents - small, fast weapons struggle vs heavy armor.",
            disfavored_opponents="Large, powerful opponents who can't be taken out with small weapons.",
        ),
    ),

    # =========================================================================
    "Goblin": Race(
        name="Goblin",
        is_playable=True,
        description=(
            "Tiny dirty fighters. Extremely fast and tricky with thrown weapons, "
            "surprisingly tough for their size and hard-hitting, but physically weak: "
            "heavy weapons and armor are a poor fit. They finish wounded foes without mercy "
            "and scramble hardest when cornered."
        ),
        base_height_in=42,    # 3'6" male - tiny
        base_weight_lbs=48,
        modifiers=RacialModifiers(
            attack_rate_bonus=7,         # Raised from 5 (balance round 2026-11)
            initiative_bonus=5,
            dodge_bonus=7,               # Raised from 4 (balance round 2026-11)
            damage_penalty=0,            # Was 2 (balance round 2026-11)
            damage_bonus=4,              # New (balance round 2026-11)
            hp_bonus=8,                  # Raised from -4 (balance round 2026-11)
            strength_penalty=2,          # Reduced from 4 (balance round 2026-11)
            thrown_mastery=True,
            scavenger=True,
            heavy_weapon_penalty=True,
            dirty_fighter=True,          # Balance round 2026-12-13
            cornered_rat=True,           # Balance round 2026-12-13
            preferred_weapons=[
                "Dagger", "Stiletto", "Short Sword", "Hatchet", "Javelin",
                "Throwing Knife", "Blowgun", "Shortbow",
            ],
            weak_weapons=[
                "Great Axe", "Great Sword", "Halberd", "Battle Flail",
                "Great Pick", "War Flail", "Morning Star", "Maul",
            ],
            favored_opponents="Slow, heavily armored opponents - Goblins can dart in and out.",
            disfavored_opponents="Other fast, evasive opponents. One solid hit usually ends them.",
        ),
    ),

    # =========================================================================
    "Gnome": Race(
        name="Gnome",
        is_playable=True,
        description=(
            "Small, surprisingly tough tacticians. Excel at counterstrikes "
            "and turning aggression against opponents."
        ),
        base_height_in=40,    # 3'4" male - smallest playable race
        base_weight_lbs=85,
        modifiers=RacialModifiers(
            hp_bonus=5,                  # Reduced from 6 (balance round 2026-11)
            trains_stats_faster=True,
            parry_bonus=4,               # Reduced from 5 (balance round 2026-11)
            counterstrike_mastery=True,
            tactician_edge=True,
            damage_penalty=2,            # Reduced from 3
            attack_rate_penalty=1,       # Reduced from 2
            dodge_bonus=2,               # Added for balance
            preferred_weapons=[
                "Short Sword", "Long Sword", "Epee", "Bastard Sword",
                "Hammer", "Mace", "Morningstar", "War Hammer",
            ],
            weak_weapons=[
                "Great Axe", "Battle Axe", "Halberd", "Great Pick",
                "Boar Spear", "Pole Axe", "Pike",
            ],
            favored_opponents="Aggressive warriors with high activity styles - Gnomes punish overcommitment.",
            disfavored_opponents="Methodical, patient fighters with low activity and careful tactics.",
        ),
    ),

    # =========================================================================
    "Lizardfolk": Race(
        name="Lizardfolk",
        is_playable=True,
        description=(
            "Savage reptilian predators. Tough, relentless, with natural "
            "armor and weapons, but cold-blooded and slower to accelerate. "
            "They tire slowly and grow more dangerous when wounded."
        ),
        base_height_in=72,    # 6'0" male - larger than humans, muscular
        base_weight_lbs=240,  # Muscular / dense
        modifiers=RacialModifiers(
            hp_bonus=6,                  # Reduced from 9
            natural_weapon_bonus=True,   # +3 with Martial Combat / claws
            martial_combat_bonus=True,
            natural_armor=True,
            relentless=True,             # Balance round 2026-12-13
            wounded_fury=True,           # Balance round 2026-12-13
            dodge_bonus=2,
            attack_rate_penalty=1,       # Reduced from 3
            preferred_weapons=[
                "Open Hand", "Dagger", "Stiletto", "Short Sword", "Hatchet",
                "Hammer", "Mace", "Quarterstaff",
            ],
            weak_weapons=[
                "Epee", "Rapier", "Long Sword",  # Not suited to their heavy fighting style
            ],
            favored_opponents="Most opponents - Lizardfolk are well-rounded tanks.",
            disfavored_opponents="None in particular, but heavy armor restricts their natural strengths.",
        ),
    ),

    # =========================================================================
    "Tabaxi": Race(
        name="Tabaxi",
        is_playable=True,
        description=(
            "Lightning-quick acrobatic felines. Best evasion in the game, "
            "but fragile and tire quickly in long fights."
        ),
        base_height_in=58,    # 4'10" male - slightly shorter than average human with feline build
        base_weight_lbs=115,  # Light and lean
        modifiers=RacialModifiers(
            dodge_bonus=7,               # Best pure evasion
            initiative_bonus=5,
            attack_rate_bonus=4,         # Fast and nimble: +4 APM bonus
            acrobatic_advantage=True,
            frenzy_ability=True,
            spear_exception=True,
            hp_bonus=-4,
            heavy_weapon_penalty=True,
            preferred_weapons=[
                "Dagger", "Short Sword", "Scimitar", "Epee", "Stiletto",
                "Hatchet", "Javelin", "Scythe", "Spear",
            ],
            weak_weapons=[
                "Great Axe", "Great Sword", "Halberd", "Maul", "Battle Flail",
                "War Flail", "Ball & Chain", "Great Pick",
            ],
            favored_opponents="Most opponents - Tabaxi are hard to hit and difficult to pin down.",
            disfavored_opponents="Heavy hitters and endurance grinders (Dwarf, Lizardfolk, Half-Orc).",
        ),
    ),

    # =========================================================================
    # NPC RACES - Not player-selectable
    # =========================================================================

    "Monster": Race(
        name="Monster",
        is_playable=False,
        description=(
            "Hideous creatures controlled by the game. Fighting a Monster is "
            "essentially a death sentence. Less than a dozen warriors in Pit history "
            "have survived - those few were absorbed into the Monster team."
        ),
        base_height_in=90,    # Enormous - can reach 9'+ at max SIZE
        base_weight_lbs=405,
        modifiers=RacialModifiers(
            # Monsters are intentionally overpowered - these are large fixed bonuses.
            hp_bonus=50,
            damage_bonus=10,
            attack_rate_bonus=5,
            parry_bonus=3,
            dodge_bonus=3,
        ),
    ),

    "Peasant": Race(
        name="Peasant",
        is_playable=False,
        description=(
            "Arena fillers. Peasants are scaled dynamically to the warrior they face "
            "by the matchmaking system. Named individuals: Klud the Bell-Ringer, "
            "Sally Strumpet, Peter the Poet, Fiona Fishwife, Beggar Barleycorn, "
            "Stu the Gravedigger, Gypsy Jezebel, Perceval the Prophet, "
            "Madman Muttermuck, Roger the Shrubber. Never truly eliminated."
        ),
        base_height_in=67,    # Human proportions
        base_weight_lbs=165,
        modifiers=RacialModifiers(),  # All zeros - Peasants are scaled in matchmaking
    ),
}


# ---------------------------------------------------------------------------
# HELPER FUNCTIONS
# ---------------------------------------------------------------------------

def get_race(name: str) -> Race:
    """
    Retrieve a Race by name (case-insensitive).
    Raises ValueError if the name is not found.
    """
    for key, race in RACES.items():
        if key.lower() == name.lower():
            return race
    valid = ", ".join(RACES.keys())
    raise ValueError(f"Unknown race: '{name}'. Valid options: {valid}")


def list_playable_races() -> List[str]:
    """Return names of all player-selectable races."""
    return [name for name, race in RACES.items() if race.is_playable]


def list_all_races() -> List[str]:
    """Return names of all races including NPC races."""
    return list(RACES.keys())