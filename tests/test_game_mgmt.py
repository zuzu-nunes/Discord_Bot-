"""Tests for utils/GameMgmt.py.

Covers: is_enabled, set_enabled, KNOWN_GAMES validation, and loading
from missing/corrupt/legacy files.
"""

import json

import pytest

from utils.GameMgmt import (
    DEFAULT_STATES,
    KNOWN_GAMES,
    GameMgmt,
    _wrap_versioned,
)


@pytest.fixture
def mgmt(tmp_path):
    """Create a real GameMgmt backed by a temp file."""
    data_file = str(tmp_path / "data" / "game_states.json")
    return GameMgmt(data_file=data_file)


# ── is_enabled ────────────────────────────────────────────────────────


def test_is_enabled_default_states(mgmt):
    """All known games should match DEFAULT_STATES."""
    for key, expected in DEFAULT_STATES.items():
        assert mgmt.is_enabled(key) is expected, f"{key} should be {expected}"


def test_is_enabled_unknown_game_returns_true(mgmt):
    """Unknown game keys are treated as enabled."""
    assert mgmt.is_enabled("totally_fake_game") is True


def test_is_enabled_gamble_disabled_by_default(mgmt):
    """'gamble' is the one game disabled by default."""
    assert mgmt.is_enabled("gamble") is False


# ── set_enabled ───────────────────────────────────────────────────────


async def test_set_enabled_toggles_state(mgmt):
    assert mgmt.is_enabled("roulette") is True
    result = await mgmt.set_enabled("roulette", False)
    assert result["success"] is True
    assert result["enabled"] is False
    assert mgmt.is_enabled("roulette") is False

    result = await mgmt.set_enabled("roulette", True)
    assert result["success"] is True
    assert mgmt.is_enabled("roulette") is True


async def test_set_enabled_unknown_game_fails(mgmt):
    result = await mgmt.set_enabled("nonexistent_game", True)
    assert result["success"] is False
    assert result["reason"] == "unknown_game"


async def test_set_enabled_persists_to_file(tmp_path):
    """State survives a reload from disk."""
    data_file = str(tmp_path / "data" / "persist_states.json")
    mgmt1 = GameMgmt(data_file=data_file)
    await mgmt1.set_enabled("slots", False)

    # Create a new instance from the same file
    mgmt2 = GameMgmt(data_file=data_file)
    assert mgmt2.is_enabled("slots") is False


async def test_set_enabled_case_insensitive(mgmt):
    result = await mgmt.set_enabled("ROULETTE", False)
    assert result["success"] is True
    assert mgmt.is_enabled("roulette") is False


async def test_set_enabled_unknown_game_fails(mgmt):
    result = await mgmt.set_enabled("totally_fake_game_xyz", True)
    assert result["success"] is False
    assert result["reason"] == "unknown_game"


# ── KNOWN_GAMES validation ───────────────────────────────────────────


def test_known_games_keys_are_strings():
    for key in KNOWN_GAMES:
        assert isinstance(key, str), f"Key {key!r} should be a string"


def test_known_games_values_are_strings():
    for key, value in KNOWN_GAMES.items():
        assert isinstance(value, str), f"Value for {key!r} should be a string, got {type(value)}"


def test_known_games_keys_are_lowercase():
    """All keys should be lowercase for consistent lookup."""
    for key in KNOWN_GAMES:
        assert key == key.lower(), f"Key {key!r} should be lowercase"


def test_known_games_not_empty():
    assert len(KNOWN_GAMES) > 0


def test_default_states_covers_all_known_games():
    """DEFAULT_STATES should have an entry for every KNOWN_GAMES key."""
    for key in KNOWN_GAMES:
        assert key in DEFAULT_STATES, f"{key} missing from DEFAULT_STATES"


def test_known_games_includes_table_games():
    assert "threecardpoker" in KNOWN_GAMES
    assert "caribbeanstud" in KNOWN_GAMES
    assert "letitride" in KNOWN_GAMES


# ── Loading edge cases ───────────────────────────────────────────────


def test_load_missing_file(tmp_path):
    """GameMgmt uses defaults when the file doesn't exist."""
    data_file = str(tmp_path / "data" / "missing.json")
    mgmt = GameMgmt(data_file=data_file)
    assert mgmt.is_enabled("roulette") is True
    assert mgmt.is_enabled("gamble") is False


def test_load_corrupt_file(tmp_path):
    """GameMgmt uses defaults when the file is corrupt."""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    data_file = str(data_dir / "corrupt.json")
    with open(data_file, "w", encoding="utf-8") as fh:
        fh.write("not json at all!!!")

    mgmt = GameMgmt(data_file=data_file)
    # Should fall back to defaults
    assert mgmt.is_enabled("roulette") is True
    assert mgmt.is_enabled("gamble") is False


def test_load_versioned_file(tmp_path):
    """GameMgmt correctly loads a versioned JSON file."""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    data_file = str(data_dir / "states.json")
    states = {"roulette": False, "slots": True, "gamble": True}
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(_wrap_versioned(states), fh)

    mgmt = GameMgmt(data_file=data_file)
    assert mgmt.is_enabled("roulette") is False
    assert mgmt.is_enabled("slots") is True
    assert mgmt.is_enabled("gamble") is True


def test_load_legacy_unversioned_file(tmp_path):
    """GameMgmt correctly loads a legacy (unversioned) JSON file."""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    data_file = str(data_dir / "legacy.json")
    # Write raw dict without versioned envelope
    states = {"blackjack": False, "roulette": True}
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(states, fh)

    mgmt = GameMgmt(data_file=data_file)
    assert mgmt.is_enabled("blackjack") is False
    assert mgmt.is_enabled("roulette") is True
    # Games not in the file should get their defaults
    assert mgmt.is_enabled("gamble") is False


def test_load_ignores_unknown_keys_in_file(tmp_path):
    """Unknown game keys in the file don't cause errors."""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    data_file = str(data_dir / "extra.json")
    states = {"roulette": False, "fake_game_xyz": True}
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(_wrap_versioned(states), fh)

    mgmt = GameMgmt(data_file=data_file)
    assert mgmt.is_enabled("roulette") is False
    # fake_game_xyz is not in KNOWN_GAMES so it's not stored
    all_states = mgmt.get_all_states()
    assert "fake_game_xyz" not in all_states


def test_get_all_states_returns_copy(mgmt):
    """get_all_states returns a copy, not a reference."""
    states = mgmt.get_all_states()
    states["roulette"] = False  # mutate the copy
    assert mgmt.is_enabled("roulette") is True  # original unaffected
