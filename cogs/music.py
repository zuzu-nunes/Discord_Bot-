import discord
from discord import app_commands
from discord.ext import commands
from utils.constants import (
    VIEW_TIMEOUT_LONG,
    DEFAULT_PROGRESS_BAR_LENGTH,
    DEFAULT_ALLOWED_TEXT_CHANNEL_IDS,
)


class _ExternalPlaybackCtx:
    """Minimal ``ctx`` stand-in for playback started outside a text command
    (e.g. the Discord Activity). Routes the bot's player/announcement replies
    to a real text channel so ``_play_next_async`` and friends work unchanged."""

    def __init__(self, guild, channel, clean_prefix="!"):
        self.guild = guild
        self.channel = channel
        # Some callers (the Radio cog's off-air notice) interpolate the command
        # prefix into their embeds; there's no invoking message to read it from.
        self.clean_prefix = clean_prefix

    async def send(self, *args, **kwargs):
        return await self.channel.send(*args, **kwargs)

    async def reply(self, *args, **kwargs):
        return await self.channel.send(*args, **kwargs)
from utils.embed_helpers import _truncate, _FIELD_VALUE_MAX, build_status_embed
from utils.interaction_helpers import (
    safe_defer_interaction,
    safe_edit_interaction_message,
    safe_send_interaction_message,
)
import yt_dlp
import asyncio
import base64
import datetime
import io
import json
import logging
import os
import random
import re
import sys
import tempfile

from utils.rng import create_rng
import time

SAVED_QUEUE_FILE = "data/saved_queue.json"

logger = logging.getLogger(__name__)

# Suppress yt-dlp console noise (Fixed for newer versions)
yt_dlp.utils.bug_reports_message = lambda *args, **kwargs: ''  # type: ignore

# yt-dlp configuration for best audio extraction
YTDL_OPTIONS = {
    'format': 'bestaudio/best',
    'extractaudio': True,
    'audioformat': 'mp3',
    'outtmpl': '%(extractor)s-%(id)s-%(title)s.%(ext)s',
    'restrictfilenames': True,
    'noplaylist': True,
    'nocheckcertificate': True,
    'ignoreerrors': False,
    'logtostderr': False,
    'quiet': True,
    'no_warnings': True,
    'default_search': 'auto',
    'source_address': '0.0.0.0', # Bind to IPv4 to prevent conflicts
    'sleep_interval_requests': 1,   # 1s between requests — prevents YouTube rate limiting
    'sleep_interval': 0,
    'max_sleep_interval': 2,
}

# FFmpeg configuration optimized for streaming over Discord
# Added 'loudnorm' filter to normalize average loudness across all songs
# I=-14: Target integrated loudness (-14 LUFS is YouTube standard)
# TP=-1.5: Target peak level (prevents clipping, but allows natural peaks)
# LRA=11: Loudness range (allows dynamic range for natural sound)
# -nostats/-hide_banner keep the captured stderr log small so the tail we read
# on a playback error is actual error output, not progress spam.
FFMPEG_OPTIONS = {
    'before_options': '-nostats -hide_banner -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5',
    'options': '-vn -af loudnorm=I=-14:TP=-1.5:LRA=11'
}
# How many consecutive 403 errors before alerting the channel
YT_403_NOTIFY_THRESHOLD = 2
# Minimum seconds between 403 alert messages (10 min)
YT_403_NOTIFY_COOLDOWN = 600

# Time (in seconds) to stay connected after the queue finishes
IDLE_DISCONNECT_DELAY = 5 * 60
# How often to update the "Now Playing" progress bar (Discord edit rate limit friendly)
SONG_PROGRESS_UPDATE_INTERVAL = 3
# Size of the ASCII progress bar shown in embeds
SONG_PROGRESS_BAR_LENGTH = DEFAULT_PROGRESS_BAR_LENGTH
# Songs shown per queue page
QUEUE_PAGE_SIZE = 10
# Timeout for playlist extraction (avoids hanging if yt-dlp gets stuck or rate-limited)
PLAYLIST_EXTRACT_TIMEOUT = 180
# Timeout for single-track extraction — a hung yt-dlp call otherwise blocks !play forever
EXTRACT_TIMEOUT = 60
# Maximum number of tracks to import from a playlist (truncates the rest)
PLAYLIST_MAX_TRACKS = 75

# Default bot presence shown when idle (prefix depends on debug/prod mode).
# Use `{prefix}` placeholder; resolved in `_set_default_presence`.
DEFAULT_PRESENCE_TEMPLATE = "{prefix}play"
PRESENCE_PLAYING_TEMPLATE = "Playing {title}"
PRESENCE_PAUSED_TEMPLATE = "Paused {title}"

# Optional presence sounds (local files) played when the bot joins/leaves voice.
ENABLE_PRESENCE_SOUNDS = True
JOIN_SOUND_PATH = "assets/sounds/bot_join.mp3"
LEAVE_SOUND_PATH = "assets/sounds/bot_leave.mp3"
# Timeouts for join/leave sounds — should exceed the actual file durations.
# bot_join.mp3 ≈ 15.4s, bot_leave.mp3 ≈ 148.8s
JOIN_SOUND_TIMEOUT = 20
LEAVE_SOUND_TIMEOUT = 155

# The radio gets its own pair: a dial-tuning sweep instead of the music jingle
# (played while the station's mix is still being resolved) and a short vintage
# switch-off instead of the 2½-minute music send-off.  Both go through
# `_play_presence_sound`, so a missing file is silently skipped.
# radio_tune_in.mp3 ≈ 7.5s, radio_off.mp3 ≈ 5.3s
RADIO_TUNE_SOUND_PATH = "assets/sounds/radio_tune_in.mp3"
RADIO_OFF_SOUND_PATH = "assets/sounds/radio_off.mp3"
RADIO_TUNE_SOUND_TIMEOUT = 12
RADIO_OFF_SOUND_TIMEOUT = 10

# Optional YouTube login cookies (Netscape cookies.txt format) — lets yt-dlp
# play age-restricted videos. Drop the exported file at data/youtube_cookies.txt
# (data/ is a live container mount and gitignored) and restart the bot service.
# Use a throwaway Google account: YouTube can flag accounts used for automation,
# and the cookies expire and need re-exporting now and then.
YT_COOKIES_FILE = "data/youtube_cookies.txt"
if os.path.isfile(YT_COOKIES_FILE):
    YTDL_OPTIONS['cookiefile'] = YT_COOKIES_FILE
    logger.info("YouTube login cookies loaded from %s", YT_COOKIES_FILE)

ytdl = yt_dlp.YoutubeDL(YTDL_OPTIONS)  # type: ignore
# Fallback extractor for retrying YouTube 403s: when YouTube starts rejecting
# the default clients' stream URLs, a plain re-extraction gets another URL from
# the same client that usually 403s again seconds later. These clients only
# offer a combined 360p mp4 (video is discarded by FFmpeg's -vn), but their
# URLs come from a different pipeline that keeps working during those bursts.
# Only used on the one-shot retry after a 403, never for first plays.
# (History: yt-dlp 2026.7.4's default ANDROID_VR client eventually 403'd on
# EVERY track — fixed by 2026.8.19, which dropped android_vr from the defaults.)
ytdl_fallback = yt_dlp.YoutubeDL({  # type: ignore
    **YTDL_OPTIONS,
    'extractor_args': {'youtube': {'player_client': ['android', 'tv_simply']}},
})
# Playlists: ignore failed entries (private, deleted, etc.) and skip stderr noise
ytdl_playlists = yt_dlp.YoutubeDL({  # type: ignore
    **YTDL_OPTIONS,
    'noplaylist': False,
    'ignoreerrors': True,
})
# Flat extraction: just fetch playlist index pages to count entries (no per-video requests)
ytdl_flat = yt_dlp.YoutubeDL({  # type: ignore
    **YTDL_OPTIONS,
    'noplaylist': False,
    'extract_flat': True,
    'ignoreerrors': True,
})
# Metadata-only search for the Activity DJ console — flat results from
# YouTube/SoundCloud with no API key (yt-dlp `ytsearch`/`scsearch`). Queueing a
# chosen result still routes through `extract_info`/`enqueue_external`.
ytdl_search = yt_dlp.YoutubeDL({  # type: ignore
    **YTDL_OPTIONS,
    'extract_flat': True,
    'noplaylist': True,
    'ignoreerrors': True,
    'socket_timeout': 15,
})
# yt-dlp search prefixes per supported source.
SEARCH_SOURCES = {"youtube": "ytsearch", "soundcloud": "scsearch"}
# Cap on results requested per source in one search.
SEARCH_RESULTS_MAX = 15


def _format_search_result(entry: dict, source: str) -> dict:
    """Normalize a flat yt-dlp search entry into the DJ console's result shape."""
    vid = entry.get("id")
    url = entry.get("webpage_url") or entry.get("url") or ""
    if source == "youtube" and not str(url).startswith("http") and vid:
        url = f"https://www.youtube.com/watch?v={vid}"
    thumb = entry.get("thumbnail")
    thumbs = entry.get("thumbnails")
    if not thumb and thumbs:
        thumb = thumbs[-1].get("url")
    if not thumb and source == "youtube" and vid:
        thumb = f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"
    return {
        "title": entry.get("title") or "Unknown title",
        "url": url,
        "uploader": entry.get("uploader") or entry.get("channel") or entry.get("uploader_id") or "",
        "duration": entry.get("duration"),
        "thumbnail": thumb,
        "source": source,
    }


class PlayerControls(discord.ui.View):
    """Interactive controls for the music player (anyone can use)."""

    def __init__(
        self,
        music_cog: "Music",
        guild_id: int | None = None,
        *,
        timeout: float | None = 300,
    ):
        super().__init__(timeout=timeout)
        self.music_cog = music_cog
        self.guild_id = guild_id
        guild = self.music_cog.bot.get_guild(guild_id) if guild_id else None
        self._sync_labels(guild)

    def _resolve_guild(self, interaction: discord.Interaction):
        return interaction.guild or (self.music_cog.bot.get_guild(self.guild_id) if self.guild_id else None)

    def _sync_labels(self, guild: discord.Guild | None):
        vc = guild.voice_client if guild else None
        if vc and isinstance(vc, discord.VoiceClient) and vc.is_paused():
            self.pause_resume.label = "Resume"
        elif vc and isinstance(vc, discord.VoiceClient) and vc.is_playing():
            self.pause_resume.label = "Pause"
        else:
            self.pause_resume.label = "Play/Pause"
        self.repeat_toggle.label = "Repeat: On" if self.music_cog.repeat_mode else "Repeat: Off"

    async def _refresh_view(self, interaction: discord.Interaction, guild: discord.Guild | None):
        self._sync_labels(guild)
        try:
            if interaction.message:
                await interaction.message.edit(view=self)
        except (discord.NotFound, discord.HTTPException, AttributeError):
            pass

    @discord.ui.button(label="Play/Pause", emoji="⏯️", style=discord.ButtonStyle.primary)
    async def pause_resume(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not await self.music_cog._ensure_allowed_channel(interaction):
            return

        guild = self._resolve_guild(interaction)
        if guild is None:
            await self.music_cog._send_interaction_response(interaction, "This control can only be used in a server.")
            return

        vc = guild.voice_client
        if not vc:
            await self.music_cog._send_interaction_response(interaction, "I'm not connected to a voice channel.")
            return

        if vc and isinstance(vc, discord.VoiceClient) and vc.is_playing():
            changed = self.music_cog._pause(guild)
            if changed:
                await self.music_cog._set_paused_presence((self.music_cog.current_song or {}).get("title"))
                await self.music_cog._send_interaction_response(interaction, "Paused.")
                await self._refresh_view(interaction, guild)
            else:
                await self.music_cog._send_interaction_response(interaction, "Nothing is playing right now.")
        elif vc and isinstance(vc, discord.VoiceClient) and vc.is_paused():
            changed = self.music_cog._resume(guild)
            if changed:
                await self.music_cog._set_playing_presence((self.music_cog.current_song or {}).get("title"))
                await self.music_cog._send_interaction_response(interaction, "Resumed.")
                await self._refresh_view(interaction, guild)
            else:
                await self.music_cog._send_interaction_response(interaction, "Nothing is paused right now.")
        else:
            await self.music_cog._send_interaction_response(interaction, "Nothing is playing right now.")

    @discord.ui.button(label="Skip", emoji="⏭️", style=discord.ButtonStyle.success)
    async def skip(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not await self.music_cog._ensure_allowed_channel(interaction):
            return

        guild = self._resolve_guild(interaction)
        if guild is None:
            await self.music_cog._send_interaction_response(interaction, "This control can only be used in a server.")
            return

        changed = self.music_cog._skip(guild)
        if changed:
            await self.music_cog._send_interaction_response(interaction, "Skipped the current track.", ephemeral=False)
        else:
            await self.music_cog._send_interaction_response(interaction, "There is no track to skip.")

    @discord.ui.button(label="Stop", emoji="⏹️", style=discord.ButtonStyle.danger)
    async def stop(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not await self.music_cog._ensure_allowed_channel(interaction):
            return

        guild = self._resolve_guild(interaction)
        if guild is None:
            await self.music_cog._send_interaction_response(interaction, "This control can only be used in a server.")
            return

        stopped = await self.music_cog._stop(guild)
        if stopped:
            await self.music_cog._send_interaction_response(interaction, "Stopped playback and disconnected.", ephemeral=False)
        else:
            await self.music_cog._send_interaction_response(interaction, "I'm not connected to a voice channel.")

    @discord.ui.button(label="Repeat: Off", emoji="🔁", style=discord.ButtonStyle.secondary)
    async def repeat_toggle(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not await self.music_cog._ensure_allowed_channel(interaction):
            return

        self.music_cog.repeat_mode = not self.music_cog.repeat_mode
        await self.music_cog._send_interaction_response(
            interaction,
            f"Repeat mode {'enabled' if self.music_cog.repeat_mode else 'disabled'}.",
        )
        guild = self._resolve_guild(interaction)
        await self._refresh_view(interaction, guild)


class IdleDisconnectControls(discord.ui.View):
    """Controls shown when the bot is idling in a voice channel."""

    def __init__(self, music_cog: "Music", guild_id: int):
        super().__init__(timeout=IDLE_DISCONNECT_DELAY)
        self.music_cog = music_cog
        self.guild_id = guild_id

    @discord.ui.button(label="Leave Now", emoji="🚪", style=discord.ButtonStyle.danger)
    async def leave_now(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not await self.music_cog._ensure_allowed_channel(interaction):
            return

        guild = interaction.guild or self.music_cog.bot.get_guild(self.guild_id)
        if guild is None:
            await self.music_cog._send_interaction_response(interaction, "This control can only be used in a server.")
            return

        # If a leave sound is already playing, cancel it and disconnect now.
        if self.music_cog._presence_sound_playing.get(self.guild_id) is not None:
            await safe_defer_interaction(interaction)
            vc = guild.voice_client
            if vc:
                self.music_cog._stop_presence_sound(vc)
                await vc.disconnect()
                await self.music_cog._set_default_presence()
            leaving_embed = discord.Embed(
                title="👋 Disconnected",
                description="Left the voice channel.",
                colour=discord.Colour.greyple(),
            )
            try:
                await interaction.edit_original_response(embed=leaving_embed, view=None)
            except (discord.NotFound, discord.HTTPException):
                pass
            self.stop()
            return

        # Defer immediately so Discord doesn't time out during the leave sound.
        await safe_defer_interaction(interaction)

        # Update the embed to show we're leaving (with the leave sound playing).
        leaving_embed = discord.Embed(
            title="👋 Leaving...",
            description="Playing leave sound — press **Leave Now** again to skip it.",
            colour=discord.Colour.orange(),
        )
        # Re-enable the button so the user can press it again to skip.
        try:
            await interaction.edit_original_response(embed=leaving_embed, view=self)
        except (discord.NotFound, discord.HTTPException):
            pass

        stopped = await self.music_cog._stop(guild)
        done_embed = discord.Embed(
            title="👋 Disconnected" if stopped else "ℹ️ Not Connected",
            description="Left the voice channel." if stopped else "I'm not connected to a voice channel.",
            colour=discord.Colour.greyple() if stopped else discord.Colour.blurple(),
        )
        try:
            await interaction.edit_original_response(embed=done_embed, view=None)
        except (discord.NotFound, discord.HTTPException):
            pass
        self.stop()


class QueueControls(discord.ui.View):
    """Controls shown under queue embeds."""

    def __init__(self, music_cog: "Music", page: int, total_pages: int):
        super().__init__(timeout=VIEW_TIMEOUT_LONG)
        self.music_cog = music_cog
        self.page = page
        self.total_pages = max(1, total_pages)
        self._update_button_states()

    def _clamp_page(self):
        queue_len = len(self.music_cog.queue)
        self.total_pages = max(1, (queue_len + QUEUE_PAGE_SIZE - 1) // QUEUE_PAGE_SIZE)
        if self.page > self.total_pages:
            self.page = self.total_pages
        if self.page < 1:
            self.page = 1

    def _update_button_states(self):
        """Disable prev/next buttons when at the first/last page."""
        self.prev_page_btn.disabled = self.page <= 1
        self.next_page_btn.disabled = self.page >= self.total_pages

    async def _refresh_message(self, interaction: discord.Interaction):
        async with self.music_cog._queue_lock:
            self._clamp_page()
            embed = self.music_cog._build_queue_embed(self.page)
        view = QueueControls(self.music_cog, self.page, self.total_pages)
        await safe_edit_interaction_message(interaction, embed=embed, view=view)

    @discord.ui.button(label="⬅️ Prev", style=discord.ButtonStyle.secondary)
    async def prev_page_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not await self.music_cog._ensure_allowed_channel(interaction):
            return
        self.page = max(1, self.page - 1)
        await self._refresh_message(interaction)

    @discord.ui.button(label="➡️ Next", style=discord.ButtonStyle.secondary)
    async def next_page_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not await self.music_cog._ensure_allowed_channel(interaction):
            return
        self.page = min(self.total_pages, self.page + 1)
        await self._refresh_message(interaction)

    @discord.ui.button(label="Clear Queue", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def clear_queue(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not await self.music_cog._ensure_allowed_channel(interaction):
            return

        async with self.music_cog._queue_lock:
            self.music_cog.queue.clear()
        await self._refresh_message(interaction)

    @discord.ui.button(label="Shuffle Queue", emoji="🔀", style=discord.ButtonStyle.primary)
    async def shuffle_queue(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not await self.music_cog._ensure_allowed_channel(interaction):
            return

        async with self.music_cog._queue_lock:
            if len(self.music_cog.queue) > 1:
                self.music_cog._rng.shuffle(self.music_cog.queue)
        await self._refresh_message(interaction)


class PlaylistConfirmView(discord.ui.View):
    """Yes/No confirmation shown before starting a playlist import."""

    def __init__(self, *, timeout: float = 30.0):
        super().__init__(timeout=timeout)
        self.confirmed: bool | None = None
        self._event = asyncio.Event()

    async def wait_for_response(self) -> bool | None:
        """Block until a button is pressed or the view times out. Returns True/False/None."""
        await self._event.wait()
        return self.confirmed

    @discord.ui.button(label="Yes, Import Playlist", emoji="✅", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.confirmed = True
        self._event.set()
        self.stop()
        await safe_defer_interaction(interaction)

    @discord.ui.button(label="No, Cancel", emoji="❌", style=discord.ButtonStyle.danger)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.confirmed = False
        self._event.set()
        self.stop()
        await safe_defer_interaction(interaction)

    async def on_timeout(self):
        self._event.set()  # confirmed stays None → treated as cancelled


class PlaylistImportControls(discord.ui.View):
    """Cancel button shown on the 'Importing playlist...' status embed during extraction."""

    def __init__(self, extract_task: asyncio.Task, *, timeout: float | None = None):
        super().__init__(timeout=timeout)
        self.extract_task = extract_task
        self.cancelled = False

    @discord.ui.button(label="Cancel Import", emoji="🚫", style=discord.ButtonStyle.danger)
    async def cancel_import(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.cancelled = True
        if not self.extract_task.done():
            self.extract_task.cancel()
        self.stop()
        await safe_defer_interaction(interaction)


class Music(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._rng = create_rng()
        self.queue = []
        self.current_song = None
        # Lock protecting self.queue and self.current_song from concurrent modification
        self._queue_lock = asyncio.Lock()
        # Track scheduled idle-disconnect tasks per guild
        self.disconnect_tasks = {}
        # Last "now playing" message per guild (so we can remove its buttons when the next song starts)
        self._last_now_playing_message = {}
        # Song metadata paired with the latest now-playing message per guild.
        self._last_now_playing_song = {}
        # Idle timer status message/view per guild (for live cancellation updates)
        self._idle_status_message = {}
        self._idle_status_view = {}
        # Incrementing token per guild to uniquely identify each playback instance.
        # Used so progress updater tasks know when a new track has started.
        self._playback_tokens = {}
        # Monotonic start time for the currently active track progress (per guild).
        self._now_playing_start_monotonic = {}
        # Cache last activity title to avoid excessive presence updates.
        self._last_presence_playing_title: str | None = None
        self._last_presence_paused_title: str | None = None
        self.repeat_mode = False
        self.debug_mode = False  # Will be set by main.py
        # Track the finish-future of a presence sound per guild (None = not playing).
        # Stored so _stop_presence_sound can cancel/stop it immediately.
        self._presence_sound_playing: dict[int, asyncio.Future | None] = {}
        # Pending "empty channel" disconnect tasks per guild — cancelled if someone rejoins within grace period
        self._empty_channel_tasks: dict[int, asyncio.Task] = {}
        # Guard flag per guild: True while a seek is replacing the audio source so the
        # old source's after-callback does NOT advance the queue.
        self._seeking: dict[int, bool] = {}
        # 403 error tracking: consecutive count and last notification timestamp per guild.
        self._yt_403_counts: dict[int, int] = {}
        self._yt_403_last_notified: dict[int, float] = {}
        # Stores the last exception from _re_extract_song so _play_next_async can check it.
        self._last_re_extract_error: Exception | None = None
        # Set by _play_next_async when it interrupts a leave sound so _stop() knows
        # not to disconnect after the sound ends.
        self._stop_cancelled: dict[int, bool] = {}

    EMPTY_CHANNEL_GRACE_SECONDS = 5  # wait before disconnecting when channel empties

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ):
        """Disconnect immediately (skip leave sound) when everyone leaves the voice channel."""
        # Ignore bot's own state changes
        if member.id == self.bot.user.id:
            return

        guild = member.guild
        vc = guild.voice_client
        if not vc or not vc.is_connected():
            return

        bot_channel = vc.channel
        if not bot_channel:
            return

        # Only react when someone leaves the bot's channel
        if before.channel != bot_channel:
            return

        # Count non-bot members remaining in the channel
        human_members = [m for m in bot_channel.members if not m.bot]

        if human_members:
            # Someone is still in the channel — cancel any pending empty-channel disconnect
            task = self._empty_channel_tasks.pop(guild.id, None)
            if task and not task.done():
                task.cancel()
            return

        # Channel is empty — schedule a graceful disconnect after a short delay
        # (covers brief connection blips)
        existing = self._empty_channel_tasks.pop(guild.id, None)
        if existing and not existing.done():
            existing.cancel()

        async def _empty_disconnect():
            try:
                await asyncio.sleep(self.EMPTY_CHANNEL_GRACE_SECONDS)
                # Re-check: maybe someone rejoined during the grace period
                vc_check = guild.voice_client
                if not vc_check or not vc_check.is_connected():
                    return
                ch = vc_check.channel
                if ch and any(not m.bot for m in ch.members):
                    return  # Someone rejoined

                # Stop playback, clear queue, disconnect immediately (no leave sound)
                if vc_check.is_playing() or vc_check.is_paused():
                    vc_check.stop()
                self.queue.clear()
                self.current_song = None
                self._cancel_disconnect_task(guild.id)
                await vc_check.disconnect()
                self._playback_tokens.pop(guild.id, None)
                await self._set_default_presence()
                logger.info("Empty channel auto-disconnect in guild %s", guild.id)
            except asyncio.CancelledError:
                pass
            finally:
                self._empty_channel_tasks.pop(guild.id, None)

        self._empty_channel_tasks[guild.id] = asyncio.create_task(_empty_disconnect())

    def _get_leaderboard_cog(self):
        return self.bot.get_cog("Leaderboard")

    async def _ensure_allowed_channel(self, source) -> bool:
        leaderboard_cog = self._get_leaderboard_cog()
        if leaderboard_cog is None:
            return True
        return await leaderboard_cog._ensure_allowed_channel(source)

    async def cog_check(self, ctx):
        lb = self.bot.get_cog("Leaderboard")
        if lb and lb._is_high_roller_channel(ctx.channel):
            await lb._send_response(ctx, "❌ This command is not available in the **High Roller Club**. This channel is for high-stakes gambling only!")
            return False
        return True

    async def _send_response(self, ctx, *args, **kwargs):
        """Send command responses as embeds, replying inline to the user's message."""
        if args and isinstance(args[0], str) and kwargs.get("embed") is None:
            kwargs["embed"] = build_status_embed(args[0])
            args = args[1:]

        if isinstance(kwargs.get("content"), str) and kwargs.get("embed") is None:
            kwargs["embed"] = build_status_embed(kwargs.pop("content"))

        return await ctx.reply(*args, **kwargs)

    async def _send_interaction_response(self, interaction: discord.Interaction, message: str, *, ephemeral: bool = True):
        """Send interaction responses as status embeds, preserving ephemeral visibility."""
        embed = build_status_embed(message)
        return await safe_send_interaction_message(
            interaction,
            embed=embed,
            ephemeral=ephemeral,
            fallback_notice="Music control failed interaction: please run the command again.",
        )

    @staticmethod
    def _friendly_extract_error(exc) -> str:
        """Turn a yt-dlp extraction error into a short user-facing message.

        yt-dlp errors are multi-line walls of text with CLI flags and wiki
        links that mean nothing in a Discord embed — map the common cases to
        one readable sentence and trim everything else to its first line.
        """
        text = str(exc)
        low = text.lower()
        if "sign in to confirm your age" in low or "age-restricted" in low:
            return (
                "That video is age-restricted on YouTube, which requires login cookies "
                "the bot doesn't have. Try a different upload of the song — lyric videos "
                "and topic-channel uploads usually aren't restricted."
            )
        if "sign in to confirm" in low:
            return "YouTube is asking the bot to verify it isn't a bot (rate limiting). Try again in a few minutes."
        if "drm protected" in low:
            return (
                "That track is DRM-protected (e.g. a SoundCloud Go+/preview-only song) "
                "and can't be streamed. Try another upload of it."
            )
        if "private video" in low:
            return "That video is private."
        if "video unavailable" in low:
            return "That video is unavailable (removed or region-blocked)."
        first = text.splitlines()[0] if text.strip() else "Unknown error"
        if len(first) > 200:
            first = first[:197] + "..."
        return first

    @staticmethod
    def _is_yt_403(error, stderr_text: str = "") -> bool:
        """Detect a YouTube 403 from the exception and/or captured FFmpeg stderr.

        The exception discord.py hands the after-callback for a mid-playback 403
        is just "FFmpeg exited with code 8" — the actual '403 Forbidden' only
        appears in FFmpeg's stderr, so both must be checked.
        """
        text = f"{error} {stderr_text}".lower()
        return "http error 403" in text or "403 forbidden" in text

    @staticmethod
    def _read_stderr_tail(stderr_log, *, max_bytes: int = 2048) -> str:
        """Read the tail of a captured FFmpeg stderr log file, then close it."""
        try:
            size = stderr_log.seek(0, os.SEEK_END)
            stderr_log.seek(max(0, size - max_bytes))
            text = stderr_log.read().decode(errors="ignore")
            return " | ".join(line.strip() for line in text.splitlines() if line.strip())
        except Exception:
            return ""
        finally:
            try:
                stderr_log.close()
            except Exception:
                pass

    async def _maybe_notify_yt_403(self, ctx, guild_id: int) -> None:
        """Increment the 403 counter and alert the channel once the threshold is hit."""
        count = self._yt_403_counts.get(guild_id, 0) + 1
        self._yt_403_counts[guild_id] = count
        now = time.monotonic()
        last = self._yt_403_last_notified.get(guild_id, 0.0)
        if count >= YT_403_NOTIFY_THRESHOLD and (now - last) >= YT_403_NOTIFY_COOLDOWN:
            self._yt_403_last_notified[guild_id] = now
            self._yt_403_counts[guild_id] = 0
            embed = discord.Embed(
                title="⚠️ YouTube is blocking playback",
                description=(
                    "Got **403 Forbidden** errors on multiple YouTube tracks — YouTube is "
                    "rate-limiting or blocking stream requests. These usually come in bursts "
                    "and pass on their own; the bot already retries each track with an "
                    "alternate player client.\n\n"
                    "If it persists for hours, rebuilding to update `yt-dlp` may help:\n"
                    "```\ncd ~/Discord_bot && ./rebuild.sh\n```\n"
                    "Use `!ytversion` to see the current version and recent error count."
                ),
                color=discord.Color.orange(),
            )
            try:
                await ctx.channel.send(embed=embed)
            except Exception:
                pass

    async def cog_load(self):
        # Presence updates are only reliable after the bot is ready/logged-in.
        async def _set_when_ready():
            await self.bot.wait_until_ready()
            await self._set_default_presence()

        self.bot.loop.create_task(_set_when_ready())

    def _cancel_disconnect_task(self, guild_id: int):
        """Cancel any scheduled idle-disconnect task for this guild."""
        task = self.disconnect_tasks.pop(guild_id, None)
        if task and not task.done():
            task.cancel()

    async def _cancel_disconnect_with_notice(self, guild_id: int):
        """Cancel idle timer and mark the timer message as cancelled."""
        message = self._idle_status_message.pop(guild_id, None)
        self._idle_status_view.pop(guild_id, None)
        self._cancel_disconnect_task(guild_id)

        if message:
            try:
                embed = self._build_idle_cancelled_embed()
                await message.edit(embed=embed, view=None)
            except (discord.NotFound, discord.HTTPException):
                pass

    async def _schedule_disconnect(self, ctx):
        """Schedule a disconnect after the idle timeout, unless playback resumes."""
        guild = ctx.guild
        if guild is None:
            return

        # Cancel any existing timer first
        self._cancel_disconnect_task(guild.id)

        async def waiter():
            try:
                remaining = IDLE_DISCONNECT_DELAY
                interval = 10

                # Initial embed + view
                embed = self._build_idle_embed(remaining)
                view = IdleDisconnectControls(self, guild.id)
                message = await ctx.send(embed=embed, view=view)
                self._idle_status_message[guild.id] = message
                self._idle_status_view[guild.id] = view

                while remaining > 0:
                    await asyncio.sleep(interval)
                    remaining -= interval
                    if remaining < 0:
                        remaining = 0

                    vc_inner = guild.voice_client
                    # If playback resumed or queue is no longer empty, stop the timer
                    if (
                        not vc_inner
                        or not vc_inner.is_connected()
                        or vc_inner.is_playing()
                        or vc_inner.is_paused()
                        or self.queue
                        or self.current_song
                    ):
                        return

                    embed = self._build_idle_embed(remaining)
                    await message.edit(embed=embed, view=view)

                # Final check before disconnecting
                vc_final = guild.voice_client
                if (
                    vc_final
                    and vc_final.is_connected()
                    and not vc_final.is_playing()
                    and not vc_final.is_paused()
                    and not self.queue
                    and not self.current_song
                ):
                    # Update the countdown embed to show leave sound status
                    leaving_embed = discord.Embed(
                        title="Idle Disconnect",
                        description="Playing leave sound... will disconnect in a moment.",
                        colour=discord.Colour.dark_grey(),
                    )
                    for child in view.children:
                        child.disabled = False  # Keep Leave Now button active to skip
                    try:
                        await message.edit(embed=leaving_embed, view=view)
                    except (discord.NotFound, discord.HTTPException):
                        pass

                    await self._play_presence_sound(vc_final, LEAVE_SOUND_PATH, timeout=LEAVE_SOUND_TIMEOUT)
                    await vc_final.disconnect()
                    self._playback_tokens.pop(guild.id, None)
                    await self._set_default_presence()

                    # Final goodbye embed
                    goodbye_embed = discord.Embed(
                        title="Disconnected",
                        description="Idle for too long. See you next time!",
                        colour=discord.Colour.dark_grey(),
                    )
                    for child in view.children:
                        child.disabled = True
                    try:
                        await message.edit(embed=goodbye_embed, view=view)
                    except (discord.NotFound, discord.HTTPException):
                        pass
            except asyncio.CancelledError:
                # Timer was reset/cancelled because new music started
                return
            finally:
                self._idle_status_message.pop(guild.id, None)
                self._idle_status_view.pop(guild.id, None)
                if self.disconnect_tasks.get(guild.id) is asyncio.current_task():
                    self.disconnect_tasks.pop(guild.id, None)

        task = asyncio.create_task(waiter())
        self.disconnect_tasks[guild.id] = task

    def _pause(self, guild):
        """Pause playback in a guild, returns True if state changed."""
        vc = guild.voice_client
        if vc and isinstance(vc, discord.VoiceClient) and vc.is_playing():
            vc.pause()
            return True
        return False

    def _resume(self, guild):
        """Resume playback in a guild, returns True if state changed."""
        vc = guild.voice_client
        if vc and isinstance(vc, discord.VoiceClient) and vc.is_paused():
            vc.resume()
            return True
        return False

    def _skip(self, guild):
        """Skip the current track in a guild, returns True if state changed."""
        vc = guild.voice_client
        if vc and isinstance(vc, discord.VoiceClient) and vc.is_playing():
            # Stopping triggers the 'after' callback which calls play_next
            vc.stop()
            return True
        return False

    async def _stop(self, guild):
        """Stop playback, clear queue, and disconnect. Returns True if disconnected."""
        vc = guild.voice_client
        if vc:
            # End any radio broadcast first so its after-callback can't restart.
            radio_cog = self.bot.get_cog("Radio")
            if radio_cog is not None:
                try:
                    await radio_cog.release_voice_for_music(guild)
                except Exception:
                    pass
            # If a leave sound is already playing (user ran !stop twice), skip
            # straight to disconnect instead of trying to play another one.
            guild_id = guild.id
            already_leaving = self._presence_sound_playing.get(guild_id) is not None

            self._cancel_disconnect_task(guild_id)
            async with self._queue_lock:
                self.queue.clear()
                ended_song = self.current_song
                # Clear progress state early so `nowplaying` doesn't use stale timestamps.
                self._now_playing_start_monotonic.pop(guild_id, None)
                self.current_song = None

            # Remove buttons/progress from the latest now-playing message.
            msg = self._last_now_playing_message.pop(guild_id, None)
            self._last_now_playing_song.pop(guild_id, None)
            if msg and ended_song:
                try:
                    embed = self.build_song_embed(self._song_with_embed_context(ended_song), title_prefix="Now Playing")
                    await msg.edit(embed=embed, view=None)
                except (discord.NotFound, discord.HTTPException):
                    pass

            if already_leaving:
                # Cancel the in-progress leave sound and disconnect now.
                self._stop_presence_sound(vc)
            else:
                vc.stop()
                await self._play_presence_sound(vc, LEAVE_SOUND_PATH, timeout=LEAVE_SOUND_TIMEOUT)
                # If _play_next_async cut the leave sound short to start a song, don't disconnect.
                if self._stop_cancelled.pop(guild_id, False):
                    return False
            await vc.disconnect()
            self._playback_tokens.pop(guild_id, None)
            await self._set_default_presence()
            return True
        return False

    async def _play_presence_sound(
        self, vc, sound_path: str, *, timeout: float = 20, block: bool = True
    ):
        """Play a local presence sound on the current voice connection.

        Parameters
        ----------
        vc: The voice client to play on.
        sound_path: Path to the sound file.
        timeout: Maximum seconds to wait for the sound to finish.
        block: If ``True`` (default), await until the sound finishes or times
            out.  If ``False``, start playback and return immediately so the
            caller can continue (e.g. fetching a song) while the join jingle
            plays.  The sound will be stopped automatically when real music
            starts via :meth:`_stop_presence_sound`.
        """
        if not ENABLE_PRESENCE_SOUNDS:
            return False
        if not vc or not vc.is_connected():
            return False
        if not sound_path or not os.path.isfile(sound_path):
            return False
        if vc.is_playing() or vc.is_paused():
            return False

        guild_id = vc.guild.id if vc.guild else None

        loop = asyncio.get_running_loop()
        finished = loop.create_future()

        def _after(_error):
            if guild_id is not None:
                self._presence_sound_playing.pop(guild_id, None)
            if not finished.done():
                loop.call_soon_threadsafe(finished.set_result, True)

        try:
            source = discord.FFmpegPCMAudio(sound_path, options="-vn")
            if guild_id is not None:
                self._presence_sound_playing[guild_id] = finished
            vc.play(source, after=_after)

            if block:
                await asyncio.wait_for(finished, timeout=timeout)
            return True
        except asyncio.TimeoutError:
            # Sound is still playing but we've waited long enough — stop it.
            if vc.is_playing():
                vc.stop()
            return True
        except asyncio.CancelledError:
            # Caller's task was cancelled (e.g. new song queued while leave sound
            # plays).  Clean up so the VC is immediately free for real playback.
            if guild_id is not None:
                self._presence_sound_playing.pop(guild_id, None)
            if vc.is_playing():
                vc.stop()
            raise
        except Exception as exc:
            logger.warning("Presence sound playback failed: %s", exc)
            if guild_id is not None:
                self._presence_sound_playing.pop(guild_id, None)
            return False

    def _stop_presence_sound(self, vc):
        """Stop a currently-playing presence sound so real music can start.

        Also resolves the tracked future so any caller blocking on the sound
        (e.g. the leave-sound path in ``_stop``) is unblocked immediately.
        """
        guild_id = vc.guild.id if vc.guild else None
        future = self._presence_sound_playing.pop(guild_id, None) if guild_id is not None else None
        if future is not None:
            if vc.is_playing():
                vc.stop()
            if not future.done():
                future.set_result(True)

    def _is_idle(self, vc) -> bool:
        """Return True if the voice client is not playing real music.

        A presence sound (join/leave jingle) counts as idle since it will be
        stopped automatically when real playback begins.
        """
        if not vc:
            return True
        guild_id = vc.guild.id if vc.guild else None
        # If only a presence sound is playing, treat as idle.
        if guild_id is not None and self._presence_sound_playing.get(guild_id) is not None:
            return True
        return not vc.is_playing() and not vc.is_paused()

    @staticmethod
    def _format_duration(seconds):
        """Format a duration in seconds as H:MM:SS or M:SS."""
        if not seconds and seconds != 0:
            return "Unknown"

        seconds = int(seconds)
        hours, remainder = divmod(seconds, 3600)
        minutes, secs = divmod(remainder, 60)

        if hours:
            return f"{hours:d}:{minutes:02d}:{secs:02d}"
        return f"{minutes:d}:{secs:02d}"

    @staticmethod
    def _seconds_from_timestamp(text) -> int:
        """Parse a timestamp into seconds.

        Accepts ``mm:ss``, ``h:mm:ss`` or a bare number of seconds. Raises
        ``ValueError`` on malformed input.
        """
        if text is None:
            raise ValueError("No timestamp provided.")
        text = str(text).strip()
        if not text:
            raise ValueError("No timestamp provided.")

        if ":" in text:
            parts = text.split(":")
            if len(parts) not in (2, 3):
                raise ValueError("Use mm:ss or h:mm:ss.")
            try:
                nums = [int(p) for p in parts]
            except ValueError:
                raise ValueError("Timestamp parts must be whole numbers.")
            if any(n < 0 for n in nums):
                raise ValueError("Timestamp cannot be negative.")
            if len(nums) == 2:
                minutes, secs = nums
                total = minutes * 60 + secs
            else:
                hours, minutes, secs = nums
                total = hours * 3600 + minutes * 60 + secs
        else:
            try:
                total = int(float(text))
            except ValueError:
                raise ValueError("Provide a number of seconds or mm:ss.")
            if total < 0:
                raise ValueError("Timestamp cannot be negative.")

        return int(total)

    async def seek_to(self, guild, offset_seconds) -> dict:
        """Seek the currently playing track to ``offset_seconds``.

        Rebuilds the FFmpeg source with an ``-ss`` seek while keeping the existing
        now-playing message, playback token and progress updater running.

        Returns ``{"success": bool, "error": str | None, "position": int}``.
        """
        if guild is None:
            return {"success": False, "error": "No guild context.", "position": 0}

        vc = guild.voice_client
        if not vc or not vc.is_connected() or not (vc.is_playing() or vc.is_paused()):
            return {"success": False, "error": "Nothing is currently playing.", "position": 0}

        song = self.current_song
        if not song:
            return {"success": False, "error": "Nothing is currently playing.", "position": 0}

        duration = song.get("duration")
        if not isinstance(duration, (int, float)) or duration <= 0:
            return {"success": False, "error": "This track has no known duration to seek within.", "position": 0}

        try:
            offset = int(offset_seconds)
        except (TypeError, ValueError):
            return {"success": False, "error": "Invalid seek position.", "position": 0}

        offset = max(0, min(offset, int(duration) - 1))

        # Re-resolve a fresh stream URL to dodge expired-URL 403s.
        fresh = await self._re_extract_song(song)
        if fresh and fresh.get("stream_url"):
            song.update({"stream_url": fresh["stream_url"]})
            if self.current_song is song or self.current_song is None:
                self.current_song = song

        stream_url = song.get("stream_url")
        if not stream_url:
            return {"success": False, "error": "Could not resolve the stream to seek.", "position": 0}

        opts = dict(FFMPEG_OPTIONS)
        opts["before_options"] = f"-ss {offset} " + FFMPEG_OPTIONS["before_options"]

        guild_id = guild.id

        def after_playing(error):
            if guild_id is not None and self._seeking.pop(guild_id, None):
                return
            if error:
                logger.error(
                    "Playback error after seek for '%s': %s",
                    (self.current_song or {}).get('title', 'unknown'),
                    error,
                )
                if self._is_yt_403(error):
                    seek_ctx = self._ctx_for_guild(guild)
                    asyncio.run_coroutine_threadsafe(
                        self._maybe_notify_yt_403(seek_ctx, guild_id),
                        self.bot.loop,
                    )
            else:
                self._yt_403_counts.pop(guild_id, None)
            self.play_next(self._ctx_for_guild(guild))

        try:
            self._seeking[guild_id] = True
            source = discord.FFmpegPCMAudio(stream_url, **opts)  # type: ignore
            # You cannot call play() while audio is active ("Already playing
            # audio"), so stop the current source first. stop() fires the old
            # after-callback, but the _seeking guard makes it a no-op so the queue
            # does not advance; stop() also clears the player (sets is_playing
            # False) so the following play() succeeds.
            vc.stop()
            vc.play(source, after=after_playing)
        except Exception as exc:
            self._seeking.pop(guild_id, None)
            logger.error("Seek failed for '%s': %s", song.get("title", "unknown"), exc)
            return {"success": False, "error": "Failed to seek this track.", "position": 0}

        # Rebase position tracking so the existing progress updater reports the
        # correct post-seek elapsed time.
        self._now_playing_start_monotonic[guild_id] = time.monotonic() - offset

        return {"success": True, "error": None, "position": offset}

    def _ctx_for_guild(self, guild):
        """Build a minimal play-context for a guild (used by seek's after-callback).

        Mirrors the ctx attributes ``play_next``/``_play_next_async`` rely on.
        """
        text_channel = None
        msg = self._last_now_playing_message.get(guild.id) if guild else None
        if msg is not None:
            text_channel = getattr(msg, "channel", None)

        class _SeekCtx:
            pass

        ctx = _SeekCtx()
        ctx.guild = guild
        ctx.channel = text_channel
        sender = text_channel.send if text_channel is not None else None
        ctx.send = sender
        # _send_response uses ctx.reply; route it to send for this synthetic ctx.
        ctx.reply = sender
        return ctx

    @staticmethod
    def _clamp_presence_text(text: str, *, max_len: int = 128) -> str:
        """Clamp presence text to Discord limits."""
        if text is None:
            return ""
        if len(text) <= max_len:
            return text
        if max_len <= 3:
            return text[:max_len]
        return text[: max_len - 3] + "..."

    async def _set_playing_presence(self, song_title: str | None):
        """Update bot presence to 'Playing <song name>'."""
        if song_title is None:
            song_title = "Unknown"
        song_title = self._trim_title(str(song_title), max_len=60)
        activity_name = self._clamp_presence_text(
            PRESENCE_PLAYING_TEMPLATE.format(title=song_title),
            max_len=128,
        )

        if self._last_presence_playing_title == song_title:
            return
        self._last_presence_playing_title = song_title
        self._last_presence_paused_title = None

        try:
            activity = discord.Activity(
                type=discord.ActivityType.playing,
                name=activity_name,
            )
            await self.bot.change_presence(activity=activity)
        except Exception as exc:
            logger.debug("Failed to update presence: %s", exc)

    async def _set_paused_presence(self, song_title: str | None):
        """Update bot presence to 'Paused <song name>'."""
        if song_title is None:
            song_title = "Unknown"
        song_title = self._trim_title(str(song_title), max_len=60)
        activity_name = self._clamp_presence_text(
            PRESENCE_PAUSED_TEMPLATE.format(title=song_title),
            max_len=128,
        )

        if self._last_presence_paused_title == song_title:
            return
        self._last_presence_paused_title = song_title
        self._last_presence_playing_title = None

        try:
            activity = discord.Activity(
                type=discord.ActivityType.playing,
                name=activity_name,
            )
            await self.bot.change_presence(activity=activity)
        except Exception as exc:
            logger.debug("Failed to update presence: %s", exc)

    async def _set_default_presence(self):
        """Reset bot presence when nothing is playing."""
        # Prefix depends on debug/prod mode in main.py.
        prefix = "!!" if self.debug_mode else "!"
        activity_name = DEFAULT_PRESENCE_TEMPLATE.format(prefix=prefix)
        self._last_presence_playing_title = None
        self._last_presence_paused_title = None
        try:
            activity = discord.Activity(
                type=discord.ActivityType.listening,
                name=activity_name,
            )
            await self.bot.change_presence(activity=activity)
        except Exception as exc:
            logger.debug("Failed to reset presence: %s", exc)

    def build_song_embed(self, song, *, title_prefix: str, progress: dict | None = None):
        """Build a rich embed for a song using extracted metadata."""
        title = song.get('title') or 'Unknown title'
        display_title = f"{title_prefix}: {title}" if title_prefix else title

        # Discord rejects the whole message if an embed url isn't http(s).
        url = song.get('webpage_url')
        if not (isinstance(url, str) and url.startswith(('http://', 'https://'))):
            url = None
        embed = discord.Embed(
            title=display_title,
            url=url,
            colour=discord.Colour.blurple(),
        )

        thumbnail_url = song.get('thumbnail_url')
        if thumbnail_url:
            embed.set_thumbnail(url=thumbnail_url)

        uploader = song.get('uploader')
        if uploader:
            embed.add_field(name="Channel", value=uploader, inline=True)

        duration = song.get('duration')
        if duration is not None:
            embed.add_field(
                name="Duration",
                value=self._format_duration(duration),
                inline=True,
            )

        detail_lines = []
        queue_remaining = song.get("queue_remaining")
        if isinstance(queue_remaining, int):
            song_word = "song" if queue_remaining == 1 else "songs"
            detail_lines.append(f"Queue remaining: **{queue_remaining}** {song_word}")

        requested_by = song.get("requested_by")
        if requested_by:
            detail_lines.append(f"Queued by: {requested_by}")

        # If progress info is provided, render a live progress bar in the embed description.
        if progress:
            total_seconds = progress.get("total_seconds")
            elapsed_seconds = progress.get("elapsed_seconds")
            if (
                isinstance(total_seconds, (int, float))
                and total_seconds > 0
                and isinstance(elapsed_seconds, (int, float))
            ):
                elapsed_seconds = max(0.0, min(float(elapsed_seconds), float(total_seconds)))
                remaining_seconds = max(0.0, float(total_seconds) - float(elapsed_seconds))

                elapsed_str = self._format_duration(elapsed_seconds)
                total_str = self._format_duration(total_seconds)
                remaining_str = self._format_duration(remaining_seconds)

                bar = self._build_progress_bar(
                    elapsed_seconds,
                    total_seconds,
                    bar_length=SONG_PROGRESS_BAR_LENGTH,
                )

                embed.description = (
                    f"Time: **{elapsed_str}** / **{total_str}** (Remaining: **{remaining_str}**)\n"
                    f"`{bar}`"
                )

        if detail_lines:
            if embed.description:
                embed.description = f"{embed.description}\n\n" + "\n".join(detail_lines)
            else:
                embed.description = "\n".join(detail_lines)

        return embed

    def _song_from_info(self, data, query: str):
        """Normalize yt-dlp info dict into our internal song structure."""
        # Thumbnail resolution: prefer top-level thumbnail, then first from thumbnails list
        thumbnail_url = None
        if isinstance(data, dict):
            thumbnail_url = data.get('thumbnail')
            if not thumbnail_url:
                thumbnails = data.get('thumbnails') or []
                if thumbnails and isinstance(thumbnails, list):
                    first_thumb = thumbnails[0]
                    if isinstance(first_thumb, dict):
                        thumbnail_url = first_thumb.get('url')

        # Canonical webpage URL (where users can watch the video). Must be
        # http(s) — search entries can leak the literal "ytsearch:..." query
        # into these fields, and Discord rejects embeds with a non-http url.
        webpage_url = None
        if isinstance(data, dict):
            candidate = data.get('webpage_url') or data.get('original_url')
            if isinstance(candidate, str) and candidate.startswith(('http://', 'https://')):
                webpage_url = candidate
            elif data.get('id') and 'youtube' in str(data.get('extractor') or '').lower():
                webpage_url = f"https://www.youtube.com/watch?v={data['id']}"
        if not webpage_url and isinstance(query, str) and query.startswith(('http://', 'https://')):
            webpage_url = query

        return {
            'stream_url': data.get('url'),
            'title': data.get('title') or 'Unknown title',
            'webpage_url': webpage_url,
            'thumbnail_url': thumbnail_url,
            'uploader': data.get('uploader'),
            'duration': data.get('duration'),
            'extractor': data.get('extractor'),
            '_extracted_at': time.time(),
        }

    @staticmethod
    def _is_youtube_song(song) -> bool:
        """True if the song came from YouTube — used to keep the 'YouTube is
        blocking playback' alert (and its 403 counter) from firing on
        SoundCloud/other sources, whose expired URLs also return 403."""
        if not isinstance(song, dict):
            return False
        source = f"{song.get('extractor') or ''} {song.get('webpage_url') or ''}".lower()
        return 'youtube' in source or 'youtu.be' in source

    @staticmethod
    def _set_song_requester(song: dict, member):
        """Attach requester display metadata to a song dict."""
        if not isinstance(song, dict) or member is None:
            return song

        requested_by = (
            getattr(member, "mention", None)
            or getattr(member, "display_name", None)
            or getattr(member, "name", None)
        )
        if requested_by:
            song["requested_by"] = requested_by
        return song

    def _song_with_embed_context(self, song: dict | None):
        """Return a shallow copy of a song with transient embed-only metadata."""
        if not song:
            return song

        song_for_embed = dict(song)
        song_for_embed["queue_remaining"] = len(self.queue)
        return song_for_embed

    def _build_idle_embed(self, remaining_seconds: int):
        """Build an embed showing the idle disconnect countdown and progress bar."""
        total = IDLE_DISCONNECT_DELAY
        remaining = max(0, min(int(remaining_seconds), total))
        elapsed = total - remaining

        bar_length = 20
        filled_length = int(bar_length * elapsed / total) if total > 0 else 0
        bar = "█" * filled_length + "░" * (bar_length - filled_length)

        minutes, secs = divmod(remaining, 60)
        time_str = f"{minutes}m {secs:02d}s"

        embed = discord.Embed(
            title="Idle Disconnect Timer",
            colour=discord.Colour.orange(),
        )
        embed.description = (
            "The music queue has finished. I'll disconnect if no new songs are queued.\n\n"
            f"Time remaining: **{time_str}**\n"
            f"`{bar}`"
        )
        return embed

    def _build_idle_cancelled_embed(self):
        """Build an embed used when the idle disconnect timer is cancelled."""
        return discord.Embed(
            title="Idle Disconnect Cancelled",
            description="A new song was queued. Disconnect cancelled.",
            colour=discord.Colour.green(),
        )

    @staticmethod
    def _build_progress_bar(
        elapsed_seconds: float,
        total_seconds: float,
        *,
        bar_length: int = SONG_PROGRESS_BAR_LENGTH,
    ) -> str:
        """Create a unicode progress bar like the idle disconnect embed."""
        if total_seconds <= 0:
            filled_length = 0
        else:
            progress = max(0.0, min(float(elapsed_seconds) / float(total_seconds), 1.0))
            filled_length = int(bar_length * progress)

        filled_length = max(0, min(filled_length, bar_length))
        return "█" * filled_length + "░" * (bar_length - filled_length)

    @staticmethod
    def _stream_url_is_fresh(song: dict | None, *, buffer_seconds: int = 300) -> bool:
        """Return True if the song's stream URL is still usable for at least buffer_seconds.

        Stream URLs carry their own expiry: YouTube as an ``expire=UNIX_TS``
        query param (or ``/expire/TS/`` path segment on manifest URLs),
        SoundCloud as a CloudFront signed ``Policy`` whose ``AWS:EpochTime``
        is the real gate — the visible ``expires=`` param outlives the policy
        by a couple of hours, so trusting it plays a URL CloudFront already
        rejects. Sources with no parseable expiry fall back to the
        ``_extracted_at`` timestamp with a 1-hour TTL.
        Returns False when there is no stream URL at all, so callers can use
        this as a single guard for both "missing URL" and "stale URL".
        """
        if not song:
            return False
        url = song.get('stream_url')
        if not url:
            return False
        deadline = time.time() + buffer_seconds
        # CloudFront signed URLs (SoundCloud): the Policy's DateLessThan is authoritative
        m = re.search(r'[?&]Policy=([^&]+)', url)
        if m:
            try:
                # CloudFront's URL-safe base64: '-' for '+', '_' for '=', '~' for '/'
                policy = base64.b64decode(
                    m.group(1).replace('-', '+').replace('_', '=').replace('~', '/')
                ).decode(errors='ignore')
                epochs = [int(t) for t in re.findall(r'"AWS:EpochTime"\s*:\s*(\d+)', policy)]
                if epochs:
                    return min(epochs) > deadline
            except Exception:
                pass  # unparseable policy — fall through to the other checks
        # YouTube: expire= in the query, or /expire/TS/ in manifest URL paths
        m = re.search(r'[?&]expires?=(\d+)', url) or re.search(r'/expire/(\d+)/', url)
        if m:
            return int(m.group(1)) > deadline
        # No parseable expiry: use extraction timestamp with a 1-hour TTL
        extracted_at = song.get('_extracted_at')
        if isinstance(extracted_at, (int, float)):
            return time.time() - extracted_at < 3600 - buffer_seconds
        # Unknown age — assume fresh (e.g. manually constructed song dicts)
        return True

    @staticmethod
    def _trim_title(text: str, max_len: int = 90):
        if not text:
            return "Unknown"
        if len(text) <= max_len:
            return text
        return text[: max_len - 3] + "..."

    def _build_queue_embed(self, page: int):
        queue_len = len(self.queue)
        total_pages = max(1, (queue_len + QUEUE_PAGE_SIZE - 1) // QUEUE_PAGE_SIZE)
        page = max(1, min(page, total_pages))

        embed = discord.Embed(
            title="Music Queue",
            colour=discord.Colour.blurple(),
        )

        current_title = self._trim_title((self.current_song or {}).get("title", "Nothing"))
        embed.add_field(name="Now Playing", value=current_title, inline=False)

        if queue_len == 0:
            embed.add_field(name="Up Next", value="No songs queued.", inline=False)
        else:
            start = (page - 1) * QUEUE_PAGE_SIZE
            end = min(start + QUEUE_PAGE_SIZE, queue_len)
            lines = []
            for idx, song in enumerate(self.queue[start:end], start + 1):
                title = self._trim_title(song.get("title") or "Unknown")
                lines.append(f"`{idx:>2}.` {title}")
            embed.add_field(name="Up Next", value=_truncate("\n".join(lines), _FIELD_VALUE_MAX), inline=False)

        embed.set_footer(
            text=(
                f"Page {page}/{total_pages} • "
                f"{queue_len} queued • "
                f"Repeat {'On' if self.repeat_mode else 'Off'}"
            )
        )
        return embed

    async def _re_extract_song(self, saved_song: dict) -> dict | None:
        """Re-fetch a saved song's stream URL via yt-dlp using its webpage_url.

        Returns a fresh song dict ready for playback, or None on failure.
        Preserves the original ``requested_by`` field.
        """
        url = saved_song.get("webpage_url")
        if not url:
            return None
        self._last_re_extract_error = None
        try:
            fresh = await self.extract_info(
                url, use_fallback_client=bool(saved_song.get("_prefer_fallback_client"))
            )
            if saved_song.get("requested_by"):
                fresh["requested_by"] = saved_song["requested_by"]
            return fresh
        except Exception as exc:
            logger.warning("Failed to re-extract '%s': %s", saved_song.get("title", url), exc)
            self._last_re_extract_error = exc
            return None

    async def extract_info(self, query, *, use_fallback_client: bool = False):
        """Extracts rich audio metadata without blocking the event loop.

        ``use_fallback_client`` swaps in the alternate YouTube player clients —
        used when retrying a track whose default-client stream URL got 403'd.
        """
        extractor = ytdl_fallback if use_fallback_client else ytdl
        loop = asyncio.get_running_loop()
        try:
            data = await asyncio.wait_for(
                loop.run_in_executor(
                    None, lambda: extractor.extract_info(query, download=False)
                ),
                timeout=EXTRACT_TIMEOUT,
            )
        except asyncio.TimeoutError:
            logger.warning("yt-dlp extraction timed out after %ss for query: %s", EXTRACT_TIMEOUT, query)
            raise RuntimeError("Track lookup timed out — YouTube may be rate-limiting. Try again.") from None

        # If this is a playlist or search result, grab the first entry
        if isinstance(data, dict) and 'entries' in data and data['entries']:
            data = data['entries'][0]

        return self._song_from_info(data, query)

    async def _enqueue_single_track(self, ctx, song, *, front: bool, requester):
        """Queue one resolved track and start playback if idle.

        Shared by ``!play`` (append), ``!playnext`` (front) and the Activity
        bridge so every surface uses the exact same queue/``play_next`` path.
        Returns ``True`` if playback began immediately.
        """
        # If a radio station is broadcasting, music takes over the voice client.
        radio_cog = self.bot.get_cog("Radio")
        if radio_cog is not None:
            try:
                await radio_cog.release_voice_for_music(ctx.guild)
            except Exception:
                logger.warning("Radio release before music playback failed", exc_info=True)
        song = self._set_song_requester(song, requester)
        vc = ctx.guild.voice_client
        async with self._queue_lock:
            if front:
                self.queue.insert(0, song)
            else:
                self.queue.append(song)
            started_playing = False
            if self._is_idle(vc):
                self.play_next(ctx)
                started_playing = True
        if not started_playing:
            if front:
                embed = self.build_song_embed(song, title_prefix="Play next")
                embed.description = "Added to the front of the queue."
            else:
                embed = self.build_song_embed(song, title_prefix="Queued")
                embed.description = "Song added to the queue."
            await ctx.reply(embed=embed)
        return started_playing

    def _resolve_announce_channel(self, guild):
        """Pick a text channel for activity-triggered player UI: the current
        now-playing channel if usable, else a configured allowed channel, else
        the system channel, else the first channel the bot can post in."""
        me = guild.me
        msg = self._last_now_playing_message.get(guild.id)
        ch = getattr(msg, "channel", None)
        if ch is not None and ch.permissions_for(me).send_messages:
            return ch
        for cid in DEFAULT_ALLOWED_TEXT_CHANNEL_IDS:
            c = guild.get_channel(cid)
            if isinstance(c, discord.TextChannel) and c.permissions_for(me).send_messages:
                return c
        if guild.system_channel and guild.system_channel.permissions_for(me).send_messages:
            return guild.system_channel
        for c in guild.text_channels:
            if c.permissions_for(me).send_messages:
                return c
        return None

    async def enqueue_external(self, member, query, *, front: bool = False):
        """Queue *query* on behalf of an external surface (the Discord Activity).

        Mirrors ``!play`` / ``!playnext``: joins the member's current voice
        channel if the bot isn't connected, resolves the track, then routes
        through the shared :meth:`_enqueue_single_track` path so playback and
        the now-playing UI behave identically to the text commands. The player
        UI is posted to the guild's music/announcement text channel.

        Returns ``{"success": bool, ...}`` for the caller to serialise.
        """
        if member is None or member.voice is None or member.voice.channel is None:
            return {"success": False, "reason": "Join a voice channel first so the bot knows where to play."}
        guild = member.guild
        voice_channel = member.voice.channel
        announce = self._resolve_announce_channel(guild)
        if announce is None:
            return {"success": False, "reason": "No text channel available to post the player in."}
        await self._cancel_disconnect_with_notice(guild.id)
        vc = guild.voice_client
        just_connected = False
        try:
            if not vc:
                vc = await voice_channel.connect()
                just_connected = True
            elif vc.channel != voice_channel:
                await vc.move_to(voice_channel)
        except Exception as exc:
            return {"success": False, "reason": f"Could not join voice channel: {exc}"}
        if just_connected:
            await self._play_presence_sound(vc, JOIN_SOUND_PATH, timeout=JOIN_SOUND_TIMEOUT, block=False)
        try:
            song = await self.extract_info(query)
        except Exception as exc:
            return {"success": False, "reason": self._friendly_extract_error(exc)}
        ctx = _ExternalPlaybackCtx(guild, announce)
        started = await self._enqueue_single_track(ctx, song, front=front, requester=member)
        return {
            "success": True,
            "title": song.get("title", "?"),
            "started": started,
            "position": "next" if front else "end",
        }

    async def search_external(self, query, *, source: str = "both", limit: int = 8) -> list[dict]:
        """Search YouTube and/or SoundCloud for the Activity DJ console.

        Uses yt-dlp's free flat search (`ytsearch`/`scsearch`, no API key) off
        the event loop and returns normalized result dicts. The chosen result's
        URL is queued later through the same ``enqueue_external`` path as the
        text commands, so playback behaves identically.
        """
        query = (query or "").strip()
        if not query:
            return []
        try:
            limit = max(1, min(SEARCH_RESULTS_MAX, int(limit)))
        except (TypeError, ValueError):
            limit = 8
        if source == "both":
            wanted = ("youtube", "soundcloud")
        elif source in SEARCH_SOURCES:
            wanted = (source,)
        else:
            wanted = ("youtube",)
        loop = asyncio.get_running_loop()
        results: list[dict] = []
        for src in wanted:
            spec = f"{SEARCH_SOURCES[src]}{limit}:{query}"
            try:
                data = await loop.run_in_executor(
                    None, lambda s=spec: ytdl_search.extract_info(s, download=False)
                )
            except Exception:
                logger.warning("Music search failed for %s", spec, exc_info=True)
                continue
            for entry in (data or {}).get("entries", []) or []:
                if not entry:
                    continue
                res = _format_search_result(entry, src)
                if res["url"]:
                    results.append(res)
        return results

    async def extract_playlist(self, query, *, max_tracks: int = PLAYLIST_MAX_TRACKS):
        """Extract songs from a YouTube playlist URL using flat extraction.

        Uses the playlist index pages only — no per-video requests — so it
        completes in a few seconds regardless of playlist size. Stream URLs are
        intentionally omitted here and resolved lazily in ``_play_next_async``
        just before each track plays. Skips None entries (private/deleted) and
        truncates at *max_tracks*. Returns ``(songs, skipped_count, truncated_count)``.
        """
        def _extract_flat():
            old_stderr = sys.stderr
            sys.stderr = io.StringIO()
            try:
                return ytdl_flat.extract_info(query, download=False)
            finally:
                sys.stderr = old_stderr

        loop = asyncio.get_running_loop()
        data = await loop.run_in_executor(None, _extract_flat)

        songs = []
        skipped = 0
        truncated = 0

        if isinstance(data, dict) and 'entries' in data:
            entries = data.get('entries') or []
            for entry in entries:
                if len(songs) >= max_tracks:
                    truncated += 1
                    continue
                if not isinstance(entry, dict):
                    skipped += 1
                    continue
                # Build a stub from flat metadata; stream_url resolved lazily at play time.
                video_url = entry.get('url') or entry.get('webpage_url')
                if not video_url and entry.get('id'):
                    video_url = f"https://www.youtube.com/watch?v={entry['id']}"
                if not video_url:
                    skipped += 1
                    continue
                songs.append({
                    'stream_url': None,
                    'webpage_url': video_url,
                    'title': entry.get('title') or 'Unknown title',
                    'duration': entry.get('duration'),
                    'uploader': entry.get('uploader') or entry.get('channel'),
                    'thumbnail_url': entry.get('thumbnail'),
                })
        else:
            # Not a playlist — fall back to full single-track extraction.
            try:
                song = await self.extract_info(query)
                if song.get('stream_url'):
                    songs.append(song)
                else:
                    skipped = 1
            except Exception:
                logger.debug("Failed to extract song info from query: %s", query, exc_info=True)
                skipped = 1

        return songs, skipped, truncated

    async def _fetch_playlist_total(self, query: str, *, timeout: float = 20.0) -> int | None:
        """Flat extraction to count how many tracks are in a playlist.

        Only fetches playlist index pages — no per-video requests — so it
        finishes in a few seconds even for large playlists. Returns None on any
        failure or timeout so callers can gracefully skip the count display.
        """
        loop = asyncio.get_running_loop()

        def _flat():
            old_stderr = sys.stderr
            sys.stderr = io.StringIO()
            try:
                data = ytdl_flat.extract_info(query, download=False)
                if isinstance(data, dict) and 'entries' in data:
                    return len([e for e in (data.get('entries') or []) if e is not None])
            except Exception:
                logger.debug("Flat playlist extraction failed for query: %s", query, exc_info=True)
            finally:
                sys.stderr = old_stderr
            return None

        try:
            return await asyncio.wait_for(loop.run_in_executor(None, _flat), timeout=timeout)
        except (asyncio.TimeoutError, Exception) as exc:
            logger.debug("Playlist total fetch failed or timed out: %s", exc)
            return None

    async def _playlist_progress_updater(
        self,
        status_msg: discord.Message,
        import_view: "PlaylistImportControls",
        extract_task: asyncio.Task,
        *,
        total_hint: int | None = None,
        embed_title: str = "📥 Importing playlist",
    ):
        """Edit the status embed every few seconds while extraction runs.

        Shows an animated spinner, elapsed time, and (if available) total track
        count so users can see the import is still progressing.
        """
        start_time = time.monotonic()
        spinner_frames = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
        frame = 0

        try:
            while not extract_task.done():
                await asyncio.sleep(4)
                if extract_task.done():
                    break

                elapsed = int(time.monotonic() - start_time)
                mins, secs = divmod(elapsed, 60)
                time_str = f"{mins}m {secs:02d}s" if mins else f"{secs}s"
                s = spinner_frames[frame % len(spinner_frames)]
                frame += 1

                if total_hint:
                    desc = (
                        f"{s} Fetching audio streams for **{total_hint}** tracks...\n"
                        f"**{time_str}** elapsed — large playlists may take a few minutes."
                    )
                else:
                    desc = (
                        f"{s} Fetching playlist tracks...\n"
                        f"**{time_str}** elapsed — this may take 30+ seconds for large playlists."
                    )

                try:
                    updated_embed = discord.Embed(
                        title=embed_title,
                        description=desc,
                        colour=discord.Colour.orange(),
                    )
                    await status_msg.edit(embed=updated_embed, view=import_view)
                except (discord.NotFound, discord.HTTPException):
                    return
        except asyncio.CancelledError:
            pass

    def play_next(self, ctx):
        """Schedule the next song to play.

        Safe to call from any thread (e.g. the ``after`` callback of
        ``vc.play``).  The actual queue mutation and playback start
        happen on the event loop to avoid data races with async code
        that also touches ``self.queue`` / ``self.current_song``.
        """
        asyncio.run_coroutine_threadsafe(self._play_next_async(ctx), self.bot.loop)

    async def _play_next_async(self, ctx):
        """Plays the next song in the queue (must run on the event loop)."""
        # ALWAYS grab the freshest voice client state directly from the guild
        vc = ctx.guild.voice_client

        if not vc:
            logger.warning("play_next: bot lost voice connection before playback could start.")
            return

        guild_id_check = vc.guild.id if vc.guild else None

        # Guard — must happen BEFORE the queue pop. Two concurrent _play_next_async
        # invocations can both see _is_idle()=True before either calls vc.play(); if the
        # guard were after the pop, the second invocation would silently discard a song.
        # asyncio's cooperative scheduling guarantees: once this coroutine passes the
        # guard and reaches vc.play() (no await in between for fresh URLs), any later
        # invocation will see is_playing=True and bail out before touching the queue.
        if vc.is_playing():
            if guild_id_check is not None and self._presence_sound_playing.get(guild_id_check) is not None:
                # A presence sound (join/leave jingle) is playing — cut it short so
                # real music can take over. _stop() checks _stop_cancelled to avoid
                # disconnecting after the leave sound is interrupted.
                self._stop_cancelled[guild_id_check] = True
                self._stop_presence_sound(vc)
            else:
                # Real music is already playing; after_playing will advance the queue.
                logger.warning("Duplicate play_next call while already playing; skipping.")
                return

        async with self._queue_lock:
            if self.queue:
                self.current_song = self.queue.pop(0)
                # If repeat is on, put it back at the front so it replays
                if self.repeat_mode:
                    self.queue.insert(0, self.current_song)
            else:
                ended_song = self.current_song
                self.current_song = None
                guild_id = ctx.guild.id if ctx.guild else None
                if vc and vc.is_connected():
                    if guild_id and ended_song and guild_id in self._last_now_playing_message:
                        await self._clear_now_playing_message(guild_id, ended_song)
                    await self._schedule_disconnect(ctx)
                return

        guild_id = ctx.guild.id if ctx.guild else None
        if guild_id is not None:
            # Each time a new track starts, increment the token so old progress tasks can exit.
            self._playback_tokens[guild_id] = self._playback_tokens.get(guild_id, 0) + 1
            play_token = self._playback_tokens[guild_id]
        else:
            play_token = 0

        # FFmpeg's stderr is captured to a temp file so playback errors can be
        # diagnosed: the exception alone is just "exited with code 8", while the
        # actual cause (e.g. HTTP 403) only appears on stderr.
        stderr_log = tempfile.TemporaryFile()

        def after_playing(error):
            # A seek replaces the active source, which fires this callback for the
            # OLD source. Swallow it so the queue does not advance on a seek.
            if guild_id is not None and self._seeking.pop(guild_id, None):
                self._read_stderr_tail(stderr_log)
                return
            stderr_tail = self._read_stderr_tail(stderr_log)
            if error:
                song = self.current_song
                logger.error(
                    "Playback error for '%s': %s%s",
                    (song or {}).get('title', 'unknown'),
                    error,
                    f" | ffmpeg: {stderr_tail}" if stderr_tail else "",
                )
                got_403 = self._is_yt_403(error, stderr_tail)
                if guild_id is not None and got_403 and self._is_youtube_song(song):
                    asyncio.run_coroutine_threadsafe(
                        self._maybe_notify_yt_403(ctx, guild_id),
                        self.bot.loop,
                    )
                # Mid-track failures (expired or blocked stream URLs) usually
                # succeed on a fresh extraction — retry the SAME track once
                # before giving up and moving on.
                if isinstance(song, dict) and not song.get('_error_retries'):
                    song['_error_retries'] = 1
                    song['stream_url'] = None  # force re-extraction on the retry
                    if got_403 and self._is_youtube_song(song):
                        # A fresh URL from the same client usually 403s again
                        # within seconds — re-extract via the fallback clients.
                        song['_prefer_fallback_client'] = True
                    # A failure right at the start (URL rejected on open) is
                    # inaudible to listeners — retry silently. Only announce the
                    # hiccup when a track audibly died partway through.
                    started = self._now_playing_start_monotonic.get(guild_id) if guild_id is not None else None
                    quiet = started is None or (time.monotonic() - started) < 15
                    asyncio.run_coroutine_threadsafe(
                        self._retry_after_error(ctx, song, quiet=quiet),
                        self.bot.loop,
                    )
                    return
            else:
                # Clean finish — reset the per-guild 403 counter and retry flags.
                if guild_id is not None:
                    self._yt_403_counts.pop(guild_id, None)
                if isinstance(self.current_song, dict):
                    self.current_song.pop('_error_retries', None)
                    self.current_song.pop('_prefer_fallback_client', None)
            self.play_next(ctx)

        try:
            # Re-extract the stream URL if missing or stale (expired YouTube/SoundCloud URLs
            # cause "Error opening input file" in FFmpeg — this is the primary failure mode).
            if not self._stream_url_is_fresh(self.current_song):
                resolved = await self._re_extract_song(self.current_song)
                if resolved is None:
                    logger.warning("Could not resolve stream URL for '%s' — skipping.", self.current_song.get('title', '?'))
                    if (
                        guild_id is not None
                        and self._is_yt_403(self._last_re_extract_error)
                        and self._is_youtube_song(self.current_song)
                    ):
                        await self._maybe_notify_yt_403(ctx, guild_id)
                    await self._send_response(ctx, f"⚠️ Couldn't load **{self.current_song.get('title', 'a track')}** — skipping.")
                    await self._play_next_async(ctx)
                    return
                self.current_song.update(resolved)
                # Re-check after the await: if another invocation started playing
                # during re-extraction, put this song back at the front of the queue.
                if vc.is_playing():
                    async with self._queue_lock:
                        self.queue.insert(0, self.current_song)
                    return
            # Create the FFmpeg audio source
            source = discord.FFmpegPCMAudio(self.current_song['stream_url'], stderr=stderr_log, **FFMPEG_OPTIONS)  # type: ignore
            vc.play(source, after=after_playing)

            await self._announce_now_playing(ctx, play_token)
        except Exception as e:
            try:
                stderr_log.close()
            except Exception:
                pass
            logger.error("FFmpeg/Play error for track '%s': %s", self.current_song.get('title', 'unknown'), e)
            await self._send_response(ctx, "⚠️ Encountered an error playing this track. Skipping...")
            await self._play_next_async(ctx)

    async def _retry_after_error(self, ctx, song, *, quiet: bool = False):
        """Requeue *song* at the front and restart playback after a mid-track error.

        The caller cleared the song's ``stream_url``, so ``_play_next_async``
        re-extracts a fresh one. Runs at most once per song, guarded by the
        ``_error_retries`` flag set in ``after_playing``. ``quiet`` skips the
        channel notice for failures nobody heard (rejected on open).
        """
        if not quiet:
            try:
                await self._send_response(
                    ctx, f"⚠️ Playback hiccup on **{song.get('title', 'this track')}** — retrying..."
                )
            except Exception:
                pass
        async with self._queue_lock:
            # With repeat mode on, the song is already back at the queue front.
            if not (self.queue and self.queue[0] is song):
                self.queue.insert(0, song)
        await self._play_next_async(ctx)

    async def _clear_now_playing_message(self, guild_id: int, ended_song: dict):
        """Clear progress bar + controls for the last finished track."""
        msg = self._last_now_playing_message.pop(guild_id, None)
        self._last_now_playing_song.pop(guild_id, None)
        if not msg:
            return
        self._now_playing_start_monotonic.pop(guild_id, None)
        try:
            embed = self.build_song_embed(self._song_with_embed_context(ended_song), title_prefix="Now Playing")
            await msg.edit(embed=embed, view=None)
        except (discord.NotFound, discord.HTTPException):
            pass
        await self._set_default_presence()

    async def _announce_now_playing(self, ctx, play_token: int):
        """Send a now-playing embed with interactive controls."""
        if not self.current_song:
            return

        song = self.current_song

        guild_id = ctx.guild.id if ctx.guild else None
        # Remove buttons from the previous now-playing message in this guild
        if guild_id and guild_id in self._last_now_playing_message:
            prev_msg = self._last_now_playing_message.pop(guild_id)
            prev_song = self._last_now_playing_song.pop(guild_id, None)
            try:
                await prev_msg.edit(
                    embed=self.build_song_embed(
                        self._song_with_embed_context(prev_song),
                        title_prefix="Now Playing",
                    ) if prev_song else None,
                    view=None,
                )
            except (discord.NotFound, discord.HTTPException):
                pass

        duration = song.get("duration")
        show_progress = isinstance(duration, (int, float)) and duration > 0
        song_for_embed = self._song_with_embed_context(song)
        embed = self.build_song_embed(
            song_for_embed,
            title_prefix="Now Playing",
            progress={"elapsed_seconds": 0, "total_seconds": float(duration)} if show_progress else None,
        )
        view = PlayerControls(self, guild_id=guild_id)
        msg = await ctx.send(embed=embed, view=view)
        if guild_id:
            self._last_now_playing_message[guild_id] = msg
            self._last_now_playing_song[guild_id] = song
            # Start updating the progress bar for this playback instance.
            if show_progress:
                start_monotonic = time.monotonic()
                self._now_playing_start_monotonic[guild_id] = start_monotonic
                self.bot.loop.create_task(
                    self._song_progress_updater(
                        guild_id=guild_id,
                        message=msg,
                        song=song,
                        play_token=play_token,
                        total_seconds=float(duration),
                        start_monotonic=start_monotonic,
                    )
                )
            else:
                self._now_playing_start_monotonic.pop(guild_id, None)

        await self._set_playing_presence(song.get("title"))

    async def _song_progress_updater(
        self,
        *,
        guild_id: int,
        message: discord.Message,
        song: dict,
        play_token: int,
        total_seconds: float,
        start_monotonic: float,
    ):
        """Continuously update the "Now Playing" progress bar for a single track instance."""
        pause_total = 0.0
        pause_started_monotonic: float | None = None

        def current_elapsed() -> float:
            return max(0.0, time.monotonic() - start_monotonic - pause_total)

        try:
            while True:
                # If a new track started in the same guild, stop updating this message.
                if self._playback_tokens.get(guild_id, 0) != play_token:
                    break

                guild = self.bot.get_guild(guild_id)
                vc = guild.voice_client if guild else None

                # Track finished (or was stopped entirely).
                if not vc or not (vc.is_playing() or vc.is_paused()):
                    embed = self.build_song_embed(self._song_with_embed_context(song), title_prefix="Now Playing")
                    try:
                        await message.edit(embed=embed, view=None)
                    except (discord.NotFound, discord.HTTPException):
                        pass
                    return

                # Pause/resume handling so the elapsed time doesn't include paused duration.
                if vc.is_paused():
                    if pause_started_monotonic is None:
                        pause_started_monotonic = time.monotonic()
                else:
                    if pause_started_monotonic is not None:
                        pause_total += time.monotonic() - pause_started_monotonic
                        pause_started_monotonic = None

                elapsed_seconds = current_elapsed()

                embed = self.build_song_embed(
                    self._song_with_embed_context(song),
                    title_prefix="Now Playing",
                    progress={
                        "elapsed_seconds": elapsed_seconds,
                        "total_seconds": total_seconds,
                    },
                )
                try:
                    await message.edit(embed=embed)
                except (discord.NotFound, discord.HTTPException):
                    return

                await asyncio.sleep(SONG_PROGRESS_UPDATE_INTERVAL)
        finally:
            # If we exited because another track started, strip the progress bar from this old message.
            if self._playback_tokens.get(guild_id, 0) != play_token:
                try:
                    embed = self.build_song_embed(self._song_with_embed_context(song), title_prefix="Now Playing")
                    await message.edit(embed=embed, view=None)
                except (discord.NotFound, discord.HTTPException):
                    pass

    def _parse_play_query(self, query: str):
        """Strip optional trailing -s (shuffle playlist) and return (query, shuffle_playlist)."""
        q = query.strip()
        if q.endswith(' -s'):
            return q[:-3].strip(), True
        return q, False

    async def _handle_playlist_import(
        self,
        ctx,
        query: str,
        vc,
        *,
        front: bool,
        shuffle: bool,
    ) -> bool:
        """Confirm, extract, and enqueue a YouTube playlist.

        Returns True if the playlist was handled (caller should return).
        Returns False if the URL turned out to be a single track or the user
        cancelled, in which case the caller should fall through to single-track
        extraction.  Sends all user-facing messages internally.
        """
        cmd_label = "playnext" if front else "play"
        next_label = " (play next)" if front else ""

        confirm_embed = discord.Embed(
            title="📋 Playlist detected",
            description=(
                "The URL you provided includes a playlist parameter (`list=...`).\n"
                f"Max **{PLAYLIST_MAX_TRACKS}** tracks will be imported.\n\n"
                f"**Do you want to import the full playlist{next_label}?**\n"
                f"To add just this video, strip the playlist ID from the URL or search by song name."
            ),
            colour=discord.Colour.blurple(),
        )
        confirm_view = PlaylistConfirmView(timeout=30.0)
        status_msg = await ctx.reply(embed=confirm_embed, view=confirm_view)
        confirmed = await confirm_view.wait_for_response()

        if not confirmed:
            await status_msg.edit(
                embed=discord.Embed(
                    title="❌ Playlist import cancelled",
                    description=f"Import was cancelled. Search for a single track with `!{cmd_label} <song name>` instead.",
                    colour=discord.Colour.red(),
                ),
                view=None,
            )
            return True

        # Flat-count pass first so we can show a progress hint
        lookup_embed = discord.Embed(
            title="📥 Looking up playlist...",
            description="Counting tracks in the playlist...",
            colour=discord.Colour.orange(),
        )
        await status_msg.edit(embed=lookup_embed, view=None)
        total_hint = await self._fetch_playlist_total(query)

        import_title = f"📥 Importing playlist{next_label}"
        import_desc = f"Found **{total_hint}** tracks. Queuing..." if total_hint else "Fetching playlist..."
        extract_task = asyncio.create_task(self.extract_playlist(query))
        import_view = PlaylistImportControls(extract_task, timeout=PLAYLIST_EXTRACT_TIMEOUT + 10)
        await status_msg.edit(
            embed=discord.Embed(title=import_title, description=import_desc, colour=discord.Colour.orange()),
            view=import_view,
        )

        progress_task = asyncio.create_task(
            self._playlist_progress_updater(
                status_msg, import_view, extract_task,
                total_hint=total_hint,
                embed_title=import_title,
            )
        )

        try:
            async with ctx.typing():
                songs, skipped, truncated = await asyncio.wait_for(
                    asyncio.shield(extract_task),
                    timeout=PLAYLIST_EXTRACT_TIMEOUT,
                )
        except asyncio.TimeoutError:
            extract_task.cancel()
            await status_msg.edit(
                embed=discord.Embed(
                    title="Playlist import timed out",
                    description="Fetching the playlist took too long. YouTube may be rate-limiting. Try again or use a smaller playlist.",
                    colour=discord.Colour.orange(),
                ),
                view=None,
            )
            return True
        except asyncio.CancelledError:
            if import_view.cancelled:
                await status_msg.edit(
                    embed=discord.Embed(title="Import cancelled", description="Playlist import was cancelled.", colour=discord.Colour.red()),
                    view=None,
                )
                return True
            raise
        finally:
            import_view.stop()
            if not progress_task.done():
                progress_task.cancel()

        if import_view.cancelled:
            await status_msg.edit(
                embed=discord.Embed(title="Import cancelled", description="Playlist import was cancelled.", colour=discord.Colour.red()),
                view=None,
            )
            return True

        if songs and len(songs) > 1:
            songs = [self._set_song_requester(s, ctx.author) for s in songs]
            if shuffle:
                self._rng.shuffle(songs)
            async with self._queue_lock:
                if front:
                    for s in reversed(songs):
                        self.queue.insert(0, s)
                else:
                    self.queue.extend(songs)
                if self._is_idle(vc):
                    self.play_next(ctx)

            action = "to play next" if front else "to the queue"
            description = f"Added **{len(songs)}** tracks {action}."
            if shuffle:
                description += " (Playlist shuffled.)"
            if skipped:
                description += f"\nSkipped **{skipped}** private/unavailable video(s)."
            if truncated:
                description += f"\nPlaylist capped at **{PLAYLIST_MAX_TRACKS}** tracks ({truncated} not imported)."
            await status_msg.edit(
                embed=discord.Embed(
                    title=f"Playlist imported{next_label}",
                    description=description,
                    colour=discord.Colour.green(),
                ),
                view=None,
            )
            return True

        # Single entry — delete the status message and let the caller handle it
        if songs and len(songs) == 1:
            await status_msg.delete()
            # Enqueue the one track directly so the caller doesn't re-search
            await self._enqueue_single_track(ctx, songs[0], front=front, requester=ctx.author)
            return True

        if not songs and skipped > 0:
            await status_msg.edit(
                embed=discord.Embed(
                    title="No playable tracks",
                    description=f"That playlist had no playable tracks (**{skipped}** private/unavailable).",
                    colour=discord.Colour.orange(),
                ),
                view=None,
            )
            return True

        # Truly empty — fall through to single-track search
        await status_msg.delete()
        return False

    @commands.hybrid_command(name='play', aliases=['p'])
    @app_commands.describe(query="Song name or URL to play. Add -s at the end to shuffle playlists.")
    async def play(self, ctx, *, query: str):
        """Searches for and plays audio from YouTube/SoundCloud."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Play command called by {ctx.author.name} in {ctx.guild.name} with query: {query}")

        if not ctx.author.voice:
            return await self._send_response(ctx, "🚫 You need to be in a voice channel to use this command.")

        query, shuffle_playlist = self._parse_play_query(query)
        voice_channel = ctx.author.voice.channel
        # New playback is starting or being queued; cancel any pending idle disconnect
        await self._cancel_disconnect_with_notice(ctx.guild.id)
        
        # Pull the absolute state from the guild to avoid stale context
        vc = ctx.guild.voice_client

        # Handle bot connections and movement
        just_connected = False
        if not vc:
            vc = await voice_channel.connect()
            just_connected = True
        elif vc.channel != voice_channel:
            await vc.move_to(voice_channel)

        if just_connected:
            await self._play_presence_sound(vc, JOIN_SOUND_PATH, timeout=JOIN_SOUND_TIMEOUT, block=False)

        try:
            is_youtube = "youtube.com" in query or "youtu.be" in query
            if is_youtube and "list=" in query:
                handled = await self._handle_playlist_import(ctx, query, vc, front=False, shuffle=shuffle_playlist)
                if handled:
                    return
            await self._send_response(ctx, f"🔍 Searching for `{query}`...")
            song = await self.extract_info(query)
            await self._enqueue_single_track(ctx, song, front=False, requester=ctx.author)
        except Exception as e:
            await self._send_response(ctx, f"❌ {self._friendly_extract_error(e)}")

    @commands.hybrid_command(name='playnext', aliases=['pn'])
    @app_commands.describe(query="Song name or URL to play next. Add -s at the end to shuffle playlists.")
    async def play_next_cmd(self, ctx, *, query: str):
        """Add a song or playlist to play next (front of queue)."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Playnext command called by {ctx.author.name} in {ctx.guild.name} with query: {query}")

        if not ctx.author.voice:
            return await self._send_response(ctx, "🚫 You need to be in a voice channel to use this command.")

        query, shuffle_playlist = self._parse_play_query(query)
        voice_channel = ctx.author.voice.channel
        await self._cancel_disconnect_with_notice(ctx.guild.id)
        vc = ctx.guild.voice_client

        just_connected = False
        if not vc:
            vc = await voice_channel.connect()
            just_connected = True
        elif vc.channel != voice_channel:
            await vc.move_to(voice_channel)

        if just_connected:
            await self._play_presence_sound(vc, JOIN_SOUND_PATH, timeout=JOIN_SOUND_TIMEOUT, block=False)

        try:
            is_youtube = "youtube.com" in query or "youtu.be" in query
            if is_youtube and "list=" in query:
                handled = await self._handle_playlist_import(ctx, query, vc, front=True, shuffle=shuffle_playlist)
                if handled:
                    return
            await self._send_response(ctx, f"🔍 Searching for `{query}`...")
            song = await self.extract_info(query)
            await self._enqueue_single_track(ctx, song, front=True, requester=ctx.author)
        except Exception as e:
            await self._send_response(ctx, f"❌ {self._friendly_extract_error(e)}")

    @commands.hybrid_command(name='pause')
    async def pause(self, ctx):
        """Pauses the current song."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Pause command called by {ctx.author.name} in {ctx.guild.name}")

        if self._pause(ctx.guild):
            await self._set_paused_presence((self.current_song or {}).get("title"))
            await self._send_response(ctx, "⏸️ Audio paused.")
        else:
            await self._send_response(ctx, "⏸️ Nothing is currently playing.")

    @commands.hybrid_command(name='resume', aliases=['r'])
    async def resume(self, ctx):
        """Resumes a paused song."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Resume command called by {ctx.author.name} in {ctx.guild.name}")

        if self._resume(ctx.guild):
            await self._set_playing_presence((self.current_song or {}).get("title"))
            await self._send_response(ctx, "▶️ Audio resumed.")
        else:
            await self._send_response(ctx, "▶️ Nothing is currently paused.")

    @commands.hybrid_command(name='skip', aliases=['s'])
    async def skip(self, ctx):
        """Skips the current song."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Skip command called by {ctx.author.name} in {ctx.guild.name}")
            
        if self._skip(ctx.guild):
            await self._send_response(ctx, "⏭️ Skipped.")
        else:
            await self._send_response(ctx, "⏭️ Nothing is currently playing to skip.")

    @commands.hybrid_command(name='stop')
    async def stop(self, ctx):
        """Stops the audio, clears the queue, and disconnects."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Stop command called by {ctx.author.name} in {ctx.guild.name}")

        if await self._stop(ctx.guild):
            await self._send_response(ctx, "⏹️ Stopped and disconnected.")
        else:
            await self._send_response(ctx, "⏹️ I'm not currently in a voice channel.")

    @commands.hybrid_command(name='queue', aliases=['q'])
    @app_commands.describe(page="Page number to display (default 1)")
    async def show_queue(self, ctx, page: int = 1):
        """Shows the current playlist."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Queue command called by {ctx.author.name} in {ctx.guild.name}")

        async with self._queue_lock:
            if not self.queue and not self.current_song:
                return await self._send_response(ctx, "📋 The queue is empty.")

            queue_len = len(self.queue)
            total_pages = max(1, (queue_len + QUEUE_PAGE_SIZE - 1) // QUEUE_PAGE_SIZE)
            page = max(1, min(page, total_pages))

            embed = self._build_queue_embed(page)
        view = QueueControls(self, page, total_pages)
        await ctx.reply(embed=embed, view=view)

    @commands.hybrid_command(name='nowplaying', aliases=['np'])
    async def now_playing(self, ctx):
        """Shows the current song."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Now playing command called by {ctx.author.name} in {ctx.guild.name}")

        async with self._queue_lock:
            if not self.current_song:
                return await self._send_response(ctx, "🎵 Nothing is currently playing.")
            # Snapshot current_song under the lock for a consistent read
            song_snapshot = self.current_song
            song_for_embed = self._song_with_embed_context(song_snapshot)

        await self._set_playing_presence(song_snapshot.get("title"))

        guild_id = ctx.guild.id if ctx.guild else None
        duration = song_snapshot.get("duration")
        show_progress = isinstance(duration, (int, float)) and duration > 0

        play_token = self._playback_tokens.get(guild_id, 0) if guild_id is not None else 0
        stored_start_monotonic = self._now_playing_start_monotonic.get(guild_id) if guild_id is not None else None
        start_monotonic = (
            float(stored_start_monotonic)
            if isinstance(stored_start_monotonic, (int, float))
            else time.monotonic()
        )
        elapsed_seconds = max(0.0, time.monotonic() - start_monotonic)

        embed = self.build_song_embed(
            song_for_embed,
            title_prefix="Now Playing",
            progress={
                "elapsed_seconds": elapsed_seconds,
                "total_seconds": float(duration),
            }
            if show_progress
            else None,
        )
        view = PlayerControls(self, guild_id=guild_id)
        msg = await ctx.send(embed=embed, view=view)

        if show_progress and guild_id is not None:
            self.bot.loop.create_task(
                self._song_progress_updater(
                    guild_id=guild_id,
                    message=msg,
                    song=song_snapshot,
                    play_token=play_token,
                    total_seconds=float(duration),
                    start_monotonic=start_monotonic,
                )
            )

    @commands.command(name='seek')
    async def seek(self, ctx, *, timestamp: str = None):
        """Jump to a position in the current song. Usage: !seek mm:ss (or h:mm:ss / seconds)."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Seek command called by {ctx.author.name} in {ctx.guild.name} with timestamp: {timestamp}")

        try:
            offset = self._seconds_from_timestamp(timestamp)
        except ValueError as exc:
            return await self._send_response(ctx, f"❌ {exc} Example: `!seek 1:30`.")

        result = await self.seek_to(ctx.guild, offset)
        if not result.get("success"):
            return await self._send_response(ctx, f"⚠️ {result.get('error', 'Could not seek.')}")

        position = result.get("position", offset)
        duration = self.current_song.get("duration") if self.current_song else None
        title = (self.current_song or {}).get("title", "the track")
        if isinstance(duration, (int, float)) and duration > 0:
            where = f"{self._format_duration(position)} / {self._format_duration(int(duration))}"
        else:
            where = self._format_duration(position)
        embed = discord.Embed(
            title="⏩ Seeked",
            description=f"Jumped to **{where}** in **{title}**.",
            color=discord.Color.blurple(),
        )
        await ctx.send(embed=embed)

    @commands.hybrid_command(name='remove', aliases=['rm'])
    @app_commands.describe(index="Position number of the song to remove")
    async def remove(self, ctx, index: int):
        """Removes a song from the queue."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Remove command called by {ctx.author.name} in {ctx.guild.name} with index: {index}")

        async with self._queue_lock:
            if index <= 0 or index > len(self.queue):
                return await self._send_response(ctx, "❌ Invalid index. Please provide a number between 1 and the queue length.")
            removed = self.queue.pop(index - 1)
        await self._send_response(ctx, f"🗑️ Removed: **{removed.get('title', 'Unknown')}**")

    @commands.hybrid_command(name='clear', aliases=['c'])
    async def clear(self, ctx):
        """Clears the queue."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Clear command called by {ctx.author.name} in {ctx.guild.name}")

        async with self._queue_lock:
            self.queue.clear()
        await self._send_response(ctx, "🧹 Queue cleared.")

    @commands.hybrid_command(name='shuffle', aliases=['sh'])
    async def shuffle(self, ctx):
        """Shuffles the queue."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Shuffle command called by {ctx.author.name} in {ctx.guild.name}")

        async with self._queue_lock:
            if not self.queue:
                return await self._send_response(ctx, "🔀 The queue is empty — nothing to shuffle.")
            self._rng.shuffle(self.queue)
        await self._send_response(ctx, "🔀 Queue shuffled.")

    @commands.hybrid_command(name='repeat', aliases=['loop'])
    async def repeat(self, ctx):
        """Toggles repeat mode (current song plays again when it ends)."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Repeat command called by {ctx.author.name} in {ctx.guild.name}")
        self.repeat_mode = not self.repeat_mode
        await self._send_response(ctx, f"🔁 Repeat mode {'enabled' if self.repeat_mode else 'disabled'}.")

    @commands.hybrid_command(name='kill')
    async def kill(self, ctx):
        """Kills the bot if in debug mode. Closes python execution."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if self.debug_mode:
            logger.info(f"Kill command called by {ctx.author.name} in {ctx.guild.name}")
            await self._send_response(ctx, "👋 Bot shutting down.")
            await self.bot.close()
            sys.exit(0)
        else:
            await self._send_response(ctx, "👋 Bot is not in debug mode. Access denied.")

    @commands.command(name='ytversion')
    async def ytversion(self, ctx):
        """Show yt-dlp version and recent YouTube 403 error count."""
        if not await self._ensure_allowed_channel(ctx):
            return
        import yt_dlp.version as _ytv
        version = getattr(_ytv, '__version__', 'unknown')
        guild_id = ctx.guild.id if ctx.guild else None
        error_count = self._yt_403_counts.get(guild_id, 0) if guild_id else 0
        embed = discord.Embed(title="Music Player Status", color=discord.Color.blurple())
        embed.add_field(name="yt-dlp version", value=f"`{version}`", inline=True)
        cookies_active = bool(YTDL_OPTIONS.get('cookiefile')) and os.path.isfile(YT_COOKIES_FILE)
        embed.add_field(
            name="YouTube cookies",
            value="Active (age-restricted videos playable)" if cookies_active else "None",
            inline=True,
        )
        if error_count > 0:
            embed.add_field(name="Recent 403 errors", value=str(error_count), inline=True)
            embed.add_field(
                name="Note",
                value=(
                    "YouTube 403s usually come in short bursts and self-heal (the bot retries "
                    "with an alternate player client). If they persist for hours, rebuild to "
                    "update yt-dlp:\n```\ncd ~/Discord_bot && ./rebuild.sh\n```"
                ),
                inline=False,
            )
        else:
            embed.add_field(name="YouTube errors", value="None recently", inline=True)
        await ctx.reply(embed=embed)

    # ------------------------------------------------------------------
    # Queue persistence (admin)
    # ------------------------------------------------------------------

    def _serialize_queue(self) -> dict:
        """Build a JSON-safe snapshot of the current queue + current song."""
        def _slim(song: dict | None) -> dict | None:
            if not song:
                return None
            return {
                "webpage_url": song.get("webpage_url"),
                "title": song.get("title"),
                "uploader": song.get("uploader"),
                "duration": song.get("duration"),
                "requested_by": song.get("requested_by"),
            }

        return {
            "saved_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "current_song": _slim(self.current_song),
            "queue": [_slim(s) for s in self.queue],
        }

    @staticmethod
    def _format_queue_summary(data: dict) -> str:
        """Return a human-readable summary of saved queue data."""
        songs = data.get("queue", [])
        current = data.get("current_song")
        total = len(songs) + (1 if current else 0)
        total_dur = sum(s.get("duration") or 0 for s in songs)
        if current:
            total_dur += current.get("duration") or 0
        mins, secs = divmod(int(total_dur), 60)
        hours, mins = divmod(mins, 60)
        dur_str = f"{hours}h {mins}m {secs}s" if hours else f"{mins}m {secs}s"

        saved_at = data.get("saved_at", "")
        ts_str = ""
        if saved_at:
            try:
                dt = datetime.datetime.fromisoformat(saved_at)
                ts_str = f"<t:{int(dt.timestamp())}:f> (<t:{int(dt.timestamp())}:R>)"
            except (ValueError, TypeError):
                ts_str = saved_at

        lines = [f"**Tracks:** {total}  ·  **Duration:** {dur_str}"]
        if current:
            lines.append(f"**Now Playing:** {current.get('title', 'Unknown')}")
        if ts_str:
            lines.append(f"**Saved:** {ts_str}")
        return "\n".join(lines)

    @commands.hybrid_command(name="savequeue", aliases=["saveq"])
    async def save_queue(self, ctx):
        """Save the current music queue to a file for later restoration. Admin only."""
        if not await self._ensure_allowed_channel(ctx):
            return
        lb = self._get_leaderboard_cog()
        if not lb or not lb._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ You do not have permission to use this command.")

        async with self._queue_lock:
            if not self.queue and not self.current_song:
                return await self._send_response(ctx, "❌ There is nothing in the queue to save.")
            snapshot = self._serialize_queue()

        # Check for existing save
        if os.path.exists(SAVED_QUEUE_FILE):
            try:
                with open(SAVED_QUEUE_FILE, "r") as f:
                    existing = json.load(f)
                existing_summary = self._format_queue_summary(existing)
            except Exception:
                existing_summary = "*(corrupted or unreadable)*"

            embed = discord.Embed(
                title="💾 Overwrite Saved Queue?",
                description=(
                    f"A saved queue already exists:\n{existing_summary}\n\n"
                    f"**New queue to save:**\n{self._format_queue_summary(snapshot)}"
                ),
                colour=discord.Colour.orange(),
            )
            view = _SaveQueueConfirmView(ctx, snapshot)
            msg = await ctx.reply(embed=embed, view=view)
            view.message = msg
            return

        # No existing save — write directly
        with open(SAVED_QUEUE_FILE, "w") as f:
            json.dump(snapshot, f, indent=2)
        embed = discord.Embed(
            title="💾 Queue Saved!",
            description=self._format_queue_summary(snapshot),
            colour=discord.Colour.green(),
        )
        embed.set_footer(text="Use !loadqueue to restore this queue later.")
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="loadqueue", aliases=["loadq"])
    async def load_queue(self, ctx):
        """Load a previously saved music queue. Admin only."""
        if not await self._ensure_allowed_channel(ctx):
            return
        lb = self._get_leaderboard_cog()
        if not lb or not lb._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ You do not have permission to use this command.")

        if not os.path.exists(SAVED_QUEUE_FILE):
            return await self._send_response(ctx, "❌ No saved queue found. Use `!savequeue` first.")

        try:
            with open(SAVED_QUEUE_FILE, "r") as f:
                data = json.load(f)
        except Exception:
            return await self._send_response(ctx, "❌ Saved queue file is corrupted or unreadable.")

        summary = self._format_queue_summary(data)
        embed = discord.Embed(
            title="📂 Load Saved Queue",
            description=f"{summary}\n\nWhat would you like to do?",
            colour=discord.Colour.blurple(),
        )
        view = _LoadQueueConfirmView(ctx, self, data)
        msg = await ctx.reply(embed=embed, view=view)
        view.message = msg


class _SaveQueueConfirmView(discord.ui.View):
    """Confirmation buttons for overwriting an existing saved queue."""

    def __init__(self, ctx, snapshot: dict):
        super().__init__(timeout=60)
        self.ctx = ctx
        self.snapshot = snapshot
        self.message = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.author.id:
            await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ Only the command author can use these buttons."),
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Overwrite", style=discord.ButtonStyle.danger)
    async def overwrite(self, interaction: discord.Interaction, button: discord.ui.Button):
        with open(SAVED_QUEUE_FILE, "w") as f:
            json.dump(self.snapshot, f, indent=2)
        embed = discord.Embed(
            title="💾 Queue Saved!",
            description=Music._format_queue_summary(self.snapshot),
            colour=discord.Colour.green(),
        )
        embed.set_footer(text="Use !loadqueue to restore this queue later.")
        for child in self.children:
            child.disabled = True
        await safe_edit_interaction_message(interaction, embed=embed, view=self)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = discord.Embed(title="❌ Save Cancelled", colour=discord.Colour.greyple())
        for child in self.children:
            child.disabled = True
        await safe_edit_interaction_message(interaction, embed=embed, view=self)
        self.stop()

    async def on_timeout(self):
        if self.message:
            for child in self.children:
                child.disabled = True
            try:
                await self.message.edit(view=self)
            except Exception:
                pass


class _LoadQueueConfirmView(discord.ui.View):
    """Confirmation buttons for loading a saved queue with multiple options."""

    def __init__(self, ctx, music_cog: Music, data: dict):
        super().__init__(timeout=60)
        self.ctx = ctx
        self.music_cog = music_cog
        self.data = data
        self.message = None

    def _songs_from_data(self) -> list[dict]:
        """Reconstruct song dicts from saved data (current_song + queue)."""
        songs = []
        if self.data.get("current_song"):
            songs.append(dict(self.data["current_song"]))
        for s in self.data.get("queue", []):
            songs.append(dict(s))
        return songs

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.author.id:
            await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("Only the command author can use these buttons."),
                ephemeral=True,
            )
            return False
        return True

    async def _finish(self, interaction_or_msg, title: str, desc: str, colour, delete_file: bool = False):
        if delete_file and os.path.exists(SAVED_QUEUE_FILE):
            os.remove(SAVED_QUEUE_FILE)
        embed = discord.Embed(title=title, description=desc, colour=colour)
        for child in self.children:
            child.disabled = True
        if isinstance(interaction_or_msg, discord.Interaction):
            await safe_edit_interaction_message(interaction_or_msg, embed=embed, view=self)
        elif self.message:
            try:
                await self.message.edit(embed=embed, view=self)
            except (discord.NotFound, discord.HTTPException):
                pass
        self.stop()

    async def _load_songs(self, interaction: discord.Interaction, mode: str):
        """Shared logic for all three load buttons.

        *mode* is one of ``"replace"``, ``"end"``, or ``"front"``.
        Re-fetches stream URLs, joins VC, and starts playback.
        """
        # --- Pre-checks ---------------------------------------------------
        member = interaction.user
        if not member.voice:
            return await self._finish(
                interaction,
                "❌ Load Failed",
                "You need to be in a voice channel to load a queue.",
                discord.Colour.red(),
            )

        voice_channel = member.voice.channel
        saved_songs = self._songs_from_data()
        total = len(saved_songs)

        if total == 0:
            return await self._finish(
                interaction, "❌ Load Failed", "The saved queue is empty.", discord.Colour.red(),
            )

        # --- Disable buttons & show progress ------------------------------
        for child in self.children:
            child.disabled = True

        progress_embed = discord.Embed(
            title="📂 Loading Queue...",
            description=f"Re-fetching track **1** / **{total}**...",
            colour=discord.Colour.blurple(),
        )
        await safe_edit_interaction_message(interaction, embed=progress_embed, view=self)

        # --- Re-extract songs ---------------------------------------------
        fetched: list[dict] = []
        failed: list[str] = []
        for i, saved in enumerate(saved_songs):
            fresh = await self.music_cog._re_extract_song(saved)
            if fresh:
                fetched.append(fresh)
            else:
                failed.append(saved.get("title") or saved.get("webpage_url") or "Unknown")

            # Update progress every 3 songs or on the last one
            if (i + 1) % 3 == 0 or i + 1 == total:
                progress_embed.description = f"Re-fetching track **{min(i + 2, total)}** / **{total}**..."
                try:
                    await self.message.edit(embed=progress_embed, view=self)
                except (discord.NotFound, discord.HTTPException):
                    pass

        if not fetched:
            return await self._finish(
                self.message,
                "❌ Load Failed",
                "All tracks failed to load. They may have been removed or made private.",
                discord.Colour.red(),
            )

        # --- Join VC (outside queue lock, matching !play pattern) ---------
        guild = interaction.guild
        await self.music_cog._cancel_disconnect_with_notice(guild.id)
        vc = guild.voice_client
        just_connected = False
        try:
            if not vc:
                vc = await voice_channel.connect()
                just_connected = True
            elif vc.channel != voice_channel:
                await vc.move_to(voice_channel)
        except Exception as exc:
            logger.error("loadq: failed to connect/move to voice channel: %s", exc)
            return await self._finish(
                self.message,
                "❌ Load Failed",
                f"Could not join voice channel: {exc}",
                discord.Colour.red(),
            )

        if just_connected:
            await self.music_cog._play_presence_sound(
                vc, JOIN_SOUND_PATH, timeout=JOIN_SOUND_TIMEOUT, block=False,
            )

        # --- Insert into queue & start playback ---------------------------
        need_play_next = False
        async with self.music_cog._queue_lock:
            if mode == "replace":
                self.music_cog.queue = fetched
                if vc and (vc.is_playing() or vc.is_paused()):
                    if self.music_cog._is_idle(vc):
                        # Only a join/leave sound is playing — stop it and
                        # start real playback (its after-callback won't).
                        vc.stop()
                        need_play_next = True
                    else:
                        # Real music playing — stop triggers after_playing
                        # which calls play_next with the new queue.
                        vc.stop()
                else:
                    need_play_next = True
            else:
                if mode == "end":
                    self.music_cog.queue.extend(fetched)
                elif mode == "front":
                    for s in reversed(fetched):
                        self.music_cog.queue.insert(0, s)
                if self.music_cog._is_idle(vc):
                    need_play_next = True

        if need_play_next:
            self.music_cog.play_next(self.ctx)

        # --- Final summary embed ------------------------------------------
        mode_labels = {
            "replace": ("📂 Queue Replaced!", "replacing the old queue"),
            "end":     ("📂 Queue Updated!", "added to the **end** of the queue"),
            "front":   ("📂 Queue Updated!", "added to the **front** of the queue"),
        }
        title, action = mode_labels[mode]
        desc = f"Loaded **{len(fetched)}** track{'s' if len(fetched) != 1 else ''}, {action}."
        if failed:
            skipped = "\n".join(f"• {t}" for t in failed[:10])
            if len(failed) > 10:
                skipped += f"\n*...and {len(failed) - 10} more*"
            desc += f"\n\n⚠️ **{len(failed)} track{'s' if len(failed) != 1 else ''} failed to load:**\n{skipped}"

        final_embed = discord.Embed(title=title, description=desc, colour=discord.Colour.green())
        try:
            await self.message.edit(embed=final_embed, view=self)
        except (discord.NotFound, discord.HTTPException):
            pass
        self.stop()

    @discord.ui.button(label="Replace Queue", style=discord.ButtonStyle.danger, row=0)
    async def replace(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._load_songs(interaction, "replace")

    @discord.ui.button(label="Add to End", style=discord.ButtonStyle.primary, row=0)
    async def add_end(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._load_songs(interaction, "end")

    @discord.ui.button(label="Add to Front", style=discord.ButtonStyle.primary, row=0)
    async def add_front(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._load_songs(interaction, "front")

    @discord.ui.button(label="Delete Save", style=discord.ButtonStyle.danger, row=1)
    async def delete_save(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._finish(interaction, "🗑️ Saved Queue Deleted", "The saved queue file has been removed.", discord.Colour.red(), delete_file=True)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary, row=1)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = discord.Embed(title="❌ Load Cancelled", description="Saved queue file is still available.", colour=discord.Colour.greyple())
        for child in self.children:
            child.disabled = True
        await safe_edit_interaction_message(interaction, embed=embed, view=self)
        self.stop()

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item):
        logger.error("loadq view error on %s: %s", item, error, exc_info=error)
        try:
            embed = discord.Embed(
                title="❌ Load Failed",
                description=f"An unexpected error occurred: {error}",
                colour=discord.Colour.red(),
            )
            for child in self.children:
                child.disabled = True
            if self.message:
                await self.message.edit(embed=embed, view=self)
            else:
                await safe_send_interaction_message(interaction, embed=embed, ephemeral=True)
        except Exception:
            pass
        self.stop()

    async def on_timeout(self):
        if self.message:
            for child in self.children:
                child.disabled = True
            try:
                await self.message.edit(view=self)
            except Exception:
                pass


async def setup(bot):
    await bot.add_cog(Music(bot))
