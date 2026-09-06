"""Free Ticket Sunday and the half-price Sunday/Monday promotion.

The free-ticket grant is deliberately reachable from three places (the Sunday
morning loop, cog startup, and defensively from the draw itself) because a
single scheduled loop is exactly what downtime ate before. Most of what's
worth testing here is that the redundancy is idempotent and that nobody has to
do anything to be entered.
"""

import datetime as dt
import types

import pytest

from cogs.lottery import (
    DISCOUNT_WEEKDAYS,
    DRAW_HOUR,
    FREE_TICKET_WEEKDAY,
    LOTTERY_TZ,
    MAX_FREE_TICKET_RECIPIENTS,
    Lottery,
    discounted_ticket_price,
    is_free_ticket_draw,
    ticket_discount_active,
)
from utils.rng import create_rng


class _FakeMember:
    def __init__(self, uid, bot=False):
        self.id = uid
        self.bot = bot
        self.display_name = f"user{uid}"


class _FakeGuild:
    def __init__(self, members, guild_id=1, chunked=True):
        self.id = guild_id
        self.members = members
        self.chunked = chunked
        self.chunk_calls = 0

    async def chunk(self):
        self.chunk_calls += 1
        self.chunked = True


class _FakeChannel:
    def __init__(self, guild, cid=99):
        self.id = cid
        self.guild = guild
        self.sent = []

    async def send(self, content=None, *, embed=None):
        self.sent.append({"content": content, "embed": embed})


def _cog(tmp_path, *, members=(1, 2, 3), with_bot=True, enabled=True, **data):
    roster = [_FakeMember(uid) for uid in members]
    if with_bot:
        roster.append(_FakeMember(999, bot=True))  # bots never get a ticket
    guild = _FakeGuild(roster)
    channel = _FakeChannel(guild)

    game_mgmt = types.SimpleNamespace(is_enabled=lambda key: enabled)
    lb = types.SimpleNamespace(game_mgmt=game_mgmt)

    cog = object.__new__(Lottery)
    cog.bot = types.SimpleNamespace(
        get_cog=lambda name: lb if name == "Leaderboard" else None,
        get_channel=lambda cid: channel,
    )
    cog._rng = create_rng()
    cog.data_file = str(tmp_path / "lottery.json")
    cog.data = {**Lottery._default_state(), "channel_ids": [channel.id], **data}
    return cog, channel, guild


def _at(weekday: int, hour: int) -> dt.datetime:
    """A datetime on the given ET weekday (Monday=0) at *hour*."""
    base = dt.date(2026, 7, 27)  # a Monday
    return dt.datetime.combine(
        base + dt.timedelta(days=weekday), dt.time(hour, 0), tzinfo=LOTTERY_TZ
    )


# ── half price ────────────────────────────────────────────────────────

def test_discount_runs_on_sunday_and_monday_only():
    for weekday in range(7):
        expected = weekday in DISCOUNT_WEEKDAYS
        assert ticket_discount_active(_at(weekday, 12)) is expected, weekday
    # Spelled out, so a reordering of DISCOUNT_WEEKDAYS can't quietly pass.
    assert ticket_discount_active(_at(6, 12)) is True   # Sunday
    assert ticket_discount_active(_at(0, 12)) is True   # Monday
    assert ticket_discount_active(_at(5, 12)) is False  # Saturday


def test_discounted_price_halves_and_floors_at_one():
    assert discounted_ticket_price(100) == 50
    assert discounted_ticket_price(1) == 1
    assert discounted_ticket_price(0) == 1


def test_current_ticket_price_follows_the_promo(tmp_path):
    cog, _, _ = _cog(tmp_path, ticket_price=100)
    assert cog.current_ticket_price(_at(2, 12)) == 100  # Wednesday
    assert cog.current_ticket_price(_at(6, 12)) == 50   # Sunday
    assert cog.current_ticket_price(_at(0, 12)) == 50   # Monday
    # The stored base price is never mutated by the promo.
    assert cog.base_ticket_price() == 100


def test_promo_state_shape(tmp_path):
    cog, _, _ = _cog(tmp_path, ticket_price=100)
    sunday = cog.promo_state(_at(6, 12))
    assert sunday["ticket_price"] == 50
    assert sunday["base_ticket_price"] == 100
    assert sunday["discount_active"] is True
    assert sunday["discount_pct"] == 50
    assert sunday["free_ticket_draw"] is True

    wednesday = cog.promo_state(_at(2, 12))
    assert wednesday["ticket_price"] == 100
    assert wednesday["discount_active"] is False
    assert wednesday["free_ticket_draw"] is False


# ── which draw is the free one ────────────────────────────────────────

def test_is_free_ticket_draw():
    sunday = dt.date(2026, 8, 2)
    assert sunday.weekday() == FREE_TICKET_WEEKDAY
    assert is_free_ticket_draw(sunday) is True
    assert is_free_ticket_draw(sunday + dt.timedelta(days=1)) is False


def test_next_draw_date_rolls_at_draw_time():
    day = dt.date(2026, 7, 27)
    before = dt.datetime.combine(day, dt.time(DRAW_HOUR - 1), tzinfo=LOTTERY_TZ)
    after = dt.datetime.combine(day, dt.time(DRAW_HOUR, 5), tzinfo=LOTTERY_TZ)
    assert Lottery.next_draw_date(before) == day
    # After 8 PM tonight's draw is done — a ticket bought now is for tomorrow.
    assert Lottery.next_draw_date(after) == day + dt.timedelta(days=1)


def test_next_free_ticket_date_is_always_a_sunday():
    for weekday in range(7):
        d = Lottery.next_free_ticket_date(_at(weekday, 12))
        assert d.weekday() == FREE_TICKET_WEEKDAY
        assert d >= Lottery.next_draw_date(_at(weekday, 12))


# ── the grant ─────────────────────────────────────────────────────────

async def test_everyone_is_enrolled_with_no_action_required(tmp_path):
    cog, channel, _ = _cog(tmp_path, members=(1, 2, 3))
    summary = await cog.grant_free_tickets(now=_at(6, 11))

    assert summary["granted"] == 3
    # Straight into the live ticket pool — no claim step, no pending state.
    assert {t["user_id"] for t in cog.data["tickets"]} == {1, 2, 3}
    assert all(t["free"] for t in cog.data["tickets"])
    # One each, and all distinct numbers.
    assert len(cog.data["tickets"]) == 3
    assert len({t["number"] for t in cog.data["tickets"]}) == 3
    # Announced in the lottery channel — and only there (no DMs by request).
    assert len(channel.sent) == 1
    assert "FREE TICKET" in channel.sent[0]["embed"].title.upper()


async def test_bots_are_not_enrolled(tmp_path):
    cog, _, _ = _cog(tmp_path, members=(1, 2), with_bot=True)
    await cog.grant_free_tickets(now=_at(6, 11))
    assert {t["user_id"] for t in cog.data["tickets"]} == {1, 2}


async def test_grant_is_idempotent_across_its_three_callers(tmp_path):
    cog, channel, _ = _cog(tmp_path, members=(1, 2))
    assert await cog.grant_free_tickets(now=_at(6, 11)) is not None
    # Startup and the draw-time backstop both re-run it; neither may double up.
    assert await cog.grant_free_tickets(now=_at(6, 12)) is None
    assert await cog.grant_free_tickets(now=_at(6, 19)) is None
    assert len(cog.data["tickets"]) == 2
    assert len(channel.sent) == 1


async def test_no_grant_on_a_non_sunday_draw(tmp_path):
    cog, channel, _ = _cog(tmp_path)
    assert await cog.grant_free_tickets(now=_at(2, 11)) is None
    assert cog.data["tickets"] == []
    assert channel.sent == []


async def test_grant_after_draw_time_targets_tomorrow(tmp_path):
    # Saturday 9 PM: tonight's draw is done, so the next one is Sunday's and
    # the grant is due now rather than being missed.
    cog, _, _ = _cog(tmp_path, members=(1,))
    summary = await cog.grant_free_tickets(now=_at(5, DRAW_HOUR + 1))
    assert summary is not None
    assert summary["draw_date"] == dt.date(2026, 8, 2).isoformat()


async def test_draw_time_grant_targets_tonight_not_tomorrow(tmp_path):
    # The bug this guards: at exactly 8 PM `next_draw_date` has rolled to
    # tomorrow, so the draw-time backstop must pass the draw's own date or it
    # enrols everyone in the wrong night.
    cog, _, _ = _cog(tmp_path, members=(1,))
    sunday = dt.date(2026, 8, 2)
    summary = await cog.grant_free_tickets(
        now=dt.datetime.combine(sunday, dt.time(DRAW_HOUR), tzinfo=LOTTERY_TZ),
        for_date=sunday,
    )
    assert summary is not None
    assert summary["draw_date"] == sunday.isoformat()


async def test_grant_skipped_when_the_lottery_is_disabled(tmp_path):
    cog, channel, _ = _cog(tmp_path, enabled=False)
    assert await cog.grant_free_tickets(now=_at(6, 11)) is None
    assert cog.data["tickets"] == []
    assert channel.sent == []


async def test_grant_chunks_an_unchunked_guild(tmp_path):
    # Without the members intent cache populated, `guild.members` would only
    # hold whoever happened to be seen recently — silently under-enrolling.
    cog, _, guild = _cog(tmp_path, members=(1, 2))
    guild.chunked = False
    await cog.grant_free_tickets(now=_at(6, 11))
    assert guild.chunk_calls == 1
    assert len(cog.data["tickets"]) == 2


async def test_grant_is_capped(tmp_path, monkeypatch):
    cog, _, _ = _cog(tmp_path, members=())

    async def _many():
        return list(range(MAX_FREE_TICKET_RECIPIENTS + 25))

    monkeypatch.setattr(cog, "_free_ticket_recipients", _many)
    summary = await cog.grant_free_tickets(now=_at(6, 11))
    assert summary["granted"] == MAX_FREE_TICKET_RECIPIENTS
    assert summary["dropped"] == 25


async def test_grant_with_no_members_still_marks_the_date(tmp_path):
    # Otherwise every subsequent call would retry and re-announce.
    cog, channel, _ = _cog(tmp_path, members=(), with_bot=False)
    assert await cog.grant_free_tickets(now=_at(6, 11)) is None
    assert cog.data["last_free_ticket_date"] == dt.date(2026, 8, 2).isoformat()
    assert channel.sent == []


async def test_free_tickets_do_not_inflate_the_pot(tmp_path):
    cog, _, _ = _cog(tmp_path, pot=1234, members=(1, 2, 3))
    await cog.grant_free_tickets(now=_at(6, 11))
    assert cog.data["pot"] == 1234


async def test_free_tickets_survive_a_restart(tmp_path):
    cog, _, _ = _cog(tmp_path, members=(1, 2))
    await cog.grant_free_tickets(now=_at(6, 11))

    reloaded = object.__new__(Lottery)
    reloaded.bot = types.SimpleNamespace(get_cog=lambda name: None)
    reloaded._rng = create_rng()
    reloaded.data_file = cog.data_file
    reloaded.load_data()

    assert len(reloaded.data["tickets"]) == 2
    assert reloaded.data["last_free_ticket_date"] == dt.date(2026, 8, 2).isoformat()


@pytest.mark.parametrize("weekday", range(7))
def test_promo_line_only_appears_for_a_sunday_draw(tmp_path, weekday):
    cog, _, _ = _cog(tmp_path)
    line = cog._promo_line(cog.promo_state(_at(weekday, 12)))
    is_sunday_draw = is_free_ticket_draw(Lottery.next_draw_date(_at(weekday, 12)))
    assert bool(line) is is_sunday_draw
