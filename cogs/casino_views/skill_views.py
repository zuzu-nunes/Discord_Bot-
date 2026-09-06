import asyncio
import logging
import math
import time as _time

import discord

logger = logging.getLogger(__name__)

from utils.constants import VIEW_TIMEOUT_SHORT
from utils.embed_helpers import build_status_embed, BIG_WIN_MESSAGE, BIG_WIN_THRESHOLD
from utils.interaction_helpers import safe_send_interaction_message, safe_edit_interaction_message
from utils.ServerLeaderboard import (
    SCRATCH_BINGO_PAYOUTS,
    MINES_GRID_SIZE,
    MINES_HOUSE_EDGE,
    MINES_TIMEOUT_SECONDS,
    HANGMAN_HOUSE_EDGE,
    HANGMAN_TIMEOUT_SECONDS,
    HANGMAN_DIFFICULTIES,
    SCRATCH_GRID_SIZE,
    SCRATCH_TIMEOUT_SECONDS,
)
import random



class HorseRaceView(discord.ui.View):
    def __init__(self, casino_cog, ctx, bet: int, deduct_result: dict, horses: tuple):
        super().__init__(timeout=VIEW_TIMEOUT_SHORT)
        self.casino_cog = casino_cog
        self.leaderboard_cog = casino_cog.lb
        self.ctx = ctx
        self.bet = bet
        self.deduct_result = deduct_result
        self.horses = horses
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()
        for i, horse_data in enumerate(horses):
            name, emoji, payout = horse_data[0], horse_data[1], horse_data[2]
            form = horse_data[4] if len(horse_data) > 4 else 0
            form_icons = {-2: "🧊", -1: "⬇️", 0: "", 1: "⬆️", 2: "🔥"}
            form_str = form_icons.get(form, "")
            btn = discord.ui.Button(
                label=f"{emoji} {name} ({payout}x) {form_str}".strip(),
                style=discord.ButtonStyle.primary,
                custom_id=f"horse_{i}",
            )
            btn.callback = self._make_horse_callback(i)
            self.add_item(btn)

    def _make_horse_callback(self, horse_idx: int):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ This isn't your bet!"),
                    ephemeral=True,
                )
            async with self._lock:
                if self._game_over:
                    return
                self._game_over = True
                for child in self.children:
                    child.disabled = True
            await self.casino_cog._run_horse_race(
                self.ctx, None, horse_idx, self.bet, self.deduct_result, interaction, self.horses
            )
            self.stop()
        return callback

    async def on_timeout(self):
        async with self._lock:
            if self._game_over:
                return
            self._game_over = True
            for child in self.children:
                child.disabled = True
            refund_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, self.bet)
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="horserace",
                amount_delta=0,
                balance_before=self.deduct_result["previous_balance"],
                balance_after=refund_result["new_balance"],
                outcome="timeout_refund",
            )
            if self.message:
                embed = discord.Embed(
                    title="🏇 Horse Race",
                    description=(
                        f"**{self.ctx.author.display_name}** didn't pick a horse in time.\n\n"
                        f"⏱️ **TIMED OUT!** Bet refunded.\n"
                        f"💰 **Wallet:** {refund_result['new_balance']:,}"
                    ),
                    colour=discord.Colour.greyple(),
                )
                self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])
                await self.message.edit(embed=embed, view=self)


# ── Mines ────────────────────────────────────────────────────────────────

def mines_multiplier(grid_size: int, mine_count: int, revealed_count: int) -> float:
    """Provably fair multiplier for Mines: C(total,revealed)/C(total-mines,revealed) * (1-edge)."""
    if revealed_count == 0:
        return 1.0
    fair = math.comb(grid_size, revealed_count) / math.comb(grid_size - mine_count, revealed_count)
    return round(fair * (1.0 - MINES_HOUSE_EDGE), 2)


class MinesView(discord.ui.View):
    def __init__(self, leaderboard_cog, ctx, bet: int, mine_count: int, deduct_result: dict, *, rng: random.Random):
        super().__init__(timeout=MINES_TIMEOUT_SECONDS)
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.bet = bet
        self.mine_count = mine_count
        self.deduct_result = deduct_result
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()
        self.revealed: set[int] = set()
        self.mines: set[int] = set(rng.sample(range(MINES_GRID_SIZE), mine_count))
        self.tile_buttons: list[discord.ui.Button] = []

        # Build 24 tile buttons across rows 0-4
        for i in range(MINES_GRID_SIZE):
            row_num = i // 5
            btn = discord.ui.Button(
                label="⬜",
                style=discord.ButtonStyle.secondary,
                custom_id=f"mines_tile_{i}",
                row=row_num,
            )
            btn.callback = self._make_tile_callback(i)
            self.tile_buttons.append(btn)
            self.add_item(btn)

        # Cash Out button in row 4 (last position)
        self.cashout_btn = discord.ui.Button(
            label="💰 Cash Out",
            style=discord.ButtonStyle.primary,
            custom_id="mines_cashout",
            row=4,
            disabled=True,  # disabled until first reveal
        )
        self.cashout_btn.callback = self._cashout_callback
        self.add_item(self.cashout_btn)

    def _current_multiplier(self) -> float:
        return mines_multiplier(MINES_GRID_SIZE, self.mine_count, len(self.revealed))

    def _potential_payout(self) -> int:
        return int(self.bet * self._current_multiplier())

    def _make_tile_callback(self, index: int):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ This isn't your game!"),
                    ephemeral=True,
                )
            async with self._lock:
                if self._game_over or index in self.revealed:
                    return
                if index in self.mines:
                    await self._end_game_mine_hit(interaction, index)
                else:
                    self.revealed.add(index)
                    self.tile_buttons[index].label = "💎"
                    self.tile_buttons[index].style = discord.ButtonStyle.success
                    self.tile_buttons[index].disabled = True
                    self.cashout_btn.disabled = False
                    safe_tiles = MINES_GRID_SIZE - self.mine_count
                    if len(self.revealed) == safe_tiles:
                        # All safe tiles revealed — auto cash out
                        await self._end_game_cashout(interaction)
                    else:
                        self.cashout_btn.label = f"💰 Cash Out ({self._current_multiplier():.2f}x)"
                        embed = self._build_game_embed()
                        await safe_edit_interaction_message(interaction, embed=embed, view=self)
        return callback

    async def _cashout_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your game!"),
                ephemeral=True,
            )
        async with self._lock:
            if self._game_over:
                return
            await self._end_game_cashout(interaction)

    def _build_game_embed(self) -> discord.Embed:
        mult = self._current_multiplier()
        payout = self._potential_payout()
        embed = discord.Embed(title="💣 Mines", colour=discord.Colour.blurple())
        embed.description = (
            f"**{self.ctx.author.display_name}** is playing Mines!\n\n"
            f"**Bet:** {self.bet:,} Bucks · **Mines:** {self.mine_count}\n"
            f"**Revealed:** {len(self.revealed)}/{MINES_GRID_SIZE - self.mine_count} safe tiles\n"
            f"**Multiplier:** {mult:.2f}x · **Payout:** {payout:,} Bucks"
        )
        return embed

    def _reveal_board(self):
        for i in range(MINES_GRID_SIZE):
            btn = self.tile_buttons[i]
            btn.disabled = True
            if i in self.mines:
                btn.label = "💣"
                btn.style = discord.ButtonStyle.danger
            elif i in self.revealed:
                btn.label = "💎"
                btn.style = discord.ButtonStyle.success
            else:
                btn.label = "·"
                btn.style = discord.ButtonStyle.secondary
        self.cashout_btn.disabled = True

    async def _end_game_mine_hit(self, interaction: discord.Interaction, tile_index: int):
        self._game_over = True
        self._reveal_board()
        await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "mines", False)
        audit_result = await self.leaderboard_cog._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
            game_key="mines",
            amount_delta=-self.bet,
            balance_before=self.deduct_result['previous_balance'],
            balance_after=self.deduct_result['new_balance'],
            outcome=f"loss_mine_hit_{len(self.revealed)}_revealed",
        )
        embed = discord.Embed(title="💣 Mines", colour=discord.Colour.red())
        embed.description = (
            f"**{self.ctx.author.display_name}** hit a mine! 💥\n\n"
            f"**Revealed:** {len(self.revealed)} tiles before hitting a mine\n"
            f"📉 **BOOM!** You lost **{self.bet:,}** Bucks.\n"
            f"💰 **Wallet:** {self.deduct_result['new_balance']:,}"
        )
        self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])
        await safe_edit_interaction_message(interaction, embed=embed, view=self)
        self.stop()

    async def _end_game_cashout(self, interaction: discord.Interaction | None):
        self._game_over = True
        self._reveal_board()
        multiplier, penalties = await self.leaderboard_cog._get_winnings_multiplier(self.ctx.author.id)
        mult = self._current_multiplier()
        raw_payout = int(self.bet * mult)
        effective_profit = self.leaderboard_cog._apply_multiplier(raw_payout - self.bet, multiplier)
        total_return = self.bet + effective_profit
        add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, total_return)
        new_balance = add_result['new_balance']
        await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "mines", True)
        audit_result = await self.leaderboard_cog._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
            game_key="mines",
            amount_delta=effective_profit,
            balance_before=self.deduct_result['previous_balance'],
            balance_after=new_balance,
            outcome=f"win_cashout_{len(self.revealed)}_revealed_{self.mine_count}_mines",
        )
        if effective_profit >= max(BIG_WIN_THRESHOLD, self.bet):
            embed = discord.Embed(title="💣 Mines", colour=discord.Colour.gold())
            embed.description = (
                f"{BIG_WIN_MESSAGE}\n\n"
                f"**{self.ctx.author.display_name}** cashed out! 💰\n\n"
                f"**Revealed:** {len(self.revealed)} tiles · **Multiplier:** {mult:.2f}x\n"
                f"🎉 **You won {effective_profit:,} Bucks!**\n"
                f"💰 **Wallet:** {new_balance:,}"
            )
        else:
            embed = discord.Embed(title="💣 Mines", colour=discord.Colour.green())
            embed.description = (
                f"**{self.ctx.author.display_name}** cashed out! 💰\n\n"
                f"**Revealed:** {len(self.revealed)} tiles · **Multiplier:** {mult:.2f}x\n"
                f"🎉 **You won {effective_profit:,} Bucks!**\n"
                f"💰 **Wallet:** {new_balance:,}"
            )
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
            if len(self.revealed) > 0:
                await self._end_game_cashout(None)
            else:
                # No tiles revealed — player never engaged. Count as a loss
                # so timeouts can't be used as free optionality.
                self._game_over = True
                self._reveal_board()
                await self.leaderboard_cog.server_leaderboard.record_game_result(
                    self.ctx.author.id, "mines", False
                )
                audit_result = await self.leaderboard_cog._record_audited_transaction(
                    user_id=self.ctx.author.id,
                    user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                    game_key="mines",
                    amount_delta=-self.bet,
                    balance_before=self.deduct_result["previous_balance"],
                    balance_after=self.deduct_result["new_balance"],
                    outcome="loss_timeout_no_reveal",
                )
                if self.message:
                    embed = discord.Embed(
                        title="💣 Mines",
                        description=(
                            f"**{self.ctx.author.display_name}** walked away from the minefield.\n\n"
                            f"⏱️ **TIMED OUT!** You lost **{self.bet:,}** Bucks.\n"
                            f"💰 **Wallet:** {self.deduct_result['new_balance']:,}"
                        ),
                        colour=discord.Colour.red(),
                    )
                    self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])
                    await self.message.edit(embed=embed, view=self)


# ── Hangman constants ────────────────────────────────────────────────────

HANGMAN_STAGES = [
    # Stage 0: empty gallows
    (
        "  ┌───┐\n"
        "  │   │\n"
        "  │\n"
        "  │\n"
        "  │\n"
        " ═══"
    ),
    # Stage 1: head
    (
        "  ┌───┐\n"
        "  │   │\n"
        "  │   O\n"
        "  │\n"
        "  │\n"
        " ═══"
    ),
    # Stage 2: body
    (
        "  ┌───┐\n"
        "  │   │\n"
        "  │   O\n"
        "  │   │\n"
        "  │\n"
        " ═══"
    ),
    # Stage 3: left arm
    (
        "  ┌───┐\n"
        "  │   │\n"
        "  │   O\n"
        "  │  /│\n"
        "  │\n"
        " ═══"
    ),
    # Stage 4: both arms
    (
        "  ┌───┐\n"
        "  │   │\n"
        "  │   O\n"
        "  │  /│\\\n"
        "  │\n"
        " ═══"
    ),
    # Stage 5: left leg
    (
        "  ┌───┐\n"
        "  │   │\n"
        "  │   O\n"
        "  │  /│\\\n"
        "  │  /\n"
        " ═══"
    ),
    # Stage 6: both legs
    (
        "  ┌───┐\n"
        "  │   │\n"
        "  │   O\n"
        "  │  /│\\\n"
        "  │  / \\\n"
        " ═══"
    ),
    # Stage 7: dead
    (
        "  ┌───┐\n"
        "  │   │\n"
        "  │   X\n"
        "  │  /│\\\n"
        "  │  / \\\n"
        " ═══"
    ),
]

HANGMAN_STAGE_MAP = {
    "easy":   [0, 1, 2, 3, 4, 5, 6, 7],
    "medium": [0, 1, 2, 3, 5, 6, 7],
    "hard":   [0, 1, 3, 5, 6, 7],
}

HANGMAN_LETTER_LAYOUT = [
    ["A", "B", "C", "D", "E"],
    ["F", "G", "H", "I", "J"],
    ["K", "L", "M", "N", "O"],
    ["P", "R", "S", "T", "U"],
    ["V", "W", "X", "Y", "QZ"],
]


# ── Hangman ──────────────────────────────────────────────────────────────

class HangmanView(discord.ui.View):
    """Interactive hangman game with 25 letter buttons in a 5x5 grid."""

    def __init__(
        self,
        leaderboard_cog,
        ctx,
        bet: int,
        difficulty: str,
        word: str,
        deduct_result: dict,
        *,
        rng: random.Random,
    ):
        super().__init__(timeout=HANGMAN_TIMEOUT_SECONDS)
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.bet = bet
        self.difficulty = difficulty
        self.word = word.upper()
        self.deduct_result = deduct_result
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()
        self._rng = rng

        self.guessed_letters: set[str] = set()
        self.wrong_guesses: list[str] = []
        self.correct_letters: set[str] = set()
        self._countdown_task: asyncio.Task | None = None
        self._expiry: float = _time.monotonic() + HANGMAN_TIMEOUT_SECONDS

        diff_cfg = HANGMAN_DIFFICULTIES[difficulty]
        self.max_wrong = diff_cfg["max_wrong"]
        self.payout_mult = diff_cfg["payout"]
        self._half_wrong = self.max_wrong // 2

        self.letter_buttons: dict[str, discord.ui.Button] = {}
        for row_idx, row in enumerate(HANGMAN_LETTER_LAYOUT):
            for label in row:
                btn = discord.ui.Button(
                    label=label,
                    style=discord.ButtonStyle.secondary,
                    custom_id=f"hangman_{label}",
                    row=row_idx,
                )
                btn.callback = self._make_letter_callback(label)
                self.letter_buttons[label] = btn
                self.add_item(btn)

    # ── Countdown timer ──────────────────────────────────────────────────

    @staticmethod
    def _build_timer_bar(remaining: float, total: float) -> str:
        """Return a text progress bar showing time left."""
        BAR_LENGTH = 10
        fraction = max(0.0, min(1.0, remaining / total))
        filled = round(BAR_LENGTH * fraction)
        empty = BAR_LENGTH - filled
        bar = "█" * filled + "░" * empty
        mins, secs = divmod(int(remaining), 60)
        return f"⏱ {bar} {mins}:{secs:02d} remaining"

    def _reset_expiry(self):
        """Called on each guess to sync with discord.py's internal timeout reset."""
        self._expiry = _time.monotonic() + HANGMAN_TIMEOUT_SECONDS

    def start_countdown(self):
        """Launch the background countdown task. Called after self.message is set."""
        if self._countdown_task is None:
            self._countdown_task = asyncio.create_task(self._countdown_loop())

    async def _countdown_loop(self):
        """Periodically update the embed footer with a timer bar."""
        try:
            while not self._game_over:
                await asyncio.sleep(5)
                if self._game_over or self.message is None:
                    break
                remaining = self._expiry - _time.monotonic()
                if remaining <= 0:
                    break
                timer_text = self._build_timer_bar(remaining, HANGMAN_TIMEOUT_SECONDS)
                try:
                    async with self._lock:
                        if self._game_over:
                            break
                        embed = self._build_game_embed()
                        embed.set_footer(text=timer_text)
                        await self.message.edit(embed=embed, view=self)
                except discord.HTTPException:
                    logger.debug("Hangman countdown: message edit failed, stopping timer")
                    break
        except asyncio.CancelledError:
            return

    def _cancel_countdown(self):
        if self._countdown_task and not self._countdown_task.done():
            self._countdown_task.cancel()

    def _make_letter_callback(self, letter_group: str):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("This isn't your game!"),
                    ephemeral=True,
                )
            async with self._lock:
                if self._game_over:
                    return
                await self._process_guess(interaction, letter_group)
        return callback

    async def _process_guess(self, interaction: discord.Interaction, letter_group: str):
        self._reset_expiry()
        letters = list(letter_group)
        self.guessed_letters.update(letters)

        btn = self.letter_buttons[letter_group]
        btn.disabled = True

        found = any(ch in self.word for ch in letters)
        if found:
            for ch in letters:
                if ch in self.word:
                    self.correct_letters.add(ch)
            btn.style = discord.ButtonStyle.success
        else:
            self.wrong_guesses.append(letter_group)
            btn.style = discord.ButtonStyle.danger

        word_letters = set(self.word)
        if word_letters.issubset(self.correct_letters):
            await self._end_game_win(interaction)
        elif len(self.wrong_guesses) >= self.max_wrong:
            await self._end_game_loss(interaction)
        else:
            embed = self._build_game_embed()
            remaining = self._expiry - _time.monotonic()
            embed.set_footer(text=self._build_timer_bar(remaining, HANGMAN_TIMEOUT_SECONDS))
            await safe_edit_interaction_message(interaction, embed=embed, view=self)

    def _current_multiplier(self) -> float:
        """Dynamic payout multiplier: full until halfway wrong, then decays
        linearly to 1.0x on the last allowed wrong guess (pure push)."""
        w = len(self.wrong_guesses)
        base = self.payout_mult
        if w <= self._half_wrong:
            return base
        last = self.max_wrong - 1
        if w >= last:
            return 1.0
        span = last - self._half_wrong
        step = w - self._half_wrong
        return base - (base - 1.0) * (step / span)

    def _compute_raw_payout(self, mult: float) -> int:
        """Total return (bet + profit). At mult == 1.0 the house edge is
        waived so the player truly pushes."""
        if mult <= 1.0 + 1e-9:
            return self.bet
        return int(self.bet * mult * (1 - HANGMAN_HOUSE_EDGE))

    def _get_display_word(self) -> str:
        return " ".join(ch if ch in self.correct_letters else "\\_" for ch in self.word)

    def _get_hangman_art(self) -> str:
        stages = HANGMAN_STAGE_MAP[self.difficulty]
        idx = min(len(self.wrong_guesses), len(stages) - 1)
        return HANGMAN_STAGES[stages[idx]]

    def _build_game_embed(self) -> discord.Embed:
        embed = discord.Embed(title="🔤 Hangman", colour=discord.Colour.blurple())
        art = self._get_hangman_art()
        display = self._get_display_word()
        wrong_str = ", ".join(self.wrong_guesses) if self.wrong_guesses else "None"
        diff_label = self.difficulty.capitalize()
        current_mult = self._current_multiplier()
        potential = self._compute_raw_payout(current_mult)
        decay_note = ""
        if len(self.wrong_guesses) > self._half_wrong and current_mult > 1.0:
            decay_note = " ⬇️"
        elif current_mult <= 1.0 + 1e-9 and len(self.wrong_guesses) > 0:
            decay_note = " (push)"
        embed.description = (
            f"**{self.ctx.author.display_name}** is playing Hangman!\n"
            f"**Bet:** {self.bet:,} | **Difficulty:** {diff_label} "
            f"(base {self.payout_mult}x → now {current_mult:.2f}x{decay_note})\n\n"
            f"```\n{art}\n```\n"
            f"**Word:** {display}\n\n"
            f"**Wrong:** {wrong_str} ({len(self.wrong_guesses)}/{self.max_wrong})\n"
            f"**Potential payout:** {potential:,} Bucks"
        )
        return embed

    async def _end_game_win(self, interaction: discord.Interaction):
        self._game_over = True
        self._cancel_countdown()
        self._disable_all_buttons()

        try:
            multiplier, penalties = await self.leaderboard_cog._get_winnings_multiplier(self.ctx.author.id)
            current_mult = self._current_multiplier()
            raw_payout = self._compute_raw_payout(current_mult)
            effective_profit = self.leaderboard_cog._apply_multiplier(raw_payout - self.bet, multiplier)
            total_return = self.bet + effective_profit
            add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, total_return)
            new_balance = add_result["new_balance"]

            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "hangman", True)
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="hangman",
                amount_delta=effective_profit,
                balance_before=self.deduct_result["previous_balance"],
                balance_after=new_balance,
                outcome=f"win_{self.difficulty}_{len(self.wrong_guesses)}_wrong",
            )

            is_push = effective_profit == 0
            is_big = effective_profit >= max(BIG_WIN_THRESHOLD, self.bet)
            if is_push:
                colour = discord.Colour.light_grey()
            elif is_big:
                colour = discord.Colour.gold()
            else:
                colour = discord.Colour.green()
            embed = discord.Embed(title="🔤 Hangman", colour=colour)
            prefix = f"{BIG_WIN_MESSAGE}\n\n" if is_big else ""
            if is_push:
                payout_line = (
                    f"**Solved on the last guess — you push!**\n"
                    f"Your {self.bet:,} Bucks have been returned."
                )
            else:
                payout_line = (
                    f"**You won {effective_profit:,} Bucks!** "
                    f"({current_mult:.2f}x payout)"
                )
            embed.description = (
                f"{prefix}**{self.ctx.author.display_name}** solved the word!\n\n"
                f"**Word:** {self.word}\n"
                f"**Wrong guesses:** {len(self.wrong_guesses)}/{self.max_wrong}\n\n"
                f"{payout_line}\n"
                f"**Wallet:** {new_balance:,}"
            )
            self.leaderboard_cog._append_penalty_notice(embed, multiplier, penalties)
            self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
            self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        except Exception:
            logger.exception("Hangman _end_game_win failed for user %s", self.ctx.author.id)
        finally:
            self.stop()

    async def _end_game_loss(self, interaction: discord.Interaction):
        self._game_over = True
        self._cancel_countdown()
        self._disable_all_buttons()

        try:
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "hangman", False)
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                game_key="hangman",
                amount_delta=-self.bet,
                balance_before=self.deduct_result["previous_balance"],
                balance_after=self.deduct_result["new_balance"],
                outcome=f"loss_{self.difficulty}_{len(self.wrong_guesses)}_wrong",
            )

            embed = discord.Embed(title="🔤 Hangman", colour=discord.Colour.red())
            art = HANGMAN_STAGES[7]  # death frame
            embed.description = (
                f"```\n{art}\n```\n"
                f"**{self.ctx.author.display_name}** was hanged!\n\n"
                f"**The word was:** {self.word}\n\n"
                f"You lost **{self.bet:,}** Bucks.\n"
                f"**Wallet:** {self.deduct_result['new_balance']:,}"
            )
            self.leaderboard_cog._append_rapid_gambling_warning(embed, audit_result["show_warning"])
            self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        except Exception:
            logger.exception("Hangman _end_game_loss failed for user %s", self.ctx.author.id)
        finally:
            self.stop()

    def _disable_all_buttons(self):
        for btn in self.letter_buttons.values():
            btn.disabled = True

    async def on_timeout(self):
        async with self._lock:
            if self._game_over:
                return
            self._game_over = True
            self._cancel_countdown()
            self._disable_all_buttons()
            try:
                await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "hangman", False)
                audit_result = await self.leaderboard_cog._record_audited_transaction(
                    user_id=self.ctx.author.id,
                    user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
                    game_key="hangman",
                    amount_delta=-self.bet,
                    balance_before=self.deduct_result["previous_balance"],
                    balance_after=self.deduct_result["new_balance"],
                    outcome=f"timeout_{self.difficulty}",
                )
                if self.message:
                    embed = discord.Embed(title="🔤 Hangman", colour=discord.Colour.dark_grey())
                    embed.description = (
                        f"**{self.ctx.author.display_name}** ran out of time!\n\n"
                        f"**The word was:** {self.word}\n\n"
                        f"You lost **{self.bet:,}** Bucks.\n"
                        f"**Wallet:** {self.deduct_result['new_balance']:,}"
                    )
                    self.leaderboard_cog._append_audit_footer(embed, audit_result["audit_id"])
                    await self.message.edit(embed=embed, view=self)
            except Exception:
                logger.exception("Hangman on_timeout failed for user %s", self.ctx.author.id)
            finally:
                self.stop()


# ── Scratch Card ─────────────────────────────────────────────────────────

class ScratchCardView(discord.ui.View):
    WILD_SYMBOL = "🃏"
    BINGO_HIT = "✅"
    BINGO_MISS = "🔴"

    def __init__(self, leaderboard_cog, ctx, bet: int, grid: list[str], deduct_result: dict, *, rng: random.Random,
                 tier_key: str = "bronze", tier_data: dict | None = None, outcome: dict | None = None):
        super().__init__(timeout=SCRATCH_TIMEOUT_SECONDS)
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.bet = bet
        self.grid = grid
        self.deduct_result = deduct_result
        self.outcome = outcome or {}  # pre-determined outcome from scratch_math
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()
        self.revealed: set[int] = set()
        self.tile_buttons: list[discord.ui.Button] = []
        self._rng = rng
        self.tier_key = tier_key
        self.tier_data = tier_data or {"min_bet": 1, "game_type": "matching", "paytable_mult": 1.0, "wilds": 0, "color": 0xCD7F32}

        self.game_type = self.tier_data.get("game_type", "matching")
        self.grid_size = self.tier_data.get("grid_size", SCRATCH_GRID_SIZE)
        # Determine grid dimensions
        if self.grid_size == 16:
            self.grid_cols, self.grid_rows = 4, 4
        else:
            self.grid_cols, self.grid_rows = 3, 3

        # Build tile buttons
        for i in range(self.grid_size):
            row_num = i // self.grid_cols
            btn = discord.ui.Button(
                label="❓",
                style=discord.ButtonStyle.secondary,
                custom_id=f"scratch_tile_{i}",
                row=row_num,
            )
            btn.callback = self._make_tile_callback(i)
            self.tile_buttons.append(btn)
            self.add_item(btn)

        # Quick-rip: add "Rip Strip N" buttons on the row after the grid
        if self.game_type == "quick_rip":
            rip_row = self.grid_rows  # row 3 for 3×3 grid
            for strip_idx in range(3):
                rip_btn = discord.ui.Button(
                    label=f"✂️ Strip {strip_idx + 1}",
                    style=discord.ButtonStyle.primary,
                    custom_id=f"scratch_rip_{strip_idx}",
                    row=rip_row,
                )
                rip_btn.callback = self._make_rip_callback(strip_idx)
                self.add_item(rip_btn)

        # Reveal All / Reveal Card button
        reveal_row = self.grid_rows + (1 if self.game_type == "quick_rip" else 0)
        reveal_btn = discord.ui.Button(
            label="🎫 Reveal All",
            style=discord.ButtonStyle.primary,
            custom_id="scratch_reveal_all",
            row=reveal_row,
        )
        reveal_btn.callback = self._reveal_all_callback
        self.add_item(reveal_btn)

    # ── Callbacks ─────────────────────────────────────────────────────────

    def _make_tile_callback(self, index: int):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ This isn't your scratch card!"),
                    ephemeral=True,
                )
            async with self._lock:
                if self._game_over or index in self.revealed:
                    return
                self.revealed.add(index)
                self.tile_buttons[index].label = self.grid[index]
                self.tile_buttons[index].style = discord.ButtonStyle.success
                self.tile_buttons[index].disabled = True

                if len(self.revealed) == self.grid_size:
                    await self._end_game(interaction)
                else:
                    embed = self._build_game_embed()
                    await safe_edit_interaction_message(interaction, embed=embed, view=self)
        return callback

    def _make_rip_callback(self, strip_idx: int):
        """Reveal an entire quick-rip strip at once."""
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ This isn't your scratch card!"),
                    ephemeral=True,
                )
            async with self._lock:
                if self._game_over:
                    return
                start = strip_idx * 3
                newly_revealed = False
                for i in range(start, start + 3):
                    if i not in self.revealed:
                        self.revealed.add(i)
                        self.tile_buttons[i].label = self.grid[i]
                        self.tile_buttons[i].style = discord.ButtonStyle.success
                        self.tile_buttons[i].disabled = True
                        newly_revealed = True
                if not newly_revealed:
                    return
                # Disable this strip's rip button
                for child in self.children:
                    if getattr(child, "custom_id", None) == f"scratch_rip_{strip_idx}":
                        child.disabled = True

                if len(self.revealed) == self.grid_size:
                    await self._end_game(interaction)
                else:
                    embed = self._build_game_embed()
                    await safe_edit_interaction_message(interaction, embed=embed, view=self)
        return callback

    async def _reveal_all_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your scratch card!"),
                ephemeral=True,
            )
        async with self._lock:
            if self._game_over:
                return
            for i in range(self.grid_size):
                if i not in self.revealed:
                    self.revealed.add(i)
                    self.tile_buttons[i].label = self.grid[i]
                    self.tile_buttons[i].style = discord.ButtonStyle.success
                    self.tile_buttons[i].disabled = True
            await self._end_game(interaction)

    # ── Display ───────────────────────────────────────────────────────────

    def _build_game_embed(self) -> discord.Embed:
        tier_label = self.tier_data.get("label", self.tier_key.title())
        title = f"🎫 Scratch Card — {tier_label}"
        embed = discord.Embed(title=title, colour=discord.Colour(self.tier_data.get("color", 0xCD7F32)))

        if self.game_type == "bingo":
            rows = []
            for r in range(self.grid_rows):
                row_str = " ".join(
                    self.grid[r * self.grid_cols + c] if (r * self.grid_cols + c) in self.revealed else "❓"
                    for c in range(self.grid_cols)
                )
                rows.append(row_str)
            embed.description = "\n".join(rows)
            embed.set_footer(text=f"Bet: {self.bet:,} Bucks · Reveal tiles to find ✅ hits — complete rows/cols/diagonals to win!")
        elif self.game_type == "quick_rip":
            rows = []
            for r in range(self.grid_rows):
                tiles = " ".join(
                    self.grid[r * 3 + c] if (r * 3 + c) in self.revealed else "❓"
                    for c in range(3)
                )
                rows.append(f"**Strip {r + 1}:** {tiles}")
            embed.description = "\n".join(rows)
            embed.set_footer(text=f"Bet: {self.bet:,} Bucks · Rip each strip or Reveal All — each strip wins independently!")
        else:
            rows = []
            for r in range(self.grid_rows):
                row_str = " ".join(
                    self.grid[r * 3 + c] if (r * 3 + c) in self.revealed else "❓"
                    for c in range(3)
                )
                rows.append(row_str)
            embed.description = "\n".join(rows)
            footer = f"Bet: {self.bet:,} Bucks · Scratch tiles or Reveal All!"
            if self.tier_data.get("wilds"):
                footer += " · 🃏 = Wild"
            embed.set_footer(text=footer)
        return embed

    # ── End game ─────────────────────────────────────────────────────────
    # Win detection is handled by the pre-determined outcome (self.outcome)
    # generated by utils/scratch_math.py. The grid is a presentation layer.

    async def _end_game(self, interaction: discord.Interaction | None):
        self._game_over = True
        for child in self.children:
            child.disabled = True

        paytable_mult = self.tier_data.get("paytable_mult", 1.0)
        multiplier, penalties = await self.leaderboard_cog._get_winnings_multiplier(self.ctx.author.id)

        # ── Calculate outcome from pre-determined result ──────────────────
        outcome = "loss"
        effective_profit = 0
        total_payout = 0
        result_text = ""
        audit_detail = ""
        winning_strip_indices: set[int] = set()

        if self.game_type == "bingo":
            lines = self.outcome.get("lines", 0)
            if lines > 0:
                payout_mult = SCRATCH_BINGO_PAYOUTS.get(lines, SCRATCH_BINGO_PAYOUTS[max(SCRATCH_BINGO_PAYOUTS)])
                base_profit = int(self.bet * payout_mult) - self.bet
                effective_profit = self.leaderboard_cog._apply_multiplier(base_profit, multiplier) if base_profit > 0 else base_profit
                total_payout = self.bet + effective_profit
                outcome = "win"
                result_text = f"🎯 **{lines} line{'s' if lines > 1 else ''}!** → **{payout_mult}x** payout!"
                audit_detail = f"_{lines}lines"

        elif self.game_type == "quick_rip":
            strip_wins = self.outcome.get("strip_wins", [])
            winning_strip_indices = {si for _, _, si in strip_wins}
            if strip_wins:
                raw_total = 0
                win_lines = []
                for sym, base_mult, strip_idx in strip_wins:
                    eff = base_mult * paytable_mult
                    strip_payout = int(eff * self.bet / 3)
                    raw_total += strip_payout
                    win_lines.append(f"Strip {strip_idx + 1}: {sym} × 3 → **{strip_payout:,}** Bucks")
                base_profit = raw_total - self.bet
                effective_profit = self.leaderboard_cog._apply_multiplier(base_profit, multiplier) if base_profit > 0 else base_profit
                total_payout = self.bet + effective_profit
                outcome = "win" if total_payout >= self.bet else "loss"
                result_text = "\n".join(win_lines)
                audit_detail = f"_{len(strip_wins)}strips"

        else:  # matching (bronze through platinum)
            wins = self.outcome.get("wins", [])
            all_match = self.outcome.get("all_match", False)
            all_match_bonus = self.tier_data.get("all_match_bonus", 0) if all_match else 0

            if wins:
                raw_total = 0
                win_parts = []
                for sym, base_mult in wins:
                    eff = base_mult * paytable_mult
                    if all_match_bonus:
                        eff *= all_match_bonus
                    raw_total += int(self.bet * eff)
                    win_parts.append(f"3× {sym} → **{eff:.1f}x**")
                base_profit = raw_total - self.bet
                effective_profit = self.leaderboard_cog._apply_multiplier(base_profit, multiplier) if base_profit > 0 else base_profit
                total_payout = self.bet + effective_profit
                outcome = "win"
                bonus_text = f" **(All-match ×{all_match_bonus} bonus!)**" if all_match_bonus else ""
                mult_text = f" *(tier ×{paytable_mult})*" if paytable_mult != 1.0 else ""
                result_text = " + ".join(win_parts) + mult_text + bonus_text
                win_syms = "+".join(sym for sym, _ in wins)
                audit_detail = f"_{win_syms}"

        # ── Settle funds ──────────────────────────────────────────────────
        if total_payout > 0:
            add_result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.ctx.author.id, total_payout)
            new_balance = add_result["new_balance"]
        else:
            new_balance = self.deduct_result["new_balance"]

        await self.leaderboard_cog.server_leaderboard.record_game_result(self.ctx.author.id, "scratch", outcome == "win")

        amount_delta = effective_profit if outcome == "win" else -self.bet
        audit_outcome = f"{outcome}_{self.tier_key}{audit_detail}"
        audit_result = await self.leaderboard_cog._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=self.leaderboard_cog._get_audit_identity(self.ctx.author),
            game_key="scratch",
            amount_delta=amount_delta,
            balance_before=self.deduct_result["previous_balance"],
            balance_after=new_balance,
            outcome=audit_outcome,
        )

        # ── Build result embed ────────────────────────────────────────────
        tier_label = self.tier_data.get("label", self.tier_key.title())
        embed = discord.Embed(title=f"🎫 Scratch Card — {tier_label} Result!")

        # Show full revealed grid
        if self.game_type == "bingo":
            rows = []
            for r in range(self.grid_rows):
                rows.append(" ".join(self.grid[r * self.grid_cols + c] for c in range(self.grid_cols)))
            embed.description = "\n".join(rows)
        elif self.game_type == "quick_rip":
            rows = []
            for r in range(self.grid_rows):
                tiles = " ".join(self.grid[r * 3 + c] for c in range(3))
                marker = "🎉" if r in winning_strip_indices else "❌"
                rows.append(f"{marker} **Strip {r + 1}:** {tiles}")
            embed.description = "\n".join(rows)
        else:
            rows = []
            for r in range(self.grid_rows):
                rows.append(" ".join(self.grid[r * 3 + c] for c in range(3)))
            embed.description = "\n".join(rows)

        # Scale the big-win threshold relative to bet size so high-roller tiers
        # don't fire "MASSIVE WIN" on routine wins (e.g. 2.7x on a 100k bet).
        effective_big_win_threshold = max(BIG_WIN_THRESHOLD, self.bet)
        if outcome == "win":
            if effective_profit >= effective_big_win_threshold:
                embed.colour = discord.Colour.gold()
                embed.description = f"{BIG_WIN_MESSAGE}\n\n{embed.description}"
            else:
                embed.colour = discord.Colour.green()
            embed.add_field(
                name="Result",
                value=f"🎉 {result_text}\nYou won **{total_payout:,}** Bucks (profit: +{effective_profit:,})\n💰 **Wallet:** {new_balance:,}",
                inline=False,
            )
            self.leaderboard_cog._append_penalty_notice(embed, multiplier, penalties)
        else:
            embed.colour = discord.Colour.red()
            if result_text:
                # quick_rip partial win that still netted a loss
                embed.add_field(
                    name="Result",
                    value=f"📉 {result_text}\nStrips won but didn't cover the bet. Lost **{self.bet - total_payout:,}** Bucks.\n💰 **Wallet:** {new_balance:,}",
                    inline=False,
                )
            else:
                loss_flavor = {
                    "bingo": "No complete lines.",
                    "quick_rip": "No strips matched.",
                }.get(self.game_type, "No matching set of 3.")
                embed.add_field(
                    name="Result",
                    value=f"📉 {loss_flavor} You lost **{self.bet:,}** Bucks.\n💰 **Wallet:** {new_balance:,}",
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
                for i in range(self.grid_size):
                    self.revealed.add(i)
                await self._end_game(None)

