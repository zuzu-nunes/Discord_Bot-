"""Tests for main.py cog loading system."""

import pytest
from unittest.mock import AsyncMock, patch

# The expected extensions list from load_extensions()
EXPECTED_EXTENSIONS = [
    "cogs.leaderboard",
    "cogs.enforcement",
    "cogs.casino",
    "cogs.xtreme_holdem",
    "cogs.table_games",
    "cogs.trivia",
    "cogs.music",
    "cogs.radio",
    "cogs.poker",
    "cogs.lottery",
    "cogs.rpg",
    "cogs.economy",
    "cogs.reports",
    "cogs.jeffprady",
    "cogs.tcg",
    "cogs.pets",
    "cogs.overwatch",
    "cogs.game_ranks",
    "cogs.activity_earning",
    "cogs.activity_api",
    "cogs.assistant",
    "cogs.voice_professor",
    "cogs.game_vc",
    "cogs.freedom250",
]


@pytest.fixture
def mock_bot():
    """Patch the module-level bot in main.py with a mock."""
    mock = AsyncMock()
    mock.load_extension = AsyncMock()
    mock.get_cog = lambda name: None  # No Music cog during tests
    with patch("main.bot", mock):
        yield mock


async def test_load_extensions_loads_all_expected(mock_bot):
    """load_extensions calls bot.load_extension for every expected cog."""
    from main import load_extensions

    await load_extensions()

    loaded = [call.args[0] for call in mock_bot.load_extension.call_args_list]
    assert loaded == EXPECTED_EXTENSIONS


async def test_load_extensions_continues_after_failure(mock_bot):
    """When one cog raises, the rest still load."""
    from main import load_extensions

    failing_ext = "cogs.casino"

    async def side_effect(ext):
        if ext == failing_ext:
            raise RuntimeError("Simulated load failure")

    mock_bot.load_extension.side_effect = side_effect

    # Should NOT raise even though one extension fails
    await load_extensions()

    loaded = [call.args[0] for call in mock_bot.load_extension.call_args_list]
    # Every extension should have been attempted, including the failing one
    assert loaded == EXPECTED_EXTENSIONS


async def test_load_extensions_multiple_failures(mock_bot):
    """Multiple cog failures don't prevent the remaining cogs from loading."""
    from main import load_extensions

    failing = {"cogs.casino", "cogs.music", "cogs.rpg"}

    async def side_effect(ext):
        if ext in failing:
            raise RuntimeError(f"Simulated failure for {ext}")

    mock_bot.load_extension.side_effect = side_effect

    await load_extensions()

    loaded = [call.args[0] for call in mock_bot.load_extension.call_args_list]
    assert loaded == EXPECTED_EXTENSIONS


async def test_leaderboard_loads_first(mock_bot):
    """Leaderboard must be the first extension loaded (other cogs depend on it)."""
    from main import load_extensions

    await load_extensions()

    first_loaded = mock_bot.load_extension.call_args_list[0].args[0]
    assert first_loaded == "cogs.leaderboard"
