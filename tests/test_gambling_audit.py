"""Tests for utils/GamblingAudit.py.

Covers: record_result, _index lookup, get_recent_transaction_count,
_purge_expired_entries, claim_refund_target, and schema versioning.
"""

import json
import time

import pytest

from utils.GamblingAudit import (
    CURRENT_SCHEMA_VERSION,
    GamblingAudit,
    _unwrap_versioned,
    _wrap_versioned,
)


@pytest.fixture
def audit(tmp_path):
    """Create a real GamblingAudit backed by a temp file."""
    data_file = str(tmp_path / "audit.json")
    return GamblingAudit(data_file=data_file, retention_days=31)


async def _record_one(audit, user_id=1, game="roulette", amount_delta=100):
    """Helper to record a single audit entry."""
    return await audit.record_result(
        user_id=user_id,
        username="testuser",
        display_name="Test User",
        game=game,
        amount_delta=amount_delta,
        balance_before=1000,
        balance_after=1000 + amount_delta,
        outcome="win" if amount_delta > 0 else "loss",
    )


# ── record_result ─────────────────────────────────────────────────────


async def test_record_result_returns_audit_id(audit):
    result = await _record_one(audit)
    assert "audit_id" in result
    assert isinstance(result["audit_id"], str)
    assert len(result["audit_id"]) == 8  # hex[:8].upper()


async def test_record_result_returns_timestamp(audit):
    result = await _record_one(audit)
    assert "timestamp" in result


async def test_record_result_returns_recent_count(audit):
    result = await _record_one(audit)
    assert "recent_count" in result
    assert result["recent_count"] >= 1


async def test_record_result_has_all_fields(audit):
    """The persisted entry should contain all expected fields."""
    result = await _record_one(audit)
    entry = await audit.get_entry_by_audit_id(result["audit_id"])
    assert entry is not None
    for field in (
        "audit_id", "timestamp", "timestamp_unix", "user_id",
        "username", "game", "outcome", "amount_delta",
        "balance_before", "balance_after", "invalidated",
    ):
        assert field in entry, f"Missing field: {field}"
    assert entry["invalidated"] is False
    assert entry["game"] == "roulette"
    assert entry["user_id"] == 1


async def test_record_result_persists_to_disk(tmp_path):
    """After recording, loading a new instance should see the entry."""
    data_file = str(tmp_path / "persist.json")
    audit1 = GamblingAudit(data_file=data_file)
    result = await _record_one(audit1)

    # Create a new instance from the same file
    audit2 = GamblingAudit(data_file=data_file)
    entry = await audit2.get_entry_by_audit_id(result["audit_id"])
    assert entry is not None
    assert entry["audit_id"] == result["audit_id"]


# ── _index lookup (O(1) by audit_id) ─────────────────────────────────


async def test_index_lookup_finds_entry(audit):
    result = await _record_one(audit)
    entry = await audit.get_entry_by_audit_id(result["audit_id"])
    assert entry is not None
    assert entry["audit_id"] == result["audit_id"]


async def test_index_lookup_returns_none_for_missing(audit):
    entry = await audit.get_entry_by_audit_id("ZZZZZZZZ")
    assert entry is None


async def test_index_lookup_case_insensitive(audit):
    result = await _record_one(audit)
    aid = result["audit_id"]
    entry = await audit.get_entry_by_audit_id(aid.lower())
    assert entry is not None


async def test_index_multiple_entries(audit):
    """Multiple entries each get their own index slot."""
    ids = []
    for i in range(5):
        r = await _record_one(audit, user_id=i, amount_delta=i * 10)
        ids.append(r["audit_id"])

    for aid in ids:
        assert await audit.get_entry_by_audit_id(aid) is not None


# ── get_recent_transaction_count ──────────────────────────────────────


async def test_recent_count_within_window(audit):
    for _ in range(3):
        await _record_one(audit, user_id=10)
    count = await audit.get_recent_transaction_count(10, window_seconds=3600)
    assert count == 3


async def test_recent_count_ignores_other_users(audit):
    await _record_one(audit, user_id=10)
    await _record_one(audit, user_id=20)
    count = await audit.get_recent_transaction_count(10, window_seconds=3600)
    assert count == 1


async def test_recent_count_zero_for_unknown_user(audit):
    count = await audit.get_recent_transaction_count(999, window_seconds=3600)
    assert count == 0


async def test_recent_count_ignores_old_entries(tmp_path):
    """Entries older than the window should not be counted."""
    data_file = str(tmp_path / "old.json")
    now = time.time()
    old_entry = {
        "audit_id": "OLDENTRY",
        "timestamp": "2020-01-01T00:00:00+00:00",
        "timestamp_unix": now - 7200,  # 2 hours ago
        "user_id": 10,
        "username": "old",
        "game": "slots",
        "outcome": "win",
        "amount_delta": 50,
        "balance_before": 100,
        "balance_after": 150,
        "invalidated": False,
        "refund_in_progress": False,
    }
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(_wrap_versioned([old_entry]), fh)

    audit = GamblingAudit(data_file=data_file)
    count = await audit.get_recent_transaction_count(10, window_seconds=3600)
    assert count == 0


# ── _purge_expired_entries ────────────────────────────────────────────


def test_purge_removes_old_entries(tmp_path):
    """Entries older than retention_days are purged."""
    data_file = str(tmp_path / "purge.json")
    now = time.time()
    old_entry = {
        "audit_id": "EXPIRED1",
        "timestamp_unix": now - (32 * 86400),  # 32 days ago
        "user_id": 1,
    }
    recent_entry = {
        "audit_id": "RECENT01",
        "timestamp_unix": now - 3600,  # 1 hour ago
        "user_id": 1,
    }
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(_wrap_versioned([old_entry, recent_entry]), fh)

    audit = GamblingAudit(data_file=data_file, retention_days=31)
    changed = audit._purge_expired_entries(now)
    assert changed is True
    assert len(audit._data) == 1
    assert audit._data[0]["audit_id"] == "RECENT01"


def test_purge_rebuilds_index(tmp_path):
    """After purging, the index should not contain removed entries."""
    data_file = str(tmp_path / "purge_idx.json")
    now = time.time()
    old_entry = {
        "audit_id": "GONE0001",
        "timestamp_unix": now - (32 * 86400),
        "user_id": 1,
    }
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(_wrap_versioned([old_entry]), fh)

    audit = GamblingAudit(data_file=data_file, retention_days=31)
    assert audit._find_entry("GONE0001") is not None  # present before purge
    audit._purge_expired_entries(now)
    assert audit._find_entry("GONE0001") is None  # gone after purge


def test_purge_no_change_returns_false(tmp_path):
    """When nothing is expired, purge returns False."""
    data_file = str(tmp_path / "purge_noop.json")
    now = time.time()
    entry = {"audit_id": "FRESH001", "timestamp_unix": now - 100, "user_id": 1}
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(_wrap_versioned([entry]), fh)

    audit = GamblingAudit(data_file=data_file, retention_days=31)
    assert audit._purge_expired_entries(now) is False


# ── claim_refund_target ───────────────────────────────────────────────


async def test_claim_refund_target_success(audit):
    result = await _record_one(audit)
    claim = await audit.claim_refund_target(result["audit_id"], admin_user_id=999)
    assert claim["success"] is True
    assert "entry" in claim
    assert claim["entry"]["refund_in_progress"] is True


async def test_claim_refund_target_not_found(audit):
    claim = await audit.claim_refund_target("NOPE1234", admin_user_id=999)
    assert claim["success"] is False
    assert claim["reason"] == "not_found"


async def test_claim_refund_target_already_invalidated(audit):
    result = await _record_one(audit)
    aid = result["audit_id"]
    # Claim and finalize
    await audit.claim_refund_target(aid, admin_user_id=999)
    await audit.finalize_refund_invalidation(
        aid, admin_user_id=999, refund_audit_id="REFUND01", reason="test"
    )
    # Try to claim again
    claim = await audit.claim_refund_target(aid, admin_user_id=999)
    assert claim["success"] is False
    assert claim["reason"] == "already_invalidated"


async def test_claim_refund_target_already_in_progress(audit):
    result = await _record_one(audit)
    aid = result["audit_id"]
    await audit.claim_refund_target(aid, admin_user_id=999)
    # Second claim should fail
    claim = await audit.claim_refund_target(aid, admin_user_id=888)
    assert claim["success"] is False
    assert claim["reason"] == "refund_in_progress"


# ── Schema versioning ────────────────────────────────────────────────


def test_unwrap_versioned_envelope():
    raw = {"schema_version": 1, "data": [{"audit_id": "A"}]}
    result = _unwrap_versioned(raw)
    assert result == [{"audit_id": "A"}]


def test_unwrap_versioned_legacy_list():
    raw = [{"audit_id": "B"}]
    result = _unwrap_versioned(raw)
    assert result == [{"audit_id": "B"}]


def test_wrap_versioned():
    data = [{"audit_id": "C"}]
    wrapped = _wrap_versioned(data)
    assert wrapped["schema_version"] == CURRENT_SCHEMA_VERSION
    assert wrapped["data"] is data


def test_load_versioned_file(tmp_path):
    """GamblingAudit correctly loads a versioned JSON file."""
    data_file = str(tmp_path / "versioned.json")
    entries = [
        {
            "audit_id": "VERS0001",
            "timestamp_unix": time.time(),
            "user_id": 1,
            "game": "slots",
            "outcome": "win",
        }
    ]
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(_wrap_versioned(entries), fh)

    audit = GamblingAudit(data_file=data_file)
    assert len(audit._data) == 1
    assert audit._find_entry("VERS0001") is not None


def test_load_unversioned_file(tmp_path):
    """GamblingAudit correctly loads a legacy (unversioned) JSON file."""
    data_file = str(tmp_path / "legacy.json")
    entries = [
        {
            "audit_id": "LEGC0001",
            "timestamp_unix": time.time(),
            "user_id": 1,
        }
    ]
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(entries, fh)

    audit = GamblingAudit(data_file=data_file)
    assert len(audit._data) == 1
    assert audit._find_entry("LEGC0001") is not None


def test_load_missing_file(tmp_path):
    """GamblingAudit starts empty when the file doesn't exist."""
    data_file = str(tmp_path / "missing.json")
    audit = GamblingAudit(data_file=data_file)
    assert audit._data == []


def test_load_corrupt_file(tmp_path):
    """GamblingAudit starts empty when the file is corrupt."""
    data_file = str(tmp_path / "corrupt.json")
    with open(data_file, "w", encoding="utf-8") as fh:
        fh.write("{{{not valid json")

    audit = GamblingAudit(data_file=data_file)
    assert audit._data == []
