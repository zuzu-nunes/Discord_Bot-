"""Edge-case tests for the Lottery cog.

Covers:
- Pot remainder distribution (uneven split among winners)
- Audit field truncation when lines exceed 1024 chars
- _resolve_member searching across multiple guilds
- Ticket deduplication concern (quick-pick can produce duplicates)
"""

import types

import pytest

from tests.conftest import (
    FakeLeaderboardCog,
    FakeMember,
    FakeServerLeaderboard,
)
from utils.rng import create_rng


# ---------------------------------------------------------------------------
# Lightweight fakes
# ---------------------------------------------------------------------------

class FakeGuild:
    def __init__(self, members: dict[int, FakeMember], guild_id: int = 1):
        self.id = guild_id
        self._members = members

    def get_member(self, user_id: int):
        return self._members.get(int(user_id))


class FakeChannel:
    def __init__(self, guild: FakeGuild, channel_id: int = 100):
        self.id = channel_id
        self.guild = guild
        self.sent_messages = []

    async def send(self, content=None, *, embed=None):
        self.sent_messages.append({"content": content, "embed": embed})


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
        guilds: list[FakeGuild] | None = None,
        channels: list[FakeChannel] | None = None,
    ):
        player_ids = list({t["user_id"] for t in (tickets or [])})
        effective_balances = balances or {pid: 10_000 for pid in player_ids}

        if guilds is None and channels is None:
            members = {pid: FakeMember(pid, f"Player{pid}") for pid in player_ids}
            guild = FakeGuild(members)
            channels = [FakeChannel(guild)]

        server_leaderboard = FakeServerLeaderboard(effective_balances)
        leaderboard_cog = FakeLeaderboardCog(server_leaderboard)

        bot = types.SimpleNamespace(
            get_cog=lambda name: leaderboard_cog if name == "Leaderboard" else None,
        )

        from cogs.lottery import Lottery
        cog = object.__new__(Lottery)
        cog.bot = bot
        cog._rng = create_rng()
        cog.data = {
            "pot": pot,
            "ticket_price": 100,
            "tickets": list(tickets or []),
            "channel_ids": [ch.id for ch in channels],
        }
        cog.save_data = lambda: None

        return {
            "cog": cog,
            "channels": channels,
            "leaderboard_cog": leaderboard_cog,
            "server_leaderboard": server_leaderboard,
        }

    return _factory


# ===========================================================================
# 1. Pot remainder distribution
# ===========================================================================

class TestPotRemainderDistribution:
    """When the pot doesn't divide evenly, first winner(s) get +1 extra buck."""

    @pytest.mark.asyncio
    async def test_remainder_distributed_to_first_winners(self, lottery_env, monkeypatch):
        """Pot=1001, 3 winners: first gets 334, others get 333 each."""
        tickets = [
            {"user_id": 1, "number": "0099999"},
            {"user_id": 2, "number": "0099999"},
            {"user_id": 3, "number": "0099999"},
        ]
        env = lottery_env(tickets=tickets, pot=1001, balances={1: 0, 2: 0, 3: 0})
        cog = env["cog"]
        sl = env["server_leaderboard"]

        # New model: a winning number is drawn; exact-number holders win.
        monkeypatch.setattr(cog._rng, "randint", lambda a, b: int(tickets[0]["number"]))

        await cog._run_draw(env["channels"])

        # 1001 // 3 = 333, remainder = 2 -> first two winners get 334, third gets 333
        payouts = sorted(sl.balances.values(), reverse=True)
        assert payouts == [334, 334, 333]
        assert sum(sl.balances.values()) == 1001

    @pytest.mark.asyncio
    async def test_remainder_zero_when_evenly_divisible(self, lottery_env, monkeypatch):
        """Pot=3000, 3 winners: each gets exactly 1000."""
        tickets = [
            {"user_id": 1, "number": "0011111"},
            {"user_id": 2, "number": "0011111"},
            {"user_id": 3, "number": "0011111"},
        ]
        env = lottery_env(tickets=tickets, pot=3000, balances={1: 0, 2: 0, 3: 0})
        cog = env["cog"]
        sl = env["server_leaderboard"]

        # New model: a winning number is drawn; exact-number holders win.
        monkeypatch.setattr(cog._rng, "randint", lambda a, b: int(tickets[0]["number"]))

        await cog._run_draw(env["channels"])

        assert sl.balances[1] == 1000
        assert sl.balances[2] == 1000
        assert sl.balances[3] == 1000

    @pytest.mark.asyncio
    async def test_remainder_one_with_two_winners(self, lottery_env, monkeypatch):
        """Pot=101, 2 winners: first gets 51, second gets 50."""
        tickets = [
            {"user_id": 10, "number": "0055555"},
            {"user_id": 20, "number": "0055555"},
        ]
        env = lottery_env(tickets=tickets, pot=101, balances={10: 0, 20: 0})
        cog = env["cog"]
        lb = env["leaderboard_cog"]
        sl = env["server_leaderboard"]

        # New model: a winning number is drawn; exact-number holders win.
        monkeypatch.setattr(cog._rng, "randint", lambda a, b: int(tickets[0]["number"]))

        await cog._run_draw(env["channels"])

        # One winner gets 51, the other gets 50
        payouts = sorted(sl.balances.values(), reverse=True)
        assert payouts == [51, 50]
        assert sum(sl.balances.values()) == 101

        # Audit entries should reflect different amounts
        win_deltas = sorted([r["amount_delta"] for r in lb.audit_rows if r["outcome"] == "win_jackpot"], reverse=True)
        assert win_deltas == [51, 50]

    @pytest.mark.asyncio
    async def test_single_winner_gets_full_pot(self, lottery_env, monkeypatch):
        """Solo winner: remainder is 0, gets exactly pot amount."""
        tickets = [{"user_id": 42, "number": "0012345"}]
        env = lottery_env(tickets=tickets, pot=7777, balances={42: 500})
        cog = env["cog"]
        sl = env["server_leaderboard"]

        # New model: a winning number is drawn; exact-number holders win.
        monkeypatch.setattr(cog._rng, "randint", lambda a, b: int(tickets[0]["number"]))

        await cog._run_draw(env["channels"])

        assert sl.balances[42] == 500 + 7777


# ===========================================================================
# 2. Audit field truncation
# ===========================================================================

class _WinRollNotOne:
    """Returns a non-1 value for the first call (the win roll), then delegates."""
    def __init__(self):
        self._first = True

    def __call__(self, a, b):
        import random
        if self._first:
            self._first = False
            return 2  # Not 1, so no winner
        return random._inst.randint(a, b)


class TestPartialMatchFieldTruncation:
    """When many tickets win consolation prizes, the 'Partial-Match Winners'
    field can exceed Discord's 1024-char limit and is truncated + summarized.
    Drawing 00000 makes every ticket ending in 0 a depth-1 consolation winner."""

    def _suffix0_tickets(self, n):
        # Each number ends in 0 (matches the drawn 00000's last digit) but is
        # not exactly 00000, so each is a depth-1 consolation win.
        return [{"user_id": i, "number": f"{i:04d}0"} for i in range(1, n + 1)]

    @pytest.mark.asyncio
    async def test_partial_field_truncated_when_many_winners(self, lottery_env, monkeypatch):
        tickets = self._suffix0_tickets(60)
        balances = {i: 10_000 for i in range(1, 61)}
        env = lottery_env(tickets=tickets, pot=50000, balances=balances)
        cog = env["cog"]
        channels = env["channels"]
        monkeypatch.setattr(cog._rng, "randint", lambda a, b: 0)  # draws 00000

        await cog._run_draw(channels)

        embed = channels[0].sent_messages[0]["embed"]
        field = next((f for f in embed.fields if "Partial" in f.name), None)
        assert field is not None
        assert len(field.value) <= 1024

    @pytest.mark.asyncio
    async def test_partial_field_contains_summary_when_truncated(self, lottery_env, monkeypatch):
        tickets = self._suffix0_tickets(60)
        balances = {i: 10_000 for i in range(1, 61)}
        env = lottery_env(tickets=tickets, pot=50000, balances=balances)
        cog = env["cog"]
        channels = env["channels"]
        monkeypatch.setattr(cog._rng, "randint", lambda a, b: 0)

        await cog._run_draw(channels)

        embed = channels[0].sent_messages[0]["embed"]
        field = next((f for f in embed.fields if "Partial" in f.name), None)
        assert field is not None and "total" in field.value

    @pytest.mark.asyncio
    async def test_partial_field_not_truncated_when_short(self, lottery_env, monkeypatch):
        tickets = [{"user_id": 1, "number": "0000010"}, {"user_id": 2, "number": "0000020"}]
        env = lottery_env(tickets=tickets, pot=1000)
        cog = env["cog"]
        channels = env["channels"]
        monkeypatch.setattr(cog._rng, "randint", lambda a, b: 0)

        await cog._run_draw(channels)

        embed = channels[0].sent_messages[0]["embed"]
        field = next((f for f in embed.fields if "Partial" in f.name), None)
        assert field is not None and "total" not in field.value


# ===========================================================================
# 3. _resolve_member across multiple guilds
# ===========================================================================

class TestResolveMember:
    """_resolve_member should search across all guilds tied to lottery channels."""

    def _make_cog(self):
        from cogs.lottery import Lottery
        cog = object.__new__(Lottery)
        cog.bot = types.SimpleNamespace(get_cog=lambda name: None)
        cog._rng = create_rng()
        cog.data = {"pot": 0, "ticket_price": 100, "tickets": [], "channel_ids": []}
        cog.save_data = lambda: None
        return cog

    def test_finds_member_in_first_guild(self):
        cog = self._make_cog()
        m1 = FakeMember(42, "Alice")
        g1 = FakeGuild({42: m1}, guild_id=1)
        ch1 = FakeChannel(g1, channel_id=100)

        result = cog._resolve_member(42, [ch1])
        assert result is m1

    def test_finds_member_in_second_guild(self):
        """User is only in the second guild; should still be found."""
        cog = self._make_cog()
        g1 = FakeGuild({}, guild_id=1)
        m2 = FakeMember(42, "Alice")
        g2 = FakeGuild({42: m2}, guild_id=2)
        ch1 = FakeChannel(g1, channel_id=100)
        ch2 = FakeChannel(g2, channel_id=200)

        result = cog._resolve_member(42, [ch1, ch2])
        assert result is m2

    def test_returns_none_when_not_in_any_guild(self):
        cog = self._make_cog()
        g1 = FakeGuild({}, guild_id=1)
        g2 = FakeGuild({}, guild_id=2)
        ch1 = FakeChannel(g1, channel_id=100)
        ch2 = FakeChannel(g2, channel_id=200)

        result = cog._resolve_member(999, [ch1, ch2])
        assert result is None

    def test_skips_duplicate_guild_ids(self):
        """Two channels in the same guild should only query get_member once."""
        cog = self._make_cog()
        call_count = 0

        class CountingGuild:
            id = 1
            def get_member(self, uid):
                nonlocal call_count
                call_count += 1
                return None

        g = CountingGuild()
        ch1 = FakeChannel.__new__(FakeChannel)
        ch1.guild = g
        ch1.id = 100
        ch2 = FakeChannel.__new__(FakeChannel)
        ch2.guild = g
        ch2.id = 200

        cog._resolve_member(42, [ch1, ch2])
        assert call_count == 1, "Should only call get_member once per unique guild"

    def test_returns_first_match_across_guilds(self):
        """If user is in multiple guilds, the first guild's member is returned."""
        cog = self._make_cog()
        m1 = FakeMember(42, "Alice-Guild1")
        m2 = FakeMember(42, "Alice-Guild2")
        g1 = FakeGuild({42: m1}, guild_id=1)
        g2 = FakeGuild({42: m2}, guild_id=2)
        ch1 = FakeChannel(g1, channel_id=100)
        ch2 = FakeChannel(g2, channel_id=200)

        result = cog._resolve_member(42, [ch1, ch2])
        assert result is m1


# ===========================================================================
# 4. Ticket deduplication concern — quick-pick can produce duplicates
# ===========================================================================

class TestTicketDeduplication:
    """Quick-pick numbers within a single purchase are deduplicated via
    random.sample so a user cannot receive the same number twice in one buy."""

    def test_quick_picks_are_unique_within_a_batch(self, lottery_env):
        """A single batch never hands out the same number twice.

        Behavioural rather than source-inspecting: generation moved into
        `_quick_picks` (shared with Free Ticket Sunday), and grepping a
        method body for "sample" broke the moment it did.
        """
        cog = lottery_env()["cog"]
        picks = cog._quick_picks(500)
        assert len(picks) == 500
        assert len(set(picks)) == 500
        from utils.constants import LOTTERY_DIGITS
        assert all(len(p) == LOTTERY_DIGITS and p.isdigit() for p in picks)

    def test_quick_picks_handle_the_edges(self, lottery_env):
        from cogs.lottery import LOTTERY_NUMBER_SPACE

        cog = lottery_env()["cog"]
        assert cog._quick_picks(0) == []
        assert cog._quick_picks(-1) == []
        # Past the size of the number space, uniqueness is impossible — the
        # fallback must still produce the requested count rather than raise.
        picks = cog._quick_picks(LOTTERY_NUMBER_SPACE + 5)
        assert len(picks) == LOTTERY_NUMBER_SPACE + 5

    @pytest.mark.asyncio
    async def test_duplicate_numbers_across_users_both_win(self, lottery_env, monkeypatch):
        """Two users holding the same number both share the jackpot."""
        tickets = [
            {"user_id": 1, "number": "0000042"},
            {"user_id": 2, "number": "0000042"},
        ]
        env = lottery_env(tickets=tickets, pot=2000, balances={1: 0, 2: 0})
        cog = env["cog"]
        sl = env["server_leaderboard"]
        lb = env["leaderboard_cog"]

        # New model: a winning number is drawn; exact-number holders win.
        monkeypatch.setattr(cog._rng, "randint", lambda a, b: int(tickets[0]["number"]))

        await cog._run_draw(env["channels"])

        # Both users should have won
        assert sl.balances[1] == 1000
        assert sl.balances[2] == 1000
        assert all(r["outcome"] == "win_jackpot" for r in lb.audit_rows)

    @pytest.mark.asyncio
    async def test_same_user_multiple_tickets_same_number_wins_once(self, lottery_env, monkeypatch):
        """Same user with duplicate ticket numbers still only appears once
        in the winner set (winner_ids uses set())."""
        tickets = [
            {"user_id": 1, "number": "0077777"},
            {"user_id": 1, "number": "0077777"},  # Duplicate
        ]
        env = lottery_env(tickets=tickets, pot=5000, balances={1: 0})
        cog = env["cog"]
        sl = env["server_leaderboard"]
        lb = env["leaderboard_cog"]

        # New model: a winning number is drawn; exact-number holders win.
        monkeypatch.setattr(cog._rng, "randint", lambda a, b: int(tickets[0]["number"]))

        await cog._run_draw(env["channels"])

        # winner_ids = list(set(...)) so user 1 only appears once, gets full pot
        assert sl.balances[1] == 5000
        assert len(lb.audit_rows) == 1
        assert lb.audit_rows[0]["amount_delta"] == 5000


# ===========================================================================
# Bulk-buying defence: the nightly per-player ticket cap
# ===========================================================================

class TestTicketCap:
    """Quick Picks inside one order are drawn WITHOUT replacement, so a big
    enough order simply IS the whole number space — a bought, guaranteed
    jackpot. At the old 5-digit width the 10x `lotto_boost` put that inside
    ~1M Bucks against a 21M pot. The cap is what makes it unreachable."""

    def test_allowance_counts_tickets_already_held(self, lottery_env):
        from utils.constants import LOTTERY_MAX_TICKETS_PER_DRAW as CAP

        held = [{"user_id": 7, "number": f"{n:07d}"} for n in range(10)]
        cog = lottery_env(tickets=held)["cog"]
        assert cog.tickets_held(7) == 10
        assert cog._ticket_allowance(7) == CAP - 10
        # …and it's per player, not global.
        assert cog._ticket_allowance(8) == CAP

    def test_allowance_never_goes_negative(self, lottery_env):
        from utils.constants import LOTTERY_MAX_TICKETS_PER_DRAW as CAP

        over = [{"user_id": 7, "number": f"{n:07d}"} for n in range(CAP + 50)]
        cog = lottery_env(tickets=over)["cog"]
        assert cog._ticket_allowance(7) == 0

    def test_cap_is_far_below_the_number_space(self):
        """The whole point: even a player at the cap every single night holds a
        rounding error of the combinations, so coverage can't be bought."""
        from utils.constants import LOTTERY_MAX_TICKETS_PER_DRAW as CAP
        from utils.constants import LOTTERY_NUMBER_SPACE as N

        assert CAP / N <= 0.0002        # ≤0.02% of the space
        from cogs.lottery import jackpot_chance
        assert jackpot_chance(CAP) < 0.001

    def test_full_coverage_is_unaffordable_even_ignoring_the_cap(self):
        """Belt and braces on the width itself: covering every combination has
        to cost more than the pot could ever plausibly be worth."""
        from utils.constants import LOTTERY_NUMBER_SPACE as N

        assert N * 100 >= 1_000_000_000     # ≥1B Bucks at the 100-Buck price


class TestConsolationTiersMatchTheWidth:
    def test_every_partial_depth_has_a_prize(self):
        """Depths 1..DIGITS-1 are partial matches and must all pay; DIGITS is
        the jackpot and must NOT be in the table (compute_draw would then treat
        an exact win as a consolation prize)."""
        from utils.constants import LOTTERY_CONSOLATION_PRIZES as P
        from utils.constants import LOTTERY_DIGITS

        assert set(P) == set(range(1, LOTTERY_DIGITS))
        assert LOTTERY_DIGITS not in P

    def test_prizes_increase_with_depth(self):
        from utils.constants import LOTTERY_CONSOLATION_PRIZES as P

        vals = [P[d] for d in sorted(P)]
        assert vals == sorted(vals) and len(set(vals)) == len(vals)
