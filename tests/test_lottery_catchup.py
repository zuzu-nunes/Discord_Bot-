"""Lottery reliability: missed-draw catch-up, persistence, and honest odds.

These cover the blind spot that let the lottery look dead for months. The
existing suites build the cog with ``object.__new__`` and stub ``save_data``,
so nothing exercised scheduling, disk round-trips, or the odds shown to
players — the three places the bugs actually were.
"""

import datetime as dt
import json
import types

import pytest

from cogs.lottery import (
    DRAW_HOUR,
    LOTTERY_DAILY_INJECTION,
    LOTTERY_INITIAL_POT,
    LOTTERY_TZ,
    MAX_CATCHUP_NIGHTS,
    Lottery,
    count_missed_draws,
    format_jackpot_chance,
    jackpot_chance,
)
from utils.rng import create_rng


def _bare_cog(tmp_path, **data):
    """A Lottery cog with real file I/O against a temp state file.

    Bypasses ``__init__`` (it starts task loops) but keeps ``data_file`` real,
    unlike the other lottery fixtures.
    """
    cog = object.__new__(Lottery)
    cog.bot = types.SimpleNamespace(get_cog=lambda name: None, get_channel=lambda cid: None)
    cog._rng = create_rng()
    cog.data_file = str(tmp_path / "lottery.json")
    cog.data = {**Lottery._default_state(), **data}
    return cog


# ── the draw clock ────────────────────────────────────────────────────

def test_latest_draw_date_flips_at_draw_time():
    day = dt.date(2026, 7, 20)
    before = dt.datetime.combine(day, dt.time(DRAW_HOUR - 1, 59), tzinfo=LOTTERY_TZ)
    after = dt.datetime.combine(day, dt.time(DRAW_HOUR, 1), tzinfo=LOTTERY_TZ)
    # Before 8 PM tonight's draw is still ahead, so the last one owed is yesterday.
    assert Lottery.latest_draw_date(before) == day - dt.timedelta(days=1)
    assert Lottery.latest_draw_date(after) == day


def test_count_missed_draws():
    d = dt.date(2026, 7, 20)
    assert count_missed_draws(d, d) == 0
    assert count_missed_draws(d, d + dt.timedelta(days=1)) == 1
    assert count_missed_draws(d, d + dt.timedelta(days=19)) == 19
    # A clock that went backwards must never subtract from the pot.
    assert count_missed_draws(d, d - dt.timedelta(days=3)) == 0
    assert count_missed_draws(None, d) == 0


# ── catch-up ──────────────────────────────────────────────────────────

def test_apply_catch_up_credits_pot_and_rollovers(tmp_path):
    cog = _bare_cog(tmp_path, pot=1_000_000, rollover_count=2)
    summary = cog.apply_catch_up(19)

    assert summary["credited"] == 19
    assert summary["injected"] == LOTTERY_DAILY_INJECTION * 19
    assert cog.data["pot"] == 1_000_000 + LOTTERY_DAILY_INJECTION * 19
    # 2 + 19 = 21 >= 14, so the guaranteed-payout night is finally armed. This
    # is the bit downtime used to eat: rollover_count only advanced on nights
    # the process happened to be alive, so must-win never fired.
    assert cog.data["rollover_count"] == 21
    assert cog.data["must_win"] is True
    assert cog.data["last_draw_date"] == Lottery.latest_draw_date().isoformat()


def test_apply_catch_up_leaves_tickets_alone(tmp_path):
    tickets = [{"user_id": 1, "number": "0012345"}]
    cog = _bare_cog(tmp_path, pot=0, tickets=list(tickets))
    cog.apply_catch_up(3)
    # No winner is invented for a night nobody watched.
    assert cog.data["tickets"] == tickets


def test_apply_catch_up_is_capped(tmp_path):
    cog = _bare_cog(tmp_path, pot=0, rollover_count=0)
    summary = cog.apply_catch_up(9999)

    # A corrupt or wildly stale date must not mint a fortune.
    assert summary["credited"] == MAX_CATCHUP_NIGHTS
    assert summary["skipped"] == 9999 - MAX_CATCHUP_NIGHTS
    assert cog.data["pot"] == LOTTERY_DAILY_INJECTION * MAX_CATCHUP_NIGHTS


async def test_catch_up_credits_missed_nights(tmp_path):
    last = Lottery.latest_draw_date() - dt.timedelta(days=5)
    cog = _bare_cog(tmp_path, pot=1000, last_draw_date=last.isoformat())

    summary = await cog.catch_up_missed_draws()
    assert summary is not None
    assert summary["credited"] == 5
    assert cog.data["pot"] == 1000 + LOTTERY_DAILY_INJECTION * 5


async def test_catch_up_is_a_noop_when_current(tmp_path):
    cog = _bare_cog(tmp_path, pot=1000,
                    last_draw_date=Lottery.latest_draw_date().isoformat())
    assert await cog.catch_up_missed_draws() is None
    assert cog.data["pot"] == 1000


async def test_catch_up_starts_the_clock_on_first_boot(tmp_path):
    cog = _bare_cog(tmp_path, pot=1000, last_draw_date=None)
    # No history to reconcile against — start the clock rather than invent a backlog.
    assert await cog.catch_up_missed_draws() is None
    assert cog.data["pot"] == 1000
    assert cog.data["last_draw_date"] == Lottery.latest_draw_date().isoformat()


async def test_catch_up_recovers_from_a_corrupt_date(tmp_path):
    cog = _bare_cog(tmp_path, pot=1000, last_draw_date="not-a-date")
    assert await cog.catch_up_missed_draws() is None
    assert cog.data["pot"] == 1000
    assert cog.data["last_draw_date"] == Lottery.latest_draw_date().isoformat()


# ── persistence ───────────────────────────────────────────────────────

def test_save_data_is_atomic_and_keeps_a_backup(tmp_path):
    cog = _bare_cog(tmp_path, pot=1234)
    cog.save_data()
    assert json.loads(open(cog.data_file, encoding="utf-8").read())["pot"] == 1234

    cog.data["pot"] = 5678
    cog.save_data()
    assert json.loads(open(cog.data_file, encoding="utf-8").read())["pot"] == 5678
    # The previous good copy survives as .bak.
    assert json.loads(open(cog.data_file + ".bak", encoding="utf-8").read())["pot"] == 1234
    # No temp files left lying around.
    assert not [p for p in tmp_path.iterdir() if p.suffix == ".tmp"]


def test_save_data_never_raises(tmp_path, monkeypatch):
    # An OSError escaping the draw loop is in discord.py's retryable set: it
    # leaves _next_iteration alone and re-runs the whole draw after a backoff.
    # A transient file lock must not be able to pay the jackpot twice.
    cog = _bare_cog(tmp_path, pot=1)

    def _boom(*a, **k):
        raise OSError("disk on fire")

    monkeypatch.setattr("cogs.lottery.tempfile.NamedTemporaryFile", _boom)
    cog.save_data()  # must not raise


def _load_from(path):
    cog = object.__new__(Lottery)
    cog.bot = types.SimpleNamespace(get_cog=lambda name: None)
    cog._rng = create_rng()
    cog.data_file = str(path)
    cog.load_data()
    return cog


def test_load_data_survives_a_corrupt_file(tmp_path):
    path = tmp_path / "lottery.json"
    path.write_text("{ this is not json", encoding="utf-8")

    # This used to raise, which made main.py log an extension-load failure and
    # boot the bot with no lottery at all.
    cog = _load_from(path)
    assert cog.data["pot"] == LOTTERY_INITIAL_POT
    assert cog.data["tickets"] == []


def test_load_data_recovers_from_the_backup(tmp_path):
    path = tmp_path / "lottery.json"
    path.write_text("garbage", encoding="utf-8")
    (tmp_path / "lottery.json.bak").write_text(
        json.dumps({"pot": 777, "ticket_price": 100, "tickets": [], "channel_ids": []}),
        encoding="utf-8",
    )
    assert _load_from(path).data["pot"] == 777


def test_load_data_backfills_new_fields(tmp_path):
    path = tmp_path / "lottery.json"
    path.write_text(
        json.dumps({"pot": 500, "ticket_price": 100, "tickets": [], "channel_id": 42}),
        encoding="utf-8",
    )
    cog = _load_from(path)
    assert cog.data["channel_ids"] == [42]  # legacy single-channel migration
    assert cog.data["rollover_count"] == 0
    assert cog.data["must_win"] is False
    assert "last_draw_date" in cog.data


def test_reset_keeps_the_draw_clock(tmp_path):
    # An economy reset shouldn't make the next boot think it owes a month of
    # catch-up injections.
    stamp = Lottery.latest_draw_date().isoformat()
    cog = _bare_cog(tmp_path, pot=9_000_000, rollover_count=7,
                    channel_ids=[5], last_draw_date=stamp)
    summary = cog.reset_lottery_state()

    assert summary["pot_wiped"] == 9_000_000
    assert cog.data["pot"] == LOTTERY_INITIAL_POT
    assert cog.data["rollover_count"] == 0
    assert cog.data["channel_ids"] == [5]
    assert cog.data["last_draw_date"] == stamp


# ── odds ──────────────────────────────────────────────────────────────

def test_jackpot_chance_is_the_real_number():
    from utils.constants import LOTTERY_NUMBER_SPACE as N

    assert jackpot_chance(0) == 0.0
    # One ticket is exactly 1 in N — not the 3.333% the old display gave.
    assert jackpot_chance(1) == pytest.approx(1 / N)
    assert jackpot_chance(10) == pytest.approx(1 - (1 - 1 / N) ** 10)
    # More tickets must mean better odds; the old formula was flat in n.
    assert jackpot_chance(10) > jackpot_chance(1)
    # Even covering the whole space in DISTINCT picks can't exceed certainty,
    # and buying is capped far below that anyway.
    assert jackpot_chance(N) < 1.0


def test_format_jackpot_chance():
    from utils.constants import LOTTERY_NUMBER_SPACE as N

    assert format_jackpot_chance(0) == "0% (no tickets)"
    assert f"1 in {N:,}" in format_jackpot_chance(1)
    assert f"1 in {N // 10:,}" in format_jackpot_chance(10)


def test_must_win_line_switches_to_the_countdown(tmp_path):
    from utils.constants import LOTTERY_MUST_WIN_ROLLOVERS

    cog = _bare_cog(tmp_path, rollover_count=LOTTERY_MUST_WIN_ROLLOVERS - 3)
    line = cog._must_win_line()
    assert "3 more rollovers" in line
    # The old copy promised a monthly jackpot; at 1-in-100,000 it's ~30 years.
    assert "once a month" not in line

    cog.data["rollover_count"] = LOTTERY_MUST_WIN_ROLLOVERS
    assert "MUST-BE-WON" in cog._must_win_line()
