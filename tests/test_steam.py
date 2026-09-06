"""Tests for the Steam-linking utilities (utils/steam_api, utils/steam_links).

Pure logic only — no network. The Steam Web API calls themselves aren't exercised
here (they need a live key); we cover input parsing, the configured flag, and the
JSON-backed link store's set/get/remove/persist behaviour.
"""

from utils.steam_api import SteamAPI
from utils.steam_links import SteamLinks


def test_parse_input_id64():
    assert SteamAPI.parse_input("76561197960287930") == ("id64", "76561197960287930")


def test_parse_input_profile_url():
    assert SteamAPI.parse_input(
        "https://steamcommunity.com/profiles/76561197960287930/"
    ) == ("id64", "76561197960287930")


def test_parse_input_vanity_url():
    assert SteamAPI.parse_input(
        "https://steamcommunity.com/id/gabelogannewell/"
    ) == ("vanity", "gabelogannewell")


def test_parse_input_bare_vanity():
    assert SteamAPI.parse_input("  gaben ") == ("vanity", "gaben")


def test_configured_flag_reflects_key_presence():
    assert SteamAPI(api_key="").configured is False
    assert SteamAPI(api_key="ABC123").configured is True


async def test_steam_links_set_get_remove_and_persist(tmp_path):
    path = str(tmp_path / "steam_links.json")
    store = SteamLinks(data_file=path)

    assert store.get(123) is None
    await store.set_link(123, "76561197960287930")
    assert store.get(123) == "76561197960287930"

    # Survives a reload from disk.
    reloaded = SteamLinks(data_file=path)
    assert reloaded.get(123) == "76561197960287930"

    # get_many returns only the linked subset.
    await store.set_link(456, "76561198000000000")
    assert store.get_many([123, 456, 789]) == {
        123: "76561197960287930", 456: "76561198000000000",
    }

    assert await store.remove_link(123) is True
    assert store.get(123) is None
    assert await store.remove_link(999) is False   # nothing to remove
