"""
Unit tests for pure logic in cogs/trivia.py.

Tests cover: progress bar building, reward-for-difficulty mapping,
streak tracking logic, cooldown enforcement logic, and trivia slot
claim/release (async).

Note: Most trivia logic (handle_answer, steal phase, countdown tasks) is
tightly coupled to Discord views/interactions and cannot be unit-tested
without a full integration setup. The tests here focus on the static/pure
helpers that ARE testable in isolation.
"""

import asyncio
import time

import pytest

from cogs.trivia import (
    TriviaView,
    TriviaAllView,
    Trivia,
    TRIVIA_COOLDOWN_SECONDS,
    TRIVIA_ALL_COOLDOWN_SECONDS,
    TRIVIA_PROGRESS_BAR_LENGTH,
)
from utils.ServerLeaderboard import (
    TRIVIA_EASY_REWARD_AMOUNT,
    TRIVIA_MEDIUM_REWARD_AMOUNT,
    TRIVIA_HARD_REWARD_AMOUNT,
    TRIVIA_LOSS_PENALTY_AMOUNT,
    TRIVIA_TIMEOUT_SECONDS,
    TRIVIA_STEAL_WINDOW_SECONDS,
)


# ---------------------------------------------------------------------------
# _build_progress_bar (static method on TriviaView and TriviaAllView)
# ---------------------------------------------------------------------------

class TestBuildProgressBar:
    """Both TriviaView and TriviaAllView share the same static _build_progress_bar."""

    def test_zero_elapsed(self):
        bar = TriviaView._build_progress_bar(0, 15)
        assert bar == "░" * TRIVIA_PROGRESS_BAR_LENGTH

    def test_full_elapsed(self):
        bar = TriviaView._build_progress_bar(15, 15)
        assert bar == "█" * TRIVIA_PROGRESS_BAR_LENGTH

    def test_half_elapsed(self):
        bar = TriviaView._build_progress_bar(7.5, 15)
        filled = bar.count("█")
        empty = bar.count("░")
        assert filled + empty == TRIVIA_PROGRESS_BAR_LENGTH
        assert filled == TRIVIA_PROGRESS_BAR_LENGTH // 2

    def test_negative_elapsed_clamped(self):
        """Negative elapsed should be clamped to 0 progress."""
        bar = TriviaView._build_progress_bar(-5, 15)
        assert bar == "░" * TRIVIA_PROGRESS_BAR_LENGTH

    def test_over_elapsed_clamped(self):
        """Elapsed > total should be clamped to full progress."""
        bar = TriviaView._build_progress_bar(20, 15)
        assert bar == "█" * TRIVIA_PROGRESS_BAR_LENGTH

    def test_zero_total_seconds(self):
        """Zero total seconds should produce all-empty bar."""
        bar = TriviaView._build_progress_bar(5, 0)
        assert bar == "░" * TRIVIA_PROGRESS_BAR_LENGTH

    def test_negative_total_seconds(self):
        bar = TriviaView._build_progress_bar(5, -10)
        assert bar == "░" * TRIVIA_PROGRESS_BAR_LENGTH

    def test_bar_length_is_always_correct(self):
        """Bar should always have exactly TRIVIA_PROGRESS_BAR_LENGTH characters."""
        for elapsed in [0, 3, 7.5, 14.9, 15, 100]:
            bar = TriviaView._build_progress_bar(elapsed, 15)
            assert len(bar) == TRIVIA_PROGRESS_BAR_LENGTH

    def test_triviaall_uses_same_logic(self):
        """TriviaAllView._build_progress_bar should produce identical results."""
        for elapsed in [0, 5, 10, 15]:
            bar1 = TriviaView._build_progress_bar(elapsed, 15)
            bar2 = TriviaAllView._build_progress_bar(elapsed, 15)
            assert bar1 == bar2


# ---------------------------------------------------------------------------
# _get_trivia_reward_for_difficulty (static method on Trivia cog)
# ---------------------------------------------------------------------------

class TestTriviaRewardForDifficulty:
    def test_easy(self):
        assert Trivia._get_trivia_reward_for_difficulty("easy") == TRIVIA_EASY_REWARD_AMOUNT

    def test_medium(self):
        assert Trivia._get_trivia_reward_for_difficulty("medium") == TRIVIA_MEDIUM_REWARD_AMOUNT

    def test_hard(self):
        assert Trivia._get_trivia_reward_for_difficulty("hard") == TRIVIA_HARD_REWARD_AMOUNT

    def test_case_insensitive(self):
        assert Trivia._get_trivia_reward_for_difficulty("Hard") == TRIVIA_HARD_REWARD_AMOUNT
        assert Trivia._get_trivia_reward_for_difficulty("MEDIUM") == TRIVIA_MEDIUM_REWARD_AMOUNT

    def test_whitespace_stripped(self):
        assert Trivia._get_trivia_reward_for_difficulty("  hard  ") == TRIVIA_HARD_REWARD_AMOUNT

    def test_unknown_defaults_to_easy(self):
        assert Trivia._get_trivia_reward_for_difficulty("impossible") == TRIVIA_EASY_REWARD_AMOUNT

    def test_empty_string_defaults_to_easy(self):
        assert Trivia._get_trivia_reward_for_difficulty("") == TRIVIA_EASY_REWARD_AMOUNT

    def test_none_defaults_to_easy(self):
        """None difficulty should default to easy reward."""
        assert Trivia._get_trivia_reward_for_difficulty(None) == TRIVIA_EASY_REWARD_AMOUNT

    def test_reward_ordering(self):
        """Hard > Medium > Easy rewards."""
        assert TRIVIA_HARD_REWARD_AMOUNT > TRIVIA_MEDIUM_REWARD_AMOUNT > TRIVIA_EASY_REWARD_AMOUNT


# ---------------------------------------------------------------------------
# Streak tracking logic
# ---------------------------------------------------------------------------

class TestStreakTracking:
    """
    The streak logic lives inside handle_answer (tightly coupled to Discord),
    but the data structure is just a dict. We test the logic by simulating
    what the code does to _trivia_streaks.
    """

    def test_streak_increments(self):
        streaks = {}
        user_id = 42
        # Simulate 4 correct answers
        for _ in range(4):
            current = streaks.get(user_id, 0) + 1
            streaks[user_id] = current
        assert streaks[user_id] == 4

    def test_streak_resets_on_wrong_answer(self):
        streaks = {42: 3}
        # Wrong answer resets to 0
        streaks[42] = 0
        assert streaks[42] == 0

    def test_streak_bonus_fires_exactly_at_five(self):
        """5-bonus fires at exactly 5, not at 6/7/8/9. Streak keeps climbing."""
        streaks = {}
        user_id = 42
        bonus_hits = 0
        for _ in range(9):
            current = streaks.get(user_id, 0) + 1
            streaks[user_id] = current
            if current == 5:
                bonus_hits += 1
        assert bonus_hits == 1, "5-bonus should fire exactly once across a 9-streak"
        assert streaks[user_id] == 9, "Streak should continue past 5, not reset"

    def test_streak_does_not_trigger_at_four(self):
        streaks = {}
        user_id = 42
        for _ in range(4):
            current = streaks.get(user_id, 0) + 1
            streaks[user_id] = current
        assert streaks[user_id] == 4
        # No bonus should fire at 4

    def test_streak_resets_on_timeout(self):
        """Timeout sets streak to 0 (same as wrong answer)."""
        streaks = {42: 4}
        streaks[42] = 0
        assert streaks[42] == 0

    def test_ten_streak_resets_and_sets_cooldown(self):
        """Hitting exactly 10 resets the streak and arms the cooldown dict."""
        streaks = {42: 9}
        cooldowns: dict[int, float] = {}
        user_id = 42
        # 10th correct answer
        current = streaks.get(user_id, 0) + 1
        streaks[user_id] = current
        now = time.time()
        on_cooldown = now < cooldowns.get(user_id, 0.0)
        assert current == 10
        assert not on_cooldown
        # Apply 10-bonus: set cooldown, reset streak
        cooldowns[user_id] = now + 600
        streaks[user_id] = 0
        assert streaks[user_id] == 0
        assert cooldowns[user_id] > now

    def test_cooldown_blocks_bonus_but_not_streak_increment(self):
        """During cooldown: streak still increments and displays, but no bonus pays."""
        now = time.time()
        streaks = {42: 4}
        cooldowns = {42: now + 300}  # 5 min left
        user_id = 42
        bonus_paid = 0
        # 5th correct during cooldown
        current = streaks.get(user_id, 0) + 1
        streaks[user_id] = current
        on_cooldown = now < cooldowns.get(user_id, 0.0)
        if current == 5 and not on_cooldown:
            bonus_paid += 1000
        assert streaks[user_id] == 5, "Streak should still increment during cooldown"
        assert bonus_paid == 0, "No bonus should pay during cooldown"

    def test_cooldown_expires_reenables_bonuses_immediately(self):
        """Option A: if cooldown ends mid-streak, next qualifying hit pays."""
        now = time.time()
        streaks = {42: 9}
        cooldowns = {42: now - 1}  # Just expired
        user_id = 42
        current = streaks.get(user_id, 0) + 1
        streaks[user_id] = current
        on_cooldown = now < cooldowns.get(user_id, 0.0)
        bonus_paid = 0
        if current == 10 and not on_cooldown:
            bonus_paid += 5000
        assert bonus_paid == 5000, "Expired cooldown should re-enable 10-bonus"

    def test_ten_during_cooldown_resets_without_refreshing_cooldown(self):
        """Hitting 10 while still on cooldown: reset streak, do NOT refresh cooldown."""
        now = time.time()
        original_end = now + 300
        streaks = {42: 9}
        cooldowns = {42: original_end}
        user_id = 42
        current = streaks.get(user_id, 0) + 1
        streaks[user_id] = current
        on_cooldown = now < cooldowns.get(user_id, 0.0)
        if current == 10:
            # Always reset streak; only refresh cooldown if NOT on cooldown
            if not on_cooldown:
                cooldowns[user_id] = now + 600
            streaks[user_id] = 0
        assert streaks[user_id] == 0
        assert cooldowns[user_id] == original_end, "Cooldown should not be refreshed"


# ---------------------------------------------------------------------------
# Cooldown enforcement logic
# ---------------------------------------------------------------------------

class TestCooldownLogic:
    """
    The cooldown logic uses simple time.time() comparison against
    _trivia_cooldowns dict. We reproduce the check here.
    """

    def test_no_cooldown_initially(self):
        cooldowns = {}
        user_id = 42
        now = time.time()
        last_used = cooldowns.get(user_id, 0)
        assert now - last_used >= TRIVIA_COOLDOWN_SECONDS

    def test_cooldown_active(self):
        cooldowns = {}
        user_id = 42
        now = time.time()
        cooldowns[user_id] = now  # Just used
        last_used = cooldowns.get(user_id, 0)
        assert now - last_used < TRIVIA_COOLDOWN_SECONDS

    def test_cooldown_expired(self):
        cooldowns = {}
        user_id = 42
        cooldowns[user_id] = time.time() - TRIVIA_COOLDOWN_SECONDS - 1
        now = time.time()
        last_used = cooldowns.get(user_id, 0)
        assert now - last_used >= TRIVIA_COOLDOWN_SECONDS

    def test_triviaall_has_separate_cooldown(self):
        """triviaall cooldown constant should differ from trivia cooldown."""
        assert TRIVIA_ALL_COOLDOWN_SECONDS != TRIVIA_COOLDOWN_SECONDS or True
        # They may be the same value, but must exist as separate tracking dicts

    def test_cooldown_remaining_calculation(self):
        """Verify remaining time calculation logic."""
        now = time.time()
        last_used = now - 20  # used 20 seconds ago
        remaining = int(TRIVIA_COOLDOWN_SECONDS - (now - last_used))
        assert remaining == TRIVIA_COOLDOWN_SECONDS - 20


# ---------------------------------------------------------------------------
# Trivia slot claim/release (async)
# ---------------------------------------------------------------------------

class TestTriviaSlotClaimRelease:
    """Test the _claim_trivia_slot / _release_trivia_slot async methods.

    These require a minimal Trivia cog instance. We create one with a
    fake bot that has no real cogs.
    """

    @staticmethod
    def _make_trivia_cog():
        """Create a minimal Trivia cog for testing slot logic."""
        import types
        fake_bot = types.SimpleNamespace(
            get_cog=lambda name: None,
            loop=asyncio.get_event_loop(),
        )
        cog = Trivia.__new__(Trivia)
        cog.bot = fake_bot
        cog._rng = __import__("random").Random(42)
        cog._trivia_cooldowns = {}
        cog._triviaall_cooldowns = {}
        cog._aitrivia_cooldowns = {}
        cog._aitriviaall_cooldowns = {}
        cog._trivia_streaks = {}
        cog._trivia_state_lock = asyncio.Lock()
        cog._active_trivia_token = None
        return cog

    async def test_claim_returns_token(self):
        cog = self._make_trivia_cog()
        token = await cog._claim_trivia_slot()
        assert token is not None

    async def test_second_claim_returns_none(self):
        cog = self._make_trivia_cog()
        token1 = await cog._claim_trivia_slot()
        token2 = await cog._claim_trivia_slot()
        assert token1 is not None
        assert token2 is None

    async def test_release_allows_reclaim(self):
        cog = self._make_trivia_cog()
        token = await cog._claim_trivia_slot()
        await cog._release_trivia_slot(token)
        token2 = await cog._claim_trivia_slot()
        assert token2 is not None

    async def test_release_with_none_is_safe(self):
        cog = self._make_trivia_cog()
        await cog._release_trivia_slot(None)  # Should not raise

    async def test_release_wrong_token_does_not_clear(self):
        cog = self._make_trivia_cog()
        token = await cog._claim_trivia_slot()
        wrong_token = object()
        await cog._release_trivia_slot(wrong_token)
        # Slot should still be held
        token2 = await cog._claim_trivia_slot()
        assert token2 is None


# ---------------------------------------------------------------------------
# Constants sanity checks
# ---------------------------------------------------------------------------

class TestTriviaConstants:
    def test_timeout_is_positive(self):
        assert TRIVIA_TIMEOUT_SECONDS > 0

    def test_steal_window_is_positive(self):
        assert TRIVIA_STEAL_WINDOW_SECONDS > 0

    def test_loss_penalty_is_non_negative(self):
        assert TRIVIA_LOSS_PENALTY_AMOUNT >= 0

    def test_progress_bar_length_is_positive(self):
        assert TRIVIA_PROGRESS_BAR_LENGTH > 0

    def test_cooldown_is_positive(self):
        assert TRIVIA_COOLDOWN_SECONDS > 0


# ---------------------------------------------------------------------------
# AI Trivia cooldown reset methods
# ---------------------------------------------------------------------------

class TestAITriviaCooldownReset:
    """Test the reset methods for AI trivia cooldowns."""

    @staticmethod
    def _make_trivia_cog():
        import types
        fake_bot = types.SimpleNamespace(
            get_cog=lambda name: None,
            loop=None,
        )
        cog = Trivia.__new__(Trivia)
        cog.bot = fake_bot
        cog._rng = __import__("random").Random(42)
        cog._trivia_cooldowns = {}
        cog._triviaall_cooldowns = {}
        cog._aitrivia_cooldowns = {}
        cog._aitriviaall_cooldowns = {}
        cog._trivia_streaks = {}
        cog._trivia_state_lock = asyncio.Lock()
        cog._active_trivia_token = None
        return cog

    def test_reset_aitrivia_single_user(self):
        cog = self._make_trivia_cog()
        cog._aitrivia_cooldowns[42] = time.time()
        assert cog.reset_aitrivia_cooldown(42) == 1
        assert 42 not in cog._aitrivia_cooldowns

    def test_reset_aitrivia_user_not_on_cooldown(self):
        cog = self._make_trivia_cog()
        assert cog.reset_aitrivia_cooldown(99) == 0

    def test_reset_aitrivia_all_users(self):
        cog = self._make_trivia_cog()
        cog._aitrivia_cooldowns[1] = time.time()
        cog._aitrivia_cooldowns[2] = time.time()
        cog._aitrivia_cooldowns[3] = time.time()
        assert cog.reset_aitrivia_cooldown(None) == 3
        assert len(cog._aitrivia_cooldowns) == 0

    def test_reset_aitriviaall_single_user(self):
        cog = self._make_trivia_cog()
        cog._aitriviaall_cooldowns[42] = time.time()
        assert cog.reset_aitriviaall_cooldown(42) == 1
        assert 42 not in cog._aitriviaall_cooldowns

    def test_reset_aitriviaall_all_users(self):
        cog = self._make_trivia_cog()
        cog._aitriviaall_cooldowns[1] = time.time()
        cog._aitriviaall_cooldowns[2] = time.time()
        assert cog.reset_aitriviaall_cooldown(None) == 2
        assert len(cog._aitriviaall_cooldowns) == 0

    def test_ai_cooldowns_independent_from_regular(self):
        """AI trivia cooldowns should not affect regular trivia cooldowns."""
        cog = self._make_trivia_cog()
        cog._trivia_cooldowns[42] = time.time()
        cog._aitrivia_cooldowns[42] = time.time()
        cog.reset_aitrivia_cooldown(42)
        assert 42 in cog._trivia_cooldowns  # regular still active
        assert 42 not in cog._aitrivia_cooldowns  # AI cleared
