"""Self-contained auto-battle simulator for the Discord Activity pets screen.

Reuses the species/type data (SPECIES, type chart) but runs a simplified
auto-resolved battle (no status effects) so it can be driven over a stateless
HTTP call. Deterministic given an rng. Returns a turn log + winner.
"""

from __future__ import annotations

import random

from utils.pet_data import SPECIES, get_type_multiplier


def _info(pet: dict) -> dict:
    sp = SPECIES.get(pet["species_id"], {})
    return {
        "name": pet.get("nickname") or sp.get("name", "???"),
        "type": sp.get("type", "normal"),
        "emoji": sp.get("emoji", "🐾"),
        "moves": sp.get("moves", ["tackle"]),
    }


def simulate(pet_a: dict, pet_b: dict, rng: random.Random | None = None) -> dict:
    r = rng or random
    a, b = dict(pet_a["stats"]), dict(pet_b["stats"])
    a_hp, b_hp = a["hp"], b["hp"]
    ia, ib = _info(pet_a), _info(pet_b)
    log: list[dict] = []

    a_first = a["speed"] >= b["speed"]
    turn = 0
    while a_hp > 0 and b_hp > 0 and turn < 50:
        a_attacking = (turn % 2 == 0) == a_first
        atk, dfn = (a, b) if a_attacking else (b, a)
        ainfo, dinfo = (ia, ib) if a_attacking else (ib, ia)
        move = r.choice(ainfo["moves"])
        mult = get_type_multiplier(ainfo["type"], dinfo["type"])
        dmg = max(1, int(atk["attack"] * mult - dfn["defense"] * 0.35) + r.randint(-3, 3))
        if a_attacking:
            b_hp -= dmg
        else:
            a_hp -= dmg
        log.append({
            "side": "a" if a_attacking else "b",
            "attacker": ainfo["name"], "move": move.replace("_", " "),
            "dmg": dmg, "mult": mult,
            "a_hp": max(0, a_hp), "b_hp": max(0, b_hp),
        })
        turn += 1

    if b_hp <= 0 and a_hp > 0:
        winner = "a"
    elif a_hp <= 0 and b_hp > 0:
        winner = "b"
    else:  # turn cap reached — higher remaining HP wins
        winner = "a" if a_hp >= b_hp else "b"
    return {"winner": winner, "log": log, "a_name": ia["name"], "b_name": ib["name"], "a_emoji": ia["emoji"], "b_emoji": ib["emoji"]}
