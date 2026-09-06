import asyncio
import logging

import discord
from discord import app_commands
from discord.ext import commands
from treys import Deck, Card, Evaluator

from utils.constants import DEFAULT_PROGRESS_BAR_LENGTH
from utils.embed_helpers import build_status_embed
from utils.interaction_helpers import (
    safe_defer_interaction,
    safe_edit_interaction_message,
    safe_send_interaction_modal,
    safe_send_interaction_message,
)

logger = logging.getLogger(__name__)

# --- CONSTANTS ---
TURN_TIMER_SECONDS = 20       # Seconds each player has to act before being auto-folded
TURN_TIMER_BAR_LENGTH = DEFAULT_PROGRESS_BAR_LENGTH
LOBBY_TIMEOUT_SECONDS = 60    # Seconds an idle lobby stays open before auto-closing
LOBBY_TIMER_BAR_LENGTH = DEFAULT_PROGRESS_BAR_LENGTH
CONTINUE_TIMEOUT_SECONDS = 60  # Seconds between rounds for players to commit/leave
CONTINUE_TIMER_BAR_LENGTH = DEFAULT_PROGRESS_BAR_LENGTH

# --- HELPER FUNCTIONS ---
def format_card(card_int) -> str:
    """Converts a Treys integer card into a clean Discord string (e.g. 'A♠️')."""
    card_str = Card.int_to_str(card_int)
    rank, suit = card_str[0], card_str[1]
    suits = {'s': '♠️', 'h': '♥️', 'd': '♦️', 'c': '♣️'}
    rank = '10' if rank == 'T' else rank.upper()
    return f"`{rank}{suits.get(suit, suit)}`"

def format_cards(cards: list) -> str:
    return " ".join(format_card(c) for c in cards)


# --- THE ACTIVE TABLE UI & STATE MACHINE ---

class RaiseModal(discord.ui.Modal, title='Raise the Pot'):
    amount = discord.ui.TextInput(
        label='Raise Amount (Bot Bucks)',
        style=discord.TextStyle.short,
        placeholder='e.g. 500',
        required=True
    )

    def __init__(self, view):
        super().__init__()
        self.view = view

    async def on_submit(self, interaction: discord.Interaction):
        try:
            raise_amt = int(self.amount.value)
        except ValueError:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ Please enter a valid number."),
                ephemeral=True,
            )

        if raise_amt <= 0:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ Raise must be greater than 0."),
                ephemeral=True,
            )

        # Pass it back to the view's lock-protected processor
        await self.view.process_action(interaction, "raise", raise_amt)


class PokerTableView(discord.ui.View):
    def __init__(self, poker_cog, channel, players: dict, pot: int, buy_in: int):
        super().__init__(timeout=None)
        self.poker_cog = poker_cog
        self.channel = channel
        self.players = players
        self.pot = pot
        self.buy_in = buy_in
        self.board = []
        self.deck = Deck()
        
        # Table-wide lock that serialises all state mutations.  Every code
        # path that reads balance info (_can_commit) and then mutates
        # committed_total / pot MUST hold this lock for the entire
        # check-then-act sequence to prevent TOCTOU double-spending.
        self._lock = asyncio.Lock()

        # Turn timer state
        self._turn_timer_task: asyncio.Task | None = None
        self._turn_start_time: float | None = None

        # State Machine Variables
        self.turn_order = list(self.players.keys())
        self.current_turn_index = 0
        self.stage = 0 # 0=Pre-Flop, 1=Flop, 2=Turn, 3=River, 4=Showdown
        self.current_bet = 0
        self.pending_players = set(self.turn_order)
        
        for pid in self.players:
            self.players[pid]["hand"] = self.deck.draw(2)
            self.players[pid]["bet_this_round"] = 0
            self.players[pid].setdefault("committed_total", 0)

    def get_active_players(self):
        return [p for p in self.turn_order if self.players[p]["status"] == "active"]

    def get_table_status(self) -> str:
        lines = []
        if not self.turn_order:
            return "No players at table."

        if self.current_turn_index < 0 or self.current_turn_index >= len(self.turn_order):
            self.current_turn_index = 0

        current_player_id = self.turn_order[self.current_turn_index]
        
        for pid in self.turn_order:
            data = self.players[pid]
            if data["status"] == "folded":
                lines.append(f"🔴 <@{pid}> — Folded")
            else:
                pointer = "👉 " if pid == current_player_id else "🟢 "
                bet_info = f"(Bet: {data['bet_this_round']})" if data['bet_this_round'] > 0 else ""
                lines.append(f"{pointer}<@{pid}> — In Hand {bet_info}")
                
        return "\n".join(lines)

    @staticmethod
    def _build_timer_bar(remaining: float, total: float) -> str:
        progress = max(0.0, min(remaining / total, 1.0)) if total > 0 else 0.0
        filled = int(TURN_TIMER_BAR_LENGTH * progress)
        return "█" * filled + "░" * (TURN_TIMER_BAR_LENGTH - filled)

    def _cancel_timer(self):
        if self._turn_timer_task and not self._turn_timer_task.done():
            self._turn_timer_task.cancel()
        self._turn_timer_task = None
        self._turn_start_time = None

    def _start_turn_timer(self):
        self._cancel_timer()
        self._turn_start_time = asyncio.get_running_loop().time()
        self._turn_timer_task = asyncio.create_task(self._run_turn_timer())

    async def _run_turn_timer(self):
        current_player_id = self.turn_order[self.current_turn_index]
        try:
            for _ in range(TURN_TIMER_SECONDS):
                await asyncio.sleep(1)
                if hasattr(self, 'message') and self.message:
                    try:
                        await self.update_table_message()
                    except discord.HTTPException:
                        logger.debug("Failed to update poker table message during turn timer", exc_info=True)

            # Timer expired — acquire lock and auto-fold
            async with self._lock:
                if (self.turn_order and
                        self.current_turn_index < len(self.turn_order) and
                        self.turn_order[self.current_turn_index] == current_player_id and
                        self.players[current_player_id]["status"] == "active"):
                    self._turn_start_time = None
                    self.players[current_player_id]["status"] = "folded"
                    self.pending_players.discard(current_player_id)
                    timeout_msg = f"⏰ <@{current_player_id}> ran out of time and was auto-folded."
                    active_players = self.get_active_players()
                    if len(active_players) <= 1:
                        await self.resolve_winner(None, active_uids=active_players, reason="everyone else folded")
                    else:
                        await self.advance_turn(None, timeout_msg)
        except asyncio.CancelledError:
            pass

    def stop(self):
        self._cancel_timer()
        super().stop()

    async def update_table_message(self, interaction: discord.Interaction | None = None, custom_msg: str = None):
        """Redraws the main table embed cleanly in sync."""
        stage_names = ["Pre-Flop", "The Flop", "The Turn", "The River", "Showdown"]
        embed = discord.Embed(title=f"♠️ Texas Hold'em — {stage_names[self.stage]}", colour=discord.Colour.dark_green())
        
        desc = f"**Total Pot:** 💰 {self.pot} Bot Bucks\n**Current Bet to Call:** {self.current_bet}"
        if custom_msg:
            desc += f"\n\n📢 **Action:** {custom_msg}"

        if self._turn_start_time is not None and self.turn_order:
            elapsed = asyncio.get_running_loop().time() - self._turn_start_time
            remaining = max(0.0, TURN_TIMER_SECONDS - elapsed)
            bar = self._build_timer_bar(remaining, TURN_TIMER_SECONDS)
            display_secs = max(0, int(remaining + 0.999))
            current_pid = self.turn_order[self.current_turn_index]
            desc += f"\n\n⏱️ **<@{current_pid}>'s turn:** `{bar}` **{display_secs}s**"

        embed.description = desc
        
        board_str = format_cards(self.board) if self.board else "*(Hidden)*"
        embed.add_field(name="Community Cards (Board)", value=board_str, inline=False)
        embed.add_field(name="Table Status", value=self.get_table_status(), inline=False)

        if interaction:
            try:
                edited = await safe_edit_interaction_message(interaction, embed=embed, view=self)
                if edited is None and hasattr(self, 'message') and self.message:
                    await self.message.edit(embed=embed, view=self)
            except discord.HTTPException:
                logger.debug("Failed to update poker interaction message", exc_info=True)
        elif hasattr(self, 'message') and self.message:
            await self.message.edit(embed=embed, view=self)

    @discord.ui.button(label="Peek Hand", style=discord.ButtonStyle.secondary, emoji="🫣", row=0)
    async def peek_hand(self, interaction: discord.Interaction, button: discord.ui.Button):
        user_id = interaction.user.id
        if user_id not in self.players:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ You aren't at this table!"),
                ephemeral=True,
            )
        if self.players[user_id]["status"] == "folded":
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("🃏 You folded this hand."),
                ephemeral=True,
            )

        cards_str = format_cards(self.players[user_id]["hand"])
        await safe_send_interaction_message(
            interaction,
            embed=build_status_embed(f"🤫 **Your Hole Cards:** {cards_str}"),
            ephemeral=True,
        )

    @discord.ui.button(label="Fold", style=discord.ButtonStyle.danger, row=1)
    async def fold_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.process_action(interaction, "fold")

    @discord.ui.button(label="Call / Check", style=discord.ButtonStyle.success, row=1)
    async def call_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.process_action(interaction, "call")

    @discord.ui.button(label="Raise", style=discord.ButtonStyle.primary, row=1)
    async def raise_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with self._lock:
            current_player_id = self.turn_order[self.current_turn_index]
            if interaction.user.id != current_player_id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ It is not your turn!"),
                    ephemeral=True,
                )

        await safe_send_interaction_modal(interaction, RaiseModal(self))

    async def process_action(self, interaction: discord.Interaction, action: str, raise_amount: int = 0):
        """The core state machine logic, locked to prevent race conditions.

        All balance checks and state mutations happen inside ``self._lock``
        to maintain TOCTOU safety.  The lock is held from the moment we read
        the player's balance (via ``_can_commit``) through the point where we
        update ``committed_total`` and ``pot``.  Releasing the lock between
        those two steps would allow another coroutine (e.g. the turn-timer
        auto-fold path) to observe stale balance data and enable
        double-spending.
        """
        # TOCTOU safety: table lock must be held from balance check through commit
        # to prevent double-spending. Do not release the lock between _can_commit
        # and the subsequent committed_total / pot mutations.
        async with self._lock:
            user_id = interaction.user.id
            current_player_id = self.turn_order[self.current_turn_index]

            if user_id != current_player_id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ It is not your turn!"),
                    ephemeral=True,
                )

            self._cancel_timer()
            player_data = self.players[user_id]
            leaderboard = self.poker_cog.bot.get_cog("Leaderboard").server_leaderboard
            msg = ""

            async def _can_commit(additional_amount: int) -> bool:
                """Check whether the player can afford *additional_amount* on top
                of what they have already committed to this hand.

                **TOCTOU note:** This method only *checks* the balance — it does
                NOT reserve or deduct it.  The caller MUST hold ``self._lock``
                for the entire duration spanning this check and the subsequent
                mutation of ``committed_total`` / ``pot``.  Breaking this
                invariant (e.g. releasing the lock between the check and the
                commit) could allow a player to pass the balance gate in two
                concurrent coroutines and effectively double-spend their
                currency.
                """
                if additional_amount <= 0:
                    return True
                stats = await leaderboard.get_user_stats(user_id)
                available = int(stats.get("currency", 0)) - int(player_data.get("committed_total", 0))
                return available >= additional_amount

            if action == "fold":
                player_data["status"] = "folded"
                self.pending_players.discard(user_id)
                msg = f"<@{user_id}> folded."
                if len(self.get_active_players()) == 1:
                    await safe_defer_interaction(interaction)
                    return await self.resolve_winner(interaction, active_uids=[self.get_active_players()[0]], reason="everyone else folded")

            elif action == "call":
                cost_to_call = self.current_bet - player_data["bet_this_round"]
                if cost_to_call > 0:
                    if not await _can_commit(cost_to_call):
                        return await safe_send_interaction_message(
                            interaction,
                            embed=build_status_embed("❌ You don't have enough Bucks to call!"),
                            ephemeral=True,
                        )

                    # Commit step — assumes _can_commit() already verified
                    # sufficient balance under this same lock acquisition.
                    player_data["bet_this_round"] += cost_to_call
                    player_data["committed_total"] += cost_to_call
                    self.pot += cost_to_call
                    msg = f"<@{user_id}> called **{cost_to_call}**."
                else:
                    msg = f"<@{user_id}> checked."
                self.pending_players.discard(user_id)

            elif action == "raise":
                cost_to_call = self.current_bet - player_data["bet_this_round"]
                total_deduction = cost_to_call + raise_amount

                if not await _can_commit(total_deduction):
                    return await safe_send_interaction_message(
                        interaction,
                        embed=build_status_embed(f"❌ You don't have enough Bucks to raise that much!"),
                        ephemeral=True,
                    )

                # Commit step — assumes _can_commit() already verified
                # sufficient balance under this same lock acquisition.
                self.current_bet += raise_amount
                player_data["bet_this_round"] += total_deduction
                player_data["committed_total"] += total_deduction
                self.pot += total_deduction
                active_after_raise = set(self.get_active_players())
                active_after_raise.discard(user_id)
                self.pending_players = active_after_raise
                msg = f"<@{user_id}> raised by **{raise_amount}**!"

            else:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ Unknown poker action."),
                    ephemeral=True,
                )

            await safe_defer_interaction(interaction)

            await self.advance_turn(interaction, msg)

    async def advance_turn(self, interaction: discord.Interaction, last_action_msg: str):
        active_uids = self.get_active_players()
        if len(active_uids) <= 1:
            return await self.resolve_winner(interaction, active_uids=active_uids, reason="everyone else folded")
        
        all_matched = all(self.players[pid]["bet_this_round"] == self.current_bet for pid in active_uids)
        
        if all_matched and not self.pending_players:
            await self.advance_stage(interaction)
        else:
            # Prioritize players who still owe an action this round.
            next_index = None
            for _ in range(len(self.turn_order)):
                self.current_turn_index = (self.current_turn_index + 1) % len(self.turn_order)
                next_pid = self.turn_order[self.current_turn_index]
                if self.players[next_pid]["status"] == "active" and next_pid in self.pending_players:
                    next_index = self.current_turn_index
                    break

            # Fallback safety for unusual edge states.
            if next_index is None:
                for _ in range(len(self.turn_order)):
                    self.current_turn_index = (self.current_turn_index + 1) % len(self.turn_order)
                    next_pid = self.turn_order[self.current_turn_index]
                    if self.players[next_pid]["status"] == "active":
                        break

            await self.update_table_message(interaction, custom_msg=last_action_msg)
            self._start_turn_timer()

    async def advance_stage(self, interaction: discord.Interaction):
        self.stage += 1
        self.current_bet = 0
        self.pending_players = set(self.get_active_players())
        
        self.current_turn_index = -1
        while True:
            self.current_turn_index += 1
            if self.current_turn_index >= len(self.turn_order):
                self.current_turn_index = 0
                break
            if self.players[self.turn_order[self.current_turn_index]]["status"] == "active":
                break

        for pid in self.players:
            self.players[pid]["bet_this_round"] = 0

        if self.stage == 1:
            self.board = self.deck.draw(3)
        elif self.stage == 2:
            turn_card = self.deck.draw(1)
            if isinstance(turn_card, list):
                self.board.extend(turn_card)
            else:
                self.board.append(turn_card)
        elif self.stage == 3:
            river_card = self.deck.draw(1)
            if isinstance(river_card, list):
                self.board.extend(river_card)
            else:
                self.board.append(river_card)
        elif self.stage == 4:
            return await self.resolve_winner(interaction, self.get_active_players(), "showdown")

        await self.update_table_message(interaction, custom_msg=f"Dealing the next card(s)...")
        self._start_turn_timer()

    async def resolve_winner(self, interaction: discord.Interaction, active_uids: list, reason: str):
        """Determine the winner(s), settle balances, and record audit entries.

        **Lock requirement:** This method is always called from a code path
        that already holds ``self._lock`` (either ``process_action`` or the
        ``_run_turn_timer`` auto-fold branch).  The lock must remain held
        for the entire settlement to prevent concurrent mutations to
        ``committed_total`` or the leaderboard balance between the
        sufficiency check (``insufficient_rows``) and the actual
        ``modify_currency`` calls.

        .. note::

            The balance sufficiency check (lines that build
            ``insufficient_rows``) and the subsequent ``modify_currency``
            calls form a TOCTOU pair.  They are safe only because all
            callers hold ``self._lock``.  If a future code path calls
            ``resolve_winner`` *without* the lock, a player could spend
            currency between the check and the debit.
        """
        self._cancel_timer()
        for child in self.children:
            child.disabled = True

        leaderboard_cog = self.poker_cog.bot.get_cog("Leaderboard")
        embed = discord.Embed(title="🏆 Poker Hand Over", colour=discord.Colour.gold())
        
        board_str = format_cards(self.board) if self.board else "*(No cards dealt)*"
        embed.add_field(name="Community Cards", value=board_str, inline=False)

        winners = []
        winning_desc = ""

        if reason == "everyone else folded":
            winners = active_uids
            if winners:
                winning_desc = f"<@{winners[0]}> wins **{self.pot}** Bucks because everyone else folded!"
        else:
            evaluator = Evaluator()
            best_score = 99999
            
            for pid in active_uids:
                hand = self.players[pid]["hand"]
                score = evaluator.evaluate(self.board, hand)
                hand_class = evaluator.get_rank_class(score)
                hand_name = evaluator.class_to_string(hand_class)
                
                embed.add_field(name=f"{self.players[pid]['member'].display_name}'s Hand", 
                                value=f"{format_cards(hand)}\n*{hand_name}*", inline=True)

                if score < best_score:
                    best_score = score
                    winners = [pid]
                elif score == best_score:
                    winners.append(pid)

            w_mentions = " and ".join([f"<@{w}>" for w in winners])
            winning_desc = f"{w_mentions} won **{self.pot // len(winners)}** Bucks with the best hand!"

        if not winners:
            embed.colour = discord.Colour.red()
            embed.description = "❌ Hand ended unexpectedly with no active winner. No balances were changed and no transaction IDs were created."
            if interaction:
                await safe_edit_interaction_message(interaction, embed=embed, view=self)
            elif hasattr(self, 'message') and self.message:
                await self.message.edit(embed=embed, view=self)
            self.stop()
            return

        embed.description = winning_desc
        
        payouts = {pid: 0 for pid in self.turn_order}
        ordered_winners = [pid for pid in self.turn_order if pid in winners]
        if not ordered_winners:
            # Shouldn't happen, but guard against a crash — pot stays in house
            ordered_winners = list(self.turn_order)
        payout_per_winner = self.pot // len(ordered_winners)
        payout_remainder = self.pot % len(ordered_winners)
        for index, winner_id in enumerate(ordered_winners):
            payouts[winner_id] = payout_per_winner + (1 if index < payout_remainder else 0)

        settlement_rows = []
        for pid in self.turn_order:
            committed = int(self.players[pid].get("committed_total", 0))
            payout = int(payouts.get(pid, 0))
            settlement_rows.append(
                {
                    "user_id": pid,
                    "member": self.players[pid]["member"],
                    "committed": committed,
                    "payout": payout,
                    "net_delta": payout - committed,
                }
            )

        insufficient_rows = []
        for row in settlement_rows:
            if row["net_delta"] >= 0:
                continue
            stats = await leaderboard_cog.server_leaderboard.get_user_stats(row["user_id"])
            current_balance = int(stats.get("currency", 0))
            needed = abs(int(row["net_delta"]))
            if current_balance < needed:
                insufficient_rows.append((row["user_id"], current_balance, needed))

        if insufficient_rows:
            embed.colour = discord.Colour.red()
            insuff_lines = [
                f"<@{uid}> has **{bal}** but needs **{need}**"
                for uid, bal, need in insufficient_rows
            ]
            embed.add_field(
                name="❌ Settlement Aborted",
                value=(
                    "No currency changes were applied, so no poker transaction IDs were created.\n"
                    + "\n".join(insuff_lines)
                ),
                inline=False,
            )
            if interaction:
                await safe_edit_interaction_message(interaction, embed=embed, view=self)
            elif hasattr(self, 'message') and self.message:
                await self.message.edit(embed=embed, view=self)
            self.stop()
            return

        applied_rows = []
        ordered_settlements = sorted(settlement_rows, key=lambda row: row["net_delta"])
        for row in ordered_settlements:
            delta = int(row["net_delta"])
            if delta == 0:
                stats = await leaderboard_cog.server_leaderboard.get_user_stats(row["user_id"])
                row["balance_before"] = int(stats.get("currency", 0))
                row["balance_after"] = int(stats.get("currency", 0))
                continue

            result = await leaderboard_cog.server_leaderboard.modify_currency(row["user_id"], delta)
            if not result.get("success"):
                for applied in reversed(applied_rows):
                    # allow_negative: rollback must succeed unconditionally to restore consistency after partial settlement failure
                    await leaderboard_cog.server_leaderboard.modify_currency(applied["user_id"], -int(applied["net_delta"]), allow_negative=True)

                embed.colour = discord.Colour.red()
                embed.add_field(
                    name="❌ Settlement Failed",
                    value="A payout/debit step failed and was rolled back. No poker transaction IDs were created.",
                    inline=False,
                )
                if interaction:
                    await safe_edit_interaction_message(interaction, embed=embed, view=self)
                elif hasattr(self, 'message') and self.message:
                    await self.message.edit(embed=embed, view=self)
                self.stop()
                return

            row["balance_before"] = int(result["previous_balance"])
            row["balance_after"] = int(result["new_balance"])
            applied_rows.append(row)

        audit_lines = []
        audit_ids = {}
        for row in settlement_rows:
            net_delta = int(row["net_delta"])
            if net_delta > 0:
                outcome = "win"
                await leaderboard_cog.server_leaderboard.record_game_result(row["user_id"], "poker", True)
            elif net_delta < 0:
                outcome = "loss"
                await leaderboard_cog.server_leaderboard.record_game_result(row["user_id"], "poker", False)
            else:
                outcome = "push"

            audit_result = await leaderboard_cog._record_audited_transaction(
                user_id=row["user_id"],
                user_identity=leaderboard_cog._get_audit_identity(row["member"]),
                game_key="poker",
                amount_delta=net_delta,
                balance_before=int(row.get("balance_before", 0)),
                balance_after=int(row.get("balance_after", 0)),
                outcome=outcome,
            )
            audit_ids[row["user_id"]] = audit_result['audit_id']
            audit_lines.append(f"<@{row['user_id']}>: `{audit_result['audit_id']}` ({net_delta:+})")
            # Track for combo bonus
            casino = self.poker_cog.bot.get_cog('Casino')
            if casino:
                count, bonus = await casino.track_combo_external(row["user_id"], "poker")
                if bonus > 0:
                    await leaderboard_cog.server_leaderboard.modify_currency(row["user_id"], bonus)

        embed.add_field(name="🧾 Poker Transaction IDs", value="\n".join(audit_lines), inline=False)

        if interaction:
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        elif hasattr(self, 'message') and self.message:
            await self.message.edit(embed=embed, view=self)

        await self._transition_to_continue(audit_ids, embed)

    async def _transition_to_continue(self, audit_ids: dict, embed: discord.Embed):
        """Create a continue view after showdown for persistent table play."""
        previous_players = {
            uid: self.players[uid]["member"] for uid in self.turn_order
        }

        continue_view = PokerContinueView(
            self.poker_cog, self.channel, previous_players,
            audit_ids, self.buy_in,
        )

        # Register for quick-join via !poker command
        if hasattr(self.poker_cog, '_active_poker_lobbies') and self.channel:
            channel_id = self.channel.id
            self.poker_cog._active_poker_lobbies[channel_id] = continue_view
            original_stop = continue_view.stop
            def patched_stop():
                self.poker_cog._active_poker_lobbies.pop(channel_id, None)
                original_stop()
            continue_view.stop = patched_stop

        # Send continue view as a separate message (showdown results stay visible)
        if self.channel:
            cont_embed = continue_view._build_lobby_embed()
            cont_msg = await self.channel.send(embed=cont_embed, view=continue_view)
            continue_view.message = cont_msg
            continue_view._start_lobby_timer()

            # Add jump link on the showdown embed
            if self.message and hasattr(cont_msg, "jump_url"):
                embed.add_field(
                    name="♻️ Next Hand",
                    value=f"[Jump to continue lobby]({cont_msg.jump_url})",
                    inline=False,
                )
                try:
                    await self.message.edit(embed=embed, view=None)
                except discord.HTTPException:
                    pass
        self.stop()


# --- CONTINUE VIEW (between rounds) ---

class PokerContinueView(discord.ui.View):
    """Between-rounds view for persistent Texas Hold'em tables."""

    def __init__(self, poker_cog, channel, previous_players: dict[int, object],
                 audit_ids: dict[int, str], buy_in: int):
        super().__init__(timeout=CONTINUE_TIMEOUT_SECONDS)
        self.poker_cog = poker_cog
        self.channel = channel
        self.buy_in = buy_in
        self.message = None

        # Committed players ready for next round: {uid: member}
        self.players: dict[int, object] = {}
        self._started = False
        self._cancelled = False
        self._lock = asyncio.Lock()

        # Previous round tracking
        self._pending: set[int] = set(previous_players.keys())
        self._previous_members: dict[int, object] = dict(previous_players)
        self._audit_ids: dict[int, str] = dict(audit_ids)

        # Timer
        self._lobby_timer_task: asyncio.Task | None = None
        self._lobby_start_time: float | None = None

    # ── Timer ────────────────────────────────────────────────────────

    def _cancel_timer(self):
        if self._lobby_timer_task and not self._lobby_timer_task.done():
            self._lobby_timer_task.cancel()
        self._lobby_timer_task = None
        self._lobby_start_time = None

    def _start_lobby_timer(self):
        self._cancel_timer()
        self._lobby_start_time = asyncio.get_running_loop().time()
        self._lobby_timer_task = asyncio.create_task(self._run_timer())

    def stop(self):
        self._cancel_timer()
        super().stop()

    async def _run_timer(self):
        try:
            for _ in range(CONTINUE_TIMEOUT_SECONDS):
                await asyncio.sleep(1)
                if self.message and not self._started and not self._cancelled:
                    try:
                        await self.message.edit(embed=self._build_lobby_embed())
                    except discord.HTTPException:
                        pass
        except asyncio.CancelledError:
            pass

    # ── Embed ────────────────────────────────────────────────────────

    def _build_lobby_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title="♠️ Texas Hold'em — Next Hand?",
            colour=discord.Colour.blurple(),
        )

        if self._lobby_start_time is not None:
            elapsed = asyncio.get_running_loop().time() - self._lobby_start_time
            remaining = max(0.0, CONTINUE_TIMEOUT_SECONDS - elapsed)
            filled = int(CONTINUE_TIMER_BAR_LENGTH * (remaining / CONTINUE_TIMEOUT_SECONDS))
            bar = "█" * filled + "░" * (CONTINUE_TIMER_BAR_LENGTH - filled)
            display_secs = max(0, int(remaining + 0.999))
            timer_line = f"\n\n⏱️ `{bar}` **{display_secs}s** — auto-deals or closes"
        else:
            timer_line = ""

        embed.description = (
            f"**Buy-in:** {self.buy_in:,} Bucks\n"
            f"**{len(self.players)}** committed · **{len(self._pending)}** deciding"
            f"{timer_line}\n\n"
            "♻️ **Continue** — re-up with same buy-in\n"
            "🪑 **Join** — new player enters\n"
            "🚪 **Leave** — cash out and get your audit ID\n"
            "🃏 **Deal** — start the next hand (need 2+ players)"
        )

        if self.players:
            committed_lines = [
                f"✅ **{member.display_name}** — {self.buy_in:,} Bucks"
                for member in self.players.values()
            ]
            embed.add_field(
                name=f"Committed ({len(self.players)})",
                value="\n".join(committed_lines),
                inline=False,
            )

        if self._pending:
            pending_lines = []
            for uid in self._pending:
                member = self._previous_members.get(uid)
                name = member.display_name if member else f"User {uid}"
                pending_lines.append(f"⏳ **{name}** — deciding...")
            embed.add_field(
                name=f"Deciding ({len(self._pending)})",
                value="\n".join(pending_lines),
                inline=False,
            )

        embed.set_footer(text="Any committed player can Deal · Need 2+ to play · Table auto-deals at timeout")
        return embed

    # ── Launch ───────────────────────────────────────────────────────

    async def _launch_game(self, interaction):
        """Start a new poker hand with committed players."""
        self.stop()
        await self.poker_cog.start_poker_match(
            self.channel, dict(self.players), self.buy_in * len(self.players), self.buy_in,
        )

    def _cleanup_remaining(self):
        """Remove remaining pending players from active set."""
        if hasattr(self.poker_cog, '_active_poker_players'):
            for uid in self._pending:
                self.poker_cog._active_poker_players.discard(uid)
            for uid in self.players:
                self.poker_cog._active_poker_players.discard(uid)

    # ── Buttons ──────────────────────────────────────────────────────

    @discord.ui.button(label="♻️ Continue", style=discord.ButtonStyle.success, row=0)
    async def continue_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = interaction.user.id
        async with self._lock:
            if self._started:
                return await safe_send_interaction_message(
                    interaction, content="❌ The next hand has already started.", ephemeral=True
                )
            if uid not in self._pending:
                return await safe_send_interaction_message(
                    interaction, content="❌ You weren't at this table last hand. Use **Join** instead.", ephemeral=True
                )

            leaderboard = self.poker_cog.bot.get_cog("Leaderboard").server_leaderboard
            stats = await leaderboard.get_user_stats(uid)
            if int(stats.get("currency", 0)) < self.buy_in:
                return await safe_send_interaction_message(
                    interaction,
                    content=f"❌ You need **{self.buy_in:,}** Bucks to continue.",
                    ephemeral=True,
                )

            member = self._previous_members[uid]
            self.players[uid] = member
            self._pending.discard(uid)
            self._start_lobby_timer()

        await safe_send_interaction_message(
            interaction,
            content=f"✅ You're in for the next hand! Buy-in of **{self.buy_in:,}** Bucks will be deducted at deal.",
            ephemeral=True,
        )
        if self.message:
            await self.message.edit(embed=self._build_lobby_embed(), view=self)

    @discord.ui.button(label="🪑 Join Table", style=discord.ButtonStyle.primary, row=0)
    async def join_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = interaction.user.id
        async with self._lock:
            if self._started:
                return await safe_send_interaction_message(
                    interaction, content="❌ The next hand has already started.", ephemeral=True
                )
            if uid in self._pending:
                return await safe_send_interaction_message(
                    interaction, content="❌ You were at this table last hand — use **Continue** instead.", ephemeral=True
                )
            if uid in self.players:
                return await safe_send_interaction_message(
                    interaction, content="❌ You're already committed for the next hand!", ephemeral=True
                )
            if len(self.players) + len(self._pending) >= 8:
                return await safe_send_interaction_message(
                    interaction, content="🚫 The table is full! (Max 8)", ephemeral=True
                )

            leaderboard = self.poker_cog.bot.get_cog("Leaderboard").server_leaderboard
            stats = await leaderboard.get_user_stats(uid)
            if int(stats.get("currency", 0)) < self.buy_in:
                return await safe_send_interaction_message(
                    interaction,
                    content=f"🚫 You need **{self.buy_in:,}** Bucks to sit down.",
                    ephemeral=True,
                )

            self.players[uid] = interaction.user
            self._start_lobby_timer()

        await safe_send_interaction_message(
            interaction,
            content=f"✅ Welcome to the table! Buy-in of **{self.buy_in:,}** Bucks will be deducted at deal.",
            ephemeral=True,
        )
        if self.message:
            await self.message.edit(embed=self._build_lobby_embed(), view=self)

    @discord.ui.button(label="🚪 Leave", style=discord.ButtonStyle.danger, row=0)
    async def leave_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = interaction.user.id
        audit_id = self._audit_ids.get(uid)

        async with self._lock:
            if self._started:
                return await safe_send_interaction_message(
                    interaction, content="❌ The next hand has already started.", ephemeral=True
                )

            if uid in self.players:
                del self.players[uid]
            elif uid in self._pending:
                self._pending.discard(uid)
            else:
                return await safe_send_interaction_message(
                    interaction, content="❌ You're not at this table.", ephemeral=True
                )

            if hasattr(self.poker_cog, '_active_poker_players'):
                self.poker_cog._active_poker_players.discard(uid)

        parts = ["✅ You've left the table."]
        if audit_id:
            parts.append(f"🧾 Last hand transaction: `{audit_id}`")
        await safe_send_interaction_message(interaction, content="\n".join(parts), ephemeral=True)

        # Check if table is now empty
        if not self.players and not self._pending:
            self._cancelled = True
            self.stop()
            if self.message:
                embed = discord.Embed(
                    title="♠️ Texas Hold'em — Table Closed",
                    description="Everyone has left. The table is closed.",
                    colour=discord.Colour.greyple(),
                )
                await self.message.edit(embed=embed, view=None)
        elif self.message:
            await self.message.edit(embed=self._build_lobby_embed(), view=self)

    @discord.ui.button(label="🃏 Deal", style=discord.ButtonStyle.primary, row=1)
    async def deal_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with self._lock:
            if self._started:
                return await safe_send_interaction_message(
                    interaction, content="❌ Already dealing!", ephemeral=True
                )
            if interaction.user.id not in self.players:
                return await safe_send_interaction_message(
                    interaction, content="❌ Only committed players can deal.", ephemeral=True
                )
            if len(self.players) < 2:
                return await safe_send_interaction_message(
                    interaction, content="❌ Need at least 2 players to deal.", ephemeral=True
                )
            self._started = True
            self._cancel_timer()

            # Clean up pending players who didn't commit
            if hasattr(self.poker_cog, '_active_poker_players'):
                for uid in self._pending:
                    self.poker_cog._active_poker_players.discard(uid)
            self._pending.clear()

        # Verify all committed players can still afford buy-in
        leaderboard = self.poker_cog.bot.get_cog("Leaderboard").server_leaderboard
        insufficient = []
        for uid in list(self.players.keys()):
            stats = await leaderboard.get_user_stats(uid)
            if int(stats.get("currency", 0)) < self.buy_in:
                insufficient.append(uid)

        if insufficient:
            async with self._lock:
                self._started = False
                for uid in insufficient:
                    del self.players[uid]
            self._start_lobby_timer()
            mentions = ", ".join([f"<@{uid}>" for uid in insufficient])
            await safe_send_interaction_message(
                interaction,
                content=f"❌ {mentions} no longer have the {self.buy_in:,} Buck buy-in and were removed.",
                ephemeral=False,
            )
            if self.message:
                await self.message.edit(embed=self._build_lobby_embed(), view=self)
            return

        # Disable buttons on this message, launch game
        for child in self.children:
            child.disabled = True
        if self.message:
            embed = discord.Embed(
                title="♠️ Texas Hold'em — Dealing...",
                description=f"**{len(self.players)}** players are in. Cards are being dealt!",
                colour=discord.Colour.green(),
            )
            await safe_edit_interaction_message(interaction, embed=embed, view=self)

        await self._launch_game(interaction)

    async def on_timeout(self):
        async with self._lock:
            if self._started or self._cancelled:
                return
            if len(self.players) >= 2:
                # Auto-deal with committed players
                self._started = True
                if hasattr(self.poker_cog, '_active_poker_players'):
                    for uid in self._pending:
                        self.poker_cog._active_poker_players.discard(uid)
                self._pending.clear()
            else:
                # Not enough players — close
                self._cancelled = True
                self._cleanup_remaining()

        if self._started:
            await self._launch_game(None)
        elif self.message:
            embed = discord.Embed(
                title="♠️ Texas Hold'em — Table Closed",
                description="Not enough players continued. The table is closed.",
                colour=discord.Colour.greyple(),
            )
            try:
                await self.message.edit(embed=embed, view=None)
            except discord.HTTPException:
                pass


# --- THE LOBBY ---

class PokerLobbyView(discord.ui.View):
    def __init__(self, poker_cog, host: discord.Member, buy_in: int):
        super().__init__(timeout=None)
        self.poker_cog = poker_cog
        self.host = host
        self.buy_in = buy_in
        self.players = {host.id: host}
        self.pot = 0
        self.message: discord.Message | None = None
        self._started = False
        self._lobby_timer_task: asyncio.Task | None = None
        self._lobby_start_time: float | None = None

    def get_player_list(self) -> str:
        return "\n".join([f"🃏 <@{pid}>" for pid in self.players.keys()])

    def _cancel_timer(self):
        if self._lobby_timer_task and not self._lobby_timer_task.done():
            self._lobby_timer_task.cancel()
        self._lobby_timer_task = None
        self._lobby_start_time = None

    def _start_lobby_timer(self):
        self._cancel_timer()
        self._lobby_start_time = asyncio.get_running_loop().time()
        self._lobby_timer_task = asyncio.create_task(self._run_lobby_timer())

    def stop(self):
        self._cancel_timer()
        super().stop()

    def _build_lobby_embed(self, *, expired: bool = False) -> discord.Embed:
        if expired:
            embed = discord.Embed(title="🤠 Texas Hold'em Lobby", colour=discord.Colour.red())
            embed.description = (
                f"**{self.host.display_name}** was hosting a Poker game.\n"
                f"**Buy-in:** {self.buy_in} Bucks\n\n"
                f"⏰ **This lobby expired with no game started.**"
            )
            embed.add_field(name=f"Players ({len(self.players)}/8)", value=self.get_player_list(), inline=False)
            embed.set_footer(text="Lobby closed.")
            return embed

        embed = discord.Embed(title="🤠 Texas Hold'em Lobby", colour=discord.Colour.dark_red())
        if self._lobby_start_time is not None:
            elapsed = asyncio.get_running_loop().time() - self._lobby_start_time
            remaining = max(0.0, LOBBY_TIMEOUT_SECONDS - elapsed)
            filled = int(LOBBY_TIMER_BAR_LENGTH * (remaining / LOBBY_TIMEOUT_SECONDS))
            bar = "█" * filled + "░" * (LOBBY_TIMER_BAR_LENGTH - filled)
            display_secs = max(0, int(remaining + 0.999))
            timer_line = f"\n\n⏱️ **Lobby closes in:** `{bar}` **{display_secs}s**"
        else:
            timer_line = ""
        embed.description = (
            f"**{self.host.display_name}** is hosting a Poker game!\n"
            f"**Buy-in:** {self.buy_in} Bucks"
            f"{timer_line}"
        )
        embed.add_field(name=f"Players ({len(self.players)}/8)", value=self.get_player_list(), inline=False)
        embed.set_footer(text="Click Join to enter. Host clicks Start when ready. Joining resets the timer.")
        return embed

    async def _run_lobby_timer(self):
        try:
            for _ in range(LOBBY_TIMEOUT_SECONDS):
                await asyncio.sleep(1)
                if self.message:
                    try:
                        await self.message.edit(embed=self._build_lobby_embed())
                    except discord.HTTPException:
                        logger.debug("Failed to update lobby embed during timer tick", exc_info=True)

            # Timer expired — close the lobby
            if not self._started:
                for child in self.children:
                    child.disabled = True
                if self.message:
                    try:
                        await self.message.edit(embed=self._build_lobby_embed(expired=True), view=self)
                    except discord.HTTPException:
                        logger.debug("Failed to update lobby embed on expiry", exc_info=True)
                self.stop()
        except asyncio.CancelledError:
            pass

    @discord.ui.button(label="Join Table", style=discord.ButtonStyle.success, emoji="💵")
    async def join_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id in self.players:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("ℹ️ You are already at the table!"),
                ephemeral=True,
            )

        if len(self.players) >= 8:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("🚫 The table is full! (Max 8)"),
                ephemeral=True,
            )

        leaderboard = self.poker_cog.bot.get_cog("Leaderboard").server_leaderboard
        stats = await leaderboard.get_user_stats(interaction.user.id)
        if stats["currency"] < self.buy_in:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed(f"🚫 You need {self.buy_in} Bucks to sit down."),
                ephemeral=True,
            )

        # Note: balance is re-verified at game start (start_button) and during
        # play (_can_commit), so this early check is advisory only.
        self.players[interaction.user.id] = interaction.user
        self._start_lobby_timer()  # Reset countdown when a new player joins
        await safe_edit_interaction_message(interaction, embed=self._build_lobby_embed(), view=self)

    @discord.ui.button(label="Start Game", style=discord.ButtonStyle.primary, emoji="♠️")
    async def start_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("🚫 Only the host can start the game!"),
                ephemeral=True,
            )

        if len(self.players) < 2:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("⚠️ You need at least 2 players to play!"),
                ephemeral=True,
            )

        for child in self.children:
            child.disabled = True

        leaderboard = self.poker_cog.bot.get_cog("Leaderboard").server_leaderboard

        # TODO(TOCTOU): This balance check is NOT protected by the table
        # lock (PokerTableView._lock) because the table does not exist yet.
        # A player could pass this gate and then spend currency before the
        # hand settles in resolve_winner().  The in-game _can_commit() check
        # and the resolve_winner() insufficient_rows guard mitigate this for
        # mid-hand actions, but the initial buy-in is never truly reserved.
        # A proper fix would atomically escrow the buy-in at game start.
        insufficient_members = []
        for player_id in self.players.keys():
            stats = await leaderboard.get_user_stats(player_id)
            if int(stats.get("currency", 0)) < self.buy_in:
                insufficient_members.append(player_id)

        if insufficient_members:
            for child in self.children:
                child.disabled = False
            mentions = ", ".join([f"<@{pid}>" for pid in insufficient_members])
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed(f"❌ Can't start yet. These players no longer have the {self.buy_in} Buck buy-in: {mentions}"),
                ephemeral=True,
            )

        self._started = True
        self._cancel_timer()
        self.pot = self.buy_in * len(self.players)

        embed = discord.Embed(title="🤠 Texas Hold'em Lobby", colour=discord.Colour.green())
        embed.description = "**Lobby Closed.** Game is starting!"
        await safe_edit_interaction_message(interaction, embed=embed, view=self)
        self.stop()

        await self.poker_cog.start_poker_match(interaction.channel, self.players, self.pot, self.buy_in)


class Poker(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._active_poker_lobbies: dict[int, object] = {}  # channel_id -> lobby or continue view

    @commands.hybrid_command(name='poker', aliases=['holdem'])
    @app_commands.describe(buy_in="Buy-in amount in Bot Bucks (or 'kill' to close tables)")
    async def poker_lobby(self, ctx, buy_in: str):
        """Host a multiplayer Texas Hold'em game."""
        leaderboard_cog = self.bot.get_cog("Leaderboard")
        if not await leaderboard_cog._ensure_allowed_channel(ctx): return

        # Admin kill command
        if str(buy_in).strip().lower() == "kill":
            return await self._kill_tables(ctx, leaderboard_cog)

        try:
            buy_in = int(str(buy_in).replace(",", ""))
        except (ValueError, TypeError):
            return await ctx.send(embed=build_status_embed("❌ Invalid buy-in. Usage: `!poker <amount>`"))

        if not await leaderboard_cog._check_game_enabled(ctx, "poker"): return
        if not await leaderboard_cog._check_not_in_debt(ctx): return

        if buy_in <= 0:
            return await ctx.send(embed=build_status_embed("❌ You must set a valid buy-in amount! Example: `!poker 500`"))
        if not await leaderboard_cog._ensure_high_roller_min_bet(ctx, buy_in):
            return

        # Quick-join: if a continue view is active in this channel, direct them there
        existing = self._active_poker_lobbies.get(ctx.channel.id)
        if existing and not getattr(existing, '_started', True) and not getattr(existing, '_cancelled', True):
            if hasattr(existing, 'message') and existing.message:
                jump = existing.message.jump_url
                return await ctx.send(embed=build_status_embed(
                    f"♠️ A poker table is already open in this channel!\n[Jump to table]({jump})"
                ))

        stats = await leaderboard_cog.server_leaderboard.get_user_stats(ctx.author.id)
        if stats["currency"] < buy_in:
            return await ctx.send(embed=build_status_embed("❌ You don't have enough Bucks to host a game at that stake!"))

        view = PokerLobbyView(self, ctx.author, buy_in)
        view._start_lobby_timer()
        msg = await ctx.send(embed=view._build_lobby_embed(), view=view)
        view.message = msg

        # Track lobby for quick-join
        self._active_poker_lobbies[ctx.channel.id] = view
        original_stop = view.stop
        def patched_stop():
            self._active_poker_lobbies.pop(ctx.channel.id, None)
            original_stop()
        view.stop = patched_stop

    async def start_poker_match(self, channel, raw_players: dict, pot: int, buy_in: int):
        game_players = {}
        for uid, member in raw_players.items():
            game_players[uid] = {
                "member": member,
                "hand": [],
                "status": "active",
                "bet_this_round": 0,
                "committed_total": buy_in,
            }

        table_view = PokerTableView(self, channel, game_players, pot, buy_in)

        embed = discord.Embed(title="♠️ Texas Hold'em — Pre-Flop", colour=discord.Colour.dark_green())
        embed.description = f"**Total Pot:** 💰 {pot} Bot Bucks\n**Current Bet to Call:** 0\n\n📢 **Action:** The cards have been dealt."
        embed.add_field(name="Community Cards (Board)", value="*(Hidden)*", inline=False)
        embed.add_field(name="Table Status", value=table_view.get_table_status(), inline=False)

        msg = await channel.send(embed=embed, view=table_view)
        table_view.message = msg
        table_view._start_turn_timer()

    async def _kill_tables(self, ctx, leaderboard_cog):
        """Admin: Force-close all active poker tables, refunding committed bets."""
        if not leaderboard_cog._is_admin_user(ctx.author.id):
            return await ctx.send(embed=build_status_embed("❌ Admin only."))

        if not self._active_poker_lobbies:
            return await ctx.send(embed=build_status_embed("✅ No active poker tables to kill."))

        killed = 0
        refunded_total = 0
        refund_details = []

        for channel_id, view in list(self._active_poker_lobbies.items()):
            # Check if it's a PokerTableView (active game) with players
            players = getattr(view, "players", None)
            if players and isinstance(players, dict):
                for pid, pdata in players.items():
                    committed = pdata.get("committed_total", 0)
                    if committed > 0:
                        await leaderboard_cog.server_leaderboard.modify_currency(int(pid), committed)
                        refunded_total += committed
                        member = pdata.get("member")
                        name = getattr(member, "display_name", f"User#{pid}")
                        refund_details.append(f"• **{name}**: +{committed:,} Bucks")

            # Stop the view
            try:
                view.stop()
            except Exception:
                pass
            killed += 1

        # Clear the tracking dict
        self._active_poker_lobbies.clear()

        embed = discord.Embed(
            title="🔨 Poker Tables Killed",
            description=f"Closed **{killed}** table(s).",
            colour=discord.Colour.red(),
        )
        if refund_details:
            embed.add_field(name="Refunds", value="\n".join(refund_details[:15]), inline=False)
        embed.add_field(name="Total Refunded", value=f"**{refunded_total:,}** Bucks", inline=False)
        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(Poker(bot))