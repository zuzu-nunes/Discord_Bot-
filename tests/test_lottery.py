import types
import pytest

from tests.conftest import (
    FakeLeaderboardCog,
    FakeMember,
    FakeServerLeaderboard,
)
from utils.rng import create_rng


# ---------------------------------------------------------------------------
# Lightweight fakes specific to lottery draw tests
# ---------------------------------------------------------------------------

class FakeGuild:
    def __init__(self, members: dict[int, FakeMember], guild_id: int = 1):
        self.id = guild_id
        self._members = members

    def get_member(self, user_id: int):
        return self._members.get(int(user_id))


class FakeChannel:
    def __init__(self, guild: FakeGuild):
        self.guild = guild
        self.sent_messages = []

    async def send(self, content=None, *, embed=None):
        self.sent_messages.append({"content": content, "embed": embed})


class _WinRollThenReal:
    """Returns a fixed value for the first call (win_roll), then delegates to real random."""
    def __init__(self, first_result: int):
        self._first_result = first_result
        self._called = False

    def __call__(self, a, b):
        import random
        if not self._called:
            self._called = True
            return self._first_result
        return random._inst.randint(a, b)


# ---------------------------------------------------------------------------
# Fixture: builds a Lottery cog wired to fakes (no file I/O, no task loop)
# ---------------------------------------------------------------------------

@pytest.fixture
def lottery_env():
    def _factory(
        *,
        tickets: list[dict] | None = None,
        pot: int = 1000,
        balances: dict[int, int] | None = None,
    ):
        # Derive player set from tickets
        player_ids = list({t["user_id"] for t in (tickets or [])})
        effective_balances = balances or {pid: 10_000 for pid in player_ids}

        members = {pid: FakeMember(pid, f"Player{pid}") for pid in player_ids}
        guild = FakeGuild(members)
        channel = FakeChannel(guild)

        server_leaderboard = FakeServerLeaderboard(effective_balances)
        leaderboard_cog = FakeLeaderboardCog(server_leaderboard)

        bot = types.SimpleNamespace(get_cog=lambda name: leaderboard_cog if name == "Leaderboard" else None)

        # Import the cog class but bypass __init__ (it starts a task loop & loads files)
        from cogs.lottery import Lottery
        cog = object.__new__(Lottery)
        cog.bot = bot
        cog._rng = create_rng()
        cog.data = {
            "pot": pot,
            "ticket_price": 100,
            "tickets": list(tickets or []),
            "channel_id": 999,
        }
        # Stub out save_data so no file I/O happens
        cog.save_data = lambda: None

        return {
            "cog": cog,
            "channel": channel,
            "leaderboard_cog": leaderboard_cog,
            "server_leaderboard": server_leaderboard,
            "members": members,
        }

    return _factory


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_draw_no_tickets_sends_rollover(lottery_env):
    """When no tickets were sold, the pot rolls over with no audit entries."""
    env = lottery_env(tickets=[], pot=5000)
    cog = env["cog"]
    channel = env["channel"]

    await cog._run_draw([channel])

    assert len(channel.sent_messages) == 1
    embed = channel.sent_messages[0]["embed"]
    assert "ROLL OVER" in embed.description
    assert cog.data["pot"] == 5000 + 500000  # Pot + daily injection


@pytest.mark.asyncio
async def test_draw_no_winner_records_losses(lottery_env, monkeypatch):
    """No exact match and no partial matches → every player gets a loss audit."""
    tickets = [
        {"user_id": 1, "number": "0000001"},
        {"user_id": 1, "number": "0000002"},
        {"user_id": 2, "number": "0000003"},
    ]
    env = lottery_env(tickets=tickets, pot=1300)
    cog = env["cog"]
    channel = env["channel"]
    lb = env["leaderboard_cog"]
    sl = env["server_leaderboard"]

    # Draw 99999 — no ticket matches even the last digit, so all pure losses.
    monkeypatch.setattr(cog._rng, "randint", lambda a, b: 99999)

    await cog._run_draw([channel])

    assert len(channel.sent_messages) == 1
    embed = channel.sent_messages[0]["embed"]
    assert "ROLLS OVER" in embed.description

    # Two unique players → two loss audit rows.
    assert len(lb.audit_rows) == 2
    for row in lb.audit_rows:
        assert row["game_key"] == "lottery"
        assert row["amount_delta"] == 0
        assert "loss_no_match" in row["outcome"]

    assert len(sl.record_calls) == 2
    assert all(call[1] == "lottery" and call[2] is False for call in sl.record_calls)

    assert cog.data["tickets"] == []
    assert cog.data["pot"] == 1300 + 500000  # Pot + daily injection

    # No consolation winners → a "Partial Matches: None" field instead.
    part_field = next((f for f in embed.fields if "Partial" in f.name), None)
    assert part_field is not None and "None" in part_field.value


@pytest.mark.asyncio
async def test_draw_winner_pays_out_and_records(lottery_env, monkeypatch):
    """When the roll is 1, the winner gets paid and both win/loss audits are created."""
    tickets = [
        {"user_id": 1, "number": "0011111"},
        {"user_id": 2, "number": "0022222"},
        {"user_id": 3, "number": "0033333"},
    ]
    env = lottery_env(tickets=tickets, pot=3000, balances={1: 5000, 2: 5000, 3: 5000})
    cog = env["cog"]
    channel = env["channel"]
    lb = env["leaderboard_cog"]
    sl = env["server_leaderboard"]

    # Draw 22222 — user 2's exact number wins; the others share no trailing
    # digit with it (1≠2, 3≠2), so they're clean losses.
    monkeypatch.setattr(cog._rng, "randint", lambda a, b: 22222)

    await cog._run_draw([channel])

    assert len(channel.sent_messages) == 1
    embed_msg = channel.sent_messages[0]
    embed = embed_msg["embed"]
    assert "JACKPOT" in embed.description
    assert "<@2>" in embed.description

    # Winner gets the pot
    assert sl.balances[2] == 5000 + 3000

    # 1 win audit (user 2) + 2 loss audits (users 1 and 3)
    assert len(lb.audit_rows) == 3
    win_rows = [r for r in lb.audit_rows if r["outcome"] == "win_jackpot"]
    loss_rows = [r for r in lb.audit_rows if "loss_no_match" in r["outcome"]]
    assert len(win_rows) == 1
    assert win_rows[0]["user_id"] == 2
    assert win_rows[0]["amount_delta"] == 3000
    assert len(loss_rows) == 2

    wins = [c for c in sl.record_calls if c[2] is True]
    losses = [c for c in sl.record_calls if c[2] is False]
    assert len(wins) == 1 and wins[0][0] == 2
    assert len(losses) == 2

    # Pot reset, tickets cleared
    assert cog.data["pot"] == 1000 + 500000  # Initial pot + daily injection
    assert cog.data["tickets"] == []


@pytest.mark.asyncio
async def test_draw_winner_uses_real_balances_in_audit(lottery_env, monkeypatch):
    """Winner audit entry should contain actual balance_before/after, not zeros."""
    tickets = [{"user_id": 1, "number": "0055555"}]
    env = lottery_env(tickets=tickets, pot=2000, balances={1: 8000})
    cog = env["cog"]
    lb = env["leaderboard_cog"]

    monkeypatch.setattr(cog._rng, "randint", lambda a, b: 55555)

    await cog._run_draw([env["channel"]])

    assert len(lb.audit_rows) == 1
    row = lb.audit_rows[0]
    assert row["balance_before"] == 8000
    assert row["balance_after"] == 10000
    assert row["amount_delta"] == 2000


@pytest.mark.asyncio
async def test_draw_multiple_winners_split_pot(lottery_env, monkeypatch):
    """If two players hold the same winning number, they split the pot."""
    tickets = [
        {"user_id": 1, "number": "0077777"},
        {"user_id": 2, "number": "0077777"},
    ]
    env = lottery_env(tickets=tickets, pot=4000, balances={1: 1000, 2: 1000})
    cog = env["cog"]
    lb = env["leaderboard_cog"]
    sl = env["server_leaderboard"]

    monkeypatch.setattr(cog._rng, "randint", lambda a, b: 77777)

    await cog._run_draw([env["channel"]])

    # Both win 2000 each
    assert sl.balances[1] == 3000
    assert sl.balances[2] == 3000

    # Both get win audits, no loss audits
    assert len(lb.audit_rows) == 2
    assert all(r["outcome"] == "win_jackpot" for r in lb.audit_rows)
    assert all(r["amount_delta"] == 2000 for r in lb.audit_rows)


@pytest.mark.asyncio
async def test_draw_no_leaderboard_cog_still_sends_result(lottery_env, monkeypatch):
    """If the Leaderboard cog is missing, the draw should still announce results."""
    tickets = [{"user_id": 1, "number": "0012345"}]
    env = lottery_env(tickets=tickets, pot=1500)
    cog = env["cog"]
    channel = env["channel"]

    # Remove leaderboard cog
    cog.bot = types.SimpleNamespace(get_cog=lambda name: None)

    # Draw 00002 — ticket 12345 doesn't match, so it's a rollover, and with no
    # leaderboard cog nothing is credited but the draw still announces.
    monkeypatch.setattr(cog._rng, "randint", lambda a, b: 2)

    await cog._run_draw([channel])

    assert len(channel.sent_messages) == 1
    assert "ROLLS OVER" in channel.sent_messages[0]["embed"].description


@pytest.mark.asyncio
async def test_draw_member_not_in_guild_still_works(lottery_env, monkeypatch):
    """If guild.get_member returns None (user left), draw should still complete."""
    tickets = [{"user_id": 999, "number": "0044444"}]
    env = lottery_env(tickets=tickets, pot=1200)
    cog = env["cog"]
    channel = env["channel"]
    lb = env["leaderboard_cog"]

    # User 999 is NOT in the guild members dict, so get_member returns None
    monkeypatch.setattr(cog._rng, "randint", _WinRollThenReal(2))

    await cog._run_draw([channel])

    assert len(channel.sent_messages) == 1
    assert len(lb.audit_rows) == 1
    assert lb.audit_rows[0]["user_id"] == 999


# ---------------------------------------------------------------------------
# Lottery helper function tests
# ---------------------------------------------------------------------------


def test_format_minutes_under_60():
    from cogs.lottery import _format_minutes
    assert _format_minutes(30) == "30 minutes"
    assert _format_minutes(1) == "1 minute"
    assert _format_minutes(45) == "45 minutes"


def test_format_minutes_exact_hours():
    from cogs.lottery import _format_minutes
    assert _format_minutes(60) == "1 hour"
    assert _format_minutes(120) == "2 hours"
    assert _format_minutes(180) == "3 hours"


def test_format_minutes_mixed():
    from cogs.lottery import _format_minutes
    assert _format_minutes(90) == "1 hour 30 minutes"
    assert _format_minutes(150) == "2 hours 30 minutes"
    assert _format_minutes(61) == "1 hour 1 minute"


def test_build_reminder_times_returns_correct_count():
    from cogs.lottery import _build_reminder_times, REMINDER_MINUTES_BEFORE
    times = _build_reminder_times()
    assert len(times) == len(REMINDER_MINUTES_BEFORE)
    # All should be datetime.time objects
    import datetime
    assert all(isinstance(t, datetime.time) for t in times)
