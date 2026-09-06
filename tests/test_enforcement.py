"""Tests for the enforcement audit system and enforcement cog utilities."""

import asyncio
import json
import os
import tempfile
import time

import pytest

from utils.EnforcementAudit import EnforcementAudit


@pytest.fixture
def audit(tmp_path):
    """Create an EnforcementAudit instance backed by a temp file."""
    path = str(tmp_path / "enforcement_log.json")
    return EnforcementAudit(data_file=path, retention_days=31)


# -- EnforcementAudit tests ------------------------------------------------


async def test_record_action_returns_ef_prefix(audit):
    result = await audit.record_action(
        enforcement_type="nickname_violation",
        target_user_id=123,
        target_username="testuser",
        details="Changed nick early",
        social_score_penalty=15,
        social_score_before=50,
        social_score_after=35,
    )
    assert result["audit_id"].startswith("EF-")
    assert len(result["audit_id"]) == 9  # EF- + 6 hex chars


async def test_record_action_persists_to_disk(audit):
    await audit.record_action(
        enforcement_type="nickname_violation",
        target_user_id=456,
        details="test",
    )
    # Verify file was written
    assert os.path.exists(audit.data_file)
    with open(audit.data_file) as f:
        raw = json.load(f)
    data = raw["data"]
    assert len(data) == 1
    assert data[0]["target_user_id"] == 456
    assert data[0]["enforcement_type"] == "nickname_violation"


async def test_get_entry_by_id(audit):
    result = await audit.record_action(
        enforcement_type="nickname_violation",
        target_user_id=789,
        details="lookup test",
    )
    entry = await audit.get_entry_by_id(result["audit_id"])
    assert entry is not None
    assert entry["target_user_id"] == 789
    assert entry["details"] == "lookup test"


async def test_get_entry_by_id_not_found(audit):
    entry = await audit.get_entry_by_id("EF-ZZZZZZ")
    assert entry is None


async def test_get_recent_entries_ordering(audit):
    for i in range(5):
        await audit.record_action(
            enforcement_type="nickname_violation",
            target_user_id=100 + i,
            details=f"entry {i}",
        )
    entries = await audit.get_recent_entries(limit=3)
    assert len(entries) == 3
    # Newest first
    assert entries[0]["details"] == "entry 4"
    assert entries[1]["details"] == "entry 3"
    assert entries[2]["details"] == "entry 2"


async def test_get_recent_entries_filter_by_user(audit):
    await audit.record_action(
        enforcement_type="nickname_violation", target_user_id=111, details="a"
    )
    await audit.record_action(
        enforcement_type="nickname_violation", target_user_id=222, details="b"
    )
    await audit.record_action(
        enforcement_type="nickname_violation", target_user_id=111, details="c"
    )
    entries = await audit.get_recent_entries(user_id=111)
    assert len(entries) == 2
    assert all(e["target_user_id"] == 111 for e in entries)


async def test_get_recent_entries_filter_by_type(audit):
    await audit.record_action(
        enforcement_type="nickname_violation", target_user_id=1, details="a"
    )
    await audit.record_action(
        enforcement_type="other_type", target_user_id=2, details="b"
    )
    entries = await audit.get_recent_entries(type_filter="nickname_violation")
    assert len(entries) == 1
    assert entries[0]["enforcement_type"] == "nickname_violation"


async def test_purge_expired_entries(tmp_path):
    path = str(tmp_path / "enforcement_log.json")
    audit = EnforcementAudit(data_file=path, retention_days=1)

    # Manually inject an old entry
    old_entry = {
        "audit_id": "EF-OLD001",
        "timestamp_unix": time.time() - 200000,  # ~2.3 days ago
        "enforcement_type": "nickname_violation",
        "target_user_id": 999,
        "details": "old",
    }
    audit._data.append(old_entry)
    audit._index[old_entry["audit_id"]] = old_entry

    # Add a fresh entry
    await audit.record_action(
        enforcement_type="nickname_violation", target_user_id=1, details="new"
    )

    # Force purge
    audit._last_purge_time = 0
    entries = await audit.get_recent_entries(limit=100)
    # Old entry should have been purged
    assert len(entries) == 1
    assert entries[0]["details"] == "new"


async def test_record_action_stores_all_fields(audit):
    result = await audit.record_action(
        enforcement_type="nickname_violation",
        target_user_id=42,
        target_username="alice",
        applied_by_user_id=99,
        guild_id=555,
        details="changed nick from Foo to Bar",
        social_score_penalty=15,
        social_score_before=50,
        social_score_after=35,
    )
    entry = await audit.get_entry_by_id(result["audit_id"])
    assert entry["target_user_id"] == 42
    assert entry["target_username"] == "alice"
    assert entry["applied_by_user_id"] == 99
    assert entry["guild_id"] == 555
    assert entry["social_score_penalty"] == 15
    assert entry["social_score_before"] == 50
    assert entry["social_score_after"] == 35


# -- Enforcement cog constants tests ---------------------------------------


def test_enforcement_types_have_required_keys():
    from cogs.enforcement import ENFORCEMENT_TYPES
    for key, cfg in ENFORCEMENT_TYPES.items():
        assert "display_name" in cfg
        assert "social_score_penalty" in cfg
        assert isinstance(cfg["social_score_penalty"], int)


def test_rename_durations_are_positive():
    from cogs.enforcement import RENAME_DURATIONS
    for key, seconds in RENAME_DURATIONS.items():
        assert seconds > 0


def test_rename_duration_labels_match_durations():
    from cogs.enforcement import RENAME_DURATIONS, RENAME_DURATION_LABELS
    assert set(RENAME_DURATIONS.keys()) == set(RENAME_DURATION_LABELS.keys())
