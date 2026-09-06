"""Tests for negative balance economy scenarios using the real ServerLeaderboard."""

import pytest
from utils.ServerLeaderboard import ServerLeaderboard


@pytest.fixture
def leaderboard(tmp_path):
    """Create a real ServerLeaderboard backed by a temp file."""
    data_file = str(tmp_path / "test_leaderboard.json")
    return ServerLeaderboard(data_file=data_file)


async def test_loss_pushes_balance_negative(leaderboard):
    """Start with balance 3, deduct 5 with allow_negative=True -> balance -2."""
    uid = 1001
    await leaderboard.modify_currency(uid, 3)
    result = await leaderboard.modify_currency(uid, -5, allow_negative=True)

    assert result["success"] is True
    assert result["new_balance"] == -2

    stats = await leaderboard.get_user_stats(uid)
    assert stats["currency"] == -2


async def test_loss_without_allow_negative_is_blocked(leaderboard):
    """Start with balance 3, try to deduct 5 without allow_negative -> rejected."""
    uid = 1002
    await leaderboard.modify_currency(uid, 3)
    result = await leaderboard.modify_currency(uid, -5, allow_negative=False)

    assert result["success"] is False
    assert "Insufficient funds" in result["reason"]

    # Balance must remain unchanged at 3
    stats = await leaderboard.get_user_stats(uid)
    assert stats["currency"] == 3


async def test_negative_balance_player_blocked_from_wager(leaderboard):
    """Player with -50 balance tries modify_currency(-100) -> rejected."""
    uid = 1003
    # Force balance to -50 via allow_negative
    await leaderboard.modify_currency(uid, -50, allow_negative=True)

    result = await leaderboard.modify_currency(uid, -100, allow_negative=False)

    assert result["success"] is False

    stats = await leaderboard.get_user_stats(uid)
    assert stats["currency"] == -50


async def test_negative_balance_player_can_receive_winnings(leaderboard):
    """Player with -50 balance receives +100 -> balance is 50."""
    uid = 1004
    await leaderboard.modify_currency(uid, -50, allow_negative=True)

    result = await leaderboard.modify_currency(uid, 100)

    assert result["success"] is True
    assert result["new_balance"] == 50

    stats = await leaderboard.get_user_stats(uid)
    assert stats["currency"] == 50


async def test_consecutive_losses_from_negative_balance(leaderboard):
    """Reproduce reported bug: two consecutive 25-Buck trivia losses.

    Scenario:
    1. Start with 3, lose 25 → should be -22
    2. Lose 25 again → should be -47 (not -24)
    """
    uid = 1010
    await leaderboard.modify_currency(uid, 3)

    # First loss
    result1 = await leaderboard.modify_currency(uid, -25, allow_negative=True)
    assert result1["success"] is True
    assert result1["new_balance"] == -22

    # Second loss — this is the reported bug scenario
    result2 = await leaderboard.modify_currency(uid, -25, allow_negative=True)
    assert result2["success"] is True
    assert result2["previous_balance"] == -22
    assert result2["new_balance"] == -47  # NOT -24


async def test_repeated_losses_accumulate_correctly(leaderboard):
    """Multiple consecutive losses should all fully apply with allow_negative."""
    uid = 1011
    await leaderboard.modify_currency(uid, 10)

    expected = 10
    for _ in range(5):
        expected -= 25
        result = await leaderboard.modify_currency(uid, -25, allow_negative=True)
        assert result["success"] is True
        assert result["new_balance"] == expected

    # After 5 losses: 10 - (5 * 25) = -115
    stats = await leaderboard.get_user_stats(uid)
    assert stats["currency"] == -115


async def test_loss_penalty_not_clamped_when_already_negative(leaderboard):
    """A player already at -100 who loses 25 more should go to -125."""
    uid = 1012
    await leaderboard.modify_currency(uid, -100, allow_negative=True)

    result = await leaderboard.modify_currency(uid, -25, allow_negative=True)
    assert result["success"] is True
    assert result["new_balance"] == -125

    stats = await leaderboard.get_user_stats(uid)
    assert stats["currency"] == -125


async def test_full_cycle_earn_lose_to_negative_earn_back(leaderboard):
    """Full cycle: earn 100, lose 150 (allow_negative) -> -50, earn 200 -> 150."""
    uid = 1005

    # Earn 100
    result = await leaderboard.modify_currency(uid, 100)
    assert result["success"] is True
    assert result["new_balance"] == 100

    # Lose 150 with allow_negative
    result = await leaderboard.modify_currency(uid, -150, allow_negative=True)
    assert result["success"] is True
    assert result["new_balance"] == -50

    # Earn 200
    result = await leaderboard.modify_currency(uid, 200)
    assert result["success"] is True
    assert result["new_balance"] == 150

    stats = await leaderboard.get_user_stats(uid)
    assert stats["currency"] == 150
