"""Boundary and edge-case tests for utility modules.

Covers:
1. Zero amount -- modify_currency(0) succeeds with no change
2. Max int amount -- very large currency values do not overflow
3. Empty string inputs -- empty game_key to record_game_result
4. Concurrent modifications -- two rapid modify_currency calls in sequence
5. Corrupted JSON recovery -- garbage file falls back to backup or empty state
6. New user backfill -- reload with new fields added, verify backfill works
"""

import asyncio
import json

import pytest

from utils.ServerLeaderboard import (
    RPG_DEFAULT_STATS,
    ServerLeaderboard,
    _wrap_versioned,
)
from utils.GamblingAudit import GamblingAudit
from utils.GameMgmt import GameMgmt, DEFAULT_STATES


# ── 1. Zero amount ──────────────────────────────────────────────────────


async def test_modify_currency_zero_succeeds(tmp_path):
    """modify_currency(0) should succeed and leave balance unchanged."""
    lb = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
    user_id = 1

    # Start at 0, add 0
    result = await lb.modify_currency(user_id, 0)
    assert result["success"] is True
    assert result["amount_changed"] == 0
    assert result["previous_balance"] == 0
    assert result["new_balance"] == 0

    # Give some currency, then add 0
    await lb.modify_currency(user_id, 500)
    result = await lb.modify_currency(user_id, 0)
    assert result["success"] is True
    assert result["new_balance"] == 500


# ── 2. Max int amount ───────────────────────────────────────────────────


async def test_large_currency_values(tmp_path):
    """Very large currency values should not overflow or error."""
    lb = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
    user_id = 2
    large = 10**18  # 1 quintillion

    result = await lb.modify_currency(user_id, large)
    assert result["success"] is True
    assert result["new_balance"] == large

    # Add another large amount
    result = await lb.modify_currency(user_id, large)
    assert result["success"] is True
    assert result["new_balance"] == 2 * large

    # Verify stats retrieval works
    stats = await lb.get_user_stats(user_id)
    assert stats["currency"] == 2 * large

    # Verify persistence
    lb2 = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
    stats2 = await lb2.get_user_stats(user_id)
    assert stats2["currency"] == 2 * large


# ── 3. Empty string inputs ──────────────────────────────────────────────


async def test_record_game_result_empty_game_key(tmp_path):
    """An empty game_key should return a failure (unknown game type)."""
    lb = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
    result = await lb.record_game_result(1, "", won=True)
    assert result["success"] is False
    assert "Unknown game type" in result["reason"]


async def test_record_game_result_nonexistent_game_key(tmp_path):
    """A completely bogus game_key should return a failure."""
    lb = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
    result = await lb.record_game_result(1, "nonexistent_game_xyz", won=True)
    assert result["success"] is False


async def test_game_mgmt_unknown_game_key(tmp_path):
    """set_enabled on an unknown game key should fail."""
    gm = GameMgmt(data_file=str(tmp_path / "gm.json"))
    result = await gm.set_enabled("", True)
    assert result["success"] is False
    assert result["reason"] == "unknown_game"


# ── 4. Concurrent modifications ─────────────────────────────────────────


async def test_concurrent_modify_currency(tmp_path):
    """Two rapid modify_currency calls should both apply correctly."""
    lb = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
    user_id = 10

    # Seed balance
    await lb.modify_currency(user_id, 1000)

    # Fire two modifications concurrently
    results = await asyncio.gather(
        lb.modify_currency(user_id, 200),
        lb.modify_currency(user_id, 300),
    )

    assert results[0]["success"] is True
    assert results[1]["success"] is True

    stats = await lb.get_user_stats(user_id)
    assert stats["currency"] == 1500  # 1000 + 200 + 300


async def test_concurrent_modify_currency_deduction(tmp_path):
    """Concurrent deductions should be serialized and both succeed if balance allows."""
    lb = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
    user_id = 11

    await lb.modify_currency(user_id, 1000)

    results = await asyncio.gather(
        lb.modify_currency(user_id, -100),
        lb.modify_currency(user_id, -200),
    )

    assert results[0]["success"] is True
    assert results[1]["success"] is True

    stats = await lb.get_user_stats(user_id)
    assert stats["currency"] == 700  # 1000 - 100 - 200


async def test_concurrent_audit_records(tmp_path):
    """Concurrent audit record_result calls should not lose entries."""
    audit = GamblingAudit(data_file=str(tmp_path / "audit.json"))

    async def record(i):
        return await audit.record_result(
            user_id=50,
            username="u",
            game="slots",
            amount_delta=i,
            balance_before=100,
            balance_after=100 + i,
            outcome="win",
        )

    results = await asyncio.gather(*[record(i) for i in range(10)])

    # All should have unique audit IDs
    audit_ids = [r["audit_id"] for r in results]
    assert len(set(audit_ids)) == 10

    count = await audit.get_recent_transaction_count(50)
    assert count == 10


# ── 5. Corrupted JSON recovery ──────────────────────────────────────────


async def test_leaderboard_corrupted_json_falls_back_to_backup(tmp_path):
    """Corrupted primary file should fall back to backup."""
    data_file = str(tmp_path / "lb.json")
    backup_file = data_file + ".bak"

    # Create a valid leaderboard with some data
    lb = ServerLeaderboard(data_file=data_file)
    await lb.modify_currency(1, 777)

    # Force a reload so the backup is written from the good primary file
    lb_reload = ServerLeaderboard(data_file=data_file)
    stats = await lb_reload.get_user_stats(1)
    assert stats["currency"] == 777

    # Verify backup exists
    import os
    assert os.path.exists(backup_file)

    # Now corrupt the primary file
    with open(data_file, "w", encoding="utf-8") as f:
        f.write("{{{{not valid json!!!!!")

    # Reload -- should recover from backup
    lb2 = ServerLeaderboard(data_file=data_file)
    stats2 = await lb2.get_user_stats(1)
    assert stats2["currency"] == 777


async def test_leaderboard_corrupted_both_files_empty_state(tmp_path):
    """Corrupted primary and backup should start with empty state."""
    data_file = str(tmp_path / "lb.json")
    backup_file = data_file + ".bak"

    with open(data_file, "w", encoding="utf-8") as f:
        f.write("GARBAGE")
    with open(backup_file, "w", encoding="utf-8") as f:
        f.write("ALSO GARBAGE")

    lb = ServerLeaderboard(data_file=data_file)
    stats = await lb.get_user_stats(1)
    assert stats["currency"] == 0  # fresh empty state


async def test_audit_corrupted_json_falls_back_to_backup(tmp_path):
    """Corrupted audit primary file should fall back to backup."""
    data_file = str(tmp_path / "audit.json")
    backup_file = data_file + ".bak"

    audit = GamblingAudit(data_file=data_file)
    res = await audit.record_result(
        user_id=1,
        username="u",
        game="slots",
        amount_delta=50,
        balance_before=100,
        balance_after=150,
        outcome="win",
    )
    audit_id = res["audit_id"]

    # Force a reload to trigger backup creation from the good primary
    audit_reload = GamblingAudit(data_file=data_file)
    import os
    assert os.path.exists(backup_file)

    # Corrupt the primary file
    with open(data_file, "w", encoding="utf-8") as f:
        f.write("NOT JSON")

    # Reload -- should recover from backup
    audit2 = GamblingAudit(data_file=data_file)
    entry = await audit2.get_entry_by_audit_id(audit_id)
    assert entry is not None
    assert entry["amount_delta"] == 50


async def test_audit_corrupted_both_files_empty_state(tmp_path):
    """Corrupted audit primary and backup should start empty."""
    data_file = str(tmp_path / "audit.json")
    backup_file = data_file + ".bak"

    with open(data_file, "w", encoding="utf-8") as f:
        f.write("GARBAGE")
    with open(backup_file, "w", encoding="utf-8") as f:
        f.write("ALSO GARBAGE")

    audit = GamblingAudit(data_file=data_file)
    entries = await audit.get_recent_entries(limit=10)
    assert entries == []


async def test_game_mgmt_corrupted_falls_back_to_defaults(tmp_path):
    """Corrupted game states file should fall back to default states."""
    data_file = str(tmp_path / "gm.json")

    with open(data_file, "w", encoding="utf-8") as f:
        f.write("NOT VALID")

    gm = GameMgmt(data_file=data_file)
    states = gm.get_all_states()
    # Should have default states
    assert states["roulette"] is True
    assert states["gamble"] is False  # gamble defaults to disabled


# ── 6. New user backfill ────────────────────────────────────────────────


async def test_new_user_backfill_on_reload(tmp_path):
    """User created, data saved, reloaded -- newer fields are backfilled."""
    data_file = str(tmp_path / "lb.json")

    # Write a minimal legacy entry without inventory, rpg, penalty fields
    legacy_entry = {
        "heard_messages": 10,
        "strikes": 2,
        "social_score": 5,
        "voice_seconds": 3600,
        "currency": 250,
        "last_daily_claim": 0.0,
        "last_quest_time": 0.0,
        "last_transfer_time": 0.0,
        "game_stats": {
            "roulette": {"wins": 3, "losses": 1},
        },
    }
    raw = _wrap_versioned({"77": legacy_entry})
    with open(data_file, "w", encoding="utf-8") as f:
        json.dump(raw, f)

    lb = ServerLeaderboard(data_file=data_file)
    stats = await lb.get_user_stats(77)

    # Currency and existing data preserved
    assert stats["currency"] == 250
    assert stats["social_score"] == 5

    # Game stats backfilled -- roulette preserved, others defaulted
    assert stats["game_stats"]["roulette"]["wins"] == 3
    assert stats["game_stats"]["roulette"]["losses"] == 1
    assert stats["game_stats"]["blackjack"]["wins"] == 0

    # Inventory backfilled
    assert stats["inventory"] == {}

    # total_gambling_transactions backfilled from game stats (3 wins + 1 loss)
    assert stats["total_gambling_transactions"] == 4


async def test_backfill_rpg_stats_for_legacy_user(tmp_path):
    """A legacy user without RPG stats gets them backfilled on access."""
    data_file = str(tmp_path / "lb.json")

    legacy_entry = {
        "heard_messages": 0,
        "strikes": 0,
        "social_score": 0,
        "voice_seconds": 0,
        "currency": 100,
        "last_daily_claim": 0.0,
        "last_quest_time": 0.0,
        "last_transfer_time": 0.0,
        "game_stats": {},
    }
    raw = _wrap_versioned({"88": legacy_entry})
    with open(data_file, "w", encoding="utf-8") as f:
        json.dump(raw, f)

    lb = ServerLeaderboard(data_file=data_file)
    rpg = await lb.get_rpg_stats(88)
    assert rpg["level"] == RPG_DEFAULT_STATS["level"]
    assert rpg["xp"] == RPG_DEFAULT_STATS["xp"]
    for stat in ("strength", "agility", "intelligence", "luck"):
        assert stat in rpg
