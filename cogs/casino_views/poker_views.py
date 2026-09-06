import asyncio

import discord

from utils.constants import VIEW_TIMEOUT_SHORT
from utils.embed_helpers import BIG_WIN_MESSAGE, BIG_WIN_THRESHOLD, build_status_embed
from utils.interaction_helpers import safe_edit_interaction_message, safe_send_interaction_message
from utils.ServerLeaderboard import (
    VIDEOPOKER_BONUS_DISPLAY,
    VIDEOPOKER_BONUS_PAYTABLE,
    VIDEOPOKER_DEUCES_WILD_DISPLAY,
    VIDEOPOKER_DEUCES_WILD_PAYTABLE,
    VIDEOPOKER_HAND_DISPLAY,
    VIDEOPOKER_MAX_DOUBLES,
    VIDEOPOKER_PAYTABLE,
    VIDEOPOKER_TIPS_PAYOUT_MULTIPLIER,
    PAIGOW_TIMEOUT,
    PAIGOW_COMMISSION,
)
from utils.casino_logic.poker_hands import (
    evaluate_bonus_poker_hand,
    evaluate_deuces_wild_hand,
    evaluate_video_poker_hand,
    evaluate_holdem_hand,
    evaluate_paigow_low,
    set_paigow_house_way,
)


class VideoPokerView(discord.ui.View):
    VARIANTS = {
        "jacks": {
            "title": "Jacks or Better",
            "paytable": VIDEOPOKER_PAYTABLE,
            "display": VIDEOPOKER_HAND_DISPLAY,
            "evaluator": "jacks",
        },
        "deuces": {
            "title": "Deuces Wild",
            "paytable": VIDEOPOKER_DEUCES_WILD_PAYTABLE,
            "display": VIDEOPOKER_DEUCES_WILD_DISPLAY,
            "evaluator": "deuces",
        },
        "bonus": {
            "title": "Bonus Poker",
            "paytable": VIDEOPOKER_BONUS_PAYTABLE,
            "display": VIDEOPOKER_BONUS_DISPLAY,
            "evaluator": "bonus",
        },
    }

    def __init__(self, leaderboard_cog, ctx, bet: int, deck: list, hand: list, deduct_result: dict, variant: str = "jacks", *, rng=None, show_tips: bool = False):
        super().__init__(timeout=VIEW_TIMEOUT_SHORT)
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.bet = bet
        self.deck = deck
        self.hand = hand
        self.deduct_result = deduct_result
        self.held = [False, False, False, False, False]
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()
        self.variant = variant
        self._var = self.VARIANTS[variant]
        self._rng = rng
        self.show_tips = show_tips
        # Rolling ephemeral strategy tip (xh-style). Populated on first push;
        # edited in place as the hand progresses so stale tips don't pile up.
        self._tip_message: "discord.WebhookMessage | None" = None
        # Double-or-Nothing state
        self._double_phase = False
        self._double_payout = 0
        self._double_count = 0
        self._double_cards: list[dict] = []  # 5 cards for double phase
        # Preserved snapshot of the main-hand result, so it stays visible on
        # the screen throughout the double-or-nothing phase and the final
        # resolution embed. Populated in _end_game before _setup_double_phase.
        self._main_hand_snapshot: dict | None = None

        self.card_buttons = []
        for i, card in enumerate(hand):
            btn = discord.ui.Button(
                label=f"{card['rank']}{card['suit']}",
                style=discord.ButtonStyle.secondary,
                custom_id=f"vp_card_{i}",
                row=0,
            )
            btn.callback = self._make_card_callback(i)
            self.card_buttons.append(btn)
            self.add_item(btn)

        draw_btn = discord.ui.Button(
            label="Draw",
            style=discord.ButtonStyle.primary,
            custom_id="vp_draw",
            row=1,
        )
        draw_btn.callback = self._draw_callback
        self.add_item(draw_btn)

    def _make_card_callback(self, index: int):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ This isn't your hand!"),
                    ephemeral=True,
                )
            async with self._lock:
                if self._game_over:
                    return
                self.held[index] = not self.held[index]
                self._update_card_buttons()
                embed = self._build_deal_embed()
                await safe_edit_interaction_message(interaction, embed=embed, view=self)
            # Push (or refresh) the ephemeral strategy tip using this
            # interaction's webhook. Done outside the lock so it can't stall
            # other button clicks on a Discord round-trip.
            if self.show_tips and self._tip_message is None:
                await self._push_tip(interaction)
        return callback

    def _update_card_buttons(self):
        for i, btn in enumerate(self.card_buttons):
            card = self.hand[i]
            if self.held[i]:
                btn.label = f"HOLD {card['rank']}{card['suit']}"
                btn.style = discord.ButtonStyle.success
            else:
                btn.label = f"{card['rank']}{card['suit']}"
                btn.style = discord.ButtonStyle.secondary

    async def _draw_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your hand!"),
                ephemeral=True,
            )
        # If the player presses Draw without ever clicking a card first, this
        # is our last chance to show the deal-phase tip. Push it before we
        # flip the game-over flag so _push_tip will still fire.
        if self.show_tips and self._tip_message is None:
            await self._push_tip(interaction)

        async with self._lock:
            if self._game_over:
                return
            self._game_over = True
            for child in self.children:
                child.disabled = True

        for i in range(5):
            if not self.held[i]:
                self.hand[i] = self.deck.pop()

        if self._var["evaluator"] == "deuces":
            hand_rank = evaluate_deuces_wild_hand(self.hand)
        elif self._var["evaluator"] == "bonus":
            hand_rank = evaluate_bonus_poker_hand(self.hand)
        else:
            hand_rank = evaluate_video_poker_hand(self.hand)
        await self._dismiss_tip()
        await self._end_game(interaction, hand_rank)

    # Tiny one-line definitions for each paytable hand. Only shown when the
    # `-t` tip flag is on so newcomers know what "full house" means without
    # cluttering the default embed.
    _HAND_DEFS = {
        "royal_flush":        "10-J-Q-K-A, all one suit",
        "straight_flush":     "five in a row, all one suit",
        "four_of_a_kind":     "four cards of the same rank",
        "full_house":         "three of a kind + a pair",
        "flush":              "five cards of the same suit",
        "straight":           "five in a row, mixed suits",
        "three_of_a_kind":    "three cards of the same rank",
        "two_pair":           "two different pairs",
        "jacks_or_better":    "pair of J, Q, K, or A",
        # Deuces Wild specifics
        "natural_royal_flush": "10-J-Q-K-A, one suit, no deuces",
        "wild_royal_flush":    "royal flush using at least one deuce",
        "four_deuces":         "all four 2s (wild cards)",
        "five_of_a_kind":      "four matching ranks + a wild deuce",
        # Bonus Poker specifics
        "four_aces":  "four aces — jackpot quad",
        "four_2_3_4": "four 2s, 3s, or 4s — bonus quad",
    }

    def _build_deal_embed(self) -> discord.Embed:
        cards_display = []
        for i, card in enumerate(self.hand):
            label = f"**[{card['rank']}{card['suit']}]**" if self.held[i] else f"{card['rank']}{card['suit']}"
            cards_display.append(label)
        embed = discord.Embed(title=f"🃏 Video Poker — {self._var['title']}", colour=discord.Colour.blurple())
        embed.add_field(name="Your Hand", value=" ".join(cards_display), inline=False)

        paytable_lines = []
        for k, v in self._var['paytable'].items():
            name = self._var['display'][k]
            if self.show_tips:
                defn = self._HAND_DEFS.get(k, "")
                suffix = f" — *{defn}*" if defn else ""
                paytable_lines.append(f"{name}: **{v}x**{suffix}")
            else:
                paytable_lines.append(f"{name}: **{v}x**")
        embed.add_field(name="Paytable", value="\n".join(paytable_lines), inline=False)

        footer = f"Bet: {self.bet:,} Bucks · Toggle cards to HOLD, then press Draw"
        if self.show_tips:
            tips_pct = int(VIDEOPOKER_TIPS_PAYOUT_MULTIPLIER * 100)
            footer += f" · 💡 Tips on ({tips_pct}% profit payout)"
        embed.set_footer(text=footer)
        return embed

    def _build_tip_embed(self) -> discord.Embed:
        """Build the ephemeral strategy-tip embed for the deal phase."""
        label, detail = self._strategy_tip()
        tips_pct = int(VIDEOPOKER_TIPS_PAYOUT_MULTIPLIER * 100)
        reduction_pct = 100 - tips_pct
        embed = discord.Embed(
            title="💡 Video Poker Strategy Tip",
            description=f"**{label}**\n{detail}",
            colour=discord.Colour.blurple(),
        )
        embed.add_field(
            name="Payout Trade-off",
            value=(
                f"With `-t` on, winning profit is paid at **{tips_pct}%** "
                f"(−{reduction_pct}%). Losing hands and pushes are unaffected."
            ),
            inline=False,
        )
        embed.set_footer(text="Simplified Jacks-or-Better chart · This nudge isn't guaranteed optimal play")
        return embed

    def _build_tip_gameover_embed(self) -> discord.Embed:
        """Embed shown in place of the strategy tip once the hand resolves."""
        embed = discord.Embed(
            title="💡 Video Poker Tip",
            description="Hand is over — good luck on the next one!",
            colour=discord.Colour.light_grey(),
        )
        return embed

    async def _push_tip(self, interaction: "discord.Interaction | None") -> None:
        """Push (or refresh) the rolling ephemeral strategy tip.

        Mirrors the xtreme_holdem `_tip_messages` pattern: the first call
        creates an ephemeral followup and stashes its WebhookMessage; later
        calls edit that message in place so old tip content is replaced
        rather than piling up in the user's ephemeral tray.
        """
        if not self.show_tips or self._game_over:
            return
        if interaction is None:
            return
        try:
            tip_embed = self._build_tip_embed()
        except Exception:
            import logging
            logging.getLogger(__name__).exception("VP tip build failed")
            return

        existing = self._tip_message
        try:
            if existing is not None:
                try:
                    await existing.edit(embed=tip_embed)
                    return
                except (discord.NotFound, discord.HTTPException):
                    self._tip_message = None
            sent = await interaction.followup.send(embed=tip_embed, ephemeral=True)
            if sent is not None:
                self._tip_message = sent
        except discord.HTTPException:
            import logging
            logging.getLogger(__name__).exception("VP tip followup failed")

    async def _dismiss_tip(self) -> None:
        """Swap the rolling tip for a 'hand over' note when the game ends."""
        if not self.show_tips:
            return
        existing = self._tip_message
        if existing is None:
            return
        try:
            await existing.edit(embed=self._build_tip_gameover_embed())
        except (discord.NotFound, discord.HTTPException):
            pass
        self._tip_message = None

    # ------------------------------------------------------------------
    # Strategy tips (for the -t flag)
    # ------------------------------------------------------------------
    _RANK_VAL = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, '8': 8,
                 '9': 9, '10': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}

    def _strategy_tip(self) -> tuple[str, str]:
        """Return (label, detail) for the recommended hold on the dealt hand.

        Implements a simplified subset of the standard Jacks-or-Better
        strategy chart. Deuces Wild and Bonus Poker share the same logic plus
        a variant-specific prelude — the simplification is deliberate so the
        tip is a useful nudge without claiming to be optimal play.
        """
        hand = self.hand
        variant = self.variant

        def label(card: dict) -> str:
            return f"{card['rank']}{card['suit']}"

        def labels(cards: list[dict]) -> str:
            return ", ".join(label(c) for c in cards)

        # Deuces Wild: deuces are always held, full stop.
        if variant == "deuces":
            deuces = [c for c in hand if c['rank'] == '2']
            if len(deuces) >= 4:
                return ("Hold the four deuces", f"Guaranteed four-of-a-kind — discard the fifth card.")
            if len(deuces) >= 1:
                # Fall through to general logic but note the deuces are wild
                prelude_held = f"Hold the deuce{'s' if len(deuces) > 1 else ''} ({labels(deuces)}) — they're wild. Then: "
            else:
                prelude_held = ""
        else:
            prelude_held = ""

        values = [self._RANK_VAL[c['rank']] for c in hand]
        suits = [c['suit'] for c in hand]
        from collections import Counter
        rank_counts = Counter(values)
        suit_counts = Counter(suits)

        sorted_vals = sorted(values)
        is_flush = len(set(suits)) == 1
        is_straight = (sorted_vals[-1] - sorted_vals[0] == 4 and len(set(sorted_vals)) == 5) \
                      or sorted_vals == [2, 3, 4, 5, 14]

        # 1. Made pat hands — hold all five
        if is_flush and is_straight:
            if sorted_vals == [10, 11, 12, 13, 14]:
                return ("Hold all five", f"{prelude_held}You have a **ROYAL FLUSH** — stand pat!")
            return ("Hold all five", f"{prelude_held}You have a **straight flush** — stand pat!")
        counts_desc = sorted(rank_counts.values(), reverse=True)
        if counts_desc == [4, 1]:
            quad_rank = next(r for r, c in rank_counts.items() if c == 4)
            quad_cards = [c for c in hand if self._RANK_VAL[c['rank']] == quad_rank]
            return ("Hold the four of a kind", f"{prelude_held}Discard the kicker — no way to improve.")
        if counts_desc == [3, 2]:
            return ("Hold all five", f"{prelude_held}You have a **full house** — stand pat!")
        if is_flush:
            return ("Hold all five", f"{prelude_held}You have a **flush** — stand pat!")
        if is_straight:
            return ("Hold all five", f"{prelude_held}You have a **straight** — stand pat!")

        # 2. Four to a royal flush (10-J-Q-K-A of one suit, missing one)
        for suit in set(suits):
            suited = [c for c in hand if c['suit'] == suit and self._RANK_VAL[c['rank']] >= 10]
            if len(suited) == 4:
                return ("Hold four to the royal", f"{prelude_held}Hold {labels(suited)} and draw for the Royal Flush.")

        # 3. Three of a kind
        if counts_desc[:1] == [3]:
            trip_rank = next(r for r, c in rank_counts.items() if c == 3)
            trips = [c for c in hand if self._RANK_VAL[c['rank']] == trip_rank]
            return ("Hold the three of a kind", f"{prelude_held}Hold {labels(trips)} and draw two for a full house or quads.")

        # 4. Four to a straight flush (4 suited cards in sequence, gap of 0 or 1)
        for suit in set(suits):
            suited = [c for c in hand if c['suit'] == suit]
            if len(suited) == 4:
                suited_vals = sorted(self._RANK_VAL[c['rank']] for c in suited)
                span = suited_vals[-1] - suited_vals[0]
                if span <= 4:
                    return ("Hold four to the straight flush", f"{prelude_held}Hold {labels(suited)} — strong straight-flush draw.")

        # 5. Two pair
        if counts_desc == [2, 2, 1]:
            pair_ranks = [r for r, c in rank_counts.items() if c == 2]
            pairs = [c for c in hand if self._RANK_VAL[c['rank']] in pair_ranks]
            return ("Hold both pairs", f"{prelude_held}Hold {labels(pairs)} and draw one — full-house shot.")

        # 6. High pair (Jacks or better)
        if counts_desc[:1] == [2]:
            pair_rank = next(r for r, c in rank_counts.items() if c == 2)
            pair_cards = [c for c in hand if self._RANK_VAL[c['rank']] == pair_rank]
            if pair_rank >= 11:
                return ("Hold the high pair", f"{prelude_held}Hold {labels(pair_cards)} — already a paying hand.")

        # 7. Four to a flush
        for suit, cnt in suit_counts.items():
            if cnt == 4:
                four_flush = [c for c in hand if c['suit'] == suit]
                return ("Hold four to the flush", f"{prelude_held}Hold {labels(four_flush)} — nine outs for the flush.")

        # 8. Three to a royal flush
        for suit in set(suits):
            suited_high = [c for c in hand if c['suit'] == suit and self._RANK_VAL[c['rank']] >= 10]
            if len(suited_high) == 3:
                return ("Hold three to the royal", f"{prelude_held}Hold {labels(suited_high)} and chase the Royal.")

        # 9. Four to an open-ended straight
        if counts_desc[:1] == [1]:
            uniq = sorted(set(values))
            for i in range(len(uniq) - 3):
                window = uniq[i:i + 4]
                if window[-1] - window[0] == 3:  # open-ended
                    straight_cards = [next(c for c in hand if self._RANK_VAL[c['rank']] == v) for v in window]
                    return ("Hold four to the straight", f"{prelude_held}Hold {labels(straight_cards)} — open-ended straight draw.")

        # 10. Low pair
        if counts_desc[:1] == [2]:
            pair_rank = next(r for r, c in rank_counts.items() if c == 2)
            pair_cards = [c for c in hand if self._RANK_VAL[c['rank']] == pair_rank]
            return ("Hold the low pair", f"{prelude_held}Hold {labels(pair_cards)} — best shot is drawing to trips.")

        # 11. Two/three suited high cards (J+)
        for suit in set(suits):
            suited_high = [c for c in hand if c['suit'] == suit and self._RANK_VAL[c['rank']] >= 11]
            if len(suited_high) >= 2:
                return ("Hold suited high cards", f"{prelude_held}Hold {labels(suited_high)} — royal/flush draw.")

        # 12. Any high cards (J+), up to three of them
        high_cards = [c for c in hand if self._RANK_VAL[c['rank']] >= 11]
        if high_cards:
            # Standard strategy: keep at most 3 unsuited high cards (prefer JQ over KA unsuited for royal odds,
            # but we keep it simple and just hold them all up to 3)
            kept = high_cards[:3]
            return (f"Hold {len(kept)} high card{'s' if len(kept) > 1 else ''}", f"{prelude_held}Hold {labels(kept)} — draw for a high pair or better.")

        # 13. Nothing worth holding
        return ("Discard everything", f"{prelude_held}No paying draws — discard all five and take a fresh hand.")

    def _rank_value(self, rank: str) -> int:
        """Numeric rank for double-or-nothing comparison. Ace is highest."""
        order = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, '8': 8,
                 '9': 9, '10': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}
        return order.get(rank, 0)

    def _setup_double_phase(self, payout: int):
        """Set up the double-or-nothing phase with fresh cards."""
        self._double_phase = True
        self._double_payout = payout
        # Fresh mini-deck for double phase
        suits = ['♠️', '♥️', '♣️', '♦️']
        ranks = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
        double_deck = [{'rank': r, 'suit': s} for s in suits for r in ranks]
        if self._rng:
            self._rng.shuffle(double_deck)
        else:
            import random
            random.shuffle(double_deck)
        self._double_cards = [double_deck.pop() for _ in range(5)]
        # Clear all existing items and add double phase buttons
        self.clear_items()
        # Dealer card (index 0) is shown face-up; player picks from indices 1-4
        for i in range(1, 5):
            btn = discord.ui.Button(
                label=f"Card {i}",
                style=discord.ButtonStyle.secondary,
                custom_id=f"vp_double_{i}",
                row=0,
            )
            btn.callback = self._make_double_pick_callback(i)
            self.add_item(btn)
        collect_btn = discord.ui.Button(
            label=f"Collect ({payout:,})",
            style=discord.ButtonStyle.success,
            custom_id="vp_collect",
            row=1,
        )
        collect_btn.callback = self._collect_callback
        self.add_item(collect_btn)

    def _add_main_hand_header(self, embed: discord.Embed) -> None:
        """Prepend the preserved main-hand snapshot to a double-phase embed
        so the original video poker results stay visible."""
        snap = self._main_hand_snapshot
        if not snap:
            return
        embed.add_field(
            name="🃏 Main Hand",
            value=(
                f"{snap['cards']}\n"
                f"**{snap['hand_name']}** — Won **{snap['winnings']:,}** Bucks!"
            ),
            inline=False,
        )

    def _build_double_embed(self) -> discord.Embed:
        dealer_card = self._double_cards[0]
        title = f"🃏 Video Poker — Double or Nothing"
        if VIDEOPOKER_MAX_DOUBLES > 1:
            title += f" (#{self._double_count + 1}/{VIDEOPOKER_MAX_DOUBLES})"
        embed = discord.Embed(title=title, colour=discord.Colour.blurple())
        self._add_main_hand_header(embed)
        embed.add_field(
            name="Dealer's Card",
            value=f"**{dealer_card['rank']}{dealer_card['suit']}**",
            inline=True,
        )
        embed.add_field(
            name="Pick a Card",
            value="🎴 🎴 🎴 🎴",
            inline=True,
        )
        embed.set_footer(text=f"Current payout: {self._double_payout:,} Bucks · Pick a card higher than the dealer's to double!")
        return embed

    def _make_double_pick_callback(self, index: int):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ This isn't your hand!"),
                    ephemeral=True,
                )
            async with self._lock:
                if self._game_over:
                    return
                dealer_card = self._double_cards[0]
                player_card = self._double_cards[index]
                dealer_val = self._rank_value(dealer_card['rank'])
                player_val = self._rank_value(player_card['rank'])

                self._double_count += 1

                if player_val > dealer_val:
                    # Win — credit extra equal to current payout, then double tracking
                    await self.leaderboard_cog.server_leaderboard.modify_currency(
                        self.ctx.author.id, self._double_payout)
                    self._double_payout *= 2
                    if self._double_count < VIDEOPOKER_MAX_DOUBLES:
                        self._setup_double_phase(self._double_payout)
                        embed = self._build_double_embed()
                        embed.insert_field_at(1, name="Last Round", value=f"Your **{player_card['rank']}{player_card['suit']}** beat dealer's **{dealer_card['rank']}{dealer_card['suit']}** — doubled to **{self._double_payout:,}**!", inline=False)
                        await safe_edit_interaction_message(interaction, embed=embed, view=self)
                    else:
                        await self._finalize_double(interaction, "win", player_card, dealer_card)
                elif player_val < dealer_val:
                    # Lose — debit everything credited so far
                    await self.leaderboard_cog.server_leaderboard.modify_currency(
                        self.ctx.author.id, -self._double_payout)
                    await self._finalize_double(interaction, "loss", player_card, dealer_card)
                else:
                    # Tie — keep current payout, counts as a round
                    if self._double_count < VIDEOPOKER_MAX_DOUBLES:
                        self._setup_double_phase(self._double_payout)
                        embed = self._build_double_embed()
                        embed.insert_field_at(1, name="Last Round", value=f"**TIE!** Both drew **{player_card['rank']}** — payout stays at **{self._double_payout:,}**.", inline=False)
                        await safe_edit_interaction_message(interaction, embed=embed, view=self)
                    else:
                        await self._finalize_double(interaction, "collect", player_card, dealer_card)
        return callback

    async def _collect_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your hand!"),
                ephemeral=True,
            )
        async with self._lock:
            if self._game_over:
                return
            await self._finalize_double(interaction, "collect", None, None)

    async def _finalize_double(self, interaction, result: str, player_card, dealer_card):
        """Finalize the double-or-nothing phase. Currency already adjusted by caller."""
        self._game_over = True
        for child in self.children:
            child.disabled = True

        bal_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, 0)
        new_balance = bal_result['new_balance']

        if result == "loss":
            amount_delta = -self.bet
            outcome = f"double_loss_{self._double_count}"
            embed = discord.Embed(title="🃏 Video Poker — Double or Nothing", colour=discord.Colour.red())
            self._add_main_hand_header(embed)
            if player_card and dealer_card:
                embed.add_field(name="The Cards", value=f"Dealer: **{dealer_card['rank']}{dealer_card['suit']}** vs Your pick: **{player_card['rank']}{player_card['suit']}**", inline=False)
            embed.add_field(name="Result", value=f"📉 **LOST!** You lost your winnings.\n💰 **Wallet:** {new_balance:,}", inline=False)
        else:
            amount_delta = self._double_payout - self.bet
            outcome = f"double_collect_{self._double_count}"
            embed = discord.Embed(title="🃏 Video Poker — Double or Nothing", colour=discord.Colour.green())
            self._add_main_hand_header(embed)
            if player_card and dealer_card:
                embed.add_field(name="The Cards", value=f"Dealer: **{dealer_card['rank']}{dealer_card['suit']}** vs Your pick: **{player_card['rank']}{player_card['suit']}**", inline=False)
            embed.add_field(name="Result", value=f"🎉 **Collected {self._double_payout:,} Bucks!** (net +{amount_delta:,})\n💰 **Wallet:** {new_balance:,}", inline=False)

        audit_result = await self.leaderboard_cog._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
            game_key="videopoker",
            amount_delta=amount_delta,
            balance_before=self.deduct_result['previous_balance'],
            balance_after=new_balance,
            outcome=outcome,
        )
        self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])

        if interaction:
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        elif self.message:
            await self.message.edit(embed=embed, view=self)
        self.stop()

    async def _end_game(self, interaction: discord.Interaction | None, hand_rank: str):
        multiplier, penalties = await self.leaderboard_cog._get_winnings_multiplier(self.ctx.author.id)
        payout_mult = self._var['paytable'].get(hand_rank, 0)
        hand_name = self._var['display'].get(hand_rank, "No Winning Hand")

        if payout_mult > 0:
            if payout_mult == 1:
                # Push — return exact bet only; no profit. Reserved for future hands
                # where payout_mult=1 is intentional (none exist in current paytables).
                effective_return = self.bet
                net_profit = 0
            else:
                raw_profit = self.bet * (payout_mult - 1)
                # Tip flag trades 25% of winning profit for strategy help.
                # Applied before the standard winnings multiplier so existing
                # penalties (negative social score, spam) stack on top.
                if self.show_tips:
                    raw_profit = int(raw_profit * VIDEOPOKER_TIPS_PAYOUT_MULTIPLIER)
                effective_profit = self.leaderboard_cog._apply_multiplier(raw_profit, multiplier)
                effective_return = self.bet + effective_profit
                net_profit = effective_profit
            add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, effective_return)
            new_balance = add_result['new_balance']
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "videopoker", True)

            # Offer double-or-nothing if there's a profit and RNG is available
            if net_profit > 0 and self._rng is not None:
                # Don't audit yet — will audit after double phase resolves or collect.
                # Disable draw-phase buttons first, then set up double phase.
                for child in self.children:
                    child.disabled = True

                cards_display = " ".join(f"**{c['rank']}{c['suit']}**" for c in self.hand)
                # Snapshot the main-hand result so it persists across every
                # double-phase embed instead of getting replaced.
                self._main_hand_snapshot = {
                    "cards": cards_display,
                    "hand_name": hand_name,
                    "winnings": effective_return,
                }

                # _setup_double_phase sets self._double_phase = True before we
                # reset _game_over. This ordering is critical: on_timeout reads
                # both flags under the lock, so _double_phase must be True before
                # _game_over is False, otherwise a concurrent timeout could
                # treat this as a draw-phase timeout and call _end_game again.
                self._setup_double_phase(effective_return)
                async with self._lock:
                    self._game_over = False  # Re-open for double phase (inside lock)
                double_embed = self._build_double_embed()

                if interaction:
                    await safe_edit_interaction_message(interaction, embed=double_embed, view=self)
                elif self.message:
                    await self.message.edit(embed=double_embed, view=self)
                return  # Don't stop — waiting for double phase

            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="videopoker",
                amount_delta=net_profit,
                balance_before=self.deduct_result['previous_balance'],
                balance_after=new_balance,
                outcome=f"win_{hand_rank}",
            )
            tips_note = ""
            if self.show_tips and net_profit > 0:
                tips_pct = int(VIDEOPOKER_TIPS_PAYOUT_MULTIPLIER * 100)
                tips_note = f"\n💡 Paid at **{tips_pct}%** (tips on)."
            if net_profit > 0 and net_profit >= max(BIG_WIN_THRESHOLD, self.bet):
                colour = discord.Colour.gold()
                result_text = f"{BIG_WIN_MESSAGE}\n\n🎉 **{hand_name}!** You won **{net_profit:,}** Bucks!\n💰 **Wallet:** {new_balance:,}{tips_note}"
            elif net_profit > 0:
                colour = discord.Colour.green()
                result_text = f"🎉 **{hand_name}!** You won **{net_profit:,}** Bucks!\n💰 **Wallet:** {new_balance:,}{tips_note}"
            else:
                colour = discord.Colour.light_grey()
                result_text = f"🔄 **{hand_name}!** You broke even — bet returned.\n💰 **Wallet:** {new_balance:,}"
        else:
            new_balance = self.deduct_result['new_balance']
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "videopoker", False)
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="videopoker",
                amount_delta=-self.bet,
                balance_before=self.deduct_result['previous_balance'],
                balance_after=new_balance,
                outcome=f"loss_{hand_rank}",
            )
            colour = discord.Colour.red()
            result_text = f"📉 **{hand_name}.** You lost your bet.\n💰 **Wallet:** {new_balance:,}"

        cards_display = " ".join(f"**{c['rank']}{c['suit']}**" for c in self.hand)
        embed = discord.Embed(title=f"🃏 Video Poker — {self._var['title']}", colour=colour)
        embed.add_field(name="Final Hand", value=cards_display, inline=False)
        embed.add_field(name="Result", value=result_text, inline=False)
        if payout_mult > 0:
            self.leaderboard_cog._append_penalty_notice(embed, multiplier, penalties)
        self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])

        if interaction:
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        elif self.message:
            await self.message.edit(embed=embed, view=self)
        self.stop()

    async def on_timeout(self):
        async with self._lock:
            if self._game_over:
                return
            self._game_over = True
            for child in self.children:
                child.disabled = True
            # Capture double-phase flag while holding the lock so we see a
            # consistent view of both _game_over and _double_phase together.
            in_double_phase = self._double_phase

        if in_double_phase:
            # Player timed out while the double-or-nothing offer was on screen.
            # Auto-collect: the main-hand winnings were already credited when
            # the double phase was set up, so just record the audit and end.
            await self._finalize_double(None, "collect", None, None)
            return

        # Draw-phase timeout: evaluate the hand with auto-drawn replacements.
        for i in range(5):
            if not self.held[i]:
                self.hand[i] = self.deck.pop()
        if self._var["evaluator"] == "deuces":
            hand_rank = evaluate_deuces_wild_hand(self.hand)
        elif self._var["evaluator"] == "bonus":
            hand_rank = evaluate_bonus_poker_hand(self.hand)
        else:
            hand_rank = evaluate_video_poker_hand(self.hand)
        await self._end_game(None, hand_rank)


# ── Pai Gow Poker ───────────────────────────────────────────────────────

class PaiGowView(discord.ui.View):
    """Pai Gow Poker — select 2 cards for low hand, remaining 5 form high hand."""

    def __init__(self, leaderboard_cog, ctx, bet: int,
                 player_cards: list[dict], dealer_cards: list[dict],
                 deduct_result: dict, *, rng):
        super().__init__(timeout=PAIGOW_TIMEOUT)
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.bet = bet
        self.player_cards = player_cards
        self.dealer_cards = dealer_cards
        self.deduct_result = deduct_result
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()
        self._rng = rng
        self.selected: set[int] = set()  # indices of cards selected for low hand
        self.card_buttons: list[discord.ui.Button] = []

        # Build 7 card buttons (row 0-1)
        for i, card in enumerate(player_cards):
            label = f"{card['rank']}{card['suit']}"
            btn = discord.ui.Button(
                label=label,
                style=discord.ButtonStyle.secondary,
                custom_id=f"paigow_card_{i}",
                row=i // 4,  # 4 per row → row 0 (0-3) and row 1 (4-6)
            )
            btn.callback = self._make_card_callback(i)
            self.card_buttons.append(btn)
            self.add_item(btn)

        # House Way button (row 2)
        hw_btn = discord.ui.Button(
            label="🏠 House Way",
            style=discord.ButtonStyle.primary,
            custom_id="paigow_houseway",
            row=2,
        )
        hw_btn.callback = self._house_way_callback
        self.add_item(hw_btn)

        # Confirm button (row 2)
        self.confirm_btn = discord.ui.Button(
            label="✅ Confirm",
            style=discord.ButtonStyle.success,
            custom_id="paigow_confirm",
            row=2,
            disabled=True,
        )
        self.confirm_btn.callback = self._confirm_callback
        self.add_item(self.confirm_btn)

    def _make_card_callback(self, index: int):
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
                if index in self.selected:
                    self.selected.discard(index)
                    self.card_buttons[index].style = discord.ButtonStyle.secondary
                elif len(self.selected) < 2:
                    self.selected.add(index)
                    self.card_buttons[index].style = discord.ButtonStyle.primary
                else:
                    return  # already have 2 selected

                self.confirm_btn.disabled = len(self.selected) != 2
                embed = self._build_selection_embed()
                await safe_edit_interaction_message(interaction, embed=embed, view=self)
        return callback

    async def _house_way_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your game!"),
                ephemeral=True,
            )
        async with self._lock:
            if self._game_over:
                return
            high, low = set_paigow_house_way(self.player_cards)
            # Find which indices correspond to the low hand
            self.selected.clear()
            for i, card in enumerate(self.player_cards):
                if any(card is c for c in low):
                    self.selected.add(i)

            for i, btn in enumerate(self.card_buttons):
                btn.style = discord.ButtonStyle.primary if i in self.selected else discord.ButtonStyle.secondary

            self.confirm_btn.disabled = len(self.selected) != 2
            embed = self._build_selection_embed()
            await safe_edit_interaction_message(interaction, embed=embed, view=self)

    async def _confirm_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your game!"),
                ephemeral=True,
            )
        async with self._lock:
            if self._game_over or len(self.selected) != 2:
                return

            low_hand = [self.player_cards[i] for i in self.selected]
            high_hand = [self.player_cards[i] for i in range(7) if i not in self.selected]

            # Validate: high hand must outrank low hand
            high_name, high_score = evaluate_holdem_hand(high_hand)
            low_score = evaluate_paigow_low(low_hand)

            low_is_pair = low_score >= 1000
            if low_is_pair:
                if high_name == "high_card":
                    return await safe_send_interaction_message(
                        interaction,
                        embed=build_status_embed("❌ Your high hand must outrank your low hand! A pair in low needs at least a pair in high."),
                        ephemeral=True,
                    )
                if high_name == "pair":
                    # Both are exactly pairs — high pair rank must be >= low pair rank
                    from collections import Counter as _Counter
                    _rank_map = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, '8': 8,
                                 '9': 9, '10': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}
                    high_pair_rank = next(
                        (r for r, cnt in _Counter(_rank_map[c['rank']] for c in high_hand).items() if cnt >= 2), 0
                    )
                    low_pair_rank = low_score - 1000
                    if high_pair_rank < low_pair_rank:
                        return await safe_send_interaction_message(
                            interaction,
                            embed=build_status_embed("❌ Your high hand's pair must be equal or higher rank than your low hand's pair."),
                            ephemeral=True,
                        )

            await self._resolve(interaction, high_hand, low_hand)

    def _build_selection_embed(self) -> discord.Embed:
        from cogs.casino import format_hand, HOLDEM_HAND_DISPLAY
        embed = discord.Embed(title="🀄 Pai Gow Poker", colour=discord.Colour.dark_teal())

        card_strs = []
        for i, c in enumerate(self.player_cards):
            label = f"{c['rank']}{c['suit']}"
            if i in self.selected:
                card_strs.append(f"**[{label}]**")
            else:
                card_strs.append(label)
        embed.add_field(name="Your 7 Cards", value=" ".join(card_strs), inline=False)

        if len(self.selected) == 2:
            low = [self.player_cards[i] for i in self.selected]
            high = [self.player_cards[i] for i in range(7) if i not in self.selected]
            high_name, _ = evaluate_holdem_hand(high)
            embed.add_field(name="High Hand (5)", value=f"{format_hand(high)} — **{HOLDEM_HAND_DISPLAY.get(high_name, high_name)}**", inline=True)
            embed.add_field(name="Low Hand (2)", value=format_hand(low), inline=True)
        else:
            embed.add_field(name="Selection", value=f"Select **{2 - len(self.selected)}** more card(s) for your low hand", inline=False)

        embed.set_footer(text=f"Bet: {self.bet:,} Bucks · Select 2 cards for your low hand, then Confirm")
        return embed

    async def _resolve(self, interaction: discord.Interaction | None, player_high: list[dict], player_low: list[dict]):
        from cogs.casino import format_hand, HOLDEM_HAND_DISPLAY
        self._game_over = True
        for child in self.children:
            child.disabled = True

        # Dealer sets hand using house way
        dealer_high, dealer_low = set_paigow_house_way(self.dealer_cards)

        # Compare hands
        p_high_name, p_high_score = evaluate_holdem_hand(player_high)
        d_high_name, d_high_score = evaluate_holdem_hand(dealer_high)
        p_low_score = evaluate_paigow_low(player_low)
        d_low_score = evaluate_paigow_low(dealer_low)

        # Ties go to the dealer (house advantage)
        high_win = p_high_score > d_high_score
        low_win = p_low_score > d_low_score

        multiplier, penalties = await self.leaderboard_cog._get_winnings_multiplier(self.ctx.author.id)

        if high_win and low_win:
            # Win — pay 1:1 minus 5% commission
            base_profit = int(self.bet * (1.0 - PAIGOW_COMMISSION))
            effective_profit = self.leaderboard_cog._apply_multiplier(base_profit, multiplier)
            total_payout = self.bet + effective_profit
            outcome = "win"
        elif not high_win and not low_win:
            # Lose both
            effective_profit = 0
            total_payout = 0
            outcome = "loss"
        else:
            # Push — one win, one loss
            effective_profit = 0
            total_payout = self.bet  # return bet
            outcome = "push"

        if total_payout > 0:
            add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, total_payout)
            new_balance = add_result['new_balance']
        else:
            new_balance = self.deduct_result['new_balance']

        if outcome in ['win', 'loss']:
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "paigow", outcome == 'win')

        amount_delta = effective_profit if outcome == 'win' else (0 if outcome == 'push' else -self.bet)
        high_result = "WIN" if high_win else ("LOSS" if not high_win else "TIE")
        low_result = "WIN" if low_win else ("LOSS" if not low_win else "TIE")
        audit_result = await self.leaderboard_cog._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
            game_key="paigow",
            amount_delta=amount_delta,
            balance_before=self.deduct_result['previous_balance'],
            balance_after=new_balance,
            outcome=f"{outcome}_high_{high_result}_low_{low_result}"
        )

        # Build result embed
        embed = discord.Embed(title="🀄 Pai Gow Poker — Showdown!")

        embed.add_field(
            name=f"Your High {'✅' if high_win else '❌'}",
            value=f"{format_hand(player_high)}\n**{HOLDEM_HAND_DISPLAY.get(p_high_name, p_high_name)}**",
            inline=True,
        )
        embed.add_field(
            name=f"Dealer High {'❌' if high_win else '✅'}",
            value=f"{format_hand(dealer_high)}\n**{HOLDEM_HAND_DISPLAY.get(d_high_name, d_high_name)}**",
            inline=True,
        )
        embed.add_field(name="\u200b", value="\u200b", inline=False)  # spacer
        embed.add_field(
            name=f"Your Low {'✅' if low_win else '❌'}",
            value=format_hand(player_low),
            inline=True,
        )
        embed.add_field(
            name=f"Dealer Low {'❌' if low_win else '✅'}",
            value=format_hand(dealer_low),
            inline=True,
        )

        if outcome == 'win':
            if effective_profit >= max(BIG_WIN_THRESHOLD, self.bet):
                embed.colour = discord.Colour.gold()
                embed.description = BIG_WIN_MESSAGE
            else:
                embed.colour = discord.Colour.green()
            embed.add_field(
                name="Result",
                value=f"🎉 **WIN!** Both hands beat the dealer!\nPayout: **+{effective_profit:,}** (5% commission)\n💰 **Wallet:** {new_balance:,}",
                inline=False,
            )
            self.leaderboard_cog._append_penalty_notice(embed, multiplier, penalties)
        elif outcome == 'push':
            embed.colour = discord.Colour.gold()
            embed.add_field(
                name="Result",
                value=f"🤝 **PUSH!** Split decision — bet returned.\n💰 **Wallet:** {new_balance:,}",
                inline=False,
            )
        else:
            embed.colour = discord.Colour.red()
            embed.add_field(
                name="Result",
                value=f"📉 **LOSS!** Dealer wins both hands.\n💰 **Wallet:** {new_balance:,}",
                inline=False,
            )

        self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])

        if interaction:
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        elif self.message:
            await self.message.edit(embed=embed, view=self)
        self.stop()

    async def on_timeout(self):
        async with self._lock:
            if not self._game_over:
                # Auto-set house way and resolve
                high, low = set_paigow_house_way(self.player_cards)
                await self._resolve(None, high, low)

