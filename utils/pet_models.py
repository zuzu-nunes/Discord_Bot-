# utils/pet_models.py
# Pet instance model, stat calculations, leveling math, and damage formula.

import math
import random
import uuid
import time

from utils.pet_data import SPECIES, MOVES, get_type_multiplier, TYPE_EMOJIS

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_LEVEL = 50
BASE_XP = 100
XP_GROWTH = 1.15
STAT_GROWTH_PER_LEVEL = 0.03  # +3% of base stat per level

# PvE rewards
PVE_WIN_XP_RANGE = (30, 60)
PVE_LOSS_XP = 10
PVE_WIN_BUCKS_BASE = 200
PVE_WIN_BUCKS_PER_LEVEL = 15  # scales with opponent level
PVE_WAGER_CAP = 50_000
PVE_DAILY_LIMIT = 10

# Status effect modifiers
STATUS_STAT_MODIFIER = 0.8  # 20% reduction when debuffed

# Tamagotchi care system
CARE_COOLDOWN_SECONDS = 86_400      # 24 hours between each care action
HUNGER_DECAY_PER_HOUR   = 3.0      # 0 after ~33h of no feeding
HAPPINESS_DECAY_PER_HOUR = 1.5     # 0 after ~67h of no play
HYGIENE_DECAY_PER_HOUR  = 0.5      # 0 after ~200h (~8 days) of no grooming
ENERGY_DECAY_PER_HOUR   = 2.0      # 0 after ~50h of no walking
CARE_WELLOVED_THRESHOLD = 70        # all stats ≥ this → "well-loved" XP bonus
CARE_BONUS_XP_PERCENT   = 10       # % XP bonus when well-loved
CARE_TOY_COOLDOWN_SECONDS = 21_600  # 6 hours between toy mini-game sessions


# ---------------------------------------------------------------------------
# Leveling helpers
# ---------------------------------------------------------------------------

def xp_to_next_level(level: int) -> int:
    if level >= MAX_LEVEL:
        return 0
    return math.floor(BASE_XP * (XP_GROWTH ** level))


def compute_stat(base: int, level: int) -> int:
    return base + math.floor(base * STAT_GROWTH_PER_LEVEL * level)


def compute_all_stats(base_stats: dict, level: int) -> dict:
    return {k: compute_stat(v, level) for k, v in base_stats.items()}


# ---------------------------------------------------------------------------
# Pet instance creation
# ---------------------------------------------------------------------------

def create_pet_instance(owner_id: int, species_id: str, is_shiny: bool = False) -> dict:
    species = SPECIES[species_id]
    level = 1
    stats = compute_all_stats(species["base_stats"], level)
    return {
        "pet_id": str(uuid.uuid4()),
        "owner_id": owner_id,
        "species_id": species_id,
        "nickname": species["name"],
        "level": level,
        "xp": 0,
        "xp_to_next": xp_to_next_level(level),
        "stats": stats,
        "wins": 0,
        "losses": 0,
        "is_active": False,
        "acquired_at": time.time(),
        "is_shiny": is_shiny,
        # Tamagotchi care timestamps — initialized to now so pet starts fully cared for
        "care_fed_at":     time.time(),
        "care_walked_at":  time.time(),
        "care_played_at":  time.time(),
        "care_groomed_at": time.time(),
        "care_toy_at":     0.0,          # 0 = never played with toy (always ready)
    }


def recalculate_stats(pet: dict) -> None:
    """Recalculate stats from species base stats and current level."""
    species = SPECIES.get(pet["species_id"])
    if species:
        pet["stats"] = compute_all_stats(species["base_stats"], pet["level"])


# ---------------------------------------------------------------------------
# Tamagotchi care helpers
# ---------------------------------------------------------------------------

def get_care_stats(pet: dict) -> dict:
    """Return current hunger/happiness/hygiene/energy for a pet (each 0-100).

    Stats decay from 100 over time since the last care action.
    Pets without care timestamps (old saves) start at full stats.
    """
    now = time.time()

    def _stat(key: str, decay: float) -> int:
        elapsed_hours = (now - pet.get(key, now)) / 3600
        return max(0, min(100, round(100 - elapsed_hours * decay)))

    return {
        "hunger":    _stat("care_fed_at",     HUNGER_DECAY_PER_HOUR),
        "happiness": _stat("care_played_at",  HAPPINESS_DECAY_PER_HOUR),
        "hygiene":   _stat("care_groomed_at", HYGIENE_DECAY_PER_HOUR),
        "energy":    _stat("care_walked_at",  ENERGY_DECAY_PER_HOUR),
    }


def care_bonus_xp_percent(pet: dict) -> int:
    """Return the XP bonus % if all care stats meet the well-loved threshold, else 0."""
    stats = get_care_stats(pet)
    if all(v >= CARE_WELLOVED_THRESHOLD for v in stats.values()):
        return CARE_BONUS_XP_PERCENT
    return 0


def apply_toy_boost(pet: dict, happiness_boost: int) -> int:
    """Boost the pet's happiness by adjusting the play timestamp.

    Instead of setting happiness to 100%, this adds `happiness_boost` points
    to the current happiness by moving care_played_at backwards in time to the
    point that would yield (current + boost)% happiness.  Returns new happiness.
    """
    current = get_care_stats(pet)["happiness"]
    new_happiness = min(100, current + happiness_boost)
    # Invert the decay formula: elapsed = (100 - happiness) / rate
    elapsed_hours = (100 - new_happiness) / HAPPINESS_DECAY_PER_HOUR
    pet["care_played_at"] = time.time() - (elapsed_hours * 3600)
    return new_happiness


def award_xp(pet: dict, xp_amount: int) -> dict:
    """Award XP, handle level-ups. Returns info dict with level_ups and evolution_ready."""
    if pet["level"] >= MAX_LEVEL:
        return {"level_ups": 0, "evolution_ready": False}

    pet["xp"] += xp_amount
    level_ups = 0

    while pet["xp"] >= pet["xp_to_next"] and pet["level"] < MAX_LEVEL:
        pet["xp"] -= pet["xp_to_next"]
        pet["level"] += 1
        level_ups += 1
        pet["xp_to_next"] = xp_to_next_level(pet["level"])

    if pet["level"] >= MAX_LEVEL:
        pet["xp"] = 0
        pet["xp_to_next"] = 0

    recalculate_stats(pet)

    # Check evolution eligibility
    species = SPECIES.get(pet["species_id"])
    evolution_ready = False
    if species and species.get("evolution"):
        evo = species["evolution"]
        if pet["level"] >= evo["level"]:
            evolution_ready = True

    return {"level_ups": level_ups, "evolution_ready": evolution_ready}


# ---------------------------------------------------------------------------
# Damage formula
# ---------------------------------------------------------------------------

def calculate_damage(
    attacker_level: int,
    move_power: int,
    attacker_attack: int,
    defender_defense: int,
    move_type: str,
    defender_type: str,
    rng: random.Random | None = None,
    type_charm: bool = False,
) -> tuple[int, float]:
    """Calculate damage. Returns (damage, type_multiplier)."""
    if move_power == 0:
        return 0, 1.0

    rng = rng or random.Random()
    type_mult = get_type_multiplier(move_type, defender_type)
    charm_mult = 1.10 if type_charm else 1.0
    variance = rng.uniform(0.85, 1.0)

    raw = ((2 * attacker_level / 5 + 2) * move_power * (attacker_attack / max(defender_defense, 1))) / 50 + 2
    damage = max(1, math.floor(raw * type_mult * charm_mult * variance))
    return damage, type_mult


# ---------------------------------------------------------------------------
# Battle state
# ---------------------------------------------------------------------------

class BattlePet:
    """Runtime battle state for a pet. Wraps the persistent pet dict."""

    def __init__(self, pet_data: dict):
        self.pet_data = pet_data
        species = SPECIES[pet_data["species_id"]]
        self.species = species
        self.name = pet_data.get("nickname") or species["name"]
        self.level = pet_data["level"]
        self.pet_type = species["type"]
        # Apply base stats + equipment bonuses
        equipment = pet_data.get("equipment", {})
        self.has_type_charm = False
        hp_bonus = atk_bonus = def_bonus = spd_bonus = 0
        for slot, item_id in equipment.items():
            if item_id == "iron_collar":
                def_bonus += 5
            elif item_id == "swift_boots":
                spd_bonus += 5
            elif item_id == "power_fang":
                atk_bonus += 5
            elif item_id == "vitality_gem":
                hp_bonus += 10
            elif item_id == "type_charm":
                self.has_type_charm = True
        self.max_hp = pet_data["stats"]["hp"] + hp_bonus
        self.current_hp = self.max_hp
        self.attack = pet_data["stats"]["attack"] + atk_bonus
        self.defense = pet_data["stats"]["defense"] + def_bonus
        self.speed = pet_data["stats"]["speed"] + spd_bonus
        self.is_shiny = pet_data.get("is_shiny", False)
        # Pick the first 4 moves — respect custom_moves if the pet has them
        move_source = pet_data.get("custom_moves") or species["moves"]
        available_moves = move_source[:4]
        self.moves = [MOVES[m] for m in available_moves if m in MOVES]
        self.move_ids = [m for m in available_moves if m in MOVES]
        # Status modifiers (temporary, battle-only)
        self.attack_mod = 1.0
        self.defense_mod = 1.0
        self.speed_mod = 1.0
        self.is_burned = False
        self.is_stunned = False

    @property
    def is_alive(self) -> bool:
        return self.current_hp > 0

    @property
    def effective_attack(self) -> int:
        return max(1, math.floor(self.attack * self.attack_mod))

    @property
    def effective_defense(self) -> int:
        return max(1, math.floor(self.defense * self.defense_mod))

    @property
    def effective_speed(self) -> int:
        return max(1, math.floor(self.speed * self.speed_mod))

    def take_damage(self, amount: int) -> int:
        actual = min(amount, self.current_hp)
        self.current_hp = max(0, self.current_hp - amount)
        return actual

    def apply_status_effect(self, effect: str) -> str | None:
        """Apply a status effect. Returns a description or None."""
        if effect == "burn" and not self.is_burned:
            self.is_burned = True
            return f"{self.name} was burned!"
        elif effect == "stun":
            self.is_stunned = True
            return f"{self.name} was stunned!"
        elif effect == "attack_down":
            self.attack_mod = max(0.5, self.attack_mod - 0.15)
            return f"{self.name}'s attack fell!"
        elif effect == "defense_down":
            self.defense_mod = max(0.5, self.defense_mod - 0.15)
            return f"{self.name}'s defense fell!"
        elif effect == "defense_up":
            self.defense_mod = min(1.5, self.defense_mod + 0.15)
            return f"{self.name}'s defense rose!"
        elif effect == "speed_down":
            self.speed_mod = max(0.5, self.speed_mod - 0.15)
            return f"{self.name}'s speed fell!"
        return None

    def process_burn(self) -> int:
        """Process burn damage at end of turn. Returns damage dealt."""
        if self.is_burned:
            burn_dmg = max(1, self.max_hp // 16)
            self.take_damage(burn_dmg)
            return burn_dmg
        return 0

    def hp_bar(self, width: int = 16) -> str:
        ratio = self.current_hp / max(self.max_hp, 1)
        filled = round(ratio * width)
        return "█" * filled + "░" * (width - filled)


def create_npc_pet(player_level: int, rng: random.Random | None = None) -> BattlePet:
    """Create a random NPC opponent pet scaled to the player's level."""
    rng = rng or random.Random()
    # Pick a random species (prefer base forms, not evolutions)
    evolved_ids = set()
    for sp in SPECIES.values():
        if sp.get("evolution") and sp["evolution"].get("into"):
            evolved_ids.add(sp["evolution"]["into"])
    base_species = [sid for sid in SPECIES if sid not in evolved_ids]
    species_id = rng.choice(base_species)
    species = SPECIES[species_id]

    # Scale NPC level to player level ± 2
    npc_level = max(1, min(MAX_LEVEL, player_level + rng.randint(-2, 2)))
    stats = compute_all_stats(species["base_stats"], npc_level)

    npc_data = {
        "pet_id": "npc",
        "owner_id": 0,
        "species_id": species_id,
        "nickname": species["name"],
        "level": npc_level,
        "xp": 0,
        "xp_to_next": 0,
        "stats": stats,
        "wins": 0,
        "losses": 0,
        "is_active": False,
        "acquired_at": 0,
        "is_shiny": False,
    }
    return BattlePet(npc_data)
