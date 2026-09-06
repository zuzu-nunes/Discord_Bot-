"""Xtreme Hold'em Views — multiplayer and single-player poker game modes."""

import asyncio
import logging
import random

import discord

from utils.constants import DEFAULT_PROGRESS_BAR_LENGTH
from utils.embed_helpers import (
    build_status_embed,
    BIG_WIN_THRESHOLD,
    BIG_WIN_MESSAGE,
)
from utils.interaction_helpers import (
    safe_edit_interaction_message,
    safe_send_interaction_message,
    safe_send_interaction_modal,
    safe_defer_interaction,
)

logger = logging.getLogger(__name__)
from utils.ServerLeaderboard import (
    XTREME_HOLDEM_PLAY_MULTIPLIERS,
    XTREME_HOLDEM_BLIND_PAYTABLE,
    XTREME_HOLDEM_TIMEOUT,
    XTREME_HOLDEM_PLAYER_BONUS_PAYTABLE,
    XTREME_HOLDEM_SPADES_PAYTABLE,
    XTREME_HOLDEM_WHEEL_SEGMENTS,
    XTREME_HOLDEM_SPIN_SEGMENTS,
)
from utils.casino_logic.models import TablePlayerState
from utils.casino_logic.cards import format_hand
from utils.casino_logic.poker_hands import evaluate_holdem_hand
from utils.casino_logic.side_bets import (
    evaluate_hole_card_bonus,
    flop_qualifies_for_spin,
    hole_cards_are_pair,
)

# Import HOLDEM_HAND_DISPLAY from casino.py (via lazy loading to avoid circular imports)
HOLDEM_HAND_DISPLAY = None


def _get_holdem_hand_display():
    """Lazy-load HOLDEM_HAND_DISPLAY to avoid circular imports."""
    global HOLDEM_HAND_DISPLAY
    if HOLDEM_HAND_DISPLAY is None:
        from cogs import casino
        HOLDEM_HAND_DISPLAY = casino.HOLDEM_HAND_DISPLAY
    return HOLDEM_HAND_DISPLAY


def _build_wheel_layout(segments: list[tuple], rng: random.Random) -> tuple[list[str], list[int], int, int]:
    """Build an interleaved wheel from weighted segments and pick a winner.

    Returns ``(labels, multipliers, winner_idx, winning_mult)`` where
    *labels* is the expanded reel (~20 segments, common values repeated),
    *winner_idx* is a random position of the chosen outcome, and
    *winning_mult* is the payout multiplier.  The layout interleaves
    values so players see a realistic distribution when the reel scrolls.
    """
    # Scale weights → segment counts (~20 total).
    total_weight = sum(w for _, _, w in segments)
    counts: dict[str, int] = {}
    for label, _mult, weight in segments:
        counts[label] = max(1, round(weight / total_weight * 20))

    # Interleave: cycle through the labels, placing one per cycle,
    # so identical values are spread evenly around the wheel.
    remaining = dict(counts)
    layout: list[tuple[str, int]] = []
    segment_map = {label: mult for label, mult, _ in segments}
    while any(v > 0 for v in remaining.values()):
        for label, _mult, _ in segments:
            if remaining.get(label, 0) > 0:
                layout.append((label, segment_map[label]))
                remaining[label] -= 1

    labels = [item[0] for item in layout]
    mults = [item[1] for item in layout]

    # Pick the winning multiplier using the original weights.
    weights = [w for _, _, w in segments]
    winning_seg = rng.choices(range(len(segments)), weights=weights, k=1)[0]
    winning_mult = segments[winning_seg][1]
    winning_label = segments[winning_seg][0]

    # Land on a random instance of that label on the expanded wheel.
    positions = [i for i, lbl in enumerate(labels) if lbl == winning_label]
    winner_idx = rng.choice(positions)

    return labels, mults, winner_idx, winning_mult


async def _animate_spinning_wheel(
    message: discord.Message,
    labels: list,
    winner_idx: int,
    spin_title: str,
    result_title: str,
    rng: random.Random,
    *,
    embed: discord.Embed | None = None,
    field_idx: int | None = None,
) -> None:
    """Animate a horizontal reel that decelerates smoothly onto winner_idx.

    Shows a single-row strip of 5 items (two on each side of the center).
    Step sizes decrease monotonically so every frame advances at least one
    position — no freezing, no multi-position jumps.  Delays stay above
    Discord's per-message rate limit (~0.35 s minimum) to avoid queued edits.

    If *embed* and *field_idx* are provided (inline mode), the animation
    updates a single field within the existing embed so the full showdown
    result stays visible.  Otherwise the entire message embed is replaced
    for each frame (standalone mode).
    """
    n = len(labels)

    def _reel_display(center: int, final: bool = False) -> str:
        parts = []
        for offset in range(-2, 3):
            label = str(labels[(center + offset) % n])
            if offset == 0:
                parts.append(f"🌟 **{label}** 🌟" if final else f"▸ **{label}** ◂")
            else:
                parts.append(label)
        return " │ ".join(parts)

    def _colour_for_progress(progress: float) -> discord.Colour:
        if progress < 0.4:
            return discord.Colour.blurple()
        if progress < 0.75:
            return discord.Colour.yellow()
        return discord.Colour.orange()

    # Path: 2 full rotations + distance to winner.
    start_pos = rng.randint(0, n - 1)
    dist = (winner_idx - start_pos) % n
    total_steps = 2 * n + dist
    if total_steps < n:
        total_steps += n

    # Build monotonically decreasing step sizes that sum to total_steps.
    # Weights [F, F-1, ..., 1] guarantee smooth deceleration — the first
    # frame covers the most ground, the last frame moves exactly 1 position.
    target_frames = min(10, total_steps)
    raw_weights = [target_frames - i for i in range(target_frames)]
    weight_sum = sum(raw_weights)
    steps = [max(1, round(w / weight_sum * total_steps)) for w in raw_weights]
    # Trim/pad to hit exact total (rounding can be off by 1-2).
    diff = total_steps - sum(steps)
    i = 0
    while diff != 0:
        adj = 1 if diff > 0 else -1
        if steps[i % target_frames] + adj >= 1:
            steps[i % target_frames] += adj
            diff -= adj
        i += 1

    # Convert steps to absolute positions.
    cumulative = 0
    frame_positions = []
    for step in steps:
        cumulative += step
        frame_positions.append((start_pos + cumulative) % n)
    frame_positions[-1] = winner_idx  # exact landing

    # Delays ramp from 0.35 s (fast) to 0.85 s (slow).
    frame_delays = [0.35 + 0.5 * (i / max(1, target_frames - 1)) for i in range(target_frames)]

    if embed is not None and field_idx is not None:
        # Inline mode — animate within a field of the host embed.
        for i, (pos, delay) in enumerate(zip(frame_positions, frame_delays)):
            progress = i / max(1, target_frames - 1)
            embed.colour = _colour_for_progress(progress)
            embed.set_field_at(field_idx, name=f"🎡 {spin_title}", value=_reel_display(pos), inline=False)
            await message.edit(embed=embed)
            await asyncio.sleep(delay)
        # Final settle
        embed.colour = discord.Colour.gold()
        embed.set_field_at(field_idx, name=f"🏆 {result_title}", value=_reel_display(winner_idx, final=True), inline=False)
        await message.edit(embed=embed)
        await asyncio.sleep(2.0)
    else:
        # Standalone mode — replace the entire embed for each frame.
        for i, (pos, delay) in enumerate(zip(frame_positions, frame_delays)):
            progress = i / max(1, target_frames - 1)
            frame_embed = discord.Embed(
                title=f"🎡 {spin_title}",
                description=_reel_display(pos),
                colour=_colour_for_progress(progress),
            )
            await message.edit(embed=frame_embed)
            await asyncio.sleep(delay)
        # Final settle
        result_embed = discord.Embed(
            title=f"🏆 {result_title}",
            description=_reel_display(winner_idx, final=True),
            colour=discord.Colour.gold(),
        )
        await message.edit(embed=result_embed)
        await asyncio.sleep(2.0)


# Local constants for Xtreme Hold'em
XH_TABLE_MAX_PLAYERS = 6
XH_TABLE_LOBBY_TIMEOUT = 120
XH_CONTINUE_TIMEOUT = 60


# ── Strategy tips ────────────────────────────────────────
# Every word of tip text lives in utils/xtreme_tips.py — ONE source shared
# by this command table, the Activity solo game and the Activity
# multiplayer table, so the advice can never drift between surfaces.
# Re-exported here because this module is where the cog and the Activity
# API have always imported them from.
from utils.xtreme_tips import (  # noqa: E402,F401
    _mp_preflop_tip, _mp_flop_tip, _mp_river_tip,
    build_showdown_tips as _build_showdown_tips,
    describe_hole_cards as _describe_hole_cards,
)


class XtremeHoldemJoinModal(discord.ui.Modal, title="Join Xtreme Hold'em Table"):
    """Modal for a player to enter their ante and optional side bets when joining the table."""

    ante_input = discord.ui.TextInput(
        label="Ante Amount", placeholder="e.g. 100", min_length=1, max_length=12,
    )
    trips_input = discord.ui.TextInput(
        label="Player Bonus (optional)", placeholder="0 to skip",
        required=False, max_length=12,
    )
    spades_input = discord.ui.TextInput(
        label="Spadez side bet (optional)", placeholder="0 to skip",
        required=False, max_length=12,
    )
    hcb_input = discord.ui.TextInput(
        label="Hole Card Bonus (optional)", placeholder="0 to skip",
        required=False, max_length=12,
    )
    spin_input = discord.ui.TextInput(
        label="Bonus Spin Xtreme (optional)", placeholder="0 to skip",
        required=False, max_length=12,
    )

    def __init__(self, lobby_view: 'XtremeHoldemLobbyView'):
        super().__init__()
        self.lobby_view = lobby_view

    async def on_submit(self, interaction: discord.Interaction):
        lobby = self.lobby_view
        lb = lobby.leaderboard_cog

        def _parse_opt(field, name):
            raw = (field.value or "0").strip()
            if not raw or raw == "0":
                return 0, None
            try:
                n = int(raw)
            except ValueError:
                return None, f"❌ Invalid `{name}` amount."
            if n < 0:
                return None, f"❌ `{name}` cannot be negative."
            return n, None

        try:
            ante = int(self.ante_input.value.strip())
        except ValueError:
            return await safe_send_interaction_message(
                interaction, content="❌ Invalid ante amount.", ephemeral=True
            )
        if ante <= 0:
            return await safe_send_interaction_message(
                interaction, content="❌ Ante must be at least 1 Bot Buck!", ephemeral=True
            )

        trips_bet, err = _parse_opt(self.trips_input, "Player Bonus")
        if err:
            return await safe_send_interaction_message(interaction, content=err, ephemeral=True)
        spades_bet, err = _parse_opt(self.spades_input, "Spadez")
        if err:
            return await safe_send_interaction_message(interaction, content=err, ephemeral=True)
        hcb_bet, err = _parse_opt(self.hcb_input, "HCB")
        if err:
            return await safe_send_interaction_message(interaction, content=err, ephemeral=True)
        spin_bet, err = _parse_opt(self.spin_input, "Bonus Spin")
        if err:
            return await safe_send_interaction_message(interaction, content=err, ephemeral=True)

        total_cost = ante * 2 + trips_bet + spades_bet + hcb_bet + spin_bet
        should_launch = False

        async with lobby._lock:
            if lobby._started or lobby._cancelled:
                return await safe_send_interaction_message(
                    interaction, content="❌ This table is no longer accepting players.", ephemeral=True
                )
            if interaction.user.id in {p.member.id for p in lobby.players}:
                return await safe_send_interaction_message(
                    interaction, content="❌ You're already seated at this table!", ephemeral=True
                )
            if len(lobby.players) >= XH_TABLE_MAX_PLAYERS:
                return await safe_send_interaction_message(
                    interaction, content="❌ The table is full!", ephemeral=True
                )
            if interaction.user.id in lobby.xh_cog._active_xtreme_players:
                return await safe_send_interaction_message(
                    interaction, content="❌ You already have an active Xtreme Hold'em game!", ephemeral=True
                )
            deduct_result = await lb.server_leaderboard.modify_currency(interaction.user.id, -total_cost)
            if not deduct_result["success"]:
                return await safe_send_interaction_message(
                    interaction,
                    content=f"❌ You need **{total_cost:,}** Bot Bucks to join!",
                    ephemeral=True,
                )
            player = TablePlayerState(
                interaction.user, ante, trips_bet, spades_bet, hcb_bet, spin_bet, deduct_result
            )
            lobby.players.append(player)
            lobby.xh_cog._active_xtreme_players.add(interaction.user.id)
            # Stash this player's modal-submit interaction — the table view will
            # use its webhook to push them a preflop tip once cards are dealt.
            lobby._entry_interactions[interaction.user.id] = interaction
            if len(lobby.players) >= XH_TABLE_MAX_PLAYERS:
                lobby._started = True
                should_launch = True
            else:
                lobby._start_lobby_timer()  # Reset countdown when a new player joins

        if should_launch:
            lobby.stop()
        elif lobby.message:
            await lobby.message.edit(embed=lobby._build_lobby_embed(), view=lobby)
        join_desc = f"**{total_cost:,}** Bucks deducted."
        if lobby.message and hasattr(lobby.message, "jump_url"):
            join_desc += f"\n🔗 [Jump to table]({lobby.message.jump_url})"
        join_embed = discord.Embed(
            title="✅ Joined the table!",
            description=join_desc,
            colour=discord.Colour.green(),
        )
        await safe_send_interaction_message(
            interaction, embed=join_embed, ephemeral=True,
        )
        # Track so the lobby can drop the ack when the game actually starts.
        lobby._join_ack_interactions.append(interaction)
        if should_launch:
            await lobby._safe_launch(None)


class XtremeHoldemLobbyView(discord.ui.View):
    """Lobby for the Xtreme Hold'em table — gathers players before the game starts."""

    def __init__(self, leaderboard_cog, xh_cog, ctx, host_player: TablePlayerState, *, rng):
        super().__init__(timeout=XH_TABLE_LOBBY_TIMEOUT)
        self.leaderboard_cog = leaderboard_cog
        self.xh_cog = xh_cog
        self.ctx = ctx
        self.host_id = ctx.author.id
        self.players: list[TablePlayerState] = [host_player]
        self.rng = rng
        self.message = None
        self._started = False
        self._cancelled = False
        self._lock = asyncio.Lock()
        self._lobby_timer_task: asyncio.Task | None = None
        self._lobby_start_time: float | None = None
        # Most-recent interaction per player id — used by the table view to
        # push per-player preflop tips via each interaction's 15-minute webhook
        # window. Populated on modal-join and Start Game click.
        self._entry_interactions: dict[int, discord.Interaction] = {}
        # Interactions whose ephemeral "✅ Joined the table!" ack we should
        # clear when the game launches, so players aren't left staring at a
        # stale "Joined" popup mid-game.
        self._join_ack_interactions: list[discord.Interaction] = []

    def _cancel_timer(self):
        if self._lobby_timer_task and not self._lobby_timer_task.done():
            self._lobby_timer_task.cancel()
        self._lobby_timer_task = None
        self._lobby_start_time = None

    def _start_lobby_timer(self):
        self._cancel_timer()
        self._lobby_start_time = asyncio.get_running_loop().time()
        self._lobby_timer_task = asyncio.create_task(self._run_lobby_timer())

    def stop(self):
        self._cancel_timer()
        super().stop()

    async def _run_lobby_timer(self):
        try:
            for _ in range(XH_TABLE_LOBBY_TIMEOUT):
                await asyncio.sleep(1)
                if self._started or self._cancelled:
                    return
                if not self.message:
                    continue
                try:
                    await self.message.edit(embed=self._build_lobby_embed())
                except discord.HTTPException:
                    # Transient edit failures are expected during rate limiting — keep ticking
                    pass
                except Exception:
                    # Non-HTTP errors (e.g. embed build bug) used to kill the task silently;
                    # log and keep looping so the visual countdown doesn't freeze on users
                    logger.exception("XH lobby timer tick failed (host=%s, players=%d)",
                                     self.host_id, len(self.players))
                # Re-check after the (possibly slow) edit so an in-flight lobby
                # embed can't land on the message after _launch_game replaced it
                # with the table embed.
                if self._started or self._cancelled:
                    return
        except asyncio.CancelledError:
            pass

    def _build_lobby_embed(self, *, expired: bool = False) -> discord.Embed:
        if expired:
            embed = discord.Embed(title="♠️ Xtreme Hold'em — Table Lobby", colour=discord.Colour.red())
            embed.description = (
                f"**{self.players[0].member.display_name}** was hosting a table.\n\n"
                f"⏰ **This lobby expired — auto-starting the game!**"
            )
            return embed

        embed = discord.Embed(title="♠️ Xtreme Hold'em — Table Lobby", colour=discord.Colour.blurple())
        if self._lobby_start_time is not None:
            elapsed = asyncio.get_running_loop().time() - self._lobby_start_time
            remaining = max(0.0, XH_TABLE_LOBBY_TIMEOUT - elapsed)
            filled = int(DEFAULT_PROGRESS_BAR_LENGTH * (remaining / XH_TABLE_LOBBY_TIMEOUT))
            bar = "█" * filled + "░" * (DEFAULT_PROGRESS_BAR_LENGTH - filled)
            display_secs = max(0, int(remaining + 0.999))
            timer_line = f"\n\n⏱️ **Lobby closes in:** `{bar}` **{display_secs}s**"
        else:
            timer_line = ""
        embed.description = (
            f"**{self.players[0].member.display_name}** has opened a table!\n"
            f"**{len(self.players)}/{XH_TABLE_MAX_PLAYERS}** players seated"
            f"{timer_line}\n\n"
            "Click **Join Table** to grab a seat and enter your bets."
        )
        roster_lines = []
        for p in self.players:
            sides = []
            if p.trips_bet:  sides.append(f"PB:{p.trips_bet:,}")
            if p.spades_bet: sides.append(f"♠:{p.spades_bet:,}")
            if p.hcb_bet:    sides.append(f"HCB:{p.hcb_bet:,}")
            if p.spin_bet:   sides.append(f"BSX:{p.spin_bet:,}")
            if p.blind_4x:   sides.append("🎲4x")
            side_str = f" · {' · '.join(sides)}" if sides else ""
            host_tag = " 👑" if p.member.id == self.host_id else ""
            roster_lines.append(
                f"• **{p.member.display_name}**{host_tag} — Ante: **{p.ante:,}**{side_str}"
            )
        embed.add_field(
            name=f"Seated ({len(self.players)}/{XH_TABLE_MAX_PLAYERS})",
            value="\n".join(roster_lines),
            inline=False,
        )
        embed.set_footer(text="Host can start early · Table auto-starts at capacity · 🎲 Blind 4x: bet before seeing cards")
        return embed

    @discord.ui.button(label="Join Table", style=discord.ButtonStyle.success, row=0)
    async def join_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self._started or self._cancelled:
            return await safe_send_interaction_message(
                interaction, content="❌ This table is no longer accepting players.", ephemeral=True
            )
        if interaction.user.id in {p.member.id for p in self.players}:
            return await safe_send_interaction_message(
                interaction, content="❌ You're already seated at this table!", ephemeral=True
            )
        if len(self.players) >= XH_TABLE_MAX_PLAYERS:
            return await safe_send_interaction_message(
                interaction, content="❌ The table is full!", ephemeral=True
            )
        await safe_send_interaction_modal(interaction, XtremeHoldemJoinModal(self))

    @discord.ui.button(label="▶ Start Game", style=discord.ButtonStyle.primary, row=0)
    async def start_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host_id:
            return await safe_send_interaction_message(
                interaction, content="❌ Only the host can start the game!", ephemeral=True
            )
        async with self._lock:
            if self._started:
                return await safe_send_interaction_message(
                    interaction, content="⌛ The game is already starting — hang tight.", ephemeral=True
                )
            if self._cancelled:
                return await safe_send_interaction_message(
                    interaction, content="❌ The lobby was cancelled.", ephemeral=True
                )
            self._started = True
            # Stash the host's click interaction so the table view can push
            # their preflop tip via the same webhook.
            self._entry_interactions[self.host_id] = interaction
        # Acknowledge the interaction immediately so the ~3s click-to-response window
        # can't expire while _launch_game builds the table view and edits the message.
        await safe_defer_interaction(interaction)
        self.stop()
        await self._safe_launch(interaction)

    async def _safe_launch(self, interaction: discord.Interaction | None) -> None:
        """Wrap _launch_game with error handling so a failure doesn't leave the lobby in limbo."""
        try:
            await self._launch_game(interaction)
        except Exception:
            logger.exception("XH lobby _launch_game failed (host=%s, players=%d)",
                             self.host_id, len(self.players))
            # Refund all seated players and notify the channel — better than a stuck lobby
            try:
                for p in list(self.players):
                    await self.leaderboard_cog.server_leaderboard.modify_currency(
                        p.member.id, p.total_wagered
                    )
                    self.xh_cog._active_xtreme_players.discard(p.member.id)
                self.players.clear()
            except Exception:
                logger.exception("XH lobby emergency refund failed")
            err_embed = discord.Embed(
                title="♠️ Xtreme Hold'em — Error",
                description="The table hit an error while starting and has been closed. All bets refunded.",
                colour=discord.Colour.red(),
            )
            try:
                if self.message:
                    await self.message.edit(embed=err_embed, view=None)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Leave / Cancel", style=discord.ButtonStyle.danger, row=0)
    async def leave_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        is_host_cancel = False
        refund_players: list[TablePlayerState] = []
        single_player: TablePlayerState | None = None

        async with self._lock:
            if self._started:
                return await safe_send_interaction_message(
                    interaction, content="❌ The game has already started.", ephemeral=True
                )
            if interaction.user.id == self.host_id:
                self._cancelled = True
                self.stop()
                refund_players = list(self.players)
                self.players.clear()
                is_host_cancel = True
            else:
                player = next((p for p in self.players if p.member.id == interaction.user.id), None)
                if not player:
                    return await safe_send_interaction_message(
                        interaction, content="❌ You're not at this table.", ephemeral=True
                    )
                self.players.remove(player)
                self.xh_cog._active_xtreme_players.discard(interaction.user.id)
                single_player = player

        if is_host_cancel:
            for p in refund_players:
                await self.leaderboard_cog.server_leaderboard.modify_currency(p.member.id, p.total_wagered)
                self.xh_cog._active_xtreme_players.discard(p.member.id)
            embed = discord.Embed(
                title="♠️ Xtreme Hold'em — Table Cancelled",
                description="The host cancelled the table. All bets have been refunded.",
                colour=discord.Colour.red(),
            )
            await safe_edit_interaction_message(interaction, embed=embed, view=None)
        else:
            await self.leaderboard_cog.server_leaderboard.modify_currency(
                single_player.member.id, single_player.total_wagered
            )
            leave_embed = discord.Embed(
                title="🚪 Left the Table",
                description=f"Refunded **{single_player.total_wagered:,}** Bucks.",
                colour=discord.Colour.orange(),
            )
            await safe_send_interaction_message(
                interaction, embed=leave_embed, ephemeral=True,
            )
            if self.message:
                await self.message.edit(embed=self._build_lobby_embed(), view=self)

    @discord.ui.button(label="🎲 Blind 4x", style=discord.ButtonStyle.secondary, row=1)
    async def blind_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with self._lock:
            if self._started or self._cancelled:
                return await safe_send_interaction_message(
                    interaction, content="❌ Too late to change bets.", ephemeral=True
                )
            player = next((p for p in self.players if p.member.id == interaction.user.id), None)
            if not player:
                return await safe_send_interaction_message(
                    interaction, content="❌ You're not at this table.", ephemeral=True
                )
            if player.blind_4x:
                return await safe_send_interaction_message(
                    interaction,
                    content="🎲 You're already going blind on this hand — no backing out!",
                    ephemeral=True,
                )
            blind_cost = player.ante * 4
            result = await self.leaderboard_cog.server_leaderboard.modify_currency(
                interaction.user.id, -blind_cost
            )
            if not result["success"]:
                return await safe_send_interaction_message(
                    interaction,
                    content=f"❌ You need **{blind_cost:,}** more Bucks for a blind 4x bet.",
                    ephemeral=True,
                )
            player.blind_4x = True
            player.total_wagered += blind_cost

        await safe_send_interaction_message(
            interaction,
            content="🎲 **Blind 4x locked in!** You'll auto-bet 4x and won't see your cards until showdown. 🤫",
            ephemeral=True,
        )
        if self.message:
            await self.message.edit(embed=self._build_lobby_embed(), view=self)

    async def _clear_join_acks(self) -> None:
        """Delete the per-player '✅ Joined the table!' ephemerals.

        Called when the game launches so players don't keep the stale join
        confirmation sitting in their ephemeral tray during the round. Each
        deletion is best-effort — expired webhooks, dismissed messages, or
        races are expected and silently ignored.
        """
        for ack_inter in self._join_ack_interactions:
            try:
                await ack_inter.delete_original_response()
            except (discord.NotFound, discord.HTTPException):
                pass
            except Exception:
                logger.exception("XH lobby join ack cleanup unexpected error")
        self._join_ack_interactions.clear()

    async def _launch_game(self, interaction):
        """Deal all cards and transition to the multiplayer table view."""
        self._cancel_timer()  # Belt-and-suspenders: ensure no timer edits race with the table embed
        self.xh_cog.record_deal(self.ctx.channel.id)
        logger.info("XH lobby launching game (host=%s, players=%d)",
                    self.host_id, len(self.players))
        await self._clear_join_acks()
        suits = ['♠️', '♥️', '♣️', '♦️']
        ranks = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
        deck = [{'rank': r, 'suit': s} for s in suits for r in ranks]
        self.rng.shuffle(deck)

        for p in self.players:
            p.hole_cards = [deck.pop(), deck.pop()]
            if p.hcb_bet > 0:
                p._hcb_mult = evaluate_hole_card_bonus(p.hole_cards[0], p.hole_cards[1])

        dealer_cards = [deck.pop(), deck.pop()]
        community = [deck.pop() for _ in range(5)]

        table_view = XtremeHoldemTableView(
            self.leaderboard_cog, self.xh_cog, self.ctx,
            self.players, dealer_cards, community, rng=self.rng,
        )
        # Commit blind-4x players: lock in their play bet and remove from pending
        await table_view._process_blind_bets()
        table_view.message = self.message
        embed = table_view._build_table_embed()
        # Prefer interaction path when available (handles deferred responses), then
        # fall back to a plain message.edit so on_timeout / quick-join paths still work.
        edited = False
        if interaction is not None:
            result = await safe_edit_interaction_message(interaction, embed=embed, view=table_view)
            edited = result is not None
        if not edited and self.message:
            try:
                await self.message.edit(embed=embed, view=table_view)
            except discord.HTTPException:
                logger.exception("XH lobby fallback message.edit failed (host=%s)", self.host_id)
                raise

        # Auto-push the preflop tip to every opted-in player we have a fresh
        # interaction for — the launcher (if any) plus everyone who joined via
        # modal/button during the lobby phase.
        await table_view.push_initial_preflop_tips(interaction, self._entry_interactions)

        # If all players were blind-4x, preflop is already resolved — advance now.
        if not table_view._pending_players:
            await table_view._advance_phase(None)

    async def on_timeout(self):
        async with self._lock:
            if self._started or self._cancelled:
                return
            self._started = True
            self._cancel_timer()  # Kill the timer BEFORE launching so its edits can't overwrite the table
        logger.info("XH lobby on_timeout auto-launching (host=%s, players=%d)",
                    self.host_id, len(self.players))
        await self._safe_launch(None)

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        logger.exception("XH lobby view callback error (item=%s, user=%s, host=%s): %s",
                         getattr(item, 'label', item), getattr(interaction.user, 'id', None),
                         self.host_id, error)
        # Try to let the user know the click didn't take effect so they can retry
        try:
            if interaction and not interaction.response.is_done():
                await interaction.response.send_message(
                    "❌ That click hit an error. Please try again.", ephemeral=True
                )
        except Exception:
            pass


class XtremeHoldemTableView(discord.ui.View):
    """Multiplayer Xtreme Hold'em table — all seated players vs the shared dealer."""

    def __init__(self, leaderboard_cog, xh_cog, ctx,
                 players: list[TablePlayerState], dealer_cards: list[dict],
                 community: list[dict], *, rng: random.Random):
        super().__init__(timeout=XTREME_HOLDEM_TIMEOUT)
        self.leaderboard_cog = leaderboard_cog
        self.xh_cog = xh_cog
        self.ctx = ctx
        self.players = players
        self.dealer_cards = dealer_cards
        self.community = community
        self.rng = rng
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()
        self._phase = "preflop"
        self._pending_players: set[int] = {p.member.id for p in self.players}
        self._spinning = False
        self._showdown_started = False
        # Guard against _transition_to_continue firing twice on the same table view
        # (e.g. if a race causes showdown to be invoked via two paths).
        self._transitioned = False
        # Tracks which players have been auto-pushed each phase's tip so we don't
        # spam duplicates if a handler runs twice for the same (player, phase).
        self._tips_pushed: set[tuple[int, str]] = set()
        # Most-recent usable interaction per player (join click, then each
        # subsequent button click). Used to push ephemeral tips — including
        # the showdown strategy recap — via each player's own 15-min webhook.
        self._player_interactions: dict[int, discord.Interaction] = {}
        # Rolling per-player tip ephemeral — sent once then edited in place on
        # each phase transition (and finally swapped for the showdown strategy
        # text) so each opted-in player sees a single updating ephemeral instead
        # of a pile of stale tips.
        self._tip_messages: dict[int, discord.WebhookMessage] = {}

    async def _process_blind_bets(self):
        """Auto-commit blind-4x players before the preflop phase starts.

        Called from _launch_game after the table view is created. Players who
        opted into blind 4x already paid the 4x ante in the lobby/continue
        toggle, so we just lock in their play bet and remove them from the
        pending set.  If the preflop is fully resolved by blinds alone, the
        caller's _advance_phase will skip straight to flop.
        """
        from utils.ServerLeaderboard import XTREME_HOLDEM_PLAY_MULTIPLIERS
        for p in self.players:
            if not p.blind_4x:
                continue
            play_cost = p.ante * XTREME_HOLDEM_PLAY_MULTIPLIERS["preflop"]
            # The cost was already deducted at toggle time — just set the state
            p.play_bet = play_cost
            p.bet_phase = "preflop"
            self._pending_players.discard(p.member.id)

    def _player_by_id(self, user_id: int) -> TablePlayerState | None:
        return next((p for p in self.players if p.member.id == user_id), None)

    def _cleanup_active_players(self):
        for p in self.players:
            self.xh_cog._active_xtreme_players.discard(p.member.id)

    async def _transition_to_continue(self, player_results, embed):
        """Create a continue view after showdown for persistent table play.

        Sends the continue view as a NEW message so the showdown results
        stay visible for players to review.
        """
        # Single-shot guard — any race that routes two callers here must not
        # produce two continue view messages on the same channel.
        async with self._lock:
            if self._transitioned:
                logger.warning(
                    "XH table _transition_to_continue called twice; ignoring second call (players=%d)",
                    len(self.players),
                )
                return
            self._transitioned = True

        audit_ids = {}
        for p in self.players:
            _, _, _, _, _, audit_result = player_results[p.member.id]
            audit_ids[p.member.id] = audit_result['audit_id']

        continue_view = XtremeHoldemContinueView(
            self.leaderboard_cog, self.xh_cog, self.ctx,
            self.players, audit_ids, rng=self.rng,
        )

        # Register for quick-join via !xh command. If a stale continue/lobby
        # view is somehow still registered for this channel, stop it before
        # replacing — defensive against leaked references.
        channel_id = self.ctx.channel.id
        stale = self.xh_cog._active_xh_lobbies.get(channel_id)
        if stale is not None and stale is not continue_view:
            logger.warning("XH transition replacing stale lobby/continue view on channel %s", channel_id)
            try:
                stale.stop()
            except Exception:
                logger.exception("XH transition stale stop() failed")
        self.xh_cog._active_xh_lobbies[channel_id] = continue_view
        original_stop = continue_view.stop
        def patched_stop():
            self.xh_cog._active_xh_lobbies.pop(channel_id, None)
            original_stop()
        continue_view.stop = patched_stop

        # Send continue view as a separate message (showdown results stay visible)
        cont_embed = continue_view._build_lobby_embed()
        channel = self.ctx.channel
        cont_msg = await channel.send(embed=cont_embed, view=continue_view)
        continue_view.message = cont_msg
        continue_view._start_lobby_timer()

        # Add a jump link on the showdown embed pointing to the continue message
        if self.message and hasattr(cont_msg, "jump_url"):
            embed.add_field(
                name="♻️ Next Round",
                value=f"[Jump to continue lobby]({cont_msg.jump_url})",
                inline=False,
            )
            try:
                await self.message.edit(embed=embed, view=None)
            except discord.HTTPException:
                pass

    def _build_table_embed(self) -> discord.Embed:
        phase_labels = {"preflop": "Pre-Flop", "flop": "Flop", "river": "River"}
        embed = discord.Embed(
            title=f"♠️ Xtreme Hold'em — {phase_labels.get(self._phase, self._phase)}",
            colour=discord.Colour.dark_green(),
        )
        vis: list[dict] = []
        if self._phase == "flop":
            vis = self.community[:3]
        elif self._phase == "river":
            vis = self.community

        embed.add_field(
            name="Community", value=format_hand(vis) if vis else "*Not yet dealt*", inline=True
        )
        embed.add_field(name="Dealer", value="🎴 🎴 (hidden)", inline=True)
        embed.add_field(name="\u200b", value="\u200b", inline=False)

        bet_mult = {"preflop": "4x", "flop": "2x", "river": "1x"}
        for p in self.players:
            host_tag = " 👑" if p.member.id == self.ctx.author.id else ""
            if p.blind_4x and self._phase != "showdown":
                hand_str = "🎴 🎴 *(blind)*"
            else:
                hand_str = format_hand(p.hole_cards) if p.hole_cards else "🎴 🎴"
            if p.folded:
                status_str = "💀 Folded"
            elif p.member.id in self._pending_players:
                status_str = "⏳ Deciding..."
            elif p.bet_phase:
                blind_tag = " 🎲" if p.blind_4x else ""
                status_str = f"✅ Bet {bet_mult.get(p.bet_phase, '?')}{blind_tag}"
            else:
                status_str = "✅ Checked"
            bet_str = f"Ante: **{p.ante:,}**"
            if p.play_bet:
                bet_str += f" · Play: **{p.play_bet:,}**"
            sides = []
            if p.trips_bet:  sides.append(f"PB:{p.trips_bet:,}")
            if p.spades_bet: sides.append(f"♠:{p.spades_bet:,}")
            if p.hcb_bet:    sides.append(f"HCB:{p.hcb_bet:,}")
            if p.spin_bet:   sides.append(f"BSX:{p.spin_bet:,}")
            if sides:
                bet_str += f"\n{' · '.join(sides)}"
            wallet_val = p.deduct_result['new_balance']
            embed.add_field(
                name=f"{p.member.display_name}{host_tag}",
                value=f"{hand_str}\n{status_str}\n{bet_str}\n💰 **{wallet_val:,}**",
                inline=True,
            )

        # Show HCB results immediately at preflop
        if self._phase == "preflop":
            hcb_lines = [
                f"**{p.member.display_name}**: {p._hcb_mult}:1 → pays +{int(p.hcb_bet * p._hcb_mult):,}"
                for p in self.players if p.hcb_bet > 0 and p._hcb_mult > 0
            ]
            if hcb_lines:
                embed.add_field(
                    name="🃏 Hole Card Bonus — Winners!",
                    value="\n".join(hcb_lines),
                    inline=False,
                )

        phase_footers = {
            "preflop": "Bet 4x Ante to lock in, or Check to see the flop.",
            "flop":    "Bet 2x Ante to lock in, or Check to see the river.",
            "river":   "Bet 1x Ante to go to showdown, or Fold.",
        }
        n = len(self._pending_players)
        if self._phase in phase_footers:
            embed.set_footer(text=f"{phase_footers[self._phase]} ({n} player(s) left to act)")

        # Update button visibility by phase
        for child in self.children:
            if not isinstance(child, discord.ui.Button):
                continue
            cid = getattr(child, 'custom_id', '')
            if cid == "xht_bet4x":
                child.disabled = self._phase != "preflop"
            elif cid == "xht_bet2x":
                child.disabled = self._phase != "flop"
            elif cid == "xht_bet1x":
                child.disabled = self._phase != "river"
            elif cid == "xht_check":
                child.disabled = self._phase == "river"
            elif cid == "xht_fold":
                child.disabled = self._phase != "river"
        return embed

    @discord.ui.button(label="Bet 4x Ante", style=discord.ButtonStyle.success, row=0, custom_id="xht_bet4x")
    async def bet_4x(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._handle_action(interaction, "bet_4x")

    @discord.ui.button(label="Bet 2x Ante", style=discord.ButtonStyle.success, row=0, custom_id="xht_bet2x")
    async def bet_2x(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._handle_action(interaction, "bet_2x")

    @discord.ui.button(label="Bet 1x Ante", style=discord.ButtonStyle.success, row=1, custom_id="xht_bet1x")
    async def bet_1x(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._handle_action(interaction, "bet_1x")

    @discord.ui.button(label="Check", style=discord.ButtonStyle.secondary, row=1, custom_id="xht_check")
    async def check_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._handle_action(interaction, "check")

    @discord.ui.button(label="Fold", style=discord.ButtonStyle.danger, row=1, custom_id="xht_fold")
    async def fold_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._handle_action(interaction, "fold")

    async def _push_phase_tip(self, interaction: discord.Interaction, player: 'TablePlayerState', phase: str) -> None:
        """Auto-push an ephemeral phase tip for `player` via `interaction`'s webhook.

        No-op when the player didn't opt in (`show_tips=False`), when we've already
        pushed this (player, phase) pair this game, or when the interaction webhook
        isn't usable. Never raises — tip delivery must not interfere with the main
        action flow.
        """
        if not getattr(player, "show_tips", False):
            return
        if getattr(player, "blind_4x", False):
            return  # Blind players don't see tips until showdown — would reveal their hand
        key = (player.member.id, phase)
        if key in self._tips_pushed:
            return
        try:
            if phase == "preflop":
                tip_text = _mp_preflop_tip(player)
            elif phase == "flop":
                tip_text = _mp_flop_tip(player, self.community)
            elif phase == "river":
                tip_text = _mp_river_tip(player, self.community)
            else:
                return
        except Exception:
            logger.exception("XH mp tip generation failed (uid=%s, phase=%s)",
                             player.member.id, phase)
            return

        # Name the multiplier the advice is for. A player who bets keeps this
        # ephemeral untouched for the rest of the hand (only players who CHECK
        # get another push), so the header is what tells them the 4x read they
        # are still looking at belongs to the decision they already made.
        header = {
            "preflop": "Pre-Flop Tip — the 4x decision",
            "flop": "Flop Tip — the 2x decision",
            "river": "River Tip — the 1x decision",
        }.get(phase, "Strategy Tip")
        tip_embed = discord.Embed(
            title=f"💡 {header}",
            description=tip_text[:4000],
            colour=discord.Colour.blurple(),
        )
        existing = self._tip_messages.get(player.member.id)
        try:
            if existing is not None:
                # Edit the player's rolling tip ephemeral in place so old phase
                # tips disappear as the new one replaces them.
                try:
                    await existing.edit(embed=tip_embed)
                    self._tips_pushed.add(key)
                    return
                except (discord.NotFound, discord.HTTPException):
                    # Original ephemeral is gone (expired webhook, user dismissed,
                    # etc.) — fall through and send a fresh one.
                    self._tip_messages.pop(player.member.id, None)
            sent = await interaction.followup.send(embed=tip_embed, ephemeral=True)
            if sent is not None:
                self._tip_messages[player.member.id] = sent
            self._tips_pushed.add(key)
        except discord.HTTPException:
            logger.exception("XH mp tip followup send failed (uid=%s, phase=%s)",
                             player.member.id, phase)
        except Exception:
            logger.exception("XH mp tip unexpected error (uid=%s, phase=%s)",
                             player.member.id, phase)

    async def push_initial_preflop_tips(
        self,
        launcher_interaction: discord.Interaction | None,
        entry_interactions: dict[int, discord.Interaction] | None = None,
    ) -> None:
        """Called right after the table view is first shown.

        Pushes a preflop tip to every opted-in player that we have a fresh
        interaction for. Sources of interactions (in priority order per player):
          1. entry_interactions[player_id] — stashed when the player joined/
             continued via a button, valid for ~15 min per Discord webhook TTL
          2. launcher_interaction — the click that triggered _launch_game,
             used as a fallback for the player whose click it was
        Players we have no interaction for (e.g. text-command quick-joiners)
        simply miss the preflop tip and will get their first auto-push after
        their first action.
        """
        entry_interactions = entry_interactions or {}
        launcher_uid = getattr(getattr(launcher_interaction, 'user', None), 'id', None)
        for p in self.players:
            if not getattr(p, "show_tips", False):
                continue
            if getattr(p, "blind_4x", False):
                continue  # Blind players don't get tips — would reveal their hand
            inter = entry_interactions.get(p.member.id)
            if inter is None and p.member.id == launcher_uid:
                inter = launcher_interaction
            if inter is None:
                continue
            self._player_interactions[p.member.id] = inter
            await self._push_phase_tip(inter, p, "preflop")

    async def _handle_action(self, interaction: discord.Interaction, action: str):
        error: str | None = None
        phase_advanced = False

        async with self._lock:
            if self._game_over:
                error = "❌ This game is already over."
            elif self._spinning:
                error = "❌ The table is currently resolving the round."
            else:
                player = self._player_by_id(interaction.user.id)
                if player:
                    # Refresh stored interaction — extends the 15-min webhook
                    # window we need to push the showdown strategy ephemeral.
                    self._player_interactions[interaction.user.id] = interaction
                if not player:
                    error = "❌ You're not at this table!"
                elif interaction.user.id not in self._pending_players:
                    error = "❌ You've already acted this round!"
                else:
                    valid = {
                        "preflop": {"bet_4x", "check"},
                        "flop":    {"bet_2x", "check"},
                        "river":   {"bet_1x", "fold"},
                    }
                    if action not in valid.get(self._phase, set()):
                        error = "❌ That action isn't valid right now!"
                    else:
                        phase_map = {"bet_4x": "preflop", "bet_2x": "flop", "bet_1x": "river"}
                        mult_key  = {"bet_4x": "preflop", "bet_2x": "flop", "bet_1x": "river"}
                        play_cost = (
                            player.ante * XTREME_HOLDEM_PLAY_MULTIPLIERS[mult_key[action]]
                            if action in mult_key else 0
                        )
                        if play_cost > 0:
                            result = await self.leaderboard_cog.server_leaderboard.modify_currency(
                                interaction.user.id, -play_cost
                            )
                            if not result["success"]:
                                error = f"❌ You need **{play_cost:,}** more Bucks for this bet!"
                            else:
                                player.play_bet = play_cost
                                player.bet_phase = phase_map[action]
                                self._pending_players.discard(interaction.user.id)
                        elif action == "check":
                            self._pending_players.discard(interaction.user.id)
                        elif action == "fold":
                            player.folded = True
                            self._pending_players.discard(interaction.user.id)

                        if error is None:
                            phase_advanced = not bool(self._pending_players)

        if error:
            return await safe_send_interaction_message(interaction, content=error, ephemeral=True)

        # Determine the NEXT phase this player will face so we can auto-push
        # a tip ephemeral (flop/river). Only players who CHECKED have another
        # decision — any bet action (4x/2x/1x) locks them in and they skip
        # straight to showdown with no further tips needed. Fold also ends
        # their round.
        acted_player = self._player_by_id(interaction.user.id)
        current_phase = self._phase
        next_phase: str | None = None
        if action == "check":
            if current_phase == "preflop":
                next_phase = "flop"
            elif current_phase == "flop":
                next_phase = "river"
            # No auto-push after river check — not a valid action there

        if phase_advanced:
            await self._advance_phase(interaction)
        else:
            embed = self._build_table_embed()
            await safe_edit_interaction_message(interaction, embed=embed, view=self)

        # Push the tip AFTER the main edit/advance so the shared embed is
        # refreshed first and the ephemeral arrives as a followup.
        if acted_player is not None and next_phase is not None:
            await self._push_phase_tip(interaction, acted_player, next_phase)

    async def _advance_phase(self, interaction: discord.Interaction | None):
        """All pending players have acted — advance to the next phase or showdown."""
        should_run_showdown = False

        async with self._lock:
            if self._game_over or self._showdown_started:
                return

            if self._phase == "preflop":
                flop_eligible = [p for p in self.players if not p.folded and p.bet_phase is None]
                if not flop_eligible:
                    should_run_showdown = True
                else:
                    self._phase = "flop"
                    self._pending_players = {p.member.id for p in flop_eligible}

                    embed = self._build_table_embed()
                    if any(
                        p.spin_bet > 0 and not p._spin_triggered
                        and (hole_cards_are_pair(p.hole_cards) or flop_qualifies_for_spin(self.community[:3]))
                        for p in flop_eligible
                    ):
                        embed.add_field(
                            name="🎡 Bonus Spin Xtreme — Qualified!",
                            value="Pocket pair or qualifying flop detected. Bonus spins resolve after the showdown results.",
                            inline=False,
                        )
                    if interaction:
                        await safe_edit_interaction_message(interaction, embed=embed, view=self)
                    elif self.message:
                        await self.message.edit(embed=embed, view=self)

            elif self._phase == "flop":
                river_eligible = [p for p in self.players if not p.folded and p.bet_phase is None]
                if not river_eligible:
                    should_run_showdown = True
                else:
                    self._phase = "river"
                    self._pending_players = {p.member.id for p in river_eligible}
                    embed = self._build_table_embed()
                    if interaction:
                        await safe_edit_interaction_message(interaction, embed=embed, view=self)
                    elif self.message:
                        await self.message.edit(embed=embed, view=self)

            elif self._phase == "river":
                should_run_showdown = True

        if should_run_showdown:
            await self._run_showdown(interaction)

    async def _run_showdown(self, interaction: discord.Interaction | None):
        """Evaluate all hands, pay out, and display the final results."""
        async with self._lock:
            if self._showdown_started:
                return
            self._showdown_started = True
            self._game_over = True
            self._phase = "showdown"
            self._spinning = True
            for child in self.children:
                child.disabled = True

        try:
            d_all = self.dealer_cards + self.community
            d_hand_name, d_score = evaluate_holdem_hand(d_all)
            dealer_qualifies = d_hand_name not in ("high_card",)

            player_results: dict[int, tuple] = {}
            for p in self.players:
                player_results[p.member.id] = await self._resolve_player(
                    p, d_score, d_hand_name, dealer_qualifies
                )

            holdem_display = _get_holdem_hand_display()
            embed = discord.Embed(title="♠️ Xtreme Hold'em — Showdown!", colour=discord.Colour.dark_gold())
            embed.add_field(
                name="Dealer",
                value=f"{format_hand(self.dealer_cards)}\n**{holdem_display.get(d_hand_name, d_hand_name)}**",
                inline=True,
            )
            embed.add_field(name="Community", value=format_hand(self.community), inline=True)
            embed.add_field(name="\u200b", value="\u200b", inline=False)

            qualifying_wheel_hands = {
                "three_of_a_kind", "straight", "flush", "full_house",
                "four_of_a_kind", "straight_flush", "royal_flush",
            }
            spin_pending: list[TablePlayerState] = []
            wheel_pending: list[TablePlayerState] = []

            # Store per-player audit IDs for the final audit lines rebuild
            player_audit_ids: dict[int, str] = {
                p.member.id: player_results[p.member.id][5]['audit_id']
                for p in self.players
            }

            # Collect per-player recap/strategy text to render after player fields
            player_recap: dict[int, str] = {}
            player_strategy: dict[int, str] = {}

            for p in self.players:
                p_hand_name, p_score, result_lines, effective_net, _, _ = player_results[p.member.id]
                host_tag = " 👑" if p.member.id == self.ctx.author.id else ""
                won_base = effective_net > 0
                if p.folded:
                    status_icon = "💀"
                    hand_display = format_hand(p.hole_cards)
                else:
                    status_icon = "🏆" if effective_net > 0 else ("↩️" if effective_net == 0 else "📉")
                    hand_display = (
                        f"{format_hand(p.hole_cards)}\n"
                        f"**{holdem_display.get(p_hand_name, p_hand_name)}**"
                    )
                result_text = "\n".join(result_lines)
                if effective_net > 0:
                    result_text += f"\n💰 Base net: **+{effective_net:,}**"
                elif effective_net == 0 and not p.folded:
                    result_text += "\n↩️ Base: broke even"
                else:
                    result_text += f"\n📉 Base net: **{effective_net:,}**"
                embed.add_field(
                    name=f"{status_icon} {p.member.display_name}{host_tag}",
                    value=f"{hand_display}\n\n{result_text}",
                    inline=True,
                )

                # What Happened (always) + Strategy Tips (only if player opted in with -t)
                recap_text, strategy_text = _build_showdown_tips(
                    p_hand_name=p_hand_name,
                    d_hand_name=d_hand_name,
                    dealer_qualifies=dealer_qualifies,
                    won=won_base,
                    folded=p.folded,
                    play_bet=p.play_bet,
                    ante=p.ante,
                    blind=p.blind,
                    trips_bet=p.trips_bet,
                    spades_bet=p.spades_bet,
                    hcb_bet=p.hcb_bet,
                    hcb_mult=p._hcb_mult,
                    spin_bet=p.spin_bet,
                    spin_triggered=p._spin_triggered,
                    player_cards=p.hole_cards,
                    all_cards=p.hole_cards + self.dealer_cards + self.community,
                    community=self.community,
                )
                if recap_text:
                    player_recap[p.member.id] = recap_text
                if strategy_text and p.show_tips:
                    player_strategy[p.member.id] = strategy_text
                if not p.folded and p.spin_bet > 0 and not p._spin_triggered and (
                    hole_cards_are_pair(p.hole_cards) or flop_qualifies_for_spin(self.community[:3])
                ):
                    spin_pending.append(p)
                if not p.folded and p_score > d_score and p_hand_name in qualifying_wheel_hands:
                    wheel_pending.append(p)

            if interaction:
                await safe_edit_interaction_message(interaction, embed=embed, view=self)
            elif self.message:
                await self.message.edit(embed=embed, view=self)

            # Track bonus payouts per player for the final round-totals summary
            bonus_totals: dict[int, int] = {}
            player_final_balances: dict[int, int] = {
                p.member.id: player_results[p.member.id][4]
                for p in self.players
            }

            for p in spin_pending:
                p._spin_triggered = True
                embed.add_field(name=f"🎡 Bonus Spin — {p.member.display_name}", value="Spinning up...", inline=False)
                spin_field_idx = len(embed.fields) - 1
                if self.message:
                    await self.message.edit(embed=embed, view=self)
                spin_mult = await self._spin_bonus_wheel(p.member.display_name, embed=embed, field_idx=spin_field_idx)
                spin_payout = spin_mult * p.spin_bet
                add_spin = await self.leaderboard_cog.server_leaderboard.modify_currency(p.member.id, spin_payout)
                bonus_totals[p.member.id] = bonus_totals.get(p.member.id, 0) + spin_payout
                player_final_balances[p.member.id] = add_spin['new_balance']
                current_val = embed.fields[spin_field_idx].value
                embed.set_field_at(
                    spin_field_idx,
                    name=embed.fields[spin_field_idx].name,
                    value=f"{current_val}\n**{spin_mult}x** on **{p.spin_bet:,}** bet → **+{spin_payout:,}** Bucks! · Wallet: {add_spin['new_balance']:,}",
                    inline=False,
                )
                if self.message:
                    await self.message.edit(embed=embed, view=self)

            for p in wheel_pending:
                multiplier, _ = await self.leaderboard_cog._get_winnings_multiplier(p.member.id)
                embed.add_field(name=f"🎡 Bonus Wheel — {p.member.display_name}", value="Spinning up...", inline=False)
                wheel_field_idx = len(embed.fields) - 1
                if self.message:
                    await self.message.edit(embed=embed, view=self)
                wheel_result = await self._spin_wheel(p.member.display_name, embed=embed, field_idx=wheel_field_idx)
                wheel_bonus = self.leaderboard_cog._apply_multiplier(wheel_result * p.ante, multiplier)
                add_wheel = await self.leaderboard_cog.server_leaderboard.modify_currency(p.member.id, wheel_bonus)
                bonus_totals[p.member.id] = bonus_totals.get(p.member.id, 0) + wheel_bonus
                player_final_balances[p.member.id] = add_wheel['new_balance']
                current_val = embed.fields[wheel_field_idx].value
                embed.set_field_at(
                    wheel_field_idx,
                    name=embed.fields[wheel_field_idx].name,
                    value=f"{current_val}\n**{wheel_result}x** on **{p.ante:,}** ante → **+{wheel_bonus:,}** Bucks! · Wallet: {add_wheel['new_balance']:,}",
                    inline=False,
                )
                if self.message:
                    await self.message.edit(embed=embed, view=self)

            # Always-on "What Happened" recap — placed after bonus animations so the
            # bonus wheel/spin fields stay anchored right under the player fields.
            if player_recap:
                if len(self.players) == 1:
                    recap_value = next(iter(player_recap.values()))
                else:
                    recap_lines = []
                    for p in self.players:
                        txt = player_recap.get(p.member.id)
                        if not txt:
                            continue
                        indented = txt.replace("\n", "\n  ")
                        recap_lines.append(f"**{p.member.display_name}**\n  {indented}")
                    recap_value = "\n".join(recap_lines)
                if recap_value:
                    embed.add_field(name="💡 What Happened", value=recap_value[:1024], inline=False)

            # Opt-in strategy tips — pushed as ephemerals via each player's
            # own webhook so the shared showdown embed stays clean in
            # multi-player games. Mirrors the preflop/flop/river tip delivery
            # and reuses the rolling tip slot when available so the player
            # sees the strategy recap replace their last phase tip cleanly.
            for p in self.players:
                strat = player_strategy.get(p.member.id)
                if not strat:
                    continue
                inter = self._player_interactions.get(p.member.id)
                tip_embed = discord.Embed(
                    title="🎯 Strategy Tips",
                    description=strat[:4000],
                    colour=discord.Colour.dark_gold(),
                )
                existing = self._tip_messages.get(p.member.id)
                try:
                    if existing is not None:
                        try:
                            await existing.edit(embed=tip_embed)
                            continue
                        except (discord.NotFound, discord.HTTPException):
                            self._tip_messages.pop(p.member.id, None)
                    if inter is None:
                        continue
                    sent = await inter.followup.send(embed=tip_embed, ephemeral=True)
                    if sent is not None:
                        self._tip_messages[p.member.id] = sent
                except discord.HTTPException:
                    logger.exception(
                        "XH showdown strategy followup failed (uid=%s)", p.member.id,
                    )
                except Exception:
                    logger.exception(
                        "XH showdown strategy unexpected error (uid=%s)", p.member.id,
                    )

            # Round totals — only shown if any bonuses fired, clarifies true net per player
            if bonus_totals:
                total_lines = []
                for p in self.players:
                    if p.folded:
                        continue
                    _, _, _, base_net, _, _ = player_results[p.member.id]
                    bonus = bonus_totals.get(p.member.id, 0)
                    grand_net = base_net + bonus
                    wallet = player_final_balances[p.member.id]
                    icon = "💰" if grand_net > 0 else ("↩️" if grand_net == 0 else "📉")
                    net_str = f"{'+' if grand_net > 0 else ''}{grand_net:,}"
                    base_str = f"{'+' if base_net >= 0 else ''}{base_net:,}"
                    bonus_str = f" + Bonuses **+{bonus:,}**" if bonus else ""
                    total_lines.append(
                        f"{icon} **{p.member.display_name}**: Base {base_str}{bonus_str} → **{net_str} total** · 💳 {wallet:,}"
                    )
                if total_lines:
                    embed.add_field(
                        name="📊 Round Totals",
                        value="\n".join(total_lines),
                        inline=False,
                    )
                    if self.message:
                        await self.message.edit(embed=embed, view=self)

            # Build final audit lines — include bonus totals so the ID reflects the full outcome
            audit_lines = []
            for p in self.players:
                _, _, _, base_net, _, _ = player_results[p.member.id]
                audit_id = player_audit_ids[p.member.id]
                bonus = bonus_totals.get(p.member.id, 0)
                if bonus:
                    grand = base_net + bonus
                    audit_lines.append(
                        f"<@{p.member.id}>: `{audit_id}` (base {base_net:+,} + bonuses +{bonus:,} = **{grand:+,}**)"
                    )
                else:
                    audit_lines.append(f"<@{p.member.id}>: `{audit_id}` ({base_net:+,})")

            embed.add_field(
                name="🧾 Transaction IDs",
                value="\n".join(audit_lines),
                inline=False,
            )
            if self.message:
                await self.message.edit(embed=embed, view=self)

            _showdown_error = False
        except Exception:
            _showdown_error = True
            import logging
            logger = logging.getLogger(__name__)
            logger.exception("Xtreme Hold'em table showdown failed; cleaning up active players")
            # Resolution failed before or during hand payouts — refund everyone.
            for p in self.players:
                try:
                    refund = p.total_wagered + p.play_bet
                    if refund > 0:
                        await self.leaderboard_cog.server_leaderboard.modify_currency(p.member.id, refund)
                except Exception:
                    logger.exception("XH showdown emergency refund failed for user=%s", p.member.id)
            error_embed = discord.Embed(
                title="♠️ Xtreme Hold'em — Resolution Error",
                description="The table hit an error while resolving. All wagers have been refunded.",
                colour=discord.Colour.red(),
            )
            try:
                if interaction:
                    await safe_edit_interaction_message(interaction, embed=error_embed, view=self)
                elif self.message:
                    await self.message.edit(embed=error_embed, view=self)
            except Exception:
                logger.exception("Failed to post Xtreme Hold'em resolution error embed")
        finally:
            self._spinning = False
            if _showdown_error:
                self._cleanup_active_players()
            self.stop()

        # Transition to the continue view OUTSIDE the resolution try/except.
        # If this fails (e.g. Discord 503), the hand results are already
        # committed and correct — we just can't start the next round.
        if not _showdown_error:
            try:
                await self._transition_to_continue(player_results, embed)
            except Exception:
                import logging
                logger = logging.getLogger(__name__)
                logger.exception("XH continue transition failed after successful showdown")
                self._cleanup_active_players()
                try:
                    if self.message:
                        close_embed = discord.Embed(
                            title="♠️ Xtreme Hold'em — Table Closed",
                            description=(
                                "Round results are final (see above), but the table couldn't start the next round "
                                "due to a Discord error. Start a new game with `!xh`."
                            ),
                            colour=discord.Colour.orange(),
                        )
                        await self.message.edit(embed=close_embed, view=None)
                except Exception:
                    pass

    async def _resolve_player(
        self, p: TablePlayerState, d_score: int, d_hand_name: str, dealer_qualifies: bool
    ) -> tuple:
        """Resolve one player vs dealer. Returns (p_hand_name, p_score, result_lines, net, new_balance, audit_result)."""
        multiplier, _ = await self.leaderboard_cog._get_winnings_multiplier(p.member.id)
        actual_wagered = p.total_wagered + p.play_bet
        result_lines: list[str] = []
        total_payout = 0

        if p.folded:
            result_lines.append("💀 Folded — Ante + X-tra Bonus lost")
            if p.hcb_bet > 0 and p._hcb_mult > 0:
                hcb_profit = int(p.hcb_bet * p._hcb_mult)
                total_payout += hcb_profit + p.hcb_bet
                result_lines.append(f"🃏 HCB: **{p._hcb_mult}:1** (+{hcb_profit:,})")
            elif p.hcb_bet:
                result_lines.append("🃏 HCB: **LOSS**")
            net = total_payout - actual_wagered
            if total_payout > 0:
                add_r = await self.leaderboard_cog.server_leaderboard.modify_currency(p.member.id, total_payout)
                new_balance = add_r['new_balance']
            else:
                new_balance = p.deduct_result['new_balance']
            await self.leaderboard_cog.server_leaderboard.record_game_result(p.member.id, "xtremeholdem", False)
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=p.member.id,
                user_identity=self.leaderboard_cog._get_audit_identity(p.member),
                game_key="xtremeholdem",
                amount_delta=net,
                balance_before=p.deduct_result['previous_balance'],
                balance_after=new_balance,
                outcome="loss_fold",
            )
            return "fold", 0, result_lines, net, new_balance, audit_result

        p_all = p.hole_cards + self.community
        p_hand_name, p_score = evaluate_holdem_hand(p_all)

        # Play bet
        if p.play_bet > 0:
            if p_score > d_score:
                total_payout += p.play_bet * 2
                result_lines.append(f"Play: **WIN** (+{p.play_bet:,})")
            elif p_score < d_score:
                result_lines.append(f"Play: **LOSS**")
            else:
                total_payout += p.play_bet
                result_lines.append("Play: **PUSH**")

        # Ante
        if dealer_qualifies:
            if p_score > d_score:
                total_payout += p.ante * 2
                result_lines.append(f"Ante: **WIN** (+{p.ante:,})")
            elif p_score < d_score:
                result_lines.append(f"Ante: **LOSS**")
            else:
                total_payout += p.ante
                result_lines.append("Ante: **PUSH**")
        else:
            total_payout += p.ante
            result_lines.append("Ante: **PUSH** (dealer no qualify)")

        # X-tra Bonus — pays bonus on Straight+ only; otherwise pushes on win
        xtra_mult = XTREME_HOLDEM_BLIND_PAYTABLE.get(p_hand_name, 0)
        if p_score > d_score:
            if xtra_mult > 0:
                total_payout += int(p.blind * xtra_mult) + p.blind
                result_lines.append(f"X-tra: **{xtra_mult}x** (+{int(p.blind * xtra_mult):,})")
            else:
                # No bonus — just push (return the blind bet)
                total_payout += p.blind
                result_lines.append("X-tra: **PUSH** (no bonus hand)")
        elif p_score < d_score:
            result_lines.append("X-tra: **LOSS**")
        else:
            total_payout += p.blind
            result_lines.append("X-tra: **PUSH**")

        # Player Bonus
        if p.trips_bet > 0:
            pb_mult = XTREME_HOLDEM_PLAYER_BONUS_PAYTABLE.get(p_hand_name, 0)
            if pb_mult > 0:
                pb_profit = int(p.trips_bet * pb_mult)
                total_payout += pb_profit + p.trips_bet
                result_lines.append(f"🃏 PB: **{pb_mult}:1** (+{pb_profit:,})")
            else:
                result_lines.append("🃏 PB: **LOSS**")

        # Spadez
        if p.spades_bet > 0:
            spade_count = sum(
                1 for c in p.hole_cards + self.dealer_cards + self.community
                if c['suit'] == '♠️'
            )
            sp_mult = XTREME_HOLDEM_SPADES_PAYTABLE.get(spade_count, 0)
            if sp_mult > 0:
                sp_profit = int(p.spades_bet * sp_mult)
                total_payout += sp_profit + p.spades_bet
                result_lines.append(f"♠️ Spadez: **{spade_count}♠ {sp_mult}:1** (+{sp_profit:,})")
            else:
                result_lines.append(f"♠️ Spadez: {spade_count}♠ — **LOSS**")

        # Hole Card Bonus
        if p.hcb_bet > 0:
            if p._hcb_mult > 0:
                hcb_profit = int(p.hcb_bet * p._hcb_mult)
                total_payout += hcb_profit + p.hcb_bet
                result_lines.append(f"🃏 HCB: **{p._hcb_mult}:1** (+{hcb_profit:,})")
            else:
                result_lines.append("🃏 HCB: **LOSS**")

        # Bonus Spin note
        if p.spin_bet > 0:
            if p._spin_triggered:
                result_lines.append("🎡 Spin: Already settled!")
            elif hole_cards_are_pair(p.hole_cards) or flop_qualifies_for_spin(self.community[:3]):
                result_lines.append("🎡 Spin: **TRIGGERED!** →")
            else:
                result_lines.append("🎡 Spin: **LOSS**")

        # Apply multiplier to net profit
        net_before = total_payout - actual_wagered
        effective_net = (
            self.leaderboard_cog._apply_multiplier(net_before, multiplier)
            if net_before > 0 else net_before
        )
        effective_payout = actual_wagered + effective_net if effective_net > 0 else total_payout
        won = effective_net > 0

        if effective_payout > 0:
            add_r = await self.leaderboard_cog.server_leaderboard.modify_currency(p.member.id, effective_payout)
            new_balance = add_r['new_balance']
        else:
            new_balance = p.deduct_result['new_balance']

        await self.leaderboard_cog.server_leaderboard.record_game_result(p.member.id, "xtremeholdem", won)
        audit_result = await self.leaderboard_cog._record_audited_transaction(
            user_id=p.member.id,
            user_identity=self.leaderboard_cog._get_audit_identity(p.member),
            game_key="xtremeholdem",
            amount_delta=effective_net,
            balance_before=p.deduct_result['previous_balance'],
            balance_after=new_balance,
            outcome=f"{'win' if won else 'loss'}_{p_hand_name}",
        )
        return p_hand_name, p_score, result_lines, effective_net, new_balance, audit_result

    async def _spin_wheel(self, player_name: str = "", *, embed: discord.Embed | None = None, field_idx: int | None = None) -> int:
        """Animate the bonus wheel and return the winning multiplier."""
        labels, _mults, winner_idx, winning_mult = _build_wheel_layout(
            XTREME_HOLDEM_WHEEL_SEGMENTS, self.rng,
        )
        name_tag = f" — {player_name}" if player_name else ""
        if self.message:
            await _animate_spinning_wheel(
                self.message, labels, winner_idx,
                f"Bonus Wheel Spinning{name_tag}...",
                f"Bonus Wheel{name_tag} — {labels[winner_idx]}!",
                self.rng,
                embed=embed, field_idx=field_idx,
            )
        return winning_mult

    async def _spin_bonus_wheel(self, player_name: str = "", *, embed: discord.Embed | None = None, field_idx: int | None = None) -> int:
        """Animate the Bonus Spin Xtreme wheel and return the winning multiplier."""
        labels, _mults, winner_idx, winning_mult = _build_wheel_layout(
            XTREME_HOLDEM_SPIN_SEGMENTS, self.rng,
        )
        name_tag = f" — {player_name}" if player_name else ""
        if self.message:
            await _animate_spinning_wheel(
                self.message, labels, winner_idx,
                f"Bonus Spin Xtreme{name_tag} — Spinning!",
                f"Bonus Spin Xtreme{name_tag} — {labels[winner_idx]}!",
                self.rng,
                embed=embed, field_idx=field_idx,
            )
        return winning_mult

    async def on_timeout(self):
        async with self._lock:
            if self._showdown_started or self._game_over:
                return
            self._game_over = True
            self._phase = "showdown"
            for uid in list(self._pending_players):
                p = self._player_by_id(uid)
                if p and not p.folded:
                    p.folded = True
            self._pending_players.clear()
        await self._run_showdown(None)


# ── Continue System (persistent tables) ─────────────────────────────────


class XtremeHoldemContinueJoinModal(discord.ui.Modal, title="Join Xtreme Hold'em Table"):
    """Modal for a new player to join during the between-rounds continue phase."""

    ante_input = discord.ui.TextInput(
        label="Ante Amount", placeholder="e.g. 100", min_length=1, max_length=12,
    )
    trips_input = discord.ui.TextInput(
        label="Player Bonus (optional)", placeholder="0 to skip",
        required=False, max_length=12,
    )
    spades_input = discord.ui.TextInput(
        label="Spadez side bet (optional)", placeholder="0 to skip",
        required=False, max_length=12,
    )
    hcb_input = discord.ui.TextInput(
        label="Hole Card Bonus (optional)", placeholder="0 to skip",
        required=False, max_length=12,
    )
    spin_input = discord.ui.TextInput(
        label="Bonus Spin Xtreme (optional)", placeholder="0 to skip",
        required=False, max_length=12,
    )

    def __init__(self, continue_view: 'XtremeHoldemContinueView'):
        super().__init__()
        self.continue_view = continue_view

    async def on_submit(self, interaction: discord.Interaction):
        cv = self.continue_view
        lb = cv.leaderboard_cog

        def _parse_opt(field, name):
            raw = (field.value or "0").strip()
            if not raw or raw == "0":
                return 0, None
            try:
                n = int(raw)
            except ValueError:
                return None, f"❌ Invalid `{name}` amount."
            if n < 0:
                return None, f"❌ `{name}` cannot be negative."
            return n, None

        try:
            ante = int(self.ante_input.value.strip())
        except ValueError:
            return await safe_send_interaction_message(
                interaction, content="❌ Invalid ante amount.", ephemeral=True
            )
        if ante <= 0:
            return await safe_send_interaction_message(
                interaction, content="❌ Ante must be at least 1 Bot Buck!", ephemeral=True
            )

        trips_bet, err = _parse_opt(self.trips_input, "Player Bonus")
        if err:
            return await safe_send_interaction_message(interaction, content=err, ephemeral=True)
        spades_bet, err = _parse_opt(self.spades_input, "Spadez")
        if err:
            return await safe_send_interaction_message(interaction, content=err, ephemeral=True)
        hcb_bet, err = _parse_opt(self.hcb_input, "HCB")
        if err:
            return await safe_send_interaction_message(interaction, content=err, ephemeral=True)
        spin_bet, err = _parse_opt(self.spin_input, "Bonus Spin")
        if err:
            return await safe_send_interaction_message(interaction, content=err, ephemeral=True)

        total_cost = ante * 2 + trips_bet + spades_bet + hcb_bet + spin_bet

        async with cv._lock:
            if cv._started or cv._cancelled:
                return await safe_send_interaction_message(
                    interaction, content="❌ This table is no longer accepting players.", ephemeral=True
                )
            if interaction.user.id in {p.member.id for p in cv.players}:
                return await safe_send_interaction_message(
                    interaction, content="❌ You're already seated at this table!", ephemeral=True
                )
            seats_used = len(cv.players) + len(cv._pending)
            if seats_used >= XH_TABLE_MAX_PLAYERS:
                return await safe_send_interaction_message(
                    interaction, content="❌ The table is full!", ephemeral=True
                )
            if interaction.user.id in cv.xh_cog._active_xtreme_players:
                return await safe_send_interaction_message(
                    interaction, content="❌ You already have an active Xtreme Hold'em game!", ephemeral=True
                )
            deduct_result = await lb.server_leaderboard.modify_currency(interaction.user.id, -total_cost)
            if not deduct_result["success"]:
                return await safe_send_interaction_message(
                    interaction,
                    content=f"❌ You need **{total_cost:,}** Bot Bucks to join!",
                    ephemeral=True,
                )
            player = TablePlayerState(
                interaction.user, ante, trips_bet, spades_bet, hcb_bet, spin_bet, deduct_result
            )
            cv.players.append(player)
            cv.xh_cog._active_xtreme_players.add(interaction.user.id)
            cv._entry_interactions[interaction.user.id] = interaction
            cv._start_lobby_timer()

        if cv.message:
            await cv.message.edit(embed=cv._build_lobby_embed(), view=cv)
        join_desc = f"**{total_cost:,}** Bucks deducted."
        if cv.message and hasattr(cv.message, "jump_url"):
            join_desc += f"\n🔗 [Jump to table]({cv.message.jump_url})"
        join_embed = discord.Embed(
            title="✅ Joined the table!",
            description=join_desc,
            colour=discord.Colour.green(),
        )
        await safe_send_interaction_message(
            interaction, embed=join_embed, ephemeral=True,
        )
        cv._ack_interactions.append(interaction)


class XtremeHoldemContinueView(discord.ui.View):
    """Between-rounds view for persistent Xtreme Hold'em tables."""

    def __init__(self, leaderboard_cog, xh_cog, ctx,
                 previous_players: list[TablePlayerState],
                 audit_ids: dict[int, str], *, rng):
        super().__init__(timeout=XH_CONTINUE_TIMEOUT)
        self.leaderboard_cog = leaderboard_cog
        self.xh_cog = xh_cog
        self.ctx = ctx
        self.rng = rng
        self.message = None

        # Committed players ready for next round
        self.players: list[TablePlayerState] = []
        self._started = False
        self._cancelled = False
        self._lock = asyncio.Lock()
        self._throttle_hits: dict[int, int] = {}  # uid -> consecutive throttle hits (reset on deal)

        # Previous round tracking
        self._pending: set[int] = {p.member.id for p in previous_players}
        self._previous_bets: dict[int, tuple] = {
            p.member.id: (p.ante, p.trips_bet, p.spades_bet, p.hcb_bet, p.spin_bet)
            for p in previous_players
        }
        self._previous_members: dict[int, object] = {
            p.member.id: p.member for p in previous_players
        }
        self._previous_tips: dict[int, bool] = {
            p.member.id: p.show_tips for p in previous_players
        }
        self._previous_blind: dict[int, bool] = {
            p.member.id: False for p in previous_players
        }
        self._audit_ids: dict[int, str] = audit_ids

        # Most-recent interaction per player id — used by the table view to
        # push per-player preflop tips via each interaction's 15-minute webhook
        # window. Populated on Continue / Join / Deal clicks.
        self._entry_interactions: dict[int, discord.Interaction] = {}
        # Interactions whose ephemeral "✅ Joined the table!" / "♻️ Continuing!"
        # acks should be cleared when the next round actually deals, so players
        # don't keep a stale popup in their tray during play.
        self._ack_interactions: list[discord.Interaction] = []

        # Timer
        self._lobby_timer_task: asyncio.Task | None = None
        self._lobby_start_time: float | None = None

    # ── Timer (reuses lobby pattern) ─────────────────────────────────

    def _cancel_timer(self):
        if self._lobby_timer_task and not self._lobby_timer_task.done():
            self._lobby_timer_task.cancel()
        self._lobby_timer_task = None
        self._lobby_start_time = None

    def _start_lobby_timer(self):
        self._cancel_timer()
        self._lobby_start_time = asyncio.get_running_loop().time()
        self._lobby_timer_task = asyncio.create_task(self._run_timer())

    def stop(self):
        self._cancel_timer()
        super().stop()

    async def _run_timer(self):
        try:
            for _ in range(XH_CONTINUE_TIMEOUT):
                await asyncio.sleep(1)
                if self._started or self._cancelled:
                    return
                if not self.message:
                    continue
                try:
                    await self.message.edit(embed=self._build_lobby_embed())
                except discord.HTTPException:
                    pass
                except Exception:
                    logger.exception("XH continue timer tick failed (players=%d)", len(self.players))
                # Re-check after the (possibly slow) edit so an in-flight lobby
                # embed can't land after _launch_game replaced it with the table.
                if self._started or self._cancelled:
                    return
        except asyncio.CancelledError:
            pass

    # ── Embed ────────────────────────────────────────────────────────

    def _build_lobby_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title="♠️ Xtreme Hold'em — Next Round?",
            colour=discord.Colour.blurple(),
        )

        if self._lobby_start_time is not None:
            elapsed = asyncio.get_running_loop().time() - self._lobby_start_time
            remaining = max(0.0, XH_CONTINUE_TIMEOUT - elapsed)
            filled = int(DEFAULT_PROGRESS_BAR_LENGTH * (remaining / XH_CONTINUE_TIMEOUT))
            bar = "█" * filled + "░" * (DEFAULT_PROGRESS_BAR_LENGTH - filled)
            display_secs = max(0, int(remaining + 0.999))
            timer_line = f"\n\n⏱️ `{bar}` **{display_secs}s** — auto-deals or closes"
        else:
            timer_line = ""

        embed.description = (
            f"**{len(self.players)}** committed · **{len(self._pending)}** deciding"
            f"{timer_line}\n\n"
            "♻️ **Continue** — re-up with same bets\n"
            "🪑 **Join** — new player enters bets\n"
            "🚪 **Leave** — cash out and get your audit ID\n"
            "🃏 **Deal** — start the next round"
        )

        if self.players:
            committed_lines = []
            for p in self.players:
                sides = []
                if p.trips_bet:  sides.append(f"PB:{p.trips_bet:,}")
                if p.spades_bet: sides.append(f"♠:{p.spades_bet:,}")
                if p.hcb_bet:    sides.append(f"HCB:{p.hcb_bet:,}")
                if p.spin_bet:   sides.append(f"BSX:{p.spin_bet:,}")
                if p.blind_4x:   sides.append("🎲4x")
                side_str = f" · {' · '.join(sides)}" if sides else ""
                committed_lines.append(
                    f"✅ **{p.member.display_name}** — Ante: **{p.ante:,}**{side_str}"
                )
            embed.add_field(
                name=f"Committed ({len(self.players)})",
                value="\n".join(committed_lines),
                inline=False,
            )

        if self._pending:
            pending_lines = []
            for uid in self._pending:
                member = self._previous_members.get(uid)
                name = member.display_name if member else f"User {uid}"
                blind_tag = " · 🎲4x" if self._previous_blind.get(uid, False) else ""
                pending_lines.append(f"⏳ **{name}** — deciding...{blind_tag}")
            embed.add_field(
                name=f"Deciding ({len(self._pending)})",
                value="\n".join(pending_lines),
                inline=False,
            )

        embed.set_footer(text="Any committed player can Deal · Table auto-deals at timeout · 🎲 Blind 4x: bet before seeing cards")
        return embed

    # ── Deal / launch ────────────────────────────────────────────────

    async def _clear_ack_messages(self) -> None:
        """Delete stashed '✅ Joined' / '♻️ Continuing!' ephemerals.

        Called when the next round deals so players don't keep a stale ack
        popup in their ephemeral tray during play. Best-effort — any delete
        failure is swallowed.
        """
        for ack_inter in self._ack_interactions:
            try:
                await ack_inter.delete_original_response()
            except (discord.NotFound, discord.HTTPException):
                pass
            except Exception:
                logger.exception("XH continue ack cleanup unexpected error")
        self._ack_interactions.clear()

    async def _launch_game(self, interaction):
        """Deal cards and start a new round with committed players."""
        self._cancel_timer()  # Belt-and-suspenders: ensure no timer edits race with the table embed
        self.xh_cog.record_deal(self.ctx.channel.id)
        logger.info("XH continue launching next round (players=%d)", len(self.players))
        await self._clear_ack_messages()
        suits = ['♠️', '♥️', '♣️', '♦️']
        ranks = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
        deck = [{'rank': r, 'suit': s} for s in suits for r in ranks]
        self.rng.shuffle(deck)

        for p in self.players:
            p.hole_cards = [deck.pop(), deck.pop()]
            if p.hcb_bet > 0:
                p._hcb_mult = evaluate_hole_card_bonus(p.hole_cards[0], p.hole_cards[1])

        dealer_cards = [deck.pop(), deck.pop()]
        community = [deck.pop() for _ in range(5)]

        table_view = XtremeHoldemTableView(
            self.leaderboard_cog, self.xh_cog, self.ctx,
            self.players, dealer_cards, community, rng=self.rng,
        )
        # Commit blind-4x players: lock in their play bet and remove from pending
        await table_view._process_blind_bets()
        table_view.message = self.message
        embed = table_view._build_table_embed()
        edited = False
        if interaction is not None:
            result = await safe_edit_interaction_message(interaction, embed=embed, view=table_view)
            edited = result is not None
        if not edited and self.message:
            try:
                await self.message.edit(embed=embed, view=table_view)
            except discord.HTTPException:
                logger.exception("XH continue fallback message.edit failed")
                raise

        # Auto-push preflop tip to every opted-in player we have a fresh
        # interaction for — Deal clicker + everyone who clicked Continue or
        # joined via the Continue-lobby Join modal.
        await table_view.push_initial_preflop_tips(interaction, self._entry_interactions)

        # If all players were blind-4x, preflop is already resolved — advance now.
        if not table_view._pending_players:
            await table_view._advance_phase(None)

    def _cleanup_remaining(self):
        """Remove all remaining players from the active set."""
        for uid in self._pending:
            self.xh_cog._active_xtreme_players.discard(uid)
        for p in self.players:
            self.xh_cog._active_xtreme_players.discard(p.member.id)

    # ── Buttons ──────────────────────────────────────────────────────

    @discord.ui.button(label="♻️ Continue", style=discord.ButtonStyle.success, row=0)
    async def continue_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = interaction.user.id
        async with self._lock:
            if self._started:
                return await safe_send_interaction_message(
                    interaction, content="❌ The next round has already started.", ephemeral=True
                )
            if uid not in self._pending:
                return await safe_send_interaction_message(
                    interaction, content="❌ You weren't at this table last round. Use **Join** instead.", ephemeral=True
                )
            bets = self._previous_bets[uid]
            ante, trips_bet, spades_bet, hcb_bet, spin_bet = bets
            was_blind = self._previous_blind.get(uid, False)
            blind_cost = ante * 4 if was_blind else 0
            total_cost = ante * 2 + trips_bet + spades_bet + hcb_bet + spin_bet + blind_cost

            deduct_result = await self.leaderboard_cog.server_leaderboard.modify_currency(uid, -total_cost)
            if not deduct_result["success"]:
                return await safe_send_interaction_message(
                    interaction,
                    content=(
                        f"❌ You need **{total_cost:,}** Bucks to continue with the same bets. "
                        f"Click **Leave** and **Join** with lower bets instead."
                    ),
                    ephemeral=True,
                )

            # Reuse the member object from previous round
            member = self._previous_members[uid]
            player = TablePlayerState(
                member, ante, trips_bet, spades_bet, hcb_bet, spin_bet, deduct_result,
                show_tips=self._previous_tips.get(uid, False),
            )
            player.blind_4x = was_blind
            if was_blind:
                player.total_wagered += blind_cost
            self.players.append(player)
            self._pending.discard(uid)
            self._entry_interactions[uid] = interaction
            self._start_lobby_timer()

        blind_note = " (incl. 🎲 Blind 4x)" if was_blind else ""
        continue_embed = discord.Embed(
            title="♻️ Continuing!",
            description=f"**{total_cost:,}** Bucks deducted for the next round.{blind_note}",
            colour=discord.Colour.green(),
        )
        await safe_send_interaction_message(
            interaction, embed=continue_embed, ephemeral=True,
        )
        self._ack_interactions.append(interaction)
        if self.message:
            await self.message.edit(embed=self._build_lobby_embed(), view=self)

    @discord.ui.button(label="🪑 Join Table", style=discord.ButtonStyle.primary, row=0)
    async def join_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self._started:
            return await safe_send_interaction_message(
                interaction, content="❌ The next round has already started.", ephemeral=True
            )
        if interaction.user.id in self._pending:
            return await safe_send_interaction_message(
                interaction, content="❌ You were at this table last round — use **Continue** instead.", ephemeral=True
            )
        if interaction.user.id in {p.member.id for p in self.players}:
            return await safe_send_interaction_message(
                interaction, content="❌ You're already committed for the next round!", ephemeral=True
            )
        await safe_send_interaction_modal(interaction, XtremeHoldemContinueJoinModal(self))

    @discord.ui.button(label="🚪 Leave", style=discord.ButtonStyle.danger, row=0)
    async def leave_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = interaction.user.id
        refund_amount = 0
        audit_id = self._audit_ids.get(uid)
        table_now_empty = False

        async with self._lock:
            if self._cancelled:
                return await safe_send_interaction_message(
                    interaction, content="❌ This table is already closed.", ephemeral=True
                )
            if self._started:
                return await safe_send_interaction_message(
                    interaction, content="❌ The next round has already started.", ephemeral=True
                )

            # Check if committed (need refund)
            committed_player = next((p for p in self.players if p.member.id == uid), None)
            if committed_player:
                refund_amount = committed_player.total_wagered
                self.players.remove(committed_player)
            elif uid in self._pending:
                self._pending.discard(uid)
            else:
                return await safe_send_interaction_message(
                    interaction, content="❌ You're not at this table.", ephemeral=True
                )

            self.xh_cog._active_xtreme_players.discard(uid)

            # CRITICAL: claim cancellation atomically inside the lock so on_timeout
            # and any other handler can't race and create a phantom continue view.
            if not self.players and not self._pending:
                self._cancelled = True
                table_now_empty = True

        # Outside the lock: stop() touches asyncio tasks; safe to call post-release
        if table_now_empty:
            try:
                self.stop()
            except Exception:
                logger.exception("XH continue stop() during leave failed")
            logger.info("XH continue closed via Leave (uid=%s)", uid)

        # Refund if they had committed
        if refund_amount > 0:
            await self.leaderboard_cog.server_leaderboard.modify_currency(uid, refund_amount)

        # Send ephemeral with audit ID
        desc_lines = []
        if refund_amount > 0:
            desc_lines.append(f"💰 Refunded **{refund_amount:,}** Bucks (next-round bet).")
        if audit_id:
            desc_lines.append(f"🧾 Last round transaction: `{audit_id}`")
        leave_embed = discord.Embed(
            title="🚪 You've Left the Table",
            description="\n".join(desc_lines) if desc_lines else "See you next time!",
            colour=discord.Colour.orange(),
        )
        await safe_send_interaction_message(interaction, embed=leave_embed, ephemeral=True)

        # Update the continue-view message
        if table_now_empty:
            if self.message:
                embed = discord.Embed(
                    title="♠️ Xtreme Hold'em — Table Closed",
                    description="Everyone has left. The table is closed.",
                    colour=discord.Colour.greyple(),
                )
                try:
                    await self.message.edit(embed=embed, view=None)
                except discord.HTTPException:
                    logger.exception("XH continue close message edit failed")
        elif self.message:
            try:
                await self.message.edit(embed=self._build_lobby_embed(), view=self)
            except discord.HTTPException:
                logger.exception("XH continue lobby refresh edit failed")

    @discord.ui.button(label="🎲 Blind 4x", style=discord.ButtonStyle.secondary, row=1)
    async def blind_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = interaction.user.id
        async with self._lock:
            if self._started or self._cancelled:
                return await safe_send_interaction_message(
                    interaction, content="❌ Too late to change bets.", ephemeral=True
                )
            # Committed player — deduct blind cost now (one-way, no toggle back)
            player = next((p for p in self.players if p.member.id == uid), None)
            if player:
                if player.blind_4x:
                    return await safe_send_interaction_message(
                        interaction,
                        content="🎲 You're already going blind on this hand — no backing out!",
                        ephemeral=True,
                    )
                blind_cost = player.ante * 4
                result = await self.leaderboard_cog.server_leaderboard.modify_currency(uid, -blind_cost)
                if not result["success"]:
                    return await safe_send_interaction_message(
                        interaction,
                        content=f"❌ You need **{blind_cost:,}** more Bucks for a blind 4x bet.",
                        ephemeral=True,
                    )
                player.blind_4x = True
                player.total_wagered += blind_cost
            elif uid in self._pending:
                # Pending player — cost included at continue time; one-way opt-in only
                if self._previous_blind.get(uid, False):
                    return await safe_send_interaction_message(
                        interaction,
                        content="🎲 You're already going blind on this hand — no backing out!",
                        ephemeral=True,
                    )
                self._previous_blind[uid] = True
            else:
                return await safe_send_interaction_message(
                    interaction, content="❌ You're not at this table.", ephemeral=True
                )

        await safe_send_interaction_message(
            interaction,
            content="🎲 **Blind 4x locked in!** You'll auto-bet 4x and won't see your cards until showdown. 🤫",
            ephemeral=True,
        )
        if self.message:
            await self.message.edit(embed=self._build_lobby_embed(), view=self)

    @discord.ui.button(label="🃏 Deal", style=discord.ButtonStyle.primary, row=1)
    async def deal_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        # Anti-spam throttle: after several rapid rounds, enforce a minimum gap.
        # Checked before the lock so it doesn't block other players.
        wait = self.xh_cog.check_deal_throttle(self.ctx.channel.id)
        if wait > 0:
            # First throttle hit is free; subsequent ones count as cooldown spam.
            uid = interaction.user.id
            throttle_hits = self._throttle_hits.get(uid, 0) + 1
            self._throttle_hits[uid] = throttle_hits
            msg = f"⏳ Table cooldown — wait **{wait}s** before dealing again."
            if throttle_hits > 1:
                spam_applied = await self.leaderboard_cog._check_and_maybe_apply_spam_penalty(uid)
                if spam_applied:
                    msg += "\n⚠️ **Spam penalty applied!** Your winnings are temporarily reduced."
            return await safe_send_interaction_message(
                interaction, content=msg, ephemeral=True,
            )
        async with self._lock:
            if self._started:
                return await safe_send_interaction_message(
                    interaction, content="⌛ Already dealing — hang tight.", ephemeral=True
                )
            if self._cancelled:
                return await safe_send_interaction_message(
                    interaction, content="❌ The table was cancelled.", ephemeral=True
                )
            uid = interaction.user.id
            is_committed = uid in {p.member.id for p in self.players}
            is_pending = uid in self._pending

            # Solo shortcut: if the player is pending (hasn't clicked Continue)
            # and they're the only person at the table, auto-continue them so
            # they can play with one click instead of two.
            if not is_committed and is_pending and not self.players and len(self._pending) == 1:
                bets = self._previous_bets[uid]
                ante, trips_bet, spades_bet, hcb_bet, spin_bet = bets
                was_blind = self._previous_blind.get(uid, False)
                blind_cost = ante * 4 if was_blind else 0
                total_cost = ante * 2 + trips_bet + spades_bet + hcb_bet + spin_bet + blind_cost

                deduct_result = await self.leaderboard_cog.server_leaderboard.modify_currency(uid, -total_cost)
                if not deduct_result["success"]:
                    return await safe_send_interaction_message(
                        interaction,
                        content=f"❌ You need **{total_cost:,}** Bucks to continue. Click **Leave** and **Join** with lower bets.",
                        ephemeral=True,
                    )
                member = self._previous_members[uid]
                player = TablePlayerState(
                    member, ante, trips_bet, spades_bet, hcb_bet, spin_bet, deduct_result,
                    show_tips=self._previous_tips.get(uid, False),
                )
                player.blind_4x = was_blind
                if was_blind:
                    player.total_wagered += blind_cost
                self.players.append(player)
                self._pending.discard(uid)
                is_committed = True

            if not is_committed:
                return await safe_send_interaction_message(
                    interaction, content="❌ Only committed players can deal.", ephemeral=True
                )
            if not self.players:
                return await safe_send_interaction_message(
                    interaction, content="❌ No players committed yet.", ephemeral=True
                )
            self._started = True
            self._cancel_timer()
            # Stash the dealer's click — this is their freshest interaction and
            # will be used to push their preflop tip after cards are dealt.
            self._entry_interactions[interaction.user.id] = interaction

            # Clean up pending players who didn't commit
            for uid in self._pending:
                self.xh_cog._active_xtreme_players.discard(uid)
            self._pending.clear()

        await safe_defer_interaction(interaction)
        self.stop()
        await self._safe_launch(interaction)

    async def _safe_launch(self, interaction: discord.Interaction | None) -> None:
        """Wrap _launch_game with error handling — same rationale as the lobby view."""
        try:
            await self._launch_game(interaction)
        except Exception:
            logger.exception("XH continue _launch_game failed (players=%d)", len(self.players))
            try:
                for p in list(self.players):
                    await self.leaderboard_cog.server_leaderboard.modify_currency(
                        p.member.id, p.total_wagered
                    )
                    self.xh_cog._active_xtreme_players.discard(p.member.id)
                self.players.clear()
            except Exception:
                logger.exception("XH continue emergency refund failed")
            err_embed = discord.Embed(
                title="♠️ Xtreme Hold'em — Error",
                description="The next round hit an error while starting and has been closed. All bets refunded.",
                colour=discord.Colour.red(),
            )
            try:
                if self.message:
                    await self.message.edit(embed=err_embed, view=None)
            except discord.HTTPException:
                pass

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        logger.exception("XH continue view callback error (item=%s, user=%s): %s",
                         getattr(item, 'label', item), getattr(interaction.user, 'id', None), error)
        try:
            if interaction and not interaction.response.is_done():
                await interaction.response.send_message(
                    "❌ That click hit an error. Please try again.", ephemeral=True
                )
        except Exception:
            pass

    async def on_timeout(self):
        launch_needed = False
        close_needed = False
        async with self._lock:
            if self._started or self._cancelled:
                return
            # Kill the timer BEFORE launching/closing so its in-flight edits
            # can't overwrite the table embed or close embed.
            self._cancel_timer()
            if self.players:
                # Auto-deal with committed players
                self._started = True
                for uid in self._pending:
                    self.xh_cog._active_xtreme_players.discard(uid)
                self._pending.clear()
                launch_needed = True
            else:
                # Nobody committed — close. Claim cancellation atomically and
                # run stop() below so any other handler sees _cancelled=True.
                self._cancelled = True
                self._cleanup_remaining()
                close_needed = True

        if launch_needed:
            logger.info("XH continue on_timeout auto-dealing (players=%d)", len(self.players))
            await self._safe_launch(None)
        elif close_needed:
            logger.info("XH continue on_timeout closing empty table")
            try:
                self.stop()
            except Exception:
                logger.exception("XH continue on_timeout stop() failed")
            if self.message:
                embed = discord.Embed(
                    title="♠️ Xtreme Hold'em — Table Closed",
                    description="No one continued. The table is closed.",
                    colour=discord.Colour.greyple(),
                )
                try:
                    await self.message.edit(embed=embed, view=None)
                except discord.HTTPException:
                    pass


class XtremeHoldemView(discord.ui.View):
    """Xtreme Texas Hold'em — casino poker vs dealer with bonus wheel."""

    PHASES = ("preflop", "flop", "river", "showdown")

    def __init__(self, leaderboard_cog, xh_cog, ctx, ante: int,
                 player_cards: list[dict], dealer_cards: list[dict],
                 community: list[dict], deduct_result: dict, *,
                 trips_bet: int = 0, spades_bet: int = 0,
                 hcb_bet: int = 0, spin_bet: int = 0,
                 rng: random.Random):
        super().__init__(timeout=XTREME_HOLDEM_TIMEOUT)
        self.leaderboard_cog = leaderboard_cog
        self.xh_cog = xh_cog
        self.ctx = ctx
        self.ante = ante
        self.blind = ante  # X-tra Bonus equals Ante
        self.play_bet = 0
        self.trips_bet = trips_bet
        self.spades_bet = spades_bet
        self.hcb_bet = hcb_bet
        self.spin_bet = spin_bet
        self.player_cards = player_cards
        self.dealer_cards = dealer_cards
        self.community = community  # 5 cards pre-dealt
        self.deduct_result = deduct_result
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()
        self._rng = rng
        self._phase = "preflop"  # preflop -> flop -> river -> showdown
        self._folded = False
        self._spin_triggered = False     # tracks if Bonus Spin already fired
        self._spin_payout_at_flop = 0    # payout from spin that fired during flop phase
        self._wallet = deduct_result['new_balance']  # track wallet for display
        self._dm_tips = False  # set True by cog for DM solo-play guide mode
        # Evaluate Hole Card Bonus immediately
        self._hcb_mult = evaluate_hole_card_bonus(player_cards[0], player_cards[1]) if hcb_bet > 0 else 0

    # ── Strategy tips (DM guide mode) ────────────────────────────────

    _RANK_VALUES = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7,
                    '8': 8, '9': 9, '10': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}
    _RANK_NAMES = {2: '2', 3: '3', 4: '4', 5: '5', 6: '6', 7: '7', 8: '8',
                   9: '9', 10: '10', 11: 'Jack', 12: 'Queen', 13: 'King', 14: 'Ace'}

    def _hand_rank_values(self) -> tuple[int, int]:
        """Return (high, low) numeric values for the player's hole cards."""
        a = self._RANK_VALUES[self.player_cards[0]['rank']]
        b = self._RANK_VALUES[self.player_cards[1]['rank']]
        return (max(a, b), min(a, b))

    def _hole_cards_suited(self) -> bool:
        return self.player_cards[0]['suit'] == self.player_cards[1]['suit']

    def _card_val(self, card: dict) -> int:
        return self._RANK_VALUES[card['rank']]

    def _count_suit(self, cards: list[dict], suit: str) -> int:
        return sum(1 for c in cards if c['suit'] == suit)

    def _flush_draw_info(self, cards: list[dict]) -> tuple[bool, int, str | None]:
        """Check for flush draw potential. Returns (is_draw, cards_in_suit, suit)."""
        from collections import Counter
        suit_counts = Counter(c['suit'] for c in cards)
        best_suit, best_count = suit_counts.most_common(1)[0]
        return best_count >= 3, best_count, best_suit if best_count >= 3 else None

    def _straight_draw_info(self, cards: list[dict]) -> tuple[bool, str]:
        """Check for straight draw potential. Returns (has_draw, draw_type).
        draw_type is 'open_ended', 'gutshot', or 'none'."""
        vals = sorted(set(self._RANK_VALUES[c['rank']] for c in cards))
        # Also treat Ace as low
        if 14 in vals:
            vals_with_low_ace = sorted(set(vals + [1]))
        else:
            vals_with_low_ace = vals

        for check_vals in (vals, vals_with_low_ace):
            # Check sliding windows of 4 and 5
            for start_idx in range(len(check_vals)):
                window = []
                for v in check_vals[start_idx:]:
                    if not window or v <= window[0] + 4:
                        window.append(v)
                if len(window) >= 4:
                    span = window[-1] - window[0]
                    if len(window) >= 5 and span == 4:
                        return False, "made"  # already a straight
                    if len(window) == 4 and span == 3:
                        # Open-ended: need a card on either side
                        if window[0] > 1 and window[-1] < 14:
                            return True, "open_ended"
                        return True, "gutshot"
                    if len(window) == 4 and span == 4:
                        return True, "gutshot"
        return False, "none"

    def _hole_card_makes_pair(self, board: list[dict]) -> tuple[bool, str]:
        """Check if either hole card pairs with the board.
        Returns (paired, 'top'|'middle'|'bottom'|'over'|'none')."""
        board_vals = sorted([self._card_val(c) for c in board], reverse=True)
        hole_vals = {self._card_val(c) for c in self.player_cards}
        for hv in hole_vals:
            if hv in [self._card_val(c) for c in board]:
                if hv == board_vals[0]:
                    return True, "top"
                elif hv == board_vals[-1]:
                    return True, "bottom"
                else:
                    return True, "middle"
        # Check for overpair (pocket pair above board)
        hi, lo = self._hand_rank_values()
        if hi == lo and hi > board_vals[0]:
            return True, "over"
        return False, "none"

    def _board_is_paired(self, board: list[dict]) -> bool:
        from collections import Counter
        return max(Counter(c['rank'] for c in board).values()) >= 2

    def _count_overcards(self, board: list[dict]) -> int:
        """Count how many of our hole cards are above the highest board card."""
        if not board:
            return 0
        max_board = max(self._card_val(c) for c in board)
        return sum(1 for c in self.player_cards if self._card_val(c) > max_board)

    # ── Preflop tips ─────────────────────────────────────────────────

    def _preflop_tip(self) -> str:
        """Return strategy advice for the preflop decision."""
        hi, lo = self._hand_rank_values()
        suited = self._hole_cards_suited()
        pair = hi == lo
        gap = hi - lo
        connected = gap == 1
        one_gap = gap == 2
        hi_name = self._RANK_NAMES[hi]
        lo_name = self._RANK_NAMES[lo]

        lines = []

        # HCB cross-reference
        if self.hcb_bet > 0 and self._hcb_mult > 0:
            hcb_win = int(self.hcb_bet * self._hcb_mult)
            lines.append(
                f"*Your Hole Card Bonus already hit for +{hcb_win:,} — "
                f"that's locked in regardless of how you play the main hand.*"
            )

        if pair:
            if hi >= 11:  # JJ+
                lines.append(
                    f"**Bet 4x** — Pocket {hi_name}s are a premium pair. "
                    f"You're already well ahead of the dealer's random holdings. "
                    f"High pairs win at showdown the majority of the time even without improving."
                )
                if hi == 14:
                    lines.append(
                        "Aces are the best possible preflop hand in Hold'em. "
                        "The only real danger is a community-card straight or flush "
                        "that gives the dealer a better five-card hand."
                    )
            elif hi >= 7:  # 77-TT
                lines.append(
                    f"**Bet 4x** — Mid pocket pair ({hi_name}s). A solid hand — "
                    f"you don't need to improve to win, but you'll occasionally "
                    f"run into a higher pair from the dealer. The 4x bet is still "
                    f"justified because pairs beat the dealer's random cards more often than not."
                )
            else:  # 22-66
                lines.append(
                    f"**Bet 4x** — Small pocket pair ({hi_name}s). While these won't "
                    f"always hold up, any pair preflop has positive expectation in Xtreme Hold'em. "
                    f"You also have a ~12% chance of hitting a set (three of a kind) on the flop, "
                    f"which is usually a monster."
                )
            if self.trips_bet > 0 and pair:
                lines.append(
                    "Having a pair already puts you one card from trips — "
                    "that's good news for your Player Bonus side bet (3oaK pays 3:1)."
                )
            return "\n".join(lines)

        if hi == 14:  # Ace-x
            if lo >= 11:  # AK, AQ, AJ
                lines.append(
                    f"**Bet 4x** — {hi_name}-{lo_name} is a premium hand. "
                    f"Two high cards give you excellent showdown strength even unimproved. "
                )
                if suited:
                    lines.append(
                        "Being suited is a nice bonus — you have backdoor flush potential "
                        "and the nut flush draw if two of your suit hit the board."
                    )
                if connected or one_gap:
                    lines.append(
                        f"These cards also connect for straight potential "
                        f"(e.g., {hi_name}-{lo_name}-10 or Broadway straight)."
                    )
            elif lo >= 5:
                lines.append(
                    f"**Bet 4x** — Ace-{lo_name}{' suited' if suited else ''} is a solid hand. "
                    f"The Ace alone provides top-pair potential on any Ace-high flop. "
                )
                if suited:
                    lines.append(
                        "The suited combo adds nut flush possibilities — if you "
                        "make a flush with an Ace, it's always the best possible flush."
                    )
                else:
                    lines.append(
                        "The kicker is middling, so if you pair your Ace you'll want to watch "
                        "out for the dealer also pairing an Ace with a better kicker."
                    )
            else:  # A2-A4
                lines.append(
                    f"**Bet 4x** — Ace-{lo_name} is still worth 4x despite the weak kicker. "
                    f"In Xtreme Hold'em (unlike multiplayer poker), any Ace has strong enough "
                    f"equity against the dealer's random two cards. "
                )
                if suited:
                    lines.append(
                        "Being suited salvages the weak kicker — you have nut flush "
                        "potential and wheel straight (A-2-3-4-5) possibilities."
                    )
                else:
                    lines.append(
                        "The main risk: if you pair the {lo_name} it's nearly worthless, "
                        "and an Ace pair with a low kicker can be outkicked.".format(lo_name=lo_name)
                    )
            return "\n".join(lines)

        if hi == 13:  # King-x
            if lo >= 9:  # KQ, KJ, KT, K9
                lines.append(
                    f"**Bet 4x** — King-{lo_name}{' suited' if suited else ''} is a strong hand. "
                    f"Two cards Ten or higher give you solid high-card equity and Broadway "
                    f"straight potential."
                )
                if suited:
                    lines.append(
                        "The suited bonus makes this hand even more attractive — "
                        "second-nut flush potential backs up your high-card strength."
                    )
            elif lo >= 5 or suited:
                reason = "suited" if suited and lo < 5 else f"{lo_name} kicker"
                lines.append(
                    f"**Bet 4x** — King-{lo_name}{' suited' if suited else ''} is playable. "
                    f"The King provides strong top-pair potential. "
                )
                if suited:
                    lines.append(
                        "Being suited is what pushes this over the line — "
                        "flush potential compensates for the weaker kicker."
                    )
                else:
                    lines.append(
                        "The kicker is decent enough to commit preflop, but not spectacular. "
                        "If the flop doesn't connect, checking the flop is fine."
                    )
            else:  # K2-K4 offsuit
                lines.append(
                    f"**Check** — King-{lo_name} offsuit is marginal. The King is nice, "
                    f"but the {lo_name} kicker is too weak to justify a 4x investment. "
                    f"If you pair the King, your kicker could easily be beaten. "
                    f"See the flop for free and decide with more information."
                )
            return "\n".join(lines)

        if hi == 12:  # Queen-x
            if lo >= 8 or (suited and lo >= 6):
                lines.append(
                    f"**Bet 4x** — Queen-{lo_name}{' suited' if suited else ''} is playable. "
                )
                if lo >= 10:
                    lines.append(
                        "Two face cards give you strong Broadway straight potential "
                        "and solid high-card showdown value."
                    )
                elif suited:
                    lines.append(
                        "The suited draw potential is what makes this hand work — "
                        "without it, the kicker would be too weak for 4x."
                    )
                else:
                    lines.append(
                        f"Queen-{lo_name} has enough combined strength for 4x, "
                        f"but don't overvalue top pair with this kicker at later streets."
                    )
            else:
                lines.append(
                    f"**Check** — Queen-{lo_name}{' suited' if suited else ' offsuit'} "
                    f"doesn't have enough combined strength for a 4x bet. "
                    f"The Queen is okay, but low kickers bleed value when you pair up "
                    f"and get outkicked. Check and reassess on the flop."
                )
            return "\n".join(lines)

        if hi == 11:  # Jack-x
            if lo >= 8:
                lines.append(
                    f"**Bet 4x** — Jack-{lo_name}{' suited' if suited else ''} is playable. "
                    f"Connected high cards work well for straights (8-9-10-J-Q etc.), and "
                    f"pairing either card gives you a reasonable showdown hand."
                )
                if suited:
                    lines.append(
                        "Suited adds a flush draw dimension. If two of your suit flop, "
                        "you'll have 9 outs to the flush — a strong semi-bluff position "
                        "(though there's no bluffing the dealer!)."
                    )
            else:
                lines.append(
                    f"**Check** — Jack-{lo_name} doesn't have enough strength for 4x. "
                    f"A Jack is a mid-tier high card — it can make top pair on some boards, "
                    f"but the weak kicker means you'll often be dominated by Ace-x or King-x. "
                    f"Wait for the flop."
                )
            return "\n".join(lines)

        if hi == 10:  # Ten-x
            if lo >= 8 and suited:
                lines.append(
                    f"**Check** (close) — 10-{lo_name} suited has some appeal — straight "
                    f"and flush draw potential with connected cards. But 10-high doesn't "
                    f"have enough raw equity for the 4x commitment. In regular poker you'd "
                    f"play this; in Xtreme Hold'em, check and use the cheaper streets."
                )
            elif lo >= 9:
                lines.append(
                    f"**Check** — 10-{lo_name} offsuit is connected but lacks high-card "
                    f"power. You need to hit the board well to win. Check and see what develops."
                )
            else:
                lines.append(
                    f"**Check** — 10-{lo_name} is too disconnected and lacks high-card "
                    f"strength for any preflop aggression."
                )
            return "\n".join(lines)

        # Medium suited connectors (7-9 range)
        if suited and connected and hi >= 6:
            lines.append(
                f"**Check** — {hi_name}-{lo_name} suited connectors look fun, but "
                f"in Xtreme Hold'em the 4x bet is a huge commitment relative to "
                f"these speculative hands. You need to flop a strong draw or made hand. "
                f"Check and hope for a friendly flop — two of your suit or connecting "
                f"straight cards."
            )
            return "\n".join(lines)

        if suited and one_gap and hi >= 7:
            lines.append(
                f"**Check** — {hi_name}-{lo_name} suited with a one-card gap has "
                f"some straight and flush potential, but not enough raw strength for 4x. "
                f"These hands play better in multiplayer poker where implied odds matter — "
                f"against the dealer, just check and see the flop."
            )
            return "\n".join(lines)

        if suited:
            lines.append(
                f"**Check** — {hi_name}-{lo_name} suited. Being suited is nice, "
                f"but these cards are too low and disconnected to commit 4x. "
                f"You'd need a miracle flop (two of your suit AND pairing a card) "
                f"for this to work out. Keep your powder dry."
            )
            return "\n".join(lines)

        # Offsuit low connectors
        if connected and hi >= 6:
            lines.append(
                f"**Check** — {hi_name}-{lo_name} offsuit connectors. Connected, but "
                f"without a suit match you're purely hoping for a straight draw. "
                f"Not nearly enough for 4x. Check."
            )
            return "\n".join(lines)

        # Catch-all: garbage
        lines.append(
            f"**Check** — {hi_name}-{lo_name} offsuit is a weak hand. Low cards "
            f"that aren't connected or suited have very little going for them. "
            f"The 4x bet costs {self.ante * 4:,} Bucks — don't throw that at bad cards. "
            f"Check and see the flop. Sometimes the board will bail you out "
            f"with a surprise two pair or a straight draw."
        )
        return "\n".join(lines)

    # ── Flop tips ────────────────────────────────────────────────────

    def _flop_tip(self) -> str:
        """Return strategy advice after the flop is dealt."""
        flop = self.community[:3]
        player_all = self.player_cards + flop
        hand_name, _ = evaluate_holdem_hand(player_all)
        hi, lo = self._hand_rank_values()
        lines = []

        # Monster hands — always bet
        monsters = {"royal_flush", "straight_flush", "four_of_a_kind", "full_house"}
        if hand_name in monsters:
            display = hand_name.replace('_', ' ')
            lines.append(
                f"**Bet 2x** — You flopped **{display}**! This is an extremely strong hand. "
                f"Lock in your 2x bet now — you almost certainly have the best hand, "
                f"and 2x is a bigger multiplier than the 1x you'd get at the river."
            )
            if hand_name == "full_house":
                lines.append(
                    "Full houses are nearly unbeatable. The only real threats are "
                    "four of a kind or a better full house — both extremely rare."
                )
            if self.trips_bet > 0:
                pb_mult = XTREME_HOLDEM_PLAYER_BONUS_PAYTABLE.get(hand_name, 0)
                if pb_mult > 0:
                    lines.append(
                        f"Your Player Bonus will pay **{pb_mult}:1** on this hand too!"
                    )
            return "\n".join(lines)

        # Strong made hands
        if hand_name == "flush":
            lines.append(
                "**Bet 2x** — You flopped a **flush**! A flush after just 3 community "
                "cards is very strong. The dealer would need a higher flush (unlikely) "
                "or for the board to pair and give them a full house (rare)."
            )
            if self.trips_bet > 0:
                lines.append("Your Player Bonus side bet pays 1.5:1 on a flush.")
            return "\n".join(lines)

        if hand_name == "straight":
            lines.append(
                "**Bet 2x** — You have a **straight**! A made straight on the flop "
                "is very strong. Be slightly cautious if the flop is also all one suit "
                "(possible flush for dealer), but bet 2x regardless — it's too strong to check."
            )
            if self._board_is_paired(flop):
                lines.append(
                    "Note: the board has a pair, which means a full house is *possible* "
                    "for the dealer, but still unlikely. Your straight is still a clear bet."
                )
            return "\n".join(lines)

        if hand_name == "three_of_a_kind":
            paired_board = self._board_is_paired(flop)
            if not paired_board:
                lines.append(
                    "**Bet 2x** — You have **hidden trips** (your pocket pair hit a set)! "
                    "This is one of the best flop situations. The board doesn't show your "
                    "strength, and sets frequently improve to full houses by the river."
                )
            else:
                lines.append(
                    "**Bet 2x** — You have **three of a kind** using a board pair. "
                    "This is strong, though slightly weaker than a hidden set because "
                    "the dealer could also be using the same board pair. Still a clear 2x bet."
                )
            if self.trips_bet > 0:
                lines.append("Your Player Bonus pays 3:1 on trips — nice!")
            return "\n".join(lines)

        if hand_name == "two_pair":
            # Check if both hole cards pair with the board vs board pair + hole pair
            hv = {self._card_val(c) for c in self.player_cards}
            bv = {self._card_val(c) for c in flop}
            both_hole_paired = len(hv & bv) == 2
            if both_hole_paired:
                lines.append(
                    "**Bet 2x** — **Two pair** using both hole cards! This is strong — "
                    "both your cards connected with the board. Two pair wins most "
                    "showdowns, and you can still improve to a full house."
                )
            elif len(hv & bv) == 1:
                lines.append(
                    "**Bet 2x** — **Two pair** (one from your hand, one from the board pair). "
                    "Still a strong hand worth a 2x bet, though be aware the dealer "
                    "also has access to the board pair. Your unique pair gives you the edge."
                )
            else:
                lines.append(
                    "**Bet 2x** — You have **two pair**. Lock in the 2x while it's available."
                )
            return "\n".join(lines)

        # ── One pair — most complex decision ─────────────────────────
        if hand_name == "one_pair":
            paired, pair_pos = self._hole_card_makes_pair(flop)
            overcards = self._count_overcards(flop)
            has_flush_draw, flush_count, flush_suit = self._flush_draw_info(player_all)
            has_straight_draw, draw_type = self._straight_draw_info(player_all)

            if pair_pos == "over":
                lines.append(
                    f"**Bet 2x** — Your **pocket {self._RANK_NAMES[hi]}s** are an overpair "
                    f"(higher than anything on the board). This is very strong — "
                    f"the dealer needs to pair a board card at your level or above to beat you."
                )
                return "\n".join(lines)

            if pair_pos == "top":
                if hi >= 10:
                    lines.append(
                        f"**Bet 2x** — You have **top pair** with your {self._RANK_NAMES[hi]}. "
                        f"High top pair is a strong flop hand. Your kicker matters in a "
                        f"kicker war — with a {self._RANK_NAMES[lo]} kicker, you're in "
                        f"{'great' if lo >= 10 else 'decent'} shape."
                    )
                else:
                    lines.append(
                        f"**Bet 2x** (slight lean) — You have **top pair** ({self._RANK_NAMES[hi]}s) "
                        f"but it's a lower top pair. It beats the dealer if they haven't "
                        f"connected, but higher board cards on the turn/river could bring trouble."
                    )
                # Add draw info if relevant
                if has_flush_draw and flush_count >= 3:
                    lines.append(
                        f"Bonus: you also have **{flush_count} cards** to a flush draw. "
                        f"Top pair + flush draw is a very comfortable 2x bet."
                    )
                return "\n".join(lines)

            if pair_pos == "middle":
                lines.append(
                    f"**Check** (leaning cautious) — You paired the **middle** board card. "
                    f"Middle pair is tricky — it's ahead of total air but loses to top pair, "
                    f"which the dealer can easily have. Checking lets you see the river "
                    f"for free and potentially improve."
                )
                if has_flush_draw:
                    lines.append(
                        f"However, you also have a **flush draw** ({flush_count} cards to the flush). "
                        f"Middle pair + flush draw together might push this to a 2x bet."
                    )
                return "\n".join(lines)

            if pair_pos == "bottom":
                lines.append(
                    f"**Check** — You paired the **bottom** board card ({self._RANK_NAMES[min(self._card_val(c) for c in flop)]}s). "
                    f"Bottom pair is weak — any card the dealer pairs that's higher beats you. "
                    f"Check and hope to improve to two pair or trips on later streets."
                )
                return "\n".join(lines)

            # Pocket pair below the board (underpair)
            if hi == lo:
                lines.append(
                    f"**Check** — Your pocket {self._RANK_NAMES[hi]}s are below the board cards. "
                    f"This is an underpair — any board card higher than your pair is a threat. "
                    f"Check and hope to spike a set (one of the two remaining {self._RANK_NAMES[hi]}s). "
                    f"The odds are about 4% per card, so it's a long shot."
                )
                return "\n".join(lines)

            # Board paired itself (pair on board, nothing from our hand)
            lines.append(
                f"**Check** — You have a pair, but it's from the **board** (not your hole cards). "
                f"Everyone has this same pair — what matters is the kicker. "
                f"With {self._RANK_NAMES[hi]}-{self._RANK_NAMES[lo]} as kickers, "
                f"you're {'in decent shape' if hi >= 11 else 'at risk of being outkicked'}. "
                f"Check and see the river."
            )
            return "\n".join(lines)

        # ── High card — draw analysis ────────────────────────────────
        has_flush_draw, flush_count, flush_suit = self._flush_draw_info(player_all)
        has_straight_draw, draw_type = self._straight_draw_info(player_all)
        overcards = self._count_overcards(flop)

        lines.append("**Check** — No made hand yet.")

        draw_info = []
        if has_flush_draw and flush_count >= 3:
            if flush_count == 4:
                draw_info.append(
                    f"You have a **flush draw** ({flush_count} {flush_suit} cards)! "
                    f"You need just one more {flush_suit} in the remaining 2 cards. "
                    f"That's roughly a 35% chance — exciting, but not enough "
                    f"to justify a 2x bet with no made hand backing it up."
                )
            else:
                draw_info.append(
                    f"You have a **backdoor flush draw** (3 {flush_suit} cards). "
                    f"You'd need both remaining cards to be {flush_suit} — "
                    f"only about a 4% chance, so don't count on it."
                )

        if has_straight_draw:
            if draw_type == "open_ended":
                draw_info.append(
                    "You also have an **open-ended straight draw** — "
                    "cards on either end complete it. That's 8 outs, "
                    "or roughly a 31% chance over the next 2 cards."
                )
            elif draw_type == "gutshot":
                draw_info.append(
                    "You have a **gutshot straight draw** (need one specific rank "
                    "to fill the gap). That's only 4 outs (~16%), so don't "
                    "rely on it — but it's a nice bonus if it hits."
                )

        if overcards == 2:
            draw_info.append(
                "Both your hole cards are **overcards** (higher than any board card). "
                "If you pair either one, you'll have top pair. "
                "Two overcards give you roughly 6 outs (~24% over 2 cards)."
            )
        elif overcards == 1:
            draw_info.append(
                "One of your cards is an **overcard** (higher than the board). "
                "Pairing it would give you top pair, but that's only about 3 outs (~12%)."
            )

        if draw_info:
            lines.append("\n".join(draw_info))
            lines.append(
                "Despite the draw potential, **check** is correct — "
                "draws without a made hand shouldn't commit 2x."
            )
        else:
            lines.append(
                "No significant draws either. The flop missed you completely. "
                "Check and hope the turn/river bring something — "
                "you can still bet 1x at the river or fold to save money."
            )
        return "\n".join(lines)

    # ── River tips ───────────────────────────────────────────────────

    def _river_tip(self) -> str:
        """Return strategy advice after all community cards are revealed."""
        player_all = self.player_cards + self.community
        hand_name, _ = evaluate_holdem_hand(player_all)
        hi, lo = self._hand_rank_values()
        lines = []

        # Strong made hands — always bet
        premium = {"royal_flush", "straight_flush", "four_of_a_kind", "full_house"}
        if hand_name in premium:
            display = hand_name.replace('_', ' ')
            lines.append(
                f"**Bet 1x** — You have **{display}**! Easy decision — "
                f"this is a monster. The only question is how much you'll win, not whether."
            )
            if hand_name in XTREME_HOLDEM_BLIND_PAYTABLE:
                mult = XTREME_HOLDEM_BLIND_PAYTABLE[hand_name]
                lines.append(
                    f"If you win, your X-tra Bonus pays a **{mult}x** bonus on top! "
                    f"That's +{int(self.blind * mult):,} Bucks just from the X-tra Bonus."
                )
            return "\n".join(lines)

        if hand_name == "flush":
            lines.append(
                "**Bet 1x** — You have a **flush**! Flushes are very strong. "
                "The only realistic danger is the dealer having a higher flush "
                "(requires two cards of the same suit, higher than yours). Rare."
            )
            if self._board_is_paired(self.community):
                lines.append(
                    "The board is paired, so a full house is *theoretically* possible "
                    "for the dealer — but they'd need to have the exact pocket pair. "
                    "Still a clear bet."
                )
            lines.append(
                "Flushes pay **1.5:1** on the X-tra Bonus when you win!"
            )
            return "\n".join(lines)

        if hand_name == "straight":
            lines.append(
                "**Bet 1x** — You have a **straight**! Straights are strong. "
            )
            # Check for flush possibility on board
            from collections import Counter
            suit_counts = Counter(c['suit'] for c in self.community)
            if max(suit_counts.values()) >= 3:
                lines.append(
                    "Caution: there are 3+ cards of one suit on the board. "
                    "The dealer *could* have a flush, which beats your straight. "
                    "But you should still bet — your straight is too strong to fold, "
                    "and the dealer doesn't always have suited cards."
                )
            else:
                lines.append(
                    "The board isn't flush-heavy, so your straight is in great shape."
                )
            lines.append("Straights pay **1:1** on the X-tra Bonus when you win.")
            return "\n".join(lines)

        if hand_name == "three_of_a_kind":
            lines.append(
                "**Bet 1x** — You have **three of a kind**! Very strong — "
                "trips beat any two pair or lower. The dealer would need a straight, "
                "flush, or better to beat you."
            )
            if self.trips_bet > 0:
                lines.append("Your Player Bonus pays 3:1 on trips regardless of the dealer result!")
            return "\n".join(lines)

        if hand_name == "two_pair":
            # Determine if both pairs use our hole cards
            hv = {self._card_val(c) for c in self.player_cards}
            bv_counts = {}
            for c in self.community:
                v = self._card_val(c)
                bv_counts[v] = bv_counts.get(v, 0) + 1
            both_hole = len(set(self._card_val(c) for c in self.player_cards) &
                           set(self._card_val(c) for c in self.community)) == 2

            lines.append(
                "**Bet 1x** — You have **two pair**! "
            )
            if both_hole:
                lines.append(
                    "Both your hole cards paired with the board — this is a strong "
                    "two pair because the dealer is unlikely to have the same connections."
                )
            else:
                lines.append(
                    "One of your pairs comes from the board, which means the dealer "
                    "also has access to it. Your unique pair is what gives you the edge. "
                    "Still a clear bet — two pair wins most showdowns."
                )
            return "\n".join(lines)

        # ── One pair — nuanced decision ──────────────────────────────
        if hand_name == "one_pair":
            paired, pair_pos = self._hole_card_makes_pair(self.community)

            if pair_pos == "over":
                lines.append(
                    f"**Bet 1x** — Your pocket {self._RANK_NAMES[hi]}s are an **overpair** "
                    f"(higher than all board cards). This is a strong position — "
                    f"the dealer needs to have paired something higher, which is unlikely "
                    f"when your pair outranks the board. Clear bet."
                )
                return "\n".join(lines)

            if pair_pos == "top":
                lines.append(
                    f"**Bet 1x** — You have **top pair** ({self._RANK_NAMES[hi]}s). "
                )
                if lo >= 10:
                    lines.append(
                        f"Your {self._RANK_NAMES[lo]} kicker is strong — even in a kicker "
                        f"war you're well-positioned. A solid bet."
                    )
                elif lo >= 7:
                    lines.append(
                        f"Your kicker ({self._RANK_NAMES[lo]}) is okay but not great. "
                        f"If the dealer also has top pair, the kicker decides — "
                        f"but top pair still beats the dealer's random holdings most of the time."
                    )
                else:
                    lines.append(
                        f"Your kicker ({self._RANK_NAMES[lo]}) is weak, which means you'll "
                        f"lose kicker battles. But top pair is still too strong to fold — "
                        f"the dealer often has worse."
                    )
                return "\n".join(lines)

            if pair_pos == "middle":
                lines.append(
                    f"**Bet 1x** (borderline) — You have **middle pair**. "
                    f"This is close — middle pair beats the dealer when they have nothing "
                    f"or bottom pair, but loses to top pair. "
                    f"The math slightly favors betting 1x over folding because you'd "
                    f"forfeit your entire Ante + X-tra Bonus ({self.ante + self.blind:,}) by folding, "
                    f"but only risk 1x Ante ({self.ante:,}) by betting."
                )
                return "\n".join(lines)

            if pair_pos == "bottom":
                lines.append(
                    f"**Bet 1x** (marginal) — You have **bottom pair**. "
                    f"This is the thinnest value bet — bottom pair only beats the dealer "
                    f"when they also have nothing. But folding costs you the Ante + X-tra Bonus "
                    f"({self.ante + self.blind:,}), while the 1x bet only costs {self.ante:,}. "
                    f"You win just often enough for the 1x bet to be worth it."
                )
                return "\n".join(lines)

            # Pocket pair below the board (underpair)
            if hi == lo:
                max_board = max(self._card_val(c) for c in self.community)
                lines.append(
                    f"**Bet 1x** (thin) — Your pocket {self._RANK_NAMES[hi]}s are an underpair "
                    f"(the board has cards up to {self._RANK_NAMES[max_board]}). "
                    f"You're basically hoping the dealer doesn't have anything either. "
                    f"A pair is still a pair though — remember, if the dealer also has "
                    f"just high cards, you win. The 1x bet is cheaper than forfeiting."
                )
                return "\n".join(lines)

            # Board pair only
            lines.append(
                f"**Bet 1x** (thin) — The board gave you a pair, but your hole cards "
                f"didn't connect. It comes down to kickers — your {self._RANK_NAMES[hi]} "
                f"{'is a strong kicker' if hi >= 12 else 'is a decent kicker' if hi >= 9 else 'may be outkicked'}. "
                f"Still better to bet 1x than fold and lose the Ante + X-tra Bonus."
            )
            return "\n".join(lines)

        # ── High card only — fold analysis ───────────────────────────
        lines.append("**Fold** (usually) — You have only **high card**.")

        fold_cost = self.ante + self.blind  # what you lose by folding
        bet_cost = self.ante  # additional cost of a 1x bet
        lines.append(
            f"Folding costs you the Ante + X-tra Bonus (**{fold_cost:,}**) but saves "
            f"the 1x Play bet (**{bet_cost:,}**). The question: would a 1x bet win "
            f"often enough to justify {bet_cost:,} more?"
        )

        if hi == 14 and lo >= 12:
            lines.append(
                f"**Exception — consider Bet 1x**: Ace-{self._RANK_NAMES[lo]} high is the "
                f"strongest high-card hand possible. The dealer also has a ~67% chance "
                f"of having only high card with random cards. Your Ace-high often wins "
                f"these showdowns, so a 1x bet is borderline +EV here."
            )
        elif hi == 14 and lo >= 10:
            lines.append(
                f"With Ace-{self._RANK_NAMES[lo]} high, this is borderline. "
                f"Your Ace is strong but the {self._RANK_NAMES[lo]} kicker is middling. "
                f"Against a random dealer hand, you'll win *some* high-card battles, "
                f"but folding is the safer mathematical play."
            )
        elif hi == 14:
            lines.append(
                f"Even with an Ace, your {self._RANK_NAMES[lo]} kicker is too weak. "
                f"Fold. You'll save money in the long run."
            )
        else:
            lines.append(
                f"{self._RANK_NAMES[hi]}-high without an Ace is a clear fold. "
                f"Save the {bet_cost:,} Bucks and move on to the next hand."
            )

        # Side bet consolation
        side_notes = []
        if self.trips_bet > 0:
            side_notes.append("Your Player Bonus pays on your hand regardless — but high card doesn't qualify.")
        if self.spades_bet > 0:
            spade_count = sum(1 for c in self.player_cards + self.community if c['suit'] == '♠️')
            if spade_count >= 5:
                side_notes.append(f"Silver lining: your Spadez bet has **{spade_count} spades** — that pays!")
            else:
                side_notes.append(f"Spadez has {spade_count} spades (need 5+) — no luck there either.")
        if side_notes:
            lines.append("\n".join(side_notes))

        return "\n".join(lines)

    # ── Showdown tips ────────────────────────────────────────────────

    def _showdown_tips(self, p_hand_name: str, d_hand_name: str,
                       dealer_qualifies: bool, won: bool) -> tuple[str, str]:
        """Return (recap, strategy) for this DM view's showdown."""
        return _build_showdown_tips(
            p_hand_name=p_hand_name,
            d_hand_name=d_hand_name,
            dealer_qualifies=dealer_qualifies,
            won=won,
            folded=self._folded,
            play_bet=self.play_bet,
            ante=self.ante,
            blind=self.blind,
            trips_bet=self.trips_bet,
            spades_bet=self.spades_bet,
            hcb_bet=self.hcb_bet,
            hcb_mult=self._hcb_mult,
            spin_bet=self.spin_bet,
            spin_triggered=self._spin_triggered,
            player_cards=self.player_cards,
            all_cards=self.player_cards + self.dealer_cards + self.community,
            community=self.community,
        )

    def _get_tip_for_phase(self) -> str | None:
        """Return the appropriate tip for the current phase, or None if tips disabled."""
        if not self._dm_tips:
            return None
        if self._phase == "preflop":
            return self._preflop_tip()
        elif self._phase == "flop":
            return self._flop_tip()
        elif self._phase == "river":
            return self._river_tip()
        return None

    def _append_tip_field(self, embed: discord.Embed) -> None:
        """Add a strategy tip field to the embed if DM tips are enabled."""
        tip = self._get_tip_for_phase()
        if tip:
            embed.add_field(name="💡 Strategy Tip", value=tip, inline=False)

    def _visible_community(self) -> list[dict]:
        if self._phase == "preflop":
            return []
        elif self._phase == "flop":
            return self.community[:3]
        else:
            return self.community

    def _side_bet_summary(self) -> str:
        parts = []
        if self.trips_bet:
            parts.append(f"Player Bonus: **{self.trips_bet:,}**")
        if self.spades_bet:
            parts.append(f"Spadez: **{self.spades_bet:,}**")
        if self.hcb_bet:
            parts.append(f"Hole Card Bonus: **{self.hcb_bet:,}**")
        if self.spin_bet:
            parts.append(f"Bonus Spin: **{self.spin_bet:,}**")
        return " · ".join(parts) if parts else ""

    def _build_preflop_embed(self) -> discord.Embed:
        embed = discord.Embed(title="♠️ Xtreme Hold'em", colour=discord.Colour.dark_green())
        embed.add_field(name="Your Cards", value=format_hand(self.player_cards), inline=True)
        embed.add_field(name="Community", value="*Not yet dealt*", inline=True)
        total_wagered = self.ante + self.blind + self.trips_bet + self.spades_bet + self.hcb_bet + self.spin_bet
        bet_parts = f"Ante: **{self.ante:,}** · X-tra Bonus: **{self.blind:,}**"
        side_summary = self._side_bet_summary()
        if side_summary:
            bet_parts += f"\n{side_summary}"
        bet_parts += f"\nTotal in: **{total_wagered:,}**"
        bet_parts += f"\n💰 Wallet: **{self._wallet:,}**"
        embed.add_field(name="Bets", value=bet_parts, inline=False)
        # Show HCB result immediately
        if self.hcb_bet > 0:
            if self._hcb_mult > 0:
                hcb_win = int(self.hcb_bet * self._hcb_mult)
                embed.add_field(
                    name="🃏 Hole Card Bonus — WIN!",
                    value=f"**{self._hcb_mult}:1** — pays **+{hcb_win:,}** at showdown",
                    inline=False,
                )
            else:
                embed.add_field(name="🃏 Hole Card Bonus", value="No qualifying pair/suited combo.", inline=False)
        self._append_tip_field(embed)
        embed.set_footer(text="Bet 4x Ante or Check to see the flop")
        # Set button states
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                if child.label.startswith("Bet 4x"):
                    child.disabled = False
                elif child.label.startswith("Bet 2x"):
                    child.disabled = True
                elif child.label.startswith("Bet 1x"):
                    child.disabled = True
                elif child.label == "Check":
                    child.disabled = False
                elif child.label == "Fold":
                    child.disabled = True
        return embed

    def _build_phase_embed(self) -> discord.Embed:
        embed = discord.Embed(title="♠️ Xtreme Hold'em", colour=discord.Colour.dark_green())
        embed.add_field(name="Your Cards", value=format_hand(self.player_cards), inline=True)
        vis = self._visible_community()
        comm_str = format_hand(vis) if vis else "*Not yet dealt*"
        embed.add_field(name="Community", value=comm_str, inline=True)

        total_wagered = self.ante + self.blind + self.play_bet + self.trips_bet + self.spades_bet + self.hcb_bet + self.spin_bet
        bet_parts = f"Ante: **{self.ante:,}** · X-tra Bonus: **{self.blind:,}**"
        if self.play_bet > 0:
            bet_parts += f" · Play: **{self.play_bet:,}**"
        side_summary = self._side_bet_summary()
        if side_summary:
            bet_parts += f"\n{side_summary}"
        embed.add_field(name="Bets", value=f"{bet_parts}\nTotal in: **{total_wagered:,}** · 💰 Wallet: **{self._wallet:,}**", inline=False)

        self._append_tip_field(embed)

        if self._phase == "flop":
            embed.set_footer(text="Bet 2x Ante or Check to see the river")
        elif self._phase == "river":
            embed.set_footer(text="Bet 1x Ante or Fold")

        # Update button states
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                if child.label.startswith("Bet 4x"):
                    child.disabled = True
                elif child.label.startswith("Bet 2x"):
                    child.disabled = self._phase != "flop" or self.play_bet > 0
                elif child.label.startswith("Bet 1x"):
                    child.disabled = self._phase != "river" or self.play_bet > 0
                elif child.label == "Check":
                    child.disabled = self._phase == "river" or self.play_bet > 0
                elif child.label == "Fold":
                    child.disabled = self._phase != "river" or self.play_bet > 0
        return embed

    def _check_owner(self, interaction: discord.Interaction):
        return interaction.user.id == self.ctx.author.id

    async def _reject_interaction(self, interaction: discord.Interaction, reason: str = "❌ That action isn't available right now."):
        """Acknowledge an invalid button press so Discord doesn't show 'interaction failed'."""
        return await safe_send_interaction_message(interaction, embed=build_status_embed(reason), ephemeral=True)

    @discord.ui.button(label="Bet 4x Ante", style=discord.ButtonStyle.success, row=0)
    async def bet_4x(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._check_owner(interaction):
            return await self._reject_interaction(interaction, "❌ This isn't your game!")
        async with self._lock:
            if self._game_over or self._phase != "preflop":
                return await self._reject_interaction(interaction)
            play_cost = self.ante * XTREME_HOLDEM_PLAY_MULTIPLIERS["preflop"]
            result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, -play_cost)
            if not result["success"]:
                return await self._reject_interaction(interaction, f"❌ You need **{play_cost:,}** more Bucks!")
            self.play_bet = play_cost
            self._wallet = result['new_balance']
            await self._go_to_showdown(interaction)

    @discord.ui.button(label="Bet 2x Ante", style=discord.ButtonStyle.success, row=0)
    async def bet_2x(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._check_owner(interaction):
            return await self._reject_interaction(interaction, "❌ This isn't your game!")
        async with self._lock:
            if self._game_over or self._phase != "flop":
                return await self._reject_interaction(interaction)
            play_cost = self.ante * XTREME_HOLDEM_PLAY_MULTIPLIERS["flop"]
            result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, -play_cost)
            if not result["success"]:
                return await self._reject_interaction(interaction, f"❌ You need **{play_cost:,}** more Bucks!")
            self.play_bet = play_cost
            self._wallet = result['new_balance']
            await self._go_to_showdown(interaction)

    @discord.ui.button(label="Bet 1x Ante", style=discord.ButtonStyle.success, row=1)
    async def bet_1x(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._check_owner(interaction):
            return await self._reject_interaction(interaction, "❌ This isn't your game!")
        async with self._lock:
            if self._game_over or self._phase != "river":
                return await self._reject_interaction(interaction)
            play_cost = self.ante * XTREME_HOLDEM_PLAY_MULTIPLIERS["river"]
            result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, -play_cost)
            if not result["success"]:
                return await self._reject_interaction(interaction, f"❌ You need **{play_cost:,}** more Bucks!")
            self.play_bet = play_cost
            self._wallet = result['new_balance']
            await self._go_to_showdown(interaction)

    @discord.ui.button(label="Check", style=discord.ButtonStyle.secondary, row=1)
    async def check_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._check_owner(interaction):
            return await self._reject_interaction(interaction, "❌ This isn't your game!")
        async with self._lock:
            if self._game_over or self._phase not in ("preflop", "flop"):
                return await self._reject_interaction(interaction)
            if self._phase == "preflop":
                self._phase = "flop"
                embed = self._build_phase_embed()
                # Bonus Spin Xtreme — check if pocket pair or flop qualifies
                if self.spin_bet > 0 and not self._spin_triggered and (
                    hole_cards_are_pair(self.player_cards) or flop_qualifies_for_spin(self.community[:3])
                ):
                    self._spin_triggered = True
                    trigger_reason = "Pocket pair!" if hole_cards_are_pair(self.player_cards) else "The flop qualifies!"
                    embed.add_field(
                        name="🎡 Bonus Spin Xtreme — TRIGGERED!",
                        value=f"{trigger_reason} Spinning for your Bonus Spin prize...",
                        inline=False,
                    )
                    await safe_edit_interaction_message(interaction, embed=embed, view=self)
                    spin_mult = await self._spin_bonus_wheel()
                    spin_payout = spin_mult * self.spin_bet
                    add_spin = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, spin_payout)
                    self._spin_payout_at_flop = spin_payout
                    self._wallet = add_spin['new_balance']
                    embed.set_field_at(
                        len(embed.fields) - 1,
                        name="🎡 Bonus Spin Result!",
                        value=f"Wheel: **{spin_mult}x** — Payout: **+{spin_payout:,}** Bucks!\n💰 Balance: {add_spin['new_balance']:,}",
                        inline=False,
                    )
                await safe_edit_interaction_message(interaction, embed=embed, view=self)
            elif self._phase == "flop":
                self._phase = "river"
                embed = self._build_phase_embed()
                await safe_edit_interaction_message(interaction, embed=embed, view=self)

    @discord.ui.button(label="Fold", style=discord.ButtonStyle.danger, row=1)
    async def fold_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._check_owner(interaction):
            return await self._reject_interaction(interaction, "❌ This isn't your game!")
        async with self._lock:
            if self._game_over or self._phase != "river":
                return await self._reject_interaction(interaction)
            self._folded = True
            await self._end_game(interaction)

    async def _go_to_showdown(self, interaction: discord.Interaction):
        """Skip remaining phases and go straight to showdown."""
        self._phase = "showdown"
        await self._end_game(interaction)

    async def _end_game(self, interaction: discord.Interaction | None):
        self._game_over = True
        for child in self.children:
            child.disabled = True

        total_wagered = self.ante + self.blind + self.play_bet + self.trips_bet + self.spades_bet + self.hcb_bet + self.spin_bet
        multiplier, penalties = await self.leaderboard_cog._get_winnings_multiplier(self.ctx.author.id)

        if self._folded:
            # Ante + X-tra Bonus + side bets all lost on fold, except HCB (based on hole cards only)
            total_payout = 0
            fold_lines = [f"📉 You folded. Lost Ante + X-tra Bonus (**{self.ante + self.blind:,}**)."]
            if self.trips_bet:
                fold_lines.append(f"🃏 Player Bonus: **LOSS** (no showdown) (-{self.trips_bet:,})")
            if self.spades_bet:
                fold_lines.append(f"♠️ Spadez: **LOSS** (no showdown) (-{self.spades_bet:,})")
            if self.spin_bet and not self._spin_triggered:
                fold_lines.append(f"🎡 Bonus Spin: **LOSS** (flop not reached) (-{self.spin_bet:,})")
            elif self.spin_bet and self._spin_triggered:
                fold_lines.append("🎡 Bonus Spin: Already settled at flop")
            if self.hcb_bet > 0 and self._hcb_mult > 0:
                hcb_win = int(self.hcb_bet * self._hcb_mult)
                total_payout += hcb_win + self.hcb_bet
                fold_lines.append(f"🃏 HCB: **WIN {self._hcb_mult}:1** (+{hcb_win:,})")
            elif self.hcb_bet:
                fold_lines.append(f"🃏 HCB: **LOSS** (-{self.hcb_bet:,})")

            if total_payout > 0:
                add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, total_payout)
                new_balance = add_result['new_balance']
            else:
                new_balance = self.deduct_result['new_balance']

            amount_delta = total_payout - total_wagered
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "xtremeholdem", False)
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="xtremeholdem",
                amount_delta=amount_delta,
                balance_before=self.deduct_result['previous_balance'],
                balance_after=new_balance,
                outcome="loss_fold"
            )

            embed = discord.Embed(title="♠️ Xtreme Hold'em — Folded", colour=discord.Colour.red())
            embed.add_field(name="Your Cards", value=format_hand(self.player_cards), inline=True)
            embed.add_field(name="Community", value=format_hand(self.community), inline=True)
            embed.add_field(
                name="Result",
                value="\n".join(fold_lines) + f"\n💰 **Wallet:** {new_balance:,}",
                inline=False,
            )
            if self._dm_tips:
                # Context-aware fold analysis
                player_all = self.player_cards + self.community
                fold_hand, _ = evaluate_holdem_hand(player_all)
                hi, lo = self._hand_rank_values()
                fold_cost = self.ante + self.blind
                bet_cost = self.ante

                if fold_hand == "high_card":
                    if hi == 14 and lo >= 12:
                        fold_verdict = (
                            f"You folded **Ace-{self._RANK_NAMES[lo]} high**. This is actually "
                            f"a borderline spot — A-K and A-Q high are the rare exceptions where "
                            f"a 1x bet *might* be worth it since the dealer often also has high card. "
                            f"Folding isn't wrong here, but a 1x bet was defensible."
                        )
                    elif hi == 14:
                        fold_verdict = (
                            f"You folded **Ace-{self._RANK_NAMES[lo]} high**. Correct — "
                            f"despite having an Ace, the weak kicker means you'd lose too many "
                            f"kicker battles. You saved {bet_cost:,} by folding."
                        )
                    else:
                        fold_verdict = (
                            f"You folded **{self._RANK_NAMES[hi]}-high**. Good fold — "
                            f"without an Ace, high card is almost never worth a 1x bet. "
                            f"You saved {bet_cost:,} Bucks."
                        )
                elif fold_hand == "one_pair":
                    fold_verdict = (
                        f"You folded a **pair**. This might have been too tight — "
                        f"even a weak pair usually justifies a 1x bet because folding "
                        f"forfeits {fold_cost:,} (Ante + X-tra Bonus), while the 1x bet "
                        f"only costs {bet_cost:,} and you win often enough to profit."
                    )
                else:
                    fold_verdict = (
                        f"You folded a **{fold_hand.replace('_', ' ')}**. "
                        f"That's a made hand — you should almost always bet with "
                        f"two pair or better! Even at 1x, these hands win frequently "
                        f"enough to be highly profitable."
                    )

                embed.add_field(
                    name="💡 Fold Analysis",
                    value=fold_verdict,
                    inline=False,
                )
            self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
            self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])

            if interaction:
                await safe_edit_interaction_message(interaction, embed=embed, view=self)
            elif self.message:
                await self.message.edit(embed=embed, view=self)
            self.stop()
            return

        # Showdown — evaluate hands
        player_all = self.player_cards + self.community
        dealer_all = self.dealer_cards + self.community
        p_hand_name, p_score = evaluate_holdem_hand(player_all)
        d_hand_name, d_score = evaluate_holdem_hand(dealer_all)

        # Dealer qualifies with pair or better
        dealer_qualifies = d_hand_name not in ("high_card",)

        total_payout = 0
        result_lines = []

        # Play bet resolution
        if p_score > d_score:
            total_payout += self.play_bet * 2
            result_lines.append(f"Play: **WIN** (+{self.play_bet:,})")
        elif p_score < d_score:
            result_lines.append(f"Play: **LOSS** (-{self.play_bet:,})")
        else:
            total_payout += self.play_bet
            result_lines.append("Play: **PUSH**")

        # Ante resolution — only pays if dealer qualifies
        if dealer_qualifies:
            if p_score > d_score:
                total_payout += self.ante * 2
                result_lines.append(f"Ante: **WIN** (+{self.ante:,})")
            elif p_score < d_score:
                result_lines.append(f"Ante: **LOSS** (-{self.ante:,})")
            else:
                total_payout += self.ante
                result_lines.append("Ante: **PUSH**")
        else:
            total_payout += self.ante
            result_lines.append("Ante: **PUSH** (dealer no qualify)")

        # X-tra Bonus — pays bonus on Straight+ only; otherwise pushes on win
        xtra_mult = XTREME_HOLDEM_BLIND_PAYTABLE.get(p_hand_name, 0)
        if p_score > d_score:
            if xtra_mult > 0:
                total_payout += int(self.blind * xtra_mult) + self.blind
                result_lines.append(f"X-tra Bonus: **{xtra_mult}x** (+{int(self.blind * xtra_mult):,})")
            else:
                # No bonus — just push (return the blind bet)
                total_payout += self.blind
                result_lines.append("X-tra Bonus: **PUSH** (no bonus hand)")
        elif p_score < d_score:
            result_lines.append(f"X-tra Bonus: **LOSS** (-{self.blind:,})")
        else:
            total_payout += self.blind
            result_lines.append("X-tra Bonus: **PUSH**")

        # ── Side Bets ──────────────────────────────────────────────────

        # Player Bonus — pays on hand strength regardless of dealer
        if self.trips_bet > 0:
            pb_mult = XTREME_HOLDEM_PLAYER_BONUS_PAYTABLE.get(p_hand_name, 0)
            if pb_mult > 0:
                pb_profit = int(self.trips_bet * pb_mult)
                total_payout += pb_profit + self.trips_bet
                result_lines.append(f"🃏 Player Bonus: **{pb_mult}:1** (+{pb_profit:,})")
            else:
                result_lines.append(f"🃏 Player Bonus: **LOSS** (need 3oaK+)")

        # Spadez — count ♠️ across all 9 dealt cards
        if self.spades_bet > 0:
            spade_count = sum(1 for c in self.player_cards + self.dealer_cards + self.community if c['suit'] == '♠️')
            sp_mult = XTREME_HOLDEM_SPADES_PAYTABLE.get(spade_count, 0)
            if sp_mult > 0:
                sp_profit = int(self.spades_bet * sp_mult)
                total_payout += sp_profit + self.spades_bet
                result_lines.append(f"♠️ Spadez: **{spade_count}♠ → {sp_mult}:1** (+{sp_profit:,})")
            else:
                result_lines.append(f"♠️ Spadez: **{spade_count} spades** — LOSS (need 5+)")

        # Hole Card Bonus — evaluated at deal, settled here
        if self.hcb_bet > 0:
            if self._hcb_mult > 0:
                hcb_profit = int(self.hcb_bet * self._hcb_mult)
                total_payout += hcb_profit + self.hcb_bet
                result_lines.append(f"🃏 HCB: **{self._hcb_mult}:1** (+{hcb_profit:,})")
            else:
                result_lines.append(f"🃏 HCB: **LOSS**")

        # Bonus Spin — note if already triggered at flop; if not, check now
        spin_pending = False
        if self.spin_bet > 0:
            if self._spin_triggered:
                result_lines.append("🎡 Bonus Spin: Already paid at flop!")
            elif hole_cards_are_pair(self.player_cards) or flop_qualifies_for_spin(self.community[:3]):
                spin_pending = True
                trigger_reason = "Pocket pair" if hole_cards_are_pair(self.player_cards) else "Flop qualifies"
                result_lines.append(f"🎡 Bonus Spin: **TRIGGERED!** ({trigger_reason}) Spinning shortly...")
            else:
                result_lines.append(f"🎡 Bonus Spin: No pocket pair or qualifying flop — LOSS (-{self.spin_bet:,})")

        # Apply multiplier to net profit from base game + side bets
        net_before_mult = total_payout - total_wagered
        if net_before_mult > 0:
            effective_net = self.leaderboard_cog._apply_multiplier(net_before_mult, multiplier)
        else:
            effective_net = net_before_mult
        effective_payout = total_wagered + effective_net if effective_net > 0 else total_payout

        won = effective_net > 0

        if effective_payout > 0:
            add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, effective_payout)
            new_balance = add_result['new_balance']
        else:
            new_balance = self.deduct_result['new_balance']

        # Build showdown embed (audit deferred until all bonuses are known)
        holdem_display = _get_holdem_hand_display()
        embed = discord.Embed(title="♠️ Xtreme Hold'em — Showdown!")
        embed.add_field(name="Your Cards", value=f"{format_hand(self.player_cards)}\n**{holdem_display.get(p_hand_name, p_hand_name)}**", inline=True)
        embed.add_field(name="Dealer Cards", value=f"{format_hand(self.dealer_cards)}\n**{holdem_display.get(d_hand_name, d_hand_name)}**", inline=True)
        embed.add_field(name="Community", value=format_hand(self.community), inline=False)

        result_text = "\n".join(result_lines)
        if won:
            embed.colour = discord.Colour.gold() if effective_net >= BIG_WIN_THRESHOLD else discord.Colour.green()
            if effective_net >= BIG_WIN_THRESHOLD:
                result_text = f"{BIG_WIN_MESSAGE}\n\n{result_text}"
        elif effective_net == 0:
            embed.colour = discord.Colour.gold()
        else:
            embed.colour = discord.Colour.red()

        results_field_idx = len(embed.fields)  # track before adding so set_field_at is always correct
        embed.add_field(name="Results", value=result_text, inline=False)

        # Show initial showdown state before any animations
        if interaction:
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        elif self.message:
            await self.message.edit(embed=embed, view=self)

        # Track all bonus payouts so the final audit and summary are accurate
        spin_showdown_payout = 0
        wheel_payout = 0
        final_balance = new_balance

        # Bonus Spin Xtreme (triggered but not yet animated — player bet 4x preflop)
        if spin_pending:
            self._spin_triggered = True
            # Add inline animation field
            embed.add_field(name="🎡 Bonus Spin Xtreme", value="Spinning up...", inline=False)
            spin_field_idx = len(embed.fields) - 1
            if self.message:
                await self.message.edit(embed=embed, view=self)

            spin_mult = await self._spin_bonus_wheel(embed=embed, field_idx=spin_field_idx)
            spin_showdown_payout = spin_mult * self.spin_bet
            add_spin = await self.leaderboard_cog.server_leaderboard.modify_currency(
                self.ctx.author.id, spin_showdown_payout
            )
            final_balance = add_spin['new_balance']

            # Update results text to replace placeholder and annotate spin field with payout
            embed.set_field_at(
                results_field_idx,
                name="Results",
                value=result_text.replace("Spinning shortly...", f"**{spin_mult}x** → **+{spin_showdown_payout:,}**"),
                inline=False,
            )
            current_spin_val = embed.fields[spin_field_idx].value
            embed.set_field_at(
                spin_field_idx,
                name=embed.fields[spin_field_idx].name,
                value=f"{current_spin_val}\n**{spin_mult}x** on **{self.spin_bet:,}** bet → **+{spin_showdown_payout:,}** Bucks!",
                inline=False,
            )
            if self.message:
                await self.message.edit(embed=embed, view=self)
            # fall through — bonus wheel may also fire if hand qualifies

        # Bonus Wheel — spins when player wins with three of a kind or better
        qualifying_wheel_hands = {"three_of_a_kind", "straight", "flush", "full_house", "four_of_a_kind", "straight_flush", "royal_flush"}
        if won and p_hand_name in qualifying_wheel_hands:
            embed.add_field(name="🎡 Bonus Wheel", value="Qualifying hand — spinning...", inline=False)
            wheel_field_idx = len(embed.fields) - 1
            if self.message:
                await self.message.edit(embed=embed, view=self)

            wheel_result = await self._spin_wheel(embed=embed, field_idx=wheel_field_idx)
            wheel_payout = self.leaderboard_cog._apply_multiplier(wheel_result * self.ante, multiplier)
            add_wheel = await self.leaderboard_cog.server_leaderboard.modify_currency(
                self.ctx.author.id, wheel_payout
            )
            final_balance = add_wheel['new_balance']

            current_wheel_val = embed.fields[wheel_field_idx].value
            embed.set_field_at(
                wheel_field_idx,
                name=embed.fields[wheel_field_idx].name,
                value=f"{current_wheel_val}\n**{wheel_result}x** on **{self.ante:,}** ante → **+{wheel_payout:,}** Bucks!",
                inline=False,
            )
            if self.message:
                await self.message.edit(embed=embed, view=self)

        # Audit recorded AFTER all bonuses so the transaction ID reflects the full outcome
        grand_net = effective_net + self._spin_payout_at_flop + spin_showdown_payout + wheel_payout
        await self.leaderboard_cog.server_leaderboard.record_game_result(
            self.ctx.author.id, "xtremeholdem", grand_net > 0
        )
        audit_result = await self.leaderboard_cog._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
            game_key="xtremeholdem",
            amount_delta=grand_net,
            balance_before=self.deduct_result['previous_balance'],
            balance_after=final_balance,
            outcome=f"{'win' if grand_net > 0 else ('push' if grand_net == 0 else 'loss')}_{p_hand_name}",
        )

        # Penalty notice and gambling warning now that we have the full picture
        self.leaderboard_cog._append_penalty_notice(embed, multiplier, penalties)
        self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])

        # Update embed colour based on the true grand net
        if grand_net > 0:
            embed.colour = discord.Colour.gold() if grand_net >= BIG_WIN_THRESHOLD else discord.Colour.green()
        elif grand_net == 0:
            embed.colour = discord.Colour.gold()
        else:
            embed.colour = discord.Colour.red()

        # What Happened (always) + Strategy Tips (if _dm_tips) — placed after bonus animations
        # so the bonus wheel/spin fields stay anchored directly under Results.
        recap_text, strategy_text = self._showdown_tips(p_hand_name, d_hand_name, dealer_qualifies, won)
        if recap_text:
            embed.add_field(name="💡 What Happened", value=recap_text, inline=False)
        if self._dm_tips and strategy_text:
            embed.add_field(name="🎯 Strategy Tips", value=strategy_text, inline=False)

        # Final summary — always shown, breaks down every component
        summary_lines = []
        if self._spin_payout_at_flop > 0 or spin_showdown_payout > 0 or wheel_payout > 0:
            summary_lines.append(f"Base game: **{'+' if effective_net >= 0 else ''}{effective_net:,}**")
        if self._spin_payout_at_flop > 0:
            summary_lines.append(f"🎡 Bonus Spin (flop): **+{self._spin_payout_at_flop:,}**")
        if spin_showdown_payout > 0:
            summary_lines.append(f"🎡 Bonus Spin Xtreme: **+{spin_showdown_payout:,}**")
        if wheel_payout > 0:
            summary_lines.append(f"🎡 Bonus Wheel: **+{wheel_payout:,}**")
        if grand_net > 0:
            summary_lines.append(f"💰 **Total Profit: +{grand_net:,}**")
        elif grand_net == 0:
            summary_lines.append("↩️ **Broke even**")
        else:
            summary_lines.append(f"📉 **Total Loss: {grand_net:,}**")
        summary_lines.append(f"💳 Wallet: **{final_balance:,}**")
        embed.add_field(name="📊 Round Summary", value="\n".join(summary_lines), inline=False)

        if self.message:
            await self.message.edit(embed=embed, view=self)
        self.stop()

    async def _spin_wheel(self, *, embed: discord.Embed | None = None, field_idx: int | None = None) -> int:
        """Animate the bonus wheel and return the winning multiplier."""
        labels, _mults, winner_idx, winning_mult = _build_wheel_layout(
            XTREME_HOLDEM_WHEEL_SEGMENTS, self._rng,
        )
        if self.message:
            await _animate_spinning_wheel(
                self.message, labels, winner_idx,
                "Bonus Wheel Spinning...",
                f"Bonus Wheel — {labels[winner_idx]}!",
                self._rng,
                embed=embed, field_idx=field_idx,
            )
        return winning_mult

    async def _spin_bonus_wheel(self, *, embed: discord.Embed | None = None, field_idx: int | None = None) -> int:
        """Animate the Bonus Spin Xtreme wheel (enhanced payouts) and return the winning multiplier."""
        labels, _mults, winner_idx, winning_mult = _build_wheel_layout(
            XTREME_HOLDEM_SPIN_SEGMENTS, self._rng,
        )
        if self.message:
            await _animate_spinning_wheel(
                self.message, labels, winner_idx,
                "Bonus Spin Xtreme — Spinning!",
                f"Bonus Spin Xtreme — {labels[winner_idx]}!",
                self._rng,
                embed=embed, field_idx=field_idx,
            )
        return winning_mult

    async def on_timeout(self):
        async with self._lock:
            if self._game_over:
                return
            self._game_over = True
            if self.play_bet == 0:
                self._folded = True
        await self._end_game(None)

