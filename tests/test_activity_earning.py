"""Tests for utils/activity_tracker.py — payout math, daily cap, persistence,
allowlist matching, and date-rollover behavior.

The cog itself (cogs/activity_earning.py) is mostly Discord glue — these
tests focus on the pure logic in the tracker.
"""

import json
from datetime import datetime, timedelta, timezone

import pytest

from utils.activity_tracker import (
    ActivityTracker,
    DailyTotals,
    LifetimeStats,
    TRACKED_GAMES,
    match_game,
    utc_today_str,
)


@pytest.fixture
def tracker(tmp_path):
    return ActivityTracker(str(tmp_path / "activity.json"))


# ── Allowlist matching ────────────────────────────────────────────────


def test_match_game_canonical_overwatch():
    assert match_game("Overwatch") == "overwatch"
    assert match_game("Overwatch 2") == "overwatch"


def test_match_game_aliases():
    assert match_game("EU4") == "europa_universalis"
    assert match_game("Civ V") == "civilization"
    assert match_game("Aim Lab") == "aimlabs"


def test_match_game_case_insensitive():
    assert match_game("MARVEL RIVALS") == "marvel_rivals"
    assert match_game("minecraft") == "minecraft"


def test_match_game_unknown():
    assert match_game("Some Random Game") is None
    assert match_game("") is None
    assert match_game(None) is None


def test_initial_allowlist_includes_all_user_requested_games():
    """Day-1 tracked games must include all of these keys."""
    expected = {
        "overwatch", "fortnite", "arc_raiders", "marvel_rivals",
        "minecraft", "europa_universalis", "civilization", "aimlabs",
    }
    assert expected <= set(TRACKED_GAMES.keys())


# ── Pro-rata payout math ──────────────────────────────────────────────


def test_compute_pro_rata_full_tick_no_voice():
    paid = ActivityTracker.compute_pro_rata(
        900,  # 15 min
        payout_per_tick=300,
        tick_minutes=15,
        voice_multiplier=1.5,
        in_voice=False,
    )
    assert paid == 300


def test_compute_pro_rata_half_tick_no_voice():
    paid = ActivityTracker.compute_pro_rata(
        450,  # 7.5 min
        payout_per_tick=300,
        tick_minutes=15,
        voice_multiplier=1.5,
        in_voice=False,
    )
    assert paid == 150


def test_compute_pro_rata_full_tick_with_voice():
    paid = ActivityTracker.compute_pro_rata(
        900,
        payout_per_tick=300,
        tick_minutes=15,
        voice_multiplier=1.5,
        in_voice=True,
    )
    assert paid == 450


def test_compute_pro_rata_zero_or_negative_returns_zero():
    assert ActivityTracker.compute_pro_rata(0, payout_per_tick=300, tick_minutes=15, voice_multiplier=1.5, in_voice=True) == 0
    assert ActivityTracker.compute_pro_rata(-50, payout_per_tick=300, tick_minutes=15, voice_multiplier=1.5, in_voice=True) == 0


# ── Daily cap and apply_payout ────────────────────────────────────────


def test_apply_payout_records_against_daily_cap(tracker):
    paid = tracker.apply_payout(
        user_id=1, game_key="overwatch", gross_bucks=300,
        elapsed_seconds=900, daily_cap=5000,
    )
    assert paid == 300
    totals = tracker.get_daily(1)
    assert totals.earned == 300
    assert totals.by_game["overwatch"] == 300


def test_apply_payout_clamps_against_remaining_cap(tracker):
    # 16 full ticks of 300 = 4800 (under cap, all paid in full)
    for _ in range(16):
        tracker.apply_payout(
            user_id=1, game_key="overwatch", gross_bucks=300,
            elapsed_seconds=900, daily_cap=5000,
        )
    assert tracker.get_daily(1).earned == 4800

    # Tick 17 has only 200 of headroom left — should clamp.
    paid = tracker.apply_payout(
        user_id=1, game_key="overwatch", gross_bucks=300,
        elapsed_seconds=900, daily_cap=5000,
    )
    assert paid == 200
    assert tracker.get_daily(1).earned == 5000

    # One more attempt should pay 0
    paid = tracker.apply_payout(
        user_id=1, game_key="overwatch", gross_bucks=300,
        elapsed_seconds=900, daily_cap=5000,
    )
    assert paid == 0
    assert tracker.get_daily(1).earned == 5000


def test_apply_payout_partial_clamp(tracker):
    """Mid-day request that would breach the cap pays only the remainder."""
    # Earn 4900
    tracker.apply_payout(
        user_id=1, game_key="overwatch", gross_bucks=4900,
        elapsed_seconds=14700, daily_cap=5000,
    )
    # Next 300 should clamp to 100
    paid = tracker.apply_payout(
        user_id=1, game_key="overwatch", gross_bucks=300,
        elapsed_seconds=900, daily_cap=5000,
    )
    assert paid == 100
    assert tracker.get_daily(1).earned == 5000


def test_remaining_today_decrements(tracker):
    assert tracker.remaining_today(1, daily_cap=5000) == 5000
    tracker.apply_payout(
        user_id=1, game_key="overwatch", gross_bucks=1200,
        elapsed_seconds=3600, daily_cap=5000,
    )
    assert tracker.remaining_today(1, daily_cap=5000) == 3800


# ── Calendar-day reset (UTC midnight) ─────────────────────────────────


def test_daily_resets_on_new_utc_date(tracker):
    """Stored DailyTotals from a prior date should be replaced at lookup time."""
    today = utc_today_str()
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")

    # Poison the daily map with a yesterday entry
    tracker.daily[1] = DailyTotals(date=yesterday, earned=4500, by_game={"overwatch": 4500})

    totals = tracker.get_daily(1)
    assert totals.date == today
    assert totals.earned == 0
    assert totals.by_game == {}


def test_daily_does_not_reset_within_same_day(tracker):
    tracker.apply_payout(
        user_id=1, game_key="overwatch", gross_bucks=600,
        elapsed_seconds=1800, daily_cap=5000,
    )
    totals = tracker.get_daily(1)
    assert totals.earned == 600


# ── Lifetime stats accumulate across calls ────────────────────────────


def test_lifetime_accumulates_across_payouts(tracker):
    tracker.apply_payout(
        user_id=1, game_key="overwatch", gross_bucks=300,
        elapsed_seconds=900, daily_cap=5000,
    )
    tracker.apply_payout(
        user_id=1, game_key="overwatch", gross_bucks=300,
        elapsed_seconds=900, daily_cap=5000,
    )
    tracker.apply_payout(
        user_id=1, game_key="fortnite", gross_bucks=150,
        elapsed_seconds=450, daily_cap=5000,
    )
    lifetime = tracker.get_lifetime(1)
    assert lifetime["overwatch"].seconds == 1800
    assert lifetime["overwatch"].bucks == 600
    assert lifetime["fortnite"].seconds == 450
    assert lifetime["fortnite"].bucks == 150


# ── Session lifecycle ─────────────────────────────────────────────────


def test_start_and_end_session(tracker):
    sess = tracker.start_session(user_id=1, guild_id=99, game_key="overwatch", now=1000.0)
    assert sess.started_at == 1000.0
    assert sess.last_paid_at == 1000.0
    assert tracker.get_session(1) is sess

    ended = tracker.end_session(1)
    assert ended is sess
    assert tracker.get_session(1) is None
    assert tracker.end_session(1) is None  # idempotent


# ── Persistence round-trip ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_persistence_round_trip(tmp_path):
    path = str(tmp_path / "activity.json")
    t1 = ActivityTracker(path)
    t1.start_session(user_id=42, guild_id=99, game_key="overwatch", now=1000.0)
    t1.apply_payout(
        user_id=42, game_key="overwatch", gross_bucks=300,
        elapsed_seconds=900, daily_cap=5000,
    )
    await t1.save()

    t2 = ActivityTracker(path)
    sess = t2.get_session(42)
    assert sess is not None
    assert sess.game_key == "overwatch"
    assert sess.started_at == 1000.0

    totals = t2.get_daily(42)
    # The persisted date is today — get_daily should accept it without resetting.
    assert totals.earned == 300
    assert totals.by_game["overwatch"] == 300

    lifetime = t2.get_lifetime(42)
    assert lifetime["overwatch"].seconds == 900
    assert lifetime["overwatch"].bucks == 300


@pytest.mark.asyncio
async def test_load_from_corrupt_file_starts_fresh(tmp_path):
    path = tmp_path / "activity.json"
    path.write_text("{not valid json")
    t = ActivityTracker(str(path))
    assert t.active == {}
    assert t.daily == {}
    assert t.lifetime == {}


@pytest.mark.asyncio
async def test_load_from_missing_file_starts_fresh(tmp_path):
    t = ActivityTracker(str(tmp_path / "does_not_exist.json"))
    assert t.active == {}
    assert t.daily == {}


# ── Audit integration sanity ──────────────────────────────────────────


def test_activity_earn_in_non_gambling_keys():
    """The audit log filters activity_earn out of !house and !gamestats."""
    from utils.GamblingAudit import GamblingAudit
    assert "activity_earn" in GamblingAudit._NON_GAMBLING_KEYS


def test_activity_earn_in_known_games():
    from utils.GameMgmt import KNOWN_GAMES
    assert "activity_earn" in KNOWN_GAMES
