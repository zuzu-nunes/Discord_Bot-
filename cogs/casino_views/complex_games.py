"""
Complex/stateful games: Blackjack, Xtreme Hold'em
"""
import asyncio
import math

import discord

from utils.constants import VIEW_TIMEOUT_SHORT
from utils.embed_helpers import BIG_WIN_MESSAGE, BIG_WIN_THRESHOLD, build_status_embed
from utils.interaction_helpers import safe_edit_interaction_message, safe_send_interaction_message
from utils.casino_logic.cards import calculate_bj_score, format_hand
from utils.ServerLeaderboard import (
    BLACKJACK_INSURANCE_PAYOUT,
    BLACKJACK_PERFECT_PAIR_PAYOUT,
    BLACKJACK_COLORED_PAIR_PAYOUT,
    BLACKJACK_MIXED_PAIR_PAYOUT,
)


class BlackjackView(discord.ui.View):
    def __init__(self, leaderboard_cog, ctx, bet: int, deck: list, player_hand: list, dealer_hand: list, deduct_result: dict, pairs_bet: int = 0, pairs_result: str | None = None, pairs_payout: int = 0):
        super().__init__(timeout=VIEW_TIMEOUT_SHORT)
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.bet = bet
        self.total_bet = bet  # tracks total wagered (increases with double/split)
        self.deck = deck
        self.player_hand = player_hand
        self.dealer_hand = dealer_hand
        self.deduct_result = deduct_result
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()
        self._doubled = False
        # Split state
        self._split = False
        self._split_hand: list[dict] = []
        self._split_bet = 0
        self._playing_split = False  # True when playing the second (split) hand
        self._hand1_outcome: tuple[str, int, str] | None = None  # (outcome, base_profit, state_str)
        # Insurance state
        self._insurance_bet = 0
        self._insurance_offered = False
        # Perfect Pairs side bet result (resolved at deal time)
        self._pairs_bet = pairs_bet
        self._pairs_result = pairs_result    # None | "perfect" | "colored" | "mixed"
        self._pairs_payout = pairs_payout    # net payout already credited to wallet

    def _can_double(self) -> bool:
        """Double down is only available on the first two cards, no split in progress."""
        return len(self.player_hand) == 2 and not self._split and not self._doubled

    def _can_surrender(self) -> bool:
        """Surrender is only available on the initial 2-card hand, no split or double."""
        return len(self.player_hand) == 2 and not self._split and not self._doubled

    def _can_insure(self) -> bool:
        """Insurance is offered when dealer shows an Ace, before any action."""
        return (
            len(self.player_hand) == 2
            and not self._insurance_offered
            and not self._split
            and not self._doubled
            and self.dealer_hand[0]['rank'] == 'A'
        )

    def _can_split(self) -> bool:
        """Split is available when first two cards have equal rank value."""
        if len(self.player_hand) != 2 or self._split:
            return False
        r1, r2 = self.player_hand[0]['rank'], self.player_hand[1]['rank']
        # Face cards all count as 10 so allow splitting any 10-value cards
        val = lambda r: 10 if r in ('J', 'Q', 'K') else (11 if r == 'A' else int(r))
        return val(r1) == val(r2)

    def _active_hand(self) -> list[dict]:
        return self._split_hand if self._playing_split else self.player_hand

    def _active_hand_label(self) -> str:
        if not self._split:
            return "Your Hand"
        return "Hand 2 (Split)" if self._playing_split else "Hand 1"

    @discord.ui.button(label="Hit", style=discord.ButtonStyle.success)
    async def hit_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your hand!"),
                ephemeral=True,
            )

        async with self._lock:
            if self._game_over: return

            hand = self._active_hand()
            hand.append(self.deck.pop())
            score = calculate_bj_score(hand)

            if score > 21:
                await self._resolve_active_hand(interaction, "loss", 0, "player_bust")
            elif score == 21:
                await self._resolve_active_hand_stand(interaction)
            else:
                await self._update_embed(interaction)

    @discord.ui.button(label="Stand", style=discord.ButtonStyle.danger)
    async def stand_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your hand!"),
                ephemeral=True,
            )

        async with self._lock:
            if self._game_over: return
            await self._resolve_active_hand_stand(interaction)

    @discord.ui.button(label="Double Down", style=discord.ButtonStyle.primary)
    async def double_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your hand!"),
                ephemeral=True,
            )

        async with self._lock:
            if self._game_over: return
            if not self._can_double():
                return

            # Deduct additional bet
            extra = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, -self.bet)
            if not extra["success"]:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed(f"❌ You need **{self.bet:,}** more Bucks to double down!"),
                    ephemeral=True,
                )

            self._doubled = True
            self.total_bet += self.bet
            self.bet *= 2  # double the active bet
            # Draw exactly one card and auto-stand
            self.player_hand.append(self.deck.pop())
            score = calculate_bj_score(self.player_hand)
            if score > 21:
                await self._end_game(interaction, "loss", 0, "player_bust_doubled")
            else:
                await self._dealer_turn(interaction)

    @discord.ui.button(label="Split", style=discord.ButtonStyle.primary)
    async def split_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your hand!"),
                ephemeral=True,
            )

        async with self._lock:
            if self._game_over: return
            if not self._can_split():
                return

            # Deduct additional bet for the split hand
            extra = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, -self.bet)
            if not extra["success"]:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed(f"❌ You need **{self.bet:,}** more Bucks to split!"),
                    ephemeral=True,
                )

            self._split = True
            self._split_bet = self.bet
            self.total_bet += self.bet
            # Move second card to split hand, deal one new card to each
            self._split_hand = [self.player_hand.pop()]
            self.player_hand.append(self.deck.pop())
            self._split_hand.append(self.deck.pop())

            # Textbook rule: splitting aces yields exactly ONE card on each
            # hand and forces a stand — no further hits or re-splits. Without
            # this, players could hit split aces freely, which is a ~0.15%
            # player-favorable deviation from standard casino rules. Detect
            # the ace split (both hands start with an ace after the split
            # operation above) and auto-resolve both hands against the
            # dealer immediately.
            if self.player_hand[0]['rank'] == 'A' and self._split_hand[0]['rank'] == 'A':
                self._hand1_outcome = (
                    "pending",
                    calculate_bj_score(self.player_hand),
                    "",
                )
                self._playing_split = True
                await self._dealer_turn(interaction)
                return

            await self._update_embed(interaction)

    @discord.ui.button(label="Insurance", style=discord.ButtonStyle.secondary, row=1)
    async def insurance_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your hand!"),
                ephemeral=True,
            )

        async with self._lock:
            if self._game_over: return
            if not self._can_insure():
                return

            insurance_cost = self.bet // 2
            extra = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, -insurance_cost)
            if not extra["success"]:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed(f"❌ You need **{insurance_cost:,}** more Bucks for insurance!"),
                    ephemeral=True,
                )

            self._insurance_bet = insurance_cost
            self._insurance_offered = True
            self.total_bet += insurance_cost
            await self._update_embed(interaction)

    @discord.ui.button(label="Surrender", style=discord.ButtonStyle.secondary, row=1)
    async def surrender_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your hand!"),
                ephemeral=True,
            )

        async with self._lock:
            if self._game_over: return
            if not self._can_surrender():
                return

            self._game_over = True
            for child in self.children:
                child.disabled = True

            # Refund half the bet (ceil so odd bets favour the player)
            refund = math.ceil(self.bet / 2)
            add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, refund)
            new_balance = add_result['new_balance']

            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "blackjack", False)

            amount_delta = -(self.bet - refund)
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="blackjack",
                amount_delta=amount_delta,
                balance_before=self.deduct_result['previous_balance'],
                balance_after=new_balance,
                outcome="surrender"
            )

            embed = discord.Embed(title="🃏 Blackjack — Surrender", colour=discord.Colour.dark_grey())
            player_score = calculate_bj_score(self.player_hand)
            embed.add_field(name="Your Hand", value=f"{format_hand(self.player_hand)}\nScore: **{player_score}**", inline=True)
            embed.add_field(name="Dealer's Hand", value=f"{format_hand(self.dealer_hand)}\nScore: **{calculate_bj_score(self.dealer_hand)}**", inline=True)
            embed.add_field(name="Result", value=f"🏳️ **SURRENDER** — Forfeited half your bet.\n📉 Lost **{-amount_delta:,}** Bucks.\n💰 **Wallet:** {new_balance:,}", inline=False)

            self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
            self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])

            await safe_edit_interaction_message(interaction, embed=embed, view=self)
            self.stop()

    async def _resolve_active_hand_stand(self, interaction: discord.Interaction):
        """Stand on the active hand — either move to split hand or go to dealer."""
        if self._split and not self._playing_split:
            # Finished hand 1, save result and switch to hand 2
            player_score = calculate_bj_score(self.player_hand)
            self._hand1_outcome = ("pending", player_score, "")
            self._playing_split = True
            await self._update_embed(interaction)
        else:
            await self._dealer_turn(interaction)

    async def _resolve_active_hand(self, interaction, outcome, base_profit, state_str):
        """Resolve bust/21 on active hand — move to split hand or end game."""
        if self._split and not self._playing_split:
            self._hand1_outcome = (outcome, base_profit, state_str)
            self._playing_split = True
            # If hand 1 busted, still need to play hand 2
            await self._update_embed(interaction)
        else:
            if self._split:
                # Hand 2 resolved, now go to dealer for any non-busted hands
                await self._end_split_game(interaction, outcome, base_profit, state_str)
            else:
                await self._end_game(interaction, outcome, base_profit, state_str)

    async def _dealer_turn(self, interaction: discord.Interaction | None):
        """Dealer draws until 17 or higher, then resolves the game."""
        dealer_score = calculate_bj_score(self.dealer_hand)
        while dealer_score < 17:
            self.dealer_hand.append(self.deck.pop())
            dealer_score = calculate_bj_score(self.dealer_hand)

        if self._split:
            await self._resolve_split_vs_dealer(interaction, dealer_score)
        else:
            player_score = calculate_bj_score(self.player_hand)

            if dealer_score > 21:
                await self._end_game(interaction, "win", self.bet, "dealer_bust")
            elif player_score > dealer_score:
                await self._end_game(interaction, "win", self.bet, "player_higher")
            elif dealer_score > player_score:
                await self._end_game(interaction, "loss", 0, "dealer_higher")
            else:
                await self._end_game(interaction, "push", 0, "tie")

    def _compare_hand_to_dealer(self, hand: list[dict], bet: int, dealer_score: int) -> tuple[str, int, str]:
        """Compare a single hand to the dealer. Returns (outcome, base_profit, state_str)."""
        score = calculate_bj_score(hand)
        if score > 21:
            return ("loss", 0, "player_bust")
        if dealer_score > 21:
            return ("win", bet, "dealer_bust")
        if score > dealer_score:
            return ("win", bet, "player_higher")
        if dealer_score > score:
            return ("loss", 0, "dealer_higher")
        return ("push", 0, "tie")

    async def _resolve_split_vs_dealer(self, interaction, dealer_score):
        """Resolve both split hands against the dealer."""
        # Hand 1
        if self._hand1_outcome and self._hand1_outcome[0] == "loss":
            h1 = self._hand1_outcome
        elif self._hand1_outcome and self._hand1_outcome[0] == "pending":
            h1 = self._compare_hand_to_dealer(self.player_hand, self.bet, dealer_score)
        else:
            h1 = self._compare_hand_to_dealer(self.player_hand, self.bet, dealer_score)

        # Hand 2
        h2_score = calculate_bj_score(self._split_hand)
        if h2_score > 21:
            h2 = ("loss", 0, "player_bust")
        else:
            h2 = self._compare_hand_to_dealer(self._split_hand, self._split_bet, dealer_score)

        await self._end_split_game_final(interaction, h1, h2)

    async def _end_split_game(self, interaction, h2_outcome, h2_profit, h2_state):
        """Hand 2 busted during play — resolve hand 1 vs dealer, hand 2 is already done."""
        dealer_score = calculate_bj_score(self.dealer_hand)
        while dealer_score < 17:
            self.dealer_hand.append(self.deck.pop())
            dealer_score = calculate_bj_score(self.dealer_hand)

        if self._hand1_outcome and self._hand1_outcome[0] == "loss":
            h1 = self._hand1_outcome
        elif self._hand1_outcome and self._hand1_outcome[0] == "pending":
            h1 = self._compare_hand_to_dealer(self.player_hand, self.bet, dealer_score)
        else:
            h1 = self._compare_hand_to_dealer(self.player_hand, self.bet, dealer_score)

        h2 = (h2_outcome, h2_profit, h2_state)
        await self._end_split_game_final(interaction, h1, h2)

    async def _end_split_game_final(self, interaction, h1, h2):
        """Final resolution for split game — calculate combined payouts."""
        self._game_over = True
        for child in self.children:
            child.disabled = True

        multiplier, penalties = await self.leaderboard_cog._get_winnings_multiplier(self.ctx.author.id)

        total_payout = 0
        results = []
        for i, (outcome, base_profit, state) in enumerate([h1, h2]):
            hand_bet = self.bet if i == 0 else self._split_bet
            if outcome == 'win':
                eff_profit = self.leaderboard_cog._apply_multiplier(base_profit, multiplier)
                total_payout += hand_bet + eff_profit
                results.append(f"Hand {i+1}: 🎉 **WIN** (+{eff_profit:,})")
            elif outcome == 'push':
                total_payout += hand_bet
                results.append(f"Hand {i+1}: 🤝 **PUSH** (refunded)")
            else:
                results.append(f"Hand {i+1}: 📉 **LOSS**")

        # Settle insurance
        dealer_score = calculate_bj_score(self.dealer_hand)
        insurance_payout = self._settle_insurance(dealer_score, len(self.dealer_hand))
        total_payout += insurance_payout

        if total_payout > 0:
            add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, total_payout)
            new_balance = add_result['new_balance']
        else:
            new_balance = self.deduct_result['new_balance']

        # Determine overall outcome for stats
        wins = sum(1 for o, _, __ in [h1, h2] if o == 'win')
        losses = sum(1 for o, _, __ in [h1, h2] if o == 'loss')
        overall_won = wins > losses
        if wins > 0 or losses > 0:
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "blackjack", overall_won)

        insurance_delta = insurance_payout - self._insurance_bet
        pairs_delta = self._pairs_payout - self._pairs_bet
        amount_delta = total_payout - self.total_bet + pairs_delta

        audit_outcome = f"split_{h1[0]}_{h2[0]}"
        if self._insurance_bet:
            audit_outcome += f"_ins_{'win' if insurance_payout > 0 else 'loss'}"
        if self._pairs_bet:
            audit_outcome += f"_pairs_{self._pairs_result or 'none'}"

        audit_result = await self.leaderboard_cog._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
            game_key="blackjack",
            amount_delta=amount_delta,
            balance_before=self.deduct_result['previous_balance'],
            balance_after=new_balance,
            outcome=audit_outcome
        )

        embed = discord.Embed(title="🃏 Blackjack — Split Result", colour=discord.Colour.blue())
        embed.add_field(name="Hand 1", value=f"{format_hand(self.player_hand)}\nScore: **{calculate_bj_score(self.player_hand)}**", inline=True)
        embed.add_field(name="Hand 2", value=f"{format_hand(self._split_hand)}\nScore: **{calculate_bj_score(self._split_hand)}**", inline=True)
        embed.add_field(name="Dealer", value=f"{format_hand(self.dealer_hand)}\nScore: **{dealer_score}**", inline=True)

        result_text = "\n".join(results)
        if amount_delta > 0:
            embed.colour = discord.Colour.green()
            result_text += f"\n\n💰 **Net: +{amount_delta:,}** · Wallet: {new_balance:,}"
        elif amount_delta == 0:
            embed.colour = discord.Colour.gold()
            result_text += f"\n\n↩️ **Broke even** · Wallet: {new_balance:,}"
        else:
            embed.colour = discord.Colour.red()
            result_text += f"\n\n📉 **Net: {amount_delta:,}** · Wallet: {new_balance:,}"

        embed.add_field(name="Results", value=result_text, inline=False)

        # Side bet results
        if insurance_payout > 0:
            embed.add_field(name="Insurance", value=f"🛡️ Insurance paid **{BLACKJACK_INSURANCE_PAYOUT}:1** (+{insurance_payout:,})", inline=False)
        elif self._insurance_bet > 0:
            embed.add_field(name="Insurance", value=f"🛡️ Insurance lost (-{self._insurance_bet:,})", inline=False)
        pairs_desc = self._pairs_description()
        if pairs_desc:
            embed.add_field(name="Perfect Pairs", value=pairs_desc, inline=False)

        self.leaderboard_cog._append_penalty_notice(embed, multiplier, penalties)
        self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])

        if interaction:
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        elif self.message:
            await self.message.edit(embed=embed, view=self)
        self.stop()

    async def _update_embed(self, interaction: discord.Interaction):
        """Redraws the embed after a successful hit."""
        embed = discord.Embed(title="🃏 Blackjack", colour=discord.Colour.blurple())

        if self._split:
            h1_score = calculate_bj_score(self.player_hand)
            h2_score = calculate_bj_score(self._split_hand)
            h1_prefix = "▶ " if not self._playing_split else ""
            h2_prefix = "▶ " if self._playing_split else ""
            embed.add_field(
                name=f"{h1_prefix}Hand 1",
                value=f"{format_hand(self.player_hand)}\nScore: **{h1_score}**",
                inline=True,
            )
            embed.add_field(
                name=f"{h2_prefix}Hand 2",
                value=f"{format_hand(self._split_hand)}\nScore: **{h2_score}**",
                inline=True,
            )
        else:
            player_score = calculate_bj_score(self.player_hand)
            embed.add_field(name="Your Hand", value=f"{format_hand(self.player_hand)}\nScore: **{player_score}**", inline=True)

        embed.add_field(name="Dealer's Hand", value=f"{format_hand(self.dealer_hand, hidden=True)}\nScore: **?**", inline=True)

        # Disable buttons based on current state
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                if child.label == "Double Down":
                    child.disabled = not self._can_double()
                elif child.label == "Split":
                    child.disabled = not self._can_split()
                elif child.label == "Insurance":
                    child.disabled = not self._can_insure()
                elif child.label == "Surrender":
                    child.disabled = not self._can_surrender()

        embed.set_footer(text=f"Bet: {self.total_bet:,} Bucks")
        await safe_edit_interaction_message(interaction, embed=embed, view=self)

    def _settle_insurance(self, dealer_score: int, dealer_hand_len: int) -> int:
        """Settle insurance bet. Returns net insurance payout (0 if no insurance taken)."""
        if self._insurance_bet <= 0:
            return 0
        # Dealer has natural blackjack (2 cards, score 21) — insurance pays 2:1
        if dealer_score == 21 and dealer_hand_len == 2:
            return self._insurance_bet * BLACKJACK_INSURANCE_PAYOUT
        # Dealer doesn't have blackjack — insurance lost
        return 0

    def _pairs_description(self) -> str | None:
        """Return a short description of the Perfect Pairs side bet result."""
        if not self._pairs_bet:
            return None
        labels = {"perfect": "Perfect Pair", "colored": "Colored Pair", "mixed": "Mixed Pair"}
        if self._pairs_result:
            mult = {"perfect": BLACKJACK_PERFECT_PAIR_PAYOUT, "colored": BLACKJACK_COLORED_PAIR_PAYOUT, "mixed": BLACKJACK_MIXED_PAIR_PAYOUT}[self._pairs_result]
            return f"🎰 **{labels[self._pairs_result]}!** Side bet paid **{mult}:1** (+{self._pairs_payout:,})"
        return f"🎰 No pair — side bet lost (-{self._pairs_bet:,})"

    async def _end_game(self, interaction: discord.Interaction | None, outcome: str, base_profit: int, final_state_str: str):
        """Calculates final payouts, applies multipliers, and logs to the audit ledger."""
        self._game_over = True
        for child in self.children:
            child.disabled = True

        multiplier, penalties = await self.leaderboard_cog._get_winnings_multiplier(self.ctx.author.id)

        effective_profit = self.leaderboard_cog._apply_multiplier(base_profit, multiplier) if outcome == 'win' else 0
        total_payout = self.bet + effective_profit if outcome in ['win', 'push'] else 0

        # Settle insurance
        dealer_score = calculate_bj_score(self.dealer_hand)
        insurance_payout = self._settle_insurance(dealer_score, len(self.dealer_hand))
        total_payout += insurance_payout

        if total_payout > 0:
            add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, total_payout)
            new_balance = add_result['new_balance']
        else:
            new_balance = self.deduct_result['new_balance']
            # Account for pairs side bet loss already applied
            if self._pairs_bet and not self._pairs_result:
                bal_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, 0)
                new_balance = bal_result['new_balance']

        if outcome in ['win', 'loss']:
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "blackjack", outcome == 'win')

        # amount_delta: net change from player's perspective (all bets vs all payouts)
        insurance_delta = insurance_payout - self._insurance_bet
        pairs_delta = self._pairs_payout - self._pairs_bet  # pairs_payout is already the net gain
        main_delta = effective_profit if outcome == 'win' else (0 if outcome == 'push' else -self.bet)
        amount_delta = main_delta + insurance_delta + pairs_delta

        audit_outcome_str = f"{outcome}_{final_state_str}"
        if self._insurance_bet:
            audit_outcome_str += f"_ins_{'win' if insurance_payout > 0 else 'loss'}"
        if self._pairs_bet:
            audit_outcome_str += f"_pairs_{self._pairs_result or 'none'}"

        audit_result = await self.leaderboard_cog._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
            game_key="blackjack",
            amount_delta=amount_delta,
            balance_before=self.deduct_result['previous_balance'],
            balance_after=new_balance,
            outcome=audit_outcome_str
        )

        player_score = calculate_bj_score(self.player_hand)

        embed = discord.Embed(title="🃏 Blackjack", colour=discord.Colour.blue())
        embed.add_field(name="Your Hand", value=f"{format_hand(self.player_hand)}\nScore: **{player_score}**", inline=True)
        embed.add_field(name="Dealer's Hand", value=f"{format_hand(self.dealer_hand)}\nScore: **{dealer_score}**", inline=True)

        if outcome == 'win':
            if effective_profit >= max(BIG_WIN_THRESHOLD, self.bet):
                embed.colour = discord.Colour.gold()
                embed.description = f"{BIG_WIN_MESSAGE}\n\n{embed.description}" if embed.description else BIG_WIN_MESSAGE
            else:
                embed.colour = discord.Colour.green()
            embed.add_field(name="Result", value=f"🎉 **WINNER!** You won **{effective_profit:,}** Bucks!\n💰 **Wallet:** {new_balance:,}", inline=False)
            self.leaderboard_cog._append_penalty_notice(embed, multiplier, penalties)
        elif outcome == 'loss':
            embed.colour = discord.Colour.red()
            embed.add_field(name="Result", value=f"📉 **BUST!** You lost your bet.\n💰 **Wallet:** {new_balance:,}", inline=False)
        else:
            embed.colour = discord.Colour.gold()
            embed.add_field(name="Result", value=f"🤝 **PUSH!** It's a tie, bet refunded.\n💰 **Wallet:** {new_balance:,}", inline=False)

        # Side bet results
        if insurance_payout > 0:
            embed.add_field(name="Insurance", value=f"🛡️ Insurance paid **{BLACKJACK_INSURANCE_PAYOUT}:1** (+{insurance_payout:,})", inline=False)
        elif self._insurance_bet > 0:
            embed.add_field(name="Insurance", value=f"🛡️ Insurance lost (-{self._insurance_bet:,})", inline=False)
        pairs_desc = self._pairs_description()
        if pairs_desc:
            embed.add_field(name="Perfect Pairs", value=pairs_desc, inline=False)

        self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])

        if interaction:
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        elif self.message:
            await self.message.edit(embed=embed, view=self)

        self.stop()

    async def on_timeout(self):
        """Auto-stands for the player if they go AFK."""
        async with self._lock:
            if not self._game_over:
                if self._split and not self._playing_split:
                    # Auto-stand hand 1, then hand 2
                    self._hand1_outcome = ("pending", calculate_bj_score(self.player_hand), "")
                    self._playing_split = True
                await self._dealer_turn(None)

