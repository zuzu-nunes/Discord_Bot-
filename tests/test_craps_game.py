"""Tests for utils/craps_game.py — single-roll multi-bet craps."""

from __future__ import annotations

import random

from utils import craps_game


class FixedDice:
    """random.Random stand-in whose randint returns queued dice values."""

    def __init__(self, values):
        self._values = list(values)
        self._i = 0

    def randint(self, a, b):
        v = self._values[self._i % len(self._values)]
        self._i += 1
        return v


def test_validate_bets():
    assert craps_game.validate_bets({})["ok"] is False
    assert craps_game.validate_bets({"nope": 100})["ok"] is False
    assert craps_game.validate_bets({"under": -5})["ok"] is False  # all empty after filter
    v = craps_game.validate_bets({"under": 100, "over": 0, "seven": 50})
    assert v["ok"] is True
    assert v["bets"] == {"under": 100, "seven": 50}  # zero spot dropped
    assert v["total"] == 150


def test_over_under_seven_parity_payouts():
    # Roll a 5 (2+3): under wins 2x, over loses, seven loses.
    r = craps_game.play({"under": 100, "over": 100, "seven": 100}, rng=FixedDice([2, 3]))
    res = {x["type"]: x for x in r["results"]}
    assert r["total"] == 5
    assert res["under"]["won"] and res["under"]["payout"] == 200
    assert not res["over"]["won"] and res["over"]["payout"] == 0
    assert not res["seven"]["won"]
    assert r["wagered"] == 300 and r["payout"] == 200 and r["net"] == -100

    # Exact 7 (3+4) pays 5x.
    r7 = craps_game.play({"seven": 100}, rng=FixedDice([3, 4]))
    assert r7["total"] == 7
    assert r7["results"][0]["payout"] == 500 and r7["net"] == 400


def test_field_double_on_2_and_12():
    two = craps_game.play({"field": 100}, rng=FixedDice([1, 1]))   # total 2
    assert two["results"][0]["multiplier"] == 3 and two["net"] == 200
    nine = craps_game.play({"field": 100}, rng=FixedDice([4, 5]))  # total 9
    assert nine["results"][0]["multiplier"] == 2 and nine["net"] == 100
    seven = craps_game.play({"field": 100}, rng=FixedDice([3, 4]))  # total 7 loses
    assert seven["results"][0]["won"] is False and seven["net"] == -100


def test_proposition_jackpots():
    assert craps_game.play({"yo": 100}, rng=FixedDice([5, 6]))["results"][0]["payout"] == 1600   # 11
    assert craps_game.play({"snake": 100}, rng=FixedDice([1, 1]))["results"][0]["payout"] == 3000  # 2
    assert craps_game.play({"boxcars": 100}, rng=FixedDice([6, 6]))["results"][0]["payout"] == 3000  # 12
    ac = craps_game.play({"anycraps": 100}, rng=FixedDice([1, 2]))  # total 3
    assert ac["results"][0]["payout"] == 800


def test_house_edge_in_range():
    """Each bet's RTP should sit in sane casino territory (5-17% edge)."""
    counts = {}
    for d1 in range(1, 7):
        for d2 in range(1, 7):
            counts[d1 + d2] = counts.get(d1 + d2, 0) + 1
    for key, defn in craps_game.BET_DEFS.items():
        ev = sum(p / 36 * defn["win"](total) for total, p in counts.items())
        assert 0.83 <= ev <= 0.95, f"{key} RTP {ev:.3f} out of range"


def test_bet_info_catalogue_matches_defs():
    assert {b["key"] for b in craps_game.BET_INFO} == set(craps_game.BET_DEFS)
    for b in craps_game.BET_INFO:
        assert b["label"] and b["pays"] and b["desc"]


def test_seeded_roll_is_deterministic():
    a = craps_game.play({"under": 100}, rng=random.Random(7))
    b = craps_game.play({"under": 100}, rng=random.Random(7))
    assert a["dice"] == b["dice"] and a["net"] == b["net"]
