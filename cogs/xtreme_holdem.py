"""Xtreme Hold'em cog — multiplayer poker tables with persistent continue system."""

import logging

import discord
from discord import app_commands
from discord.ext import commands

from utils.rng import create_rng
from utils.casino_logic.models import TablePlayerState
from cogs.casino_views.xtreme_holdem_views import (
    XtremeHoldemLobbyView,
    XtremeHoldemContinueView,
    XtremeHoldemView,
)

logger = logging.getLogger(__name__)


XH_RAPID_DEAL_WINDOW = 90       # seconds to look back for rapid deals
XH_RAPID_DEAL_THRESHOLD = 3     # rounds within the window before throttling kicks in
XH_RAPID_DEAL_MIN_GAP = 8       # minimum seconds between deals once throttled


class XtremeHoldem(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._rng = create_rng()
        self._active_xtreme_players: set[int] = set()
        self._active_xh_lobbies: dict[int, object] = {}  # channel_id -> lobby or continue view
        # Per-channel deal timestamps for anti-spam throttling.
        # After XH_RAPID_DEAL_THRESHOLD rounds within XH_RAPID_DEAL_WINDOW seconds,
        # the Deal button enforces XH_RAPID_DEAL_MIN_GAP between rounds.
        self._deal_timestamps: dict[int, list[float]] = {}

    def record_deal(self, channel_id: int) -> None:
        """Record a deal timestamp for anti-spam tracking."""
        import time
        now = time.time()
        ts = self._deal_timestamps.setdefault(channel_id, [])
        cutoff = now - XH_RAPID_DEAL_WINDOW
        self._deal_timestamps[channel_id] = [t for t in ts if t >= cutoff] + [now]

    def check_deal_throttle(self, channel_id: int) -> int:
        """Return seconds to wait before dealing, or 0 if no throttle needed."""
        import time
        now = time.time()
        ts = self._deal_timestamps.get(channel_id, [])
        cutoff = now - XH_RAPID_DEAL_WINDOW
        recent = [t for t in ts if t >= cutoff]
        if len(recent) < XH_RAPID_DEAL_THRESHOLD:
            return 0
        last_deal = recent[-1]
        elapsed = now - last_deal
        wait = XH_RAPID_DEAL_MIN_GAP - elapsed
        return max(0, int(wait + 0.999))  # ceil

    @property
    def lb(self):
        return self.bot.get_cog('Leaderboard')

    @commands.Cog.listener()
    async def on_ready(self):
        if self.bot.get_cog('Leaderboard') is None:
            logger.error(
                "%s cog requires Leaderboard cog but it is not loaded. "
                "Commands will not function correctly.",
                self.__class__.__name__,
            )

    @commands.hybrid_command(name='xtremeholdem', aliases=['xhe', 'xh', 'xtreme', 'xholdem'])
    @app_commands.describe(
        ante="Ante amount (Blind bet matches automatically)",
        trips="Optional Player Bonus side bet (pays on hand strength regardless of dealer)",
        spades="Optional Spadez side bet (pays if 5+ spades across all 9 dealt cards)",
        hcb="Optional Hole Card Bonus (pays immediately based on your two hole cards)",
        spin="Optional Bonus Spin bet (triggers a wheel spin if the flop qualifies)",
    )
    async def xtremeholdem(self, ctx, ante: str | None = None,
                           trips: str | None = None, spades: str | None = None,
                           hcb: str | None = None, spin: str | None = None):
        """Xtreme Texas Hold'em — open a table for up to 6 players vs the shared dealer!"""
        lb = self.lb

        # DM solo-play mode — DEBUG_MODE only
        is_dm = isinstance(ctx.channel, discord.DMChannel)
        if is_dm:
            from main import DEBUG_MODE
            if not DEBUG_MODE:
                return await ctx.send("❌ DM play is only available in debug mode.")
            return await self._dm_solo_play(ctx, ante, trips, spades, hcb, spin)

        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "xtremeholdem"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        # Parse tips flag. Accept any common form: -t, -tips, --t, --tips
        # (case-insensitive). Strip from positional args. As a belt-and-
        # suspenders fallback, also scan ctx.message.content for a standalone
        # flag token — that way if hybrid-command arg parsing ever swallows
        # something unexpected we still catch it.
        _TIP_FLAG_TOKENS = {'-t', '-tips', '--t', '--tips'}
        tips_enabled = False
        _raw_args = [ante, trips, spades, hcb, spin]
        _cleaned = []
        for _a in _raw_args:
            if _a is not None and str(_a).strip().lower() in _TIP_FLAG_TOKENS:
                tips_enabled = True
            else:
                _cleaned.append(_a)
        while len(_cleaned) < 5:
            _cleaned.append(None)
        ante, trips, spades, hcb, spin = _cleaned[:5]

        # Fallback: inspect the raw message content for a standalone flag token.
        # Handles edge cases where discord.py's arg parsing didn't surface the
        # flag as a clean positional string for us to strip.
        if not tips_enabled and getattr(ctx, "message", None) is not None:
            content = getattr(ctx.message, "content", "") or ""
            tokens = [t.lower() for t in content.split()]
            if any(t in _TIP_FLAG_TOKENS for t in tokens):
                tips_enabled = True

        import logging as _logging
        _logging.getLogger("cogs.xtreme_holdem").info(
            "xh cmd parsed: user=%s raw_args=%r tips_enabled=%s",
            ctx.author.id, _raw_args, tips_enabled,
        )

        if ante is not None and str(ante).lower() == 'kill':
            return await self._kill_tables(ctx)

        if ante is None or str(ante).lower() == 'help':
            embed = discord.Embed(title="♠️ How to play Xtreme Hold'em (Table)", colour=discord.Colour.blurple())
            embed.description = (
                "**Usage:** `!xtremeholdem <ante> [trips] [spades] [hcb] [spin]`\n\n"
                "Opens a **multiplayer table** — up to **6 players** can join before the game starts.\n"
                "**Quick-join:** If a lobby is already open, running the same command with your bets will **auto-join** it!\n"
                "All players share the same **dealer** and **community cards** but make their own bet decisions.\n\n"
                "**Betting Rounds (per player):**\n"
                "• **Pre-Flop:** Bet **4x** Ante to lock in, or Check\n"
                "• **After Flop:** Bet **2x** Ante to lock in, or Check\n"
                "• **After River:** Bet **1x** Ante or Fold\n\n"
                "**X-tra Bonus** — mandatory (= Ante) — pays only if you beat dealer:\n"
                "RF 500:1 · SF 50:1 · 4oaK 10:1 · FH 3:1 · Flush 1.5:1 · Straight 1:1\n\n"
                "🎡 **Bonus Wheel** — Win with 3oaK or better → spin for 2x–50x!\n\n"
                "**Optional Side Bets (set per player at join):**\n"
                "🃏 `trips` — Player Bonus: pays on hand strength (RF 500:1 to 3oaK 3:1)\n"
                "♠️ `spades` — Spadez: 5+ spades in 9 cards (5=3:1 · 6=8:1 · 7=20:1 · 8=100:1 · 9=1000:1)\n"
                "🃏 `hcb` — Hole Card Bonus: pays on your hole cards (AA 30:1 · AKs 25:1 · AQ/AJ 3:1 · pairs 3-10:1)\n"
                "🎡 `spin` — Bonus Spin: pocket pair OR flop = flush/trips/straight → spin for 5x–500x!\n\n"
                "♻️ **Persistent tables:** After each round, the table stays open — continue with same bets, "
                "new players can join, or leave and cash out.\n\n"
                "💡 Add **`-t`** anywhere in the command (e.g. `!xh 100 -t`) for private strategy "
                "coaching: a read on every betting decision (4x / 2x / 1x) at the table, plus a "
                "review of the line you took at showdown. Once you commit, the tip you committed "
                "on stays put. *What Happened* recap is always shown regardless."
            )
            return await lb._send_response(ctx, embed=embed)

        try:
            ante = int(ante)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid ante amount.")
        if ante <= 0:
            return await lb._send_response(ctx, "❌ You must ante at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, ante):
            return

        def _parse_side(val, name):
            if val is None or val == '0':
                return 0, None
            try:
                v = int(val)
            except ValueError:
                return None, f"❌ Invalid `{name}` amount."
            if v < 0:
                return None, f"❌ `{name}` bet cannot be negative."
            return v, None

        trips_bet, err = _parse_side(trips, "trips")
        if err:
            return await lb._send_response(ctx, err)
        spades_bet, err = _parse_side(spades, "spades")
        if err:
            return await lb._send_response(ctx, err)
        hcb_bet, err = _parse_side(hcb, "hcb")
        if err:
            return await lb._send_response(ctx, err)
        spin_bet, err = _parse_side(spin, "spin")
        if err:
            return await lb._send_response(ctx, err)

        total_cost = ante * 2 + trips_bet + spades_bet + hcb_bet + spin_bet
        if ctx.author.id in self._active_xtreme_players:
            return await lb._send_response(ctx, "❌ You already have an active Xtreme Hold'em game!")

        # Check for existing open lobby / continue view in this channel — quick-join
        channel_id = ctx.channel.id
        existing_lobby = self._active_xh_lobbies.get(channel_id)
        if existing_lobby and not existing_lobby._started and not existing_lobby._cancelled:
            if ctx.author.id in {p.member.id for p in existing_lobby.players}:
                return await lb._send_response(ctx, "❌ You're already seated at the open table!")

            async with existing_lobby._lock:
                if existing_lobby._started or existing_lobby._cancelled:
                    return await lb._send_response(ctx, "❌ That lobby just closed. Try again to open a new one!")
                if len(existing_lobby.players) >= 6:
                    return await lb._send_response(ctx, "❌ The existing table is full!")

                deduct_result = await lb.server_leaderboard.modify_currency(ctx.author.id, -total_cost)
                if not deduct_result["success"]:
                    return await lb._send_response(ctx, f"❌ You need **{total_cost:,}** Bot Bucks to join!")
                player = TablePlayerState(
                    ctx.author, ante, trips_bet, spades_bet, hcb_bet, spin_bet, deduct_result,
                    show_tips=tips_enabled,
                )
                existing_lobby.players.append(player)
                self._active_xtreme_players.add(ctx.author.id)
                should_launch = len(existing_lobby.players) >= 6
                if should_launch:
                    # Claim the launch inside the lock so start_btn/on_timeout can't race us
                    existing_lobby._started = True
                else:
                    existing_lobby._start_lobby_timer()

            if should_launch:
                existing_lobby.stop()
            if existing_lobby.message and not should_launch:
                await existing_lobby.message.edit(embed=existing_lobby._build_lobby_embed(), view=existing_lobby)
            jump_link = ""
            if existing_lobby.message and hasattr(existing_lobby.message, "jump_url"):
                jump_link = f"\n🔗 [Jump to table]({existing_lobby.message.jump_url})"
            await lb._send_response(ctx, f"✅ Joined the open table! **{total_cost:,}** Bucks deducted. ({len(existing_lobby.players)} players seated){jump_link}")
            if should_launch:
                await existing_lobby._safe_launch(None)
            return

        # No existing lobby — create a new one
        deduct_result = await lb.server_leaderboard.modify_currency(ctx.author.id, -total_cost)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You need **{total_cost:,}** Bot Bucks to open this table!")

        self._active_xtreme_players.add(ctx.author.id)
        host_player = TablePlayerState(
            ctx.author, ante, trips_bet, spades_bet, hcb_bet, spin_bet, deduct_result,
            show_tips=tips_enabled,
        )
        lobby = XtremeHoldemLobbyView(lb, self, ctx, host_player, rng=self._rng)
        self._active_xh_lobbies[channel_id] = lobby

        # Clean up lobby reference when lobby ends
        original_stop = lobby.stop
        def patched_lobby_stop():
            self._active_xh_lobbies.pop(channel_id, None)
            original_stop()
        lobby.stop = patched_lobby_stop

        embed = lobby._build_lobby_embed()
        msg = await lb._send_response(ctx, embed=embed, view=lobby)
        lobby.message = msg
        lobby._start_lobby_timer()


    async def _dm_solo_play(self, ctx, ante_raw, trips_raw, spades_raw, hcb_raw, spin_raw):
        """Launch a solo Xtreme Hold'em game in DMs (debug-only testing mode)."""
        lb = self.lb

        # Strip `-t` / `--tips` if present — DM solo always has tips on
        _raw = [ante_raw, trips_raw, spades_raw, hcb_raw, spin_raw]
        _cleaned = [a for a in _raw if not (a is not None and str(a).strip().lower() in ('-t', '--tips'))]
        while len(_cleaned) < 5:
            _cleaned.append(None)
        ante_raw, trips_raw, spades_raw, hcb_raw, spin_raw = _cleaned[:5]

        if ante_raw is None or str(ante_raw).lower() == 'help':
            embed = discord.Embed(title="♠️ Xtreme Hold'em — DM Solo Mode", colour=discord.Colour.blurple())
            embed.description = (
                "**Usage:** `!!xtremeholdem <ante> [trips] [spades] [hcb] [spin]`\n\n"
                "Play **solo vs the dealer** right here in DMs — no lobby, no other players.\n"
                "Same rules as the table version, just faster for testing.\n\n"
                "**Betting Rounds:**\n"
                "• **Pre-Flop:** Bet **4x** Ante or Check\n"
                "• **After Flop:** Bet **2x** Ante or Check\n"
                "• **After River:** Bet **1x** Ante or Fold\n\n"
                "**Side Bets:** `trips`, `spades`, `hcb`, `spin` — same as table mode."
            )
            return await ctx.send(embed=embed)

        try:
            ante = int(ante_raw)
        except (ValueError, TypeError):
            return await ctx.send("❌ Please provide a valid ante amount.")
        if ante <= 0:
            return await ctx.send("❌ You must ante at least 1 Bot Buck!")

        def _parse_side(val, name):
            if val is None or val == '0':
                return 0, None
            try:
                v = int(val)
            except ValueError:
                return None, f"❌ Invalid `{name}` amount."
            if v < 0:
                return None, f"❌ `{name}` bet cannot be negative."
            return v, None

        trips_bet, err = _parse_side(trips_raw, "trips")
        if err:
            return await ctx.send(err)
        spades_bet, err = _parse_side(spades_raw, "spades")
        if err:
            return await ctx.send(err)
        hcb_bet, err = _parse_side(hcb_raw, "hcb")
        if err:
            return await ctx.send(err)
        spin_bet, err = _parse_side(spin_raw, "spin")
        if err:
            return await ctx.send(err)

        total_cost = ante * 2 + trips_bet + spades_bet + hcb_bet + spin_bet

        if ctx.author.id in self._active_xtreme_players:
            return await ctx.send("❌ You already have an active Xtreme Hold'em game!")

        deduct_result = await lb.server_leaderboard.modify_currency(ctx.author.id, -total_cost)
        if not deduct_result["success"]:
            return await ctx.send(f"❌ You need **{total_cost:,}** Bot Bucks to play!")

        self._active_xtreme_players.add(ctx.author.id)

        # Deal cards
        suits = ['♠️', '♥️', '♣️', '♦️']
        ranks = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
        deck = [{'rank': r, 'suit': s} for s in suits for r in ranks]
        self._rng.shuffle(deck)
        player_cards = [deck.pop(), deck.pop()]
        dealer_cards = [deck.pop(), deck.pop()]
        community = [deck.pop() for _ in range(5)]

        view = XtremeHoldemView(
            lb, self, ctx, ante,
            player_cards, dealer_cards, community, deduct_result,
            trips_bet=trips_bet, spades_bet=spades_bet,
            hcb_bet=hcb_bet, spin_bet=spin_bet,
            rng=self._rng,
        )
        view._dm_tips = True
        embed = view._build_preflop_embed()
        msg = await ctx.send(embed=embed, view=view)
        view.message = msg

        # Clean up active player tracking when the view finishes
        original_stop = view.stop
        def patched_stop():
            self._active_xtreme_players.discard(ctx.author.id)
            original_stop()
        view.stop = patched_stop

    async def _kill_tables(self, ctx):
        """Admin: Force-close all active XH lobbies/continue views, refunding wagers."""
        lb = self.lb
        if not lb._is_admin_user(ctx.author.id):
            return await lb._send_response(ctx, "❌ Admin only.")

        if not self._active_xh_lobbies and not self._active_xtreme_players:
            return await lb._send_response(ctx, "✅ No active Xtreme Hold'em lobbies or tables to kill.")

        lobbies_killed = 0       # Pre-deal lobbies (players gathering, no cards dealt)
        continue_killed = 0      # Between-round continue views (persistent tables)
        refunded_total = 0
        refund_details = []
        # Capture player-lock count BEFORE clearing so the report is accurate
        player_locks_before = len(self._active_xtreme_players)

        for channel_id, view in list(self._active_xh_lobbies.items()):
            players = getattr(view, "players", [])
            for player in players:
                # TablePlayerState has total_wagered and member
                wagered = getattr(player, "total_wagered", 0)
                member = getattr(player, "member", None)
                if wagered > 0 and member:
                    await lb.server_leaderboard.modify_currency(member.id, wagered)
                    refunded_total += wagered
                    refund_details.append(f"• **{member.display_name}**: +{wagered:,} Bucks")

            try:
                view.stop()
            except Exception:
                pass

            if isinstance(view, XtremeHoldemContinueView):
                continue_killed += 1
            else:
                # XtremeHoldemLobbyView or anything else defensively counted as a lobby
                lobbies_killed += 1

        # Orphaned player locks are any active IDs left over after lobby cleanup —
        # typically these come from in-progress table views (not tracked in the dict)
        # that hit an error and didn't clean up. Kill releases them here.
        orphaned_locks = len(self._active_xtreme_players)

        # Clear all tracking
        self._active_xh_lobbies.clear()
        self._active_xtreme_players.clear()

        # Build a description that only mentions categories that actually had something
        desc_parts = []
        if lobbies_killed:
            desc_parts.append(f"🪑 **{lobbies_killed}** pre-deal lobb{'y' if lobbies_killed == 1 else 'ies'} closed")
        if continue_killed:
            desc_parts.append(f"♻️ **{continue_killed}** persistent table(s) closed")
        if orphaned_locks:
            desc_parts.append(f"🔓 **{orphaned_locks}** orphaned player lock(s) released")
        if not desc_parts:
            desc_parts.append("Nothing to clean up.")
        desc_parts.append(f"(Total player locks before cleanup: **{player_locks_before}**)")

        embed = discord.Embed(
            title="🔨 Xtreme Hold'em — Kill Sweep",
            description="\n".join(desc_parts),
            colour=discord.Colour.red(),
        )
        if refund_details:
            embed.add_field(name="Refunds", value="\n".join(refund_details[:15]), inline=False)
        embed.add_field(name="Total Refunded", value=f"**{refunded_total:,}** Bucks", inline=False)
        await lb._send_response(ctx, embed=embed)


async def setup(bot):
    await bot.add_cog(XtremeHoldem(bot))
