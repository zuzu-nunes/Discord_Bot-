# tests/test_overwatch.py
"""Tests for the Overwatch cog utilities — hero resolution, API client cache,
embed builders, and stat helpers."""

import pytest
import time

from utils.overwatch_constants import (
    resolve_hero, resolve_map, stat_bar, winrate_color,
    format_time_played, country_flag,
)
from utils.overwatch_api import TTLCache
from utils.overwatch_embeds import (
    error_embed,
    build_hero_embed,
    build_hero_embed_with_stats,
    build_abilities_embed,
    build_hero_list_page,
    build_roles_embed,
    build_meta_role_embed,
    build_pickrate_embed,
    build_winrate_embed,
    build_compare_embed,
    build_gamemodes_page,
    build_map_embed,
    build_map_list_page,
    build_player_profile_embed,
    build_player_stats_embed,
    build_player_hero_career_embed,
    build_player_top_heroes_page,
    build_counter_embed,
    build_swap_embed,
    build_random_hero_embed,
    build_rotation_embed,
)

# ---------------------------------------------------------------------------
# Hero resolution
# ---------------------------------------------------------------------------

class TestResolveHero:
    def test_direct_key(self):
        assert resolve_hero("ana") == "ana"
        assert resolve_hero("dva") == "dva"
        assert resolve_hero("soldier-76") == "soldier-76"

    def test_common_nicknames(self):
        assert resolve_hero("d.va") == "dva"
        assert resolve_hero("soldier") == "soldier-76"
        assert resolve_hero("s76") == "soldier-76"
        assert resolve_hero("ball") == "wrecking-ball"
        assert resolve_hero("hammond") == "wrecking-ball"
        assert resolve_hero("brig") == "brigitte"
        assert resolve_hero("cass") == "cassidy"
        assert resolve_hero("mccree") == "cassidy"
        assert resolve_hero("zen") == "zenyatta"
        assert resolve_hero("rein") == "reinhardt"
        assert resolve_hero("doom") == "doomfist"
        assert resolve_hero("widow") == "widowmaker"
        assert resolve_hero("hog") == "roadhog"
        assert resolve_hero("jq") == "junker-queen"
        assert resolve_hero("bap") == "baptiste"
        assert resolve_hero("kiri") == "kiriko"

    def test_case_insensitive(self):
        assert resolve_hero("Ana") == "ana"
        assert resolve_hero("DVA") == "dva"
        assert resolve_hero("Soldier") == "soldier-76"
        assert resolve_hero("BALL") == "wrecking-ball"

    def test_whitespace_handling(self):
        assert resolve_hero("  ana  ") == "ana"
        assert resolve_hero("d va") == "dva"  # spaces become dashes

    def test_not_found(self):
        assert resolve_hero("notahero") is None
        assert resolve_hero("") is None

    def test_substring_match(self):
        # "pharah" contains "pharah" — should match
        assert resolve_hero("pharah") == "pharah"

    def test_ambiguous_returns_none(self):
        # If a substring matches multiple heroes, returns None
        # "a" would match many heroes
        result = resolve_hero("a")
        # Should return None because ambiguous, or match "ana" via alias
        # "a" is not in HERO_ALIASES, and is a substring of many keys
        assert result is None


class TestResolveMap:
    def test_known_alias(self):
        assert resolve_map("kings") == "kings-row"
        assert resolve_map("kings row") == "kings-row"
        assert resolve_map("route 66") == "route-66"

    def test_direct_passthrough(self):
        assert resolve_map("some-unknown-map") == "some-unknown-map"


# ---------------------------------------------------------------------------
# Stat helpers
# ---------------------------------------------------------------------------

class TestStatBar:
    def test_basic(self):
        bar = stat_bar(50.0)
        assert "50.0%" in bar
        # Half filled
        assert "\u2588" in bar
        assert "\u2591" in bar

    def test_zero(self):
        bar = stat_bar(0.0)
        assert "0.0%" in bar

    def test_hundred(self):
        bar = stat_bar(100.0)
        assert "100.0%" in bar

    def test_custom_length(self):
        bar = stat_bar(50.0, length=20)
        total_blocks = bar.count("\u2588") + bar.count("\u2591")
        assert total_blocks == 20


class TestWinrateColor:
    def test_green_above_55(self):
        assert winrate_color(60.0) == 0x2ECC71

    def test_yellow_50_55(self):
        assert winrate_color(52.0) == 0xF1C40F

    def test_red_below_50(self):
        assert winrate_color(45.0) == 0xE74C3C


class TestFormatTimePlayed:
    def test_seconds(self):
        assert format_time_played(30) == "30s"

    def test_minutes(self):
        assert format_time_played(300) == "5m"

    def test_hours(self):
        assert format_time_played(7200) == "2h"

    def test_hours_and_minutes(self):
        assert format_time_played(5400) == "1h 30m"


class TestCountryFlag:
    def test_valid_code(self):
        flag = country_flag("us")
        assert len(flag) == 2  # Two regional indicator characters

    def test_none(self):
        assert country_flag(None) == ""

    def test_invalid(self):
        assert country_flag("x") == ""


# ---------------------------------------------------------------------------
# TTL Cache
# ---------------------------------------------------------------------------

class TestTTLCache:
    def test_set_and_get(self):
        cache = TTLCache()
        cache.set("key1", {"data": 42}, ttl=60)
        assert cache.get("key1") == {"data": 42}

    def test_miss(self):
        cache = TTLCache()
        assert cache.get("nonexistent") is None

    def test_expiry(self):
        cache = TTLCache()
        cache.set("key1", "value", ttl=0.01)
        time.sleep(0.02)
        assert cache.get("key1") is None

    def test_invalidate(self):
        cache = TTLCache()
        cache.set("key1", "value", ttl=60)
        cache.invalidate("key1")
        assert cache.get("key1") is None

    def test_clear(self):
        cache = TTLCache()
        cache.set("a", 1, ttl=60)
        cache.set("b", 2, ttl=60)
        cache.clear()
        assert cache.get("a") is None
        assert cache.get("b") is None

    def test_get_with_age(self):
        cache = TTLCache()
        cache.set("key1", "value", ttl=60)
        data, age = cache.get_with_age("key1")
        assert data == "value"
        assert age is not None
        assert age < 2  # Should be near-instant

    def test_get_with_age_miss(self):
        cache = TTLCache()
        data, age = cache.get_with_age("nonexistent")
        assert data is None
        assert age is None

    def test_get_with_age_expired(self):
        cache = TTLCache()
        cache.set("key1", "value", ttl=0.01)
        time.sleep(0.02)
        data, age = cache.get_with_age("key1")
        assert data is None
        assert age is None


# ---------------------------------------------------------------------------
# Embed builders
# ---------------------------------------------------------------------------

MOCK_HERO = {
    "name": "Ana",
    "description": "A versatile support sniper.",
    "portrait": "https://example.com/ana.png",
    "role": "support",
    "location": "Cairo, Egypt",
    "age": 62,
    "birthday": "Jan 1",
    "hitpoints": {"health": 200, "armor": 0, "shields": 0, "total": 200},
    "abilities": [
        {"name": "Biotic Rifle", "description": "Long-range rifle that heals allies and damages enemies.", "icon": "https://x.com/icon.png"},
        {"name": "Sleep Dart", "description": "Fires a dart that puts an enemy to sleep.", "icon": "https://x.com/icon2.png"},
    ],
    "story": {
        "summary": "Ana is a founding member of Overwatch.",
        "media": {"type": "video", "link": "https://youtube.com/watch?v=test"},
        "chapters": [],
    },
}

MOCK_HERO_2 = {
    "name": "Genji",
    "description": "A swift ninja.",
    "portrait": "https://example.com/genji.png",
    "role": "damage",
    "location": "Hanamura, Japan",
    "age": 37,
    "birthday": None,
    "hitpoints": {"health": 200, "armor": 0, "shields": 0, "total": 200},
    "abilities": [
        {"name": "Shuriken", "description": "Throw shurikens.", "icon": "https://x.com/icon.png"},
        {"name": "Deflect", "description": "Deflect projectiles.", "icon": "https://x.com/icon2.png"},
    ],
    "story": None,
}

MOCK_STATS_ENTRY = {"hero": "ana", "pickrate": 8.5, "winrate": 52.3}
MOCK_STATS_ENTRY_2 = {"hero": "genji", "pickrate": 6.1, "winrate": 49.8}

MOCK_STATS_LIST = [
    MOCK_STATS_ENTRY,
    MOCK_STATS_ENTRY_2,
    {"hero": "mercy", "pickrate": 10.2, "winrate": 54.1},
    {"hero": "reinhardt", "pickrate": 7.3, "winrate": 51.0},
    {"hero": "tracer", "pickrate": 5.5, "winrate": 48.9},
]


class TestHeroEmbeds:
    def test_build_hero_embed(self):
        embed = build_hero_embed(MOCK_HERO)
        assert "Ana" in embed.title
        assert embed.thumbnail.url == "https://example.com/ana.png"
        assert len(embed.fields) >= 2  # HP, Info, Abilities

    def test_build_hero_embed_with_stats(self):
        embed = build_hero_embed_with_stats(MOCK_HERO, MOCK_STATS_ENTRY)
        # Should have the stats field
        field_names = [f.name for f in embed.fields]
        assert any("Competitive" in n for n in field_names)

    def test_build_hero_embed_no_stats(self):
        embed = build_hero_embed_with_stats(MOCK_HERO, None)
        field_names = [f.name for f in embed.fields]
        assert not any("Competitive" in n for n in field_names)

    def test_build_abilities_embed(self):
        embed = build_abilities_embed(MOCK_HERO)
        assert "Abilities" in embed.title
        assert len(embed.fields) == 2  # One per ability

    def test_build_hero_list_page(self):
        heroes = [
            {"name": "Ana", "role": "support"},
            {"name": "Genji", "role": "damage"},
        ]
        embed = build_hero_list_page(heroes, 1, 1)
        assert "Ana" in embed.description
        assert "Genji" in embed.description
        assert "1/1" in embed.footer.text

    def test_build_roles_embed(self):
        roles = [
            {"key": "tank", "name": "Tank", "description": "Durable front-line."},
            {"key": "damage", "name": "Damage", "description": "High output."},
            {"key": "support", "name": "Support", "description": "Heal allies."},
        ]
        embed = build_roles_embed(roles)
        assert len(embed.fields) == 3


class TestMetaEmbeds:
    def test_build_meta_role_embed(self):
        embed = build_meta_role_embed("support", MOCK_STATS_LIST, "pc", "competitive", "americas")
        assert "Support" in embed.title
        field_names = [f.name for f in embed.fields]
        assert "Top Pick Rate" in field_names
        assert "Top Win Rate" in field_names

    def test_build_meta_role_embed_empty(self):
        embed = build_meta_role_embed("tank", [], "pc", "competitive", "americas")
        assert "No data" in embed.description

    def test_build_pickrate_embed_single(self):
        embed = build_pickrate_embed(MOCK_STATS_LIST, "ana")
        assert "Ana" in embed.title
        assert "8.5%" in embed.description

    def test_build_pickrate_embed_top10(self):
        embed = build_pickrate_embed(MOCK_STATS_LIST)
        assert "Top 10" in embed.title
        assert "Mercy" in embed.description  # Highest pick rate

    def test_build_winrate_embed_single(self):
        embed = build_winrate_embed(MOCK_STATS_LIST, "ana")
        assert "Ana" in embed.title

    def test_build_winrate_embed_top10(self):
        embed = build_winrate_embed(MOCK_STATS_LIST)
        assert "Top 10" in embed.title

    def test_build_winrate_not_found(self):
        embed = build_winrate_embed(MOCK_STATS_LIST, "nonexistent")
        assert "No data" in embed.description


class TestCompareEmbed:
    def test_basic_comparison(self):
        embed = build_compare_embed(MOCK_HERO, MOCK_HERO_2, MOCK_STATS_ENTRY, MOCK_STATS_ENTRY_2)
        assert "Ana" in embed.title
        assert "Genji" in embed.title
        # Should have verdict
        field_names = [f.name for f in embed.fields]
        assert "Verdict" in field_names

    def test_no_stats(self):
        embed = build_compare_embed(MOCK_HERO, MOCK_HERO_2, None, None)
        assert "Ana" in embed.title
        # Should still work, just no stats fields


class TestMapEmbeds:
    def test_build_gamemodes_page(self):
        modes = [
            {"key": "escort", "name": "Escort", "description": "Push the payload.", "screenshot": "https://x.com/img.jpg"},
            {"key": "control", "name": "Control", "description": "Capture the point."},
        ]
        embed = build_gamemodes_page(modes, 1, 1)
        assert len(embed.fields) == 2

    def test_build_map_embed(self):
        m = {
            "key": "kings-row",
            "name": "King's Row",
            "location": "London, United Kingdom",
            "country_code": "gb",
            "gamemodes": ["escort", "hybrid"],
            "screenshot": "https://x.com/kings.jpg",
        }
        embed = build_map_embed(m)
        assert "King's Row" in embed.title
        assert embed.image.url == "https://x.com/kings.jpg"

    def test_build_map_list_page(self):
        maps = [
            {"key": "kings-row", "name": "King's Row", "location": "London", "country_code": "gb", "gamemodes": ["escort"]},
            {"key": "dorado", "name": "Dorado", "location": "Mexico", "country_code": "mx", "gamemodes": ["escort"]},
        ]
        embed = build_map_list_page(maps, 1, 1, "escort")
        assert "King's Row" in embed.description
        assert "Escort" in embed.title


class TestPlayerEmbeds:
    def test_build_player_profile_embed(self):
        summary = {
            "username": "TestPlayer",
            "avatar": "https://x.com/avatar.png",
            "namecard": "https://x.com/namecard.png",
            "title": "Champion",
            "endorsement": {"level": 3, "frame": "https://x.com/frame.svg"},
            "competitive": {
                "pc": {
                    "season": 15,
                    "tank": {"division": "diamond", "tier": 2, "role_icon": "", "rank_icon": "", "tier_icon": ""},
                    "damage": None,
                    "support": {"division": "master", "tier": 4, "role_icon": "", "rank_icon": "", "tier_icon": ""},
                    "open": None,
                },
                "console": None,
            },
            "last_updated_at": None,
        }
        embed = build_player_profile_embed(summary)
        assert "TestPlayer" in embed.title
        assert embed.thumbnail.url == "https://x.com/avatar.png"

    def test_build_player_stats_embed(self):
        stats = {
            "general": {
                "games_played": 100,
                "games_won": 55,
                "games_lost": 45,
                "time_played": 36000,
                "winrate": 55.0,
                "kda": 3.2,
                "total": {},
                "average": {},
            },
            "roles": {
                "support": {"games_played": 60, "winrate": 58.0, "kda": 4.0, "time_played": 20000},
                "tank": {"games_played": 40, "winrate": 50.0, "kda": 2.5, "time_played": 16000},
            },
            "heroes": {
                "ana": {"time_played": 15000, "winrate": 60.0},
                "reinhardt": {"time_played": 12000, "winrate": 50.0},
            },
        }
        embed = build_player_stats_embed("TestPlayer", stats, "competitive")
        assert "TestPlayer" in embed.title
        field_names = [f.name for f in embed.fields]
        assert "Overall" in field_names

    def test_private_profile(self):
        embed = build_player_stats_embed("PrivatePlayer", {"general": None, "roles": None, "heroes": None})
        assert "private" in embed.description.lower()


# ---------------------------------------------------------------------------
# Phase 4: Player hero career & top heroes
# ---------------------------------------------------------------------------

class TestPlayerHeroCareer:
    def test_build_player_hero_career_embed(self):
        career = {
            "ana": {
                "combat": {"eliminations": 500, "deaths": 200, "damage_done": 100000, "healing_done": 500000},
                "best": {"eliminations_most_in_game": 25, "kill_streak_best": 15},
                "average": {"eliminations_avg_per_10_min": 8.5, "deaths_avg_per_10_min": 3.2},
                "game": {"games_played": 50, "games_won": 30, "games_lost": 20, "time_played": 36000},
                "hero_specific": {"nano_boost_assists": 150, "enemies_slept": 300},
            }
        }
        embed = build_player_hero_career_embed("TestPlayer", "ana", career)
        assert "Ana" in embed.title
        assert "TestPlayer" in embed.title
        field_names = [f.name for f in embed.fields]
        assert "Combat" in field_names
        assert "Games" in field_names

    def test_missing_hero_data(self):
        embed = build_player_hero_career_embed("TestPlayer", "genji", {})
        assert "No" in embed.description

    def test_build_player_top_heroes_page(self):
        heroes = [
            ("ana", {"time_played": 15000, "winrate": 60.0, "games_played": 50, "kda": 4.5}),
            ("genji", {"time_played": 12000, "winrate": 50.0, "games_played": 40, "kda": 3.2}),
        ]
        embed = build_player_top_heroes_page("TestPlayer", heroes, 1, 1)
        assert "TestPlayer" in embed.title
        assert "Ana" in embed.description


# ---------------------------------------------------------------------------
# Phase 5: Counter-picks
# ---------------------------------------------------------------------------

MOCK_COUNTER_DATA = {
    "role": "support",
    "countered_by": {
        "hard": [
            {"hero": "genji", "reason": "Deflect blocks Sleep Dart and Nade"},
            {"hero": "sombra", "reason": "Hack disables all abilities"},
        ],
        "soft": [
            {"hero": "tracer", "reason": "Hard to hit"},
        ]
    },
    "counters": {
        "hard": [
            {"hero": "roadhog", "reason": "Anti-nade shuts down healing"},
        ],
        "soft": [
            {"hero": "reinhardt", "reason": "Sleep interrupts charge"},
        ]
    },
    "synergies": [
        {"hero": "reinhardt", "reason": "Nano Rein is devastating"},
        {"hero": "genji", "reason": "Nano Blade combo"},
    ]
}


class TestCounterEmbeds:
    def test_build_counter_embed(self):
        embed = build_counter_embed("ana", MOCK_COUNTER_DATA, MOCK_STATS_ENTRY)
        assert "Ana" in embed.title
        assert "Counter" in embed.title
        field_names = [f.name for f in embed.fields]
        assert "Countered By" in field_names
        assert "Strong Against" in field_names
        assert "Synergies" in field_names

    def test_build_counter_embed_no_stats(self):
        embed = build_counter_embed("ana", MOCK_COUNTER_DATA, None)
        assert "Ana" in embed.title

    def test_build_swap_embed(self):
        embed = build_swap_embed("ana", MOCK_COUNTER_DATA, MOCK_STATS_LIST)
        assert "ana" in embed.title.lower() or "Ana" in embed.title
        assert "Genji" in embed.description

    def test_build_swap_embed_no_counters(self):
        empty_data = {"countered_by": {"hard": [], "soft": []}}
        embed = build_swap_embed("ana", empty_data, None)
        assert "No counter data" in embed.description


# ---------------------------------------------------------------------------
# Phase 6: Fun / social
# ---------------------------------------------------------------------------

class TestFunEmbeds:
    def test_build_random_hero_embed(self):
        embed = build_random_hero_embed(MOCK_HERO, MOCK_STATS_ENTRY)
        assert "Ana" in embed.title
        assert "Mission" in embed.title
        field_names = [f.name for f in embed.fields]
        assert "Current Meta" in field_names

    def test_build_random_hero_embed_no_stats(self):
        embed = build_random_hero_embed(MOCK_HERO, None)
        assert "Ana" in embed.title
        assert len(embed.fields) == 0  # No meta field

    def test_build_rotation_embed(self):
        tank = [
            {"hero": "reinhardt", "pickrate": 12.0, "winrate": 53.0},
            {"hero": "winston", "pickrate": 8.0, "winrate": 50.0},
            {"hero": "zarya", "pickrate": 5.0, "winrate": 55.0},
            {"hero": "dva", "pickrate": 10.0, "winrate": 51.0},
            {"hero": "orisa", "pickrate": 3.0, "winrate": 52.0},
        ]
        damage = [
            {"hero": "genji", "pickrate": 10.0, "winrate": 49.0},
            {"hero": "tracer", "pickrate": 8.0, "winrate": 51.0},
            {"hero": "cassidy", "pickrate": 3.0, "winrate": 54.0},
            {"hero": "widowmaker", "pickrate": 6.0, "winrate": 48.0},
            {"hero": "pharah", "pickrate": 4.0, "winrate": 52.0},
        ]
        support = [
            {"hero": "ana", "pickrate": 12.0, "winrate": 52.0},
            {"hero": "mercy", "pickrate": 10.0, "winrate": 51.0},
            {"hero": "kiriko", "pickrate": 9.0, "winrate": 53.0},
            {"hero": "lucio", "pickrate": 7.0, "winrate": 50.0},
        ]
        embed = build_rotation_embed(tank, damage, support)
        assert "Digest" in embed.title
        assert len(embed.fields) == 3  # One per role

    def test_build_rotation_embed_partial_data(self):
        embed = build_rotation_embed([], [], [{"hero": "ana", "pickrate": 10.0, "winrate": 52.0}])
        # Should only have support field
        assert len(embed.fields) >= 1


# ---------------------------------------------------------------------------
# Counter data loading (integration test)
# ---------------------------------------------------------------------------

class TestCounterDataLoading:
    def test_emoji_template_valid_json(self):
        """Ensure the emoji template is valid JSON with expected structure."""
        import json
        import os
        template = os.path.join("data", "templates", "ow_emojis_template.json")
        if not os.path.exists(template):
            pytest.skip("Emoji template not found")
        with open(template, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert "roles" in data
        assert "divisions" in data
        assert "tank" in data["roles"]
        assert "bronze" in data["divisions"]
        assert "grandmaster" in data["divisions"]

    def test_load_custom_emojis_no_file(self):
        """_load_custom_emojis returns fallbacks when config file missing."""
        from utils.overwatch_constants import _load_custom_emojis, _ROLE_EMOJI_FALLBACK
        roles, divs = _load_custom_emojis()
        # Should have all keys from fallback
        assert set(roles.keys()) == set(_ROLE_EMOJI_FALLBACK.keys())
        for k, v in _ROLE_EMOJI_FALLBACK.items():
            assert roles[k] == v  # Should be fallback values

    def test_counter_template_valid_json(self):
        """Ensure the counter template is valid JSON with expected structure."""
        import json
        import os
        template = os.path.join("data", "templates", "ow_counters_template.json")
        if not os.path.exists(template):
            pytest.skip("Counter template not found")
        with open(template, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert "_meta" in data
        assert "ana" in data
        # Check structure
        ana = data["ana"]
        assert "role" in ana
        assert "countered_by" in ana
        assert "counters" in ana
        assert "synergies" in ana
        assert "hard" in ana["countered_by"]
        assert "soft" in ana["countered_by"]
