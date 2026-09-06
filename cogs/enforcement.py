import json
import logging
import os
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.EnforcementAudit import EnforcementAudit
from utils.interaction_helpers import safe_edit_interaction_message, safe_send_interaction_message

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ENFORCEMENT_CHECK_HOURS = 2
ENFORCEMENT_DATA_FILE = "data/enforcement.json"

# Maps enforcement type → display name and social score penalty.
# Extend this dict to add new enforcement types in the future.
ENFORCEMENT_TYPES = {
    "nickname_violation": {
        "display_name": "Nickname Change Violation",
        "social_score_penalty": 15,
    },
}

# Maps rename shop item key → enforcement duration in seconds.
RENAME_DURATIONS = {
    "rename":      86400,    # 1 day  (24 hours)
    "rename_5day": 432000,   # 5 days (120 hours)
}

RENAME_DURATION_LABELS = {
    "rename":      "24 hours",
    "rename_5day": "5 days",
}


# ---------------------------------------------------------------------------
# Cog
# ---------------------------------------------------------------------------

class Enforcement(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.audit = EnforcementAudit()
        self.data_file = ENFORCEMENT_DATA_FILE
        self._data = self._load_data()
        self.enforcement_check.start()

    async def cog_check(self, ctx):
        lb = self.bot.get_cog("Leaderboard")
        if lb and lb._is_high_roller_channel(ctx.channel):
            await lb._send_response(ctx, "❌ This command is not available in the **High Roller Club**. This channel is for high-stakes gambling only!")
            return False
        return True

    def _load_data(self) -> dict:
        os.makedirs("data", exist_ok=True)
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if "channel_ids" not in data:
                    data["channel_ids"] = []
                if "active_renames" not in data:
                    data["active_renames"] = []
                return data
            except (json.JSONDecodeError, OSError):
                logger.warning("Failed to read enforcement data; using defaults")
        return {"channel_ids": [], "active_renames": []}

    def _save_data(self) -> None:
        with open(self.data_file, "w", encoding="utf-8") as f:
            json.dump(self._data, f, indent=4)

    def cog_unload(self):
        self.enforcement_check.cancel()

    # -- Helpers -----------------------------------------------------------

    def _get_leaderboard_cog(self):
        return self.bot.get_cog("Leaderboard")

    def _get_enforcement_channels(self) -> list:
        channels = []
        for cid in self._data.get("channel_ids", []):
            ch = self.bot.get_channel(cid)
            if ch:
                channels.append(ch)
        return channels

    async def _send_to_channels(self, channels, *, embed=None):
        for ch in channels:
            try:
                await ch.send(embed=embed)
            except Exception:
                logger.exception("Failed to send enforcement notice to channel %s", ch.id)

    # -- Public API (called by leaderboard cog) ----------------------------

    async def register_rename(
        self,
        *,
        target_user_id: int,
        applied_by_user_id: int,
        guild_id: int,
        original_nick: str | None,
        enforced_nick: str,
        token_type: str,
    ) -> dict:
        """Register a rename enforcement. Called when !use rename is executed."""
        now = time.time()
        duration = RENAME_DURATIONS.get(token_type, 86400)
        record = {
            "target_user_id": target_user_id,
            "applied_by_user_id": applied_by_user_id,
            "guild_id": guild_id,
            "original_nick": original_nick,
            "enforced_nick": enforced_nick,
            "token_type": token_type,
            "applied_at": now,
            "expires_at": now + duration,
        }
        self._data["active_renames"].append(record)
        self._save_data()
        duration_label = RENAME_DURATION_LABELS.get(token_type, f"{duration}s")
        return {"record": record, "duration_label": duration_label}

    # -- Background task ---------------------------------------------------

    @tasks.loop(hours=ENFORCEMENT_CHECK_HOURS)
    async def enforcement_check(self):
        """Periodic enforcement check — runs every ENFORCEMENT_CHECK_HOURS."""
        await self._run_nickname_check()

    @enforcement_check.before_loop
    async def before_enforcement_check(self):
        await self.bot.wait_until_ready()
        # Run an immediate check on startup
        await self._run_nickname_check()

    async def _run_nickname_check(self):
        """Check all active renames for violations."""
        now = time.time()
        still_active = []
        channels = self._get_enforcement_channels()
        lb = self._get_leaderboard_cog()

        for record in self._data.get("active_renames", []):
            # Expired — silently remove
            if now >= record["expires_at"]:
                logger.info(
                    "Rename enforcement expired for user %s (nick: %s)",
                    record["target_user_id"], record["enforced_nick"],
                )
                continue

            guild = self.bot.get_guild(record["guild_id"])
            if not guild:
                still_active.append(record)
                continue

            member = guild.get_member(record["target_user_id"])
            if not member:
                still_active.append(record)
                continue

            # Check if nickname matches the enforced one
            current_nick = member.nick or member.display_name
            if current_nick == record["enforced_nick"]:
                still_active.append(record)
                continue

            # --- VIOLATION DETECTED ---
            enforcement_cfg = ENFORCEMENT_TYPES["nickname_violation"]
            penalty = enforcement_cfg["social_score_penalty"]

            # Deduct social score
            score_result = {"previous_score": 0, "new_score": 0}
            if lb:
                score_result = await lb.server_leaderboard.modify_social_score(
                    record["target_user_id"], -penalty
                )

            # Log the enforcement action
            audit_result = await self.audit.record_action(
                enforcement_type="nickname_violation",
                target_user_id=record["target_user_id"],
                target_username=member.name,
                applied_by_user_id=record.get("applied_by_user_id"),
                guild_id=record["guild_id"],
                details=(
                    f"Changed enforced nick '{record['enforced_nick']}' to '{current_nick}' "
                    f"({self._format_time_remaining(record['expires_at'] - now)} remaining)"
                ),
                social_score_penalty=penalty,
                social_score_before=score_result["previous_score"],
                social_score_after=score_result["new_score"],
            )

            # Force the nickname back
            nick_restored = False
            try:
                await member.edit(nick=record["enforced_nick"])
                nick_restored = True
            except discord.Forbidden:
                logger.warning(
                    "Cannot restore enforced nick for %s — insufficient permissions",
                    member,
                )

            # Send enforcement notice to channels
            if channels:
                embed = self._build_violation_embed(
                    member=member,
                    record=record,
                    old_nick=current_nick,
                    penalty=penalty,
                    score_before=score_result["previous_score"],
                    score_after=score_result["new_score"],
                    audit_id=audit_result["audit_id"],
                    nick_restored=nick_restored,
                    now=now,
                )
                await self._send_to_channels(channels, embed=embed)

            # Keep the record active (enforced nick was restored)
            if nick_restored:
                still_active.append(record)
            # If we couldn't restore the nick, drop the record to avoid spamming

        self._data["active_renames"] = still_active
        self._save_data()

    def _build_violation_embed(
        self, *, member, record, old_nick, penalty, score_before,
        score_after, audit_id, nick_restored, now: float | None = None,
    ) -> discord.Embed:
        duration_label = RENAME_DURATION_LABELS.get(record["token_type"], "unknown")
        time_remaining = self._format_time_remaining(record["expires_at"] - (now or time.time()))

        embed = discord.Embed(
            title="Enforcement Action: Nickname Violation",
            colour=discord.Colour.red(),
        )
        embed.description = (
            f"{member.mention} changed their enforced nickname!\n\n"
            f"**Enforced nick:** {record['enforced_nick']}\n"
            f"**Changed to:** {old_nick}\n"
            f"**Token type:** {duration_label}\n"
            f"**Time remaining:** {time_remaining}\n"
            f"**Applied by:** <@{record['applied_by_user_id']}>\n\n"
            f"**Penalty:** -{penalty} Social Score "
            f"({score_before} -> {score_after})"
        )
        if nick_restored:
            embed.add_field(
                name="Action Taken",
                value=f"Nickname forcibly restored to **{record['enforced_nick']}**.",
                inline=False,
            )
        else:
            embed.add_field(
                name="Action Failed",
                value="Could not restore nickname — insufficient bot permissions for this user.",
                inline=False,
            )
        embed.set_footer(text=f"Enforcement ID: {audit_id}")
        return embed

    @staticmethod
    def _format_time_remaining(seconds: float) -> str:
        if seconds <= 0:
            return "expired"
        total = int(seconds)
        days, remainder = divmod(total, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes, _ = divmod(remainder, 60)
        parts = []
        if days:
            parts.append(f"{days}d")
        if hours:
            parts.append(f"{hours}h")
        if minutes:
            parts.append(f"{minutes}m")
        return " ".join(parts) or "<1m"

    # -- Admin: Channel management -----------------------------------------

    @commands.hybrid_command(name="enforcementchannel", aliases=["ec"])
    @app_commands.describe(action="add, remove, list, or help")
    async def enforcement_channel(self, ctx, action: str = "help"):
        """Manage enforcement announcement channels."""
        lb = self._get_leaderboard_cog()
        if not lb or not lb._is_admin_user(ctx.author.id):
            return await lb._send_response(ctx, "You do not have permission to use this command.")

        action = action.strip().lower()
        channel_ids = self._data.get("channel_ids", [])

        if action == "add":
            if ctx.channel.id in channel_ids:
                return await lb._send_response(ctx, "This channel is already an enforcement channel.")
            channel_ids.append(ctx.channel.id)
            self._data["channel_ids"] = channel_ids
            self._save_data()
            return await lb._send_response(
                ctx,
                f"Added <#{ctx.channel.id}> as an enforcement announcement channel."
            )

        if action == "remove":
            if ctx.channel.id not in channel_ids:
                return await lb._send_response(ctx, "This channel is not an enforcement channel.")
            channel_ids.remove(ctx.channel.id)
            self._data["channel_ids"] = channel_ids
            self._save_data()
            return await lb._send_response(ctx, f"Removed <#{ctx.channel.id}> from enforcement channels.")

        if action == "list":
            if not channel_ids:
                return await lb._send_response(ctx, "No enforcement channels configured. Use `!enforcementchannel add` in a channel.")
            lines = [f"• <#{cid}>" for cid in channel_ids]
            embed = discord.Embed(
                title="Enforcement Announcement Channels",
                description="\n".join(lines),
                colour=discord.Colour.orange(),
            )
            return await lb._send_response(ctx, embed=embed)

        # help (default)
        p = getattr(self.bot, "command_prefix", "!") or "!"
        embed = discord.Embed(
            title="Enforcement Channel Setup",
            description=(
                f"**`{p}enforcementchannel add`** — Add current channel\n"
                f"**`{p}enforcementchannel remove`** — Remove current channel\n"
                f"**`{p}enforcementchannel list`** — Show all enforcement channels\n\n"
                f"Alias: `{p}ec`"
            ),
            colour=discord.Colour.blurple(),
        )
        await lb._send_response(ctx, embed=embed)

    # -- Admin: Enforcement log browser ------------------------------------

    @commands.command(name="enforcements", aliases=["eflog"])
    async def enforcements(self, ctx, *args):
        """Browse enforcement action log. Admin only."""
        lb = self._get_leaderboard_cog()
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not lb._is_admin_user(ctx.author.id):
            return await lb._send_response(ctx, "You are not allowed to use this command.")

        # Parse arguments
        target_user_id = None
        limit = 15
        type_filter = None

        for arg in args:
            arg_str = str(arg).strip()
            if arg_str.lower() == "help":
                return await self._send_enforcements_help(ctx)
            if arg_str.lower() == "me":
                target_user_id = ctx.author.id
                continue
            if arg_str.startswith("<@") and arg_str.endswith(">"):
                uid = arg_str.strip("<@!>")
                if uid.isdigit():
                    target_user_id = int(uid)
                continue
            if arg_str.lower().startswith("type:"):
                type_filter = arg_str[5:]
                continue
            if arg_str.isdigit():
                limit = int(arg_str)
                continue

        entries = await self.audit.get_recent_entries(
            limit=limit, user_id=target_user_id, type_filter=type_filter,
        )

        if not entries:
            return await lb._send_response(ctx, "No enforcement actions found matching those filters.")

        lines = []
        for i, entry in enumerate(entries, start=1):
            target_uid = int(entry.get("target_user_id", 0))
            etype = str(entry.get("enforcement_type", "unknown"))
            penalty = int(entry.get("social_score_penalty", 0))
            details = entry.get("details", "")
            audit_id = entry.get("audit_id", "N/A")
            ts_unix = int(float(entry.get("timestamp_unix", 0.0)))

            lines.append(
                f"**{i}.** <@{target_uid}> | {etype} | "
                f"Penalty: **-{penalty}** social | "
                f"<t:{ts_unix}:R> | ID: `{audit_id}`\n"
                f"   {details}"
            )

        pages = lb._paginate_text_lines(lines)
        total_pages = len(pages)
        title = "Enforcement Log"
        if target_user_id:
            title += f" — <@{target_user_id}>"
        if type_filter:
            title += f" — {type_filter}"

        for page_num, description in enumerate(pages, start=1):
            embed = discord.Embed(
                title=title if total_pages == 1 else f"{title} (Page {page_num}/{total_pages})",
                description=description,
                colour=discord.Colour.orange(),
            )
            embed.set_footer(text=f"Showing {len(entries)} entries. Page {page_num}/{total_pages}")
            await lb._send_response(ctx, embed=embed)

    async def _send_enforcements_help(self, ctx):
        lb = self._get_leaderboard_cog()
        p = getattr(self.bot, "command_prefix", "!") or "!"
        embed = discord.Embed(
            title="Enforcement Log — Help",
            description=(
                f"**Usage:** `{p}enforcements [target] [limit] [type:<name>]`\n\n"
                f"**Examples:**\n"
                f"`{p}enforcements` — Show recent enforcement actions\n"
                f"`{p}enforcements @user` — Filter by target user\n"
                f"`{p}enforcements 30` — Show last 30 actions\n"
                f"`{p}enforcements type:nickname_violation` — Filter by type\n"
                f"`{p}enforcements me 10` — Your enforcement history\n\n"
                f"**Enforcement types:** " +
                ", ".join(f"`{k}`" for k in ENFORCEMENT_TYPES.keys()) +
                f"\n\nAlias: `{p}eflog`"
            ),
            colour=discord.Colour.blurple(),
        )
        await lb._send_response(ctx, embed=embed)

    # -- Admin: Force an immediate check -----------------------------------

    @commands.hybrid_command(name="forceenforcement", aliases=["fe"])
    async def force_enforcement(self, ctx):
        """Admin command to trigger an immediate enforcement check."""
        lb = self._get_leaderboard_cog()
        if not lb or not lb._is_admin_user(ctx.author.id):
            return await lb._send_response(ctx, "You do not have permission to use this command.")

        active_count = len(self._data.get("active_renames", []))
        await lb._send_response(ctx, f"Running enforcement check on **{active_count}** active rename(s)...")
        await self._run_nickname_check()
        new_count = len(self._data.get("active_renames", []))
        await lb._send_response(ctx, f"Enforcement check complete. Active renames: **{new_count}**.")


async def setup(bot):
    await bot.add_cog(Enforcement(bot))
