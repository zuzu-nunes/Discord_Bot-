"""Tests for the poker persistent table (continue) system."""
import types

import pytest

from tests.conftest import (
    FakeChannel,
    FakeInteraction,
    FakeLeaderboardCog,
    FakeMember,
    FakeMessage,
    FakeServerLeaderboard,
    FakeBot,
)


# ── Helpers ──────────────────────────────────────────────────────────

def _make_continue_view(player_ids, *, buy_in=100, balances=None):
    """Build a PokerContinueView with fake dependencies."""
    from cogs.poker import PokerContinueView

    effective_balances = balances or {int(pid): 10_000 for pid in player_ids}
    server_leaderboard = FakeServerLeaderboard(effective_balances)
    leaderboard_cog = FakeLeaderboardCog(server_leaderboard)
    bot = FakeBot(leaderboard_cog)
    channel = FakeChannel()
    async def _fake_start_match(ch, players, pot, buy_in):
        pass  # stub — actual game launch tested via integration
    poker_cog = types.SimpleNamespace(bot=bot, _active_poker_lobbies={},
                                      start_poker_match=_fake_start_match)

    members = {int(pid): FakeMember(int(pid), f"P{pid}") for pid in player_ids}
    audit_ids = {int(pid): f"PKR{pid:04d}" for pid in player_ids}

    view = PokerContinueView(poker_cog, channel, members, audit_ids, buy_in)
    view.message = FakeMessage()

    return {
        "view": view,
        "server_leaderboard": server_leaderboard,
        "leaderboard_cog": leaderboard_cog,
        "poker_cog": poker_cog,
        "channel": channel,
        "members": members,
    }


# ── Showdown → continue transition ──────────────────────────────────

@pytest.mark.asyncio
async def test_showdown_creates_continue_view(poker_env):
    """After a normal showdown the table should send a continue message."""
    env = poker_env([1, 2], buy_in=100, use_channel=True)
    view = env["view"]
    channel = env["channel"]

    # Play four rounds of check/check to reach showdown
    for _ in range(4):
        await view.process_action(FakeInteraction(1), "call")
        await view.process_action(FakeInteraction(2), "call")

    assert view.stage == 4
    # A continue message should have been sent to the channel
    assert len(channel.sent_messages) >= 1
    cont_msg = channel.sent_messages[-1]
    assert cont_msg["view"] is not None  # PokerContinueView attached


@pytest.mark.asyncio
async def test_showdown_registers_continue_in_active_lobbies(poker_env):
    """The continue view should be registered in _active_poker_lobbies."""
    env = poker_env([1, 2], buy_in=100, use_channel=True)
    view = env["view"]
    poker_cog = env["poker_cog"]

    for _ in range(4):
        await view.process_action(FakeInteraction(1), "call")
        await view.process_action(FakeInteraction(2), "call")

    assert 1 in poker_cog._active_poker_lobbies  # channel_id=1


# ── Continue button ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_continue_commits_previous_player():
    env = _make_continue_view([1, 2])
    view = env["view"]

    assert 1 in view._pending
    await view.continue_btn.callback(FakeInteraction(1))

    assert 1 in view.players
    assert 1 not in view._pending


@pytest.mark.asyncio
async def test_continue_rejects_non_previous_player():
    env = _make_continue_view([1, 2])
    view = env["view"]

    interaction = FakeInteraction(99)
    await view.continue_btn.callback(interaction)

    assert 99 not in view.players
    # Should get an error message (ephemeral)
    assert interaction.response.messages


@pytest.mark.asyncio
async def test_continue_rejects_insufficient_funds():
    env = _make_continue_view([1, 2], buy_in=100, balances={1: 50, 2: 10_000})
    view = env["view"]

    interaction = FakeInteraction(1)
    await view.continue_btn.callback(interaction)

    assert 1 not in view.players
    assert 1 in view._pending  # still pending


# ── Join button ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_join_adds_new_player():
    env = _make_continue_view([1, 2])
    view = env["view"]

    interaction = FakeInteraction(3)
    # Need to add balance for player 3
    env["server_leaderboard"].balances[3] = 10_000

    await view.join_btn.callback(interaction)

    assert 3 in view.players
    assert 3 not in view._pending


@pytest.mark.asyncio
async def test_join_rejects_previous_player():
    """Previous players should use Continue, not Join."""
    env = _make_continue_view([1, 2])
    view = env["view"]

    interaction = FakeInteraction(1)
    await view.join_btn.callback(interaction)

    assert 1 not in view.players  # not committed
    assert 1 in view._pending  # still pending
    assert interaction.response.messages  # error message


@pytest.mark.asyncio
async def test_join_rejects_already_committed():
    env = _make_continue_view([1, 2])
    view = env["view"]

    # First, commit via continue
    await view.continue_btn.callback(FakeInteraction(1))
    assert 1 in view.players

    # Try to join again
    interaction = FakeInteraction(1)
    await view.join_btn.callback(interaction)
    assert interaction.response.messages  # error


# ── Leave button ─────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_leave_removes_pending_player():
    env = _make_continue_view([1, 2])
    view = env["view"]

    await view.leave_btn.callback(FakeInteraction(1))

    assert 1 not in view._pending
    assert 1 not in view.players


@pytest.mark.asyncio
async def test_leave_removes_committed_player():
    env = _make_continue_view([1, 2])
    view = env["view"]

    # Commit first
    await view.continue_btn.callback(FakeInteraction(1))
    assert 1 in view.players

    # Leave
    await view.leave_btn.callback(FakeInteraction(1))
    assert 1 not in view.players


@pytest.mark.asyncio
async def test_leave_shows_audit_id():
    env = _make_continue_view([1, 2])
    view = env["view"]

    interaction = FakeInteraction(1)
    await view.leave_btn.callback(interaction)

    # Check that the audit ID was shown
    msgs = interaction.response.messages
    assert any("PKR0001" in str(m.get("content", "")) for m in msgs)


@pytest.mark.asyncio
async def test_leave_all_closes_table():
    env = _make_continue_view([1, 2])
    view = env["view"]

    await view.leave_btn.callback(FakeInteraction(1))
    await view.leave_btn.callback(FakeInteraction(2))

    assert view._cancelled


# ── Deal button ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_deal_requires_two_players():
    env = _make_continue_view([1, 2])
    view = env["view"]

    # Only one player commits
    await view.continue_btn.callback(FakeInteraction(1))

    interaction = FakeInteraction(1)
    await view.deal_btn.callback(interaction)

    # Should fail — need 2 players
    assert not view._started


@pytest.mark.asyncio
async def test_deal_rejects_non_committed_player():
    env = _make_continue_view([1, 2])
    view = env["view"]

    # Player 1 commits, player 2 tries to deal without committing
    await view.continue_btn.callback(FakeInteraction(1))
    await view.continue_btn.callback(FakeInteraction(2))

    # A non-committed player (3) tries to deal
    env["server_leaderboard"].balances[3] = 10_000
    await view.join_btn.callback(FakeInteraction(3))

    interaction = FakeInteraction(99)  # random user
    await view.deal_btn.callback(interaction)

    assert not view._started


@pytest.mark.asyncio
async def test_deal_removes_insufficient_players():
    """Players who can no longer afford the buy-in are removed at deal time."""
    env = _make_continue_view([1, 2, 3], buy_in=100,
                              balances={1: 10_000, 2: 10_000, 3: 10_000})
    view = env["view"]

    await view.continue_btn.callback(FakeInteraction(1))
    await view.continue_btn.callback(FakeInteraction(2))
    await view.continue_btn.callback(FakeInteraction(3))

    # Drain player 3's funds before deal
    env["server_leaderboard"].balances[3] = 0

    interaction = FakeInteraction(1)
    await view.deal_btn.callback(interaction)

    # Player 3 should have been removed, and since 2 remain, game restarts
    assert 3 not in view.players


# ── Timeout ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_timeout_with_enough_players_deals():
    env = _make_continue_view([1, 2])
    view = env["view"]

    await view.continue_btn.callback(FakeInteraction(1))
    await view.continue_btn.callback(FakeInteraction(2))

    await view.on_timeout()

    assert view._started


@pytest.mark.asyncio
async def test_timeout_without_enough_players_closes():
    env = _make_continue_view([1, 2])
    view = env["view"]

    # Only one commits
    await view.continue_btn.callback(FakeInteraction(1))

    await view.on_timeout()

    assert view._cancelled
    assert not view._started


# ── Embed building ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_lobby_embed_shows_committed_and_pending():
    env = _make_continue_view([1, 2, 3])
    view = env["view"]

    await view.continue_btn.callback(FakeInteraction(1))

    embed = view._build_lobby_embed()
    desc = embed.description
    assert "1" in desc and "committed" in desc.lower()
    assert "2" in desc and "deciding" in desc.lower()
