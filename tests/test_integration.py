"""Cross-module integration tests.

Covers:
1. Leaderboard + Audit flow -- currency modifications and game result recording
2. Schema versioning round-trip for all 3 utilities
3. Backup utility -- creation, pruning, and missing-file handling
"""

import json
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from utils.ServerLeaderboard import (
    CURRENT_SCHEMA_VERSION as LB_SCHEMA_VERSION,
    ServerLeaderboard,
    _unwrap_versioned as lb_unwrap,
    _wrap_versioned as lb_wrap,
)
from utils.GamblingAudit import (
    CURRENT_SCHEMA_VERSION as AUDIT_SCHEMA_VERSION,
    GamblingAudit,
    _unwrap_versioned as audit_unwrap,
    _wrap_versioned as audit_wrap,
)
from utils.GameMgmt import (
    CURRENT_SCHEMA_VERSION as GM_SCHEMA_VERSION,
    DEFAULT_STATES,
    GameMgmt,
    _unwrap_versioned as gm_unwrap,
    _wrap_versioned as gm_wrap,
)


# ── 1. Leaderboard + Audit flow ─────────────────────────────────────────


async def test_currency_modification_and_game_result(tmp_path):
    """Modify currency, record a game result, and verify consistent state."""
    lb = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
    audit = GamblingAudit(data_file=str(tmp_path / "audit.json"))
    user_id = 42

    # Give user some currency
    result = await lb.modify_currency(user_id, 500)
    assert result["success"] is True
    assert result["new_balance"] == 500

    # Simulate a win: deduct wager, add winnings
    deduct = await lb.modify_currency(user_id, -100)
    assert deduct["success"] is True
    assert deduct["new_balance"] == 400

    add = await lb.modify_currency(user_id, 200)
    assert add["success"] is True
    assert add["new_balance"] == 600

    # Record the game result
    game_res = await lb.record_game_result(user_id, "roulette", won=True)
    assert game_res["success"] is True
    assert game_res["wins"] == 1

    # Record in audit log
    audit_res = await audit.record_result(
        user_id=user_id,
        username="testplayer",
        display_name="Test Player",
        game="roulette",
        amount_delta=100,
        balance_before=400,
        balance_after=600,
        outcome="win",
    )
    assert "audit_id" in audit_res

    # Verify stats are consistent
    stats = await lb.get_user_stats(user_id)
    assert stats["currency"] == 600
    assert stats["game_stats"]["roulette"]["wins"] == 1
    assert stats["game_stats"]["roulette"]["losses"] == 0

    # Verify audit entry retrievable
    entry = await audit.get_entry_by_audit_id(audit_res["audit_id"])
    assert entry is not None
    assert entry["user_id"] == user_id
    assert entry["game"] == "roulette"
    assert entry["amount_delta"] == 100


async def test_multiple_games_stats_accumulate(tmp_path):
    """Multiple game results across different games accumulate correctly."""
    lb = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
    user_id = 7

    await lb.record_game_result(user_id, "blackjack", won=True)
    await lb.record_game_result(user_id, "blackjack", won=True)
    await lb.record_game_result(user_id, "blackjack", won=False)
    await lb.record_game_result(user_id, "slots", won=False)

    stats = await lb.get_user_stats(user_id)
    assert stats["game_stats"]["blackjack"]["wins"] == 2
    assert stats["game_stats"]["blackjack"]["losses"] == 1
    assert stats["game_stats"]["slots"]["losses"] == 1
    assert stats["game_stats"]["overall"]["wins"] == 2
    assert stats["game_stats"]["overall"]["losses"] == 2


async def test_audit_recent_count_tracks_across_records(tmp_path):
    """Each record_result call increments the recent transaction count."""
    audit = GamblingAudit(data_file=str(tmp_path / "audit.json"))
    user_id = 99

    for i in range(5):
        res = await audit.record_result(
            user_id=user_id,
            username="u",
            game="slots",
            amount_delta=-10,
            balance_before=1000 - i * 10,
            balance_after=990 - i * 10,
            outcome="loss",
        )
    assert res["recent_count"] == 5

    count = await audit.get_recent_transaction_count(user_id)
    assert count == 5


# ── 2. Schema versioning round-trip ─────────────────────────────────────


async def test_leaderboard_schema_round_trip(tmp_path):
    """Write versioned leaderboard data, reload, verify integrity."""
    data_file = str(tmp_path / "lb.json")

    lb1 = ServerLeaderboard(data_file=data_file)
    await lb1.modify_currency(1, 999)
    await lb1.record_game_result(1, "craps", won=True)

    # Reload from same file
    lb2 = ServerLeaderboard(data_file=data_file)
    stats = await lb2.get_user_stats(1)
    assert stats["currency"] == 999
    assert stats["game_stats"]["craps"]["wins"] == 1

    # Verify on-disk format includes schema_version
    with open(data_file, "r", encoding="utf-8") as f:
        raw = json.load(f)
    assert raw["schema_version"] == LB_SCHEMA_VERSION
    assert "data" in raw


async def test_audit_schema_round_trip(tmp_path):
    """Write versioned audit data, reload, verify integrity."""
    data_file = str(tmp_path / "audit.json")

    a1 = GamblingAudit(data_file=data_file)
    res = await a1.record_result(
        user_id=1,
        username="u",
        game="slots",
        amount_delta=50,
        balance_before=100,
        balance_after=150,
        outcome="win",
    )
    audit_id = res["audit_id"]

    # Reload
    a2 = GamblingAudit(data_file=data_file)
    entry = await a2.get_entry_by_audit_id(audit_id)
    assert entry is not None
    assert entry["amount_delta"] == 50

    # Verify on-disk format
    with open(data_file, "r", encoding="utf-8") as f:
        raw = json.load(f)
    assert raw["schema_version"] == AUDIT_SCHEMA_VERSION
    assert isinstance(raw["data"], list)


async def test_game_mgmt_schema_round_trip(tmp_path):
    """Write versioned game states, reload, verify integrity."""
    data_file = str(tmp_path / "data" / "game_states.json")
    (tmp_path / "data").mkdir()

    gm1 = GameMgmt(data_file=data_file)
    await gm1.set_enabled("slots", False)

    # Reload
    gm2 = GameMgmt(data_file=data_file)
    assert gm2.is_enabled("slots") is False
    assert gm2.is_enabled("roulette") is True  # default

    # Verify on-disk format
    with open(data_file, "r", encoding="utf-8") as f:
        raw = json.load(f)
    assert raw["schema_version"] == GM_SCHEMA_VERSION
    assert isinstance(raw["data"], dict)


# ── 3. Backup utility ───────────────────────────────────────────────────


def test_backup_creates_files(tmp_path):
    """backup_data_files() creates backup copies for each existing source."""
    from utils.backup import _MAX_BACKUPS_PER_FILE

    backup_dir = tmp_path / "data" / "backups"
    src_lb = tmp_path / "data" / "server_leaderboard_data.json"
    src_audit = tmp_path / "data" / "server_gambling_log.json"
    src_gs = tmp_path / "data" / "game_states.json"

    (tmp_path / "data").mkdir(exist_ok=True)
    src_lb.write_text("{}", encoding="utf-8")
    src_audit.write_text("[]", encoding="utf-8")
    src_gs.write_text("{}", encoding="utf-8")

    data_files = [src_lb, src_audit, src_gs]

    with patch("utils.backup._BACKUP_DIR", backup_dir), \
         patch("utils.backup._DATA_FILES", data_files), \
         patch("utils.backup._PROJECT_ROOT", tmp_path):
        from utils.backup import backup_data_files
        backup_data_files()

    assert backup_dir.exists()
    backups = list(backup_dir.glob("*.json"))
    assert len(backups) == 3


def test_backup_prunes_old_copies(tmp_path):
    """Only the 5 most recent backups per file stem are kept."""
    from utils.backup import _MAX_BACKUPS_PER_FILE

    backup_dir = tmp_path / "data" / "backups"
    backup_dir.mkdir(parents=True)

    src_file = tmp_path / "server_leaderboard_data.json"
    src_file.write_text("{}", encoding="utf-8")

    data_files = [src_file]

    with patch("utils.backup._BACKUP_DIR", backup_dir), \
         patch("utils.backup._DATA_FILES", data_files), \
         patch("utils.backup._PROJECT_ROOT", tmp_path):
        from utils.backup import backup_data_files

        # Create 7 backups by calling multiple times
        for i in range(7):
            # Write a unique file each time so the backup doesn't refuse
            src_file.write_text(json.dumps({"iteration": i}), encoding="utf-8")
            backup_data_files()

    backups = sorted(
        backup_dir.glob("server_leaderboard_data.*.json"),
        key=lambda p: p.stat().st_mtime,
    )
    assert len(backups) <= _MAX_BACKUPS_PER_FILE


def test_backup_handles_missing_files(tmp_path):
    """backup_data_files() logs and skips files that do not exist."""
    backup_dir = tmp_path / "data" / "backups"

    # Point at non-existent source files
    missing = tmp_path / "no_such_file.json"
    data_files = [missing]

    with patch("utils.backup._BACKUP_DIR", backup_dir), \
         patch("utils.backup._DATA_FILES", data_files), \
         patch("utils.backup._PROJECT_ROOT", tmp_path):
        from utils.backup import backup_data_files
        # Should not raise
        backup_data_files()

    # Backup dir may or may not exist; if it does, it should be empty of data backups
    if backup_dir.exists():
        assert len(list(backup_dir.glob("*.json"))) == 0
