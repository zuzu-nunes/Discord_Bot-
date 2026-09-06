"""Tests for the Activity scratch-card engine (utils/scratch_game.py)."""

from __future__ import annotations

import random

import pytest

from utils import scratch_game
from utils.ServerLeaderboard import SCRATCH_TIERS


def test_tier_catalogue_covers_all_tiers():
    cat = {t["key"] for t in scratch_game.tier_catalogue()}
    assert cat == set(SCRATCH_TIERS)
    for t in scratch_game.tier_catalogue():
        assert t["min_bet"] <= t["max_bet"]
        assert t["game_type"] in ("matching", "bingo", "quick_rip")


@pytest.mark.parametrize("tier", list(SCRATCH_TIERS))
def test_play_grid_size_and_settlement(tier):
    info = next(t for t in scratch_game.tier_catalogue() if t["key"] == tier)
    r = scratch_game.play(tier, info["min_bet"], rng=random.Random(11))
    assert r["ok"] is True
    assert r["tier"] == tier
    assert len(r["grid"]) == r["grid_size"]
    # net is payout - bet; a loss is exactly -bet.
    assert r["net"] == r["payout"] - info["min_bet"]
    if not r["win_lines"]:
        assert r["payout"] == 0 and r["net"] == -info["min_bet"]


def test_bet_bounds_validated():
    assert scratch_game.play("unknown", 100)["ok"] is False
    assert scratch_game.play("platinum", 5)["ok"] is False           # under min
    assert scratch_game.play("bronze", 10_000_000)["ok"] is False    # over max
    assert scratch_game.play("bronze", 100)["ok"] is True


def test_matching_win_pays_paytable_multiplier():
    # Find a seed that produces a matching win, then check the payout math.
    for seed in range(500):
        r = scratch_game.play("bronze", 100, rng=random.Random(seed))
        if r["win_lines"]:
            wl = r["win_lines"][0]
            assert wl["payout"] == int(100 * wl["mult"])
            assert r["payout"] == sum(w["payout"] for w in r["win_lines"])
            assert r["net"] == r["payout"] - 100
            return
    pytest.skip("no matching win in 500 seeds (unlikely)")


def test_bingo_win_uses_line_payout():
    from utils.ServerLeaderboard import SCRATCH_BINGO_PAYOUTS
    for seed in range(2000):
        r = scratch_game.play("ruby", 10_000, rng=random.Random(seed))
        if r["win_lines"]:
            lines = r["lines"]
            assert r["win_lines"][0]["mult"] == SCRATCH_BINGO_PAYOUTS[lines]
            assert r["payout"] == int(10_000 * SCRATCH_BINGO_PAYOUTS[lines])
            return
    pytest.skip("no bingo win in 2000 seeds")


def test_quick_rip_strips_are_independent():
    for seed in range(500):
        r = scratch_game.play("emerald", 100_000, rng=random.Random(seed))
        if r["win_lines"]:
            assert "win_strips" in r
            assert all(0 <= s <= 2 for s in r["win_strips"])
            assert r["payout"] == sum(w["payout"] for w in r["win_lines"])
            return
    pytest.skip("no quick-rip win in 500 seeds")
