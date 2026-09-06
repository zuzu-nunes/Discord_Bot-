import asyncio
import random

import discord

from utils.constants import VIEW_TIMEOUT_SHORT, VIEW_TIMEOUT_MEDIUM
from utils.embed_helpers import (
    build_game_result_embed,
    build_game_push_embed,
    build_status_embed,
)
from utils.interaction_helpers import safe_edit_interaction_message, safe_send_interaction_message
from utils.ServerLeaderboard import HIGHLOW_PAYOUT, PICKDOOR_PAYOUT


class HighLowView(discord.ui.View):
    def __init__(self, leaderboard_cog, ctx, bet: int, first_card: int, deck: list, deduct_result: dict):
        super().__init__(timeout=VIEW_TIMEOUT_SHORT)
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.bet = bet
        self.first_card = first_card
        self.deck = deck
        self.deduct_result = deduct_result
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()

    @discord.ui.button(label="Higher ⬆️", style=discord.ButtonStyle.success)
    async def higher_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your game!"),
                ephemeral=True,
            )
        async with self._lock:
            if self._game_over:
                return
            await self._resolve(interaction, "higher")

    @discord.ui.button(label="Lower ⬇️", style=discord.ButtonStyle.danger)
    async def lower_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your game!"),
                ephemeral=True,
            )
        async with self._lock:
            if self._game_over:
                return
            await self._resolve(interaction, "lower")

    async def _resolve(self, interaction: discord.Interaction, guess_clean: str):
        self._game_over = True
        for child in self.children:
            child.disabled = True

        second_card = self.deck.pop()
        multiplier, penalties = await self.leaderboard_cog._get_winnings_multiplier(self.ctx.author.id)

        won = (guess_clean == "higher" and second_card > self.first_card) or \
              (guess_clean == "lower" and second_card < self.first_card)
        is_push = second_card == self.first_card

        if is_push:
            refund_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, self.bet)
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="highlow",
                amount_delta=0,
                balance_before=self.deduct_result["previous_balance"],
                balance_after=refund_result["new_balance"],
                outcome=f"push_{self.first_card}_{second_card}",
            )
            embed = build_game_push_embed(
                "🃏 High-Low",
                (
                    f"**{self.ctx.author.display_name}** guessed **{guess_clean}**.\n\n"
                    f"First card: **{self.first_card}** → Second card: **{second_card}**\n\n"
                    f"🤝 **PUSH!** It's a tie, bet refunded.\n"
                    f"💰 **Wallet:** {refund_result['new_balance']:,}"
                ),
            )
            self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
            self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
            self.stop()
            return

        raw_payout = self.bet * HIGHLOW_PAYOUT if won else 0
        effective_payout = self.leaderboard_cog._apply_multiplier(raw_payout, multiplier) if won else 0

        if won:
            add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, effective_payout)
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "highlow", True)
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="highlow",
                amount_delta=effective_payout - self.bet,
                balance_before=self.deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=f"win_{guess_clean}_{self.first_card}_{second_card}",
            )
            embed = build_game_result_embed(
                "🃏 High-Low",
                (
                    f"**{self.ctx.author.display_name}** guessed **{guess_clean}**.\n\n"
                    f"First card: **{self.first_card}** → Second card: **{second_card}**\n\n"
                    f"🎉 **WINNER!** You won **{effective_payout:,}** Bucks! (net +{effective_payout - self.bet:,})\n"
                    f"💰 **Wallet:** {add_result['new_balance']:,}"
                ),
                won=True,
                payout=effective_payout - self.bet,
            )
            self.leaderboard_cog._append_penalty_notice(embed, multiplier, penalties)
        else:
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "highlow", False)
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="highlow",
                amount_delta=-self.bet,
                balance_before=self.deduct_result["previous_balance"],
                balance_after=self.deduct_result["new_balance"],
                outcome=f"loss_{guess_clean}_{self.first_card}_{second_card}",
            )
            embed = build_game_result_embed(
                "🃏 High-Low",
                (
                    f"**{self.ctx.author.display_name}** guessed **{guess_clean}**.\n\n"
                    f"First card: **{self.first_card}** → Second card: **{second_card}**\n\n"
                    f"📉 **BUST!** You lost your bet.\n"
                    f"💰 **Wallet:** {self.deduct_result['new_balance']:,}"
                ),
                won=False,
            )

        self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])
        await safe_edit_interaction_message(interaction, embed=embed, view=self)
        self.stop()

    async def on_timeout(self):
        async with self._lock:
            if self._game_over:
                return
            self._game_over = True
            for child in self.children:
                child.disabled = True
            await self.leaderboard_cog.server_leaderboard.record_game_result(
                self.ctx.author.id, "highlow", False
            )
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="highlow",
                amount_delta=-self.bet,
                balance_before=self.deduct_result["previous_balance"],
                balance_after=self.deduct_result["new_balance"],
                outcome=f"loss_timeout_first_card_{self.first_card}",
            )
            if self.message:
                embed = discord.Embed(
                    title="🃏 High-Low",
                    description=(
                        f"**{self.ctx.author.display_name}** walked away after seeing **{self.first_card}**.\n\n"
                        f"⏱️ **TIMED OUT!** You lost **{self.bet:,}** Bucks.\n"
                        f"💰 **Wallet:** {self.deduct_result['new_balance']:,}"
                    ),
                    colour=discord.Colour.red(),
                )
                self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])
                await self.message.edit(embed=embed, view=self)


class PickDoorView(discord.ui.View):
    def __init__(self, leaderboard_cog, ctx, bet: int, deduct_result: dict, *, rng: random.Random):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.bet = bet
        self.deduct_result = deduct_result
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()
        self._rng = rng
        self.prize_door = self._rng.randint(0, 2)
        self.player_choice = None
        self.revealed_door = None
        self._add_door_buttons()

    def _add_door_buttons(self):
        self.clear_items()
        for i in range(3):
            btn = discord.ui.Button(
                label=f"🚪 Door {i + 1}",
                style=discord.ButtonStyle.primary,
                custom_id=f"pickdoor_{i}",
            )
            btn.callback = self._make_door_callback(i)
            self.add_item(btn)

    def _make_door_callback(self, door_idx: int):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ This isn't your game!"),
                    ephemeral=True,
                )
            async with self._lock:
                if self._game_over or self.player_choice is not None:
                    return
                await self._phase2_reveal(interaction, door_idx)
        return callback

    async def _phase2_reveal(self, interaction: discord.Interaction, door_idx: int):
        self.player_choice = door_idx
        reveal_candidates = [d for d in range(3) if d != door_idx and d != self.prize_door]
        self.revealed_door = self._rng.choice(reveal_candidates)
        switch_door = next(d for d in range(3) if d != door_idx and d != self.revealed_door)

        self.clear_items()
        stay_btn = discord.ui.Button(
            label=f"🔒 Stay (Door {door_idx + 1})",
            style=discord.ButtonStyle.secondary,
            custom_id="pickdoor_stay",
        )
        stay_btn.callback = self._make_resolve_callback("stay", door_idx, switch_door)
        self.add_item(stay_btn)

        switch_btn = discord.ui.Button(
            label=f"🔀 Switch to Door {switch_door + 1}",
            style=discord.ButtonStyle.success,
            custom_id="pickdoor_switch",
        )
        switch_btn.callback = self._make_resolve_callback("switch", door_idx, switch_door)
        self.add_item(switch_btn)

        embed = discord.Embed(
            title="🚪 Pick a Door",
            description=(
                f"**{self.ctx.author.display_name}** chose **Door {door_idx + 1}**.\n\n"
                f"🐐 I open **Door {self.revealed_door + 1}** — it's a **goat**!\n\n"
                f"Two doors remain. Do you **stay** with Door {door_idx + 1} "
                f"or **switch** to Door {switch_door + 1}?\n\n"
                f"*Tip: switching wins 2 out of 3 times!*"
            ),
            colour=discord.Colour.gold(),
        )
        await safe_edit_interaction_message(interaction, embed=embed, view=self)

    def _make_resolve_callback(self, action: str, original_door: int, switch_door: int):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ This isn't your game!"),
                    ephemeral=True,
                )
            async with self._lock:
                if self._game_over:
                    return
                self._game_over = True
                for child in self.children:
                    child.disabled = True
            await self._resolve(interaction, action, original_door, switch_door)
            self.stop()
        return callback

    async def _resolve(self, interaction: discord.Interaction, action: str, original_door: int, switch_door: int):
        final_door = original_door if action == "stay" else switch_door
        won = final_door == self.prize_door
        multiplier, penalties = await self.leaderboard_cog._get_winnings_multiplier(self.ctx.author.id)

        door_lines = []
        for i in range(3):
            icon = "💎 Prize" if i == self.prize_door else "🐐 Goat"
            marker = "  ← you opened" if i == final_door else ""
            door_lines.append(f"Door {i + 1}: **{icon}**{marker}")
        doors_text = "\n".join(door_lines)
        action_text = "stayed with" if action == "stay" else "switched to"

        if won:
            raw_payout = self.bet * PICKDOOR_PAYOUT
            effective_payout = self.leaderboard_cog._apply_multiplier(raw_payout, multiplier)
            add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, effective_payout)
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "pickdoor", True)
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="pickdoor",
                amount_delta=effective_payout - self.bet,
                balance_before=self.deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=f"win_{action}_door{final_door + 1}_prize{self.prize_door + 1}",
            )
            embed = build_game_result_embed(
                "🚪 Pick a Door",
                (
                    f"**{self.ctx.author.display_name}** {action_text} **Door {final_door + 1}**.\n\n"
                    f"{doors_text}\n\n"
                    f"🎉 **WINNER!** You won **{effective_payout:,}** Bucks! (net +{effective_payout - self.bet:,})\n"
                    f"💰 **Wallet:** {add_result['new_balance']:,}"
                ),
                won=True,
                payout=effective_payout - self.bet,
            )
            self.leaderboard_cog._append_penalty_notice(embed, multiplier, penalties)
        else:
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "pickdoor", False)
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="pickdoor",
                amount_delta=-self.bet,
                balance_before=self.deduct_result["previous_balance"],
                balance_after=self.deduct_result["new_balance"],
                outcome=f"loss_{action}_door{final_door + 1}_prize{self.prize_door + 1}",
            )
            embed = build_game_result_embed(
                "🚪 Pick a Door",
                (
                    f"**{self.ctx.author.display_name}** {action_text} **Door {final_door + 1}**.\n\n"
                    f"{doors_text}\n\n"
                    f"📉 **WRONG DOOR!** You lost your bet.\n"
                    f"💰 **Wallet:** {self.deduct_result['new_balance']:,}"
                ),
                won=False,
            )

        self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])
        await safe_edit_interaction_message(interaction, embed=embed, view=self)

    async def on_timeout(self):
        async with self._lock:
            if self._game_over:
                return
            self._game_over = True
            for child in self.children:
                child.disabled = True
            await self.leaderboard_cog.server_leaderboard.record_game_result(
                self.ctx.author.id, "pickdoor", False
            )
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="pickdoor",
                amount_delta=-self.bet,
                balance_before=self.deduct_result["previous_balance"],
                balance_after=self.deduct_result["new_balance"],
                outcome="loss_timeout",
            )
            if self.message:
                embed = discord.Embed(
                    title="🚪 Pick a Door",
                    description=(
                        f"**{self.ctx.author.display_name}** walked away from the doors.\n\n"
                        f"⏱️ **TIMED OUT!** You lost **{self.bet:,}** Bucks.\n"
                        f"💰 **Wallet:** {self.deduct_result['new_balance']:,}"
                    ),
                    colour=discord.Colour.red(),
                )
                self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])
                await self.message.edit(embed=embed, view=self)


class BaccaratBetView(discord.ui.View):
    """Interactive embed for choosing Player / Banker / Tie before dealing."""

    def __init__(self, cog, ctx, amount: int):
        super().__init__(timeout=VIEW_TIMEOUT_SHORT)
        self.cog = cog
        self.ctx = ctx
        self.amount = amount
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()

        for label, emoji, bet, style in [
            ("Player", "👤", "player", discord.ButtonStyle.primary),
            ("Banker", "🏦", "banker", discord.ButtonStyle.danger),
            ("Tie", "🤝", "tie", discord.ButtonStyle.secondary),
        ]:
            btn = discord.ui.Button(label=label, emoji=emoji, style=style)
            btn.callback = self._make_callback(bet)
            self.add_item(btn)

    def _make_callback(self, bet: str):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                await interaction.response.send_message("This isn't your game!", ephemeral=True)
                return
            async with self._lock:
                if self._game_over:
                    return
                self._game_over = True
                for item in self.children:
                    item.disabled = True
                self.stop()
            bet_display = bet.capitalize()
            embed = discord.Embed(
                title="🃏 Baccarat",
                description=f"Betting **{self.amount:,}** on **{bet_display}**...",
                colour=discord.Colour.blurple(),
            )
            await interaction.response.edit_message(embed=embed, view=self)
            await self.cog._run_baccarat(interaction.message, self.ctx, self.amount, bet)
        return callback

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                embed = discord.Embed(
                    title="🃏 Baccarat",
                    description="⏱️ Bet selection timed out. No Bucks were taken.",
                    colour=discord.Colour.dark_grey(),
                )
                await self.message.edit(embed=embed, view=self)
            except Exception:
                pass

