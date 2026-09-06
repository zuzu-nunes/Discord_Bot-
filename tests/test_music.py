"""
Unit tests for pure logic in cogs/music.py.

Tests cover: _format_duration, _clamp_presence_text, _trim_title,
_parse_play_query, _build_queue_embed (page calculation, song formatting),
QueueControls._clamp_page, and QUEUE_PAGE_SIZE pagination math.

Note: Most music cog methods (play, skip, queue, voice connection) require
a live Discord bot and voice client. Only pure/static helpers are tested here.
"""

import types

import pytest

# Import after conftest stubs treys
from cogs.music import (
    QUEUE_PAGE_SIZE,
    IDLE_DISCONNECT_DELAY,
    SONG_PROGRESS_BAR_LENGTH,
)


def _make_music_cog(**overrides):
    """Create a minimal Music-like namespace for testing pure methods.

    We avoid instantiating the real Music cog since it requires a Discord bot
    and yt-dlp setup. Instead we create a namespace with the attributes that
    the tested methods access.
    """
    from cogs.music import Music

    cog = types.SimpleNamespace(
        queue=overrides.get("queue", []),
        current_song=overrides.get("current_song", None),
        repeat_mode=overrides.get("repeat_mode", False),
    )
    # Bind the methods we want to test
    cog._build_queue_embed = Music._build_queue_embed.__get__(cog, type(cog))
    cog._trim_title = Music._trim_title
    return cog


# ---------------------------------------------------------------------------
# _format_duration (static method)
# ---------------------------------------------------------------------------

class TestFormatDuration:
    @staticmethod
    def _fmt(seconds):
        from cogs.music import Music
        return Music._format_duration(seconds)

    def test_zero(self):
        assert self._fmt(0) == "0:00"

    def test_seconds_only(self):
        assert self._fmt(45) == "0:45"

    def test_minutes_and_seconds(self):
        assert self._fmt(125) == "2:05"

    def test_one_hour(self):
        assert self._fmt(3600) == "1:00:00"

    def test_hours_minutes_seconds(self):
        assert self._fmt(3661) == "1:01:01"

    def test_large_duration(self):
        assert self._fmt(36000) == "10:00:00"

    def test_none_returns_unknown(self):
        assert self._fmt(None) == "Unknown"

    def test_false_treated_as_zero(self):
        """False is falsy but `not False and False != 0` is False, so it formats as 0."""
        assert self._fmt(False) == "0:00"

    def test_exact_minute(self):
        assert self._fmt(60) == "1:00"

    def test_single_digit_seconds_padded(self):
        assert self._fmt(3) == "0:03"


# ---------------------------------------------------------------------------
# _clamp_presence_text (static method)
# ---------------------------------------------------------------------------

class TestClampPresenceText:
    @staticmethod
    def _clamp(text, **kwargs):
        from cogs.music import Music
        return Music._clamp_presence_text(text, **kwargs)

    def test_short_text_unchanged(self):
        assert self._clamp("Hello") == "Hello"

    def test_none_returns_empty(self):
        assert self._clamp(None) == ""

    def test_long_text_truncated_with_ellipsis(self):
        long_text = "A" * 200
        result = self._clamp(long_text, max_len=128)
        assert len(result) == 128
        assert result.endswith("...")

    def test_exact_length_unchanged(self):
        text = "A" * 128
        assert self._clamp(text, max_len=128) == text

    def test_custom_max_len(self):
        text = "Hello World"
        result = self._clamp(text, max_len=8)
        assert len(result) == 8
        assert result.endswith("...")

    def test_very_small_max_len(self):
        result = self._clamp("Hello", max_len=3)
        assert len(result) == 3


# ---------------------------------------------------------------------------
# _trim_title (static method)
# ---------------------------------------------------------------------------

class TestTrimTitle:
    @staticmethod
    def _trim(text, max_len=90):
        from cogs.music import Music
        return Music._trim_title(text, max_len)

    def test_short_title_unchanged(self):
        assert self._trim("My Song") == "My Song"

    def test_none_returns_unknown(self):
        assert self._trim(None) == "Unknown"

    def test_empty_returns_unknown(self):
        assert self._trim("") == "Unknown"

    def test_long_title_truncated(self):
        long_title = "X" * 100
        result = self._trim(long_title, 90)
        assert len(result) == 90
        assert result.endswith("...")

    def test_exact_length_unchanged(self):
        title = "Y" * 90
        assert self._trim(title, 90) == title


# ---------------------------------------------------------------------------
# _parse_play_query
# ---------------------------------------------------------------------------

class TestParsePlayQuery:
    @staticmethod
    def _parse(query):
        from cogs.music import Music
        # _parse_play_query is an instance method but only uses self for nothing
        cog = types.SimpleNamespace()
        return Music._parse_play_query(cog, query)

    def test_plain_query(self):
        query, shuffle = self._parse("never gonna give you up")
        assert query == "never gonna give you up"
        assert shuffle is False

    def test_shuffle_suffix(self):
        query, shuffle = self._parse("https://youtube.com/playlist?list=ABC -s")
        assert query == "https://youtube.com/playlist?list=ABC"
        assert shuffle is True

    def test_no_shuffle_without_space(self):
        """'-s' must be preceded by a space to be recognized."""
        query, shuffle = self._parse("test-s")
        assert query == "test-s"
        assert shuffle is False

    def test_whitespace_trimmed(self):
        query, shuffle = self._parse("  some song  ")
        assert query == "some song"
        assert shuffle is False

    def test_shuffle_with_extra_whitespace(self):
        query, shuffle = self._parse("  playlist url   -s")
        assert query == "playlist url"
        assert shuffle is True

    def test_just_dash_s(self):
        """When input is just ' -s', after strip it's '-s' which doesn't end with ' -s'."""
        query, shuffle = self._parse(" -s")
        assert query == "-s"
        assert shuffle is False


# ---------------------------------------------------------------------------
# _build_queue_embed (page calculation, song formatting)
# ---------------------------------------------------------------------------

class TestBuildQueueEmbed:
    def test_empty_queue_no_current(self):
        cog = _make_music_cog(queue=[], current_song=None)
        embed = cog._build_queue_embed(1)
        assert embed.title == "Music Queue"
        # "Now Playing" field should show "Nothing"
        now_playing = embed.fields[0]
        assert now_playing.name == "Now Playing"
        assert "Nothing" in now_playing.value
        # "Up Next" should indicate empty
        up_next = embed.fields[1]
        assert "No songs queued" in up_next.value

    def test_current_song_shown(self):
        cog = _make_music_cog(current_song={"title": "Test Song"})
        embed = cog._build_queue_embed(1)
        assert "Test Song" in embed.fields[0].value

    def test_queue_items_numbered(self):
        songs = [{"title": f"Song {i}"} for i in range(3)]
        cog = _make_music_cog(queue=songs)
        embed = cog._build_queue_embed(1)
        up_next = embed.fields[1].value
        assert "1." in up_next
        assert "Song 0" in up_next
        assert "3." in up_next
        assert "Song 2" in up_next

    def test_pagination_page_count(self):
        songs = [{"title": f"Song {i}"} for i in range(25)]
        cog = _make_music_cog(queue=songs)
        embed = cog._build_queue_embed(1)
        # 25 songs / 10 per page = 3 pages
        assert "Page 1/3" in embed.footer.text

    def test_second_page_starts_at_11(self):
        songs = [{"title": f"Song {i}"} for i in range(25)]
        cog = _make_music_cog(queue=songs)
        embed = cog._build_queue_embed(2)
        up_next = embed.fields[1].value
        assert "11." in up_next
        assert "Song 10" in up_next

    def test_page_clamped_to_max(self):
        songs = [{"title": f"Song {i}"} for i in range(5)]
        cog = _make_music_cog(queue=songs)
        # Page 99 should be clamped to page 1 (only 1 page)
        embed = cog._build_queue_embed(99)
        assert "Page 1/1" in embed.footer.text

    def test_page_clamped_to_min(self):
        songs = [{"title": f"Song {i}"} for i in range(5)]
        cog = _make_music_cog(queue=songs)
        embed = cog._build_queue_embed(0)
        assert "Page 1/1" in embed.footer.text

    def test_repeat_mode_shown(self):
        cog = _make_music_cog(repeat_mode=True)
        embed = cog._build_queue_embed(1)
        assert "Repeat On" in embed.footer.text

    def test_repeat_off_shown(self):
        cog = _make_music_cog(repeat_mode=False)
        embed = cog._build_queue_embed(1)
        assert "Repeat Off" in embed.footer.text

    def test_long_title_trimmed(self):
        songs = [{"title": "A" * 200}]
        cog = _make_music_cog(queue=songs)
        embed = cog._build_queue_embed(1)
        up_next = embed.fields[1].value
        # Title should be trimmed, not full 200 chars
        assert "..." in up_next

    def test_queue_count_in_footer(self):
        songs = [{"title": f"Song {i}"} for i in range(7)]
        cog = _make_music_cog(queue=songs)
        embed = cog._build_queue_embed(1)
        assert "7 queued" in embed.footer.text


# ---------------------------------------------------------------------------
# QueueControls._clamp_page
# ---------------------------------------------------------------------------

class TestQueueControlsClampPage:
    """Test page clamping logic by simulating what _clamp_page does."""

    @staticmethod
    def _clamp(page, queue_len):
        """Reproduce _clamp_page logic without instantiating the Discord view."""
        total_pages = max(1, (queue_len + QUEUE_PAGE_SIZE - 1) // QUEUE_PAGE_SIZE)
        if page > total_pages:
            page = total_pages
        if page < 1:
            page = 1
        return page, total_pages

    def test_page_within_range(self):
        page, total = self._clamp(2, 25)
        assert page == 2
        assert total == 3

    def test_page_too_high(self):
        page, total = self._clamp(10, 5)
        assert page == 1  # Only 1 page
        assert total == 1

    def test_page_too_low(self):
        page, total = self._clamp(0, 20)
        assert page == 1

    def test_empty_queue(self):
        page, total = self._clamp(1, 0)
        assert page == 1
        assert total == 1

    def test_exact_page_boundary(self):
        """10 songs = exactly 1 page."""
        page, total = self._clamp(1, QUEUE_PAGE_SIZE)
        assert total == 1

    def test_one_over_boundary(self):
        """11 songs = 2 pages."""
        page, total = self._clamp(1, QUEUE_PAGE_SIZE + 1)
        assert total == 2


# ---------------------------------------------------------------------------
# Playlist URL detection logic
# ---------------------------------------------------------------------------

class TestPlaylistDetection:
    """Test the playlist URL detection patterns used in play/playnext."""

    @staticmethod
    def _is_playlist(query):
        is_youtube = "youtube.com" in query or "youtu.be" in query
        is_playlist_hint = "list=" in query
        return is_youtube and is_playlist_hint

    def test_playlist_url(self):
        assert self._is_playlist("https://www.youtube.com/playlist?list=PLxxxxxxxx")

    def test_video_with_playlist(self):
        assert self._is_playlist("https://www.youtube.com/watch?v=abc&list=PLyyy")

    def test_plain_video(self):
        assert not self._is_playlist("https://www.youtube.com/watch?v=abc")

    def test_youtu_be_short_link(self):
        assert not self._is_playlist("https://youtu.be/abc123")

    def test_non_youtube(self):
        assert not self._is_playlist("https://soundcloud.com/artist/track")

    def test_search_query(self):
        assert not self._is_playlist("never gonna give you up")


# ---------------------------------------------------------------------------
# Constants sanity checks
# ---------------------------------------------------------------------------

class TestMusicConstants:
    def test_queue_page_size_positive(self):
        assert QUEUE_PAGE_SIZE > 0

    def test_idle_disconnect_delay_positive(self):
        assert IDLE_DISCONNECT_DELAY > 0

    def test_progress_bar_length_positive(self):
        assert SONG_PROGRESS_BAR_LENGTH > 0


class TestSendInteractionResponse:
    @pytest.mark.asyncio
    async def test_skips_expired_interaction(self):
        from cogs.music import Music

        class _Response:
            def is_done(self):
                return False

            async def send_message(self, **kwargs):
                raise AssertionError("send_message should not be called for expired interactions")

        interaction = types.SimpleNamespace(
            response=_Response(),
            followup=None,
            is_expired=lambda: True,
        )
        cog = Music(types.SimpleNamespace())
        result = await cog._send_interaction_response(interaction, "hello")
        assert result is None


class TestQueueConfirmViewsInteractionSafety:
    @pytest.mark.asyncio
    async def test_save_queue_interaction_check_handles_expired_interaction(self):
        from cogs.music import _SaveQueueConfirmView

        class _Response:
            def is_done(self):
                return False

            async def send_message(self, **kwargs):
                raise AssertionError("send_message should not be called for expired interaction")

        ctx = types.SimpleNamespace(author=types.SimpleNamespace(id=10))
        view = _SaveQueueConfirmView(ctx, snapshot={"queue": []})
        interaction = types.SimpleNamespace(
            user=types.SimpleNamespace(id=99),
            response=_Response(),
            followup=types.SimpleNamespace(send=lambda **kwargs: None),
            is_expired=lambda: True,
            channel=None,
            guild=None,
            data={},
        )

        allowed = await view.interaction_check(interaction)
        assert allowed is False

    @pytest.mark.asyncio
    async def test_load_queue_finish_handles_expired_interaction(self):
        from cogs.music import _LoadQueueConfirmView

        class _Response:
            def is_done(self):
                return False

            async def edit_message(self, **kwargs):
                raise AssertionError("edit_message should not be called for expired interaction")

        ctx = types.SimpleNamespace(author=types.SimpleNamespace(id=10))
        music_cog = types.SimpleNamespace(_queue_lock=None)
        view = _LoadQueueConfirmView(ctx, music_cog, data={"queue": []})
        interaction = types.SimpleNamespace(
            user=types.SimpleNamespace(id=10),
            response=_Response(),
            edit_original_response=lambda **kwargs: None,
            is_expired=lambda: True,
            channel=None,
            guild=None,
            data={},
        )

        await view._finish(interaction, "Done", "desc", colour=1)
        assert view.is_finished()

    @pytest.mark.asyncio
    async def test_handles_unknown_interaction_without_raising(self, monkeypatch):
        from cogs import music as music_module
        from cogs.music import Music

        class FakeNotFound(Exception):
            pass

        monkeypatch.setattr(music_module.discord, "NotFound", FakeNotFound)

        class _Response:
            def is_done(self):
                return False

            async def send_message(self, **kwargs):
                raise FakeNotFound()

        class _Followup:
            async def send(self, **kwargs):
                return None

        interaction = types.SimpleNamespace(
            response=_Response(),
            followup=_Followup(),
            is_expired=lambda: False,
        )
        cog = Music(types.SimpleNamespace())
        result = await cog._send_interaction_response(interaction, "hello")
        assert result is None



# ---------------------------------------------------------------------------
# DJ console search (yt-dlp ytsearch/scsearch) — formatting + orchestration
# ---------------------------------------------------------------------------

class TestFormatSearchResult:
    def test_youtube_builds_watch_url_and_thumb(self):
        from cogs.music import _format_search_result
        r = _format_search_result({"id": "abc123", "title": "Cool Song", "channel": "Artist", "duration": 215}, "youtube")
        assert r["url"] == "https://www.youtube.com/watch?v=abc123"
        assert r["title"] == "Cool Song"
        assert r["uploader"] == "Artist"
        assert r["duration"] == 215
        assert r["source"] == "youtube"
        assert "abc123" in (r["thumbnail"] or "")

    def test_soundcloud_keeps_permalink(self):
        from cogs.music import _format_search_result
        r = _format_search_result(
            {"id": "1", "title": "SC Track", "url": "https://soundcloud.com/u/track",
             "uploader": "DJ", "thumbnail": "http://t/x.jpg"}, "soundcloud")
        assert r["url"] == "https://soundcloud.com/u/track"
        assert r["uploader"] == "DJ"
        assert r["thumbnail"] == "http://t/x.jpg"

    def test_missing_title_falls_back(self):
        from cogs.music import _format_search_result
        r = _format_search_result({"id": "z", "url": "https://x"}, "soundcloud")
        assert r["title"] == "Unknown title"


def _bind_search(monkeypatch, fake_extract):
    import types as _types
    import cogs.music as music_mod
    from cogs.music import Music
    monkeypatch.setattr(music_mod.ytdl_search, "extract_info", fake_extract)
    cog = _types.SimpleNamespace()
    cog.search_external = Music.search_external.__get__(cog, type(cog))
    return cog


class TestSearchExternal:
    @pytest.mark.asyncio
    async def test_both_sources_normalized(self, monkeypatch):
        def fake(spec, download=False):
            if spec.startswith("ytsearch"):
                return {"entries": [{"id": "yt1", "title": "Y", "channel": "C", "duration": 100}]}
            if spec.startswith("scsearch"):
                return {"entries": [{"id": "sc1", "title": "S", "url": "https://soundcloud.com/a/b", "uploader": "U"}]}
            return {}
        cog = _bind_search(monkeypatch, fake)
        results = await cog.search_external("query", source="both", limit=5)
        assert {r["source"] for r in results} == {"youtube", "soundcloud"}
        assert any(r["url"] == "https://www.youtube.com/watch?v=yt1" for r in results)
        assert any(r["url"] == "https://soundcloud.com/a/b" for r in results)

    @pytest.mark.asyncio
    async def test_single_source_only_queries_that_one(self, monkeypatch):
        seen = []
        def fake(spec, download=False):
            seen.append(spec)
            return {"entries": [{"id": "yt1", "title": "Y"}]}
        cog = _bind_search(monkeypatch, fake)
        await cog.search_external("q", source="youtube", limit=3)
        assert all(s.startswith("ytsearch") for s in seen)  # no scsearch issued

    @pytest.mark.asyncio
    async def test_empty_query_returns_empty(self, monkeypatch):
        cog = _bind_search(monkeypatch, lambda *a, **k: {"entries": []})
        assert await cog.search_external("   ", source="both") == []

    @pytest.mark.asyncio
    async def test_extractor_error_skips_that_source(self, monkeypatch):
        def fake(spec, download=False):
            if spec.startswith("ytsearch"):
                raise RuntimeError("network")
            return {"entries": [{"id": "sc1", "title": "S", "url": "https://soundcloud.com/a/b"}]}
        cog = _bind_search(monkeypatch, fake)
        results = await cog.search_external("q", source="both")
        assert results and all(r["source"] == "soundcloud" for r in results)

    @pytest.mark.asyncio
    async def test_entries_without_url_are_dropped(self, monkeypatch):
        def fake(spec, download=False):
            return {"entries": [None, {"id": "", "title": "no url"}]}
        cog = _bind_search(monkeypatch, fake)
        # soundcloud entry has no id/url → dropped; youtube "" id yields no url → dropped
        results = await cog.search_external("q", source="soundcloud")
        assert results == []


class TestSongFromInfo:
    """Normalization of yt-dlp info dicts, especially webpage_url sanitizing.

    Discord rejects an entire message when an embed's url isn't http(s), and
    search entries can leak the literal "ytsearch:..." query into
    webpage_url/original_url — so only real URLs may survive normalization.
    """

    def _song(self, data, query):
        from cogs.music import Music
        cog = types.SimpleNamespace()
        return Music._song_from_info.__get__(cog, type(cog))(data, query)

    def test_ytsearch_leak_falls_back_to_watch_url(self):
        song = self._song(
            {"id": "abc123", "title": "T", "extractor": "youtube",
             "original_url": "ytsearch:some song name"},
            "some song name",
        )
        assert song["webpage_url"] == "https://www.youtube.com/watch?v=abc123"

    def test_plain_search_query_never_becomes_url(self):
        song = self._song({"id": "x", "title": "T", "extractor": "generic"}, "some song name")
        assert song["webpage_url"] is None

    def test_http_query_is_kept_as_fallback(self):
        song = self._song({"title": "T"}, "https://soundcloud.com/a/b")
        assert song["webpage_url"] == "https://soundcloud.com/a/b"

    def test_real_webpage_url_wins(self):
        song = self._song(
            {"id": "v", "title": "T", "webpage_url": "https://www.youtube.com/watch?v=v"},
            "query",
        )
        assert song["webpage_url"] == "https://www.youtube.com/watch?v=v"


class TestFriendlyExtractError:
    def test_age_restricted_is_one_readable_sentence(self):
        from cogs.music import Music
        msg = Music._friendly_extract_error(
            "ERROR: [youtube] TIW1m3jbEsg: Sign in to confirm your age. This video may be "
            "inappropriate for some users. Use --cookies-from-browser or --cookies for the "
            "authentication. See https://github.com/yt-dlp/yt-dlp/wiki/FAQ"
        )
        assert "age-restricted" in msg
        assert "--cookies" not in msg

    def test_bot_check_maps_to_rate_limit_hint(self):
        from cogs.music import Music
        msg = Music._friendly_extract_error("Sign in to confirm you're not a bot")
        assert "rate limiting" in msg

    def test_generic_error_trimmed_to_first_line(self):
        from cogs.music import Music
        msg = Music._friendly_extract_error("boom line one\nline two\nline three")
        assert msg == "boom line one"


class TestStreamUrlIsFresh:
    @staticmethod
    def _fresh(song, **kw):
        from cogs.music import Music
        return Music._stream_url_is_fresh(song, **kw)

    @staticmethod
    def _cloudfront_policy(epoch: int) -> str:
        """Build a CloudFront-style Policy param (their URL-safe base64)."""
        import base64
        import json
        raw = json.dumps(
            {"Statement": [{"Resource": "https://x", "Condition": {"DateLessThan": {"AWS:EpochTime": epoch}}}]}
        ).encode()
        return base64.b64encode(raw).decode().replace("+", "-").replace("=", "_").replace("/", "~")

    def test_no_song_or_url_is_stale(self):
        assert self._fresh(None) is False
        assert self._fresh({"stream_url": None}) is False

    def test_youtube_expire_param(self):
        import time
        future = f"https://rr1.googlevideo.com/videoplayback?expire={int(time.time()) + 3600}&itag=251"
        past = f"https://rr1.googlevideo.com/videoplayback?expire={int(time.time()) - 10}&itag=251"
        assert self._fresh({"stream_url": future}) is True
        assert self._fresh({"stream_url": past}) is False

    def test_manifest_expire_path_segment(self):
        import time
        url = f"https://manifest.googlevideo.com/api/manifest/hls_playlist/expire/{int(time.time()) - 10}/ei/x"
        assert self._fresh({"stream_url": url}) is False

    def test_soundcloud_policy_epoch_beats_expires_param(self):
        # Real-world failure: the visible expires= outlives the CloudFront
        # Policy by ~2h, and the Policy is what actually gates the request.
        import time
        now = int(time.time())
        url = (
            "https://playback.media-streaming.soundcloud.cloud/x/aac_160k/y/playlist.m3u8"
            f"?expires={now + 7000}&Policy={self._cloudfront_policy(now - 60)}&Signature=s"
        )
        assert self._fresh({"stream_url": url}) is False

    def test_soundcloud_policy_still_valid(self):
        import time
        now = int(time.time())
        url = (
            "https://playback.media-streaming.soundcloud.cloud/x/aac_160k/y/playlist.m3u8"
            f"?expires={now + 7000}&Policy={self._cloudfront_policy(now + 3600)}&Signature=s"
        )
        assert self._fresh({"stream_url": url}) is True

    def test_unknown_source_uses_one_hour_ttl(self):
        import time
        # TTL is 1h minus the 300s safety buffer, so stale starts at 3300s
        song = {"stream_url": "https://cdn.example.com/audio.mp3", "_extracted_at": time.time() - 3400}
        assert self._fresh(song) is False
        song["_extracted_at"] = time.time() - 60
        assert self._fresh(song) is True


class TestIsYoutubeSong:
    @staticmethod
    def _is_yt(song):
        from cogs.music import Music
        return Music._is_youtube_song(song)

    def test_by_extractor(self):
        assert self._is_yt({"extractor": "youtube"}) is True

    def test_by_webpage_url(self):
        assert self._is_yt({"webpage_url": "https://youtu.be/abc123"}) is True

    def test_soundcloud_is_not_youtube(self):
        assert self._is_yt({"extractor": "soundcloud", "webpage_url": "https://soundcloud.com/a/b"}) is False

    def test_non_dict_is_not_youtube(self):
        assert self._is_yt(None) is False


class TestDrmFriendlyError:
    def test_drm_maps_to_readable_sentence(self):
        from cogs.music import Music
        msg = Music._friendly_extract_error("ERROR: [soundcloud] 2356332011: This video is DRM protected")
        assert "DRM-protected" in msg
        assert "ERROR:" not in msg
