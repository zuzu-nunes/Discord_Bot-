"""GTA-style radio stations for voice channels.

Every station is backed by YouTube audio, so no music files need importing:

* Seed stations (the GTA V / GTA IV / Saints Row 2 / Saints Row: The Third
  lineup in ``utils/radio_stations.py``) are full-station mixes found via a
  yt-dlp search on first tune-in and cached in ``data/radio_stations.json``.
* Custom stations are created with ``!radio import <url> <name>`` from a
  YouTube playlist (shuffled endlessly) or a single long video.

Tuning in starts at a random offset — like turning on a car radio — and the
station loops forever until ``!radio off``, a ``!play``/``!stop`` takeover,
or everyone leaving the voice channel.

Voice ownership is shared with the Music cog: tuning in silences the music
queue (via its ``_seeking`` guard so the queue doesn't advance), and the
Music cog calls :meth:`Radio.release_voice_for_music` before starting its
own playback so ``!play`` cleanly switches the radio off.
"""

import asyncio
import json
import logging
import os
import re
import time

import discord
from discord.ext import commands
import yt_dlp

from cogs.music import (
    FFMPEG_OPTIONS,
    RADIO_OFF_SOUND_PATH,
    RADIO_OFF_SOUND_TIMEOUT,
    RADIO_TUNE_SOUND_PATH,
    RADIO_TUNE_SOUND_TIMEOUT,
    YTDL_OPTIONS,
    _ExternalPlaybackCtx,
    ytdl as music_ytdl,
)
from utils.embed_helpers import build_status_embed
from utils.radio_stations import SEED_STATIONS
from utils.rng import create_rng

logger = logging.getLogger(__name__)

RADIO_STATIONS_FILE = "data/radio_stations.json"
# A station mix upload must be at least this long to be trusted as "the" mix
# (filters out single songs / reaction videos in search results).
MIN_MIX_DURATION = 20 * 60
# Re-run the search for a seed station's mix after this long (uploads get
# deleted/blocked over time; a failed extraction also invalidates the cache).
MIX_CACHE_TTL = 30 * 24 * 3600
# Cached uploads WITHOUT a tracklist get a shorter TTL so we periodically
# retry finding one whose songs we can track.
TRACKLISTLESS_CACHE_TTL = 7 * 24 * 3600
# How many flat search results to consider when resolving a station mix.
SEARCH_CANDIDATES = 10
# How many candidates get a full extraction while hunting for one with a
# tracklist (chapters or description timestamps) on first tune-in.
MAX_TRACKLIST_PROBES = 6
# A parsed description tracklist needs at least this many entries to be real.
MIN_TRACKLIST_ENTRIES = 3
SEARCH_TIMEOUT = 60
IMPORT_TIMEOUT = 180
MAX_PLAYLIST_TRACKS = 300
MAX_CUSTOM_STATIONS = 25
# Give up (and turn the radio off) after this many back-to-back failures.
CONSECUTIVE_FAILURE_LIMIT = 3
# Never tune into the final stretch of a mix — leave at least this much left.
OFFSET_TAIL_GUARD = 10 * 60
# How often the chapter watcher checks whether the mix moved to a new song.
CHAPTER_POLL_INTERVAL = 10

GAME_ORDER = ["GTA V", "GTA IV", "Saints Row 2", "Saints Row: The Third", "Custom"]
GAME_COLOURS = {
    "GTA V": discord.Colour.green(),
    "GTA IV": discord.Colour.orange(),
    "Saints Row 2": discord.Colour.purple(),
    "Saints Row: The Third": discord.Colour.dark_purple(),
    "Custom": discord.Colour.blurple(),
}

# Flat extractor: search results / playlist indexes only, no per-video fetches.
_ytdl_flat = yt_dlp.YoutubeDL({  # type: ignore
    **YTDL_OPTIONS,
    'noplaylist': False,
    'extract_flat': True,
    'ignoreerrors': True,
    'socket_timeout': 15,
})


class StationResolveError(Exception):
    """Raised when a station's audio source can't be resolved right now."""


def normalize_station_query(text: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace for station matching."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", (text or "").lower())).strip()


def match_station(query: str, stations: dict) -> tuple[str | None, list[str]]:
    """Find the station key best matching *query*.

    Returns ``(key, [])`` on a confident match, ``(None, candidates)`` when
    ambiguous, and ``(None, [])`` when nothing matches. Matching order:
    exact key/name/alias, then unique prefix, then unique substring.
    """
    q = normalize_station_query(query)
    if not q:
        return None, []
    compact = q.replace(" ", "")

    names = {}
    for key, st in stations.items():
        terms = {key.lower(), normalize_station_query(st.get("name", ""))}
        terms.update(normalize_station_query(a) for a in st.get("aliases", []))
        terms.discard("")
        names[key] = terms

    for key, terms in names.items():
        if q in terms or compact in {t.replace(" ", "") for t in terms}:
            return key, []

    prefix = [k for k, terms in names.items() if any(t.startswith(q) for t in terms)]
    if len(prefix) == 1:
        return prefix[0], []
    if prefix:
        return None, prefix

    sub = [k for k, terms in names.items() if any(q in t for t in terms)]
    if len(sub) == 1:
        return sub[0], []
    return None, sub


def pick_tune_in_offset(duration, rng, *, tail_guard: int = OFFSET_TAIL_GUARD) -> int:
    """Random start position within a track, avoiding the final stretch."""
    if not isinstance(duration, (int, float)) or duration <= 0:
        return 0
    usable = int(duration) - tail_guard
    if usable <= 0:
        return 0
    return rng.randint(0, usable)


def pick_next_index(count: int, last_index, rng) -> int:
    """Random playlist index, avoiding an immediate repeat when possible."""
    if count <= 0:
        return 0
    if count == 1:
        return 0
    idx = rng.randint(0, count - 1)
    while idx == last_index:
        idx = rng.randint(0, count - 1)
    return idx


def slugify_station_name(name: str) -> str:
    return normalize_station_query(name).replace(" ", "")


# Lines like "1:23:45 Artist - Song", "0:00 - Intro", "12) 3:45 Track".
_TRACKLIST_LINE_RE = re.compile(
    r"^\s*(?:[\d+.\)\]]+\s+)?[\-–—•*]?\s*((?:\d{1,2}:)?\d{1,2}:\d{2})\s*[\-–—:|.]?\s*(.+?)\s*$"
)


def _timestamp_to_seconds(ts: str) -> int:
    parts = [int(p) for p in ts.split(":")]
    secs = 0
    for p in parts:
        secs = secs * 60 + p
    return secs


def chapters_from_description(description, duration=None) -> list[dict]:
    """Parse a timestamped tracklist out of a video description.

    Returns chapter dicts shaped like yt-dlp's (``start_time``/``end_time``/
    ``title``) so the rest of the song-tracking code doesn't care where the
    tracklist came from. Empty list if the description has no usable one.
    """
    entries = []
    for line in (description or "").splitlines():
        m = _TRACKLIST_LINE_RE.match(line)
        if not m:
            continue
        ts, title = m.groups()
        title = title.strip()
        if not title:
            continue
        entries.append((_timestamp_to_seconds(ts), title))
    if len(entries) < MIN_TRACKLIST_ENTRIES:
        return []
    entries.sort(key=lambda e: e[0])
    chapters = []
    for i, (start, title) in enumerate(entries):
        if i + 1 < len(entries):
            end = entries[i + 1][0]
        elif isinstance(duration, (int, float)) and duration > start:
            end = duration
        else:
            end = start + 600
        if end > start:
            chapters.append({"start_time": start, "end_time": end, "title": title})
    return chapters


def find_chapter_pair(chapters, position) -> tuple[dict | None, dict | None]:
    """Return ``(current, next)`` chapter dicts for *position* seconds into a video.

    Chapters are yt-dlp's ``{"start_time", "end_time", "title"}`` dicts.
    Malformed entries are skipped; returns ``(None, None)`` when the position
    falls outside every chapter (or there are none).
    """
    valid = [
        ch for ch in (chapters or [])
        if isinstance(ch, dict)
        and isinstance(ch.get("start_time"), (int, float))
        and isinstance(ch.get("end_time"), (int, float))
    ]
    valid.sort(key=lambda ch: ch["start_time"])
    for i, ch in enumerate(valid):
        if ch["start_time"] <= position < ch["end_time"]:
            nxt = valid[i + 1] if i + 1 < len(valid) else None
            return ch, nxt
    return None, None


class RadioStore:
    """JSON persistence for the resolved-mix cache and custom stations."""

    def __init__(self, path: str = RADIO_STATIONS_FILE):
        self.path = path
        self._lock = asyncio.Lock()
        self.data = {"cache": {}, "custom": {}}
        self._load()

    def _load(self):
        try:
            if os.path.isfile(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    self.data["cache"] = dict(loaded.get("cache") or {})
                    self.data["custom"] = dict(loaded.get("custom") or {})
        except Exception:
            logger.warning("Could not load %s — starting fresh", self.path, exc_info=True)

    async def save(self):
        async with self._lock:
            try:
                os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump(self.data, f, indent=2)
            except Exception:
                logger.warning("Could not save %s", self.path, exc_info=True)


class RadioSession:
    """Per-guild state for an active radio broadcast."""

    __slots__ = (
        "guild_id", "station_key", "station", "origin", "active", "play_seq",
        "current_track", "track_offset", "track_started_mono",
        "last_index", "failures", "tuned_by", "tuned_at",
        "chapters", "announce_message", "watcher_task",
    )

    def __init__(self, guild_id: int, station_key: str, station: dict, origin, tuned_by=None):
        self.guild_id = guild_id
        self.station_key = station_key
        self.station = station
        # Where this session lives and talks: a command ``ctx`` when tuned from
        # chat, an ``_ExternalPlaybackCtx`` when tuned from the Activity. Held
        # on the session so the after-callbacks and the chapter watcher (which
        # outlive the invoking command) don't have to thread it through.
        self.origin = origin
        self.active = True
        # Incremented on every intentional vc.play(); the after-callback only
        # advances the station when its captured seq is still current.
        self.play_seq = 0
        self.current_track = None
        self.track_offset = 0
        self.track_started_mono = None
        self.last_index = None
        self.failures = 0
        self.tuned_by = tuned_by
        self.tuned_at = time.time()
        # YouTube chapters of the current video (the mix's tracklist), used to
        # show which actual song is on air.
        self.chapters = []
        # The tune-in embed message; edited when the song (chapter) changes.
        self.announce_message = None
        self.watcher_task = None

    def position(self) -> float:
        """Seconds into the current video (offset + wall time since play)."""
        pos = float(self.track_offset or 0)
        if self.track_started_mono is not None:
            pos += time.monotonic() - self.track_started_mono
        return pos

    def on_air(self) -> tuple[dict | None, dict | None]:
        """Current and next chapter (song) at the live position."""
        return find_chapter_pair(self.chapters, self.position())

    @property
    def guild(self):
        return getattr(self.origin, "guild", None)

    def voice_client(self):
        guild = self.guild
        return guild.voice_client if guild else None


class Radio(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._rng = create_rng()
        self.store = RadioStore()
        self.sessions: dict[int, RadioSession] = {}

    # ── shared plumbing (mirrors the Music cog) ───────────────────────

    def _music_cog(self):
        return self.bot.get_cog("Music")

    def _get_leaderboard_cog(self):
        return self.bot.get_cog("Leaderboard")

    async def _ensure_allowed_channel(self, source) -> bool:
        leaderboard_cog = self._get_leaderboard_cog()
        if leaderboard_cog is None:
            return True
        return await leaderboard_cog._ensure_allowed_channel(source)

    async def cog_check(self, ctx):
        lb = self._get_leaderboard_cog()
        if lb and lb._is_high_roller_channel(ctx.channel):
            await lb._send_response(ctx, "❌ This command is not available in the **High Roller Club**. This channel is for high-stakes gambling only!")
            return False
        return True

    async def _send_response(self, ctx, *args, **kwargs):
        if args and isinstance(args[0], str) and kwargs.get("embed") is None:
            kwargs["embed"] = build_status_embed(args[0])
            args = args[1:]
        return await ctx.reply(*args, **kwargs)

    # ── station registry ──────────────────────────────────────────────

    def all_stations(self) -> dict:
        """Seed stations plus custom imports, keyed by station key."""
        merged = {}
        for key, st in SEED_STATIONS.items():
            merged[key] = {**st, "key": key, "type": "mix", "custom": False}
        for key, st in self.store.data.get("custom", {}).items():
            merged[key] = {**st, "key": key, "custom": True}
        return merged

    # ── takeover coordination with the Music cog ──────────────────────

    async def release_voice_for_music(self, guild) -> bool:
        """Turn the radio off because the Music cog is taking the voice client.

        Called by ``Music._enqueue_single_track`` / ``Music._stop`` /
        the empty-channel disconnect. Returns True if a session was ended.
        """
        session = self.sessions.get(guild.id) if guild else None
        if session is None:
            return False
        self._drop_session(session)
        vc = guild.voice_client
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()
        logger.info("Radio released voice in guild %s (music takeover)", guild.id)
        return True

    def is_broadcasting(self, guild_id: int) -> bool:
        return guild_id in self.sessions

    async def _silence_music(self, guild, music, vc):
        """Stop any music-queue playback without letting its queue advance."""
        if music is not None and vc is not None:
            # Clear a jingle first (a previous sign-off, or the music join
            # sound) so the tune-in sweep isn't rejected by a busy voice client.
            music._stop_presence_sound(vc)
        if music is not None:
            async with music._queue_lock:
                music.queue.clear()
                had_song = music.current_song is not None
                music.current_song = None
            if vc and (vc.is_playing() or vc.is_paused()):
                if had_song:
                    # Same trick as seek: the guard makes Music's after-callback
                    # a no-op so stopping doesn't trigger play_next.
                    music._seeking[guild.id] = True
                vc.stop()
        elif vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()

    # ── source resolution ─────────────────────────────────────────────

    async def _extract_full(self, music, url: str) -> tuple[dict, list]:
        """Full yt-dlp extraction returning the Music-normalized song dict
        plus the video's tracklist as chapters — from real YouTube chapters
        when present, else parsed out of description timestamps."""
        loop = asyncio.get_running_loop()
        data = await loop.run_in_executor(
            None, lambda: music_ytdl.extract_info(url, download=False)
        )
        if isinstance(data, dict) and data.get("entries"):
            data = data["entries"][0]
        song = music._song_from_info(data, url)
        chapters = list((data.get("chapters") if isinstance(data, dict) else None) or [])
        if not chapters and isinstance(data, dict):
            chapters = chapters_from_description(data.get("description"), song.get("duration"))
        return song, chapters

    async def _flat_extract(self, query: str, timeout: float):
        loop = asyncio.get_running_loop()
        return await asyncio.wait_for(
            loop.run_in_executor(None, lambda: _ytdl_flat.extract_info(query, download=False)),
            timeout=timeout,
        )

    @staticmethod
    def _entry_webpage_url(entry: dict) -> str | None:
        url = entry.get("webpage_url") or entry.get("url")
        vid = entry.get("id")
        if (not url or not str(url).startswith("http")) and vid:
            url = f"https://www.youtube.com/watch?v={vid}"
        return url

    async def _mix_candidates(self, station: dict) -> list[str]:
        """Search YouTube for a station's full mix; returns candidate URLs,
        plausible full-station uploads first."""
        try:
            data = await self._flat_extract(
                f"ytsearch{SEARCH_CANDIDATES}:{station['query']}", SEARCH_TIMEOUT
            )
        except Exception as exc:
            raise StationResolveError(f"Search failed: {exc}") from exc

        entries = [
            e for e in (data or {}).get("entries") or []
            if isinstance(e, dict)
            # Live/24-7 streams can't be seeked to a random offset — skip them.
            and not e.get("is_live")
            and e.get("live_status") not in ("is_live", "is_upcoming")
        ]
        if not entries:
            raise StationResolveError("No search results for this station.")

        qualifying = [
            e for e in entries
            if isinstance(e.get("duration"), (int, float)) and e["duration"] >= MIN_MIX_DURATION
        ]
        if not qualifying:
            with_duration = [e for e in entries if isinstance(e.get("duration"), (int, float))]
            with_duration.sort(key=lambda e: e["duration"], reverse=True)
            qualifying = with_duration or entries
        urls = [u for u in (self._entry_webpage_url(e) for e in qualifying) if u]
        if not urls:
            raise StationResolveError("Could not build URLs from the search results.")
        return urls

    async def _resolve_mix_song(self, session: RadioSession, music) -> tuple[dict, list]:
        """Fully resolve a mix-type station: ``(song, chapters)``.

        Prefers an upload whose tracklist we can follow (YouTube chapters or
        description timestamps) so the radio can show the on-air song; falls
        back to the first playable long upload. The winner is cached.
        """
        station = session.station
        if station.get("custom"):
            return await self._extract_full(music, station["url"])

        key = station["key"]
        cached = self.store.data["cache"].get(key)
        cache_ttl = MIX_CACHE_TTL if (cached or {}).get("has_tracklist") else TRACKLISTLESS_CACHE_TTL
        if (isinstance(cached, dict) and cached.get("webpage_url")
                and time.time() - cached.get("cached_at", 0) < cache_ttl):
            try:
                return await self._extract_full(music, cached["webpage_url"])
            except Exception as exc:
                # Cached upload died (deleted/blocked) — fall through to a
                # fresh search.
                logger.warning("Cached mix for %s failed (%s) — re-searching", station["name"], exc)
                self.store.data["cache"].pop(key, None)

        candidates = await self._mix_candidates(station)
        fallback = None  # first playable candidate without a tracklist
        chosen_url = None
        result = None
        for url in candidates[:MAX_TRACKLIST_PROBES]:
            try:
                song, chapters = await self._extract_full(music, url)
            except Exception:
                continue
            if chapters:
                chosen_url, result = url, (song, chapters)
                break
            if fallback is None:
                fallback = (url, (song, []))
        if result is None and fallback is not None:
            chosen_url, result = fallback
        if result is None:
            raise StationResolveError("No playable upload found for this station.")

        song = result[0]
        self.store.data["cache"][key] = {
            "webpage_url": chosen_url,
            "title": song.get("title") or station["name"],
            "duration": song.get("duration"),
            "has_tracklist": bool(result[1]),
            "cached_at": time.time(),
        }
        await self.store.save()
        return result

    async def _resolve_next_track(self, session: RadioSession, *, tune_in: bool) -> tuple[dict, int]:
        """Pick and fully extract the next thing to play for a session.

        Returns ``(song, offset_seconds)`` where ``song`` is the Music cog's
        normalized song dict (fresh ``stream_url`` included).
        """
        music = self._music_cog()
        if music is None:
            raise StationResolveError("Music system unavailable.")
        station = session.station

        if station.get("type") == "playlist":
            tracks = station.get("tracks") or []
            if not tracks:
                raise StationResolveError("This station's playlist is empty.")
            idx = pick_next_index(len(tracks), session.last_index, self._rng)
            session.last_index = idx
            url = tracks[idx].get("url")
            if not url:
                raise StationResolveError("Playlist entry has no URL.")
            song, chapters = await self._extract_full(music, url)
            session.chapters = chapters
            offset = pick_tune_in_offset(song.get("duration"), self._rng, tail_guard=60) if tune_in else 0
            return song, offset

        # Mix-type station: one long video, random offset every (re)start.
        song, chapters = await self._resolve_mix_song(session, music)
        session.chapters = chapters
        return song, pick_tune_in_offset(song.get("duration"), self._rng)

    # ── playback engine ───────────────────────────────────────────────

    def _session_is_current(self, session: RadioSession) -> bool:
        return session.active and self.sessions.get(session.guild_id) is session

    async def _play_station_track(self, session: RadioSession, *, tune_in: bool) -> bool:
        """Resolve and start the next track for *session*. Returns True on success."""
        while self._session_is_current(session):
            music = self._music_cog()
            try:
                song, offset = await self._resolve_next_track(session, tune_in=tune_in)
            except StationResolveError as exc:
                return await self._handle_track_failure(session, str(exc))
            except Exception as exc:
                return await self._handle_track_failure(session, str(exc))

            # Re-check after the slow extraction: session may have been ended
            # or the voice client taken/lost while we were waiting.
            if not self._session_is_current(session):
                return False
            vc = session.voice_client()
            if not vc or not vc.is_connected():
                self._drop_session(session)
                return False
            # A tune-in sweep still playing counts as idle (`_is_idle`); anything
            # else on the wire means something grabbed the voice client (e.g. a
            # `!play` race) and the radio backs off.
            busy = not music._is_idle(vc) if music is not None else (vc.is_playing() or vc.is_paused())
            if busy:
                self._drop_session(session)
                return False

            stream_url = song.get("stream_url")
            if not stream_url:
                return await self._handle_track_failure(session, "No stream URL.")

            opts = dict(FFMPEG_OPTIONS)
            if offset > 0:
                opts["before_options"] = f"-ss {offset} " + opts["before_options"]

            session.play_seq += 1
            seq = session.play_seq
            guild_id = session.guild_id

            def after_playing(error, _seq=seq):
                if error:
                    logger.warning("Radio playback error in guild %s: %s", guild_id, error)
                asyncio.run_coroutine_threadsafe(
                    self._on_track_end(session, _seq, error), self.bot.loop
                )

            try:
                source = discord.FFmpegPCMAudio(stream_url, **opts)  # type: ignore
                # Cut the tune-in sweep short now that the station is ready.
                if music is not None:
                    music._stop_presence_sound(vc)
                vc.play(source, after=after_playing)
            except Exception as exc:
                session.play_seq += 1  # orphan the callback of the failed source
                return await self._handle_track_failure(session, str(exc))

            session.current_track = song
            session.track_offset = offset
            session.track_started_mono = time.monotonic()
            session.failures = 0

            await self._update_presence(session)

            if tune_in:
                try:
                    session.announce_message = await session.origin.reply(
                        embed=self._build_tuned_embed(session)
                    )
                except Exception:
                    logger.warning("Could not send tune-in embed", exc_info=True)
            self._start_chapter_watcher(session, seq)
            return True
        return False

    async def _update_presence(self, session: RadioSession):
        """Presence shows the station, plus the on-air song when known."""
        music = self._music_cog()
        if music is None:
            return
        chapter, _ = session.on_air()
        title = (chapter or {}).get("title")
        if not title and session.station.get("type") == "playlist":
            title = (session.current_track or {}).get("title")
        text = f"📻 {session.station['name']}"
        if title:
            text += f" • {title}"
        try:
            await music._set_playing_presence(text)
        except Exception:
            pass

    def _start_chapter_watcher(self, session: RadioSession, seq: int):
        task = session.watcher_task
        if task and not task.done():
            task.cancel()
        if not session.chapters:
            session.watcher_task = None
            return
        session.watcher_task = self.bot.loop.create_task(
            self._chapter_watcher(session, seq)
        )

    async def _chapter_watcher(self, session: RadioSession, seq: int):
        """Follow the mix's chapters: refresh presence and the tune-in embed
        whenever the station moves on to the next song."""
        last_title = None
        try:
            while self._session_is_current(session) and session.play_seq == seq:
                vc = session.voice_client()
                if not vc or not vc.is_connected():
                    return
                if not vc.is_paused():
                    chapter, _ = session.on_air()
                    title = (chapter or {}).get("title")
                    if title and title != last_title:
                        last_title = title
                        await self._update_presence(session)
                        msg = session.announce_message
                        if msg is not None:
                            try:
                                await msg.edit(embed=self._build_tuned_embed(session))
                            except (discord.NotFound, discord.Forbidden):
                                session.announce_message = None
                            except Exception:
                                pass
                await asyncio.sleep(CHAPTER_POLL_INTERVAL)
        except asyncio.CancelledError:
            pass

    async def _on_track_end(self, session: RadioSession, seq: int, error):
        """After-callback body: loop the station onto its next track."""
        if not self._session_is_current(session) or seq != session.play_seq:
            return
        vc = session.voice_client()
        if not vc or not vc.is_connected():
            self._drop_session(session)
            return
        if error:
            session.failures += 1
            if session.failures >= CONSECUTIVE_FAILURE_LIMIT:
                await self._fail_out(session)
                return
            await asyncio.sleep(1)
        await self._play_station_track(session, tune_in=False)

    async def _handle_track_failure(self, session: RadioSession, reason: str) -> bool:
        logger.warning("Radio track failure on %s: %s", session.station.get("name"), reason)
        session.failures += 1
        if not self._session_is_current(session):
            return False
        if session.failures >= CONSECUTIVE_FAILURE_LIMIT:
            await self._fail_out(session)
            return False
        await asyncio.sleep(1)
        return await self._play_station_track(session, tune_in=False)

    async def _fail_out(self, session: RadioSession):
        """Too many consecutive failures — turn the station off gracefully."""
        self._drop_session(session)
        origin = session.origin
        prefix = getattr(origin, "clean_prefix", "!")
        try:
            await origin.channel.send(embed=build_status_embed(
                f"📻 **{session.station['name']}** went off the air (couldn't load audio "
                f"after {CONSECUTIVE_FAILURE_LIMIT} attempts). Try again later or pick "
                f"another station with `{prefix}radio list`.",
                colour=discord.Colour.red(),
            ))
        except Exception:
            pass
        music = self._music_cog()
        if music is not None:
            try:
                await music._set_default_presence()
                await music._schedule_disconnect(origin)
            except Exception:
                pass

    def _drop_session(self, session: RadioSession):
        session.active = False
        task = session.watcher_task
        if task and not task.done():
            task.cancel()
        session.watcher_task = None
        if self.sessions.get(session.guild_id) is session:
            self.sessions.pop(session.guild_id, None)

    # ── embeds ────────────────────────────────────────────────────────

    def _build_tuned_embed(self, session: RadioSession) -> discord.Embed:
        station = session.station
        song = session.current_track or {}
        colour = GAME_COLOURS.get(station.get("game"), discord.Colour.blurple())
        embed = discord.Embed(
            title=f"📻 Tuned in: {station['name']}",
            description=f"*{station.get('genre', 'Music')}* — {station.get('game', 'Radio')}",
            colour=colour,
        )
        chapter, upcoming = session.on_air()
        if chapter and chapter.get("title"):
            embed.add_field(name="Now playing", value=f"🎵 {chapter['title']}", inline=False)
            if upcoming and upcoming.get("title"):
                embed.add_field(name="Up next", value=upcoming["title"], inline=False)
            embed.add_field(name="Mix", value=song.get("title", "…"), inline=False)
        else:
            embed.add_field(name="Now playing", value=song.get("title", "…"), inline=False)
        if session.track_offset:
            embed.add_field(
                name="Joined at",
                value=self._format_duration(session.track_offset),
                inline=True,
            )
        thumb = song.get("thumbnail_url")
        if thumb:
            embed.set_thumbnail(url=thumb)
        embed.set_footer(text="radio off to stop • radio list for all stations")
        return embed

    @staticmethod
    def _format_duration(seconds) -> str:
        seconds = int(seconds or 0)
        h, rem = divmod(seconds, 3600)
        m, s = divmod(rem, 60)
        return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

    def _build_station_list_embed(self, prefix: str) -> discord.Embed:
        stations = self.all_stations()
        embed = discord.Embed(
            title="📻 Radio Stations",
            description=(
                f"Tune in with `{prefix}radio <station>` — e.g. `{prefix}radio non stop pop`.\n"
                f"`{prefix}radio off` turns it off • `{prefix}radio import <url> <name>` adds "
                f"a station from a YouTube playlist."
            ),
            colour=discord.Colour.blurple(),
        )
        for game in GAME_ORDER:
            group = [st for st in stations.values() if st.get("game", "Custom") == game]
            if not group:
                continue
            group.sort(key=lambda s: s["name"].lower())
            lines = [f"**{st['name']}** — {st.get('genre', '')}" for st in group]
            # Discord caps embed field values at 1024 chars; split into chunks.
            chunk, chunks = [], []
            size = 0
            for line in lines:
                if size + len(line) + 1 > 1000:
                    chunks.append("\n".join(chunk))
                    chunk, size = [], 0
                chunk.append(line)
                size += len(line) + 1
            if chunk:
                chunks.append("\n".join(chunk))
            for i, value in enumerate(chunks):
                embed.add_field(
                    name=game if i == 0 else f"{game} (cont.)",
                    value=value,
                    inline=False,
                )
        return embed

    # ── commands ──────────────────────────────────────────────────────

    @commands.group(name="radio", aliases=["fm"], invoke_without_command=True)
    async def radio(self, ctx, *, station: str | None = None):
        """📻 GTA-style radio. `!radio` lists stations, `!radio <station>` tunes in."""
        if station is None:
            if not await self._ensure_allowed_channel(ctx):
                return
            await ctx.reply(embed=self._build_station_list_embed(ctx.clean_prefix))
            return
        await self._tune(ctx, station)

    @radio.command(name="list", aliases=["stations", "ls"])
    async def radio_list(self, ctx):
        """List all radio stations."""
        if not await self._ensure_allowed_channel(ctx):
            return
        await ctx.reply(embed=self._build_station_list_embed(ctx.clean_prefix))

    async def _tune(self, ctx, query: str):
        if not await self._ensure_allowed_channel(ctx):
            return
        if self._music_cog() is None:
            return await self._send_response(ctx, "❌ The music system isn't loaded, so the radio is unavailable.")
        if not ctx.author.voice:
            return await self._send_response(ctx, "🚫 You need to be in a voice channel to turn on the radio.")

        stations = self.all_stations()
        key, candidates = match_station(query, stations)
        if key is None:
            if candidates:
                names = ", ".join(f"**{stations[k]['name']}**" for k in candidates[:6])
                return await self._send_response(ctx, f"📻 Did you mean: {names}?")
            return await self._send_response(
                ctx, f"📻 No station matching `{query}`. See `{ctx.clean_prefix}radio list`."
            )
        station = stations[key]

        if self._already_tuned(ctx.guild, key):
            return await self._send_response(ctx, f"📻 Already tuned to **{station['name']}**.")

        await self._send_response(ctx, f"📻 Tuning to **{station['name']}**…")
        result = await self.start_station(
            key, station,
            voice_channel=ctx.author.voice.channel,
            origin=ctx,
            tuned_by=getattr(ctx.author, "display_name", None),
        )
        if not result["success"]:
            await self._send_response(ctx, f"❌ {result['reason']}")

    def _already_tuned(self, guild, key: str) -> bool:
        """True when *key* is already on the air and actually making sound."""
        current = self.sessions.get(guild.id) if guild else None
        vc = guild.voice_client if guild else None
        return bool(
            current and current.station_key == key and current.active
            and vc and vc.is_connected() and (vc.is_playing() or vc.is_paused())
        )

    async def start_station(self, key: str, station: dict, *, voice_channel,
                            origin, tuned_by=None) -> dict:
        """Put *station* on the air in ``origin.guild``.

        The shared tune-in path behind both ``!radio <station>`` and the
        Activity's radio panel: joins/moves to *voice_channel*, silences the
        music queue, kicks off the dial-tuning sweep while the mix resolves,
        then starts the broadcast. Returns ``{"success": bool, "reason": str}``.
        """
        music = self._music_cog()
        if music is None:
            return {"success": False, "reason": "The music system isn't loaded, so the radio is unavailable."}
        guild = origin.guild
        if guild is None:
            return {"success": False, "reason": "No guild to broadcast in."}

        # End any previous radio session BEFORE stopping the voice client so
        # its after-callback can't restart the old station.
        old = self.sessions.get(guild.id)
        if old:
            self._drop_session(old)

        await music._cancel_disconnect_with_notice(guild.id)

        vc = guild.voice_client
        try:
            if not vc:
                vc = await voice_channel.connect()
            elif vc.channel != voice_channel:
                await vc.move_to(voice_channel)
        except Exception as exc:
            return {"success": False, "reason": f"Could not join the voice channel: {exc}"}

        await self._silence_music(guild, music, vc)

        # Non-blocking: the dial sweep covers the few seconds yt-dlp needs to
        # resolve the mix, and `_play_station_track` cuts it off when the
        # station is ready.
        await music._play_presence_sound(
            vc, RADIO_TUNE_SOUND_PATH, timeout=RADIO_TUNE_SOUND_TIMEOUT, block=False
        )

        session = RadioSession(guild.id, key, station, origin, tuned_by=tuned_by)
        self.sessions[guild.id] = session
        started = await self._play_station_track(session, tune_in=True)
        if not started:
            return {"success": False, "reason": f"Couldn't get **{station['name']}** on the air."}
        return {"success": True, "reason": "", "station": station}

    async def stop_station(self, guild, *, origin=None) -> dict:
        """Switch the radio off in *guild*, with the vintage sign-off sound.

        Shared by ``!radio off`` and the Activity. Unlike a music ``!stop``
        this doesn't disconnect: the bot idles out through the Music cog's
        normal timer, exactly as it did before.
        """
        session = self.sessions.get(guild.id) if guild else None
        if session is None:
            return {"success": False, "reason": "The radio isn't on."}
        origin = origin or session.origin
        self._drop_session(session)
        vc = guild.voice_client
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()

        music = self._music_cog()
        if music is not None:
            # Blocking: the idle-disconnect timer treats a playing voice client
            # as "still busy", so let the sign-off finish before starting it.
            try:
                await music._play_presence_sound(
                    vc, RADIO_OFF_SOUND_PATH, timeout=RADIO_OFF_SOUND_TIMEOUT
                )
            except Exception:
                logger.warning("Radio sign-off sound failed", exc_info=True)
            # Someone may have tuned a new station while the sign-off played —
            # don't start an idle timer on top of a live broadcast.
            if guild.id not in self.sessions:
                try:
                    await music._set_default_presence()
                    await music._schedule_disconnect(origin)
                except Exception:
                    pass
        return {"success": True, "reason": "", "station": session.station}

    @radio.command(name="off", aliases=["stop"])
    async def radio_off(self, ctx):
        """Turn the radio off (bot idles, then leaves like after music)."""
        if not await self._ensure_allowed_channel(ctx):
            return
        session = self.sessions.get(ctx.guild.id)
        if session is None:
            return await self._send_response(ctx, "📻 The radio isn't on.")
        # Confirm before the sign-off sound so the reply isn't held up by it.
        await self._send_response(ctx, f"📻 **{session.station['name']}** switched off.")
        await self.stop_station(ctx.guild, origin=ctx)

    @radio.command(name="np", aliases=["nowplaying", "now"])
    async def radio_np(self, ctx):
        """Show the station and track currently on air."""
        if not await self._ensure_allowed_channel(ctx):
            return
        session = self.sessions.get(ctx.guild.id)
        if session is None or not session.active:
            return await self._send_response(ctx, f"📻 The radio isn't on. Try `{ctx.clean_prefix}radio list`.")
        song = session.current_track or {}
        elapsed = int(session.position())
        embed = self._build_tuned_embed(session)
        embed.title = f"📻 On air: {session.station['name']}"
        duration = song.get("duration")
        position = self._format_duration(elapsed)
        if isinstance(duration, (int, float)) and duration > 0:
            position += f" / {self._format_duration(duration)}"
        embed.add_field(name="Position", value=position, inline=True)
        await ctx.reply(embed=embed)

    @radio.command(name="import")
    async def radio_import(self, ctx, url: str, *, name: str):
        """Create a custom station from a YouTube playlist (or one long video)."""
        if not await self._ensure_allowed_channel(ctx):
            return
        if not ("youtube.com" in url or "youtu.be" in url):
            return await self._send_response(ctx, "❌ Only YouTube playlist/video URLs are supported for now.")

        key = slugify_station_name(name)
        if not key:
            return await self._send_response(ctx, "❌ Give the station a real name.")
        existing_key, _ = match_station(name, self.all_stations())
        if existing_key is not None or key in self.all_stations():
            return await self._send_response(ctx, f"❌ A station named something like **{name}** already exists.")
        if len(self.store.data["custom"]) >= MAX_CUSTOM_STATIONS:
            return await self._send_response(ctx, f"❌ Custom station limit reached ({MAX_CUSTOM_STATIONS}). Remove one first.")

        await self._send_response(ctx, f"📻 Importing **{name}** from YouTube — this can take a minute…")
        try:
            data = await self._flat_extract(url, IMPORT_TIMEOUT)
        except asyncio.TimeoutError:
            return await self._send_response(ctx, "❌ Import timed out — try a smaller playlist.")
        except Exception as exc:
            return await self._send_response(ctx, f"❌ Couldn't read that URL: {exc}")

        entries = [e for e in (data or {}).get("entries") or [] if isinstance(e, dict)]
        if entries:
            tracks = []
            for e in entries[:MAX_PLAYLIST_TRACKS]:
                track_url = self._entry_webpage_url(e)
                if track_url:
                    tracks.append({
                        "url": track_url,
                        "title": e.get("title") or "Unknown",
                        "duration": e.get("duration"),
                    })
            if not tracks:
                return await self._send_response(ctx, "❌ That playlist has no playable entries.")
            station = {
                "name": name,
                "game": "Custom",
                "genre": f"Playlist • {len(tracks)} tracks",
                "aliases": [],
                "type": "playlist",
                "url": url,
                "tracks": tracks,
                "added_by": ctx.author.id,
                "added_at": time.time(),
            }
            truncated = len(entries) > MAX_PLAYLIST_TRACKS
            summary = f"📻 Station **{name}** created with **{len(tracks)}** tracks."
            if truncated:
                summary += f" (Playlist truncated to the first {MAX_PLAYLIST_TRACKS}.)"
        elif isinstance(data, dict) and (data.get("id") or data.get("webpage_url")):
            station = {
                "name": name,
                "game": "Custom",
                "genre": "Single mix",
                "aliases": [],
                "type": "mix",
                "url": self._entry_webpage_url(data) or url,
                "added_by": ctx.author.id,
                "added_at": time.time(),
            }
            summary = f"📻 Station **{name}** created from that video."
        else:
            return await self._send_response(ctx, "❌ Couldn't find any playable content at that URL.")

        self.store.data["custom"][key] = station
        await self.store.save()
        await self._send_response(ctx, summary + f" Tune in with `{ctx.clean_prefix}radio {name}`.")

    @radio.command(name="remove", aliases=["delete"])
    async def radio_remove(self, ctx, *, name: str):
        """Remove a custom station (seed GTA stations can't be removed)."""
        if not await self._ensure_allowed_channel(ctx):
            return
        customs = {k: {**st, "key": k} for k, st in self.store.data.get("custom", {}).items()}
        key, candidates = match_station(name, customs)
        if key is None:
            if candidates:
                names = ", ".join(f"**{customs[k]['name']}**" for k in candidates[:6])
                return await self._send_response(ctx, f"📻 Did you mean: {names}?")
            return await self._send_response(ctx, f"❌ No custom station matching `{name}`.")
        station = self.store.data["custom"].pop(key)
        await self.store.save()
        # If it's on the air somewhere, switch it off.
        for guild_id, session in list(self.sessions.items()):
            if session.station_key == key:
                self._drop_session(session)
                guild = self.bot.get_guild(guild_id)
                vc = guild.voice_client if guild else None
                if vc and (vc.is_playing() or vc.is_paused()):
                    vc.stop()
        await self._send_response(ctx, f"📻 Removed custom station **{station['name']}**.")

    # ── external surface (the Discord Activity) ───────────────────────
    #
    # The Activity has no command ctx, so these mirror the Music cog's
    # `enqueue_external`: resolve the caller's voice channel, route the
    # broadcast's chat output to the guild's announce channel, and hand back
    # plain dicts for the API layer to serialise.

    def stations_payload(self) -> list[dict]:
        """Every station as flat JSON rows, ordered by game then name."""
        stations = self.all_stations()
        order = {game: i for i, game in enumerate(GAME_ORDER)}
        rows = [
            {
                "key": key,
                "name": st.get("name", key),
                "game": st.get("game", "Custom"),
                "genre": st.get("genre", ""),
                "custom": bool(st.get("custom")),
                "track_count": len(st.get("tracks") or []) or None,
            }
            for key, st in stations.items()
        ]
        rows.sort(key=lambda r: (order.get(r["game"], len(order)), r["name"].lower()))
        return rows

    def state_for(self, guild) -> dict:
        """What's on the air in *guild* — the radio half of the music state."""
        session = self.sessions.get(guild.id) if guild else None
        if session is None or not session.active:
            return {"on_air": False}
        chapter, upcoming = session.on_air()
        track = session.current_track or {}
        position = session.position()
        return {
            "on_air": True,
            "station_key": session.station_key,
            "station": session.station.get("name", session.station_key),
            "game": session.station.get("game", "Custom"),
            "genre": session.station.get("genre", ""),
            "song": (chapter or {}).get("title"),
            "next_song": (upcoming or {}).get("title"),
            "mix_title": track.get("title"),
            "thumbnail": track.get("thumbnail_url"),
            "duration": track.get("duration"),
            "position": position,
            # Wall-clock epoch the current position was measured against, so the
            # client can interpolate between polls (mirrors `play_started_at`).
            "position_at": time.time(),
            "tuned_by": session.tuned_by,
            "tuned_at": session.tuned_at,
        }

    async def tune_external(self, member, query: str) -> dict:
        """Tune a station on behalf of the Activity. Returns a result dict."""
        music = self._music_cog()
        if music is None:
            return {"success": False, "reason": "The music system isn't loaded, so the radio is unavailable."}
        if member is None or member.voice is None or member.voice.channel is None:
            return {"success": False, "reason": "Join a voice channel first so the bot knows where to play."}
        guild = member.guild
        announce = music._resolve_announce_channel(guild)
        if announce is None:
            return {"success": False, "reason": "No text channel available to post the station in."}

        stations = self.all_stations()
        key, candidates = match_station(query, stations)
        if key is None:
            if candidates:
                names = ", ".join(stations[k]["name"] for k in candidates[:6])
                return {"success": False, "reason": f"Did you mean: {names}?"}
            return {"success": False, "reason": f"No station matching “{query}”."}
        station = stations[key]

        if self._already_tuned(guild, key):
            return {"success": True, "station": station["name"], "station_key": key, "already": True}

        result = await self.start_station(
            key, station,
            voice_channel=member.voice.channel,
            origin=_ExternalPlaybackCtx(guild, announce, self._prefix_for(guild)),
            tuned_by=getattr(member, "display_name", None),
        )
        if not result["success"]:
            return {"success": False, "reason": result["reason"]}
        return {"success": True, "station": station["name"], "station_key": key, "already": False}

    async def off_external(self, guild) -> dict:
        result = await self.stop_station(guild)
        if not result["success"]:
            return result
        return {"success": True, "station": result["station"].get("name")}

    def _prefix_for(self, guild) -> str:
        """Best-effort command prefix for embeds posted outside a command."""
        prefix = getattr(self.bot, "command_prefix", "!")
        if callable(prefix):
            return "!"
        if isinstance(prefix, (list, tuple)):
            return prefix[0] if prefix else "!"
        return str(prefix)


async def setup(bot):
    await bot.add_cog(Radio(bot))
