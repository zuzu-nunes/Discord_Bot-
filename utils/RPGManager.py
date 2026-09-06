import random

from utils.rng import create_rng


class RPGManager:
    def __init__(self):
        self._rng = create_rng()

    def calculate_level(self, total_xp: int) -> int:
        """Standard RPG scaling curve: Level = 1 + (XP / 100)^0.5"""
        return 1 + int((total_xp / 100) ** 0.5)

    def get_combat_damage(self, base_stat: int, weapon_power: int, luck: int) -> int:
        """Calculates turn-based damage with a critical hit chance based on Luck."""
        damage = base_stat + weapon_power
        
        # Luck out of 100 determines critical strike (1.5x damage)
        if self._rng.randint(1, 100) <= luck:
            return int(damage * 1.5)
        return damage