"""Tests for utils.build_meta — version resolution + lines-of-code counting."""

import json
import os

import pytest

from utils import build_meta


@pytest.fixture(autouse=True)
def _reset_caches():
    """Clear the module-level caches before/after each test so they don't leak."""
    build_meta._stamp_cache = None
    build_meta._stamp_loaded = False
    build_meta._loc_cache = None
    yield
    build_meta._stamp_cache = None
    build_meta._stamp_loaded = False
    build_meta._loc_cache = None


def test_count_lines_of_code_basic(tmp_path):
    (tmp_path / "a.py").write_text("line1\nline2\nline3\n", encoding="utf-8")
    (tmp_path / "b.tsx").write_text("x\ny\n", encoding="utf-8")
    (tmp_path / "notes.md").write_text("ignored\n", encoding="utf-8")  # not code

    result = build_meta.count_lines_of_code(str(tmp_path))

    assert result["total"] == 5
    assert result["files"] == 2
    assert result["by_language"] == {".py": 3, ".tsx": 2}


def test_count_lines_skips_excluded_dirs(tmp_path):
    (tmp_path / "keep.py").write_text("a\nb\n", encoding="utf-8")
    skip = tmp_path / "node_modules"
    skip.mkdir()
    (skip / "dep.js").write_text("lots\nof\nlines\n", encoding="utf-8")

    result = build_meta.count_lines_of_code(str(tmp_path))

    assert result["total"] == 2
    assert result["files"] == 1


def test_get_version_info_from_stamp(tmp_path, monkeypatch):
    stamp = tmp_path / "build_info.json"
    stamp.write_text(json.dumps({
        "commit": "deadbee", "branch": "main", "built_at": "2026-06-21T22:00:00Z",
        "loc": {"total": 42, "files": 2, "by_language": {".py": 42}},
    }), encoding="utf-8")
    monkeypatch.setattr(build_meta, "BUILD_INFO_PATH", str(stamp))

    info = build_meta.get_version_info()
    assert info["commit"] == "deadbee"
    assert info["branch"] == "main"
    assert info["source"] == "stamp"

    # LOC should come straight from the stamp, not a live walk.
    assert build_meta.get_loc() == {"total": 42, "files": 2, "by_language": {".py": 42}}


def test_stamp_unknown_commit_becomes_none(tmp_path, monkeypatch):
    stamp = tmp_path / "build_info.json"
    stamp.write_text(json.dumps({
        "commit": "unknown", "branch": "unknown", "built_at": "2026-06-21T22:00:00Z",
    }), encoding="utf-8")
    monkeypatch.setattr(build_meta, "BUILD_INFO_PATH", str(stamp))

    info = build_meta.get_version_info()
    assert info["commit"] is None
    assert build_meta.format_version() == "built 2026-06-21 22:00 UTC"


def test_get_version_info_from_env(tmp_path, monkeypatch):
    # Point at a non-existent stamp and disable git discovery.
    monkeypatch.setattr(build_meta, "BUILD_INFO_PATH", str(tmp_path / "nope.json"))
    monkeypatch.setattr(build_meta, "_git", lambda *a: None)
    monkeypatch.setenv("BOT_GIT_COMMIT", "cafe123")
    monkeypatch.setenv("BOT_BUILD_TIME", "2026-01-01T00:00:00Z")

    info = build_meta.get_version_info()
    assert info["source"] == "env"
    assert info["commit"] == "cafe123"


def test_get_version_info_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(build_meta, "BUILD_INFO_PATH", str(tmp_path / "nope.json"))
    monkeypatch.setattr(build_meta, "_git", lambda *a: None)
    monkeypatch.delenv("BOT_GIT_COMMIT", raising=False)
    monkeypatch.delenv("BOT_BUILD_TIME", raising=False)

    info = build_meta.get_version_info()
    assert info == {"commit": None, "branch": None, "built_at": None, "source": "unknown"}
    assert build_meta.format_version() == "unknown"


def test_format_version_commit_and_time(tmp_path, monkeypatch):
    monkeypatch.setattr(build_meta, "BUILD_INFO_PATH", str(tmp_path / "nope.json"))
    monkeypatch.setattr(build_meta, "_git", lambda *a: None)
    monkeypatch.delenv("BOT_GIT_COMMIT", raising=False)
    monkeypatch.setenv("BOT_GIT_COMMIT", "abc1234")
    monkeypatch.setenv("BOT_BUILD_TIME", "2026-06-21T18:30:00+00:00")

    assert build_meta.format_version() == "abc1234 · built 2026-06-21 18:30 UTC"


def test_build_stamp_payload():
    payload = build_meta.build_stamp(commit="abc", branch="dev", now="2026-06-21T00:00:00Z")
    assert payload["commit"] == "abc"
    assert payload["branch"] == "dev"
    assert payload["built_at"] == "2026-06-21T00:00:00Z"
    assert "total" in payload["loc"]
    assert "by_language" in payload["loc"]


def test_main_writes_stamp(tmp_path, monkeypatch):
    out = tmp_path / "build_info.json"
    monkeypatch.setattr("sys.argv", [
        "build_meta", "--commit", "feed123", "--branch", "main", "--out", str(out),
    ])
    build_meta._main()

    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["commit"] == "feed123"
    assert os.path.isfile(out)
    assert data["loc"]["total"] >= 0
