"""Tests for the temporary game-voice cog (cogs/game_vc.py)."""

import types

from cogs.game_vc import (
    next_game_vc_name, GameVC, GAME_VC_CATEGORY_ID, GAME_VC_PREFIX,
    BREAKOUT_VC_PREFIX, GAME_VC_KINDS,
)


def test_next_name_starts_at_001():
    assert next_game_vc_name([]) == "game-voice-001"


def test_breakout_prefix_numbered_independently():
    # Breakout channels number from their own prefix, ignoring game-voice ones.
    existing = ["game-voice-001", "game-voice-002", "breakout-voice-001"]
    assert next_game_vc_name(existing, BREAKOUT_VC_PREFIX) == "breakout-voice-002"
    assert next_game_vc_name(existing, GAME_VC_PREFIX) == "game-voice-003"


def test_kind_keywords_map_to_prefixes():
    assert GAME_VC_KINDS["game"] == GAME_VC_PREFIX
    assert GAME_VC_KINDS["g"] == GAME_VC_PREFIX
    assert GAME_VC_KINDS["breakout"] == BREAKOUT_VC_PREFIX
    assert GAME_VC_KINDS["b"] == BREAKOUT_VC_PREFIX


def test_next_name_increments_past_existing():
    assert next_game_vc_name(["game-voice-001", "game-voice-002"]) == "game-voice-003"


def test_next_name_fills_the_lowest_gap():
    # 002 is free → reuse it rather than jumping to 004.
    assert next_game_vc_name(["game-voice-001", "game-voice-003"]) == "game-voice-002"


def test_next_name_ignores_unrelated_channels():
    names = ["general", "game-voice-001", "AFK", "game-voiceXYZ", "game-voice-"]
    assert next_game_vc_name(names) == "game-voice-002"


class _FakeVoiceChannel:
    def __init__(self, name, category_id):
        self.name = name
        self.category_id = category_id


def test_is_game_vc_matches_category_and_prefix():
    cog = object.__new__(GameVC)
    # Real channel type check uses isinstance(discord.VoiceChannel); patch it so
    # the fake passes the structural part of the guard.
    import cogs.game_vc as mod

    class _Patched(_FakeVoiceChannel):
        pass
    orig = mod.discord.VoiceChannel
    mod.discord.VoiceChannel = _FakeVoiceChannel
    try:
        good = _FakeVoiceChannel("game-voice-001", GAME_VC_CATEGORY_ID)
        wrong_cat = _FakeVoiceChannel("game-voice-001", 999)
        wrong_name = _FakeVoiceChannel("hangout", GAME_VC_CATEGORY_ID)
        assert cog._is_game_vc(good) is True
        assert cog._is_game_vc(wrong_cat) is False
        assert cog._is_game_vc(wrong_name) is False
        assert cog._is_game_vc(None) is False
    finally:
        mod.discord.VoiceChannel = orig


def test_prefix_constant():
    assert GAME_VC_PREFIX == "game-voice-"
