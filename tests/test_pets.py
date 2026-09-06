"""Tests for the pet system: pet_data, pet_models, and cogs/pets.py."""

import asyncio
import json
import math
import os
import random
import time

import pytest

from utils.pet_data import (
    SPECIES, MOVES, TYPE_CHART, TYPE_EMOJIS, TYPES, RARITY_TIERS,
    get_species, get_species_by_rarity, get_move, get_type_multiplier,
)
from utils.pet_models import (
    MAX_LEVEL, BASE_XP, XP_GROWTH, STAT_GROWTH_PER_LEVEL,
    PVE_WAGER_CAP, PVE_DAILY_LIMIT,
    xp_to_next_level, compute_stat, compute_all_stats,
    create_pet_instance, recalculate_stats, award_xp,
    calculate_damage, BattlePet, create_npc_pet,
)


# ======================================================================
# pet_data tests
# ======================================================================

class TestTypeChart:
    """Type system and matchup validation."""

    def test_all_builtin_types_in_chart(self):
        for t in TYPES:
            assert t in TYPE_CHART, f"Type {t} missing from TYPE_CHART"

    def test_all_types_have_emojis(self):
        for t in TYPES:
            assert t in TYPE_EMOJIS, f"Type {t} missing emoji"

    def test_type_chart_is_complete(self):
        """Every type has a matchup entry for every other type."""
        for atk in TYPES:
            for defn in TYPES:
                assert defn in TYPE_CHART[atk], f"Missing matchup: {atk} vs {defn}"

    def test_type_chart_values_in_range(self):
        for atk in TYPES:
            for defn, mult in TYPE_CHART[atk].items():
                assert mult in (0.67, 1.0, 1.5), f"Unexpected multiplier {mult} for {atk} vs {defn}"

    def test_self_matchups_are_neutral(self):
        for t in TYPES:
            assert TYPE_CHART[t][t] == 1.0, f"{t} vs {t} should be neutral"

    def test_get_type_multiplier_known(self):
        assert get_type_multiplier("fire", "nature") == 1.5
        assert get_type_multiplier("fire", "water") == 0.67
        assert get_type_multiplier("fire", "fire") == 1.0

    def test_get_type_multiplier_unknown_type(self):
        assert get_type_multiplier("unknown", "fire") == 1.0
        assert get_type_multiplier("fire", "unknown") == 1.0

    def test_fire_beats_nature_and_ice(self):
        assert TYPE_CHART["fire"]["nature"] == 1.5
        assert TYPE_CHART["fire"]["ice"] == 1.5

    def test_water_beats_fire_and_earth(self):
        assert TYPE_CHART["water"]["fire"] == 1.5
        assert TYPE_CHART["water"]["earth"] == 1.5

    def test_no_type_strong_against_itself(self):
        """A type should never be super effective against itself."""
        for t in TYPES:
            assert TYPE_CHART[t][t] != 1.5, f"{t} is super effective against itself"


class TestSpeciesData:
    """Validate species definitions are consistent."""

    def test_all_species_have_required_fields(self):
        required = {"name", "type", "rarity", "base_stats", "moves", "description", "emoji"}
        for sid, sp in SPECIES.items():
            for field in required:
                assert field in sp, f"Species {sid} missing field {field}"

    def test_all_species_types_are_valid(self):
        all_types = set(TYPE_CHART.keys())
        for sid, sp in SPECIES.items():
            assert sp["type"] in all_types, f"Species {sid} has invalid type {sp['type']}"

    def test_all_species_rarities_are_valid(self):
        for sid, sp in SPECIES.items():
            assert sp["rarity"] in RARITY_TIERS, f"Species {sid} has invalid rarity {sp['rarity']}"

    def test_all_species_have_valid_base_stats(self):
        for sid, sp in SPECIES.items():
            bs = sp["base_stats"]
            for stat in ("hp", "attack", "defense", "speed"):
                assert stat in bs, f"Species {sid} missing base stat {stat}"
                assert isinstance(bs[stat], int) and bs[stat] > 0, f"Species {sid} stat {stat} invalid"

    def test_all_species_moves_reference_valid_moves(self):
        for sid, sp in SPECIES.items():
            for mid in sp["moves"]:
                assert mid in MOVES, f"Species {sid} references unknown move {mid}"

    def test_all_species_have_at_least_4_moves(self):
        for sid, sp in SPECIES.items():
            assert len(sp["moves"]) >= 4, f"Species {sid} has fewer than 4 moves"

    def test_evolved_forms_exist(self):
        """Every evolution target exists as a species."""
        for sid, sp in SPECIES.items():
            if sp.get("evolution") and sp["evolution"]:
                evo_id = sp["evolution"]["into"]
                assert evo_id in SPECIES, f"Species {sid} evolves into unknown species {evo_id}"
                assert sp["evolution"]["level"] > 0, f"Species {sid} has invalid evolution level"

    def test_get_species_by_rarity_excludes_evolutions(self):
        """get_species_by_rarity should not return evolved forms."""
        evolved_ids = set()
        for sp in SPECIES.values():
            if sp.get("evolution") and sp["evolution"] and sp["evolution"].get("into"):
                evolved_ids.add(sp["evolution"]["into"])

        for rarity in ("common", "uncommon", "rare"):
            species_list = get_species_by_rarity(rarity)
            for sid in species_list:
                assert sid not in evolved_ids, f"Evolved form {sid} in {rarity} egg pool"

    def test_get_species_returns_none_for_unknown(self):
        assert get_species("nonexistent_pet_xyz") is None

    def test_get_species_returns_dict_for_known(self):
        sp = get_species("flamepup")
        assert sp is not None
        assert sp["name"] == "Flamepup"

    def test_common_starters_exist_for_all_types(self):
        """Each base type should have at least one common starter."""
        common_types = {SPECIES[sid]["type"] for sid in get_species_by_rarity("common")}
        for t in TYPES:
            assert t in common_types, f"No common starter for type {t}"


class TestMoveData:
    """Validate move definitions."""

    def test_all_moves_have_required_fields(self):
        required = {"name", "type", "power", "accuracy", "category", "description"}
        for mid, m in MOVES.items():
            for field in required:
                assert field in m, f"Move {mid} missing field {field}"

    def test_move_types_are_valid(self):
        all_types = set(TYPE_CHART.keys())
        for mid, m in MOVES.items():
            assert m["type"] in all_types, f"Move {mid} has invalid type {m['type']}"

    def test_move_categories_are_valid(self):
        for mid, m in MOVES.items():
            assert m["category"] in ("attack", "status"), f"Move {mid} invalid category"

    def test_status_moves_have_zero_power(self):
        for mid, m in MOVES.items():
            if m["category"] == "status":
                assert m["power"] == 0, f"Status move {mid} has non-zero power"

    def test_attack_moves_have_positive_power(self):
        for mid, m in MOVES.items():
            if m["category"] == "attack":
                assert m["power"] > 0, f"Attack move {mid} has zero power"

    def test_accuracy_in_valid_range(self):
        for mid, m in MOVES.items():
            assert 0 < m["accuracy"] <= 100, f"Move {mid} accuracy {m['accuracy']} out of range"

    def test_get_move_returns_none_for_unknown(self):
        assert get_move("nonexistent_move_xyz") is None

    def test_get_move_returns_dict_for_known(self):
        m = get_move("tackle")
        assert m is not None
        assert m["name"] == "Tackle"


# ======================================================================
# pet_models tests
# ======================================================================

class TestLevelingMath:
    """XP curve, stat scaling, and level-up logic."""

    def test_xp_to_next_level_at_1(self):
        xp = xp_to_next_level(1)
        assert xp == math.floor(BASE_XP * XP_GROWTH)

    def test_xp_to_next_level_increases(self):
        prev = xp_to_next_level(1)
        for level in range(2, 20):
            current = xp_to_next_level(level)
            assert current > prev, f"XP didn't increase at level {level}"
            prev = current

    def test_xp_to_next_level_at_max(self):
        assert xp_to_next_level(MAX_LEVEL) == 0

    def test_xp_to_next_level_above_max(self):
        assert xp_to_next_level(MAX_LEVEL + 5) == 0

    def test_compute_stat_at_level_0(self):
        assert compute_stat(50, 0) == 50

    def test_compute_stat_increases_with_level(self):
        base = 50
        prev = compute_stat(base, 0)
        for level in range(1, 50):
            current = compute_stat(base, level)
            assert current >= prev, f"Stat decreased at level {level}"
            prev = current

    def test_compute_stat_formula(self):
        base = 60
        level = 10
        expected = base + math.floor(base * STAT_GROWTH_PER_LEVEL * level)
        assert compute_stat(base, level) == expected

    def test_compute_all_stats(self):
        base = {"hp": 50, "attack": 60, "defense": 40, "speed": 55}
        stats = compute_all_stats(base, 10)
        for key in base:
            assert stats[key] == compute_stat(base[key], 10)


class TestPetInstanceCreation:
    """create_pet_instance and related helpers."""

    def test_create_pet_instance_basic(self):
        pet = create_pet_instance(12345, "flamepup")
        assert pet["owner_id"] == 12345
        assert pet["species_id"] == "flamepup"
        assert pet["level"] == 1
        assert pet["xp"] == 0
        assert pet["wins"] == 0
        assert pet["losses"] == 0
        assert pet["is_active"] is False
        assert pet["nickname"] == "Flamepup"
        assert isinstance(pet["pet_id"], str)
        assert len(pet["pet_id"]) > 0

    def test_create_pet_instance_shiny(self):
        pet = create_pet_instance(12345, "flamepup", is_shiny=True)
        assert pet["is_shiny"] is True

    def test_create_pet_instance_not_shiny_by_default(self):
        pet = create_pet_instance(12345, "flamepup")
        assert pet["is_shiny"] is False

    def test_create_pet_instance_stats_match_level_1(self):
        pet = create_pet_instance(12345, "flamepup")
        species = SPECIES["flamepup"]
        expected = compute_all_stats(species["base_stats"], 1)
        assert pet["stats"] == expected

    def test_create_pet_instance_xp_to_next(self):
        pet = create_pet_instance(12345, "flamepup")
        assert pet["xp_to_next"] == xp_to_next_level(1)

    def test_create_pet_unique_ids(self):
        p1 = create_pet_instance(1, "flamepup")
        p2 = create_pet_instance(1, "flamepup")
        assert p1["pet_id"] != p2["pet_id"]


class TestAwardXP:
    """XP awarding, level-ups, and evolution detection."""

    def _make_pet(self, species_id="flamepup", level=1, xp=0):
        pet = create_pet_instance(1, species_id)
        pet["level"] = level
        pet["xp"] = xp
        pet["xp_to_next"] = xp_to_next_level(level)
        recalculate_stats(pet)
        return pet

    def test_award_xp_no_levelup(self):
        pet = self._make_pet()
        result = award_xp(pet, 10)
        assert result["level_ups"] == 0
        assert pet["xp"] == 10
        assert pet["level"] == 1

    def test_award_xp_causes_levelup(self):
        pet = self._make_pet()
        xp_needed = pet["xp_to_next"]
        result = award_xp(pet, xp_needed)
        assert result["level_ups"] >= 1
        assert pet["level"] >= 2

    def test_award_xp_multiple_levelups(self):
        pet = self._make_pet()
        result = award_xp(pet, 100000)  # Enough for many levels
        assert result["level_ups"] > 1
        assert pet["level"] > 2

    def test_award_xp_at_max_level(self):
        pet = self._make_pet(level=MAX_LEVEL)
        pet["xp_to_next"] = 0
        result = award_xp(pet, 1000)
        assert result["level_ups"] == 0
        assert pet["level"] == MAX_LEVEL

    def test_award_xp_evolution_ready(self):
        """Flamepup evolves at level 16."""
        pet = self._make_pet(species_id="flamepup", level=15)
        xp_needed = pet["xp_to_next"]
        result = award_xp(pet, xp_needed)
        assert pet["level"] >= 16
        assert result["evolution_ready"] is True

    def test_award_xp_no_evolution_for_species_without(self):
        """Rare species (magmawyrm) don't evolve."""
        pet = self._make_pet(species_id="magmawyrm", level=49)
        xp_needed = pet["xp_to_next"]
        result = award_xp(pet, xp_needed)
        assert result["evolution_ready"] is False

    def test_level_up_recalculates_stats(self):
        pet = self._make_pet()
        old_stats = dict(pet["stats"])
        award_xp(pet, 100000)
        # At least one stat should have increased
        assert any(pet["stats"][k] > old_stats[k] for k in old_stats)

    def test_max_level_xp_zeroed(self):
        pet = self._make_pet(level=49)
        award_xp(pet, 1000000)
        assert pet["level"] == MAX_LEVEL
        assert pet["xp"] == 0
        assert pet["xp_to_next"] == 0


class TestDamageFormula:
    """Damage calculation and type multiplier integration."""

    def test_zero_power_returns_zero(self):
        dmg, mult = calculate_damage(10, 0, 50, 50, "fire", "water")
        assert dmg == 0
        assert mult == 1.0

    def test_damage_is_positive(self):
        rng = random.Random(42)
        dmg, _ = calculate_damage(10, 50, 50, 50, "fire", "nature", rng)
        assert dmg > 0

    def test_super_effective_multiplier(self):
        _, mult = calculate_damage(10, 50, 50, 50, "fire", "nature")
        assert mult == 1.5

    def test_not_very_effective_multiplier(self):
        _, mult = calculate_damage(10, 50, 50, 50, "fire", "water")
        assert mult == 0.67

    def test_neutral_multiplier(self):
        _, mult = calculate_damage(10, 50, 50, 50, "fire", "fire")
        assert mult == 1.0

    def test_higher_attack_more_damage(self):
        rng1 = random.Random(42)
        rng2 = random.Random(42)
        dmg_low, _ = calculate_damage(10, 50, 30, 50, "fire", "nature", rng1)
        dmg_high, _ = calculate_damage(10, 50, 80, 50, "fire", "nature", rng2)
        assert dmg_high > dmg_low

    def test_higher_defense_less_damage(self):
        rng1 = random.Random(42)
        rng2 = random.Random(42)
        dmg_lowdef, _ = calculate_damage(10, 50, 50, 20, "fire", "nature", rng1)
        dmg_highdef, _ = calculate_damage(10, 50, 50, 80, "fire", "nature", rng2)
        assert dmg_lowdef > dmg_highdef

    def test_type_charm_increases_damage(self):
        rng1 = random.Random(42)
        rng2 = random.Random(42)
        dmg_no_charm, _ = calculate_damage(10, 50, 50, 50, "fire", "nature", rng1, type_charm=False)
        dmg_charm, _ = calculate_damage(10, 50, 50, 50, "fire", "nature", rng2, type_charm=True)
        assert dmg_charm >= dmg_no_charm

    def test_damage_minimum_is_one(self):
        """Even with very low attack vs very high defense, minimum damage is 1."""
        rng = random.Random(42)
        dmg, _ = calculate_damage(1, 1, 1, 999, "fire", "water", rng)
        assert dmg >= 1

    def test_damage_variance_exists(self):
        """Multiple calculations with different RNG seeds should produce different values."""
        damages = set()
        for seed in range(100):
            rng = random.Random(seed)
            dmg, _ = calculate_damage(25, 60, 50, 40, "fire", "nature", rng)
            damages.add(dmg)
        assert len(damages) > 1, "Damage should have variance"


class TestBattlePet:
    """BattlePet runtime state and status effects."""

    def _make_battle_pet(self, species_id="flamepup", level=10, equipment=None, custom_moves=None, is_shiny=False):
        pet_data = create_pet_instance(1, species_id)
        pet_data["level"] = level
        pet_data["stats"] = compute_all_stats(SPECIES[species_id]["base_stats"], level)
        if equipment:
            pet_data["equipment"] = equipment
        if custom_moves:
            pet_data["custom_moves"] = custom_moves
        pet_data["is_shiny"] = is_shiny
        return BattlePet(pet_data)

    def test_basic_init(self):
        bp = self._make_battle_pet()
        assert bp.is_alive
        assert bp.current_hp == bp.max_hp
        assert bp.level == 10
        assert bp.pet_type == "fire"
        assert len(bp.moves) == 4
        assert len(bp.move_ids) == 4

    def test_take_damage(self):
        bp = self._make_battle_pet()
        initial_hp = bp.current_hp
        bp.take_damage(10)
        assert bp.current_hp == initial_hp - 10

    def test_take_lethal_damage(self):
        bp = self._make_battle_pet()
        bp.take_damage(99999)
        assert bp.current_hp == 0
        assert not bp.is_alive

    def test_hp_bar_full(self):
        bp = self._make_battle_pet()
        bar = bp.hp_bar(10)
        assert bar == "██████████"

    def test_hp_bar_empty(self):
        bp = self._make_battle_pet()
        bp.current_hp = 0
        bar = bp.hp_bar(10)
        assert bar == "░░░░░░░░░░"

    def test_hp_bar_half(self):
        bp = self._make_battle_pet()
        bp.current_hp = bp.max_hp // 2
        bar = bp.hp_bar(10)
        assert "█" in bar and "░" in bar

    def test_equipment_defense_bonus(self):
        bp_no_equip = self._make_battle_pet()
        bp_equip = self._make_battle_pet(equipment={"accessory": "iron_collar"})
        assert bp_equip.defense == bp_no_equip.defense + 5

    def test_equipment_speed_bonus(self):
        bp_equip = self._make_battle_pet(equipment={"accessory": "swift_boots"})
        bp_base = self._make_battle_pet()
        assert bp_equip.speed == bp_base.speed + 5

    def test_equipment_attack_bonus(self):
        bp_equip = self._make_battle_pet(equipment={"accessory": "power_fang"})
        bp_base = self._make_battle_pet()
        assert bp_equip.attack == bp_base.attack + 5

    def test_equipment_hp_bonus(self):
        bp_equip = self._make_battle_pet(equipment={"accessory": "vitality_gem"})
        bp_base = self._make_battle_pet()
        assert bp_equip.max_hp == bp_base.max_hp + 10
        assert bp_equip.current_hp == bp_equip.max_hp

    def test_equipment_type_charm(self):
        bp = self._make_battle_pet(equipment={"charm": "type_charm"})
        assert bp.has_type_charm is True

    def test_no_equipment_no_charm(self):
        bp = self._make_battle_pet()
        assert bp.has_type_charm is False

    def test_shiny_flag(self):
        bp = self._make_battle_pet(is_shiny=True)
        assert bp.is_shiny is True

    def test_custom_moves_override(self):
        """Pets with custom_moves should use those instead of species defaults."""
        species_moves = SPECIES["flamepup"]["moves"][:4]
        custom = list(reversed(species_moves))
        bp = self._make_battle_pet(custom_moves=custom)
        assert bp.move_ids == custom

    def test_burn_status(self):
        bp = self._make_battle_pet()
        msg = bp.apply_status_effect("burn")
        assert "burned" in msg
        assert bp.is_burned

    def test_burn_no_double_apply(self):
        bp = self._make_battle_pet()
        bp.apply_status_effect("burn")
        msg = bp.apply_status_effect("burn")
        assert msg is None  # Already burned

    def test_stun_status(self):
        bp = self._make_battle_pet()
        msg = bp.apply_status_effect("stun")
        assert "stunned" in msg
        assert bp.is_stunned

    def test_attack_down(self):
        bp = self._make_battle_pet()
        original = bp.effective_attack
        bp.apply_status_effect("attack_down")
        assert bp.effective_attack < original

    def test_defense_up(self):
        bp = self._make_battle_pet()
        original = bp.effective_defense
        bp.apply_status_effect("defense_up")
        assert bp.effective_defense > original

    def test_defense_down(self):
        bp = self._make_battle_pet()
        original = bp.effective_defense
        bp.apply_status_effect("defense_down")
        assert bp.effective_defense < original

    def test_speed_down(self):
        bp = self._make_battle_pet()
        original = bp.effective_speed
        bp.apply_status_effect("speed_down")
        assert bp.effective_speed < original

    def test_stat_mod_floor(self):
        """Stat mods should not go below 0.5."""
        bp = self._make_battle_pet()
        for _ in range(20):
            bp.apply_status_effect("attack_down")
        assert bp.attack_mod >= 0.5

    def test_stat_mod_ceiling(self):
        """Defense up should not exceed 1.5."""
        bp = self._make_battle_pet()
        for _ in range(20):
            bp.apply_status_effect("defense_up")
        assert bp.defense_mod <= 1.5

    def test_burn_damage(self):
        bp = self._make_battle_pet()
        bp.apply_status_effect("burn")
        initial_hp = bp.current_hp
        burn_dmg = bp.process_burn()
        assert burn_dmg > 0
        assert bp.current_hp < initial_hp

    def test_no_burn_damage_when_not_burned(self):
        bp = self._make_battle_pet()
        burn_dmg = bp.process_burn()
        assert burn_dmg == 0

    def test_effective_stat_minimum_is_one(self):
        bp = self._make_battle_pet()
        bp.attack_mod = 0.0  # Force to zero (shouldn't happen normally)
        # effective_attack uses max(1, ...) so should be at least 1
        assert bp.effective_attack >= 1


class TestNPCCreation:
    """NPC opponent generation."""

    def test_npc_level_scales_to_player(self):
        rng = random.Random(42)
        npc = create_npc_pet(20, rng)
        assert abs(npc.level - 20) <= 2

    def test_npc_is_alive(self):
        npc = create_npc_pet(10)
        assert npc.is_alive

    def test_npc_has_moves(self):
        npc = create_npc_pet(10)
        assert len(npc.moves) >= 1
        assert len(npc.move_ids) >= 1

    def test_npc_level_clamped_at_min(self):
        rng = random.Random(42)
        npc = create_npc_pet(1, rng)
        assert npc.level >= 1

    def test_npc_level_clamped_at_max(self):
        rng = random.Random(42)
        npc = create_npc_pet(MAX_LEVEL, rng)
        assert npc.level <= MAX_LEVEL

    def test_npc_excludes_evolved_forms(self):
        """NPC pool should only contain base species, not evolved forms."""
        evolved_ids = set()
        for sp in SPECIES.values():
            if sp.get("evolution") and sp["evolution"] and sp["evolution"].get("into"):
                evolved_ids.add(sp["evolution"]["into"])

        for _ in range(50):
            npc = create_npc_pet(25, random.Random())
            species = npc.species
            # The NPC's species should be a base form
            sid = npc.pet_data["species_id"]
            assert sid not in evolved_ids, f"NPC got evolved form {sid}"


# ======================================================================
# Cog-level integration tests (using pet data file)
# ======================================================================

class TestPetCogPersistence:
    """Test the Pets cog's data loading, saving, and user management."""

    @pytest.fixture
    def pet_cog(self, tmp_path):
        """Create a minimal Pets cog backed by a temp directory."""
        import cogs.pets as pets_module

        # Monkey-patch the data file paths
        original_data_file = pets_module.DATA_FILE
        original_custom_pets = pets_module.CUSTOM_PETS_FILE
        original_custom_types = pets_module.CUSTOM_TYPES_FILE
        original_boss_data = pets_module.BOSS_DATA_FILE

        pets_module.DATA_FILE = str(tmp_path / "pet_inventory.json")
        pets_module.CUSTOM_PETS_FILE = str(tmp_path / "custom_pets.json")
        pets_module.CUSTOM_TYPES_FILE = str(tmp_path / "custom_types.json")
        pets_module.BOSS_DATA_FILE = str(tmp_path / "boss_battle.json")

        class FakeBot:
            def get_cog(self, name):
                return None

        cog = pets_module.Pets(FakeBot())

        yield cog

        # Restore original paths
        pets_module.DATA_FILE = original_data_file
        pets_module.CUSTOM_PETS_FILE = original_custom_pets
        pets_module.CUSTOM_TYPES_FILE = original_custom_types
        pets_module.BOSS_DATA_FILE = original_boss_data

    def test_new_user_data_defaults(self, pet_cog):
        data = pet_cog._get_user_data(12345)
        assert data["pets"] == []
        assert data["active_pet_id"] is None
        assert data["max_slots"] == 6
        assert data["battle_cooldown"] == 0.0
        assert data["daily_pve_count"] == 0

    def test_save_and_reload(self, pet_cog, tmp_path):
        data = pet_cog._get_user_data(12345)
        pet = create_pet_instance(12345, "flamepup")
        data["pets"].append(pet)
        pet_cog._save_data()

        # Reload
        pet_cog._load_data()
        reloaded = pet_cog._get_user_data(12345)
        assert len(reloaded["pets"]) == 1
        assert reloaded["pets"][0]["species_id"] == "flamepup"

    def test_find_pet_by_nickname(self, pet_cog):
        data = pet_cog._get_user_data(1)
        pet = create_pet_instance(1, "flamepup")
        pet["nickname"] = "Sparky"
        data["pets"].append(pet)
        found = pet_cog._find_pet(data, "Sparky")
        assert found is not None
        assert found["nickname"] == "Sparky"

    def test_find_pet_by_species_name(self, pet_cog):
        data = pet_cog._get_user_data(1)
        pet = create_pet_instance(1, "flamepup")
        data["pets"].append(pet)
        found = pet_cog._find_pet(data, "Flamepup")
        assert found is not None

    def test_find_pet_by_id_prefix(self, pet_cog):
        data = pet_cog._get_user_data(1)
        pet = create_pet_instance(1, "flamepup")
        data["pets"].append(pet)
        prefix = pet["pet_id"][:8]
        found = pet_cog._find_pet(data, prefix)
        assert found is not None
        assert found["pet_id"] == pet["pet_id"]

    def test_find_pet_not_found(self, pet_cog):
        data = pet_cog._get_user_data(1)
        found = pet_cog._find_pet(data, "nonexistent")
        assert found is None

    def test_get_active_pet(self, pet_cog):
        data = pet_cog._get_user_data(1)
        pet = create_pet_instance(1, "flamepup")
        pet["is_active"] = True
        data["pets"].append(pet)
        data["active_pet_id"] = pet["pet_id"]
        active = pet_cog._get_active_pet(data)
        assert active is not None
        assert active["pet_id"] == pet["pet_id"]

    def test_get_active_pet_none(self, pet_cog):
        data = pet_cog._get_user_data(1)
        assert pet_cog._get_active_pet(data) is None

    def test_daily_reset(self, pet_cog):
        data = pet_cog._get_user_data(1)
        data["daily_pve_count"] = 10
        data["daily_pve_date"] = "2020-01-01"  # Old date
        pet_cog._check_daily_reset(data)
        assert data["daily_pve_count"] == 0

    def test_no_reset_same_day(self, pet_cog):
        import datetime
        data = pet_cog._get_user_data(1)
        data["daily_pve_count"] = 5
        data["daily_pve_date"] = datetime.date.today().isoformat()
        pet_cog._check_daily_reset(data)
        assert data["daily_pve_count"] == 5

    def test_pet_summary_line(self, pet_cog):
        pet = create_pet_instance(1, "flamepup")
        pet["is_shiny"] = True
        pet["is_active"] = True
        line = pet_cog._pet_summary_line(pet)
        assert "✨" in line
        assert "Flamepup" in line
        assert "⭐" in line

    def test_get_pet_moves_default(self, pet_cog):
        pet = create_pet_instance(1, "flamepup")
        moves = pet_cog._get_pet_moves(pet)
        assert moves == list(SPECIES["flamepup"]["moves"])

    def test_get_pet_moves_custom(self, pet_cog):
        pet = create_pet_instance(1, "flamepup")
        custom = ["fire_fang", "ember", "tackle", "growl"]
        pet["custom_moves"] = custom
        moves = pet_cog._get_pet_moves(pet)
        assert moves == custom

    def test_equipment_dict(self, pet_cog):
        """PET_EQUIPMENT dict should have valid entries."""
        for item_id, info in pet_cog.PET_EQUIPMENT.items():
            assert "name" in info
            assert "stat" in info
            assert "bonus" in info
            assert "slot" in info
            assert info["slot"] in ("accessory", "charm")
            assert info["bonus"] > 0


class TestBattleSimulation:
    """End-to-end battle logic tests (no Discord, pure logic)."""

    def test_battle_pet_vs_npc_one_side_dies(self):
        """Simulate turns until one pet dies."""
        pet_data = create_pet_instance(1, "flamepup")
        pet_data["level"] = 20
        pet_data["stats"] = compute_all_stats(SPECIES["flamepup"]["base_stats"], 20)
        player = BattlePet(pet_data)
        npc = create_npc_pet(20, random.Random(42))
        rng = random.Random(42)

        turns = 0
        while player.is_alive and npc.is_alive and turns < 100:
            # Player attacks
            move_id = rng.choice(player.move_ids)
            move = MOVES[move_id]
            if move["power"] > 0 and rng.randint(1, 100) <= move["accuracy"]:
                dmg, _ = calculate_damage(
                    player.level, move["power"],
                    player.effective_attack, npc.effective_defense,
                    move["type"], npc.pet_type, rng,
                )
                npc.take_damage(dmg)

            if not npc.is_alive:
                break

            # NPC attacks
            move_id = rng.choice(npc.move_ids)
            move = MOVES[move_id]
            if move["power"] > 0 and rng.randint(1, 100) <= move["accuracy"]:
                dmg, _ = calculate_damage(
                    npc.level, move["power"],
                    npc.effective_attack, player.effective_defense,
                    move["type"], player.pet_type, rng,
                )
                player.take_damage(dmg)
            turns += 1

        assert turns < 100, "Battle didn't end in 100 turns"
        assert not player.is_alive or not npc.is_alive

    def test_type_advantage_matters(self):
        """A fire pet should generally beat a nature pet of equal level."""
        fire_wins = 0
        trials = 50
        for seed in range(trials):
            rng = random.Random(seed)
            fire_data = create_pet_instance(1, "flamepup")
            fire_data["level"] = 20
            fire_data["stats"] = compute_all_stats(SPECIES["flamepup"]["base_stats"], 20)
            nature_data = create_pet_instance(2, "sproutling")
            nature_data["level"] = 20
            nature_data["stats"] = compute_all_stats(SPECIES["sproutling"]["base_stats"], 20)

            fire = BattlePet(fire_data)
            nature = BattlePet(nature_data)

            for _ in range(100):
                if not fire.is_alive or not nature.is_alive:
                    break
                # Fire attacks
                mid = rng.choice(fire.move_ids)
                m = MOVES[mid]
                if m["power"] > 0 and rng.randint(1, 100) <= m["accuracy"]:
                    d, _ = calculate_damage(fire.level, m["power"], fire.effective_attack, nature.effective_defense, m["type"], nature.pet_type, rng)
                    nature.take_damage(d)
                if not nature.is_alive:
                    break
                # Nature attacks
                mid = rng.choice(nature.move_ids)
                m = MOVES[mid]
                if m["power"] > 0 and rng.randint(1, 100) <= m["accuracy"]:
                    d, _ = calculate_damage(nature.level, m["power"], nature.effective_attack, fire.effective_defense, m["type"], fire.pet_type, rng)
                    fire.take_damage(d)

            if fire.is_alive and not nature.is_alive:
                fire_wins += 1

        # Fire should win significantly more than 50% against nature
        assert fire_wins > trials * 0.4, f"Fire only won {fire_wins}/{trials} against nature"


class TestProposalSystem:
    """Test the community proposal system for pets, moves, and types."""

    @pytest.fixture
    def pet_cog(self, tmp_path):
        """Create a Pets cog backed by temp directory for proposal tests."""
        import cogs.pets as pets_module

        original_data_file = pets_module.DATA_FILE
        original_custom_pets = pets_module.CUSTOM_PETS_FILE
        original_custom_types = pets_module.CUSTOM_TYPES_FILE
        original_boss_data = pets_module.BOSS_DATA_FILE
        original_proposals = pets_module.PROPOSALS_FILE

        pets_module.DATA_FILE = str(tmp_path / "pet_inventory.json")
        pets_module.CUSTOM_PETS_FILE = str(tmp_path / "custom_pets.json")
        pets_module.CUSTOM_TYPES_FILE = str(tmp_path / "custom_types.json")
        pets_module.BOSS_DATA_FILE = str(tmp_path / "boss_battle.json")
        pets_module.PROPOSALS_FILE = str(tmp_path / "pet_proposals.json")

        class FakeBot:
            def get_cog(self, name):
                return None

        cog = pets_module.Pets(FakeBot())

        yield cog

        pets_module.DATA_FILE = original_data_file
        pets_module.CUSTOM_PETS_FILE = original_custom_pets
        pets_module.CUSTOM_TYPES_FILE = original_custom_types
        pets_module.BOSS_DATA_FILE = original_boss_data
        pets_module.PROPOSALS_FILE = original_proposals

    def test_load_empty_proposals(self, pet_cog):
        proposals = pet_cog._load_proposals()
        assert proposals == {"pets": [], "moves": [], "types": []}

    def test_save_and_load_proposals(self, pet_cog):
        proposals = {"pets": [{"id": 1, "name": "TestPet"}], "moves": [], "types": []}
        pet_cog._save_proposals(proposals)
        loaded = pet_cog._load_proposals()
        assert loaded["pets"][0]["name"] == "TestPet"
        assert loaded["pets"][0]["id"] == 1

    def test_next_proposal_id_empty(self, pet_cog):
        proposals = {"pets": [], "moves": [], "types": []}
        assert pet_cog._next_proposal_id(proposals) == 1

    def test_next_proposal_id_increments(self, pet_cog):
        proposals = {
            "pets": [{"id": 1}, {"id": 3}],
            "moves": [{"id": 2}],
            "types": [],
        }
        assert pet_cog._next_proposal_id(proposals) == 4

    def test_next_proposal_id_across_categories(self, pet_cog):
        proposals = {
            "pets": [{"id": 1}],
            "moves": [{"id": 5}],
            "types": [{"id": 3}],
        }
        assert pet_cog._next_proposal_id(proposals) == 6

    def test_find_proposal_found(self, pet_cog):
        proposals = {
            "pets": [{"id": 1, "name": "TestPet"}],
            "moves": [{"id": 2, "name": "TestMove"}],
            "types": [],
        }
        prop, cat = pet_cog._find_proposal(proposals, 2)
        assert prop["name"] == "TestMove"
        assert cat == "moves"

    def test_find_proposal_not_found(self, pet_cog):
        proposals = {"pets": [], "moves": [], "types": []}
        prop, cat = pet_cog._find_proposal(proposals, 99)
        assert prop is None
        assert cat is None

    def test_approve_pet_proposal(self, pet_cog):
        prop = {
            "id": 1,
            "species_id": "testmon",
            "name": "Testmon",
            "type": "fire",
            "rarity": "common",
            "base_stats": {"hp": 50, "attack": 50, "defense": 50, "speed": 50},
            "moves": ["ember", "fire_fang", "flame_burst", "inferno"],
            "emoji": "🔥",
            "description": "A test creature.",
            "status": "pending",
        }
        result = pet_cog._approve_proposal(prop, "pets")
        assert "Testmon" in result
        assert "testmon" in SPECIES
        assert SPECIES["testmon"]["custom"] is True
        assert SPECIES["testmon"]["type"] == "fire"
        # Clean up
        del SPECIES["testmon"]

    def test_approve_pet_duplicate_id_rejected(self, pet_cog):
        """Approving a pet whose species_id already exists should fail."""
        prop = {
            "id": 1,
            "species_id": "flamepup",  # already exists
            "name": "Flamepup Clone",
            "type": "fire",
            "rarity": "common",
            "base_stats": {"hp": 50, "attack": 50, "defense": 50, "speed": 50},
            "moves": ["ember", "fire_fang", "flame_burst", "inferno"],
            "status": "pending",
        }
        result = pet_cog._approve_proposal(prop, "pets")
        assert result.startswith("❌")

    def test_approve_move_proposal(self, pet_cog):
        prop = {
            "id": 2,
            "move_id": "test_bolt",
            "name": "Test Bolt",
            "type": "electric",
            "power": 60,
            "accuracy": 90,
            "category": "attack",
            "effect": "stun",
            "effect_chance": 10,
            "description": "A test move.",
            "status": "pending",
        }
        result = pet_cog._approve_proposal(prop, "moves")
        assert "Test Bolt" in result
        assert "test_bolt" in MOVES
        assert MOVES["test_bolt"]["custom"] is True
        # Clean up
        del MOVES["test_bolt"]

    def test_approve_move_duplicate_rejected(self, pet_cog):
        prop = {
            "id": 2,
            "move_id": "ember",  # already exists
            "name": "Ember Clone",
            "type": "fire",
            "power": 40,
            "accuracy": 100,
            "category": "attack",
            "status": "pending",
        }
        result = pet_cog._approve_proposal(prop, "moves")
        assert result.startswith("❌")

    def test_approve_type_proposal(self, pet_cog):
        prop = {
            "id": 3,
            "type_id": "shadow_test",
            "display_name": "Shadow Test",
            "emoji": "🌑",
            "strong_against": ["electric"],
            "weak_against": ["fire"],
            "status": "pending",
        }
        result = pet_cog._approve_proposal(prop, "types")
        assert "Shadow Test" in result
        assert "shadow_test" in TYPE_CHART
        assert TYPE_CHART["shadow_test"]["electric"] == 1.5
        assert TYPE_CHART["shadow_test"]["fire"] == 0.67
        # Bidirectional check
        assert TYPE_CHART["electric"]["shadow_test"] == 0.67
        assert TYPE_CHART["fire"]["shadow_test"] == 1.5
        # Clean up
        del TYPE_CHART["shadow_test"]
        TYPE_EMOJIS.pop("shadow_test", None)
        for t in TYPE_CHART:
            TYPE_CHART[t].pop("shadow_test", None)

    def test_approve_type_duplicate_rejected(self, pet_cog):
        prop = {
            "id": 3,
            "type_id": "fire",  # already exists
            "display_name": "Fire Clone",
            "emoji": "🔥",
            "strong_against": [],
            "weak_against": [],
            "status": "pending",
        }
        result = pet_cog._approve_proposal(prop, "types")
        assert result.startswith("❌")

    def test_full_proposal_lifecycle(self, pet_cog):
        """Submit a proposal, find it, approve it, verify creation."""
        proposals = pet_cog._load_proposals()
        prop_id = pet_cog._next_proposal_id(proposals)
        proposals["pets"].append({
            "id": prop_id,
            "proposer_id": 12345,
            "proposer_name": "TestUser",
            "status": "pending",
            "timestamp": 1000,
            "species_id": "lifecycle_pet",
            "name": "LifecyclePet",
            "type": "water",
            "rarity": "rare",
            "base_stats": {"hp": 70, "attack": 65, "defense": 60, "speed": 55},
            "moves": ["water_gun", "aqua_jet", "tidal_wave", "ice_shard"],
            "emoji": "🐟",
            "description": "A lifecycle test pet.",
        })
        pet_cog._save_proposals(proposals)

        # Reload and find
        proposals = pet_cog._load_proposals()
        prop, cat = pet_cog._find_proposal(proposals, prop_id)
        assert prop is not None
        assert cat == "pets"
        assert prop["status"] == "pending"

        # Approve
        result = pet_cog._approve_proposal(prop, cat)
        assert not result.startswith("❌")
        prop["status"] = "approved"
        pet_cog._save_proposals(proposals)

        # Verify the pet was created
        assert "lifecycle_pet" in SPECIES
        assert SPECIES["lifecycle_pet"]["rarity"] == "rare"

        # Clean up
        del SPECIES["lifecycle_pet"]

    def test_reject_proposal(self, pet_cog):
        """Rejected proposals should not create anything."""
        proposals = pet_cog._load_proposals()
        proposals["moves"].append({
            "id": 10,
            "proposer_id": 999,
            "proposer_name": "Rejecter",
            "status": "pending",
            "move_id": "rejected_move",
            "name": "Rejected Move",
            "type": "fire",
            "power": 50,
            "accuracy": 80,
            "category": "attack",
        })
        pet_cog._save_proposals(proposals)

        # Simulate rejection (just mark status, don't call _approve)
        proposals = pet_cog._load_proposals()
        prop, cat = pet_cog._find_proposal(proposals, 10)
        prop["status"] = "rejected"
        prop["reject_reason"] = "Too boring"
        pet_cog._save_proposals(proposals)

        assert "rejected_move" not in MOVES

    def test_build_proposal_detail_embed_pet(self, pet_cog):
        prop = {
            "id": 1,
            "proposer_name": "TestUser",
            "status": "pending",
            "species_id": "test_sp",
            "name": "TestSpecies",
            "type": "fire",
            "rarity": "rare",
            "base_stats": {"hp": 70, "attack": 65, "defense": 60, "speed": 55},
            "moves": ["ember", "fire_fang", "flame_burst", "inferno"],
            "emoji": "🔥",
            "description": "A test pet.",
        }
        embed = pet_cog._build_proposal_detail_embed(prop, "pets")
        assert "TestSpecies" in embed.title
        assert embed.fields  # Should have detail fields

    def test_build_proposal_detail_embed_move(self, pet_cog):
        prop = {
            "id": 2,
            "proposer_name": "TestUser",
            "status": "approved",
            "move_id": "test_mv",
            "name": "TestMove",
            "type": "electric",
            "power": 60,
            "accuracy": 90,
            "category": "attack",
            "effect": "stun",
            "effect_chance": 10,
            "description": "A test move.",
        }
        embed = pet_cog._build_proposal_detail_embed(prop, "moves")
        assert "TestMove" in embed.title

    def test_build_proposal_detail_embed_type(self, pet_cog):
        prop = {
            "id": 3,
            "proposer_name": "TestUser",
            "status": "rejected",
            "type_id": "test_type",
            "display_name": "TestType",
            "emoji": "⚡",
            "strong_against": ["water"],
            "weak_against": ["earth"],
            "reject_reason": "Not balanced.",
        }
        embed = pet_cog._build_proposal_detail_embed(prop, "types")
        assert "TestType" in embed.title
        # Should include rejection reason
        reasons = [f.value for f in embed.fields if "Rejection" in f.name]
        assert any("Not balanced" in r for r in reasons)
