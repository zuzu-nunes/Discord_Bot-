"""Tests for scratch card balance and grid generation.

Verifies that:
- All tiers have house-positive expected value (EV < 1.0)
- Grid generators produce valid grids matching intended outcomes
- Max bet enforcement works
- Bingo line counting is correct
"""

import random
from collections import Counter

import pytest

from utils.ServerLeaderboard import (
    SCRATCH_TIERS,
    SCRATCH_PAYTABLE,
    SCRATCH_BINGO_PAYOUTS,
    SCRATCH_GRID_SIZE,
)
from utils.scratch_math import (
    compute_tier_ev,
    generate_matching_grid,
    generate_bingo_grid,
    generate_quick_rip_grid,
    _count_bingo_lines,
    _generate_losing_grid,
    WILD,
    HIT,
    MISS,
)


# ---------------------------------------------------------------------------
# EV verification — every tier must have house edge 8-22%
# ---------------------------------------------------------------------------

class TestTierEV:
    @pytest.mark.parametrize("tier_key", SCRATCH_TIERS.keys())
    def test_ev_in_target_range(self, tier_key):
        tier_data = SCRATCH_TIERS[tier_key]
        ev = compute_tier_ev(tier_data)
        assert 0.78 <= ev <= 0.92, (
            f"{tier_key} EV={ev:.4f} out of target range 0.78-0.92"
        )

    @pytest.mark.parametrize("tier_key", SCRATCH_TIERS.keys())
    def test_ev_less_than_one(self, tier_key):
        """House must always have positive edge (EV < 1.0)."""
        tier_data = SCRATCH_TIERS[tier_key]
        ev = compute_tier_ev(tier_data)
        assert ev < 1.0, f"{tier_key} EV={ev:.4f} — house is losing money!"


# ---------------------------------------------------------------------------
# Matching grid generation
# ---------------------------------------------------------------------------

class TestMatchingGrid:
    @pytest.fixture
    def rng(self):
        return random.Random(42)

    @pytest.mark.parametrize("tier_key", [
        k for k, v in SCRATCH_TIERS.items() if v.get("game_type", "matching") == "matching"
    ])
    def test_grid_size_correct(self, rng, tier_key):
        td = SCRATCH_TIERS[tier_key]
        result = generate_matching_grid(rng, td)
        expected_size = td.get("grid_size", SCRATCH_GRID_SIZE)
        assert len(result["grid"]) == expected_size

    @pytest.mark.parametrize("tier_key", [
        k for k, v in SCRATCH_TIERS.items() if v.get("game_type", "matching") == "matching"
    ])
    def test_losing_grids_have_no_trios(self, tier_key):
        """0-win grids must not contain any 3-of-a-kind (excluding wilds)."""
        rng = random.Random(123)
        td = SCRATCH_TIERS[tier_key]
        for _ in range(2000):
            result = generate_matching_grid(rng, td)
            if not result["wins"]:
                non_wild = [s for s in result["grid"] if s != WILD]
                counts = Counter(non_wild)
                for sym, cnt in counts.items():
                    assert cnt < 3, (
                        f"{tier_key}: losing grid has trio of {sym} (count={cnt})"
                    )

    @pytest.mark.parametrize("tier_key", [
        k for k, v in SCRATCH_TIERS.items() if v.get("game_type", "matching") == "matching"
    ])
    def test_winning_grids_have_expected_trios(self, tier_key):
        """Winning grids must contain exactly the intended number of trios."""
        rng = random.Random(456)
        td = SCRATCH_TIERS[tier_key]
        for _ in range(2000):
            result = generate_matching_grid(rng, td)
            if result["wins"] and not result["all_match"]:
                non_wild = [s for s in result["grid"] if s != WILD]
                counts = Counter(non_wild)
                actual_trios = sum(1 for c in counts.values() if c >= 3)
                expected = len(result["wins"])
                assert actual_trios == expected, (
                    f"{tier_key}: expected {expected} trios, got {actual_trios}. "
                    f"Grid={result['grid']}, wins={result['wins']}"
                )

    def test_all_match_fills_grid_with_one_symbol(self, rng):
        """All-match jackpot grids should have all non-wild tiles as one symbol."""
        td = SCRATCH_TIERS["diamond"]
        # Run many iterations to find an all-match outcome
        for _ in range(50000):
            result = generate_matching_grid(rng, td)
            if result["all_match"]:
                non_wild = [s for s in result["grid"] if s != WILD]
                assert len(set(non_wild)) == 1, "All-match grid should have one symbol"
                break

    def test_wilds_only_on_winning_cards(self):
        """Wilds should never appear on losing cards."""
        rng = random.Random(789)
        for tier_key in ["silver", "gold", "cosmic", "platinum"]:
            td = SCRATCH_TIERS[tier_key]
            if td.get("wilds", 0) == 0:
                continue
            for _ in range(2000):
                result = generate_matching_grid(rng, td)
                if not result["wins"]:
                    assert WILD not in result["grid"], (
                        f"{tier_key}: wild found on losing card"
                    )


# ---------------------------------------------------------------------------
# Bingo grid generation
# ---------------------------------------------------------------------------

class TestBingoGrid:
    @pytest.fixture
    def rng(self):
        return random.Random(42)

    def test_grid_size_is_16(self, rng):
        td = SCRATCH_TIERS["ruby"]
        result = generate_bingo_grid(rng, td)
        assert len(result["grid"]) == 16

    def test_losing_bingo_has_zero_lines(self):
        rng = random.Random(321)
        td = SCRATCH_TIERS["ruby"]
        for _ in range(2000):
            result = generate_bingo_grid(rng, td)
            if result["lines"] == 0:
                actual = _count_bingo_lines(result["grid"])
                assert actual == 0, (
                    f"Bingo losing grid has {actual} lines: {result['grid']}"
                )

    def test_winning_bingo_lines_match_grid(self):
        """The reported line count must match actual grid lines."""
        rng = random.Random(654)
        td = SCRATCH_TIERS["ruby"]
        checked = 0
        for _ in range(3000):
            result = generate_bingo_grid(rng, td)
            actual = _count_bingo_lines(result["grid"])
            assert actual == result["lines"], (
                f"Reported {result['lines']} lines but grid has {actual}"
            )
            if result["lines"] > 0:
                checked += 1
        assert checked > 0, "No winning bingo grids generated in 3000 tries"

    def test_grid_only_contains_hit_miss(self, rng):
        td = SCRATCH_TIERS["ruby"]
        for _ in range(500):
            result = generate_bingo_grid(rng, td)
            for tile in result["grid"]:
                assert tile in (HIT, MISS), f"Unexpected tile: {tile}"


# ---------------------------------------------------------------------------
# Quick rip grid generation
# ---------------------------------------------------------------------------

class TestQuickRipGrid:
    @pytest.fixture
    def rng(self):
        return random.Random(42)

    def test_grid_size_is_9(self, rng):
        td = SCRATCH_TIERS["emerald"]
        result = generate_quick_rip_grid(rng, td)
        assert len(result["grid"]) == 9

    def test_winning_strips_are_three_of_a_kind(self):
        rng = random.Random(111)
        td = SCRATCH_TIERS["emerald"]
        for _ in range(2000):
            result = generate_quick_rip_grid(rng, td)
            for sym, payout, strip_idx in result["strip_wins"]:
                start = strip_idx * 3
                strip = result["grid"][start:start + 3]
                assert all(s == sym for s in strip), (
                    f"Strip {strip_idx} should be all {sym}, got {strip}"
                )

    def test_losing_strips_not_three_of_a_kind(self):
        rng = random.Random(222)
        td = SCRATCH_TIERS["emerald"]
        for _ in range(2000):
            result = generate_quick_rip_grid(rng, td)
            winning_indices = {si for _, _, si in result["strip_wins"]}
            for strip_idx in range(3):
                if strip_idx not in winning_indices:
                    start = strip_idx * 3
                    strip = result["grid"][start:start + 3]
                    assert len(set(strip)) > 1, (
                        f"Losing strip {strip_idx} is 3-of-a-kind: {strip}"
                    )


# ---------------------------------------------------------------------------
# Max bet enforcement
# ---------------------------------------------------------------------------

class TestMaxBet:
    @pytest.mark.parametrize("tier_key", SCRATCH_TIERS.keys())
    def test_max_bet_defined(self, tier_key):
        """Every tier must have a max_bet."""
        td = SCRATCH_TIERS[tier_key]
        assert "max_bet" in td, f"{tier_key} missing max_bet"
        assert td["max_bet"] > td["min_bet"], (
            f"{tier_key}: max_bet ({td['max_bet']}) must exceed min_bet ({td['min_bet']})"
        )


# ---------------------------------------------------------------------------
# Tier configuration integrity
# ---------------------------------------------------------------------------

class TestTierConfig:
    @pytest.mark.parametrize("tier_key", SCRATCH_TIERS.keys())
    def test_win_chance_display_field(self, tier_key):
        """Every tier must have a win_chance for help text display."""
        td = SCRATCH_TIERS[tier_key]
        assert "win_chance" in td, f"{tier_key} missing win_chance display field"
        assert 0 < td["win_chance"] < 1

    @pytest.mark.parametrize("tier_key", [
        k for k, v in SCRATCH_TIERS.items() if v.get("game_type", "matching") == "matching"
    ])
    def test_matching_tiers_have_required_fields(self, tier_key):
        td = SCRATCH_TIERS[tier_key]
        assert "multi_win_probs" in td, f"{tier_key} missing multi_win_probs"
        assert "win_weights" in td, f"{tier_key} missing win_weights"
        probs = td["multi_win_probs"]
        assert len(probs) == 4
        assert abs(sum(probs) - 1.0) < 0.001, f"{tier_key} multi_win_probs don't sum to 1"

    def test_bingo_tier_has_line_probs(self):
        td = SCRATCH_TIERS["ruby"]
        assert "bingo_line_probs" in td
        probs = td["bingo_line_probs"]
        assert abs(sum(probs) - 1.0) < 0.001

    def test_emerald_has_row_win_chance(self):
        td = SCRATCH_TIERS["emerald"]
        assert "row_win_chance" in td
        assert 0 < td["row_win_chance"] < 1


# ---------------------------------------------------------------------------
# Losing grid fallback
# ---------------------------------------------------------------------------

class TestLosingGridFallback:
    def test_fallback_produces_valid_grid(self):
        """Fallback with enough symbols must produce no trios."""
        rng = random.Random(999)
        # 5 symbols, 9 tiles: max 2 per symbol, so no trios possible
        symbols = ["A", "B", "C", "D", "E"]
        grid = _generate_losing_grid(rng, symbols, 9)
        counts = Counter(grid)
        for sym, cnt in counts.items():
            assert cnt < 3, f"Fallback grid has trio: {sym}={cnt}"

    def test_fallback_with_real_paytable(self):
        """Real paytable (8 symbols) must never produce trios on losing grids."""
        from utils.ServerLeaderboard import SCRATCH_PAYTABLE
        rng = random.Random(777)
        symbols = list(SCRATCH_PAYTABLE.keys())
        for _ in range(1000):
            grid = _generate_losing_grid(rng, symbols, 9)
            counts = Counter(grid)
            for sym, cnt in counts.items():
                assert cnt < 3, f"Real paytable fallback has trio: {sym}={cnt}"


# ---------------------------------------------------------------------------
# Monte Carlo EV validation (optional, slower)
# ---------------------------------------------------------------------------

class TestMonteCarloEV:
    """Simulate many cards and verify empirical EV matches theoretical."""

    N = 50_000

    @pytest.mark.parametrize("tier_key", SCRATCH_TIERS.keys())
    def test_empirical_ev_close_to_theoretical(self, tier_key):
        td = SCRATCH_TIERS[tier_key]
        theoretical = compute_tier_ev(td)
        rng = random.Random(12345)
        game_type = td.get("game_type", "matching")
        paytable_mult = td.get("paytable_mult", 1.0)
        paytable = td.get("paytable", SCRATCH_PAYTABLE)

        total_return = 0.0
        for _ in range(self.N):
            if game_type == "bingo":
                result = generate_bingo_grid(rng, td)
                lines = result["lines"]
                if lines > 0:
                    mult = SCRATCH_BINGO_PAYOUTS.get(lines, SCRATCH_BINGO_PAYOUTS[max(SCRATCH_BINGO_PAYOUTS)])
                    total_return += mult
            elif game_type == "quick_rip":
                result = generate_quick_rip_grid(rng, td)
                for sym, base_mult, _ in result["strip_wins"]:
                    total_return += base_mult * paytable_mult / 3
            else:
                result = generate_matching_grid(rng, td)
                all_match_bonus = td.get("all_match_bonus", 0) if result.get("all_match") else 0
                for sym, base_mult in result["wins"]:
                    eff = base_mult * paytable_mult
                    if all_match_bonus:
                        eff *= all_match_bonus
                    total_return += eff

        empirical_ev = total_return / self.N
        # Allow 5% tolerance for Monte Carlo variance
        assert abs(empirical_ev - theoretical) < 0.05, (
            f"{tier_key}: empirical EV={empirical_ev:.4f} vs theoretical={theoretical:.4f} "
            f"(diff={abs(empirical_ev - theoretical):.4f})"
        )
