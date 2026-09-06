"""
Unit tests for pure logic in cogs/casino.py.

Tests cover: format_hand, evaluate_video_poker_hand, mines_multiplier,
blackjack scoring edge cases (not duplicating test_rng_distribution.py),
roulette payout logic, slots payout logic, craps resolution logic,
and plinko board/path helpers.
"""

import math

import pytest

from cogs.casino import (
    calculate_bj_score,
    format_hand,
    evaluate_video_poker_hand,
)
from cogs.casino_views.skill_views import mines_multiplier
from utils.ServerLeaderboard import (
    SLOTS_SYMBOLS,
    SLOTS_JACKPOT_MULTIPLIER,
    SLOTS_TWO_MATCH_MULTIPLIER,
    CRAPS_PAYOUT_OVER_UNDER,
    CRAPS_PAYOUT_EXACT,
    VIDEOPOKER_PAYTABLE,
    MINES_GRID_SIZE,
    MINES_HOUSE_EDGE,
    PLINKO_ROWS,
    PLINKO_RISK_LEVELS,
)


# ---------------------------------------------------------------------------
# format_hand
# ---------------------------------------------------------------------------

class TestFormatHand:
    def test_visible_hand(self):
        hand = [{"rank": "A", "suit": "♠"}, {"rank": "K", "suit": "♥"}]
        assert format_hand(hand) == "A♠ K♥"

    def test_hidden_hand(self):
        hand = [{"rank": "10", "suit": "♦"}, {"rank": "3", "suit": "♣"}]
        result = format_hand(hand, hidden=True)
        assert result.startswith("10♦")
        assert "🎴" in result

    def test_single_card(self):
        hand = [{"rank": "7", "suit": "♣"}]
        assert format_hand(hand) == "7♣"

    def test_multiple_cards(self):
        hand = [
            {"rank": "2", "suit": "♠"},
            {"rank": "5", "suit": "♥"},
            {"rank": "J", "suit": "♦"},
        ]
        assert format_hand(hand) == "2♠ 5♥ J♦"


# ---------------------------------------------------------------------------
# calculate_bj_score — edge cases NOT covered by test_rng_distribution.py
# ---------------------------------------------------------------------------

class TestBlackjackScoreEdgeCases:
    """Additional edge cases beyond what test_rng_distribution.py covers."""

    def test_four_aces(self):
        """Four aces should equal 14 (11 + 1 + 1 + 1)."""
        hand = [
            {"rank": "A", "suit": "♠"},
            {"rank": "A", "suit": "♥"},
            {"rank": "A", "suit": "♦"},
            {"rank": "A", "suit": "♣"},
        ]
        assert calculate_bj_score(hand) == 14

    def test_ten_value_cards(self):
        """10 is a numeric rank, not a face card — verify it scores correctly."""
        hand = [{"rank": "10", "suit": "♠"}, {"rank": "10", "suit": "♥"}]
        assert calculate_bj_score(hand) == 20

    def test_ace_with_ten(self):
        """A + 10 = blackjack 21."""
        hand = [{"rank": "A", "suit": "♠"}, {"rank": "10", "suit": "♥"}]
        assert calculate_bj_score(hand) == 21

    def test_five_low_cards(self):
        """Five low cards that sum under 21."""
        hand = [
            {"rank": "2", "suit": "♠"},
            {"rank": "3", "suit": "♥"},
            {"rank": "4", "suit": "♦"},
            {"rank": "2", "suit": "♣"},
            {"rank": "3", "suit": "♠"},
        ]
        assert calculate_bj_score(hand) == 14

    def test_ace_softens_only_as_needed(self):
        """Ace starts as 11, then converts to 1 only when bust would occur."""
        # A(11) + 5 = 16 -> no conversion needed
        hand = [{"rank": "A", "suit": "♠"}, {"rank": "5", "suit": "♥"}]
        assert calculate_bj_score(hand) == 16

        # A(11) + 5 + 7 = 23 -> convert ace to 1 -> 13
        hand.append({"rank": "7", "suit": "♦"})
        assert calculate_bj_score(hand) == 13

    def test_single_ace(self):
        """Single ace should be 11."""
        hand = [{"rank": "A", "suit": "♠"}]
        assert calculate_bj_score(hand) == 11


# ---------------------------------------------------------------------------
# evaluate_video_poker_hand
# ---------------------------------------------------------------------------

class TestVideoPokerHand:
    @staticmethod
    def _hand(cards):
        """Shortcut: cards is list of (rank, suit) tuples."""
        return [{"rank": r, "suit": s} for r, s in cards]

    def test_royal_flush(self):
        hand = self._hand([("10", "♠"), ("J", "♠"), ("Q", "♠"), ("K", "♠"), ("A", "♠")])
        assert evaluate_video_poker_hand(hand) == "royal_flush"

    def test_straight_flush(self):
        hand = self._hand([("5", "♥"), ("6", "♥"), ("7", "♥"), ("8", "♥"), ("9", "♥")])
        assert evaluate_video_poker_hand(hand) == "straight_flush"

    def test_straight_flush_ace_low(self):
        hand = self._hand([("A", "♦"), ("2", "♦"), ("3", "♦"), ("4", "♦"), ("5", "♦")])
        assert evaluate_video_poker_hand(hand) == "straight_flush"

    def test_four_of_a_kind(self):
        hand = self._hand([("9", "♠"), ("9", "♥"), ("9", "♦"), ("9", "♣"), ("3", "♠")])
        assert evaluate_video_poker_hand(hand) == "four_of_a_kind"

    def test_full_house(self):
        hand = self._hand([("K", "♠"), ("K", "♥"), ("K", "♦"), ("7", "♣"), ("7", "♠")])
        assert evaluate_video_poker_hand(hand) == "full_house"

    def test_flush(self):
        hand = self._hand([("2", "♣"), ("5", "♣"), ("8", "♣"), ("J", "♣"), ("A", "♣")])
        assert evaluate_video_poker_hand(hand) == "flush"

    def test_straight(self):
        hand = self._hand([("4", "♠"), ("5", "♥"), ("6", "♦"), ("7", "♣"), ("8", "♠")])
        assert evaluate_video_poker_hand(hand) == "straight"

    def test_straight_ace_low(self):
        hand = self._hand([("A", "♠"), ("2", "♥"), ("3", "♦"), ("4", "♣"), ("5", "♠")])
        assert evaluate_video_poker_hand(hand) == "straight"

    def test_three_of_a_kind(self):
        hand = self._hand([("6", "♠"), ("6", "♥"), ("6", "♦"), ("3", "♣"), ("9", "♠")])
        assert evaluate_video_poker_hand(hand) == "three_of_a_kind"

    def test_two_pair(self):
        hand = self._hand([("4", "♠"), ("4", "♥"), ("8", "♦"), ("8", "♣"), ("2", "♠")])
        assert evaluate_video_poker_hand(hand) == "two_pair"

    def test_jacks_or_better(self):
        hand = self._hand([("J", "♠"), ("J", "♥"), ("3", "♦"), ("7", "♣"), ("9", "♠")])
        assert evaluate_video_poker_hand(hand) == "jacks_or_better"

    def test_pair_of_queens(self):
        hand = self._hand([("Q", "♠"), ("Q", "♥"), ("2", "♦"), ("5", "♣"), ("8", "♠")])
        assert evaluate_video_poker_hand(hand) == "jacks_or_better"

    def test_pair_of_aces(self):
        hand = self._hand([("A", "♠"), ("A", "♥"), ("3", "♦"), ("6", "♣"), ("9", "♠")])
        assert evaluate_video_poker_hand(hand) == "jacks_or_better"

    def test_low_pair_is_loss(self):
        """Pair below Jacks should be a loss."""
        hand = self._hand([("10", "♠"), ("10", "♥"), ("2", "♦"), ("5", "♣"), ("8", "♠")])
        assert evaluate_video_poker_hand(hand) == "loss"

    def test_no_hand_is_loss(self):
        hand = self._hand([("2", "♠"), ("5", "♥"), ("8", "♦"), ("J", "♣"), ("A", "♠")])
        assert evaluate_video_poker_hand(hand) == "loss"

    def test_all_paytable_hands_have_positive_payout(self):
        """Every hand rank returned (except loss) should have a positive payout."""
        for rank, payout in VIDEOPOKER_PAYTABLE.items():
            assert payout > 0, f"{rank} has non-positive payout: {payout}"


# ---------------------------------------------------------------------------
# mines_multiplier
# ---------------------------------------------------------------------------

class TestMinesMultiplier:
    def test_zero_revealed(self):
        assert mines_multiplier(MINES_GRID_SIZE, 5, 0) == 1.0

    def test_multiplier_increases_with_reveals(self):
        prev = 1.0
        for revealed in range(1, 6):
            mult = mines_multiplier(MINES_GRID_SIZE, 5, revealed)
            assert mult > prev, f"Multiplier should increase: {mult} <= {prev} at reveal {revealed}"
            prev = mult

    def test_more_mines_means_higher_multiplier(self):
        """More mines -> higher risk -> higher multiplier for same reveals."""
        low_risk = mines_multiplier(MINES_GRID_SIZE, 3, 3)
        high_risk = mines_multiplier(MINES_GRID_SIZE, 10, 3)
        assert high_risk > low_risk

    def test_house_edge_applied(self):
        """The multiplier should be less than the mathematically fair value."""
        total = MINES_GRID_SIZE
        mines = 5
        revealed = 3
        fair = math.comb(total, revealed) / math.comb(total - mines, revealed)
        actual = mines_multiplier(total, mines, revealed)
        assert actual < fair
        assert actual == round(fair * (1.0 - MINES_HOUSE_EDGE), 2)


# ---------------------------------------------------------------------------
# Roulette payout logic (extracted from cogs/casino.py roulette command)
# ---------------------------------------------------------------------------

class TestRoulettePayout:
    """Test the roulette payout determination logic extracted from the command."""

    REDS = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}

    @staticmethod
    def _resolve_roulette(space_clean: str, result_num: str) -> int:
        """Reproduce the pure payout logic from Casino.roulette."""
        reds = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}
        all_numbers = [str(n) for n in range(1, 37)] + ["0", "00"]

        if result_num in ["0", "00"]:
            result_color = "green"
        elif int(result_num) in reds:
            result_color = "red"
        else:
            result_color = "black"

        payout_mult = 0
        if space_clean in all_numbers:
            if space_clean == result_num:
                payout_mult = 36
        elif space_clean == "green":
            if result_color == "green":
                payout_mult = 18
        elif space_clean in ["red", "black"]:
            if space_clean == result_color:
                payout_mult = 2
        elif space_clean in ["even", "odd"] and result_color != "green":
            is_even = int(result_num) % 2 == 0
            if (is_even and space_clean == "even") or (not is_even and space_clean == "odd"):
                payout_mult = 2
        elif space_clean in ["high", "low"] and result_color != "green":
            val = int(result_num)
            if (val <= 18 and space_clean == "low") or (val >= 19 and space_clean == "high"):
                payout_mult = 2
        elif space_clean in ["112", "212", "312"] and result_color != "green":
            val = int(result_num)
            if (
                (space_clean == "112" and 1 <= val <= 12)
                or (space_clean == "212" and 13 <= val <= 24)
                or (space_clean == "312" and 25 <= val <= 36)
            ):
                payout_mult = 3

        return payout_mult

    def test_straight_up_hit(self):
        assert self._resolve_roulette("17", "17") == 36

    def test_straight_up_miss(self):
        assert self._resolve_roulette("17", "18") == 0

    def test_red_bet_on_red_number(self):
        assert self._resolve_roulette("red", "1") == 2  # 1 is red

    def test_red_bet_on_black_number(self):
        assert self._resolve_roulette("red", "2") == 0  # 2 is black

    def test_red_bet_on_green(self):
        assert self._resolve_roulette("red", "0") == 0

    def test_black_bet_on_black_number(self):
        assert self._resolve_roulette("black", "2") == 2

    def test_green_bet_on_zero(self):
        assert self._resolve_roulette("green", "0") == 18

    def test_green_bet_on_double_zero(self):
        assert self._resolve_roulette("green", "00") == 18

    def test_green_bet_on_number(self):
        assert self._resolve_roulette("green", "5") == 0

    def test_even_bet_on_even(self):
        assert self._resolve_roulette("even", "4") == 2

    def test_even_bet_on_odd(self):
        assert self._resolve_roulette("even", "5") == 0

    def test_odd_bet_on_odd(self):
        assert self._resolve_roulette("odd", "7") == 2

    def test_even_bet_on_green(self):
        assert self._resolve_roulette("even", "0") == 0

    def test_high_bet_on_19(self):
        assert self._resolve_roulette("high", "19") == 2

    def test_high_bet_on_18(self):
        assert self._resolve_roulette("high", "18") == 0

    def test_low_bet_on_18(self):
        assert self._resolve_roulette("low", "18") == 2

    def test_low_bet_on_19(self):
        assert self._resolve_roulette("low", "19") == 0

    def test_low_bet_on_green(self):
        assert self._resolve_roulette("low", "00") == 0

    def test_first_dozen_hit(self):
        assert self._resolve_roulette("112", "5") == 3

    def test_first_dozen_miss(self):
        assert self._resolve_roulette("112", "13") == 0

    def test_second_dozen_hit(self):
        assert self._resolve_roulette("212", "20") == 3

    def test_third_dozen_hit(self):
        assert self._resolve_roulette("312", "30") == 3

    def test_dozen_on_green(self):
        assert self._resolve_roulette("112", "0") == 0

    def test_number_color_mapping(self):
        """Verify all 36 numbers are correctly classified as red or black."""
        blacks = set(range(1, 37)) - self.REDS
        assert len(self.REDS) == 18
        assert len(blacks) == 18

    def test_straight_up_zero(self):
        assert self._resolve_roulette("0", "0") == 36

    def test_straight_up_double_zero(self):
        assert self._resolve_roulette("00", "00") == 36


# ---------------------------------------------------------------------------
# Slots payout logic
# ---------------------------------------------------------------------------

class TestSlotsPayout:
    @staticmethod
    def _resolve_slots(reel1, reel2, reel3, bet):
        """Reproduce the pure slots payout logic."""
        if reel1 == reel2 == reel3:
            return bet * SLOTS_JACKPOT_MULTIPLIER
        elif reel1 == reel2 or reel1 == reel3 or reel2 == reel3:
            return bet * SLOTS_TWO_MATCH_MULTIPLIER
        return 0

    def test_jackpot(self):
        assert self._resolve_slots("🍒", "🍒", "🍒", 100) == 100 * SLOTS_JACKPOT_MULTIPLIER

    def test_two_match_first_pair(self):
        assert self._resolve_slots("🍒", "🍒", "🍋", 100) == 100 * SLOTS_TWO_MATCH_MULTIPLIER

    def test_two_match_outer_pair(self):
        assert self._resolve_slots("🍒", "🍋", "🍒", 100) == 100 * SLOTS_TWO_MATCH_MULTIPLIER

    def test_two_match_last_pair(self):
        assert self._resolve_slots("🍋", "🍒", "🍒", 100) == 100 * SLOTS_TWO_MATCH_MULTIPLIER

    def test_no_match(self):
        assert self._resolve_slots("🍒", "🍋", "🍊", 100) == 0

    def test_jackpot_multiplier_higher_than_two_match(self):
        assert SLOTS_JACKPOT_MULTIPLIER > SLOTS_TWO_MATCH_MULTIPLIER

    def test_all_symbols_distinct_enough(self):
        """Symbols list should have no duplicates."""
        assert len(SLOTS_SYMBOLS) == len(set(SLOTS_SYMBOLS))


# ---------------------------------------------------------------------------
# Craps resolution logic
# ---------------------------------------------------------------------------

class TestCrapsResolution:
    @staticmethod
    def _resolve_craps(bet_type: str, total: int, amount: int):
        """Reproduce the pure craps resolution logic."""
        if bet_type == "over" and total > 7:
            return amount * CRAPS_PAYOUT_OVER_UNDER
        elif bet_type == "under" and total < 7:
            return amount * CRAPS_PAYOUT_OVER_UNDER
        elif bet_type == "exact" and total == 7:
            return amount * CRAPS_PAYOUT_EXACT
        return 0

    def test_over_wins_on_8(self):
        assert self._resolve_craps("over", 8, 100) == 100 * CRAPS_PAYOUT_OVER_UNDER

    def test_over_wins_on_12(self):
        assert self._resolve_craps("over", 12, 50) == 50 * CRAPS_PAYOUT_OVER_UNDER

    def test_over_loses_on_7(self):
        assert self._resolve_craps("over", 7, 100) == 0

    def test_over_loses_on_6(self):
        assert self._resolve_craps("over", 6, 100) == 0

    def test_under_wins_on_6(self):
        assert self._resolve_craps("under", 6, 100) == 100 * CRAPS_PAYOUT_OVER_UNDER

    def test_under_wins_on_2(self):
        assert self._resolve_craps("under", 2, 100) == 100 * CRAPS_PAYOUT_OVER_UNDER

    def test_under_loses_on_7(self):
        assert self._resolve_craps("under", 7, 100) == 0

    def test_under_loses_on_8(self):
        assert self._resolve_craps("under", 8, 100) == 0

    def test_exact_wins_on_7(self):
        assert self._resolve_craps("exact", 7, 100) == 100 * CRAPS_PAYOUT_EXACT

    def test_exact_loses_on_6(self):
        assert self._resolve_craps("exact", 6, 100) == 0

    def test_exact_loses_on_8(self):
        assert self._resolve_craps("exact", 8, 100) == 0

    def test_all_dice_totals(self):
        """Verify craps covers all possible 2d6 totals (2-12)."""
        for total in range(2, 13):
            over = self._resolve_craps("over", total, 10)
            under = self._resolve_craps("under", total, 10)
            exact = self._resolve_craps("exact", total, 10)
            # Exactly one bet type (or none) should win for each total
            wins = sum(1 for p in [over, under, exact] if p > 0)
            if total == 7:
                assert wins == 1 and exact > 0
            elif total < 7:
                assert wins == 1 and under > 0
            else:
                assert wins == 1 and over > 0


# ---------------------------------------------------------------------------
# Plinko helpers (static/instance methods on Casino)
# ---------------------------------------------------------------------------

class TestPlinkoBuildBoard:
    """Test Casino._build_plinko_board static method."""

    @staticmethod
    def _build_board(row, col, total_rows):
        """Import and call the static method."""
        from cogs.casino import Casino
        return Casino._build_plinko_board(row, col, total_rows)

    def test_board_is_code_block(self):
        result = self._build_board(0, 0, PLINKO_ROWS)
        assert result.startswith("```\n")
        assert result.endswith("\n```")

    def test_board_has_correct_row_count(self):
        result = self._build_board(0, 0, PLINKO_ROWS)
        # Strip code block markers
        lines = result.strip("`\n").strip().split("\n")
        assert len(lines) == PLINKO_ROWS

    def test_ball_marker_present(self):
        result = self._build_board(3, 1, PLINKO_ROWS)
        assert "●" in result

    def test_ball_marker_absent_other_rows(self):
        """The ball marker should only appear on the specified row."""
        result = self._build_board(0, 0, 5)
        lines = result.strip("`\n").strip().split("\n")
        for i, line in enumerate(lines):
            if i == 0:
                assert "●" in line
            else:
                assert "●" not in line


class TestPlinkoSimulatePath:
    """Test the plinko path simulation logic (uses deterministic seed)."""

    def test_path_length_matches_rows(self):
        """Path should have one entry per row."""
        import random as _random
        from cogs.casino import Casino

        # Create a Casino-like object with _rng
        class FakeCasino:
            _rng = _random.Random(42)

        path = Casino._simulate_plinko_path(FakeCasino(), PLINKO_ROWS)
        assert len(path) == PLINKO_ROWS

    def test_path_values_in_valid_range(self):
        """Each path[r] should be in [0, r]."""
        import random as _random
        from cogs.casino import Casino

        class FakeCasino:
            _rng = _random.Random(123)

        path = Casino._simulate_plinko_path(FakeCasino(), PLINKO_ROWS)
        for r, col in enumerate(path):
            assert 0 <= col <= r, f"Row {r}: col {col} out of range [0, {r}]"

    def test_final_bucket_within_risk_level_range(self):
        """Final bucket (last path entry) should index into the multipliers array."""
        import random as _random
        from cogs.casino import Casino

        class FakeCasino:
            _rng = _random.Random(999)

        path = Casino._simulate_plinko_path(FakeCasino(), PLINKO_ROWS)
        final_bucket = path[-1]
        num_buckets = PLINKO_ROWS + 1
        assert 0 <= final_bucket < num_buckets

    def test_risk_level_multipliers_are_symmetric(self):
        """All risk level multiplier arrays should be symmetric."""
        for level, data in PLINKO_RISK_LEVELS.items():
            mults = data["multipliers"]
            assert list(mults) == list(reversed(mults)), f"{level} multipliers not symmetric"

    def test_risk_level_bucket_count(self):
        """Each risk level should have PLINKO_ROWS + 1 buckets."""
        for level, data in PLINKO_RISK_LEVELS.items():
            assert len(data["multipliers"]) == PLINKO_ROWS + 1, (
                f"{level} has {len(data['multipliers'])} buckets, expected {PLINKO_ROWS + 1}"
            )


# ---------------------------------------------------------------------------
# !gamble anti-farm cooldown system
# ---------------------------------------------------------------------------


class TestGambleAntiFarm:
    """Tests for the !gamble rolling-window cooldown (cogs/casino.py:485+)."""

    @pytest.fixture
    def fake_casino(self):
        class _FakeCasino:
            def __init__(self):
                self._gamble_win_times: dict = {}
                self._gamble_cooldown_until: dict = {}
        return _FakeCasino()

    @pytest.fixture
    def clock(self, monkeypatch):
        """Patch cogs.casino._time.monotonic to a controllable clock.

        Returns a callable `advance(delta)` that moves the virtual clock
        forward by `delta` seconds. The initial virtual time is 1000.0.
        """
        current = [1000.0]

        def _mono():
            return current[0]

        import cogs.casino as casino_mod
        monkeypatch.setattr(casino_mod._time, "monotonic", _mono)

        def advance(delta: float) -> float:
            current[0] += delta
            return current[0]
        advance.now = lambda: current[0]
        return advance

    def test_fresh_user_gets_full_payout(self, fake_casino, clock):
        from cogs.casino import Casino, GAMBLE_WIN_PAYOUT
        payout, cooled = Casino._gamble_effective_payout(fake_casino, user_id=1)
        assert payout == GAMBLE_WIN_PAYOUT
        assert cooled is False

    def test_four_wins_below_threshold_no_cooldown(self, fake_casino, clock):
        from cogs.casino import Casino, GAMBLE_WIN_PAYOUT
        for _ in range(4):
            Casino._gamble_record_win(fake_casino, user_id=1)
            clock(10)
        payout, cooled = Casino._gamble_effective_payout(fake_casino, user_id=1)
        assert payout == GAMBLE_WIN_PAYOUT
        assert cooled is False

    def test_five_wins_triggers_cooldown(self, fake_casino, clock):
        from cogs.casino import (
            Casino,
            GAMBLE_FARM_PAYOUT,
            GAMBLE_FARM_WIN_THRESHOLD,
        )
        for _ in range(GAMBLE_FARM_WIN_THRESHOLD):
            Casino._gamble_record_win(fake_casino, user_id=1)
            clock(10)
        payout, cooled = Casino._gamble_effective_payout(fake_casino, user_id=1)
        assert cooled is True
        assert payout == GAMBLE_FARM_PAYOUT

    def test_wins_outside_window_are_pruned(self, fake_casino, clock):
        """A win far past the rolling window doesn't accumulate with old wins."""
        from cogs.casino import (
            Casino,
            GAMBLE_WIN_PAYOUT,
            GAMBLE_FARM_WINDOW_SECONDS,
        )
        for _ in range(4):
            Casino._gamble_record_win(fake_casino, user_id=1)
            clock(10)
        # Jump past the whole window
        clock(GAMBLE_FARM_WINDOW_SECONDS + 1)
        # 5th win — old wins should have been pruned, so no cooldown
        Casino._gamble_record_win(fake_casino, user_id=1)
        payout, cooled = Casino._gamble_effective_payout(fake_casino, user_id=1)
        assert cooled is False
        assert payout == GAMBLE_WIN_PAYOUT
        # Internal state: only the most recent win should remain
        assert len(fake_casino._gamble_win_times[1]) == 1

    def test_winning_during_cooldown_extends_timer(self, fake_casino, clock):
        """Winning while already on cooldown refreshes the expiry."""
        from cogs.casino import (
            Casino,
            GAMBLE_FARM_WIN_THRESHOLD,
            GAMBLE_FARM_COOLDOWN_SECONDS,
        )
        for _ in range(GAMBLE_FARM_WIN_THRESHOLD):
            Casino._gamble_record_win(fake_casino, user_id=1)
            clock(10)
        first_expiry = fake_casino._gamble_cooldown_until[1]
        # Advance halfway through the cooldown and win again
        clock(GAMBLE_FARM_COOLDOWN_SECONDS // 2)
        Casino._gamble_record_win(fake_casino, user_id=1)
        new_expiry = fake_casino._gamble_cooldown_until[1]
        assert new_expiry > first_expiry

    def test_cooldown_expires_restores_full_payout(self, fake_casino, clock):
        from cogs.casino import (
            Casino,
            GAMBLE_WIN_PAYOUT,
            GAMBLE_FARM_WIN_THRESHOLD,
            GAMBLE_FARM_COOLDOWN_SECONDS,
        )
        for _ in range(GAMBLE_FARM_WIN_THRESHOLD):
            Casino._gamble_record_win(fake_casino, user_id=1)
            clock(10)
        clock(GAMBLE_FARM_COOLDOWN_SECONDS + 1)
        payout, cooled = Casino._gamble_effective_payout(fake_casino, user_id=1)
        assert cooled is False
        assert payout == GAMBLE_WIN_PAYOUT

    def test_users_tracked_independently(self, fake_casino, clock):
        """One user's cooldown must not affect another user."""
        from cogs.casino import (
            Casino,
            GAMBLE_WIN_PAYOUT,
            GAMBLE_FARM_PAYOUT,
            GAMBLE_FARM_WIN_THRESHOLD,
        )
        for _ in range(GAMBLE_FARM_WIN_THRESHOLD):
            Casino._gamble_record_win(fake_casino, user_id=1)
            clock(10)
        payout1, cooled1 = Casino._gamble_effective_payout(fake_casino, user_id=1)
        payout2, cooled2 = Casino._gamble_effective_payout(fake_casino, user_id=2)
        assert cooled1 is True
        assert payout1 == GAMBLE_FARM_PAYOUT
        assert cooled2 is False
        assert payout2 == GAMBLE_WIN_PAYOUT

    def test_window_stays_tight(self):
        """Regression: BALANCE_PLAN #5 tightened the window to 5 minutes."""
        from cogs.casino import GAMBLE_FARM_WINDOW_SECONDS
        assert GAMBLE_FARM_WINDOW_SECONDS <= 300

    def test_penalty_payout_stays_aggressive(self):
        """Regression: BALANCE_PLAN #5 dropped the penalty payout to 1.10x."""
        from cogs.casino import GAMBLE_FARM_PAYOUT, GAMBLE_WIN_PAYOUT
        assert GAMBLE_FARM_PAYOUT <= 1.10
        assert GAMBLE_FARM_PAYOUT < GAMBLE_WIN_PAYOUT
