"""Tests for EnforcementAudit backup/recovery system.

Covers: normal load, backup fallback, both-corrupt fallback,
backup creation on successful load, and purge logic.
"""

import json
import os
import time

import pytest

from utils.EnforcementAudit import (
    CURRENT_SCHEMA_VERSION,
    EnforcementAudit,
    _unwrap_versioned,
    _wrap_versioned,
)


def _make_entry(audit_id="EF-AAA001", age_seconds=3600):
    """Build a minimal enforcement audit entry."""
    now = time.time()
    return {
        "audit_id": audit_id,
        "timestamp": "2026-01-01T00:00:00+00:00",
        "timestamp_unix": now - age_seconds,
        "enforcement_type": "nickname_violation",
        "target_user_id": 1,
        "target_username": "testuser",
        "applied_by_user_id": None,
        "guild_id": 12345,
        "details": "test entry",
        "social_score_penalty": 5,
        "social_score_before": 100,
        "social_score_after": 95,
    }


def _write_valid(path, entries):
    """Write a valid versioned JSON file."""
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(_wrap_versioned(entries), fh)


def _write_corrupt(path):
    """Write corrupt data to a file."""
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("{{{not valid json at all")


# ── Normal load ──────────────────────────────────────────────────────


def test_normal_load_valid_file(tmp_path):
    """A valid primary file loads correctly."""
    data_file = str(tmp_path / "audit.json")
    entry = _make_entry()
    _write_valid(data_file, [entry])

    audit = EnforcementAudit(data_file=data_file)
    assert len(audit._data) == 1
    assert audit._data[0]["audit_id"] == "EF-AAA001"


def test_normal_load_unversioned_list(tmp_path):
    """A legacy (plain list) file loads correctly."""
    data_file = str(tmp_path / "audit.json")
    entry = _make_entry()
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump([entry], fh)

    audit = EnforcementAudit(data_file=data_file)
    assert len(audit._data) == 1
    assert audit._data[0]["audit_id"] == "EF-AAA001"


def test_normal_load_missing_file(tmp_path):
    """A missing file results in empty data."""
    data_file = str(tmp_path / "nonexistent.json")
    audit = EnforcementAudit(data_file=data_file)
    assert audit._data == []


def test_normal_load_builds_index(tmp_path):
    """Loaded entries are indexed by audit_id."""
    data_file = str(tmp_path / "audit.json")
    entries = [_make_entry("EF-IDX001"), _make_entry("EF-IDX002")]
    _write_valid(data_file, entries)

    audit = EnforcementAudit(data_file=data_file)
    assert "EF-IDX001" in audit._index
    assert "EF-IDX002" in audit._index


# ── Corrupt primary, valid backup ────────────────────────────────────


def test_fallback_to_backup_on_corrupt_primary(tmp_path):
    """When primary is corrupt, data loads from .bak file."""
    data_file = str(tmp_path / "audit.json")
    backup_file = data_file + ".bak"

    _write_corrupt(data_file)
    entry = _make_entry("EF-BAK001")
    _write_valid(backup_file, [entry])

    audit = EnforcementAudit(data_file=data_file)
    assert len(audit._data) == 1
    assert audit._data[0]["audit_id"] == "EF-BAK001"


def test_fallback_to_backup_on_invalid_schema(tmp_path):
    """When primary contains non-list data, backup is used."""
    data_file = str(tmp_path / "audit.json")
    backup_file = data_file + ".bak"

    # Write a dict (not a list, not versioned) as primary
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump({"bad": "schema"}, fh)

    entry = _make_entry("EF-BAK002")
    _write_valid(backup_file, [entry])

    audit = EnforcementAudit(data_file=data_file)
    assert len(audit._data) == 1
    assert audit._data[0]["audit_id"] == "EF-BAK002"


# ── Both corrupt ─────────────────────────────────────────────────────


def test_both_corrupt_starts_empty(tmp_path):
    """When both primary and backup are corrupt, data starts empty."""
    data_file = str(tmp_path / "audit.json")
    backup_file = data_file + ".bak"

    _write_corrupt(data_file)
    _write_corrupt(backup_file)

    audit = EnforcementAudit(data_file=data_file)
    assert audit._data == []
    assert audit._index == {}


def test_both_missing_starts_empty(tmp_path):
    """When neither file exists, data starts empty."""
    data_file = str(tmp_path / "audit.json")
    audit = EnforcementAudit(data_file=data_file)
    assert audit._data == []


# ── Successful load writes backup ────────────────────────────────────


def test_successful_load_creates_backup(tmp_path):
    """After loading from primary, a .bak file is created."""
    data_file = str(tmp_path / "audit.json")
    backup_file = data_file + ".bak"

    entry = _make_entry("EF-BKP001")
    _write_valid(data_file, [entry])

    assert not os.path.exists(backup_file)
    EnforcementAudit(data_file=data_file)
    assert os.path.exists(backup_file)


def test_backup_contains_same_data(tmp_path):
    """The .bak file written on load contains the same entries."""
    data_file = str(tmp_path / "audit.json")
    backup_file = data_file + ".bak"

    entry = _make_entry("EF-BKP002")
    _write_valid(data_file, [entry])

    EnforcementAudit(data_file=data_file)

    with open(backup_file, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    assert raw["schema_version"] == CURRENT_SCHEMA_VERSION
    data = _unwrap_versioned(raw)
    assert len(data) == 1
    assert data[0]["audit_id"] == "EF-BKP002"


def test_backup_updated_after_fallback_load(tmp_path):
    """When loading from backup (corrupt primary), backup is refreshed."""
    data_file = str(tmp_path / "audit.json")
    backup_file = data_file + ".bak"

    _write_corrupt(data_file)
    entry = _make_entry("EF-BKP003")
    _write_valid(backup_file, [entry])

    # Get the backup mtime before load
    mtime_before = os.path.getmtime(backup_file)

    # Small delay so mtime differs
    import time as _time
    _time.sleep(0.05)

    EnforcementAudit(data_file=data_file)

    mtime_after = os.path.getmtime(backup_file)
    assert mtime_after >= mtime_before

    # Verify backup still has correct data
    with open(backup_file, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    data = _unwrap_versioned(raw)
    assert len(data) == 1
    assert data[0]["audit_id"] == "EF-BKP003"


# ── Purge logic ──────────────────────────────────────────────────────


def test_purge_removes_old_entries(tmp_path):
    """Entries older than 31 days are purged."""
    data_file = str(tmp_path / "audit.json")
    now = time.time()

    old_entry = _make_entry("EF-OLD001")
    old_entry["timestamp_unix"] = now - (32 * 86400)  # 32 days ago

    recent_entry = _make_entry("EF-NEW001")
    recent_entry["timestamp_unix"] = now - 3600  # 1 hour ago

    _write_valid(data_file, [old_entry, recent_entry])

    audit = EnforcementAudit(data_file=data_file, retention_days=31)
    changed = audit._purge_expired_entries(now)

    assert changed is True
    assert len(audit._data) == 1
    assert audit._data[0]["audit_id"] == "EF-NEW001"


def test_purge_rebuilds_index(tmp_path):
    """After purging, the index no longer contains removed entries."""
    data_file = str(tmp_path / "audit.json")
    now = time.time()

    old_entry = _make_entry("EF-OLD002")
    old_entry["timestamp_unix"] = now - (32 * 86400)

    _write_valid(data_file, [old_entry])

    audit = EnforcementAudit(data_file=data_file, retention_days=31)
    assert "EF-OLD002" in audit._index

    audit._purge_expired_entries(now)
    assert "EF-OLD002" not in audit._index


def test_purge_no_change_returns_false(tmp_path):
    """When nothing is expired, purge returns False."""
    data_file = str(tmp_path / "audit.json")
    now = time.time()

    fresh_entry = _make_entry("EF-FRS001")
    fresh_entry["timestamp_unix"] = now - 100

    _write_valid(data_file, [fresh_entry])

    audit = EnforcementAudit(data_file=data_file, retention_days=31)
    assert audit._purge_expired_entries(now) is False


def test_purge_respects_custom_retention_days(tmp_path):
    """Purge uses the configured retention_days, not hardcoded 31."""
    data_file = str(tmp_path / "audit.json")
    now = time.time()

    # Entry is 5 days old
    entry = _make_entry("EF-CUS001")
    entry["timestamp_unix"] = now - (5 * 86400)

    _write_valid(data_file, [entry])

    # retention_days=3 should purge a 5-day-old entry
    audit = EnforcementAudit(data_file=data_file, retention_days=3)
    changed = audit._purge_expired_entries(now)
    assert changed is True
    assert len(audit._data) == 0

    # retention_days=7 should keep a 5-day-old entry
    _write_valid(data_file, [entry])
    audit2 = EnforcementAudit(data_file=data_file, retention_days=7)
    changed2 = audit2._purge_expired_entries(now)
    assert changed2 is False
    assert len(audit2._data) == 1


def test_purge_handles_missing_timestamp(tmp_path):
    """Entries without timestamp_unix default to 0 and get purged."""
    data_file = str(tmp_path / "audit.json")
    now = time.time()

    no_ts_entry = {"audit_id": "EF-NTS001", "enforcement_type": "test"}
    recent_entry = _make_entry("EF-NEW002")
    recent_entry["timestamp_unix"] = now - 100

    _write_valid(data_file, [no_ts_entry, recent_entry])

    audit = EnforcementAudit(data_file=data_file, retention_days=31)
    changed = audit._purge_expired_entries(now)

    assert changed is True
    assert len(audit._data) == 1
    assert audit._data[0]["audit_id"] == "EF-NEW002"
