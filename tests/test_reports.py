"""Tests for the ReportManager utility."""

import json
import pytest

from utils.ReportManager import ReportManager


@pytest.fixture
def manager(tmp_path):
    path = str(tmp_path / "reports.json")
    return ReportManager(data_file=path)


@pytest.mark.asyncio
async def test_create_report(manager):
    report = await manager.create_report(
        user_id=123, username="testuser#1234",
        transaction_id="GA-ABCD1234",
        reason="Blackjack paid wrong amount",
    )
    assert report["report_id"].startswith("RPT-")
    assert report["user_id"] == 123
    assert report["transaction_id"] == "GA-ABCD1234"
    assert report["reason"] == "Blackjack paid wrong amount"
    assert "timestamp" in report
    assert "timestamp_unix" in report


@pytest.mark.asyncio
async def test_get_user_reports(manager):
    await manager.create_report(111, "user1", "GA-0001", "reason 1")
    await manager.create_report(222, "user2", "GA-0002", "reason 2")
    await manager.create_report(111, "user1", "GA-0003", "reason 3")

    user1_reports = manager.get_user_reports(111)
    assert len(user1_reports) == 2
    # Newest first
    assert user1_reports[0]["transaction_id"] == "GA-0003"
    assert user1_reports[1]["transaction_id"] == "GA-0001"

    user2_reports = manager.get_user_reports(222)
    assert len(user2_reports) == 1


@pytest.mark.asyncio
async def test_get_user_reports_limit(manager):
    for i in range(5):
        await manager.create_report(111, "user1", f"GA-{i:04d}", f"reason {i}")

    reports = manager.get_user_reports(111, limit=3)
    assert len(reports) == 3
    # Should be the 3 most recent
    assert reports[0]["transaction_id"] == "GA-0004"


@pytest.mark.asyncio
async def test_get_all_reports(manager):
    await manager.create_report(111, "user1", "GA-0001", "reason 1")
    await manager.create_report(222, "user2", "GA-0002", "reason 2")
    await manager.create_report(333, "user3", "GA-0003", "reason 3")

    all_reports = manager.get_all_reports(limit=10)
    assert len(all_reports) == 3
    # Newest first
    assert all_reports[0]["transaction_id"] == "GA-0003"


@pytest.mark.asyncio
async def test_get_all_reports_limit(manager):
    for i in range(15):
        await manager.create_report(111, "user1", f"GA-{i:04d}", f"reason {i}")

    reports = manager.get_all_reports(limit=5)
    assert len(reports) == 5


@pytest.mark.asyncio
async def test_find_report(manager):
    report = await manager.create_report(111, "user1", "GA-0001", "reason")
    found = manager.find_report(report["report_id"])
    assert found is not None
    assert found["report_id"] == report["report_id"]

    not_found = manager.find_report("RPT-NONEXIST")
    assert not_found is None


@pytest.mark.asyncio
async def test_total_count(manager):
    assert manager.get_total_report_count() == 0
    await manager.create_report(111, "user1", "GA-0001", "reason")
    assert manager.get_total_report_count() == 1
    await manager.create_report(222, "user2", "GA-0002", "reason")
    assert manager.get_total_report_count() == 2


@pytest.mark.asyncio
async def test_persistence(tmp_path):
    path = str(tmp_path / "reports.json")
    m1 = ReportManager(data_file=path)
    report = await m1.create_report(111, "user1", "GA-0001", "persisted reason")

    # Load fresh from disk
    m2 = ReportManager(data_file=path)
    found = m2.find_report(report["report_id"])
    assert found is not None
    assert found["reason"] == "persisted reason"


@pytest.mark.asyncio
async def test_whitespace_stripped(manager):
    report = await manager.create_report(
        111, "user1", "  GA-0001  ", "  extra spaces  ",
    )
    assert report["transaction_id"] == "GA-0001"
    assert report["reason"] == "extra spaces"


def test_empty_reports_no_user(manager):
    assert manager.get_user_reports(999) == []


def test_empty_reports_all(manager):
    assert manager.get_all_reports() == []
