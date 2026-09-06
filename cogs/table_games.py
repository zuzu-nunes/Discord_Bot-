"""Table card games: Three Card Poker, Caribbean Stud, Let It Ride.

These are player-vs-dealer card games that share a common deck/deal pattern.
Separated from casino.py to keep file sizes manageable.
"""
import asyncio
import logging

import discord
from discord.ext import commands

from utils.rng import create_rng
from utils.constants import VIEW_TIMEOUT_SHORT
from utils.embed_helpers import BIG_WIN_MESSAGE, BIG_WIN_THRESHOLD, build_status_embed
from utils.interaction_helpers import safe_edit_interaction_message, safe_send_interaction_message
from utils.casino_logic.poker_hands import evaluate_three_card_hand, evaluate_holdem_hand
from utils.ServerLeaderboard import (
    THREE_CARD_POKER_ANTE_BONUS,
    THREE_CARD_POKER_PAIR_PLUS,
    THREE_CARD_POKER_HAND_DISPLAY,
    THREE_CARD_POKER_TIMEOUT,
    CARIBBEAN_STUD_RAISE_MULT,
    CARIBBEAN_STUD_RAISE_PAYTABLE,
    CARIBBEAN_STUD_PROGRESSIVE_SEED,
    CARIBBEAN_STUD_PROGRESSIVE_CONTRIBUTION,
    CARIBBEAN_STUD_PROGRESSIVE_PAYTABLE,
    CARIBBEAN_STUD_TIMEOUT,
    LET_IT_RIDE_PAYTABLE,
    LET_IT_RIDE_TIMEOUT,
)
from utils.casino_logic.cards import format_hand

logger = logging.getLogger(__name__)

HOLDEM_HAND_DISPLAY = {
    "royal_flush": "Royal Flush", "straight_flush": "Straight Flush",
    "four_of_a_kind": "Four of a Kind", "full_house": "Full House",
    "flush": "Flush", "straight": "Straight",
    "three_of_a_kind": "Three of a Kind", "two_pair": "Two Pair",
    "one_pair": "One Pair", "jacks_or_better": "Jacks or Better",
    "high_card": "High Card",
}


def _make_deck(rng):
    suits = ['♠️', '♥️', '♣️', '♦️']
    ranks = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
    deck = [{'rank': r, 'suit': s} for s in suits for r in ranks]
    rng.shuffle(deck)
    return deck


# ── Three Card Poker View ───────────────────────────────────────────────

class ThreeCardPokerView(discord.ui.View):
    def __init__(self, leaderboard_cog, ctx, ante: int, pair_plus: int,
                 deck: list, player_hand: list, dealer_hand: list, deduct_result: dict):
        super().__init__(timeout=THREE_CARD_POKER_TIMEOUT)
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.ante = ante
        self.pair_plus = pair_plus
        self.deck = deck
        self.player_hand = player_hand
        self.dealer_hand = dealer_hand
        self.deduct_result = deduct_result
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()

    @discord.ui.button(label="Play (1x Ante)", style=discord.ButtonStyle.success)
    async def play_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Not your game!"), ephemeral=True)
        async with self._lock:
            if self._game_over:
                return
            # Deduct play bet (1x ante)
            extra = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, -self.ante)
            if not extra["success"]:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed(f"❌ Need **{self.ante:,}** more Bucks for the Play bet!"),
                    ephemeral=True)
            await self._resolve(interaction, folded=False)

    @discord.ui.button(label="Fold", style=discord.ButtonStyle.danger)
    async def fold_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Not your game!"), ephemeral=True)
        async with self._lock:
            if self._game_over:
                return
            await self._resolve(interaction, folded=True)

    async def _resolve(self, interaction, folded: bool):
        self._game_over = True
        for child in self.children:
            child.disabled = True

        p_name, p_score = evaluate_three_card_hand(self.player_hand)
        d_name, d_score = evaluate_three_card_hand(self.dealer_hand)

        multiplier, penalties = await self.leaderboard_cog._get_winnings_multiplier(self.ctx.author.id)
        total_payout = 0
        result_lines = []

        # Pair Plus is independent of fold/play
        if self.pair_plus > 0:
            pp_mult = THREE_CARD_POKER_PAIR_PLUS.get(p_name, 0)
            if pp_mult > 0:
                pp_win = self.pair_plus * pp_mult
                total_payout += pp_win + self.pair_plus
                result_lines.append(f"💎 **Pair Plus:** {THREE_CARD_POKER_HAND_DISPLAY.get(p_name, p_name)} — **{pp_mult}:1** (+{pp_win:,})")
            else:
                result_lines.append(f"💎 **Pair Plus:** No qualifying hand — LOSS")

        if folded:
            result_lines.insert(0, "🏳️ **FOLD** — Ante lost.")
            outcome = "fold"
        else:
            # Dealer qualifies with Queen-high or better
            dealer_qualifies = d_name != "high_card" or (d_name == "high_card" and d_score >= 10)  # Q=10 in 0-indexed
            # Actually: rank_vals Q=10 in the evaluator. high_card score is just top card rank.
            # Let me check: rank_order = ['2'...'A'], so Q index = 10. Score for high_card = top rank index.
            # Queen high would be score = 10. So dealer qualifies if score >= 10 or has a pair+.

            if not dealer_qualifies:
                # Dealer doesn't qualify — ante pushes, play bet wins 1:1
                total_payout += self.ante  # ante push (return)
                total_payout += self.ante * 2  # play bet returned + 1:1 win
                result_lines.append(f"🔻 Dealer doesn't qualify ({THREE_CARD_POKER_HAND_DISPLAY.get(d_name, d_name)})")
                result_lines.append(f"↩️ Ante pushed, Play wins **1:1** (+{self.ante:,})")
                outcome = "win_no_qualify"
            elif p_score > d_score:
                # Player wins — both ante and play pay 1:1, plus ante bonus
                total_payout += self.ante * 2  # ante returned + 1:1
                total_payout += self.ante * 2  # play returned + 1:1
                ante_bonus = THREE_CARD_POKER_ANTE_BONUS.get(p_name, 0)
                if ante_bonus > 0:
                    ab_payout = self.ante * ante_bonus
                    total_payout += ab_payout
                    result_lines.append(f"🏆 **WIN!** Beat the dealer!")
                    result_lines.append(f"⭐ Ante Bonus: **{ante_bonus}:1** (+{ab_payout:,})")
                else:
                    result_lines.append(f"🏆 **WIN!** Beat the dealer! (+{self.ante * 2:,})")
                outcome = f"win_{p_name}"
            elif p_score < d_score:
                # Player loses both ante and play
                result_lines.append(f"📉 **LOSS.** Dealer's {THREE_CARD_POKER_HAND_DISPLAY.get(d_name, d_name)} beats your {THREE_CARD_POKER_HAND_DISPLAY.get(p_name, p_name)}.")
                outcome = f"loss_{d_name}"
            else:
                # Push — return both bets
                total_payout += self.ante * 2  # ante + play returned
                result_lines.append(f"🤝 **PUSH!** Tied with dealer.")
                outcome = "push"

        # Apply multiplier to net profit
        total_wagered = self.ante + self.pair_plus + (self.ante if not folded else 0)  # ante + pp + play
        if total_payout > 0:
            net_profit = total_payout - total_wagered
            if net_profit > 0:
                effective_payout = self.leaderboard_cog._apply_multiplier(total_payout, multiplier)
            else:
                effective_payout = total_payout
            add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, effective_payout)
            new_balance = add_result['new_balance']
        else:
            effective_payout = 0
            new_balance = self.deduct_result['new_balance']
            if not folded:
                # Play bet was deducted separately, update balance
                bal = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, 0)
                new_balance = bal['new_balance']

        won = effective_payout > total_wagered
        if won or (not folded and total_payout > 0):
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "threecardpoker", True)
        else:
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "threecardpoker", False)

        amount_delta = (effective_payout - total_wagered) if total_payout > 0 else -total_wagered
        audit_result = await self.leaderboard_cog._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
            game_key="threecardpoker",
            amount_delta=amount_delta,
            balance_before=self.deduct_result['previous_balance'],
            balance_after=new_balance,
            outcome=outcome,
        )

        embed = discord.Embed(title="🃏 Three Card Poker")
        embed.add_field(name="Your Hand", value=f"{format_hand(self.player_hand)}\n**{THREE_CARD_POKER_HAND_DISPLAY.get(p_name, p_name)}**", inline=True)
        embed.add_field(name="Dealer's Hand", value=f"{format_hand(self.dealer_hand)}\n**{THREE_CARD_POKER_HAND_DISPLAY.get(d_name, d_name)}**", inline=True)
        embed.add_field(name="Result", value="\n".join(result_lines) + f"\n💰 **Wallet:** {new_balance:,}", inline=False)

        if amount_delta > 0:
            embed.colour = discord.Colour.green()
            if amount_delta >= BIG_WIN_THRESHOLD:
                embed.colour = discord.Colour.gold()
                embed.description = BIG_WIN_MESSAGE
            self.leaderboard_cog._append_penalty_notice(embed, multiplier, penalties)
        elif amount_delta == 0:
            embed.colour = discord.Colour.gold()
        else:
            embed.colour = discord.Colour.red()

        self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])

        # Post-game bonuses
        casino = self.leaderboard_cog._cog_ref if hasattr(self.leaderboard_cog, '_cog_ref') else None
        if not casino:
            try:
                casino = self.ctx.bot.get_cog('Casino')
            except Exception:
                pass
        if casino:
            await casino._post_game(self.ctx, "threecardpoker", amount_delta, embed)

        if interaction:
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        elif self.message:
            await self.message.edit(embed=embed, view=self)
        self.stop()

    async def on_timeout(self):
        async with self._lock:
            if not self._game_over:
                await self._resolve(None, folded=True)


# ── Caribbean Stud View ─────────────────────────────────────────────────

class CaribbeanStudView(discord.ui.View):
    def __init__(self, leaderboard_cog, ctx, ante: int, deck: list,
                 player_hand: list, dealer_hand: list, deduct_result: dict,
                 progressive_pool: float):
        super().__init__(timeout=CARIBBEAN_STUD_TIMEOUT)
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.ante = ante
        self.deck = deck
        self.player_hand = player_hand
        self.dealer_hand = dealer_hand  # dealer shows 1 card
        self.deduct_result = deduct_result
        self.progressive_pool = progressive_pool
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()

    @discord.ui.button(label=f"Raise (2x Ante)", style=discord.ButtonStyle.success)
    async def raise_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Not your game!"), ephemeral=True)
        async with self._lock:
            if self._game_over:
                return
            raise_cost = self.ante * CARIBBEAN_STUD_RAISE_MULT
            extra = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, -raise_cost)
            if not extra["success"]:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed(f"❌ Need **{raise_cost:,}** more Bucks to Raise!"),
                    ephemeral=True)
            await self._resolve(interaction, folded=False, raise_cost=raise_cost)

    @discord.ui.button(label="Fold", style=discord.ButtonStyle.danger)
    async def fold_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Not your game!"), ephemeral=True)
        async with self._lock:
            if self._game_over:
                return
            await self._resolve(interaction, folded=True, raise_cost=0)

    async def _resolve(self, interaction, folded: bool, raise_cost: int):
        self._game_over = True
        for child in self.children:
            child.disabled = True

        p_name, p_score = evaluate_holdem_hand(self.player_hand)
        d_name, d_score = evaluate_holdem_hand(self.dealer_hand)
        p_display = HOLDEM_HAND_DISPLAY.get(p_name, p_name.replace('_', ' ').title())
        d_display = HOLDEM_HAND_DISPLAY.get(d_name, d_name.replace('_', ' ').title())

        multiplier, penalties = await self.leaderboard_cog._get_winnings_multiplier(self.ctx.author.id)
        total_payout = 0
        result_lines = []

        if folded:
            result_lines.append("🏳️ **FOLD** — Ante lost.")
            outcome = "fold"
        else:
            # Dealer needs AK-high or better to qualify
            dealer_qualifies = d_name != "high_card"
            if d_name == "high_card":
                # Check for AK: need A and K in hand
                d_ranks = {c['rank'] for c in self.dealer_hand}
                dealer_qualifies = 'A' in d_ranks and 'K' in d_ranks

            if not dealer_qualifies:
                # Ante pays 1:1, raise pushes
                total_payout += self.ante * 2  # ante + 1:1 win
                total_payout += raise_cost  # raise returned
                result_lines.append(f"🔻 Dealer doesn't qualify ({d_display})")
                result_lines.append(f"Ante wins **1:1** (+{self.ante:,}), Raise pushed.")
                outcome = "win_no_qualify"
            elif p_score > d_score:
                # Win: ante 1:1, raise pays based on hand strength
                total_payout += self.ante * 2  # ante + 1:1
                raise_mult = CARIBBEAN_STUD_RAISE_PAYTABLE.get(p_name, 1)
                raise_win = raise_cost * raise_mult
                total_payout += raise_win + raise_cost
                result_lines.append(f"🏆 **WIN!** {p_display} beats {d_display}!")
                result_lines.append(f"Raise pays **{raise_mult}:1** (+{raise_win:,})")
                outcome = f"win_{p_name}"
            elif p_score < d_score:
                result_lines.append(f"📉 **LOSS.** Dealer's {d_display} beats your {p_display}.")
                outcome = f"loss_{d_name}"
            else:
                total_payout += self.ante + raise_cost  # push
                result_lines.append(f"🤝 **PUSH!**")
                outcome = "push"

            # Progressive: check if player's hand qualifies
            prog_payout = 0
            if p_name in CARIBBEAN_STUD_PROGRESSIVE_PAYTABLE:
                prog_val = CARIBBEAN_STUD_PROGRESSIVE_PAYTABLE[p_name]
                if isinstance(prog_val, float):
                    prog_payout = int(self.progressive_pool * prog_val)
                else:
                    prog_payout = prog_val
                result_lines.append(f"🎰 **Progressive:** {p_display} — **+{prog_payout:,}**!")
                total_payout += prog_payout

        total_wagered = self.ante + (raise_cost if not folded else 0)
        if total_payout > 0:
            net = total_payout - total_wagered
            effective_payout = self.leaderboard_cog._apply_multiplier(total_payout, multiplier) if net > 0 else total_payout
            add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, effective_payout)
            new_balance = add_result['new_balance']
        else:
            effective_payout = 0
            bal = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, 0)
            new_balance = bal['new_balance']

        won = effective_payout > total_wagered
        await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "caribbeanstud", won)

        amount_delta = effective_payout - total_wagered if total_payout > 0 else -(self.ante if folded else total_wagered)
        audit_result = await self.leaderboard_cog._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
            game_key="caribbeanstud",
            amount_delta=amount_delta,
            balance_before=self.deduct_result['previous_balance'],
            balance_after=new_balance,
            outcome=outcome,
        )

        embed = discord.Embed(title="🏝️ Caribbean Stud Poker")
        embed.add_field(name="Your Hand", value=f"{format_hand(self.player_hand)}\n**{p_display}**", inline=True)
        embed.add_field(name="Dealer's Hand", value=f"{format_hand(self.dealer_hand)}\n**{d_display}**", inline=True)
        embed.add_field(name="Result", value="\n".join(result_lines) + f"\n💰 **Wallet:** {new_balance:,}", inline=False)
        embed.colour = discord.Colour.green() if amount_delta > 0 else (discord.Colour.gold() if amount_delta == 0 else discord.Colour.red())
        if amount_delta > 0:
            self.leaderboard_cog._append_penalty_notice(embed, multiplier, penalties)
        self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])

        casino = self.ctx.bot.get_cog('Casino') if hasattr(self.ctx, 'bot') else None
        if casino:
            await casino._post_game(self.ctx, "caribbeanstud", amount_delta, embed)

        if interaction:
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        elif self.message:
            await self.message.edit(embed=embed, view=self)
        self.stop()

    async def on_timeout(self):
        async with self._lock:
            if not self._game_over:
                await self._resolve(None, folded=True, raise_cost=0)


# ── Let It Ride View ────────────────────────────────────────────────────

class LetItRideView(discord.ui.View):
    """Let It Ride: 3 equal bets, 3 player cards + 2 community. Pull back or let ride twice."""
    def __init__(self, leaderboard_cog, ctx, unit_bet: int, deck: list,
                 player_cards: list, community: list, deduct_result: dict):
        super().__init__(timeout=LET_IT_RIDE_TIMEOUT)
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.unit_bet = unit_bet
        self.deck = deck
        self.player_cards = player_cards  # 3 cards
        self.community = community  # 2 cards (hidden initially)
        self.deduct_result = deduct_result
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()
        self._phase = 1  # 1 = before 4th card, 2 = before 5th card
        self._bets_riding = 3  # how many unit bets still in play

    @discord.ui.button(label="Let It Ride", style=discord.ButtonStyle.success)
    async def ride_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Not your game!"), ephemeral=True)
        async with self._lock:
            if self._game_over:
                return
            await self._advance_phase(interaction, pull_back=False)

    @discord.ui.button(label="Pull Back", style=discord.ButtonStyle.danger)
    async def pull_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Not your game!"), ephemeral=True)
        async with self._lock:
            if self._game_over:
                return
            await self._advance_phase(interaction, pull_back=True)

    async def _advance_phase(self, interaction, pull_back: bool):
        if pull_back:
            # Refund one unit bet
            await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, self.unit_bet)
            self._bets_riding -= 1

        if self._phase == 1:
            self._phase = 2
            # Reveal 4th card (first community)
            embed = self._build_embed(reveal_community=1)
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        else:
            # Phase 2 done — reveal 5th card and resolve
            await self._resolve(interaction)

    async def _resolve(self, interaction):
        self._game_over = True
        for child in self.children:
            child.disabled = True

        full_hand = self.player_cards + self.community
        hand_name, hand_score = evaluate_holdem_hand(full_hand)
        display = HOLDEM_HAND_DISPLAY.get(hand_name, hand_name.replace('_', ' ').title())

        multiplier, penalties = await self.leaderboard_cog._get_winnings_multiplier(self.ctx.author.id)
        payout_mult = LET_IT_RIDE_PAYTABLE.get(hand_name, 0)

        total_wagered = self.unit_bet * 3  # original cost
        bets_in_play = self._bets_riding

        if payout_mult > 0:
            raw_payout = self.unit_bet * bets_in_play * payout_mult + self.unit_bet * bets_in_play
            effective_payout = self.leaderboard_cog._apply_multiplier(raw_payout, multiplier)
            add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, effective_payout)
            new_balance = add_result['new_balance']
            net_profit = effective_payout - total_wagered + (self.unit_bet * (3 - bets_in_play))  # account for pulled back bets
            result_text = f"🎉 **{display}!** Pays **{payout_mult}:1** on {bets_in_play} bet(s)!\n+**{effective_payout:,}** Bucks"
            outcome = f"win_{hand_name}_{bets_in_play}bets"
            won = True
        else:
            new_balance = self.deduct_result['new_balance'] + self.unit_bet * (3 - bets_in_play)  # pulled back bets
            net_profit = -(self.unit_bet * bets_in_play)
            result_text = f"📉 **{display}.** No qualifying hand."
            outcome = f"loss_{hand_name}_{bets_in_play}bets"
            won = False

        await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "letitride", won)

        # amount_delta relative to original total_wagered
        amount_delta = net_profit
        bal = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, 0)
        new_balance = bal['new_balance']

        audit_result = await self.leaderboard_cog._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
            game_key="letitride",
            amount_delta=amount_delta,
            balance_before=self.deduct_result['previous_balance'],
            balance_after=new_balance,
            outcome=outcome,
        )

        embed = discord.Embed(title="🎰 Let It Ride — Result!")
        embed.add_field(name="Your Cards", value=format_hand(self.player_cards), inline=True)
        embed.add_field(name="Community", value=format_hand(self.community), inline=True)
        embed.add_field(name="Final Hand", value=f"**{display}**", inline=True)
        embed.add_field(name="Result", value=f"{result_text}\n💰 **Wallet:** {new_balance:,}", inline=False)
        embed.colour = discord.Colour.green() if won else discord.Colour.red()
        if won:
            self.leaderboard_cog._append_penalty_notice(embed, multiplier, penalties)
        self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])

        casino = self.ctx.bot.get_cog('Casino') if hasattr(self.ctx, 'bot') else None
        if casino:
            await casino._post_game(self.ctx, "letitride", amount_delta, embed)

        if interaction:
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        elif self.message:
            await self.message.edit(embed=embed, view=self)
        self.stop()

    def _build_embed(self, reveal_community: int = 0) -> discord.Embed:
        embed = discord.Embed(title="🎰 Let It Ride", colour=discord.Colour.blurple())
        embed.add_field(name="Your Cards", value=format_hand(self.player_cards), inline=True)
        comm_display = []
        for i, c in enumerate(self.community):
            if i < reveal_community:
                comm_display.append(f"{c['rank']}{c['suit']}")
            else:
                comm_display.append("🎴")
        embed.add_field(name="Community", value=" ".join(comm_display), inline=True)
        phase_text = f"Phase {self._phase}/2 — {self._bets_riding} bet(s) riding ({self.unit_bet * self._bets_riding:,} Bucks)"
        embed.set_footer(text=phase_text)
        return embed

    async def on_timeout(self):
        async with self._lock:
            if not self._game_over:
                await self._resolve(None)


# ── Table Games Cog ─────────────────────────────────────────────────────

class TableGames(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._rng = create_rng()
        self._caribbean_progressive: float = CARIBBEAN_STUD_PROGRESSIVE_SEED

    @property
    def lb(self):
        return self.bot.get_cog('Leaderboard')

    @commands.Cog.listener()
    async def on_ready(self):
        if self.bot.get_cog('Leaderboard') is None:
            logger.error("TableGames requires Leaderboard cog.")

    # ── Three Card Poker ────────────────────────────────────────────────

    @commands.command(name='threecardpoker', aliases=['tcp', '3cp'])
    async def threecardpoker(self, ctx, ante: int | None = None, pair_plus: int | None = None):
        """Three Card Poker — play or fold against the dealer with an optional Pair Plus side bet."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "threecardpoker"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if ante is None or str(ante).lower() == 'help':
            embed = discord.Embed(title="🃏 Three Card Poker", colour=discord.Colour.blurple())
            embed.description = (
                "**Usage:** `!tcp <ante> [pair_plus]`\n\n"
                "You and the dealer each get 3 cards. Choose **Play** (costs 1× ante) or **Fold**.\n"
                "Dealer needs **Queen-high+** to qualify.\n\n"
                "**Ante Bonus** (on Play wins):\n"
                + "\n".join(f"  {THREE_CARD_POKER_HAND_DISPLAY[k]}: **{v}:1**" for k, v in THREE_CARD_POKER_ANTE_BONUS.items())
                + "\n\n**Pair Plus** (independent side bet):\n"
                + "\n".join(f"  {THREE_CARD_POKER_HAND_DISPLAY[k]}: **{v}:1**" for k, v in THREE_CARD_POKER_PAIR_PLUS.items())
            )
            return await lb._send_response(ctx, embed=embed)

        if ante <= 0:
            return await lb._send_response(ctx, "❌ Ante must be at least 1!")
        pp = pair_plus or 0
        if pp < 0:
            return await lb._send_response(ctx, "❌ Pair Plus bet must be positive!")

        total_deduct = ante + pp
        deduct_result = await lb.server_leaderboard.modify_currency(ctx.author.id, -total_deduct)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{total_deduct:,}** Bot Bucks!")

        deck = _make_deck(self._rng)
        player_hand = [deck.pop() for _ in range(3)]
        dealer_hand = [deck.pop() for _ in range(3)]

        view = ThreeCardPokerView(lb, ctx, ante, pp, deck, player_hand, dealer_hand, deduct_result)

        embed = discord.Embed(title="🃏 Three Card Poker", colour=discord.Colour.blurple())
        p_name, _ = evaluate_three_card_hand(player_hand)
        embed.add_field(name="Your Hand", value=f"{format_hand(player_hand)}\n**{THREE_CARD_POKER_HAND_DISPLAY.get(p_name, p_name)}**", inline=True)
        embed.add_field(name="Dealer's Hand", value="🎴 🎴 🎴", inline=True)
        footer = f"Ante: {ante:,}"
        if pp:
            footer += f" | Pair Plus: {pp:,}"
        embed.set_footer(text=footer + " | Play (1× ante) or Fold?")

        msg = await lb._send_response(ctx, embed=embed, view=view)
        view.message = msg

    # ── Caribbean Stud ──────────────────────────────────────────────────

    @commands.command(name='caribbeanstud', aliases=['csp', 'caribbean'])
    async def caribbeanstud(self, ctx, ante: int | None = None):
        """Caribbean Stud Poker — raise or fold against the dealer. Progressive jackpot!"""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "caribbeanstud"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if ante is None or str(ante).lower() == 'help':
            embed = discord.Embed(title="🏝️ Caribbean Stud Poker", colour=discord.Colour.teal())
            embed.description = (
                "**Usage:** `!csp <ante>`\n\n"
                "5-card poker vs dealer. Dealer shows 1 card. Choose **Raise** (2× ante) or **Fold**.\n"
                "Dealer needs **AK-high+** to qualify.\n\n"
                "**Raise Paytable:**\n"
                + "\n".join(f"  {k.replace('_', ' ').title()}: **{v}:1**" for k, v in CARIBBEAN_STUD_RAISE_PAYTABLE.items())
                + f"\n\n🎰 **Progressive Jackpot:** {int(self._caribbean_progressive):,} Bucks"
            )
            return await lb._send_response(ctx, embed=embed)

        if ante <= 0:
            return await lb._send_response(ctx, "❌ Ante must be at least 1!")

        deduct_result = await lb.server_leaderboard.modify_currency(ctx.author.id, -ante)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{ante:,}** Bot Bucks!")

        self._caribbean_progressive += ante * CARIBBEAN_STUD_PROGRESSIVE_CONTRIBUTION

        deck = _make_deck(self._rng)
        player_hand = [deck.pop() for _ in range(5)]
        dealer_hand = [deck.pop() for _ in range(5)]

        view = CaribbeanStudView(lb, ctx, ante, deck, player_hand, dealer_hand, deduct_result, self._caribbean_progressive)

        p_name, _ = evaluate_holdem_hand(player_hand)
        p_display = HOLDEM_HAND_DISPLAY.get(p_name, p_name.replace('_', ' ').title())

        embed = discord.Embed(title="🏝️ Caribbean Stud Poker", colour=discord.Colour.teal())
        embed.add_field(name="Your Hand", value=f"{format_hand(player_hand)}\n**{p_display}**", inline=True)
        embed.add_field(name="Dealer Shows", value=f"{dealer_hand[0]['rank']}{dealer_hand[0]['suit']} 🎴 🎴 🎴 🎴", inline=True)
        embed.set_footer(text=f"Ante: {ante:,} | Raise ({CARIBBEAN_STUD_RAISE_MULT}× ante = {ante * CARIBBEAN_STUD_RAISE_MULT:,}) or Fold?")

        msg = await lb._send_response(ctx, embed=embed, view=view)
        view.message = msg

    # ── Let It Ride ─────────────────────────────────────────────────────

    @commands.command(name='letitride', aliases=['lir'])
    async def letitride(self, ctx, bet: int | None = None):
        """Let It Ride — place 3 equal bets, pull back or let ride as community cards reveal."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "letitride"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if bet is None or str(bet).lower() == 'help':
            embed = discord.Embed(title="🎰 Let It Ride", colour=discord.Colour.purple())
            paytable_str = "\n".join(
                f"  {HOLDEM_HAND_DISPLAY.get(k, k.replace('_', ' ').title())}: **{v}:1**"
                for k, v in LET_IT_RIDE_PAYTABLE.items()
            )
            embed.description = (
                "**Usage:** `!lir <bet>`\n\n"
                "Place 3 equal bets. Get 3 cards + 2 hidden community cards.\n"
                "Before each community card reveals, choose **Let It Ride** or **Pull Back** a bet.\n\n"
                f"**Paytable** (pays on each remaining bet):\n{paytable_str}"
            )
            return await lb._send_response(ctx, embed=embed)

        if bet <= 0:
            return await lb._send_response(ctx, "❌ Bet must be at least 1!")

        total_cost = bet * 3
        deduct_result = await lb.server_leaderboard.modify_currency(ctx.author.id, -total_cost)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You need **{total_cost:,}** Bucks for 3 spots!")

        deck = _make_deck(self._rng)
        player_cards = [deck.pop() for _ in range(3)]
        community = [deck.pop() for _ in range(2)]

        view = LetItRideView(lb, ctx, bet, deck, player_cards, community, deduct_result)
        embed = view._build_embed(reveal_community=0)

        msg = await lb._send_response(ctx, embed=embed, view=view)
        view.message = msg


async def setup(bot):
    await bot.add_cog(TableGames(bot))
