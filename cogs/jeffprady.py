"""
cogs/jeffprady.py — Jeffprady: a multiplayer Jeopardy-style game for Discord.

Commands (via !jeffprady / !jp):
  !jeffprady schedule <time>  — Schedule a game (e.g. 30m, 1h, 1h30m)
  !jeffprady join             — Join the scheduled lobby
  !jeffprady start            — Force-start now (host/admin)
  !jeffprady cancel           — Cancel the game (host/admin)
  !jeffprady scores           — Show current in-game scores
  !jeffprady                  — Show status / help

Game flow:
  1. Host schedules a game → lobby embed with countdown + Join button posts
  2. Players join via button or !jeffprady join
  3. At start time (or force-start): 5×5 board is fetched and posted
  4. Current "picker" selects a clue (button on board)
  5. Clue shown → Buzz In! button (12s window)
  6. First buzzer gets an answer modal (20s)
  7. Correct → +$value score, become next picker
     Wrong   → −$value score, 5s second-chance for others
  8. After all 25 clues → Final Jeffprady
  9. Players wager (up to their score), then answer final question
 10. Scores converted to real Bucks + placement bonuses
"""
from __future__ import annotations

import asyncio
import html
import logging
import random
import re
import time
from dataclasses import dataclass
from enum import Enum
from typing import Optional

import aiohttp
import discord
from discord.ext import commands

from utils.interaction_helpers import (
    safe_defer_interaction,
    safe_send_interaction_message,
)

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────────────

JEFFPRADY_GAME_KEY = "jeffprady"
JEFFPRADY_MIN_PLAYERS = 2
JEFFPRADY_MAX_PLAYERS = 8
JEFFPRADY_CLUE_VALUES = [200, 400, 600, 800, 1000]
JEFFPRADY_NUM_CATEGORIES = 5
JEFFPRADY_BUZZ_WINDOW = 12        # seconds to buzz in after clue shown
JEFFPRADY_ANSWER_WINDOW = 20      # seconds buzzed player has to type answer
JEFFPRADY_SECOND_CHANCE = 5       # second-chance window after a wrong answer
JEFFPRADY_FINAL_WAGER_WINDOW = 45 # seconds to place Final Jeffprady wager
JEFFPRADY_FINAL_ANSWER_WINDOW = 45  # seconds to answer Final Jeffprady
JEFFPRADY_LOBBY_UPDATE_INTERVAL = 30  # seconds between lobby embed refreshes
JEFFPRADY_DD_WAGER_WINDOW = 30        # seconds to place a Daily Double wager

# Placement bonus Bucks (on top of in-game score settlement)
JEFFPRADY_PLACEMENT_BONUS: dict[int, int] = {1: 1000, 2: 500, 3: 250}

# OpenTDB category pool (id, display name)
_OPENTDB_CATEGORIES = [
    (9,  "General Knowledge"),
    (11, "Film"),
    (12, "Music"),
    (14, "Television"),
    (15, "Video Games"),
    (17, "Science & Nature"),
    (18, "Computers"),
    (19, "Mathematics"),
    (20, "Mythology"),
    (21, "Sports"),
    (22, "Geography"),
    (23, "History"),
    (25, "Art"),
    (27, "Animals"),
]

# ── Helpers ────────────────────────────────────────────────────────────────────

def _normalize_answer(text: str) -> str:
    """Lowercase, strip Jeopardy question phrasing, remove punctuation."""
    t = text.lower().strip()
    t = re.sub(r"^(what|who|where|when)\s+(is|are|was|were|did)\s+(a\s+|an\s+|the\s+)?", "", t)
    t = re.sub(r"[^\w\s]", "", t)
    return " ".join(t.split())


def _answers_match(user: str, correct: str) -> bool:
    u = _normalize_answer(user)
    c = _normalize_answer(correct)
    if not u or not c:
        return False
    return u == c or c in u or u in c


def _parse_duration(text: str) -> Optional[int]:
    """Parse '30m', '1h', '1h30m', '90s' etc. → total seconds. Returns None if invalid."""
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", text.strip().lower())
    if not m or not any(m.groups()):
        return None
    total = int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)
    return total if total > 0 else None


def _fmt_duration(seconds: int) -> str:
    h, rem = divmod(int(seconds), 3600)
    mi, s = divmod(rem, 60)
    if h:
        return f"{h}h {mi}m" if mi else f"{h}h"
    if mi:
        return f"{mi}m {s}s" if s else f"{mi}m"
    return f"{s}s"


# ── Data Classes ───────────────────────────────────────────────────────────────

@dataclass
class JeffradyClue:
    question: str
    answer: str
    value: int
    category: str
    difficulty: str
    used: bool = False
    is_daily_double: bool = False


@dataclass
class JeffradyPlayer:
    user_id: int
    display_name: str
    score: int = 0


# ── Session ────────────────────────────────────────────────────────────────────

class JephState(Enum):
    LOBBY         = "lobby"
    BOARD         = "board"
    BUZZING       = "buzzing"
    DAILY_DOUBLE  = "daily_double"
    FINAL_WAGER   = "final_wager"
    FINAL_ANSWER  = "final_answer"
    ENDED         = "ended"


class JeffradySession:
    """All mutable state for one in-progress game."""

    def __init__(self, guild_id: int, channel_id: int, host_id: int, scheduled_at: float):
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.host_id = host_id
        self.state = JephState.LOBBY
        self.players: dict[int, JeffradyPlayer] = {}
        self.categories: list[str] = []
        # board[cat_idx][val_idx (0=cheapest, 4=most expensive)]
        self.board: list[list[JeffradyClue]] = []
        self.current_picker_id: Optional[int] = None
        self.active_clue: Optional[JeffradyClue] = None
        self.active_cat_idx: int = -1
        self.active_val_idx: int = -1
        self.buzzed_user_id: Optional[int] = None
        self.buzzed_this_clue: set[int] = set()
        self.final_clue: Optional[JeffradyClue] = None
        self.final_wagers: dict[int, int] = {}
        self.final_answers: dict[int, str] = {}
        self.daily_double_wager: Optional[int] = None  # None = not yet wagered
        self.lobby_message: Optional[discord.Message] = None
        self.board_message: Optional[discord.Message] = None
        self.clue_message: Optional[discord.Message] = None
        self.scheduled_at = scheduled_at
        self._lock = asyncio.Lock()
        self._phase_task: Optional[asyncio.Task] = None

    def add_player(self, user: discord.Member) -> bool:
        if user.id in self.players:
            return False
        if len(self.players) >= JEFFPRADY_MAX_PLAYERS:
            return False
        self.players[user.id] = JeffradyPlayer(user_id=user.id, display_name=user.display_name)
        return True

    def clues_remaining(self) -> int:
        return sum(1 for col in self.board for clue in col if not clue.used)

    def scoreboard_text(self, *, mark_picker: bool = False) -> str:
        if not self.players:
            return "*(no players)*"
        ranked = sorted(self.players.values(), key=lambda p: p.score, reverse=True)
        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, p in enumerate(ranked):
            prefix = medals[i] if i < 3 else f"{i + 1}."
            picker = " 🎯" if mark_picker and p.user_id == self.current_picker_id else ""
            lines.append(f"{prefix} **{p.display_name}**{picker}: ${p.score:,}")
        return "\n".join(lines)


# ── Modals ─────────────────────────────────────────────────────────────────────

class _AnswerModal(discord.ui.Modal, title="Your Answer"):
    answer = discord.ui.TextInput(
        label="Type your answer",
        placeholder="What is Paris?  (or just: Paris)",
        max_length=200,
        required=True,
    )

    def __init__(self, session: JeffradySession, cog: "Jeffprady", clue: JeffradyClue):
        super().__init__()
        self._session = session
        self._cog = cog
        self._clue = clue

    async def on_submit(self, interaction: discord.Interaction):
        await safe_defer_interaction(interaction)
        await self._cog._process_answer(interaction, self._session, self._clue, str(self.answer.value))

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        logger.exception("Jeffprady _AnswerModal error")


class _WagerModal(discord.ui.Modal, title="Final Jeffprady Wager"):
    wager = discord.ui.TextInput(
        label="How much do you wager?",
        placeholder="0 to your current score",
        max_length=10,
        required=True,
    )

    def __init__(self, session: JeffradySession, cog: "Jeffprady", player: JeffradyPlayer):
        super().__init__()
        self._session = session
        self._cog = cog
        self._player = player

    async def on_submit(self, interaction: discord.Interaction):
        await safe_defer_interaction(interaction)
        try:
            amount = int(str(self.wager.value).strip().replace(",", "").replace("$", ""))
        except ValueError:
            await safe_send_interaction_message(
                interaction,
                embed=discord.Embed(description="❌ Please enter a valid number.", colour=discord.Colour.red()),
                ephemeral=True,
            )
            return
        max_wager = max(self._player.score, 0)
        amount = max(0, min(amount, max_wager))
        self._player.final_wager = amount
        self._session.final_wagers[self._player.user_id] = amount
        await safe_send_interaction_message(
            interaction,
            embed=discord.Embed(
                title="✅ Wager locked!",
                description=f"You wagered **${amount:,}**. Stand by for the final question...",
                colour=discord.Colour.green(),
            ),
            ephemeral=True,
        )
        await self._cog._check_wagers_complete(self._session)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        logger.exception("Jeffprady _WagerModal error")


class _FinalAnswerModal(discord.ui.Modal, title="Final Jeffprady Answer"):
    answer = discord.ui.TextInput(
        label="Your final answer",
        placeholder="What is Paris?  (or just: Paris)",
        max_length=200,
        required=True,
    )

    def __init__(self, session: JeffradySession, cog: "Jeffprady", player: JeffradyPlayer):
        super().__init__()
        self._session = session
        self._cog = cog
        self._player = player

    async def on_submit(self, interaction: discord.Interaction):
        await safe_defer_interaction(interaction)
        pid = self._player.user_id
        if pid in self._session.final_answers:
            await safe_send_interaction_message(
                interaction,
                embed=discord.Embed(description="✅ You already submitted!", colour=discord.Colour.green()),
                ephemeral=True,
            )
            return
        self._session.final_answers[pid] = str(self.answer.value)
        await safe_send_interaction_message(
            interaction,
            embed=discord.Embed(
                title="✅ Answer locked!",
                description="Your answer is recorded. Waiting for everyone else...",
                colour=discord.Colour.green(),
            ),
            ephemeral=True,
        )
        await self._cog._check_final_answers_complete(self._session)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        logger.exception("Jeffprady _FinalAnswerModal error")


class _DailyDoubleWagerModal(discord.ui.Modal, title="🎰 Daily Double — Place Your Wager"):
    wager = discord.ui.TextInput(
        label="How much do you wager?",
        placeholder="$0 to your max eligible amount",
        max_length=10,
        required=True,
    )

    def __init__(self, session: JeffradySession, cog: "Jeffprady", player: "JeffradyPlayer", max_wager: int):
        super().__init__()
        self._session = session
        self._cog = cog
        self._player = player
        self._max_wager = max_wager
        self.wager.placeholder = f"$0 – ${max_wager:,}"

    async def on_submit(self, interaction: discord.Interaction):
        await safe_defer_interaction(interaction)
        if self._session.daily_double_wager is not None:
            await safe_send_interaction_message(
                interaction,
                embed=discord.Embed(description="✅ Wager already locked in!", colour=discord.Colour.green()),
                ephemeral=True,
            )
            return
        try:
            amount = int(str(self.wager.value).strip().replace(",", "").replace("$", ""))
        except ValueError:
            await safe_send_interaction_message(
                interaction,
                embed=discord.Embed(description="❌ Please enter a valid number.", colour=discord.Colour.red()),
                ephemeral=True,
            )
            return
        amount = max(0, min(amount, self._max_wager))
        self._session.daily_double_wager = amount
        # Cancel wager timer
        if self._session._phase_task and not self._session._phase_task.done():
            self._session._phase_task.cancel()
        await safe_send_interaction_message(
            interaction,
            embed=discord.Embed(
                title="✅ Wager locked!",
                description=f"You wagered **${amount:,}**. Get ready for the clue!",
                colour=discord.Colour.green(),
            ),
            ephemeral=True,
        )
        await self._cog._show_daily_double_question(self._session)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        logger.exception("Jeffprady _DailyDoubleWagerModal error")


# ── Views ──────────────────────────────────────────────────────────────────────

class _JoinButton(discord.ui.Button):
    def __init__(self, session: JeffradySession, cog: "Jeffprady"):
        super().__init__(label="Join Jeffprady!", style=discord.ButtonStyle.success, emoji="🎮")
        self._s = session
        self._c = cog

    async def callback(self, interaction: discord.Interaction):
        if self._s.state != JephState.LOBBY:
            await interaction.response.send_message(
                embed=discord.Embed(description="❌ The lobby is no longer open.", colour=discord.Colour.red()),
                ephemeral=True,
            )
            return
        added = self._s.add_player(interaction.user)
        if not added:
            msg = "✅ You're already in!" if interaction.user.id in self._s.players else "❌ Lobby is full!"
            await interaction.response.send_message(
                embed=discord.Embed(description=msg, colour=discord.Colour.orange()), ephemeral=True
            )
            return
        await interaction.response.send_message(
            embed=discord.Embed(
                title="🎉 You're in!",
                description=f"**{len(self._s.players)}** player(s) in the lobby so far.",
                colour=discord.Colour.green(),
            ),
            ephemeral=True,
        )
        await self._c._update_lobby_embed(self._s)


class JeffradyLobbyView(discord.ui.View):
    def __init__(self, session: JeffradySession, cog: "Jeffprady"):
        super().__init__(timeout=None)
        self.add_item(_JoinButton(session, cog))


class _BoardButton(discord.ui.Button):
    def __init__(self, session: JeffradySession, cog: "Jeffprady", cat_idx: int, val_idx: int, used: bool):
        abbrev = (session.categories[cat_idx][:4].upper() if session.categories else f"C{cat_idx}")
        value = JEFFPRADY_CLUE_VALUES[val_idx]
        label = "  ✓  " if used else f"{abbrev} ${value}"
        super().__init__(
            label=label,
            style=discord.ButtonStyle.secondary if used else discord.ButtonStyle.primary,
            disabled=used,
            row=val_idx,
            custom_id=f"jp_b_{cat_idx}_{val_idx}",
        )
        self._s = session
        self._c = cog
        self._cat = cat_idx
        self._val = val_idx

    async def callback(self, interaction: discord.Interaction):
        await safe_defer_interaction(interaction)
        async with self._s._lock:
            if self._s.state != JephState.BOARD:
                await safe_send_interaction_message(
                    interaction,
                    embed=discord.Embed(description="⚠️ Can't select a clue right now.", colour=discord.Colour.orange()),
                    ephemeral=True,
                )
                return
            if interaction.user.id != self._s.current_picker_id:
                picker = self._s.players.get(self._s.current_picker_id)
                name = picker.display_name if picker else "Someone"
                await safe_send_interaction_message(
                    interaction,
                    embed=discord.Embed(description=f"🚫 It's **{name}**'s turn to pick!", colour=discord.Colour.orange()),
                    ephemeral=True,
                )
                return
            clue = self._s.board[self._cat][self._val]
            if clue.used:
                await safe_send_interaction_message(
                    interaction,
                    embed=discord.Embed(description="⚠️ That clue was already used!", colour=discord.Colour.orange()),
                    ephemeral=True,
                )
                return
            clue.used = True
            self._s.active_clue = clue
            self._s.active_cat_idx = self._cat
            self._s.active_val_idx = self._val
            self._s.daily_double_wager = None
            is_dd = clue.is_daily_double
            if is_dd:
                self._s.state = JephState.DAILY_DOUBLE
                self._s.buzzed_user_id = interaction.user.id  # picker is the sole answerer
                self._s.buzzed_this_clue = {interaction.user.id}
            else:
                self._s.state = JephState.BUZZING
                self._s.buzzed_user_id = None
                self._s.buzzed_this_clue = set()
        if is_dd:
            await self._c._show_daily_double(self._s, interaction.user)
        else:
            await self._c._show_clue(self._s)


class JeffradyBoardView(discord.ui.View):
    def __init__(self, session: JeffradySession, cog: "Jeffprady"):
        super().__init__(timeout=None)
        if not session.board:
            return
        for val_idx in range(5):
            for cat_idx in range(JEFFPRADY_NUM_CATEGORIES):
                self.add_item(_BoardButton(session, cog, cat_idx, val_idx, session.board[cat_idx][val_idx].used))


class _BuzzButton(discord.ui.Button):
    def __init__(self, session: JeffradySession, cog: "Jeffprady"):
        super().__init__(label="🔔  Buzz In!", style=discord.ButtonStyle.danger, custom_id="jp_buzz")
        self._s = session
        self._c = cog

    async def callback(self, interaction: discord.Interaction):
        # Check eligibility under lock before opening modal
        async with self._s._lock:
            if self._s.state != JephState.BUZZING:
                await interaction.response.send_message(
                    embed=discord.Embed(description="⏰ Buzz window is closed.", colour=discord.Colour.orange()),
                    ephemeral=True,
                )
                return
            if interaction.user.id not in self._s.players:
                await interaction.response.send_message(
                    embed=discord.Embed(description="❌ You're not in this game!", colour=discord.Colour.red()),
                    ephemeral=True,
                )
                return
            if interaction.user.id in self._s.buzzed_this_clue:
                await interaction.response.send_message(
                    embed=discord.Embed(description="⚠️ You already had a turn on this clue!", colour=discord.Colour.orange()),
                    ephemeral=True,
                )
                return
            if self._s.buzzed_user_id is not None:
                await interaction.response.send_message(
                    embed=discord.Embed(description="⚡ Someone else buzzed first!", colour=discord.Colour.orange()),
                    ephemeral=True,
                )
                return
            self._s.buzzed_user_id = interaction.user.id
            self._s.buzzed_this_clue.add(interaction.user.id)

        # Cancel buzz timer
        if self._s._phase_task and not self._s._phase_task.done():
            self._s._phase_task.cancel()

        # Respond with modal — must be direct response (cannot defer first)
        clue = self._s.active_clue
        await interaction.response.send_modal(_AnswerModal(self._s, self._c, clue))

        # Update clue embed to show who buzzed
        await self._c._show_answering(self._s, interaction.user)

        # Start answer timeout
        self._s._phase_task = asyncio.create_task(
            self._c._answer_timeout(self._s, interaction.user.id)
        )


class JeffradyBuzzView(discord.ui.View):
    def __init__(self, session: JeffradySession, cog: "Jeffprady"):
        super().__init__(timeout=None)
        self.add_item(_BuzzButton(session, cog))


class _AnswerButton(discord.ui.Button):
    """Persistent button shown after buzz-in. Re-opens the answer modal if dismissed."""
    def __init__(self, session: JeffradySession, cog: "Jeffprady"):
        super().__init__(label="✏️ Answer", style=discord.ButtonStyle.success, custom_id="jp_answer")
        self._s = session
        self._c = cog

    async def callback(self, interaction: discord.Interaction):
        if self._s.state not in (JephState.BUZZING, JephState.DAILY_DOUBLE):
            await interaction.response.send_message(
                embed=discord.Embed(description="⏰ Answer window is closed.", colour=discord.Colour.orange()),
                ephemeral=True,
            )
            return
        if self._s.buzzed_user_id != interaction.user.id:
            await interaction.response.send_message(
                embed=discord.Embed(description="⚡ It's not your turn to answer!", colour=discord.Colour.orange()),
                ephemeral=True,
            )
            return
        clue = self._s.active_clue
        await interaction.response.send_modal(_AnswerModal(self._s, self._c, clue))


class JeffradyAnswerView(discord.ui.View):
    def __init__(self, session: JeffradySession, cog: "Jeffprady"):
        super().__init__(timeout=None)
        self.add_item(_AnswerButton(session, cog))


class _DailyDoubleWagerButton(discord.ui.Button):
    def __init__(self, session: JeffradySession, cog: "Jeffprady", player: "JeffradyPlayer", max_wager: int):
        super().__init__(label="💰 Place Wager", style=discord.ButtonStyle.primary, custom_id="jp_dd_wager")
        self._s = session
        self._c = cog
        self._player = player
        self._max_wager = max_wager

    async def callback(self, interaction: discord.Interaction):
        if self._s.state != JephState.DAILY_DOUBLE:
            await interaction.response.send_message(
                embed=discord.Embed(description="⚠️ Wagering is closed.", colour=discord.Colour.orange()),
                ephemeral=True,
            )
            return
        if interaction.user.id != self._s.buzzed_user_id:
            await interaction.response.send_message(
                embed=discord.Embed(description="🎰 Only the clue picker wagers on a Daily Double!", colour=discord.Colour.orange()),
                ephemeral=True,
            )
            return
        if self._s.daily_double_wager is not None:
            await interaction.response.send_message(
                embed=discord.Embed(description="✅ You already locked in your wager!", colour=discord.Colour.green()),
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(_DailyDoubleWagerModal(self._s, self._c, self._player, self._max_wager))


class JeffradyDailyDoubleView(discord.ui.View):
    def __init__(self, session: JeffradySession, cog: "Jeffprady", player: "JeffradyPlayer", max_wager: int):
        super().__init__(timeout=None)
        self.add_item(_DailyDoubleWagerButton(session, cog, player, max_wager))


class _WagerButton(discord.ui.Button):
    def __init__(self, session: JeffradySession, cog: "Jeffprady"):
        super().__init__(label="💰 Place Wager", style=discord.ButtonStyle.primary, custom_id="jp_wager")
        self._s = session
        self._c = cog

    async def callback(self, interaction: discord.Interaction):
        if self._s.state != JephState.FINAL_WAGER:
            await interaction.response.send_message(
                embed=discord.Embed(description="⚠️ Wagering is closed.", colour=discord.Colour.orange()),
                ephemeral=True,
            )
            return
        player = self._s.players.get(interaction.user.id)
        if player is None:
            await interaction.response.send_message(
                embed=discord.Embed(description="❌ You're not in this game!", colour=discord.Colour.red()),
                ephemeral=True,
            )
            return
        if interaction.user.id in self._s.final_wagers:
            await interaction.response.send_message(
                embed=discord.Embed(
                    description=f"✅ You already wagered **${self._s.final_wagers[interaction.user.id]:,}**!",
                    colour=discord.Colour.green(),
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(_WagerModal(self._s, self._c, player))


class JeffradyFinalWagerView(discord.ui.View):
    def __init__(self, session: JeffradySession, cog: "Jeffprady"):
        super().__init__(timeout=None)
        self.add_item(_WagerButton(session, cog))


class _FinalAnswerButton(discord.ui.Button):
    def __init__(self, session: JeffradySession, cog: "Jeffprady"):
        super().__init__(label="✏️ Submit Answer", style=discord.ButtonStyle.primary, custom_id="jp_final_ans")
        self._s = session
        self._c = cog

    async def callback(self, interaction: discord.Interaction):
        if self._s.state != JephState.FINAL_ANSWER:
            await interaction.response.send_message(
                embed=discord.Embed(description="⚠️ Answering is closed.", colour=discord.Colour.orange()),
                ephemeral=True,
            )
            return
        player = self._s.players.get(interaction.user.id)
        if player is None:
            await interaction.response.send_message(
                embed=discord.Embed(description="❌ You're not in this game!", colour=discord.Colour.red()),
                ephemeral=True,
            )
            return
        if interaction.user.id in self._s.final_answers:
            await interaction.response.send_message(
                embed=discord.Embed(description="✅ You already submitted your answer!", colour=discord.Colour.green()),
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(_FinalAnswerModal(self._s, self._c, player))


class JeffradyFinalAnswerView(discord.ui.View):
    def __init__(self, session: JeffradySession, cog: "Jeffprady"):
        super().__init__(timeout=None)
        self.add_item(_FinalAnswerButton(session, cog))


# ── Cog ────────────────────────────────────────────────────────────────────────

class Jeffprady(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._sessions: dict[int, JeffradySession] = {}

    @property
    def lb(self):
        return self.bot.get_cog("Leaderboard")

    @commands.Cog.listener()
    async def on_ready(self):
        if self.bot.get_cog("Leaderboard") is None:
            logger.error("Jeffprady requires Leaderboard cog but it is not loaded.")

    # ── Commands ──────────────────────────────────────────────────────────────

    @commands.group(name="jeffprady", aliases=["jp", "jeph", "jeopardy", "jpd"], invoke_without_command=True)
    async def jeffprady_group(self, ctx: commands.Context):
        """Jeffprady — Jeopardy-style multiplayer with real Bucks stakes!"""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        p = ctx.clean_prefix
        session = self._sessions.get(ctx.guild.id)
        if session is None:
            embed = discord.Embed(
                title="🎮 Jeffprady!",
                description=(
                    "No game is currently scheduled.\n\n"
                    f"**`{p}jeffprady schedule <time>`** — Schedule a game (e.g. `30m`, `1h`, `1h30m`)\n"
                    f"**`{p}jeffprady join`** — Join an open lobby\n"
                    f"**`{p}jeffprady start`** — Force-start now *(host/admin)*\n"
                    f"**`{p}jeffprady cancel`** — Cancel *(host/admin)*\n"
                    f"**`{p}jeffprady scores`** — Show in-game scores\n\n"
                    "It's the show where the questions are hard and the Bucks are real!"
                ),
                colour=discord.Colour.blurple(),
            )
            return await ctx.send(embed=embed)
        await ctx.send(embed=self._build_status_embed(session, p))

    @jeffprady_group.command(name="schedule")
    async def jeffprady_schedule(self, ctx: commands.Context, *, time_str: str):
        """Schedule a Jeffprady game. E.g.: !jeffprady schedule 30m"""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, JEFFPRADY_GAME_KEY):
            return
        if ctx.guild.id in self._sessions:
            return await ctx.send(embed=discord.Embed(
                title="⚠️ Already Scheduled",
                description=f"A Jeffprady game is already active. Cancel it first with `{ctx.clean_prefix}jeffprady cancel`.",
                colour=discord.Colour.orange(),
            ))
        duration = _parse_duration(time_str)
        if not duration or duration < 60:
            return await ctx.send(embed=discord.Embed(
                title="❌ Invalid Time",
                description="Minimum schedule time is 1 minute. Examples: `30m`, `1h`, `1h30m`",
                colour=discord.Colour.red(),
            ))
        if duration > 86400:
            return await ctx.send(embed=discord.Embed(
                description="❌ Maximum schedule time is 24 hours.", colour=discord.Colour.red()
            ))

        session = JeffradySession(ctx.guild.id, ctx.channel.id, ctx.author.id, time.time() + duration)
        self._sessions[ctx.guild.id] = session
        session.add_player(ctx.author)

        view = JeffradyLobbyView(session, self)
        embed = self._build_lobby_embed(session)
        msg = await ctx.send(embed=embed, view=view)
        session.lobby_message = msg
        session._phase_task = asyncio.create_task(self._lobby_countdown(session, duration))

    @jeffprady_group.command(name="join")
    async def jeffprady_join(self, ctx: commands.Context):
        """Join the current Jeffprady lobby."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        session = self._sessions.get(ctx.guild.id)
        if session is None or session.state != JephState.LOBBY:
            return await ctx.send(embed=discord.Embed(
                description="❌ No open Jeffprady lobby right now.", colour=discord.Colour.red()
            ))
        added = session.add_player(ctx.author)
        if not added:
            msg = "✅ You're already in!" if ctx.author.id in session.players else "❌ Lobby is full!"
            return await ctx.send(embed=discord.Embed(description=msg, colour=discord.Colour.orange()))
        await ctx.send(embed=discord.Embed(
            description=f"🎉 Joined! **{len(session.players)}** player(s) in lobby.",
            colour=discord.Colour.green(),
        ))
        await self._update_lobby_embed(session)

    @jeffprady_group.command(name="start")
    async def jeffprady_start(self, ctx: commands.Context):
        """Force-start the Jeffprady game now (host/admin only)."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        session = self._sessions.get(ctx.guild.id)
        if session is None:
            return await ctx.send(embed=discord.Embed(
                description="❌ No Jeffprady game scheduled.", colour=discord.Colour.red()
            ))
        if session.state != JephState.LOBBY:
            return await ctx.send(embed=discord.Embed(
                description="⚠️ Game is already in progress.", colour=discord.Colour.orange()
            ))
        perms = getattr(ctx.author, "guild_permissions", None)
        if ctx.author.id != session.host_id and not (perms and perms.administrator):
            return await ctx.send(embed=discord.Embed(
                description="❌ Only the host or an admin can force-start.", colour=discord.Colour.red()
            ))
        if session._phase_task and not session._phase_task.done():
            session._phase_task.cancel()
        asyncio.create_task(self._start_game(session))

    @jeffprady_group.command(name="cancel")
    async def jeffprady_cancel(self, ctx: commands.Context):
        """Cancel the current Jeffprady game (host/admin only)."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        session = self._sessions.get(ctx.guild.id)
        if session is None:
            return await ctx.send(embed=discord.Embed(
                description="❌ No Jeffprady game is active.", colour=discord.Colour.red()
            ))
        perms = getattr(ctx.author, "guild_permissions", None)
        if ctx.author.id != session.host_id and not (perms and perms.administrator):
            return await ctx.send(embed=discord.Embed(
                description="❌ Only the host or an admin can cancel.", colour=discord.Colour.red()
            ))
        await self._cancel_session(ctx.guild.id)
        await ctx.send(embed=discord.Embed(
            title="❌ Jeffprady Cancelled", description="Game cancelled.", colour=discord.Colour.red()
        ))

    @jeffprady_group.command(name="scores")
    async def jeffprady_scores(self, ctx: commands.Context):
        """Show current in-game Jeffprady scores."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        session = self._sessions.get(ctx.guild.id)
        if session is None or session.state in (JephState.LOBBY, JephState.ENDED):
            return await ctx.send(embed=discord.Embed(
                description="❌ No active Jeffprady game.", colour=discord.Colour.orange()
            ))
        embed = discord.Embed(
            title="📊 Jeffprady Scores",
            description=session.scoreboard_text(mark_picker=True),
            colour=discord.Colour.blurple(),
        )
        embed.set_footer(text=f"Clues remaining: {session.clues_remaining()}")
        await ctx.send(embed=embed)

    # ── Embed Builders ────────────────────────────────────────────────────────

    def _build_lobby_embed(self, session: JeffradySession) -> discord.Embed:
        remaining = max(0, session.scheduled_at - time.time())
        players_text = "\n".join(f"• {p.display_name}" for p in session.players.values()) or "*(none yet)*"
        embed = discord.Embed(
            title="🎮 JEFFPRADY! — Lobby Open",
            description=(
                f"**Jeff** is warming up the buzzers!\n"
                f"⏰ Starting in: **{_fmt_duration(int(remaining))}**\n"
                f"👥 Need: **{JEFFPRADY_MIN_PLAYERS}–{JEFFPRADY_MAX_PLAYERS}** players\n\n"
                f"**How it works:**\n"
                f"• 5 categories × 5 clue values ($200–$1000)\n"
                f"• Buzz in to answer — written answers, no multiple choice!\n"
                f"• Wrong answers cost you; correct answers make you the next picker\n"
                f"• Final Jeffprady wager caps off the game\n"
                f"• Top finishers earn real Bucks + placement bonuses\n\n"
                f"**Players ({len(session.players)}/{JEFFPRADY_MAX_PLAYERS}):**\n{players_text}"
            ),
            colour=discord.Colour.blurple(),
        )
        embed.set_footer(text="Click 'Join Jeffprady!' to enter the lobby!")
        return embed

    def _build_board_embed(self, session: JeffradySession) -> discord.Embed:
        picker = session.players.get(session.current_picker_id)
        picker_name = picker.display_name if picker else "Unknown"
        category_lines = []
        for cat_idx, cat_name in enumerate(session.categories):
            clues = session.board[cat_idx]
            vals = "  ".join(
                f"~~${c.value}~~" if c.used else f"**${c.value}**" for c in clues
            )
            category_lines.append(f"**{cat_name[:22]}:** {vals}")
        embed = discord.Embed(
            title="📺 JEFFPRADY! — Select a Clue",
            description=(
                f"🎯 **{picker_name}**'s turn to pick a clue!\n"
                f"Clues remaining: **{session.clues_remaining()}/25**\n\n"
                + "\n".join(category_lines)
            ),
            colour=discord.Colour.blurple(),
        )
        embed.add_field(name="Scores", value=session.scoreboard_text(), inline=False)
        embed.set_footer(text="Click a button below to select your clue! (rows = value tiers, columns = categories)")
        return embed

    def _build_status_embed(self, session: JeffradySession, prefix: str = "!") -> discord.Embed:
        labels = {
            JephState.LOBBY:         "🟡 Lobby Open",
            JephState.BOARD:         "🟢 In Progress",
            JephState.BUZZING:       "⚡ Buzz Phase",
            JephState.DAILY_DOUBLE:  "🎰 Daily Double!",
            JephState.FINAL_WAGER:   "🌟 Final — Wagering",
            JephState.FINAL_ANSWER:  "🌟 Final — Answering",
            JephState.ENDED:         "🔴 Ended",
        }
        embed = discord.Embed(
            title=f"🎮 Jeffprady — {labels.get(session.state, 'Unknown')}",
            colour=discord.Colour.blurple(),
        )
        if session.state == JephState.LOBBY:
            remaining = max(0, session.scheduled_at - time.time())
            embed.description = (
                f"Starts in: **{_fmt_duration(int(remaining))}**\n"
                f"Players: **{len(session.players)}**\n"
                f"Join: `{prefix}jeffprady join`"
            )
        else:
            embed.description = session.scoreboard_text()
            if session.state == JephState.BOARD:
                embed.set_footer(text=f"Clues remaining: {session.clues_remaining()}")
        return embed

    # ── Game Flow ─────────────────────────────────────────────────────────────

    async def _cancel_session(self, guild_id: int):
        session = self._sessions.pop(guild_id, None)
        if session is None:
            return
        if session._phase_task and not session._phase_task.done():
            session._phase_task.cancel()
        session.state = JephState.ENDED

    async def _update_lobby_embed(self, session: JeffradySession):
        if session.lobby_message is None:
            return
        try:
            await session.lobby_message.edit(embed=self._build_lobby_embed(session))
        except discord.HTTPException:
            pass

    async def _lobby_countdown(self, session: JeffradySession, duration: float):
        """Update lobby embed periodically, then auto-start."""
        elapsed = 0.0
        try:
            while elapsed < duration:
                wait = min(JEFFPRADY_LOBBY_UPDATE_INTERVAL, duration - elapsed)
                await asyncio.sleep(wait)
                elapsed += wait
                if session.state != JephState.LOBBY:
                    return
                await self._update_lobby_embed(session)
        except asyncio.CancelledError:
            return
        await self._start_game(session)

    async def _start_game(self, session: JeffradySession):
        """Validate lobby, fetch board, kick off the game."""
        if session.state != JephState.LOBBY:
            return
        channel = self.bot.get_channel(session.channel_id)
        if channel is None:
            self._sessions.pop(session.guild_id, None)
            return

        if len(session.players) < JEFFPRADY_MIN_PLAYERS:
            session.state = JephState.ENDED
            self._sessions.pop(session.guild_id, None)
            if session.lobby_message:
                try:
                    await session.lobby_message.edit(
                        embed=discord.Embed(
                            title="❌ Jeffprady Cancelled",
                            description=f"Not enough players (need {JEFFPRADY_MIN_PLAYERS}). Game cancelled.",
                            colour=discord.Colour.red(),
                        ),
                        view=None,
                    )
                except discord.HTTPException:
                    pass
            return

        # Lock lobby
        if session.lobby_message:
            try:
                await session.lobby_message.edit(
                    embed=discord.Embed(
                        title="🎮 Jeffprady — Starting!",
                        description=(
                            "Loading the board... get ready!\n\n"
                            "Players: " + ", ".join(p.display_name for p in session.players.values())
                        ),
                        colour=discord.Colour.green(),
                    ),
                    view=None,
                )
            except discord.HTTPException:
                pass

        loading_msg = await channel.send(embed=discord.Embed(
            title="⏳ Jeff is loading the board...",
            description="Shuffling categories and pulling clues. Stand by!",
            colour=discord.Colour.blurple(),
        ))

        try:
            await self._fetch_board(session)
        except Exception:
            logger.exception("Jeffprady: failed to fetch board questions")
            try:
                await loading_msg.edit(embed=discord.Embed(
                    title="❌ Failed to load questions",
                    description="The trivia API returned an error. Please try again later.",
                    colour=discord.Colour.red(),
                ))
            except discord.HTTPException:
                pass
            self._sessions.pop(session.guild_id, None)
            return

        try:
            await loading_msg.delete()
        except discord.HTTPException:
            pass

        session.current_picker_id = random.choice(list(session.players.keys()))
        session.state = JephState.BOARD

        picker = session.players[session.current_picker_id]
        await channel.send(embed=discord.Embed(
            title="📺 JEFFPRADY! — Let's Play!",
            description=(
                "Welcome to **Jeffprady**, where the questions are hard and the Bucks are real!\n\n"
                f"🎯 **{picker.display_name}** goes first — select your first clue!\n\n"
                "**Players:** " + " · ".join(p.display_name for p in session.players.values())
            ),
            colour=discord.Colour.gold(),
        ))
        await self._post_board(session, channel)

    async def _opentdb_get(self, http: aiohttp.ClientSession, url: str, timeout: aiohttp.ClientTimeout) -> dict:
        """GET a URL from OpenTDB with retry on 429 / response_code 5 (rate limit)."""
        for attempt in range(4):
            async with http.get(url, timeout=timeout) as resp:
                if resp.status == 429:
                    await asyncio.sleep(6 * (attempt + 1))
                    continue
                if resp.status != 200:
                    raise RuntimeError(f"OpenTDB HTTP {resp.status}")
                data = await resp.json()
            # response_code 5 = rate limited by OpenTDB at the API level
            if data.get("response_code") == 5:
                await asyncio.sleep(6 * (attempt + 1))
                continue
            return data
        raise RuntimeError("OpenTDB rate limit persisted after retries — try again in a minute.")

    async def _fetch_board(self, session: JeffradySession):
        """Fetch 5 questions per category from OpenTDB, plus one final clue."""
        pool = list(_OPENTDB_CATEGORIES)
        random.shuffle(pool)
        chosen = pool[:JEFFPRADY_NUM_CATEGORIES]
        diff_order = {"easy": 0, "medium": 1, "hard": 2}

        board: list[list[JeffradyClue]] = []
        names: list[str] = []

        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession() as http:
            for cat_id, cat_name in chosen:
                url = f"https://opentdb.com/api.php?amount=5&category={cat_id}&type=multiple"
                data = await self._opentdb_get(http, url, timeout)

                results = data.get("results", [])
                if len(results) < 5:
                    # fallback: generic questions
                    fallback = await self._opentdb_get(
                        http, "https://opentdb.com/api.php?amount=5&type=multiple", timeout
                    )
                    results = fallback.get("results", results)

                results = sorted(results[:5], key=lambda q: diff_order.get(q.get("difficulty", "medium"), 1))
                board.append([
                    JeffradyClue(
                        question=html.unescape(q["question"]),
                        answer=html.unescape(q["correct_answer"]),
                        value=JEFFPRADY_CLUE_VALUES[i],
                        category=cat_name,
                        difficulty=q.get("difficulty", "medium"),
                    )
                    for i, q in enumerate(results)
                ])
                names.append(cat_name)
                # Small pause between category requests to stay under OpenTDB rate limit
                await asyncio.sleep(1.5)

            # Final Jeffprady clue (hard)
            fdata = await self._opentdb_get(
                http, "https://opentdb.com/api.php?amount=1&difficulty=hard&type=multiple", timeout
            )
            fq = fdata["results"][0]
            session.final_clue = JeffradyClue(
                question=html.unescape(fq["question"]),
                answer=html.unescape(fq["correct_answer"]),
                value=0,
                category=fq.get("category", "Final"),
                difficulty="hard",
            )

        session.board = board
        session.categories = names

        # Mark 2 random clues as Daily Doubles (hidden until selected, like real Jeopardy)
        all_clues = [(ci, vi) for ci in range(len(board)) for vi in range(len(board[ci]))]
        for ci, vi in random.sample(all_clues, min(2, len(all_clues))):
            board[ci][vi].is_daily_double = True

    async def _post_board(self, session: JeffradySession, channel: discord.abc.Messageable):
        view = JeffradyBoardView(session, self)
        embed = self._build_board_embed(session)
        session.board_message = await channel.send(embed=embed, view=view)

    async def _show_daily_double(self, session: JeffradySession, picker: discord.Member | discord.User):
        """Show the Daily Double wager screen for the picker."""
        channel = self.bot.get_channel(session.channel_id)
        if channel is None:
            return
        clue = session.active_clue
        player = session.players.get(picker.id)
        if clue is None or player is None:
            return

        # Update board to mark cell used
        if session.board_message:
            try:
                await session.board_message.edit(
                    embed=self._build_board_embed(session),
                    view=JeffradyBoardView(session, self),
                )
            except discord.HTTPException:
                pass

        max_wager = max(player.score, clue.value)
        embed = discord.Embed(
            title="🎰 DAILY DOUBLE!",
            description=(
                f"**{picker.display_name}** found a Daily Double in **{clue.category}** — ${clue.value:,}!\n\n"
                f"Current score: **${player.score:,}**\n"
                f"Max wager: **${max_wager:,}**\n\n"
                f"You have **{JEFFPRADY_DD_WAGER_WINDOW}s** to place your wager.\n"
                f"Correct → +wager  |  Wrong → −wager"
            ),
            colour=discord.Colour.gold(),
        )
        embed.set_footer(text="Click 'Place Wager' to set your bet!")
        session.clue_message = await channel.send(
            embed=embed, view=JeffradyDailyDoubleView(session, self, player, max_wager)
        )
        session._phase_task = asyncio.create_task(self._daily_double_wager_timeout(session))

    async def _daily_double_wager_timeout(self, session: JeffradySession):
        """If picker doesn't wager in time, auto-wager $0 and show the question."""
        try:
            await asyncio.sleep(JEFFPRADY_DD_WAGER_WINDOW)
        except asyncio.CancelledError:
            return
        if session.daily_double_wager is not None:
            return  # already wagered via modal
        session.daily_double_wager = 0
        await self._show_daily_double_question(session)

    async def _show_daily_double_question(self, session: JeffradySession):
        """Show the Daily Double clue question after wager is locked in."""
        clue = session.active_clue
        picker_id = session.buzzed_user_id
        if clue is None or picker_id is None:
            return
        player = session.players.get(picker_id)
        wager = session.daily_double_wager or 0

        embed = discord.Embed(
            title=f"🎰 Daily Double — {clue.category}",
            description=(
                f"**{clue.question}**\n\n"
                f"Wager: **${wager:,}** | {JEFFPRADY_ANSWER_WINDOW}s to answer!"
            ),
            colour=discord.Colour.gold(),
        )
        embed.set_footer(text="Click 'Answer' to open the answer box!")
        if session.clue_message:
            try:
                await session.clue_message.edit(embed=embed, view=JeffradyAnswerView(session, self))
            except discord.HTTPException:
                channel = self.bot.get_channel(session.channel_id)
                if channel:
                    session.clue_message = await channel.send(embed=embed, view=JeffradyAnswerView(session, self))
        session._phase_task = asyncio.create_task(self._answer_timeout(session, picker_id))

    async def _show_clue(self, session: JeffradySession):
        """Post clue embed with buzz button; start buzz timer."""
        channel = self.bot.get_channel(session.channel_id)
        if channel is None:
            return
        clue = session.active_clue

        # Update board to reflect the used cell
        if session.board_message:
            try:
                await session.board_message.edit(
                    embed=self._build_board_embed(session),
                    view=JeffradyBoardView(session, self),
                )
            except discord.HTTPException:
                pass

        embed = discord.Embed(
            title=f"📺 {clue.category} — ${clue.value:,}",
            description=f"**{clue.question}**",
            colour=discord.Colour.blurple(),
        )
        embed.set_footer(text=f"🔔 Buzz in within {JEFFPRADY_BUZZ_WINDOW}s! | {clue.difficulty.capitalize()}")
        session.clue_message = await channel.send(embed=embed, view=JeffradyBuzzView(session, self))
        session._phase_task = asyncio.create_task(self._buzz_timeout(session))

    async def _show_answering(self, session: JeffradySession, user: discord.User | discord.Member):
        """Update clue embed to show who buzzed in. Keep answer button visible so
        the player can re-open the modal if they accidentally dismiss it."""
        clue = session.active_clue
        if session.clue_message is None or clue is None:
            return
        try:
            embed = discord.Embed(
                title=f"📺 {clue.category} — ${clue.value:,}",
                description=(
                    f"**{clue.question}**\n\n"
                    f"⚡ **{user.display_name}** buzzed in and is typing...\n"
                    f"⏰ {JEFFPRADY_ANSWER_WINDOW}s to respond"
                ),
                colour=discord.Colour.gold(),
            )
            await session.clue_message.edit(embed=embed, view=JeffradyAnswerView(session, self))
        except discord.HTTPException:
            pass

    # ── Timers ────────────────────────────────────────────────────────────────

    async def _buzz_timeout(self, session: JeffradySession):
        try:
            await asyncio.sleep(JEFFPRADY_BUZZ_WINDOW)
        except asyncio.CancelledError:
            return
        async with session._lock:
            if session.state != JephState.BUZZING or session.buzzed_user_id is not None:
                return
            session.state = JephState.BOARD
        clue = session.active_clue
        if session.clue_message and clue:
            try:
                embed = discord.Embed(
                    title=f"📺 {clue.category} — ${clue.value:,} — No Buzz",
                    description=(
                        f"**{clue.question}**\n\n"
                        f"⏰ Nobody buzzed in time!\n✅ The answer was: **{clue.answer}**"
                    ),
                    colour=discord.Colour.orange(),
                )
                embed.set_footer(text="No penalty. Moving on!")
                await session.clue_message.edit(embed=embed, view=None)
            except discord.HTTPException:
                pass
        await asyncio.sleep(3)
        await self._advance_board(session)

    async def _answer_timeout(self, session: JeffradySession, user_id: int):
        try:
            await asyncio.sleep(JEFFPRADY_ANSWER_WINDOW)
        except asyncio.CancelledError:
            return
        async with session._lock:
            if session.buzzed_user_id != user_id or session.state == JephState.ENDED:
                return
        await self._resolve_answer(session, user_id, None)

    async def _second_chance_timeout(self, session: JeffradySession):
        try:
            await asyncio.sleep(JEFFPRADY_SECOND_CHANCE)
        except asyncio.CancelledError:
            return
        async with session._lock:
            if session.state != JephState.BUZZING or session.buzzed_user_id is not None:
                return
            session.state = JephState.BOARD
        clue = session.active_clue
        if session.clue_message and clue:
            try:
                embed = discord.Embed(
                    title=f"📺 {clue.category} — ${clue.value:,} — No Steal",
                    description=(
                        f"**{clue.question}**\n\n"
                        f"Nobody stepped up during second chance.\n✅ The answer was: **{clue.answer}**"
                    ),
                    colour=discord.Colour.dark_red(),
                )
                await session.clue_message.edit(embed=embed, view=None)
            except discord.HTTPException:
                pass
        await asyncio.sleep(3)
        await self._advance_board(session)

    # ── Answer Processing ─────────────────────────────────────────────────────

    async def _process_answer(
        self,
        interaction: discord.Interaction,
        session: JeffradySession,
        clue: JeffradyClue,
        user_answer: str,
    ):
        """Called from answer modal on_submit."""
        async with session._lock:
            if session.buzzed_user_id != interaction.user.id:
                await safe_send_interaction_message(
                    interaction,
                    embed=discord.Embed(description="⏰ Your answer came in too late!", colour=discord.Colour.orange()),
                    ephemeral=True,
                )
                return
        if session._phase_task and not session._phase_task.done():
            session._phase_task.cancel()
        await self._resolve_answer(session, interaction.user.id, user_answer)

    async def _resolve_answer(self, session: JeffradySession, user_id: int, user_answer: Optional[str]):
        """Apply win/loss for a buzz attempt; decide next step."""
        player = session.players.get(user_id)
        clue = session.active_clue
        if player is None or clue is None:
            return

        is_correct = user_answer is not None and _answers_match(user_answer, clue.answer)
        is_dd = clue.is_daily_double
        # Daily double uses the wagered amount; normal clue uses face value
        score_delta = (session.daily_double_wager or 0) if is_dd else clue.value

        # Apply score change under lock; decide if second-chance opens
        has_second_chance = False
        async with session._lock:
            if session.state == JephState.ENDED:
                return
            if is_correct:
                player.score += score_delta
                session.current_picker_id = user_id
                session.buzzed_user_id = None
                session.state = JephState.BOARD
            else:
                player.score -= score_delta
                session.buzzed_user_id = None
                if is_dd:
                    # No second-chance on daily doubles — only picker answers
                    has_second_chance = False
                    session.state = JephState.BOARD
                else:
                    remaining = [pid for pid in session.players if pid not in session.buzzed_this_clue]
                    has_second_chance = bool(remaining)
                    if not has_second_chance:
                        session.state = JephState.BOARD
            session.daily_double_wager = None  # reset for next clue

        # Build result description
        dd_prefix = "🎰 **Daily Double!** " if is_dd else ""
        if user_answer is None:
            result_line = f"⏰ **{player.display_name}** ran out of time!"
        elif is_correct:
            result_line = f"✅ **{player.display_name}** answered: *{user_answer}*"
        else:
            result_line = f"❌ **{player.display_name}** answered: *{user_answer}*"

        score_line = f"💰 **{player.display_name}** now has **${player.score:,}**"

        if is_correct:
            embed = discord.Embed(
                title=f"✅ {dd_prefix}Correct! +${score_delta:,}",
                description=(
                    f"{result_line}\n"
                    f"The answer: **{clue.answer}**\n\n"
                    f"{score_line}\n🎯 **{player.display_name}** picks next!"
                ),
                colour=discord.Colour.green(),
            )
            if session.clue_message:
                try:
                    await session.clue_message.edit(embed=embed, view=None)
                except discord.HTTPException:
                    pass
            await asyncio.sleep(4)
            await self._advance_board(session)

        elif has_second_chance:
            embed = discord.Embed(
                title=f"❌ Wrong! −${score_delta:,}",
                description=(
                    f"{result_line}\n{score_line}\n\n"
                    f"⚡ **{JEFFPRADY_SECOND_CHANCE}s** second-chance buzz for everyone else!"
                ),
                colour=discord.Colour.red(),
            )
            if session.clue_message:
                try:
                    await session.clue_message.edit(embed=embed, view=JeffradyBuzzView(session, self))
                except discord.HTTPException:
                    pass
            session._phase_task = asyncio.create_task(self._second_chance_timeout(session))

        else:
            embed = discord.Embed(
                title=f"❌ {dd_prefix}Wrong! −${score_delta:,}",
                description=(
                    f"{result_line}\n{score_line}\n"
                    f"The answer: **{clue.answer}**"
                ),
                colour=discord.Colour.red(),
            )
            if session.clue_message:
                try:
                    await session.clue_message.edit(embed=embed, view=None)
                except discord.HTTPException:
                    pass
            await asyncio.sleep(3)
            await self._advance_board(session)

    async def _advance_board(self, session: JeffradySession):
        """After each clue resolution: refresh board or trigger Final Jeffprady."""
        if session.state == JephState.ENDED:
            return
        if session.clues_remaining() == 0:
            await self._start_final(session)
        elif session.board_message:
            try:
                await session.board_message.edit(
                    embed=self._build_board_embed(session),
                    view=JeffradyBoardView(session, self),
                )
            except discord.HTTPException:
                pass

    # ── Final Jeffprady ───────────────────────────────────────────────────────

    async def _start_final(self, session: JeffradySession):
        channel = self.bot.get_channel(session.channel_id)
        if channel is None:
            return
        async with session._lock:
            session.state = JephState.FINAL_WAGER
            session.final_wagers.clear()
            session.final_answers.clear()

        embed = discord.Embed(
            title="🌟 FINAL JEFFPRADY!",
            description=(
                "The board is cleared — it's time for **Final Jeffprady!**\n\n"
                f"You have **{JEFFPRADY_FINAL_WAGER_WINDOW}s** to place your wager.\n"
                "Bet any portion of your current score.\n"
                "Correct → win your wager. Wrong → lose it!\n\n"
                "**Current Scores:**\n" + session.scoreboard_text()
            ),
            colour=discord.Colour.gold(),
        )
        embed.set_footer(text="Click 'Place Wager' to submit your bet!")
        session.clue_message = await channel.send(embed=embed, view=JeffradyFinalWagerView(session, self))
        session._phase_task = asyncio.create_task(self._wager_timeout(session))

    async def _wager_timeout(self, session: JeffradySession):
        try:
            await asyncio.sleep(JEFFPRADY_FINAL_WAGER_WINDOW)
        except asyncio.CancelledError:
            return
        await self._start_final_answer(session)

    async def _check_wagers_complete(self, session: JeffradySession):
        if session.state != JephState.FINAL_WAGER:
            return
        if all(pid in session.final_wagers for pid in session.players):
            if session._phase_task and not session._phase_task.done():
                session._phase_task.cancel()
            await self._start_final_answer(session)

    async def _start_final_answer(self, session: JeffradySession):
        async with session._lock:
            if session.state != JephState.FINAL_WAGER:
                return
            session.state = JephState.FINAL_ANSWER

        clue = session.final_clue
        channel = self.bot.get_channel(session.channel_id)
        if channel is None or clue is None:
            return

        embed = discord.Embed(
            title=f"🌟 Final Jeffprady — {clue.category}",
            description=(
                f"**{clue.question}**\n\n"
                f"You have **{JEFFPRADY_FINAL_ANSWER_WINDOW}s** to submit your answer!\n"
                f"*(Answer in question form... or don't — Jeff won't judge.)*"
            ),
            colour=discord.Colour.gold(),
        )
        embed.set_footer(text="Click 'Submit Answer' to lock in your response!")
        answer_view = JeffradyFinalAnswerView(session, self)
        if session.clue_message:
            try:
                await session.clue_message.edit(embed=embed, view=answer_view)
            except discord.HTTPException:
                session.clue_message = await channel.send(embed=embed, view=answer_view)
        else:
            session.clue_message = await channel.send(embed=embed, view=answer_view)
        session._phase_task = asyncio.create_task(self._final_answer_timeout(session))

    async def _final_answer_timeout(self, session: JeffradySession):
        try:
            await asyncio.sleep(JEFFPRADY_FINAL_ANSWER_WINDOW)
        except asyncio.CancelledError:
            return
        await self._reveal_final(session)

    async def _check_final_answers_complete(self, session: JeffradySession):
        if session.state != JephState.FINAL_ANSWER:
            return
        if all(pid in session.final_answers for pid in session.players):
            if session._phase_task and not session._phase_task.done():
                session._phase_task.cancel()
            await self._reveal_final(session)

    async def _reveal_final(self, session: JeffradySession):
        async with session._lock:
            if session.state == JephState.ENDED:
                return
            session.state = JephState.ENDED

        clue = session.final_clue
        channel = self.bot.get_channel(session.channel_id)
        if channel is None or clue is None:
            return

        result_lines = [f"✅ Correct answer: **{clue.answer}**\n"]
        for pid, player in session.players.items():
            wager = session.final_wagers.get(pid, 0)
            answer = session.final_answers.get(pid)
            correct = answer is not None and _answers_match(answer, clue.answer)
            if correct:
                player.score += wager
                result_lines.append(
                    f"✅ **{player.display_name}** — *{answer}* (+${wager:,}) → **${player.score:,}**"
                )
            else:
                player.score -= wager
                label = f"*{answer}*" if answer else "*(no answer)*"
                result_lines.append(
                    f"❌ **{player.display_name}** — {label} (−${wager:,}) → **${player.score:,}**"
                )

        reveal_embed = discord.Embed(
            title="🌟 Final Jeffprady — Reveal!",
            description="\n".join(result_lines),
            colour=discord.Colour.gold(),
        )
        if session.clue_message:
            try:
                await session.clue_message.edit(embed=reveal_embed, view=None)
            except discord.HTTPException:
                await channel.send(embed=reveal_embed)
        else:
            await channel.send(embed=reveal_embed)

        await asyncio.sleep(4)
        await self._end_game(session)

    async def _end_game(self, session: JeffradySession):
        """Settle economy: convert in-game scores to real Bucks + placement bonuses."""
        channel = self.bot.get_channel(session.channel_id)
        lb = self.lb
        sorted_players = sorted(session.players.values(), key=lambda p: p.score, reverse=True)
        medals = ["🥇", "🥈", "🥉"]
        result_lines = []

        for rank, player in enumerate(sorted_players, 1):
            medal = medals[rank - 1] if rank <= 3 else f"{rank}."
            placement_bonus = JEFFPRADY_PLACEMENT_BONUS.get(rank, 0)
            total_delta = player.score + placement_bonus

            if lb:
                try:
                    if player.score != 0:
                        res = await lb.server_leaderboard.modify_currency(
                            player.user_id, player.score, allow_negative=True
                        )
                        bal_before = res["previous_balance"]
                        bal_after = res["new_balance"]
                    else:
                        stats = await lb.server_leaderboard.get_user_stats(player.user_id)
                        bal_before = bal_after = stats["currency"]

                    if placement_bonus:
                        bonus_res = await lb.server_leaderboard.modify_currency(
                            player.user_id, placement_bonus
                        )
                        bal_after = bonus_res["new_balance"]

                    await lb.server_leaderboard.record_game_result(
                        player.user_id, JEFFPRADY_GAME_KEY, player.score >= 0
                    )

                    if total_delta != 0:
                        await lb._record_audited_transaction(
                            user_id=player.user_id,
                            user_identity={
                                "username": None,
                                "display_name": player.display_name,
                                "global_name": None,
                                "nickname": None,
                            },
                            game_key=JEFFPRADY_GAME_KEY,
                            amount_delta=total_delta,
                            balance_before=bal_before,
                            balance_after=bal_after,
                            outcome="win" if total_delta >= 0 else "loss",
                        )
                except Exception:
                    logger.exception("Jeffprady: failed to settle economy for %s", player.display_name)

            score_text = f"${player.score:+,}" if player.score else "±$0"
            parts = [score_text]
            if placement_bonus:
                parts.append(f"+${placement_bonus:,} placement bonus")
            result_lines.append(f"{medal} **{player.display_name}**: {' '.join(parts)}")

        final_embed = discord.Embed(
            title="🏆 JEFFPRADY — Final Results!",
            description="\n".join(result_lines),
            colour=discord.Colour.gold(),
        )
        final_embed.set_footer(text="Thanks for playing Jeffprady! See you next time on the show!")
        if channel:
            await channel.send(embed=final_embed)

        self._sessions.pop(session.guild_id, None)


async def setup(bot: commands.Bot):
    await bot.add_cog(Jeffprady(bot))
