import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks
import datetime
import zoneinfo
import json
import os
import random
import tempfile

from utils.rng import create_rng

from utils.constants import (
    LOTTERY_INITIAL_POT,
    LOTTERY_DAILY_INJECTION,
    LOTTERY_CONSOLATION_PRIZES,
    LOTTERY_MUST_WIN_ROLLOVERS,
    LOTTERY_DIGITS,
    LOTTERY_NUMBER_SPACE,
    LOTTERY_MAX_TICKETS_PER_DRAW,
)
from utils.lottery_draw import compute_draw

logger = logging.getLogger(__name__)

# Timezone — America/New_York handles EST ↔ EDT (daylight savings) automatically.
LOTTERY_TZ = zoneinfo.ZoneInfo("America/New_York")

# Draw time — change DRAW_HOUR to move the daily drawing.
DRAW_HOUR = 20  # 8 PM
DRAW_TIME = datetime.time(hour=DRAW_HOUR, minute=0, second=0, tzinfo=LOTTERY_TZ)

# Human-readable draw time for embed text.  Derived from DRAW_HOUR so it
# stays in sync when the hour is changed.
_draw_hour_12 = DRAW_HOUR % 12 or 12
_draw_ampm = "AM" if DRAW_HOUR < 12 else "PM"
DRAW_TIME_DISPLAY = f"{_draw_hour_12}:{DRAW_TIME.minute:02d} {_draw_ampm} Eastern"

# Minutes before draw time to send reminders.  Add/remove entries to change
# which reminders fire.  E.g. add 180 for a 3-hour reminder.
REMINDER_MINUTES_BEFORE = [180, 120, 90, 60, 30]

# A `tasks.loop(time=...)` only fires while the process is alive, so every
# 8 PM that passes during downtime is a draw that never happened.  On boot the
# cog reconciles against `last_draw_date` and credits each missed night's
# injection + rollover (it does NOT resolve tickets retroactively).  The cap is
# a sanity valve: a corrupt or wildly stale date must not mint a fortune.
MAX_CATCHUP_NIGHTS = 60

# Ticket width and the resulting number space live in utils/constants.py and are
# re-exported here because that's where everything already imports them from.
# An exact match is 1 in LOTTERY_NUMBER_SPACE.
__all_lottery_space__ = (LOTTERY_DIGITS, LOTTERY_NUMBER_SPACE, LOTTERY_MAX_TICKETS_PER_DRAW)

# ── Free Ticket Sunday ────────────────────────────────────────────────
# Everyone in a server with a lottery channel is auto-enrolled in the Sunday
# draw with one free Quick Pick. Granted in the morning so there's a full day
# to top up, announced in the lottery channels only — deliberately no DMs.
FREE_TICKET_WEEKDAY = 6  # Monday=0 … Sunday=6
FREE_TICKET_HOUR = 10    # 10 AM Eastern
FREE_TICKET_TIME = datetime.time(hour=FREE_TICKET_HOUR, minute=0, second=0, tzinfo=LOTTERY_TZ)
_ft_hour_12 = FREE_TICKET_HOUR % 12 or 12
FREE_TICKET_TIME_DISPLAY = f"{_ft_hour_12}:00 {'AM' if FREE_TICKET_HOUR < 12 else 'PM'} Eastern"
# Runaway guard, not a policy — logged if a server is ever big enough to hit it.
MAX_FREE_TICKET_RECIPIENTS = 2000

# ── Half-price weekend ────────────────────────────────────────────────
# Tickets cost half on Sunday and Monday (ET). The draw still scales
# consolation prizes off the FULL ticket price, so these are strictly the best
# nights to play — which is the point.
DISCOUNT_WEEKDAYS = frozenset({6, 0})  # Sunday, Monday
TICKET_DISCOUNT_DIVISOR = 2


def ticket_discount_active(now: datetime.datetime | None = None) -> bool:
    """Whether half-price tickets are running right now (ET)."""
    now = now or datetime.datetime.now(LOTTERY_TZ)
    return now.weekday() in DISCOUNT_WEEKDAYS


def discounted_ticket_price(base_price: int) -> int:
    """Half price, never below 1 Buck."""
    return max(1, int(base_price) // TICKET_DISCOUNT_DIVISOR)


def jackpot_chance(ticket_count: int) -> float:
    """Probability (0-1) that *ticket_count* distinct Quick Picks hit the jackpot.

    ``1 - (1 - 1/100000)^n`` — the real number.  The display used to multiply
    the holder's *share* of tickets by a dead legacy constant, which both
    overstated the odds by up to 3,333x and made them independent of how many
    tickets you actually bought.
    """
    if ticket_count <= 0:
        return 0.0
    return 1.0 - (1.0 - 1.0 / LOTTERY_NUMBER_SPACE) ** ticket_count


def format_jackpot_chance(ticket_count: int) -> str:
    """Human-readable odds, e.g. ``0.001% (1 in 100,000)``."""
    p = jackpot_chance(ticket_count)
    if p <= 0:
        return "0% (no tickets)"
    return f"{p * 100:.3f}% (1 in {round(1 / p):,})"


def count_missed_draws(last_draw_date, latest_draw_date) -> int:
    """Whole draws skipped between two draw dates (never negative)."""
    if last_draw_date is None:
        return 0
    return max(0, (latest_draw_date - last_draw_date).days)


def is_free_ticket_draw(draw_date: datetime.date) -> bool:
    """Whether the draw on *draw_date* is a Free Ticket Sunday draw."""
    return draw_date.weekday() == FREE_TICKET_WEEKDAY


def _format_minutes(minutes: int) -> str:
    """Return a human-friendly string for a duration in minutes.

    Examples: 30 → '30 minutes', 60 → '1 hour', 90 → '1 hour 30 minutes',
    120 → '2 hours'.
    """
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    hours, mins = divmod(minutes, 60)
    parts = [f"{hours} hour{'s' if hours != 1 else ''}"]
    if mins:
        parts.append(f"{mins} minute{'s' if mins != 1 else ''}")
    return " ".join(parts)


def _build_reminder_times() -> list[datetime.time]:
    """Compute a list of `datetime.time` objects for each reminder offset."""
    times = []
    for mins in sorted(REMINDER_MINUTES_BEFORE, reverse=True):
        dt = datetime.datetime.combine(
            datetime.date.today(),
            DRAW_TIME,
            tzinfo=LOTTERY_TZ,
        ) - datetime.timedelta(minutes=mins)
        times.append(dt.timetz())
    return times


class Lottery(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._rng = create_rng()
        self.data_file = 'data/lottery.json'
        self.load_data()
        self.daily_draw.start()
        self.lottery_reminders.start()
        self.free_ticket_grant.start()

    async def cog_check(self, ctx):
        lb = self.bot.get_cog("Leaderboard")
        if lb and lb._is_high_roller_channel(ctx.channel):
            await lb._send_response(ctx, "❌ This command is not available in the **High Roller Club**. This channel is for high-stakes gambling only!")
            return False
        return True

    @staticmethod
    def _default_state() -> dict:
        return {
            "pot": LOTTERY_INITIAL_POT,
            "ticket_price": 100,
            "tickets": [],        # List of dicts: {"user_id": 123, "number": "12345"}
            "channel_ids": [],
            "rollover_count": 0,  # consecutive nights the jackpot rolled over
            "must_win": False,    # next draw is a guaranteed-payout night
            "last_draw_date": None,  # ET date (ISO) of the last draw that ran
            # ET date (ISO) of the draw the last free-ticket grant was for.
            # Makes the Sunday grant idempotent across restarts.
            "last_free_ticket_date": None,
        }

    def _read_state_file(self) -> dict | None:
        """Read the state file, falling back to the backup, then to None.

        A raw ``json.load`` here used to abort ``__init__``, which made
        ``main.py`` log an extension-load failure and boot the bot with **no
        lottery at all** — no draws, no reminders, no pot growth — until
        somebody read the log.  A corrupt file now degrades to defaults.
        """
        for path in (self.data_file, self.data_file + ".bak"):
            if not os.path.exists(path):
                continue
            try:
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    if path != self.data_file:
                        logger.warning("Recovered lottery state from %s", path)
                    return loaded
                logger.warning("Lottery state in %s is not an object — ignoring", path)
            except (json.JSONDecodeError, OSError):
                logger.exception("Could not read lottery state from %s", path)
        return None

    def load_data(self):
        """Loads lottery state and migrates old schemas."""
        os.makedirs('data', exist_ok=True)
        loaded = self._read_state_file()
        if loaded is None:
            self.data = self._default_state()
            self.save_data()
            return

        self.data = loaded

        # Migrate old 'entries' array to the new 'tickets' dict architecture
        if "entries" in self.data:
            del self.data["entries"]
            self.data["tickets"] = []

        # Migrate single channel_id → channel_ids list
        if "channel_id" in self.data and "channel_ids" not in self.data:
            old_id = self.data.pop("channel_id")
            self.data["channel_ids"] = [old_id] if old_id else []

        # Backfill anything a newer schema added.
        for key, value in self._default_state().items():
            self.data.setdefault(key, value)

        self._migrate_ticket_width()
        self.save_data()

    def _migrate_ticket_width(self) -> None:
        """Re-issue any ticket that isn't the current Quick Pick width.

        Widening LOTTERY_DIGITS mid-draw would otherwise leave narrow tickets in
        the pot, and `suffix_match_depth` compares TRAILING digits — so a 5-digit
        ticket against a 7-digit winning number could never exceed depth 5 and
        could never win the jackpot, while still costing full price. They bought
        a random number, so they get a random number of the right width."""
        tickets = self.data.get("tickets") or []
        stale = [t for t in tickets if len(str(t.get("number", ""))) != LOTTERY_DIGITS]
        if not stale:
            return
        replacements = self._quick_picks(len(stale))
        for t, num in zip(stale, replacements):
            t["number"] = num
        logger.warning(
            "Lottery: re-issued %d ticket(s) to the current %d-digit width.",
            len(stale), LOTTERY_DIGITS,
        )

    def is_must_win(self) -> bool:
        """Whether the next draw is a guaranteed-payout 'must-be-won' night.

        Triggers purely on the rollover count — i.e. after
        ``LOTTERY_MUST_WIN_ROLLOVERS`` consecutive nights with no jackpot
        winner. (The sticky ``must_win`` flag carries a must-win night forward
        when nobody buys a ticket, so the guarantee isn't lost.)
        """
        return bool(
            self.data.get("must_win")
            or self.data.get("rollover_count", 0) >= LOTTERY_MUST_WIN_ROLLOVERS
        )

    def _get_lottery_channels(self) -> list:
        """Return all valid lottery announcement channels."""
        channels = []
        for cid in self.data.get("channel_ids", []):
            ch = self.bot.get_channel(cid)
            if ch:
                channels.append(ch)
        return channels

    def save_data(self):
        """Atomically persist lottery state.

        Writes to a temp file and ``os.replace``s it in, matching
        ``ServerLeaderboard._save_data``: a plain ``open(..., 'w')`` truncates
        first, so a crash mid-write left a corrupt file.  Keeps the previous
        good copy as ``.bak``.

        Deliberately does NOT raise.  This is called from inside the draw
        loop, and discord.py treats an ``OSError`` escaping a task iteration as
        a retryable failure — it would leave ``_next_iteration`` unchanged and
        re-run the entire draw after a backoff.  A transient file lock must not
        be able to pay the jackpot twice.
        """
        target_dir = os.path.dirname(os.path.abspath(self.data_file))
        temp_path = None
        try:
            os.makedirs(target_dir, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode='w', dir=target_dir, suffix='.tmp', delete=False, encoding='utf-8'
            ) as tmp:
                temp_path = tmp.name
                json.dump(self.data, tmp, indent=4)
            if os.path.exists(self.data_file):
                try:
                    os.replace(self.data_file, self.data_file + ".bak")
                except OSError:
                    pass  # a missing backup is survivable; a lost write isn't
            os.replace(temp_path, self.data_file)
        except Exception:
            logger.exception("Failed to save lottery state to %s", self.data_file)
            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass

    def reset_lottery_state(self) -> dict:
        """Nuclear wipe of lottery tickets and pot. Called by the
        !reseteconomy command. Preserves `channel_ids` (not economy state).
        Idempotent.

        Returns a summary dict:
            tickets_cleared: int — number of ticket entries removed
            pot_wiped: int — previous pot amount (Bucks that were in the pot)
        """
        tickets_cleared = len(self.data.get("tickets", []) or [])
        pot_wiped = int(self.data.get("pot", 0) or 0)
        channel_ids = list(self.data.get("channel_ids", []) or [])
        self.data = {
            **self._default_state(),
            "ticket_price": int(self.data.get("ticket_price", 100) or 100),
            "channel_ids": channel_ids,
            # Keep the draw clock where it is — an economy reset shouldn't make
            # the next boot think it owes a month of catch-up injections.
            "last_draw_date": self.data.get("last_draw_date"),
        }
        self.save_data()
        return {
            "tickets_cleared": tickets_cleared,
            "pot_wiped": pot_wiped,
        }

    def cog_unload(self):
        self.daily_draw.cancel()
        self.lottery_reminders.cancel()
        self.free_ticket_grant.cancel()

    @commands.hybrid_command(name='setlotterychannel', aliases=['slc'])
    @app_commands.describe(action="add, remove, list, or help")
    async def set_lottery_channel(self, ctx, action: str = "help"):
        """Manage lottery announcement channels. Use add/remove/list/help."""
        leaderboard_cog = self.bot.get_cog("Leaderboard")
        if not leaderboard_cog or not leaderboard_cog._is_admin_user(ctx.author.id):
            return await leaderboard_cog._send_response(ctx, "❌ You do not have permission to use this command.")

        action = action.strip().lower()
        channel_ids = self.data.get("channel_ids", [])

        if action == "add":
            if ctx.channel.id in channel_ids:
                return await leaderboard_cog._send_response(ctx, f"ℹ️ This channel is already a lottery announcement channel.")
            channel_ids.append(ctx.channel.id)
            self.data["channel_ids"] = channel_ids
            self.save_data()
            return await leaderboard_cog._send_response(
                ctx,
                f"✅ Added <#{ctx.channel.id}> as a lottery announcement channel.\n"
                f"Drawings and reminders at **{DRAW_TIME_DISPLAY}** will be posted here."
            )

        if action == "remove":
            if ctx.channel.id not in channel_ids:
                return await leaderboard_cog._send_response(ctx, f"ℹ️ This channel is not a lottery announcement channel.")
            channel_ids.remove(ctx.channel.id)
            self.data["channel_ids"] = channel_ids
            self.save_data()
            return await leaderboard_cog._send_response(ctx, f"✅ Removed <#{ctx.channel.id}> from lottery announcements.")

        if action == "list":
            if not channel_ids:
                return await leaderboard_cog._send_response(ctx, "ℹ️ No lottery announcement channels configured. Use `!setlotterychannel add` in a channel.")
            lines = [f"• <#{cid}>" for cid in channel_ids]
            embed = discord.Embed(
                title="🎟️ Lottery Announcement Channels",
                description="\n".join(lines),
                colour=discord.Colour.gold(),
            )
            embed.set_footer(text=f"Drawings and reminders fire at {DRAW_TIME_DISPLAY}")
            return await leaderboard_cog._send_response(ctx, embed=embed)

        # help (default)
        p = getattr(self.bot, "command_prefix", "!") or "!"
        embed = discord.Embed(
            title="🎟️ Lottery Channel Setup",
            description=(
                f"**`{p}setlotterychannel add`** — Add current channel to announcements\n"
                f"**`{p}setlotterychannel remove`** — Remove current channel\n"
                f"**`{p}setlotterychannel list`** — Show all announcement channels\n"
                f"**`{p}setlotterychannel help`** — This help message\n\n"
                f"Alias: `{p}slc`"
            ),
            colour=discord.Colour.blurple(),
        )
        await leaderboard_cog._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='forcelottery')
    async def force_lottery(self, ctx):
        """Admin command to force a drawing right now."""
        leaderboard_cog = self.bot.get_cog("Leaderboard")
        if not leaderboard_cog or not leaderboard_cog._is_admin_user(ctx.author.id):
            return await leaderboard_cog._send_response(ctx, "❌ You do not have permission to force a drawing.")

        if not await leaderboard_cog._check_game_enabled(ctx, "lottery"): return

        channels = self._get_lottery_channels()
        if not channels:
            return await leaderboard_cog._send_response(ctx, "❌ No lottery channels set. Use `!setlotterychannel add` first.")

        await leaderboard_cog._send_response(ctx, "🎲 **Admin Override:** Forcing the mega lottery drawing now...")
        try:
            await self._run_draw(channels)
        except Exception as e:
            await leaderboard_cog._send_response(ctx, f"❌ The draw encountered an error: `{e}`")
            raise
        posted_in = ", ".join(f"<#{ch.id}>" for ch in channels if ch.id != ctx.channel.id)
        if posted_in:
            await leaderboard_cog._send_response(ctx, f"✅ Draw complete! Results posted in {posted_in}.")

    @commands.hybrid_command(name='lottery')
    async def view_lottery(self, ctx):
        """View the current pot and your quick pick numbers."""
        leaderboard_cog = self.bot.get_cog("Leaderboard")
        if not leaderboard_cog: return
        if not await leaderboard_cog._ensure_allowed_channel(ctx): return
        if not await leaderboard_cog._check_game_enabled(ctx, "lottery"): return

        user_tickets = [t["number"] for t in self.data["tickets"] if t["user_id"] == ctx.author.id]
        total_tickets = len(self.data["tickets"])
        
        promo = self.promo_state()
        price_line = (
            f"🎫 **Ticket Price:** ~~{promo['base_ticket_price']:,}~~ "
            f"**{promo['ticket_price']:,}** Bucks 🏷️ *half price today*"
            if promo["discount_active"]
            else f"🎫 **Ticket Price:** {promo['ticket_price']:,} Bucks"
        )
        embed = discord.Embed(title="🎟️ The Mega Lottery", colour=discord.Colour.gold())
        embed.description = (
            f"The draw happens every night at **{DRAW_TIME_DISPLAY}**.\n\n"
            f"💰 **Current JackPot:** {self.data['pot']:,} Bot Bucks\n"
            f"{price_line}\n\n"
            f"{self._promo_line(promo)}"
            f"{self._must_win_line()}"
        )

        if user_tickets:
            # Format the numbers nicely. If they have a ton, truncate so Discord doesn't crash.
            ticket_str = ", ".join(f"`{num}`" for num in user_tickets)
            if len(ticket_str) > 1000:
                ticket_str = ticket_str[:950] + "... *(and more)*"
            embed.add_field(name=f"Your Tickets ({len(user_tickets)})", value=ticket_str, inline=False)

            embed.set_footer(text=(
                f"Total tickets sold: {total_tickets} | "
                f"Your jackpot chance tonight: {format_jackpot_chance(len(user_tickets))}"
            ))
        else:
            embed.add_field(name="Your Tickets", value="*You don't have any tickets for tonight's draw.*", inline=False)
            embed.set_footer(text=f"Total tickets sold: {total_tickets} | Use !buyticket to enter!")

        await leaderboard_cog._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='buyticket', aliases=['buytickets'])
    @app_commands.describe(amount="Number of tickets to buy (default 1)")
    async def buy_ticket(self, ctx, amount: int = 1):
        """Purchase Quick Pick entries into the daily drawing."""
        leaderboard_cog = self.bot.get_cog("Leaderboard")
        if not leaderboard_cog: return
        if not await leaderboard_cog._ensure_allowed_channel(ctx): return
        if not await leaderboard_cog._check_game_enabled(ctx, "lottery"): return
        if not await leaderboard_cog._check_not_in_debt(ctx): return

        if amount <= 0:
            return await leaderboard_cog._send_response(ctx, "❌ You must buy at least 1 ticket.")

        # The 10x boost has to be read BEFORE the cap check and before any money
        # moves: it decides how many picks this order actually issues, and the
        # cap is on picks issued, not on `amount`. (It's consumed further down,
        # once the purchase is known to be going through.)
        try:
            buffs = await leaderboard_cog.server_leaderboard.get_buffs(ctx.author.id)
            boost_armed = bool(buffs.get("lotto_boost_pending"))
        except Exception:
            boost_armed = False
        ticket_multiplier = 10 if boost_armed else 1
        total_picks = amount * ticket_multiplier

        allowance = self._ticket_allowance(ctx.author.id)
        if allowance <= 0:
            return await leaderboard_cog._send_response(
                ctx,
                f"❌ You're already holding the nightly maximum of "
                f"**{LOTTERY_MAX_TICKETS_PER_DRAW:,}** tickets. Come back after {DRAW_TIME_DISPLAY}.",
            )
        if total_picks > allowance:
            boost_note = (
                f"\n🍀 Your **Lottery Multiplier** is armed, so each ticket becomes 10 Quick Picks — "
                f"buy at most **{allowance // 10:,}** with it active."
                if boost_armed else ""
            )
            return await leaderboard_cog._send_response(
                ctx,
                f"❌ That's **{total_picks:,}** Quick Picks and you can only be issued "
                f"**{allowance:,}** more tonight (nightly cap: "
                f"**{LOTTERY_MAX_TICKETS_PER_DRAW:,}** per player).{boost_note}",
            )

        unit_price = self.current_ticket_price()
        total_cost = unit_price * amount
        res = await leaderboard_cog.server_leaderboard.modify_currency(ctx.author.id, -total_cost)

        if not res["success"]:
            return await leaderboard_cog._send_response(ctx, f"❌ You don't have enough Bucks! You need **{total_cost:,}** for {amount} tickets.")

        # Log the purchase in the Gambling Audit
        audit_result = await leaderboard_cog._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=leaderboard_cog._get_audit_identity(ctx.author),
            game_key="lottery",
            amount_delta=-total_cost,
            balance_before=res["previous_balance"],
            balance_after=res["new_balance"],
            outcome=f"purchase_ticket_x{amount}",
        )

        # 🍀 Lottery Multiplier: burn the pending lotto_boost now the purchase
        # has gone through. It was already read above to size the order.
        boost_applied = False
        if boost_armed:
            try:
                await leaderboard_cog.server_leaderboard.set_buff(ctx.author.id, lotto_boost_pending=False)
                boost_applied = True
            except Exception:
                pass
        # If burning the boost failed, don't hand out the boosted picks.
        if not boost_applied:
            total_picks = amount

        # Generate unique Quick Picks within this purchase batch. The multiplier
        # buys DISTINCT numbers, not copies of the same one: ten identical
        # tickets have exactly the same jackpot chance as one, and the draw
        # dedupes exact winners by user anyway, so duplicating only ever boosted
        # consolation prizes.
        new_numbers = self._quick_picks(total_picks)
        for num in new_numbers:
            self.data["tickets"].append({
                "user_id": ctx.author.id,
                "number": num,
            })

        self.data["pot"] += total_cost
        self.save_data()

        ticket_str = ", ".join(f"`{num}`" for num in new_numbers)
        if len(ticket_str) > 1000:
            ticket_str = ticket_str[:950] + "... *(and more)*"

        embed = discord.Embed(title="🎫 Tickets Purchased!", colour=discord.Colour.green())
        boost_line = (
            f"\n🍀 **Lottery Multiplier consumed!** You got **{total_picks}** Quick Picks "
            f"instead of {amount} — ten separate numbers per ticket."
            if boost_applied else ""
        )
        discount_line = (
            f"\n🏷️ **Half-price {datetime.datetime.now(LOTTERY_TZ):%A}!** "
            f"{unit_price:,} each instead of {self.base_ticket_price():,} — "
            f"and prizes still pay at the full ticket price."
            if ticket_discount_active() else ""
        )
        embed.description = (
            f"You bought **{amount}** ticket{'s' if amount != 1 else ''} for "
            f"**{total_cost:,}** Bucks.\nGood luck at {DRAW_TIME_DISPLAY}!"
            f"{discount_line}{boost_line}"
        )
        embed.add_field(name=f"Your Quick Picks ({total_picks})", value=ticket_str, inline=False)
        embed.add_field(name="New Mega Pot Size", value=f"**{self.data['pot']:,}**", inline=False)
        # Across everything they hold tonight, not just this batch. A field,
        # not the footer — `_append_audit_footer` overwrites the footer.
        held = sum(1 for t in self.data["tickets"] if t["user_id"] == ctx.author.id)
        embed.add_field(
            name="Jackpot chance tonight",
            value=f"{format_jackpot_chance(held)} across your {held} ticket{'s' if held != 1 else ''}",
            inline=False,
        )
        
        leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])
        leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        await leaderboard_cog._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='ticket', aliases=['tickets', 'mytickets'])
    async def my_tickets(self, ctx):
        """View your currently purchased Quick Pick lottery tickets."""
        leaderboard_cog = self.bot.get_cog("Leaderboard")
        if not leaderboard_cog: return
        if not await leaderboard_cog._ensure_allowed_channel(ctx): return
        if not await leaderboard_cog._check_game_enabled(ctx, "lottery"): return

        mine = [t for t in self.data["tickets"] if t["user_id"] == ctx.author.id]
        user_tickets = [t["number"] for t in mine]
        free_count = sum(1 for t in mine if t.get("free"))

        embed = discord.Embed(
            title=f"🎟️ {ctx.author.display_name}'s Lottery Tickets",
            colour=discord.Colour.gold()
        )

        if not user_tickets:
            embed.description = "You haven't purchased any tickets for tonight's draw!\nUse `!buyticket <amount>` to enter."
            return await leaderboard_cog._send_response(ctx, embed=embed)

        # 🎁 marks the auto-enrolled Free Ticket Sunday pick.
        ticket_str = ", ".join(
            f"🎁`{t['number']}`" if t.get("free") else f"`{t['number']}`" for t in mine
        )
        
        # Discord embed description max length is 4096. Truncate safely if they bought a ton of tickets.
        if len(ticket_str) > 4000:
            ticket_str = ticket_str[:3950] + "... *(and more)*"

        free_note = f" (🎁 **{free_count}** free)" if free_count else ""
        embed.description = (
            f"You hold **{len(user_tickets)}** ticket(s){free_note} for tonight's "
            f"{DRAW_TIME_DISPLAY} draw:\n\n{ticket_str}"
        )

        total_tickets = len(self.data["tickets"])
        embed.set_footer(text=(
            f"Total tickets sold: {total_tickets} | "
            f"Your jackpot chance tonight: {format_jackpot_chance(len(user_tickets))}"
        ))

        await leaderboard_cog._send_response(ctx, embed=embed)

    def _promo_line(self, promo: dict | None = None) -> str:
        """Free Ticket Sunday banner for the `!lottery` embed (empty otherwise)."""
        promo = promo or self.promo_state()
        if promo["free_ticket_draw"]:
            state = (
                "Your free Quick Pick is already in tonight's draw"
                if promo["free_ticket_granted"]
                else f"Everyone's free Quick Pick lands at {FREE_TICKET_TIME_DISPLAY}"
            )
            return f"🎁 **FREE TICKET SUNDAY** — {state}, no claim needed.\n\n"
        return ""

    def _must_win_line(self) -> str:
        """The honest replacement for the old 'hits roughly once a month' line.

        An exact match is 1 in LOTTERY_NUMBER_SPACE per ticket, so the thing
        players should actually be watching is the guaranteed-payout countdown.
        """
        if self.is_must_win():
            return "🔥 **Tonight is a MUST-BE-WON night — the pot is guaranteed to pay out!**"
        remaining = max(0, LOTTERY_MUST_WIN_ROLLOVERS - int(self.data.get("rollover_count", 0)))
        return (
            f"*An exact {LOTTERY_DIGITS}-digit match is 1 in {LOTTERY_NUMBER_SPACE:,} — "
            f"but partial matches pay every night, "
            f"and the pot is **guaranteed to pay out** in {remaining} more "
            f"rollover{'s' if remaining != 1 else ''}.*"
        )

    # ------------------------------------------------------------------
    # Missed-draw catch-up
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Promotions (half-price Sun/Mon, Free Ticket Sunday)
    # ------------------------------------------------------------------

    def base_ticket_price(self) -> int:
        return int(self.data.get("ticket_price", 100) or 100)

    def current_ticket_price(self, now: datetime.datetime | None = None) -> int:
        """What a ticket costs right now, after any active promotion."""
        base = self.base_ticket_price()
        return discounted_ticket_price(base) if ticket_discount_active(now) else base

    def promo_state(self, now: datetime.datetime | None = None) -> dict:
        """Everything the embeds and the Activity need to show promotions."""
        now = now or datetime.datetime.now(LOTTERY_TZ)
        base = self.base_ticket_price()
        discount = ticket_discount_active(now)
        upcoming = self.next_draw_date(now)
        return {
            "base_ticket_price": base,
            "ticket_price": discounted_ticket_price(base) if discount else base,
            "discount_active": discount,
            "discount_pct": 50 if discount else 0,
            # Whether the draw people are currently buying into is the free one.
            "free_ticket_draw": is_free_ticket_draw(upcoming),
            "free_ticket_granted": self.data.get("last_free_ticket_date") == upcoming.isoformat(),
            "next_free_ticket_date": self.next_free_ticket_date(now).isoformat(),
        }

    @staticmethod
    def next_free_ticket_date(now: datetime.datetime | None = None) -> datetime.date:
        """Date of the next Free Ticket Sunday draw (today if that's today's)."""
        now = now or datetime.datetime.now(LOTTERY_TZ)
        d = Lottery.next_draw_date(now)
        return d + datetime.timedelta(days=(FREE_TICKET_WEEKDAY - d.weekday()) % 7)

    @staticmethod
    def next_draw_date(now: datetime.datetime | None = None) -> datetime.date:
        """The ET date of the NEXT draw — the one a ticket bought now enters."""
        now = now or datetime.datetime.now(LOTTERY_TZ)
        tonight = datetime.datetime.combine(now.date(), DRAW_TIME, tzinfo=LOTTERY_TZ)
        return now.date() if now < tonight else now.date() + datetime.timedelta(days=1)

    async def _free_ticket_recipients(self) -> list[int]:
        """Every non-bot member of a server that has a lottery channel.

        "Everyone" in the plainest sense — no opt-in, no claim step, and no
        requirement to have used the bot before. A win onboards them.

        The bot runs with the members intent so ``guild.members`` is the full
        roster; an unchunked guild is force-chunked rather than silently
        enrolling only the handful of members that happen to be cached.
        """
        seen: dict[int, None] = {}
        chunked: set[int] = set()
        for ch in self._get_lottery_channels():
            guild = getattr(ch, "guild", None)
            if guild is None or guild.id in chunked:
                continue
            chunked.add(guild.id)
            if not getattr(guild, "chunked", True) and hasattr(guild, "chunk"):
                try:
                    await guild.chunk()
                except Exception:
                    logger.warning("Could not chunk guild %s for free tickets", guild.id, exc_info=True)
            for member in (getattr(guild, "members", None) or []):
                if getattr(member, "bot", False):
                    continue
                seen[member.id] = None
        return list(seen)

    def _lottery_enabled(self) -> bool:
        """Game-toggle check without a command ctx (the loops have no ctx)."""
        lb = self.bot.get_cog("Leaderboard")
        mgmt = getattr(lb, "game_mgmt", None)
        if mgmt is None:
            return True
        try:
            return bool(mgmt.is_enabled("lottery"))
        except Exception:
            return True

    async def grant_free_tickets(
        self, *, now: datetime.datetime | None = None,
        for_date: datetime.date | None = None,
    ) -> dict | None:
        """Auto-enrol everyone in the upcoming Sunday draw with one free ticket.

        Idempotent per draw via ``last_free_ticket_date``, so it's safe to call
        from the morning loop, from boot, and defensively from the draw itself
        — whichever fires first wins and the rest are no-ops.  That redundancy
        is deliberate: a single scheduled loop is exactly what downtime ate
        before.

        *for_date* names the draw to enrol for. The draw-time caller must pass
        it: at exactly 8 PM ``next_draw_date`` has already rolled to tomorrow,
        so the default would enrol everyone in the wrong draw.
        """
        target = for_date or self.next_draw_date(now)
        if not is_free_ticket_draw(target):
            return None
        if self.data.get("last_free_ticket_date") == target.isoformat():
            return None
        if not self._lottery_enabled():
            logger.info("Free Ticket Sunday skipped — the lottery game is disabled.")
            return None

        recipients = await self._free_ticket_recipients()
        # Re-check after the await: the draw-time call and the morning loop can
        # race, and a double grant would hand out two tickets each.
        if self.data.get("last_free_ticket_date") == target.isoformat():
            return None
        self.data["last_free_ticket_date"] = target.isoformat()

        if not recipients:
            logger.warning("Free Ticket Sunday: no members found in any lottery guild.")
            self.save_data()
            return None

        dropped = 0
        if len(recipients) > MAX_FREE_TICKET_RECIPIENTS:
            dropped = len(recipients) - MAX_FREE_TICKET_RECIPIENTS
            logger.warning(
                "Free Ticket Sunday: %s members exceeds the %s cap — granting to the first %s",
                len(recipients), MAX_FREE_TICKET_RECIPIENTS, MAX_FREE_TICKET_RECIPIENTS,
            )
            recipients = recipients[:MAX_FREE_TICKET_RECIPIENTS]

        numbers = self._quick_picks(len(recipients))
        for uid, number in zip(recipients, numbers):
            self.data["tickets"].append({"user_id": uid, "number": number, "free": True})
        self.save_data()

        summary = {
            "draw_date": target.isoformat(),
            "granted": len(recipients),
            "dropped": dropped,
            "pot": self.data["pot"],
        }
        logger.info("Free Ticket Sunday: granted %s tickets for the %s draw", len(recipients), target)
        await self._announce_free_tickets(summary)
        return summary

    async def _announce_free_tickets(self, summary: dict):
        """Channel-only announcement. No DMs — by request, these would be
        weekly unsolicited mail to everyone in the server."""
        channels = self._get_lottery_channels()
        if not channels:
            return
        price = self.current_ticket_price()
        embed = discord.Embed(
            title="🎁 FREE TICKET SUNDAY!",
            description=(
                f"**Everyone** has been given a free Quick Pick for tonight's "
                f"**{DRAW_TIME_DISPLAY}** draw — already entered, nothing to claim.\n\n"
                f"Check yours with `!ticket`, and stack more on top with `!buyticket`."
            ),
            colour=discord.Colour.green(),
        )
        embed.add_field(name="Tickets handed out", value=f"**{summary['granted']:,}**", inline=True)
        embed.add_field(name="Tonight's Pot", value=f"**{summary['pot']:,}** Bucks", inline=True)
        if ticket_discount_active():
            embed.add_field(
                name="🏷️ Half-price today",
                value=(
                    f"Extra tickets are **{price:,}** Bucks instead of "
                    f"{self.base_ticket_price():,} — and prizes still pay out at the "
                    f"full ticket price."
                ),
                inline=False,
            )
        await self._send_to_channels(channels, None, embed=embed)

    @tasks.loop(time=FREE_TICKET_TIME)
    async def free_ticket_grant(self):
        """Sunday morning: hand everyone their free ticket for tonight's draw."""
        await self.grant_free_tickets()

    @free_ticket_grant.before_loop
    async def before_free_ticket_grant(self):
        await self.bot.wait_until_ready()
        # Covers a boot that happens after 10 AM on a Sunday.
        try:
            await self.grant_free_tickets()
        except Exception:
            logger.exception("Free Ticket Sunday grant failed on startup")

    @free_ticket_grant.error
    async def free_ticket_grant_error(self, exc: BaseException):
        logger.exception("Free ticket loop crashed — restarting it", exc_info=exc)
        self.free_ticket_grant.restart()

    def _quick_picks(self, count: int) -> list[str]:
        """*count* distinct Quick Picks (falls back to draws with replacement
        only past the size of the number space).

        Distinct-within-a-batch is right for fairness — ten copies of one number
        have the same jackpot chance as one — but it also means a batch the size
        of the number space IS the number space. That's why buying is capped;
        see `_ticket_allowance`."""
        if count <= 0:
            return []
        if count <= LOTTERY_NUMBER_SPACE:
            return [f"{n:0{LOTTERY_DIGITS}d}"
                    for n in self._rng.sample(range(LOTTERY_NUMBER_SPACE), count)]
        return [f"{self._rng.randint(0, LOTTERY_NUMBER_SPACE - 1):0{LOTTERY_DIGITS}d}"
                for _ in range(count)]

    def tickets_held(self, user_id: int) -> int:
        """How many tickets this player already holds in tonight's draw."""
        return sum(1 for t in self.data["tickets"] if int(t["user_id"]) == int(user_id))

    def _ticket_allowance(self, user_id: int) -> int:
        """Tickets this player may still be issued tonight (never negative).

        The cap is per DRAW, not per purchase, and is checked against the picks
        actually issued — i.e. after the 10x boost multiplier. Without that, a
        boosted order of 10,000 became 100,000 distinct numbers, which at the
        old 5-digit width was every combination in the game and a guaranteed
        jackpot for about a twentieth of the pot."""
        return max(0, LOTTERY_MAX_TICKETS_PER_DRAW - self.tickets_held(user_id))

    @staticmethod
    def latest_draw_date(now: datetime.datetime | None = None) -> datetime.date:
        """The ET calendar date of the most recent draw that *should* have run.

        Before 8 PM that's yesterday (tonight's draw is still ahead of us);
        from 8 PM onward it's today.
        """
        now = now or datetime.datetime.now(LOTTERY_TZ)
        tonight = datetime.datetime.combine(now.date(), DRAW_TIME, tzinfo=LOTTERY_TZ)
        return now.date() if now >= tonight else now.date() - datetime.timedelta(days=1)

    def _stamp_draw_date(self, when: datetime.datetime | None = None):
        """Record that a draw ran, so catch-up knows where to resume."""
        self.data["last_draw_date"] = self.latest_draw_date(when).isoformat()

    def apply_catch_up(self, missed: int) -> dict:
        """Credit *missed* skipped nights to the pot and the rollover clock.

        Tickets are deliberately left alone — no winner is invented for a night
        nobody watched.  What downtime must not do is stall the pot or the
        must-be-won guarantee, which is what actually made the lottery look
        dead: `rollover_count` only advanced on nights the process happened to
        be alive, so the 14-night guaranteed payout never once fired.
        """
        capped = min(missed, MAX_CATCHUP_NIGHTS)
        injected = LOTTERY_DAILY_INJECTION * capped
        self.data["pot"] = int(self.data.get("pot", 0)) + injected
        self.data["rollover_count"] = int(self.data.get("rollover_count", 0)) + capped
        self.data["must_win"] = self.is_must_win()
        self._stamp_draw_date()
        self.save_data()
        return {
            "missed": missed,
            "credited": capped,
            "skipped": missed - capped,
            "injected": injected,
            "pot": self.data["pot"],
            "rollover_count": self.data["rollover_count"],
            "must_win": self.data["must_win"],
        }

    async def catch_up_missed_draws(self) -> dict | None:
        """Reconcile the pot against wall-clock time. Returns a summary or None."""
        raw = self.data.get("last_draw_date")
        latest = self.latest_draw_date()

        if not raw:
            # First boot on this schema — start the clock rather than inventing
            # a backlog out of an unknown history.
            self._stamp_draw_date()
            self.save_data()
            return None

        try:
            last = datetime.date.fromisoformat(str(raw))
        except (TypeError, ValueError):
            logger.warning("Unreadable last_draw_date %r — resetting the draw clock", raw)
            self._stamp_draw_date()
            self.save_data()
            return None

        missed = count_missed_draws(last, latest)
        if missed <= 0:
            return None

        summary = self.apply_catch_up(missed)
        if summary["skipped"]:
            logger.warning(
                "Lottery: %s missed draws exceeded the %s-night cap — credited %s, dropped %s",
                summary["missed"], MAX_CATCHUP_NIGHTS, summary["credited"], summary["skipped"],
            )
        logger.info(
            "Lottery catch-up: %s missed night(s) since %s — +%s to the pot (now %s), rollover_count %s",
            summary["credited"], last, summary["injected"], summary["pot"], summary["rollover_count"],
        )
        await self._announce_catch_up(summary)
        return summary

    async def _announce_catch_up(self, summary: dict):
        """Best-effort note so players see why the pot jumped. No @everyone —
        this fires on boot, which is not a moment anyone asked to be pinged."""
        channels = self._get_lottery_channels()
        if not channels:
            return
        nights = summary["credited"]
        embed = discord.Embed(
            title="🎟️ Lottery catch-up",
            description=(
                f"The draw was offline for **{nights}** night{'s' if nights != 1 else ''}. "
                f"Those nights' injections have been added to the pot and the rollover "
                f"counter has been brought up to date — no tickets were resolved."
            ),
            colour=discord.Colour.gold(),
        )
        embed.add_field(name="Added to the pot", value=f"**+{summary['injected']:,}** Bucks", inline=True)
        embed.add_field(name="Current pot", value=f"**{summary['pot']:,}** Bucks", inline=True)
        if summary["must_win"]:
            embed.add_field(
                name="🔥 Must-be-won",
                value="The next draw is **guaranteed to pay out**. Buy a ticket!",
                inline=False,
            )
        else:
            remaining = max(0, LOTTERY_MUST_WIN_ROLLOVERS - summary["rollover_count"])
            embed.add_field(
                name="Guaranteed payout in",
                value=f"**{remaining}** more rollover{'s' if remaining != 1 else ''}",
                inline=False,
            )
        await self._send_to_channels(channels, None, embed=embed)

    @tasks.loop(time=DRAW_TIME)
    async def daily_draw(self):
        """This automatically triggers at the configured DRAW_TIME every day."""
        channels = self._get_lottery_channels()
        if not channels:
            # No announcement target, so no draw. `last_draw_date` is left
            # untouched on purpose: the next boot's catch-up will credit this
            # night rather than losing it silently.
            logger.warning("Draw time reached, but no announcement channels are set. Skipping.")
            return

        await self._run_draw(channels)

    @daily_draw.error
    async def daily_draw_error(self, exc: BaseException):
        """Restart the loop after a crash.

        discord.py stops a `tasks.Loop` for good on any exception outside its
        small retryable set, so without this one bad night would silently end
        the lottery until the next process restart.
        """
        logger.exception("Lottery draw loop crashed — restarting it", exc_info=exc)
        self.daily_draw.restart()

    async def _send_to_channels(self, channels, content=None, *, embed=None):
        """Send a message to all lottery channels, ignoring failures."""
        for ch in channels:
            try:
                await ch.send(content, embed=embed)
            except Exception:
                logger.exception("Failed to send to lottery channel %s", ch.id)

    def _resolve_member(self, user_id: int, channels: list) -> "discord.Member | None":
        """Look up a member across all guilds that have lottery channels."""
        seen_guilds: set[int] = set()
        for ch in channels:
            gid = ch.guild.id
            if gid in seen_guilds:
                continue
            seen_guilds.add(gid)
            member = ch.guild.get_member(user_id)
            if member is not None:
                return member
        return None

    async def _credit_winner(self, leaderboard_cog, channels, uid, amount, outcome):
        """Pay a winner, audit it, and record a win. Returns the audit id."""
        pay = await leaderboard_cog.server_leaderboard.modify_currency(uid, amount)
        member = self._resolve_member(uid, channels)
        audit = await leaderboard_cog._record_audited_transaction(
            user_id=uid, user_identity=leaderboard_cog._get_audit_identity(member),
            game_key="lottery", amount_delta=amount,
            balance_before=pay["previous_balance"], balance_after=pay["new_balance"],
            outcome=outcome,
        )
        await leaderboard_cog.server_leaderboard.record_game_result(uid, "lottery", True)
        return audit.get("audit_id")

    async def _notify_winner(self, uid, text):
        """Best-effort DM so a partial/jackpot winner sees their result even if
        they miss the channel announcement."""
        try:
            user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            if user is not None:
                await user.send(text)
        except Exception:
            pass

    async def _run_draw(self, channels):
        """Run the daily lottery draw. A real number is drawn every night;
        tickets win house-funded consolation prizes by suffix-match depth, and
        an exact match (or a must-be-won rolldown) takes the jackpot pot."""
        # Last line of defence for Free Ticket Sunday: if the morning loop was
        # down, everyone still gets entered before the numbers come out. A
        # no-op when the grant already happened.
        try:
            await self.grant_free_tickets(for_date=self.latest_draw_date())
        except Exception:
            logger.exception("Free Ticket Sunday grant failed at draw time")

        pot = self.data["pot"]
        tickets = self.data["tickets"]
        leaderboard_cog = self.bot.get_cog("Leaderboard")
        must_win = self.is_must_win()
        injection = LOTTERY_DAILY_INJECTION


        embed = discord.Embed(title="🚨 MEGA LOTTERY DRAW 🚨", colour=discord.Colour.magenta())

        # ── Nobody played ────────────────────────────────────────────────
        if not tickets:
            self.data["pot"] += injection
            self.data["rollover_count"] = self.data.get("rollover_count", 0) + 1
            # A must-win night with no buyers can't pay — it rolls over AND stays
            # must-win, so the guaranteed-payout banner carries to tomorrow.
            self.data["must_win"] = must_win
            self._stamp_draw_date()
            self.save_data()
            if must_win:
                embed.colour = discord.Colour.orange()
                embed.description = ("🔥 **MUST-BE-WON** night — but nobody bought a ticket!\n\n"
                                     "The jackpot **ROLLS OVER** and tomorrow is **still guaranteed to pay out**. "
                                     "Grab a ticket and it's basically free money!")
            else:
                embed.description = "Nobody bought a ticket today! The pot will **ROLL OVER** and grow larger for tomorrow!"
            embed.add_field(name="Tomorrow's Pot", value=f"**{self.data['pot']:,}** Bot Bucks", inline=False)
            embed.set_footer(text=f"+{injection:,} Bucks injected into the pot")
            content = "@everyone" if must_win else None
            await self._send_to_channels(channels, content, embed=embed)
            return

        # ── Draw the winning number + resolve ────────────────────────────
        winning_number = f"{self._rng.randint(0, LOTTERY_NUMBER_SPACE - 1):0{LOTTERY_DIGITS}d}"
        ticket_price = int(self.data.get("ticket_price", 100))
        original_pot = pot

        # 📜 Pandora's Pact: Double-Draw Lottery doubles the PAYOUT pot only.
        # (It must not persist into a rolled-over pot, or it would compound.)
        pact_double = False
        if leaderboard_cog and hasattr(leaderboard_cog, "get_active_pact"):
            pact = leaderboard_cog.get_active_pact()
            if pact and pact.get("event_key") == "lottery_double":
                pot *= 2
                pact_double = True

        plan = compute_draw(tickets, winning_number, pot, ticket_price, must_win=must_win)
        jackpot_winners = plan["jackpot_winners"]
        consolation = plan["consolation"]
        rolldown_tier = plan["rolldown_tier"]

        formatted_number = " ".join([f"**[ {d} ]**" for d in winning_number])
        consolation_lines: list[str] = []
        won_jackpot = bool(jackpot_winners)

        # Payouts need the Leaderboard cog, but the pot roll-forward below runs
        # regardless — so on a winning night without it the jackpot would be
        # reset to the base pot with nobody credited. Bail before mutating
        # anything; the next boot's catch-up credits tonight as a rollover.
        # (A no-winner night is safe to continue: there's nothing to pay.)
        if leaderboard_cog is None and (jackpot_winners or consolation):
            logger.error(
                "Lottery draw aborted: Leaderboard cog unavailable, cannot pay %s winner(s).",
                len(jackpot_winners) + len(consolation),
            )
            return

        if leaderboard_cog:
            from utils.rpg_stats import luck_lottery_payout_multiplier, get_effective_stat

            # 1) Jackpot / rolldown split (luck-boosted).
            if jackpot_winners:
                base = pot // len(jackpot_winners)
                remainder = pot % len(jackpot_winners)
                for i, uid in enumerate(jackpot_winners):
                    share = base + (1 if i < remainder else 0)
                    try:
                        rpg = await leaderboard_cog.server_leaderboard.get_rpg_stats(uid)
                        luck = get_effective_stat(rpg, "luck", rpg.get("perks", []))
                        share = max(share, int(share * luck_lottery_payout_multiplier(luck)))
                    except Exception:
                        pass
                    outcome = "win_jackpot" if rolldown_tier is None else f"win_rolldown_{rolldown_tier}"
                    await self._credit_winner(leaderboard_cog, channels, uid, share, outcome)
                    label = "🎉 JACKPOT" if rolldown_tier is None else "🔥 ROLLDOWN"
                    await self._notify_winner(uid, f"{label}! You won **{share:,}** Bot Bucks in tonight's Mega Lottery! 🎟️")

            # 2) House-funded consolation prizes (suffix matches).
            for uid, prize in consolation.items():
                if uid in jackpot_winners:
                    continue  # an exact winner isn't also paid consolation
                aid = await self._credit_winner(leaderboard_cog, channels, uid, prize, "win_consolation")
                consolation_lines.append(f"<@{uid}>: **+{prize:,}** `{aid}`")
                await self._notify_winner(uid, f"🎟️ Lottery partial match! You won **{prize:,}** Bot Bucks in tonight's draw.")

            # 3) Record a loss for everyone who won nothing.
            winners_set = set(jackpot_winners) | set(consolation)
            for uid in plan["participants"]:
                if uid in winners_set:
                    continue
                member = self._resolve_member(uid, channels)
                await leaderboard_cog._record_audited_transaction(
                    user_id=uid, user_identity=leaderboard_cog._get_audit_identity(member),
                    game_key="lottery", amount_delta=0, balance_before=0, balance_after=0,
                    outcome="loss_no_match",
                )
                await leaderboard_cog.server_leaderboard.record_game_result(uid, "lottery", False)

        # ── Roll the pot forward ─────────────────────────────────────────
        if won_jackpot:
            self.data["pot"] = LOTTERY_INITIAL_POT + injection
            self.data["rollover_count"] = 0
            self.data["must_win"] = False
        else:
            self.data["pot"] = original_pot + injection  # roll the REAL pot, not pact-doubled
            self.data["rollover_count"] = self.data.get("rollover_count", 0) + 1
            self.data["must_win"] = self.is_must_win()  # re-evaluate after the rollover
        self.data["tickets"] = []
        self._stamp_draw_date()
        self.save_data()

        # ── Announce ─────────────────────────────────────────────────────
        if won_jackpot:
            embed.colour = discord.Colour.gold()
            mentions = " and ".join(f"<@{w}>" for w in jackpot_winners)
            share = pot // len(jackpot_winners)
            if rolldown_tier is None:
                headline = f"🎉 THE MEGA JACKPOT HAS BEEN HIT! 🎉\n\nWinning number:\n{formatted_number}\n\nCongratulations {mentions}!\nYou matched all {LOTTERY_DIGITS} digits and won **~{share:,}** Bot Bucks each!"
            elif rolldown_tier == "all":
                headline = f"🔥 **MUST-BE-WON ROLLDOWN!**\n\nWinning number:\n{formatted_number}\n\nNo exact match — so the guaranteed pot is **split among everyone who played**! {mentions} share **~{share:,}** each!"
            else:
                headline = f"🔥 **MUST-BE-WON ROLLDOWN!**\n\nWinning number:\n{formatted_number}\n\nNo exact match — the pot rolls down to the **{rolldown_tier}-digit** winners! {mentions} take **~{share:,}** each!"
            if pact_double:
                headline += "\n📜 **Pandora's Pact (Double-Draw)** doubled tonight's pot!"
            embed.description = headline
            embed.set_image(url="https://media.giphy.com/media/LdOyjZ7io5Msw/giphy.gif")
            content = mentions
        else:
            embed.colour = discord.Colour.dark_gray()
            embed.description = (f"🎰 The winning number is:\n{formatted_number}\n\n"
                                 f"No exact match tonight — the jackpot **ROLLS OVER**!")
            if self.data["must_win"]:
                embed.description += "\n\n🔥 Tomorrow is a **MUST-BE-WON** night — the pot is guaranteed to pay!"
            embed.add_field(name="Tomorrow's Pot", value=f"**{self.data['pot']:,}** Bot Bucks", inline=False)
            content = "@everyone" if self.data["must_win"] else None

        # Consolation winners recap (most nights pay at least some of these).
        if consolation_lines:
            txt = "\n".join(consolation_lines)
            if len(txt) > 1024:
                txt = txt[:980] + f"\n*…and more ({len(consolation_lines)} total)*"
            embed.add_field(name="🎟️ Partial-Match Winners", value=txt, inline=False)
        else:
            tc = plan["tier_ticket_counts"]
            if sum(tc.values()) == 0:
                embed.add_field(name="Partial Matches", value="None tonight — better luck tomorrow!", inline=False)

        await self._send_to_channels(channels, content, embed=embed)

    @daily_draw.before_loop
    async def before_daily_draw(self):
        await self.bot.wait_until_ready()
        try:
            await self.catch_up_missed_draws()
        except Exception:
            # Never let reconciliation stop the loop from starting.
            logger.exception("Lottery catch-up failed")

    # ------------------------------------------------------------------
    # Lottery reminders
    # ------------------------------------------------------------------

    @tasks.loop(time=_build_reminder_times())
    async def lottery_reminders(self):
        """Send a reminder embed to all lottery channels before draw time."""
        channels = self._get_lottery_channels()
        if not channels:
            return

        # Figure out which reminder this is by comparing to draw time
        now_est = datetime.datetime.now(LOTTERY_TZ)
        draw_today = datetime.datetime.combine(now_est.date(), DRAW_TIME, tzinfo=LOTTERY_TZ)
        if draw_today < now_est:
            # Draw already passed today; next draw is tomorrow
            draw_today += datetime.timedelta(days=1)

        diff_minutes = int((draw_today - now_est).total_seconds() / 60)

        # Find the closest configured reminder
        closest = min(REMINDER_MINUTES_BEFORE, key=lambda m: abs(m - diff_minutes))
        time_label = _format_minutes(closest)

        # Discord rich timestamp — shows in the user's local timezone
        draw_unix = int(draw_today.timestamp())

        # Re-read from disk to ensure ticket count is fresh (guards against
        # stale in-memory state after restarts or missed save_data calls).
        try:
            if os.path.exists(self.data_file):
                with open(self.data_file, 'r') as f:
                    disk_data = json.load(f)
                disk_tickets = len(disk_data.get("tickets", []))
                mem_tickets = len(self.data.get("tickets", []))
                if disk_tickets != mem_tickets:
                    logger.warning(
                        "Lottery reminder: ticket count mismatch — memory=%d, disk=%d. Syncing to whichever has more.",
                        mem_tickets, disk_tickets,
                    )
                    if disk_tickets > mem_tickets:
                        self.data["tickets"] = disk_data.get("tickets", [])
                        self.data["pot"] = disk_data.get("pot", self.data.get("pot", LOTTERY_INITIAL_POT))
                    else:
                        # Memory has more — persist to disk so tickets aren't lost
                        self.save_data()
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Lottery reminder: failed to cross-check disk data: %s", exc)

        pot = self.data.get("pot", LOTTERY_INITIAL_POT)
        total_tickets = len(self.data.get("tickets", []))
        ticket_price = self.data.get("ticket_price", 100)
        logger.info(
            "Lottery reminder (%s): pot=%d, tickets_sold=%d",
            time_label, pot, total_tickets,
        )

        p = getattr(self.bot, "command_prefix", "!") or "!"

        # Must-be-won nights ping @everyone on the closer reminders so people
        # don't miss the guaranteed-payout draw.
        must_win = self.is_must_win()
        ping_everyone = must_win and closest <= 60

        title = "🔥 MUST-BE-WON LOTTERY TONIGHT!" if must_win else "🎟️ Lottery Reminder!"
        desc = (
            f"The Mega Lottery drawing is in **{time_label}**!\n"
            f"Drawing at: <t:{draw_unix}:t> (<t:{draw_unix}:R>)"
        )
        if must_win:
            desc += "\n\n🔥 **The jackpot is GUARANTEED to pay out tonight** — buy in for a near-free shot!"
        embed = discord.Embed(
            title=title,
            description=desc,
            colour=discord.Colour.orange() if must_win else discord.Colour.gold(),
        )
        embed.add_field(
            name="💰 Current Jackpot",
            value=f"**{pot:,}** Bot Bucks",
            inline=True,
        )
        embed.add_field(
            name="🎫 Tickets Sold",
            value=f"**{total_tickets}**",
            inline=True,
        )
        embed.add_field(
            name="How to Play",
            value=(
                f"`{p}buyticket [amount]` — Buy tickets ({ticket_price} Bucks each)\n"
                f"`{p}lottery` — View jackpot and your tickets\n"
                f"`{p}ticket` — See your current numbers"
            ),
            inline=False,
        )
        embed.set_footer(text="Good luck tonight! 🍀")

        await self._send_to_channels(channels, "@everyone" if ping_everyone else None, embed=embed)
        logger.info("Sent %s lottery reminder to %d channel(s)%s", time_label, len(channels),
                    " (@everyone — must-win)" if ping_everyone else "")

    @lottery_reminders.before_loop
    async def before_lottery_reminders(self):
        await self.bot.wait_until_ready()

    @lottery_reminders.error
    async def lottery_reminders_error(self, exc: BaseException):
        """Same deal as the draw loop — one bad send must not end reminders."""
        logger.exception("Lottery reminder loop crashed — restarting it", exc_info=exc)
        self.lottery_reminders.restart()


async def setup(bot):
    await bot.add_cog(Lottery(bot))