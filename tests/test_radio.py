"""Tests for the Radio cog's pure logic: station matching, offsets, store, seeds,
plus the headless surface the Discord Activity drives it through."""

import os
import random
import types

import pytest

import cogs.music as music_mod
import cogs.radio as radio_mod
from cogs.radio import (
    MIN_MIX_DURATION,
    OFFSET_TAIL_GUARD,
    Radio,
    RadioSession,
    RadioStore,
    chapters_from_description,
    find_chapter_pair,
    match_station,
    normalize_station_query,
    pick_next_index,
    pick_tune_in_offset,
    slugify_station_name,
)
from utils.radio_stations import SEED_STATIONS

SEED_GAMES = {"GTA V", "GTA IV", "Saints Row 2", "Saints Row: The Third"}


# ── seed data integrity ───────────────────────────────────────────────

def test_seed_stations_have_required_fields():
    for key, st in SEED_STATIONS.items():
        assert key == key.lower().strip()
        for field in ("name", "game", "genre", "aliases", "query"):
            assert field in st, f"{key} missing {field}"
        assert st["game"] in SEED_GAMES
        assert st["query"].strip()


def test_seed_station_names_and_aliases_resolve_uniquely():
    for key, st in SEED_STATIONS.items():
        matched, _ = match_station(st["name"], SEED_STATIONS)
        assert matched == key, f"name {st['name']!r} resolved to {matched!r}"
        for alias in st["aliases"]:
            matched, candidates = match_station(alias, SEED_STATIONS)
            assert matched == key, (
                f"alias {alias!r} of {key} resolved to {matched!r} (candidates: {candidates})"
            )


def test_seed_covers_every_game():
    games = {st["game"] for st in SEED_STATIONS.values()}
    assert games == SEED_GAMES


def test_seed_games_are_grouped_by_the_cog():
    # Every seed game needs a slot in the station-list embed and a colour,
    # or its stations silently vanish from `!radio list`.
    for game in SEED_GAMES:
        assert game in radio_mod.GAME_ORDER
        assert game in radio_mod.GAME_COLOURS


# ── matching ──────────────────────────────────────────────────────────

def test_normalize_strips_punctuation_and_case():
    assert normalize_station_query("Non-Stop-Pop FM!") == "non stop pop fm"
    assert normalize_station_query("  K109:   The Studio ") == "k109 the studio"


def test_match_exact_key_and_compact_form():
    key, _ = match_station("vladivostok", SEED_STATIONS)
    assert key == "vladivostok"
    # Compact form of a spaced name should still match exactly.
    key, _ = match_station("nonstoppop", SEED_STATIONS)
    assert key == "nonstoppop"


def test_match_prefix_and_substring():
    key, _ = match_station("vlad", SEED_STATIONS)
    assert key == "vladivostok"
    key, _ = match_station("mirror", SEED_STATIONS)
    assert key == "mirrorpark"


def test_match_ambiguous_returns_candidates():
    stations = {
        "rocka": {"name": "Rock A", "aliases": []},
        "rockb": {"name": "Rock B", "aliases": []},
    }
    key, candidates = match_station("rock", stations)
    assert key is None
    assert set(candidates) == {"rocka", "rockb"}


@pytest.mark.parametrize("bare,expected", [
    ("genx", {"sr2genx", "sr3genx"}),
    ("krhyme", {"sr2krhyme", "sr3krhyme"}),
    ("k12", {"sr2k12", "sr3k12"}),
    ("klassic", {"sr2klassic", "sr3klassic"}),
    ("the mix", {"sr2mix", "sr3mix"}),
])
def test_shared_saints_row_names_prompt_instead_of_guessing(bare, expected):
    # Five stations appear in both SR2 and SR3 with different tracklists —
    # the bare name must never silently resolve to one of them.
    key, candidates = match_station(bare, SEED_STATIONS)
    assert key is None
    assert set(candidates) == expected


@pytest.mark.parametrize("query,expected", [
    ("sr2 genx", "sr2genx"),
    ("sr3 genx", "sr3genx"),
    ("generation x", "sr2genx"),
    ("the krunch", "krunch"),
    ("420", "fourtwenty"),
    ("adult swim", "adultswim"),
    ("the blood", "theblood"),
    ("kabron", "kabron"),
])
def test_saints_row_stations_resolve(query, expected):
    key, candidates = match_station(query, SEED_STATIONS)
    assert key == expected, f"{query!r} -> {key!r} (candidates: {candidates})"


def test_match_nothing():
    key, candidates = match_station("zzzz not real", SEED_STATIONS)
    assert key is None
    assert candidates == []


def test_match_empty_query():
    assert match_station("", SEED_STATIONS) == (None, [])
    assert match_station("   !!!", SEED_STATIONS) == (None, [])


# ── offsets / track picking ───────────────────────────────────────────

def test_tune_in_offset_within_bounds():
    rng = random.Random(42)
    duration = 4 * 3600
    for _ in range(50):
        offset = pick_tune_in_offset(duration, rng)
        assert 0 <= offset <= duration - OFFSET_TAIL_GUARD


def test_tune_in_offset_short_or_unknown_duration():
    rng = random.Random(1)
    assert pick_tune_in_offset(None, rng) == 0
    assert pick_tune_in_offset(0, rng) == 0
    assert pick_tune_in_offset(OFFSET_TAIL_GUARD - 1, rng) == 0


def test_min_mix_duration_is_sane():
    # The tail guard must leave something to play in a minimum-length mix.
    assert MIN_MIX_DURATION > OFFSET_TAIL_GUARD


def test_pick_next_index_avoids_repeat():
    rng = random.Random(7)
    for _ in range(50):
        assert pick_next_index(10, 3, rng) != 3
    assert pick_next_index(1, 0, rng) == 0
    assert pick_next_index(0, None, rng) == 0


# ── chapter (song) tracking ───────────────────────────────────────────

CHAPTERS = [
    {"start_time": 0, "end_time": 180, "title": "Song A"},
    {"start_time": 180, "end_time": 400, "title": "Song B"},
    {"start_time": 400, "end_time": 600, "title": "Song C"},
]


def test_find_chapter_pair_basic():
    current, upcoming = find_chapter_pair(CHAPTERS, 200)
    assert current["title"] == "Song B"
    assert upcoming["title"] == "Song C"


def test_find_chapter_pair_boundaries():
    current, _ = find_chapter_pair(CHAPTERS, 0)
    assert current["title"] == "Song A"
    # start_time is inclusive, end_time exclusive
    current, _ = find_chapter_pair(CHAPTERS, 180)
    assert current["title"] == "Song B"
    current, upcoming = find_chapter_pair(CHAPTERS, 599)
    assert current["title"] == "Song C"
    assert upcoming is None


def test_find_chapter_pair_outside_and_empty():
    assert find_chapter_pair(CHAPTERS, 600) == (None, None)
    assert find_chapter_pair([], 100) == (None, None)
    assert find_chapter_pair(None, 100) == (None, None)


def test_find_chapter_pair_skips_malformed_and_sorts():
    chapters = [
        {"start_time": 100, "end_time": 200, "title": "Late"},
        {"title": "No times"},
        {"start_time": "x", "end_time": 50, "title": "Bad types"},
        {"start_time": 0, "end_time": 100, "title": "Early"},
    ]
    current, upcoming = find_chapter_pair(chapters, 50)
    assert current["title"] == "Early"
    assert upcoming["title"] == "Late"


def test_chapters_from_description_basic():
    desc = (
        "Full radio station rip!\n"
        "Tracklist:\n"
        "0:00 Intro\n"
        "2:30 Rihanna - Only Girl (In the World)\n"
        "6:10 Lady Gaga - Applause\n"
        "1:02:45 Britney Spears - Gimme More\n"
    )
    chapters = chapters_from_description(desc, duration=4000)
    assert [c["title"] for c in chapters] == [
        "Intro",
        "Rihanna - Only Girl (In the World)",
        "Lady Gaga - Applause",
        "Britney Spears - Gimme More",
    ]
    assert chapters[0]["start_time"] == 0
    assert chapters[0]["end_time"] == 150
    assert chapters[3]["start_time"] == 3765
    assert chapters[3]["end_time"] == 4000  # last chapter closed by duration


def test_chapters_from_description_dash_and_numbered_formats():
    desc = (
        "1) 0:00 - Song One\n"
        "2) 3:45 - Song Two\n"
        "3) 7:00 - Song Three\n"
    )
    chapters = chapters_from_description(desc, duration=600)
    assert [c["title"] for c in chapters] == ["Song One", "Song Two", "Song Three"]


def test_chapters_from_description_rejects_noise():
    # Fewer than MIN_TRACKLIST_ENTRIES timestamped lines → not a tracklist.
    assert chapters_from_description("0:00 hello\nsome text\n", duration=100) == []
    assert chapters_from_description("", duration=100) == []
    assert chapters_from_description(None) == []


def test_chapters_from_description_feeds_find_chapter_pair():
    desc = "0:00 A\n1:00 B\n2:00 C\n"
    chapters = chapters_from_description(desc, duration=180)
    current, upcoming = find_chapter_pair(chapters, 90)
    assert current["title"] == "B"
    assert upcoming["title"] == "C"


# ── store persistence ─────────────────────────────────────────────────

async def test_store_roundtrip(tmp_path):
    path = str(tmp_path / "radio_stations.json")
    store = RadioStore(path)
    store.data["cache"]["nonstoppop"] = {
        "webpage_url": "https://www.youtube.com/watch?v=abc",
        "title": "mix",
        "duration": 9000,
        "cached_at": 123.0,
    }
    store.data["custom"]["mystation"] = {
        "name": "My Station",
        "game": "Custom",
        "type": "playlist",
        "tracks": [{"url": "https://youtu.be/x", "title": "t", "duration": 60}],
    }
    await store.save()

    reloaded = RadioStore(path)
    assert reloaded.data["cache"]["nonstoppop"]["webpage_url"].endswith("abc")
    assert reloaded.data["custom"]["mystation"]["tracks"][0]["title"] == "t"


def test_store_tolerates_missing_and_corrupt_files(tmp_path):
    missing = RadioStore(str(tmp_path / "nope.json"))
    assert missing.data == {"cache": {}, "custom": {}}

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    corrupt = RadioStore(str(bad))
    assert corrupt.data == {"cache": {}, "custom": {}}


# ── custom station naming ─────────────────────────────────────────────

def test_slugify_station_name():
    assert slugify_station_name("Late Night Bangers!") == "latenightbangers"
    assert slugify_station_name("   ") == ""


def test_custom_station_merges_and_matches():
    stations = dict(SEED_STATIONS)
    stations["latenightbangers"] = {"name": "Late Night Bangers", "aliases": ["bangers"]}
    key, _ = match_station("bangers", stations)
    assert key == "latenightbangers"


# ── presence sounds ───────────────────────────────────────────────────

def test_radio_presence_sounds_are_distinct_and_present():
    # The radio deliberately does NOT reuse the music jingles: bot_leave.mp3
    # is ~2.5 minutes, which is not a radio sign-off.
    assert music_mod.RADIO_TUNE_SOUND_PATH != music_mod.JOIN_SOUND_PATH
    assert music_mod.RADIO_OFF_SOUND_PATH != music_mod.LEAVE_SOUND_PATH
    for path in (music_mod.RADIO_TUNE_SOUND_PATH, music_mod.RADIO_OFF_SOUND_PATH):
        assert os.path.isfile(path), f"missing presence sound {path}"


def test_external_playback_ctx_carries_a_prefix():
    # `_fail_out` interpolates it into the off-air embed; without it the
    # Activity-driven path would raise instead of posting the notice.
    ctx = music_mod._ExternalPlaybackCtx(object(), object())
    assert ctx.clean_prefix
    assert music_mod._ExternalPlaybackCtx(object(), object(), "!!").clean_prefix == "!!"


# ── headless surface (the Discord Activity) ───────────────────────────

class _FakeBot:
    command_prefix = "!"

    def get_cog(self, name):
        return None


def _make_cog(tmp_path, custom=None):
    """A Radio cog with an isolated store (never the live data/ file)."""
    cog = Radio(_FakeBot())
    cog.store = RadioStore(str(tmp_path / "radio_stations.json"))
    cog.store.data["custom"] = dict(custom or {})
    return cog


def test_stations_payload_covers_seeds_and_orders_by_game(tmp_path):
    cog = _make_cog(tmp_path, custom={
        "latenightbangers": {
            "name": "Late Night Bangers", "game": "Custom", "genre": "Playlist • 2 tracks",
            "aliases": [], "type": "playlist", "url": "u",
            "tracks": [{"url": "a"}, {"url": "b"}],
        },
    })
    rows = cog.stations_payload()
    assert len(rows) == len(SEED_STATIONS) + 1

    games = [r["game"] for r in rows]
    order = {g: i for i, g in enumerate(radio_mod.GAME_ORDER)}
    assert games == sorted(games, key=lambda g: order[g]), "games must follow GAME_ORDER"
    # Within a game, alphabetical — the picker renders them in payload order.
    gta5 = [r["name"] for r in rows if r["game"] == "GTA V"]
    assert gta5 == sorted(gta5, key=str.lower)

    custom = next(r for r in rows if r["key"] == "latenightbangers")
    assert custom["custom"] is True
    assert custom["track_count"] == 2
    assert all(r["custom"] is False for r in rows if r["key"] in SEED_STATIONS)
    # Mix stations have no track list, so the client shows no count.
    assert next(r for r in rows if r["key"] in SEED_STATIONS)["track_count"] is None


def test_state_for_reports_off_air_without_a_session(tmp_path):
    cog = _make_cog(tmp_path)
    guild = types.SimpleNamespace(id=1, voice_client=None)
    assert cog.state_for(guild) == {"on_air": False}
    assert cog.state_for(None) == {"on_air": False}


def test_state_for_reports_the_on_air_song(tmp_path):
    cog = _make_cog(tmp_path)
    guild = types.SimpleNamespace(id=1, voice_client=None)
    station = {"name": "Non-Stop-Pop FM", "game": "GTA V", "genre": "Pop"}
    session = RadioSession(1, "nonstoppop", station, types.SimpleNamespace(guild=guild), tuned_by="dave")
    session.current_track = {"title": "Full mix", "duration": 3600, "thumbnail_url": "t"}
    session.chapters = [
        {"start_time": 0, "end_time": 100, "title": "Song A"},
        {"start_time": 100, "end_time": 200, "title": "Song B"},
    ]
    session.track_offset = 120  # 2 minutes into the mix, i.e. inside Song B
    cog.sessions[1] = session

    state = cog.state_for(guild)
    assert state["on_air"] is True
    assert state["station"] == "Non-Stop-Pop FM"
    assert state["station_key"] == "nonstoppop"
    assert state["song"] == "Song B"
    assert state["next_song"] is None  # Song B is the last chapter
    assert state["mix_title"] == "Full mix"
    assert state["tuned_by"] == "dave"
    assert state["position"] == pytest.approx(120, abs=2)
    # The client interpolates from this, so it must be a real wall-clock stamp.
    assert state["position_at"] > 0


def test_state_for_ignores_a_dropped_session(tmp_path):
    cog = _make_cog(tmp_path)
    guild = types.SimpleNamespace(id=1, voice_client=None)
    station = {"name": "Radio X", "game": "GTA V", "genre": "Rock"}
    session = RadioSession(1, "radiox", station, types.SimpleNamespace(guild=guild))
    cog.sessions[1] = session
    session.active = False
    assert cog.state_for(guild) == {"on_air": False}


@pytest.mark.parametrize("playing,paused,expected", [
    (True, False, True),
    (False, True, True),
    (False, False, False),  # session exists but the wire is silent
])
def test_already_tuned_needs_audible_playback(tmp_path, playing, paused, expected):
    cog = _make_cog(tmp_path)
    vc = types.SimpleNamespace(
        is_connected=lambda: True,
        is_playing=lambda: playing,
        is_paused=lambda: paused,
    )
    guild = types.SimpleNamespace(id=1, voice_client=vc)
    station = {"name": "Radio X", "game": "GTA V", "genre": "Rock"}
    cog.sessions[1] = RadioSession(1, "radiox", station, types.SimpleNamespace(guild=guild))
    assert cog._already_tuned(guild, "radiox") is expected
    # A different station is never "already tuned", however loud this one is.
    assert cog._already_tuned(guild, "radiomirrorpark") is False


async def test_tune_external_requires_a_voice_channel(tmp_path):
    cog = _make_cog(tmp_path)
    member = types.SimpleNamespace(voice=None, guild=None, display_name="dave")

    class _MusicBot(_FakeBot):
        def get_cog(self, name):
            return object() if name == "Music" else None

    cog.bot = _MusicBot()
    result = await cog.tune_external(member, "non stop pop")
    assert result["success"] is False
    assert "voice channel" in result["reason"]


async def test_tune_external_rejects_unknown_and_ambiguous_stations(tmp_path):
    cog = _make_cog(tmp_path)
    guild = types.SimpleNamespace(id=1, voice_client=None)
    member = types.SimpleNamespace(
        voice=types.SimpleNamespace(channel=object()), guild=guild, display_name="dave",
    )

    class _MusicBot(_FakeBot):
        def get_cog(self, name):
            # Enough of the Music cog for the pre-flight checks.
            if name == "Music":
                return types.SimpleNamespace(_resolve_announce_channel=lambda g: object())
            return None

    cog.bot = _MusicBot()
    missing = await cog.tune_external(member, "definitely not a station")
    assert missing["success"] is False
    assert "No station matching" in missing["reason"]

    # "The Mix" exists in both Saints Row lineups — the caller gets the
    # candidates back to disambiguate, never a silent guess.
    ambiguous = await cog.tune_external(member, "the mix")
    assert ambiguous["success"] is False
    assert ambiguous["reason"].startswith("Did you mean:")


async def test_off_external_without_a_session(tmp_path):
    cog = _make_cog(tmp_path)
    guild = types.SimpleNamespace(id=1, voice_client=None)
    result = await cog.off_external(guild)
    assert result["success"] is False
    assert "isn't on" in result["reason"]
