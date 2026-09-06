"""Tests for utils/tower_game.py — The Tower discrete crash climb."""

from __future__ import annotations

import random

import pytest

from utils.tower_game import RUNGS, MAX_RUNG, TowerGame


class RiggedRNG:
    """random.Random stand-in returning queued values from .random()."""

    def __init__(self, values):
        self._values = list(values)
        self._i = 0

    def random(self):
        v = self._values[self._i % len(self._values)]
        self._i += 1
        return v


def test_ladder_per_step_ev_in_range():
    prev = 1.0
    for survive_p, mult in RUNGS:
        ev = survive_p * (mult / prev)
        assert 0.95 <= ev <= 0.99, f"step EV {ev} out of range for rung mult {mult}"
        prev = mult


def test_ladder_shape():
    assert len(RUNGS) == 12 == MAX_RUNG
    assert RUNGS[0][1] == pytest.approx(1.10)
    assert RUNGS[-1][1] == pytest.approx(40.0)
    # multipliers strictly increasing
    mults = [m for _, m in RUNGS]
    assert mults == sorted(mults)
    assert len(set(mults)) == len(mults)


def test_ladder_risk_ramps_down():
    # Survival should ease from safe-early to dangerous-late (no flat cliff).
    survivals = [sp for sp, _ in RUNGS]
    assert survivals[0] > 0.85          # forgiving start
    assert survivals[-1] < 0.50         # white-knuckle finish
    assert survivals == sorted(survivals, reverse=True)  # monotonically riskier


def test_initial_state():
    g = TowerGame(100)
    st = g.state()
    assert st["rung"] == 0
    assert st["alive"] is True
    assert st["resolved"] is False
    assert st["multiplier"] == 1.0
    assert st["next_survive_p"] == RUNGS[0][0]
    assert st["next_multiplier"] == RUNGS[0][1]
    assert len(st["rungs"]) == 12
    assert "result" not in st


def test_climb_survive():
    # rng.random() returns 0.0 < survive_p -> always survive
    g = TowerGame(100, rng=RiggedRNG([0.0]))
    assert g.climb() == {"ok": True}
    assert g.rung == 1
    assert g.alive is True
    assert g.resolved is False
    assert g.current_multiplier() == RUNGS[0][1]


def test_climb_bust():
    # rng.random() returns 0.999 > survive_p -> bust on first rung
    g = TowerGame(100, rng=RiggedRNG([0.999]))
    assert g.climb() == {"ok": True}
    assert g.alive is False
    assert g.resolved is True
    assert g.result["busted"] is True
    assert g.result["payout"] == 0
    assert g.result["net"] == -100


def test_cash_out_payout():
    g = TowerGame(100, rng=RiggedRNG([0.0]))
    g.climb()  # rung 1
    g.climb()  # rung 2
    assert g.rung == 2
    res = g.cash_out()
    assert res == {"ok": True}
    assert g.resolved is True
    mult = RUNGS[1][1]
    assert g.result["payout"] == int(100 * mult)
    assert g.result["net"] == int(100 * mult) - 100
    assert g.result["busted"] is False


def test_cash_out_rung_zero_rejected():
    g = TowerGame(100)
    res = g.cash_out()
    assert res["ok"] is False
    assert "error" in res
    assert g.resolved is False


def test_rung_12_auto_cash():
    g = TowerGame(100, rng=RiggedRNG([0.0]))
    for _ in range(MAX_RUNG):
        g.climb()
    assert g.rung == MAX_RUNG
    assert g.resolved is True
    assert g.result["busted"] is False
    assert g.result["payout"] == int(100 * RUNGS[-1][1])
    # cannot climb past the top
    assert g.climb()["ok"] is False


def test_actions_rejected_after_resolve():
    g = TowerGame(100, rng=RiggedRNG([0.0]))
    g.climb()
    g.cash_out()
    assert g.resolved is True
    assert g.climb()["ok"] is False
    assert g.cash_out()["ok"] is False


def test_climb_at_top_rejected():
    g = TowerGame(100, rng=RiggedRNG([0.0]))
    for _ in range(MAX_RUNG):
        g.climb()
    # resolved via auto-cash; further climb rejected
    assert g.climb()["ok"] is False


def test_state_next_fields_at_top_before_resolve():
    # Verify next_* are None when at max rung (covered by serializer logic).
    g = TowerGame(100)
    g.rung = MAX_RUNG  # simulate standing at top without resolving
    assert g.next_survive_p() is None
    assert g.next_multiplier() is None


def test_overall_ev_simulation():
    # Monte-Carlo a fixed cash-out-at-rung-N strategy; net should be a loss-ish.
    rng = random.Random(42)
    total_net = 0
    rounds = 20000
    target = 3
    for _ in range(rounds):
        g = TowerGame(100, rng=rng)
        while not g.resolved and g.rung < target:
            g.climb()
        if not g.resolved:
            g.cash_out()
        total_net += g.result["net"]
    rtp = (total_net + rounds * 100) / (rounds * 100)
    assert 0.90 <= rtp <= 1.02
