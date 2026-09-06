import asyncio

import discord

from utils.constants import VIEW_TIMEOUT_SHORT
from utils.embed_helpers import build_status_embed
from utils.interaction_helpers import safe_send_interaction_message


class CoinFlipView(discord.ui.View):
    def __init__(self, casino_cog, ctx, bet: int, deduct_result: dict):
        super().__init__(timeout=VIEW_TIMEOUT_SHORT)
        self.casino_cog = casino_cog
        self.leaderboard_cog = casino_cog.lb
        self.ctx = ctx
        self.bet = bet
        self.deduct_result = deduct_result
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()

    @discord.ui.button(label="Heads 🟡", style=discord.ButtonStyle.primary)
    async def heads_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your flip!"),
                ephemeral=True,
            )
        async with self._lock:
            if self._game_over:
                return
            self._game_over = True
            for child in self.children:
                child.disabled = True
        await self.casino_cog._resolve_coinflip(self.ctx, None, self.bet, "heads", self.deduct_result, interaction)
        self.stop()

    @discord.ui.button(label="Tails ⚫", style=discord.ButtonStyle.secondary)
    async def tails_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your flip!"),
                ephemeral=True,
            )
        async with self._lock:
            if self._game_over:
                return
            self._game_over = True
            for child in self.children:
                child.disabled = True
        await self.casino_cog._resolve_coinflip(self.ctx, None, self.bet, "tails", self.deduct_result, interaction)
        self.stop()

    async def on_timeout(self):
        async with self._lock:
            if self._game_over:
                return
            self._game_over = True
            for child in self.children:
                child.disabled = True
            await self.leaderboard_cog.server_leaderboard.record_game_result(
                self.ctx.author.id, "coinflip", False
            )
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="coinflip",
                amount_delta=-self.bet,
                balance_before=self.deduct_result["previous_balance"],
                balance_after=self.deduct_result["new_balance"],
                outcome="loss_timeout",
            )
            if self.message:
                embed = discord.Embed(
                    title="🪙 Coin Flip",
                    description=(
                        f"**{self.ctx.author.display_name}** walked away from the flip.\n\n"
                        f"⏱️ **TIMED OUT!** You lost **{self.bet:,}** Bucks.\n"
                        f"💰 **Wallet:** {self.deduct_result['new_balance']:,}"
                    ),
                    colour=discord.Colour.red(),
                )
                self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])
                await self.message.edit(embed=embed, view=self)

