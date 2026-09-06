import asyncio
import random

import discord

from utils.constants import VIEW_TIMEOUT_MEDIUM
from utils.embed_helpers import build_status_embed
from utils.interaction_helpers import safe_send_interaction_message


CARD_VALUES = [
    ("2", 2), ("3", 3), ("4", 4), ("5", 5), ("6", 6), ("7", 7),
    ("8", 8), ("9", 9), ("10", 10), ("J", 11), ("Q", 12), ("K", 13), ("A", 14),
]
SUITS = ["♠️", "♥️", "♦️", "♣️"]


def draw_card(rng) -> tuple[str, int]:
    name, value = rng.choice(CARD_VALUES)
    suit = rng.choice(SUITS)
    return f"{name}{suit}", value


class DuelView(discord.ui.View):
    """PvP duel challenge — opponent can accept or decline."""

    def __init__(self, casino_cog, ctx, challenger: discord.Member, opponent: discord.Member, wager: int):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.casino_cog = casino_cog
        self.lb = casino_cog.lb
        self.ctx = ctx
        self.challenger = challenger
        self.opponent = opponent
        self.wager = wager
        self.message = None
        self._resolved = False
        self._lock = asyncio.Lock()

    @discord.ui.button(label="Accept ⚔️", style=discord.ButtonStyle.success)
    async def accept_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.opponent.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Only the challenged player can accept."), ephemeral=True,
            )
        async with self._lock:
            if self._resolved:
                return
            self._resolved = True
            for child in self.children:
                child.disabled = True

        await self._resolve_duel(interaction)
        self.stop()

    @discord.ui.button(label="Decline ❌", style=discord.ButtonStyle.danger)
    async def decline_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.opponent.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Only the challenged player can decline."), ephemeral=True,
            )
        async with self._lock:
            if self._resolved:
                return
            self._resolved = True
            for child in self.children:
                child.disabled = True

        embed = discord.Embed(
            title="⚔️ Duel Declined",
            description=f"**{self.opponent.display_name}** declined the duel.",
            colour=discord.Colour.greyple(),
        )
        await interaction.response.edit_message(embed=embed, view=self)
        self.stop()

    async def _resolve_duel(self, interaction: discord.Interaction):
        lb = self.lb
        rng = self.casino_cog._rng

        # Deduct wager from both players
        c_deduct = await lb.server_leaderboard.modify_currency(self.challenger.id, -self.wager)
        if not c_deduct["success"]:
            embed = discord.Embed(
                title="⚔️ Duel Cancelled",
                description=f"**{self.challenger.display_name}** no longer has enough Bucks.",
                colour=discord.Colour.red(),
            )
            return await interaction.response.edit_message(embed=embed, view=self)

        o_deduct = await lb.server_leaderboard.modify_currency(self.opponent.id, -self.wager)
        if not o_deduct["success"]:
            # Refund challenger
            await lb.server_leaderboard.modify_currency(self.challenger.id, self.wager)
            embed = discord.Embed(
                title="⚔️ Duel Cancelled",
                description=f"**{self.opponent.display_name}** doesn't have enough Bucks.",
                colour=discord.Colour.red(),
            )
            return await interaction.response.edit_message(embed=embed, view=self)

        # Draw cards — best of 3 rounds
        c_wins = 0
        o_wins = 0
        round_lines = []
        for i in range(3):
            c_card, c_val = draw_card(rng)
            o_card, o_val = draw_card(rng)
            if c_val > o_val:
                c_wins += 1
                result = f"**{self.challenger.display_name}** wins"
            elif o_val > c_val:
                o_wins += 1
                result = f"**{self.opponent.display_name}** wins"
            else:
                # Tie — redraw until broken
                while c_val == o_val:
                    c_card, c_val = draw_card(rng)
                    o_card, o_val = draw_card(rng)
                if c_val > o_val:
                    c_wins += 1
                    result = f"**{self.challenger.display_name}** wins"
                else:
                    o_wins += 1
                    result = f"**{self.opponent.display_name}** wins"
            round_lines.append(f"Round {i+1}: {c_card} vs {o_card} — {result}")

            if c_wins == 2 or o_wins == 2:
                break

        challenger_won = c_wins > o_wins
        winner = self.challenger if challenger_won else self.opponent
        loser = self.opponent if challenger_won else self.challenger
        pot = self.wager * 2

        # Pay winner
        add_result = await lb.server_leaderboard.modify_currency(winner.id, pot)

        # Record game results
        await lb.server_leaderboard.record_game_result(winner.id, "duel", True)
        await lb.server_leaderboard.record_game_result(loser.id, "duel", False)

        # Audit for winner
        winner_identity = lb._get_audit_identity(winner)
        w_audit = await lb._record_audited_transaction(
            user_id=winner.id,
            user_identity=winner_identity,
            game_key="duel",
            amount_delta=self.wager,
            balance_before=add_result["new_balance"] - pot,
            balance_after=add_result["new_balance"],
            outcome="win",
        )

        # Audit for loser
        loser_identity = lb._get_audit_identity(loser)
        loser_balance = c_deduct["new_balance"] if loser.id == self.challenger.id else o_deduct["new_balance"]
        await lb._record_audited_transaction(
            user_id=loser.id,
            user_identity=loser_identity,
            game_key="duel",
            amount_delta=-self.wager,
            balance_before=loser_balance + self.wager,
            balance_after=loser_balance,
            outcome="loss",
        )

        # 🎯 Bounty: pay out any active bounties on the loser to the winner.
        bounty_line = ""
        try:
            collected = await lb.collect_bounties_on(winner.id, loser.id)
            if collected:
                total_pot = sum(b["pot"] for b in collected)
                bounty_line = f"\n🎯 **Bounty collected!** +{total_pot:,} Bucks ({len(collected)} contract{'s' if len(collected) > 1 else ''})"
        except Exception:
            pass

        embed = discord.Embed(
            title="⚔️ Duel — Best of 3",
            description=(
                "\n".join(round_lines) + "\n\n"
                f"🏆 **{winner.display_name}** wins **{pot:,}** Bucks!{bounty_line}"
            ),
            colour=discord.Colour.gold(),
        )
        embed.add_field(
            name=f"{winner.display_name}'s Wallet",
            value=f"**{add_result['new_balance']:,}**",
            inline=True,
        )
        lb._append_audit_footer(embed, w_audit["audit_id"])
        await interaction.response.edit_message(embed=embed, view=self)

        # Check achievements for both players
        try:
            await lb.check_achievements(self.ctx, winner)
            await lb.check_achievements(self.ctx, loser)
        except Exception:
            pass

    async def on_timeout(self):
        async with self._lock:
            if self._resolved:
                return
            self._resolved = True
            for child in self.children:
                child.disabled = True
        if self.message:
            embed = discord.Embed(
                title="⚔️ Duel Expired",
                description=f"**{self.opponent.display_name}** didn't respond in time.",
                colour=discord.Colour.greyple(),
            )
            try:
                await self.message.edit(embed=embed, view=self)
            except Exception:
                pass
