"""Tests for utils/ServerLeaderboard.py — complements test_economy.py.

Covers: _get_or_create_entry, get_user_stats, record_game_result,
social-score changes, get_rpg_stats, award_rpg_xp, and schema versioning.
"""

import json

import pytest

from utils.ServerLeaderboard import (
    RPG_DEFAULT_STATS,
    RPG_STAT_NAMES,
    ServerLeaderboard,
    _unwrap_versioned,
    _wrap_versioned,
)


@pytest.fixture
def lb(tmp_path):
    """Create a real ServerLeaderboard backed by a temp file."""
    data_file = str(tmp_path / "lb.json")
    return ServerLeaderboard(data_file=data_file)


# ── _get_or_create_entry ──────────────────────────────────────────────


async def test_get_or_create_new_user_has_defaults(lb):
    """A brand-new user gets all expected default fields."""
    stats = await lb.get_user_stats(9999)
    assert stats["currency"] == 0
    assert stats["social_score"] == 0
    assert stats["heard_messages"] == 0
    assert stats["voice_minutes"] == 0
    assert stats["inventory"] == {}
    assert stats["total_gambling_transactions"] == 0
    # game_stats summary should have an 'overall' key
    assert "overall" in stats["game_stats"]


async def test_get_or_create_backfills_missing_fields(tmp_path):
    """An existing user record missing newer fields gets them backfilled."""
    data_file = str(tmp_path / "lb_backfill.json")
    # Write a minimal legacy entry (no inventory, no rpg, no penalty fields)
    legacy_data = {
        "42": {
            "heard_messages": 5,
            "strikes": 1,
            "social_score": 3,
            "voice_seconds": 120,
            "currency": 500,
            "last_daily_claim": 0.0,
            "last_quest_time": 0.0,
            "last_transfer_time": 0.0,
            "game_stats": {
                "gamble": {"wins": 2, "losses": 1},
                "threecardpoker": {"wins": 9, "losses": 9},
            },
        }
    }
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(_wrap_versioned(legacy_data), fh)

    lb = ServerLeaderboard(data_file=data_file)
    stats = await lb.get_user_stats(42)

    # Original values preserved
    assert stats["currency"] == 500
    assert stats["social_score"] == 3

    # Backfilled inventory
    assert stats["inventory"] == {}

    # game_stats should include gamble wins from the legacy data
    assert stats["game_stats"]["gamble"]["wins"] == 2
    assert stats["game_stats"]["gamble"]["losses"] == 1

    # Missing game keys should be backfilled with zeros
    assert stats["game_stats"]["roulette"]["wins"] == 0
    # threecardpoker was in legacy data and is now a known game — preserved
    assert stats["game_stats"]["threecardpoker"]["wins"] == 9
    assert stats["game_stats"]["threecardpoker"]["losses"] == 9


async def test_get_or_create_backfills_total_gambling_transactions(tmp_path):
    """total_gambling_transactions is seeded from existing game stats when absent."""
    data_file = str(tmp_path / "lb_tx.json")
    legacy_data = {
        "7": {
            "heard_messages": 0, "strikes": 0, "social_score": 0,
            "voice_seconds": 0, "currency": 100,
            "last_daily_claim": 0.0, "last_quest_time": 0.0,
            "last_transfer_time": 0.0,
            "game_stats": {
                "roulette": {"wins": 3, "losses": 7},
                "slots": {"wins": 1, "losses": 2},
            },
        }
    }
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(_wrap_versioned(legacy_data), fh)

    lb = ServerLeaderboard(data_file=data_file)
    stats = await lb.get_user_stats(7)
    # 3+7+1+2 = 13 from the two games present
    assert stats["total_gambling_transactions"] == 13


# ── get_user_stats ────────────────────────────────────────────────────


async def test_get_user_stats_creates_if_missing(lb):
    """get_user_stats creates the user entry if it doesn't exist yet."""
    stats = await lb.get_user_stats(1234)
    assert stats["currency"] == 0
    # Calling again should return the same data
    stats2 = await lb.get_user_stats(1234)
    assert stats2["currency"] == 0


async def test_get_user_stats_reflects_currency_changes(lb):
    """After modifying currency, get_user_stats returns the new balance."""
    await lb.modify_currency(50, 250)
    stats = await lb.get_user_stats(50)
    assert stats["currency"] == 250


# ── record_game_result ────────────────────────────────────────────────


async def test_record_game_result_increments_wins(lb):
    result = await lb.record_game_result(1, "roulette", won=True)
    assert result["success"] is True
    assert result["wins"] == 1
    assert result["losses"] == 0


async def test_record_game_result_increments_losses(lb):
    result = await lb.record_game_result(1, "slots", won=False)
    assert result["success"] is True
    assert result["wins"] == 0
    assert result["losses"] == 1


async def test_record_game_result_multiple_plays(lb):
    for _ in range(3):
        await lb.record_game_result(1, "blackjack", won=True)
    await lb.record_game_result(1, "blackjack", won=False)

    result = await lb.record_game_result(1, "blackjack", won=True)
    assert result["wins"] == 4
    assert result["losses"] == 1


async def test_record_game_result_unknown_game(lb):
    result = await lb.record_game_result(1, "nonexistent_game", won=True)
    assert result["success"] is False


# ── social score changes ──────────────────────────────────────────────


async def test_social_score_increases_via_messages(lb):
    """Social score increases after hearing enough messages."""
    from utils.ServerLeaderboard import HEARD_MESSAGES_PER_SOCIAL_SCORE
    uid = 100
    result = None
    for _ in range(HEARD_MESSAGES_PER_SOCIAL_SCORE):
        result = await lb.register_heard_message(uid)
    assert result is not None
    assert result["social_score"] == 1
    assert result["reward_applied"] is True


async def test_social_score_decreases_via_strikes(lb):
    """Social score decreases after accumulating enough strikes."""
    from utils.ServerLeaderboard import MAX_STRIKES_BEFORE_PENALTY
    uid = 200
    result = None
    for _ in range(MAX_STRIKES_BEFORE_PENALTY):
        result = await lb.register_invalid_music_usage(uid)
    assert result is not None
    assert result["penalty_applied"] is True
    assert result["social_score"] == -1


async def test_reset_social_score(lb):
    """reset_social_score zeroes out messages, voice, strikes, sets score."""
    uid = 300
    # Build up some state
    await lb.register_heard_message(uid)
    await lb.register_invalid_music_usage(uid)
    await lb.register_voice_seconds(uid, 120)

    result = await lb.reset_social_score(uid, social_score=10)
    assert result["social_score"] == 10
    assert result["heard_messages"] == 0
    assert result["strikes"] == 0
    assert result["voice_seconds"] == 0


# ── RPG stats ─────────────────────────────────────────────────────────


async def test_get_rpg_stats_defaults(lb):
    """New user gets default RPG stats."""
    rpg = await lb.get_rpg_stats(500)
    assert rpg["level"] == RPG_DEFAULT_STATS["level"]
    assert rpg["xp"] == RPG_DEFAULT_STATS["xp"]
    for stat in RPG_STAT_NAMES:
        assert rpg[stat] == RPG_DEFAULT_STATS[stat]


async def test_award_rpg_xp_no_levelup(lb):
    """Gaining XP below the threshold doesn't trigger a level up."""
    result = await lb.award_rpg_xp(600, 50)
    assert result["leveled_up"] is False
    assert result["new_level"] == 1
    assert result["xp"] == 50
    assert result["stat_increased"] is None
    assert result["unspent_stat_points"] == 0


async def test_award_rpg_xp_levelup(lb):
    """Gaining enough XP triggers a level up and banks stat points for manual allocation."""
    from utils.rpg_stats import STAT_POINT_PER_LEVEL
    # Level 1 needs 100 XP
    result = await lb.award_rpg_xp(700, 100)
    assert result["leveled_up"] is True
    assert result["new_level"] == 2
    # XP should overflow: 100 - 100 = 0
    assert result["xp"] == 0
    # Stat points are now banked for manual allocation — no auto-assignment
    assert result["unspent_stat_points"] == STAT_POINT_PER_LEVEL
    assert result["stat_increased"] is None
    assert result["stats_increased"] == []


async def test_award_rpg_xp_accumulates(lb):
    """XP accumulates across multiple awards."""
    await lb.award_rpg_xp(800, 30)
    await lb.award_rpg_xp(800, 40)
    result = await lb.award_rpg_xp(800, 20)
    assert result["xp"] == 90
    assert result["leveled_up"] is False


async def test_award_rpg_xp_overflow_after_levelup(lb):
    """Extra XP beyond the threshold carries over after leveling."""
    result = await lb.award_rpg_xp(900, 130)
    assert result["leveled_up"] is True
    assert result["new_level"] == 2
    assert result["xp"] == 30  # 130 - 100 = 30


async def test_award_rpg_xp_multi_levelup(lb):
    """Large XP gains trigger multiple level-ups and bank the correct stat points."""
    from utils.rpg_stats import STAT_POINT_PER_LEVEL
    # Level 1 needs 100, level 2 needs 200, level 3 needs 300 = 600 total
    result = await lb.award_rpg_xp(950, 770)
    assert result["leveled_up"] is True
    assert result["levels_gained"] >= 3
    assert result["new_level"] >= 4
    # XP should be less than the current level's threshold
    assert result["xp"] < result["xp_to_next"]
    # Stat points are banked for manual allocation — one batch per level
    assert result["unspent_stat_points"] == result["levels_gained"] * STAT_POINT_PER_LEVEL
    assert result["stats_increased"] == []


# ── Schema versioning ────────────────────────────────────────────────


def test_unwrap_versioned_with_envelope():
    """Versioned envelope is correctly unwrapped."""
    raw = {"schema_version": 1, "data": {"foo": "bar"}}
    result = _unwrap_versioned(raw)
    assert result == {"foo": "bar"}


def test_unwrap_versioned_legacy_format():
    """Legacy (non-versioned) data passes through unchanged."""
    raw = {"foo": "bar"}
    result = _unwrap_versioned(raw)
    assert result == {"foo": "bar"}


def test_unwrap_versioned_list_legacy():
    """Legacy list data passes through."""
    raw = [1, 2, 3]
    result = _unwrap_versioned(raw)
    assert result == [1, 2, 3]


def test_wrap_versioned():
    """wrap_versioned produces the expected envelope."""
    data = {"users": {}}
    wrapped = _wrap_versioned(data)
    assert wrapped["schema_version"] == 1
    assert wrapped["data"] == data


async def test_load_from_versioned_file(tmp_path):
    """ServerLeaderboard correctly loads a versioned JSON file."""
    data_file = str(tmp_path / "versioned.json")
    inner = {
        "1": {
            "heard_messages": 10, "strikes": 0, "social_score": 5,
            "voice_seconds": 0, "currency": 200,
            "last_daily_claim": 0.0, "last_quest_time": 0.0,
            "last_transfer_time": 0.0, "inventory": {},
            "total_gambling_transactions": 0,
            "penalty_multiplier": 1.0, "penalty_expires_at": 0.0,
            "game_stats": {}, "rpg": dict(RPG_DEFAULT_STATS),
        }
    }
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(_wrap_versioned(inner), fh)

    lb = ServerLeaderboard(data_file=data_file)
    stats = await lb.get_user_stats(1)
    assert stats["currency"] == 200


async def test_load_from_unversioned_file(tmp_path):
    """ServerLeaderboard correctly loads legacy (unversioned) JSON file."""
    data_file = str(tmp_path / "legacy.json")
    inner = {
        "1": {
            "heard_messages": 3, "strikes": 0, "social_score": 1,
            "voice_seconds": 0, "currency": 50,
            "last_daily_claim": 0.0, "last_quest_time": 0.0,
            "last_transfer_time": 0.0,
        }
    }
    # Write raw dict without versioned envelope
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(inner, fh)

    lb = ServerLeaderboard(data_file=data_file)
    stats = await lb.get_user_stats(1)
    assert stats["currency"] == 50
