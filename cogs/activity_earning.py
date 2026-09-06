"""Activity earning cog — pays Bucks for time spent playing tracked games.

Detects what game members are playing via Discord Rich Presence
(``member.activities``) and credits Bucks at a fixed cadence. See
``docs/ACTIVITY_EARNING_PLAN.md`` for the full design.

Daily cap resets at UTC midnight. AFK users (status=idle/offline) skip
ticks. Voice channel presence at tick time grants a 1.5x multiplier.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

import discord
from discord.ext import commands, tasks

from utils.activity_tracker import (
    ACTIVITY_DATA_FILE,
    ActivityTracker,
    TRACKED_GAMES,
    display_name,
    match_game,
)
from utils.ServerLeaderboard import (
    ACTIVITY_DAILY_CAP,
    ACTIVITY_PAYOUT_PER_TICK,
    ACTIVITY_TICK_MINUTES,
    ACTIVITY_VOICE_MULTIPLIER,
)

logger = logging.getLogger(__name__)

# How often the background loop walks active sessions.
# Smaller than the tick window so partial-tick payouts on session end
# happen promptly.
_LOOP_INTERVAL_SECONDS = 60

# Statuses that count as "actively playing" — anything else means AFK.
_ACTIVE_STATUSES = (discord.Status.online, discord.Status.dnd)


class ActivityEarning(commands.Cog):
    """Awards Bucks for time spent playing whitelisted games."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.tracker = ActivityTracker(ACTIVITY_DATA_FILE)
        self._payout_loop.start()

    def cog_unload(self):
        self._payout_loop.cancel()

    # ------------------------------------------------------------------
    # Cross-cog accessors
    # ------------------------------------------------------------------

    @property
    def lb(self):
        return self.bot.get_cog("Leaderboard")

    def _is_feature_enabled(self) -> bool:
        lb = self.lb
        if lb is None:
            return False
        try:
            return bool(lb.game_mgmt.is_enabled("activity_earn"))
        except Exception:
            return True

    # ------------------------------------------------------------------
    # Helpers — game / status / voice detection
    # ------------------------------------------------------------------

    @staticmethod
    def _detect_tracked_game(member: discord.Member | None) -> str | None:
        """Return the canonical key of the first tracked game in the member's activities."""
        if member is None:
            return None
        for activity in getattr(member, "activities", ()) or ():
            atype = getattr(activity, "type", None)
            if atype != discord.ActivityType.playing:
                continue
            key = match_game(getattr(activity, "name", None))
            if key:
                return key
        return None

    @staticmethod
    def _is_active_status(member: discord.Member | None) -> bool:
        if member is None:
            return False
        status = getattr(member, "status", discord.Status.offline)
        return status in _ACTIVE_STATUSES

    @staticmethod
    def _is_in_voice(member: discord.Member | None) -> bool:
        if member is None:
            return False
        voice = getattr(member, "voice", None)
        return bool(voice and getattr(voice, "channel", None))

    # ------------------------------------------------------------------
    # Audit + balance integration
    # ------------------------------------------------------------------

    async def _credit_user(
        self,
        *,
        member: discord.Member,
        bucks: int,
        game_key: str,
        in_voice: bool,
    ) -> None:
        """Credit ``bucks`` to ``member`` and write an audit entry.

        ``bucks`` must already be clamped against the daily cap by the caller.
        Logs as ``game="activity_earn"`` so it's filtered out of !house and
        !gamestats (the key is in ``GamblingAudit._NON_GAMBLING_KEYS``).
        """
        if bucks <= 0:
            return
        lb = self.lb
        if lb is None:
            logger.warning("Leaderboard cog missing — cannot credit activity earnings")
            return

        result = await lb.server_leaderboard.modify_currency(member.id, int(bucks))
        if not result.get("success"):
            logger.warning(
                "Failed to credit activity earnings for %s: %s",
                member.id, result.get("reason"),
            )
            return

        outcome = "earned_voice" if in_voice else "earned"
        # Tag the outcome with the game key for richer audit reporting.
        outcome = f"{outcome}_{game_key}"

        try:
            await lb.gambling_audit.record_result(
                user_id=int(member.id),
                username=getattr(member, "name", None),
                display_name=getattr(member, "display_name", None),
                global_name=getattr(member, "global_name", None),
                nickname=getattr(member, "nick", None),
                game="activity_earn",
                amount_delta=int(bucks),
                balance_before=int(result["previous_balance"]),
                balance_after=int(result["new_balance"]),
                outcome=outcome,
            )
        except Exception:
            logger.exception("Failed to write activity_earn audit entry for %s", member.id)

    # ------------------------------------------------------------------
    # Payout primitives
    # ------------------------------------------------------------------

    async def _pay_partial(
        self,
        *,
        member: discord.Member,
        game_key: str,
        elapsed_seconds: float,
        in_voice: bool,
    ) -> int:
        """Credit a pro-rata payout for ``elapsed_seconds``. Returns paid Bucks."""
        gross = self.tracker.compute_pro_rata(
            elapsed_seconds,
            payout_per_tick=ACTIVITY_PAYOUT_PER_TICK,
            tick_minutes=ACTIVITY_TICK_MINUTES,
            voice_multiplier=ACTIVITY_VOICE_MULTIPLIER,
            in_voice=in_voice,
        )
        if gross <= 0:
            return 0

        # Shop buff hooks: activity_double (2× next tick), activity_extend (+today cap).
        lb = self.bot.get_cog("Leaderboard")
        double_consumed = False
        extra_cap = 0
        if lb is not None:
            try:
                buffs = await lb.server_leaderboard.get_buffs(member.id)
            except Exception:
                buffs = {}
            if buffs.get("activity_double_pending"):
                gross = int(gross * 2)
                await lb.server_leaderboard.set_buff(member.id, activity_double_pending=False)
                double_consumed = True
            today = time.strftime("%Y-%m-%d", time.gmtime())
            if buffs.get("activity_extend_date") == today:
                extra_cap = int(buffs.get("activity_extend_bonus", 0))

        paid = self.tracker.apply_payout(
            user_id=member.id,
            game_key=game_key,
            gross_bucks=gross,
            elapsed_seconds=elapsed_seconds,
            daily_cap=ACTIVITY_DAILY_CAP + extra_cap,
        )
        if paid > 0:
            await self._credit_user(member=member, bucks=paid, game_key=game_key, in_voice=in_voice)
            if double_consumed:
                try:
                    await member.send(
                        embed=discord.Embed(
                            title="2️⃣ Double Tap consumed",
                            description=f"Your next activity tick paid double: **+{paid:,}** Bucks.",
                            colour=discord.Colour.gold(),
                        )
                    )
                except (discord.Forbidden, discord.HTTPException):
                    pass
        return paid

    # ------------------------------------------------------------------
    # Presence event handler
    # ------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_presence_update(self, before: discord.Member, after: discord.Member):
        if not self._is_feature_enabled():
            return
        if after.bot:
            return

        old_session = self.tracker.get_session(after.id)
        new_game = self._detect_tracked_game(after)

        # Case A: not playing tracked game (anymore or ever).
        if new_game is None:
            if old_session is not None:
                await self._end_session(after, old_session)
            return

        # Case B: same tracked game as before — nothing to do.
        if old_session is not None and old_session.game_key == new_game:
            return

        # Case C: switched tracked game → carry-over old, start new.
        if old_session is not None and old_session.game_key != new_game:
            elapsed = max(0.0, time.time() - old_session.last_paid_at)
            in_voice = self._is_in_voice(after)
            await self._pay_partial(
                member=after,
                game_key=old_session.game_key,
                elapsed_seconds=elapsed,
                in_voice=in_voice,
            )
            self.tracker.end_session(after.id)

        # Case D: no session, started a tracked game.
        guild_id = after.guild.id if after.guild else 0
        self.tracker.start_session(
            user_id=after.id,
            guild_id=guild_id,
            game_key=new_game,
        )
        await self.tracker.save()

    async def _end_session(self, member: discord.Member, session) -> None:
        """End a session (game stopped or member went offline)."""
        elapsed = max(0.0, time.time() - session.last_paid_at)
        in_voice = self._is_in_voice(member)
        await self._pay_partial(
            member=member,
            game_key=session.game_key,
            elapsed_seconds=elapsed,
            in_voice=in_voice,
        )
        self.tracker.end_session(member.id)
        await self.tracker.save()

    # ------------------------------------------------------------------
    # Background tick loop
    # ------------------------------------------------------------------

    @tasks.loop(seconds=_LOOP_INTERVAL_SECONDS)
    async def _payout_loop(self):
        if not self._is_feature_enabled():
            return
        await self._tick_active_sessions()

    @_payout_loop.before_loop
    async def _before_payout_loop(self):
        await self.bot.wait_until_ready()
        # Reconcile persisted sessions against current presence state.
        await self._reconcile_on_startup()

    async def _reconcile_on_startup(self):
        """Validate persisted sessions AND scan for in-progress games.

        The scan pass is required because ``on_presence_update`` only
        fires on transitions — members already mid-game when the bot
        connects produce no event, so we have to read ``member.activities``
        directly to pick them up.
        """
        stale_user_ids: list[int] = []
        for user_id, session in list(self.tracker.active.items()):
            guild = self.bot.get_guild(session.guild_id)
            member = guild.get_member(user_id) if guild else None
            if member is None:
                stale_user_ids.append(user_id)
                continue

            current_game = self._detect_tracked_game(member)
            if current_game is None:
                # No longer playing — pay carry-over and clean up.
                elapsed = max(0.0, time.time() - session.last_paid_at)
                await self._pay_partial(
                    member=member,
                    game_key=session.game_key,
                    elapsed_seconds=elapsed,
                    in_voice=self._is_in_voice(member),
                )
                stale_user_ids.append(user_id)
            elif current_game != session.game_key:
                # Switched while bot was down — carry-over old, start new on the same anchor.
                elapsed = max(0.0, time.time() - session.last_paid_at)
                await self._pay_partial(
                    member=member,
                    game_key=session.game_key,
                    elapsed_seconds=elapsed,
                    in_voice=self._is_in_voice(member),
                )
                self.tracker.end_session(user_id)
                self.tracker.start_session(
                    user_id=user_id,
                    guild_id=session.guild_id,
                    game_key=current_game,
                )

        for uid in stale_user_ids:
            self.tracker.end_session(uid)

        started = 0
        for guild in self.bot.guilds:
            for member in guild.members:
                if member.bot:
                    continue
                if self.tracker.get_session(member.id) is not None:
                    continue
                game_key = self._detect_tracked_game(member)
                if game_key is None:
                    continue
                self.tracker.start_session(
                    user_id=member.id,
                    guild_id=guild.id,
                    game_key=game_key,
                )
                started += 1

        if started:
            logger.info(
                "Activity tracker startup scan: started %d in-progress session(s)",
                started,
            )

        await self.tracker.save()

    async def _tick_active_sessions(self):
        """Walk every active session and pay full ticks where due."""
        if not self.tracker.active:
            return
        tick_seconds = ACTIVITY_TICK_MINUTES * 60
        now = time.time()
        dirty = False

        for user_id, session in list(self.tracker.active.items()):
            guild = self.bot.get_guild(session.guild_id)
            member = guild.get_member(user_id) if guild else None
            if member is None:
                # Drop sessions stuck >24h without a resolvable member —
                # otherwise an uncached/departed member's session lingers forever.
                if now - session.last_paid_at > 86400:
                    logger.info(
                        "Dropping phantom activity session for uid=%s (>24h, member unresolved)",
                        user_id,
                    )
                    self.tracker.end_session(user_id)
                    dirty = True
                continue

            # Verify the user is still playing the tracked game and online.
            current_game = self._detect_tracked_game(member)
            if current_game is None or current_game != session.game_key:
                # Presence event likely missed — clean up.
                await self._end_session(member, session)
                dirty = True
                continue

            elapsed = now - session.last_paid_at
            if elapsed < tick_seconds:
                continue

            if not self._is_active_status(member):
                # AFK — skip the tick window and advance the anchor so we don't
                # accumulate unpaid AFK time that pays out the moment they
                # come back online.
                session.last_paid_at = now
                dirty = True
                continue

            in_voice = self._is_in_voice(member)
            paid = await self._pay_partial(
                member=member,
                game_key=session.game_key,
                elapsed_seconds=tick_seconds,
                in_voice=in_voice,
            )
            # Advance anchor by exactly one tick window (not now-time) so that
            # ticks stay aligned with the session start regardless of loop drift.
            session.last_paid_at += tick_seconds
            dirty = True
            if paid <= 0:
                # Hit daily cap — let the session keep ticking but no further
                # payouts until UTC midnight. Cheap enough to keep walking.
                pass

        if dirty:
            await self.tracker.save()

    # ------------------------------------------------------------------
    # User commands
    # ------------------------------------------------------------------

    @commands.group(name="activity", invoke_without_command=True)
    async def activity_group(self, ctx: commands.Context):
        """Show your current activity earning status and today's progress."""
        lb = self.lb
        if lb is None:
            await ctx.send("Leaderboard cog not loaded.")
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        author = ctx.author
        member = ctx.guild.get_member(author.id) if ctx.guild else None
        session = self.tracker.get_session(author.id)
        totals = self.tracker.get_daily(author.id)
        remaining = max(0, ACTIVITY_DAILY_CAP - totals.earned)

        embed = discord.Embed(
            title="🎮 Activity Earning",
            colour=discord.Colour.green() if session else discord.Colour.greyple(),
        )

        if session:
            elapsed = int(time.time() - session.started_at)
            in_voice = self._is_in_voice(member)
            mult = f" · 🎙️ ×{ACTIVITY_VOICE_MULTIPLIER:g}" if in_voice else ""
            embed.add_field(
                name="Current session",
                value=(
                    f"**{display_name(session.game_key)}**\n"
                    f"Elapsed: `{_format_duration(elapsed)}`{mult}\n"
                    f"Next tick: `{_format_duration(max(0, ACTIVITY_TICK_MINUTES*60 - int(time.time() - session.last_paid_at)))}`"
                ),
                inline=False,
            )
        else:
            embed.add_field(
                name="Current session",
                value="_Not playing a tracked game._",
                inline=False,
            )

        # Today's earnings — by game
        if totals.earned > 0:
            lines = [f"**{totals.earned:,}** Bucks earned today"]
            for gk, amt in sorted(totals.by_game.items(), key=lambda kv: -kv[1]):
                lines.append(f"  • {display_name(gk)}: {amt:,}")
            today_str = "\n".join(lines)
        else:
            today_str = "_No activity earnings yet today._"
        embed.add_field(name=f"Today ({totals.date} UTC)", value=today_str, inline=False)

        embed.add_field(
            name="Daily cap",
            value=(
                f"**{remaining:,}** / {ACTIVITY_DAILY_CAP:,} Bucks remaining\n"
                f"Resets at UTC midnight."
            ),
            inline=False,
        )

        embed.set_footer(
            text=f"Base rate: {ACTIVITY_PAYOUT_PER_TICK} Bucks per {ACTIVITY_TICK_MINUTES} min — "
                 f"{ACTIVITY_VOICE_MULTIPLIER:g}× while in voice"
        )
        await lb._send_response(ctx, embed=embed)

    @activity_group.command(name="help")
    async def activity_help(self, ctx: commands.Context):
        """Detailed guide — payout rates, mechanics, commands, and shop buffs."""
        lb = self.lb
        if lb is None or not await lb._ensure_allowed_channel(ctx):
            return

        p = ctx.clean_prefix
        per_hour = int(ACTIVITY_PAYOUT_PER_TICK * (60 / ACTIVITY_TICK_MINUTES))
        per_hour_voice = int(per_hour * ACTIVITY_VOICE_MULTIPLIER)
        hours_to_cap = ACTIVITY_DAILY_CAP / per_hour

        embed = discord.Embed(
            title="🎮 Activity Earning — Help",
            description=(
                "Earn Bucks just by playing tracked games. The bot watches your "
                "Discord Rich Presence and credits you on a fixed cadence."
            ),
            colour=discord.Colour.blurple(),
        )

        embed.add_field(
            name="💰 Payout rates",
            value=(
                f"• **{ACTIVITY_PAYOUT_PER_TICK} Bucks** per **{ACTIVITY_TICK_MINUTES}-minute** tick\n"
                f"• That's **{per_hour:,}/hour** solo, **{per_hour_voice:,}/hour** in voice\n"
                f"• Voice multiplier: **×{ACTIVITY_VOICE_MULTIPLIER:g}** while connected to any voice channel\n"
                f"• Daily cap: **{ACTIVITY_DAILY_CAP:,} Bucks** "
                f"(≈{hours_to_cap:.1f}h solo, ≈{hours_to_cap / ACTIVITY_VOICE_MULTIPLIER:.1f}h in voice)\n"
                f"• Cap resets at **UTC midnight** (calendar day, not rolling 24h)"
            ),
            inline=False,
        )

        embed.add_field(
            name="⚙️ How it works",
            value=(
                "• A session starts when Discord reports you playing a tracked game\n"
                f"• Every {ACTIVITY_TICK_MINUTES} min the bot pays out one full tick\n"
                "• Switching games mid-session pays a pro-rata carry-over for the previous game\n"
                "• Stopping the game (or going offline) pays the partial tick you've earned"
            ),
            inline=False,
        )

        embed.add_field(
            name="😴 AFK rules",
            value=(
                "• You must be **online** or **DND** for ticks to pay\n"
                "• **Idle / offline / invisible** ticks are skipped — no accumulation while AFK\n"
                "• The session anchor advances past skipped ticks, so coming back online "
                "won't dump a flood of unpaid Bucks"
            ),
            inline=False,
        )

        names = sorted(cfg["display"] for cfg in TRACKED_GAMES.values())
        mid = (len(names) + 1) // 2
        col1 = "\n".join(f"• {n}" for n in names[:mid])
        col2 = "\n".join(f"• {n}" for n in names[mid:])
        embed.add_field(
            name=f"🎯 Tracked games ({len(names)})",
            value=f"{col1}\n{col2}" if col2 else col1,
            inline=False,
        )
        embed.add_field(
            name="ℹ️ Note on game detection",
            value=(
                "Detection relies on the game reporting itself to Discord Rich Presence. "
                "Launcher variants and aliases (e.g. *Overwatch 2*, *EU4*, *Civ VI*) are matched, "
                "but if your client hides activity in Discord settings the bot can't see it."
            ),
            inline=False,
        )

        embed.add_field(
            name="🛒 Shop buffs",
            value=(
                f"• `{p}use activity_double` — Your **next tick** pays 2× (stacks with voice multiplier)\n"
                f"• `{p}use activity_extend` — **+2,000** to today's daily cap (stackable, resets UTC midnight)"
            ),
            inline=False,
        )

        embed.add_field(
            name="📜 Commands",
            value=(
                f"• `{p}activity` — Current session + today's earnings + cap remaining\n"
                f"• `{p}activity games` — Quick list of tracked games + base rate\n"
                f"• `{p}activity help` — This page\n"
                f"• `{p}playtime [@user]` — Today + lifetime playtime per game\n"
                f"• `{p}gameleaderboard [game]` — Top 10 by lifetime playtime "
                f"(overall or per-game)"
            ),
            inline=False,
        )

        embed.set_footer(
            text="Activity payouts are excluded from !house and !gamestats — they're income, not gambling."
        )
        await lb._send_response(ctx, embed=embed)

    @activity_group.command(name="games")
    async def activity_games(self, ctx: commands.Context):
        """List tracked games and the current payout rate."""
        lb = self.lb
        if lb is None or not await lb._ensure_allowed_channel(ctx):
            return

        names = sorted(cfg["display"] for cfg in TRACKED_GAMES.values())
        embed = discord.Embed(
            title="🎮 Tracked Games",
            description="\n".join(f"• {name}" for name in names),
            colour=discord.Colour.blurple(),
        )
        embed.add_field(
            name="Payout",
            value=(
                f"**{ACTIVITY_PAYOUT_PER_TICK}** Bucks per **{ACTIVITY_TICK_MINUTES}** minutes\n"
                f"**{ACTIVITY_VOICE_MULTIPLIER:g}×** while in any voice channel\n"
                f"Daily cap: **{ACTIVITY_DAILY_CAP:,}** Bucks (resets UTC midnight)"
            ),
            inline=False,
        )
        embed.set_footer(text="Status must be online or DND — idle/offline ticks are skipped.")
        await lb._send_response(ctx, embed=embed)

    @commands.command(name="playtime")
    async def playtime(self, ctx: commands.Context, member: discord.Member | None = None):
        """Show today and lifetime playtime per tracked game."""
        lb = self.lb
        if lb is None or not await lb._ensure_allowed_channel(ctx):
            return
        target = member or ctx.author

        totals = self.tracker.get_daily(target.id)
        lifetime = self.tracker.get_lifetime(target.id)

        embed = discord.Embed(
            title=f"🎮 Playtime — {target.display_name}",
            colour=discord.Colour.blurple(),
        )

        if totals.earned > 0:
            today_lines = [f"**{totals.earned:,}** Bucks"]
            for gk, amt in sorted(totals.by_game.items(), key=lambda kv: -kv[1]):
                today_lines.append(f"  • {display_name(gk)}: {amt:,}")
            embed.add_field(name=f"Today ({totals.date} UTC)", value="\n".join(today_lines), inline=False)
        else:
            embed.add_field(name=f"Today ({totals.date} UTC)", value="_No earnings yet today._", inline=False)

        if lifetime:
            sorted_games = sorted(lifetime.items(), key=lambda kv: -kv[1].seconds)
            lines = []
            total_seconds = 0
            total_bucks = 0
            for gk, stats in sorted_games:
                lines.append(
                    f"• **{display_name(gk)}** — {_format_duration(stats.seconds)} "
                    f"(+{stats.bucks:,} Bucks)"
                )
                total_seconds += stats.seconds
                total_bucks += stats.bucks
            lines.insert(0, f"**Total:** {_format_duration(total_seconds)} · +{total_bucks:,} Bucks")
            embed.add_field(name="Lifetime", value="\n".join(lines), inline=False)
        else:
            embed.add_field(name="Lifetime", value="_No tracked playtime yet._", inline=False)

        await lb._send_response(ctx, embed=embed)

    @commands.command(name="gameleaderboard", aliases=["gamelb", "playtimelb"])
    async def gameleaderboard(self, ctx: commands.Context, *, game: str | None = None):
        """Top 10 members by lifetime playtime, overall or for a specific game."""
        lb = self.lb
        if lb is None or not await lb._ensure_allowed_channel(ctx):
            return

        # Resolve game filter (accept canonical key or display name)
        filter_key: str | None = None
        if game:
            game_lower = game.strip().lower()
            for k, cfg in TRACKED_GAMES.items():
                if k == game_lower or cfg["display"].lower() == game_lower:
                    filter_key = k
                    break
                for alias in cfg["aliases"]:
                    if alias.lower() == game_lower:
                        filter_key = k
                        break
                if filter_key:
                    break
            if filter_key is None:
                await lb._send_response(
                    ctx,
                    f"❌ Unknown game `{game}`. Use `{ctx.clean_prefix}activity games` to see the list.",
                )
                return

        # Aggregate per user
        rows: list[tuple[int, int, int]] = []  # (user_id, seconds, bucks)
        for uid, games in self.tracker.all_lifetime().items():
            if filter_key:
                stats = games.get(filter_key)
                if stats is None or stats.seconds <= 0:
                    continue
                rows.append((uid, stats.seconds, stats.bucks))
            else:
                total_s = sum(s.seconds for s in games.values())
                total_b = sum(s.bucks for s in games.values())
                if total_s <= 0:
                    continue
                rows.append((uid, total_s, total_b))

        if not rows:
            await lb._send_response(ctx, "_No tracked playtime yet._")
            return

        rows.sort(key=lambda r: -r[1])
        rows = rows[:10]

        title = f"🏆 Playtime Leaderboard — {display_name(filter_key)}" if filter_key else "🏆 Playtime Leaderboard"
        embed = discord.Embed(title=title, colour=discord.Colour.gold())

        lines = []
        guild = ctx.guild
        for rank, (uid, seconds, bucks) in enumerate(rows, start=1):
            member = guild.get_member(uid) if guild else None
            name = member.display_name if member else f"User {uid}"
            lines.append(f"`{rank:>2}.` **{name}** — {_format_duration(seconds)} (+{bucks:,} Bucks)")
        embed.description = "\n".join(lines)
        await lb._send_response(ctx, embed=embed)

    @activity_group.command(name="stats")
    async def activity_stats(self, ctx: commands.Context):
        """Admin — total Bucks paid out today and overall from activity earning."""
        lb = self.lb
        if lb is None or not await lb._ensure_allowed_channel(ctx):
            return
        if not lb._is_admin_user(ctx.author.id):
            await lb._send_response(ctx, "❌ Admin only.")
            return

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        today_total = 0
        today_users = 0
        active_count = len(self.tracker.active)
        lifetime_total = 0

        for uid, totals in self.tracker.daily.items():
            if totals.date == today and totals.earned > 0:
                today_total += totals.earned
                today_users += 1

        for games in self.tracker.lifetime.values():
            for stats in games.values():
                lifetime_total += stats.bucks

        embed = discord.Embed(title="🎮 Activity Earning — Admin Stats", colour=discord.Colour.blurple())
        embed.add_field(
            name="Today (UTC)",
            value=f"**{today_total:,}** Bucks paid · {today_users} users",
            inline=False,
        )
        embed.add_field(
            name="Lifetime",
            value=f"**{lifetime_total:,}** Bucks paid (all-time)",
            inline=False,
        )
        embed.add_field(name="Active sessions right now", value=f"**{active_count}**", inline=False)
        await lb._send_response(ctx, embed=embed)


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------

def _format_duration(seconds: int | float) -> str:
    """Pretty-print a duration: ``1h 23m`` / ``45m`` / ``42s``."""
    s = max(0, int(seconds))
    if s < 60:
        return f"{s}s"
    minutes, sec = divmod(s, 60)
    if minutes < 60:
        return f"{minutes}m" if sec == 0 else f"{minutes}m {sec}s"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours}h" if minutes == 0 else f"{hours}h {minutes}m"
    days, hours = divmod(hours, 24)
    return f"{days}d {hours}h" if hours else f"{days}d"


async def setup(bot: commands.Bot):
    await bot.add_cog(ActivityEarning(bot))
