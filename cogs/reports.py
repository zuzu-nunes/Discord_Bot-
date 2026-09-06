"""Reports cog — user-submitted bug/issue reports for transaction problems."""

import logging
import math

import discord
from discord import app_commands
from discord.ext import commands

from utils.ReportManager import ReportManager
from utils.embed_helpers import build_status_embed
from utils.interaction_helpers import safe_edit_interaction_message, safe_send_interaction_message

logger = logging.getLogger(__name__)

REPORTS_PER_PAGE = 5


class ReportPageView(discord.ui.View):
    """Paginated view for browsing reports."""

    def __init__(self, cog, ctx, reports: list[dict], title: str, *,
                 per_page: int = REPORTS_PER_PAGE, is_admin: bool = False):
        super().__init__(timeout=120.0)
        self.cog = cog
        self.ctx = ctx
        self.reports = reports
        self.title = title
        self.per_page = per_page
        self.is_admin = is_admin
        self.page = 0
        self.max_page = max(0, math.ceil(len(reports) / per_page) - 1)
        self.message = None
        self._update_buttons()

    def _update_buttons(self):
        self.prev_btn.disabled = self.page <= 0
        self.next_btn.disabled = self.page >= self.max_page

    def build_embed(self) -> discord.Embed:
        start = self.page * self.per_page
        page_reports = self.reports[start:start + self.per_page]

        embed = discord.Embed(
            title=self.title,
            colour=discord.Colour.orange(),
        )

        if not page_reports:
            embed.description = "No reports found."
            return embed

        for r in page_reports:
            ts = r.get("timestamp", "?")[:16]
            user_line = f"<@{r['user_id']}>" if self.is_admin else ""
            embed.add_field(
                name=f"{r['report_id']} — {ts}",
                value=(
                    f"{user_line}\n" if user_line else ""
                ) + (
                    f"**TX ID:** `{r['transaction_id']}`\n"
                    f"**Reason:** {r['reason']}"
                ),
                inline=False,
            )

        total = len(self.reports)
        embed.set_footer(
            text=f"Page {self.page + 1}/{self.max_page + 1} | {total} total report{'s' if total != 1 else ''}"
        )
        return embed

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.author.id:
            await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This report view belongs to someone else."), ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Previous", style=discord.ButtonStyle.secondary)
    async def prev_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = max(0, self.page - 1)
        self._update_buttons()
        await safe_edit_interaction_message(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="Next", style=discord.ButtonStyle.secondary)
    async def next_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = min(self.max_page, self.page + 1)
        self._update_buttons()
        await safe_edit_interaction_message(interaction, embed=self.build_embed(), view=self)


class Reports(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.manager = ReportManager()

    @property
    def lb(self):
        return self.bot.get_cog("Leaderboard")

    # ------------------------------------------------------------------
    # !report
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="report")
    @app_commands.describe(
        transaction_id="The gambling audit or bank audit transaction ID",
        reason="Description of the issue",
    )
    async def report_cmd(self, ctx, transaction_id: str = None, *, reason: str = None):
        """Report a potentially bugged transaction. Use '!report help' for details."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        if transaction_id is None or transaction_id.strip().lower() == "help":
            return await self._send_help(ctx)

        if reason is None or not reason.strip():
            return await lb._send_response(
                ctx, "Please include a reason. Usage: `!report <tx_id> <reason>`"
            )

        report = await self.manager.create_report(
            user_id=ctx.author.id,
            username=str(ctx.author),
            transaction_id=transaction_id,
            reason=reason,
        )

        embed = discord.Embed(
            title="Report Submitted",
            colour=discord.Colour.green(),
        )
        embed.description = (
            f"Your report has been logged and will be reviewed by an admin.\n\n"
            f"**Report ID:** `{report['report_id']}`\n"
            f"**Transaction ID:** `{report['transaction_id']}`\n"
            f"**Reason:** {report['reason']}"
        )
        embed.set_footer(text=f"Use !myreports to view your submitted reports")
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !myreports
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="myreports")
    @app_commands.describe(count="Number of reports to show (default 10)")
    async def my_reports(self, ctx, count: int = 10):
        """View your submitted reports."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        count = max(1, min(count, 50))
        reports = self.manager.get_user_reports(ctx.author.id, limit=count)

        if not reports:
            return await lb._send_response(ctx, "ℹ️ You haven't submitted any reports yet.")

        view = ReportPageView(
            self, ctx, reports,
            title=f"{ctx.author.display_name}'s Reports",
        )
        embed = view.build_embed()
        msg = await lb._send_response(ctx, embed=embed, view=view)
        if msg:
            view.message = msg

    # ------------------------------------------------------------------
    # !getreports (admin)
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="getreports", aliases=["showreports", "allreports"])
    @app_commands.describe(count="Number of reports to show (default 10)")
    async def get_reports(self, ctx, count: int = 10):
        """View all submitted reports. (Admin Only)"""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not lb._is_admin_user(ctx.author.id):
            return await lb._send_response(ctx, "🚫 Admin only.")

        count = max(1, min(count, 100))
        reports = self.manager.get_all_reports(limit=count)

        if not reports:
            return await lb._send_response(ctx, "ℹ️ No reports have been submitted.")

        view = ReportPageView(
            self, ctx, reports,
            title="All User Reports",
            is_admin=True,
        )
        embed = view.build_embed()
        msg = await lb._send_response(ctx, embed=embed, view=view)
        if msg:
            view.message = msg

    # ------------------------------------------------------------------
    # Help
    # ------------------------------------------------------------------

    async def _send_help(self, ctx):
        lb = self.lb
        p = getattr(self.bot, "command_prefix", "!") or "!"
        embed = discord.Embed(
            title="Report a Problem",
            colour=discord.Colour.blurple(),
        )
        embed.description = (
            f"**Usage:** `{p}report <transaction_id> <reason>`\n\n"
            f"If you encountered a bug during a game or a suspicious transaction, "
            f"use this command to flag it for admin review.\n\n"
            f"**transaction_id** — The audit or bank TX ID from the game result. "
            f"Gambling audit IDs are UUIDs (e.g. `a1b2c3d4-e5f6-...`), "
            f"bank TX IDs start with `ET-`. "
            f"You can find these in game result footers or via `{p}gamestats` / `{p}banktx`.\n\n"
            f"**reason** — A description of what went wrong.\n\n"
            f"**Example:**\n"
            f"`{p}report ET-A1B2C3D4 Bond maturity paid wrong amount`\n\n"
            f"**Other commands:**\n"
            f"`{p}myreports [count]` — View your submitted reports\n"
            f"`{p}getreports [count]` — View all reports (admin only)"
        )
        await lb._send_response(ctx, embed=embed)


async def setup(bot):
    await bot.add_cog(Reports(bot))
