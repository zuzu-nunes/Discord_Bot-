"""Tests for the Activity pet battle simulator (utils/pet_battle_sim.py)."""

from utils.pet_battle_sim import simulate


class FixedRng:
    def randint(self, a, b):
        return 0

    def choice(self, seq):
        return seq[0]


def pet(species_id, hp, attack, defense, speed, name):
    return {"species_id": species_id, "nickname": name, "stats": {"hp": hp, "attack": attack, "defense": defense, "speed": speed}}


def test_stronger_pet_wins():
    strong = pet("flamepup", 60, 90, 50, 60, "Strong")
    weak = pet("bubblefish", 40, 30, 30, 40, "Weak")
    res = simulate(strong, weak, rng=FixedRng())
    assert res["winner"] == "a"
    assert res["log"]  # produced a turn log
    assert res["a_name"] == "Strong"


def test_battle_terminates_and_reports_winner():
    a = pet("flamepup", 50, 50, 50, 55, "A")
    b = pet("bubblefish", 50, 50, 50, 45, "B")
    res = simulate(a, b, rng=FixedRng())
    assert res["winner"] in ("a", "b")
    assert len(res["log"]) <= 50
