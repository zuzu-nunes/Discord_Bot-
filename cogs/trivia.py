import asyncio
import html
import logging
import random
import time

from utils.rng import create_rng

logger = logging.getLogger(__name__)

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from utils.constants import DEFAULT_PROGRESS_BAR_LENGTH
from utils.embed_helpers import build_status_embed
from utils.interaction_helpers import safe_defer_interaction, safe_edit_interaction_message, safe_send_interaction_message
from utils.llm import check_model_loaded, generate_trivia_json
from utils.ServerLeaderboard import (
    TRIVIA_EASY_REWARD_AMOUNT,
    TRIVIA_HARD_REWARD_AMOUNT,
    TRIVIA_MEDIUM_REWARD_AMOUNT,
    TRIVIA_LOSS_PENALTY_AMOUNT,
    TRIVIA_STREAK_5_BONUS,
    TRIVIA_STREAK_10_BONUS,
    TRIVIA_STREAK_COOLDOWN_SECONDS,
    TRIVIA_TIMEOUT_SECONDS,
    TRIVIA_STEAL_WINDOW_SECONDS,
    RAPID_SPAM_COOLDOWN_THRESHOLD,
    RAPID_SPAM_PENALTY_MULTIPLIER,
    RAPID_SPAM_PENALTY_DURATION_SECONDS,
)

TRIVIA_COOLDOWN_SECONDS = 60
TRIVIA_ALL_COOLDOWN_SECONDS = 45
TRIVIA_PROGRESS_BAR_LENGTH = DEFAULT_PROGRESS_BAR_LENGTH
TRIVIA_PROGRESS_UPDATE_INTERVAL = 3


DISCORD_BUTTON_LABEL_MAX = 80


class TriviaButton(discord.ui.Button):
    def __init__(self, label: str, answer_index: int):
        # Truncate label to Discord's 80-char limit for display only
        display_label = label[:DISCORD_BUTTON_LABEL_MAX]
        super().__init__(label=display_label, style=discord.ButtonStyle.secondary)
        self.answer_index = answer_index

    async def callback(self, interaction: discord.Interaction):
        # Defer immediately so DB ops don't hit the 3-second interaction deadline.
        deferred = await safe_defer_interaction(interaction)
        if not deferred:
            logger.warning("TriviaButton: defer failed for user=%s answer_index=%s", interaction.user.id, self.answer_index)
        if self.view and isinstance(self.view, (TriviaView, TriviaAllView)):
            await self.view.handle_answer(interaction, self.answer_index, deferred=deferred)


class TriviaView(discord.ui.View):
    def __init__(
        self,
        trivia_cog,
        trivia_token: object,
        user_id: int,
        user_identity: dict,
        correct_answer: str,
        reward: int,
        question_text: str,
        category: str,
        difficulty: str,
        *,
        game_key: str = "trivia",
        embed_title: str = "Trivia Time!",
    ):
        super().__init__(timeout=TRIVIA_TIMEOUT_SECONDS + TRIVIA_STEAL_WINDOW_SECONDS)
        self.trivia_cog = trivia_cog
        self.leaderboard_cog = trivia_cog.lb
        self.trivia_token = trivia_token
        self.user_id = user_id
        self.user_identity = user_identity
        self.correct_answer = correct_answer
        self.game_key = game_key
        self.embed_title = embed_title
        self.answers: list[str] = []       # populated after buttons are added
        self.correct_index: int = -1       # set by set_answers()
        self.reward = reward
        self.question_text = question_text
        self.category = category
        self.difficulty = difficulty
        self.message: discord.Message | None = None
        self.started_at = time.monotonic()
        self._countdown_task: asyncio.Task | None = None
        self._result_processed = False
        self._phase_finalized = False
        self._steal_phase_active = False
        self._result_lock = asyncio.Lock()
        self._requester_penalty: int = 0
        self._requester_new_balance: int = 0
        self._requester_audit_id: str | None = None

    def set_answers(self, answers: list[str], correct_index: int):
        """Store the full answer list and the pre-computed correct index."""
        self.answers = answers
        self.correct_index = correct_index

    def _apply_warning_field(self, embed: discord.Embed, should_warn: bool):
        if not should_warn:
            return
        name, value = self.leaderboard_cog._select_random_gambling_warning()
        embed.add_field(
            name=name,
            value=value,
            inline=False,
        )

    async def _apply_loss_penalty(self) -> tuple[int, int]:
        stats = await self.leaderboard_cog.server_leaderboard.get_user_stats(self.user_id)
        penalty = TRIVIA_LOSS_PENALTY_AMOUNT
        # allow_negative: trivia loss always applies per economy rule 2
        result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.user_id, -penalty, allow_negative=True)
        new_balance = result["new_balance"] if result.get("success") else stats["currency"]
        return penalty, new_balance

    @staticmethod
    def _build_progress_bar(elapsed_seconds: float, total_seconds: float) -> str:
        if total_seconds <= 0:
            filled_length = 0
        else:
            progress = max(0.0, min(float(elapsed_seconds) / float(total_seconds), 1.0))
            filled_length = int(TRIVIA_PROGRESS_BAR_LENGTH * progress)

        filled_length = max(0, min(filled_length, TRIVIA_PROGRESS_BAR_LENGTH))
        return "█" * filled_length + "░" * (TRIVIA_PROGRESS_BAR_LENGTH - filled_length)

    def build_embed(self, remaining_seconds: float) -> discord.Embed:
        total_seconds = float(TRIVIA_TIMEOUT_SECONDS)
        remaining_seconds = max(0.0, min(float(remaining_seconds), total_seconds))
        elapsed_seconds = total_seconds - remaining_seconds
        bar = self._build_progress_bar(elapsed_seconds, total_seconds)
        display_seconds = max(0, int(remaining_seconds + 0.999))

        embed = discord.Embed(
            title=self.embed_title,
            description=(
                f"**{self.question_text}**\n\n"
                f"Time remaining: **{display_seconds}s**\n"
                f"`{bar}`"
            ),
            colour=discord.Colour.blurple(),
        )
        footer_parts = [
            f"Category: {self.category}",
            f"Difficulty: {self.difficulty.capitalize()}",
            f"Reward: {self.reward} Bucks",
            f"Miss penalty: {TRIVIA_LOSS_PENALTY_AMOUNT} Bucks",
            f"Timer: {TRIVIA_TIMEOUT_SECONDS}s + {TRIVIA_STEAL_WINDOW_SECONDS}s steal",
        ]
        if len(self.answers) > 4:
            footer_parts.insert(0, f"{len(self.answers)} options")
        embed.set_footer(text=" | ".join(footer_parts))
        return embed

    def build_steal_embed(self, remaining_seconds: float) -> discord.Embed:
        total_seconds = float(TRIVIA_STEAL_WINDOW_SECONDS)
        remaining_seconds = max(0.0, min(float(remaining_seconds), total_seconds))
        elapsed_seconds = total_seconds - remaining_seconds
        bar = self._build_progress_bar(elapsed_seconds, total_seconds)
        display_seconds = max(0, int(remaining_seconds + 0.999))

        penalty_line = (
            f"Requester lost **{self._requester_penalty}** Bucks. "
            if self._requester_penalty > 0
            else "Requester had no Bucks to lose. "
        )
        embed = discord.Embed(
            title="⚡ Steal Phase!",
            description=(
                f"**{self.question_text}**\n\n"
                f"{penalty_line}Anyone else can steal **{self.reward} Bucks**!\n"
                f"Steal timer: **{display_seconds}s**\n"
                f"`{bar}`"
            ),
            colour=discord.Colour.gold(),
        )
        embed.set_footer(
            text=(
                f"Category: {self.category} | "
                f"Difficulty: {self.difficulty.capitalize()} | Steal Reward: {self.reward} Bucks | "
                f"Wrong steal = no penalty | Steal Window: {TRIVIA_STEAL_WINDOW_SECONDS}s"
            )
        )
        return embed

    async def start_countdown(self):
        if self.message is None:
            return

        async def _run():
            try:
                while not self.is_finished():
                    if self._result_processed or self._phase_finalized:
                        return
                    elapsed_seconds = time.monotonic() - self.started_at
                    remaining_seconds = TRIVIA_TIMEOUT_SECONDS - elapsed_seconds
                    if remaining_seconds <= 0:
                        await self._enter_steal_phase()
                        return

                    if self.message is not None:
                        try:
                            await self.message.edit(embed=self.build_embed(remaining_seconds), view=self)
                        except (discord.NotFound, discord.HTTPException):
                            # Message gone — release slot immediately
                            self.stop()
                            await self.trivia_cog._release_trivia_slot(self.trivia_token)
                            return

                    await asyncio.sleep(min(TRIVIA_PROGRESS_UPDATE_INTERVAL, max(0.1, remaining_seconds)))
            except Exception:
                logger.exception("Trivia countdown task crashed — forcing cleanup")
                self.stop()
                await self.trivia_cog._release_trivia_slot(self.trivia_token)

        self._countdown_task = asyncio.create_task(_run())

    async def _enter_steal_phase(self):
        """Apply the timeout penalty to the requester, then open a steal window for everyone else."""
        async with self._result_lock:
            if self._result_processed or self._phase_finalized:
                return
            self._steal_phase_active = True

        try:
            # They timed out and are taking the loss penalty — break their streak
            self.trivia_cog._trivia_streaks[self.user_id] = 0

            penalty, new_balance = await self._apply_loss_penalty()
            self._requester_penalty = penalty
            self._requester_new_balance = new_balance
            await self.leaderboard_cog.server_leaderboard.record_game_result(self.user_id, self.game_key, False)
            requester_audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=self.user_id,
                user_identity=self.user_identity,
                game_key=self.game_key,
                amount_delta=-penalty,
                balance_before=new_balance + penalty,
                balance_after=new_balance,
                outcome="timeout_loss",
            )
            self._requester_audit_id = requester_audit_result["audit_id"]

            if self.message is not None:
                try:
                    await self.message.edit(embed=self.build_steal_embed(TRIVIA_STEAL_WINDOW_SECONDS), view=self)
                except (discord.NotFound, discord.HTTPException):
                    pass

            steal_phase_start = time.monotonic()

            async def _steal_countdown():
                try:
                    while not self.is_finished():
                        if self._phase_finalized:
                            return
                        elapsed = time.monotonic() - steal_phase_start
                        remaining = TRIVIA_STEAL_WINDOW_SECONDS - elapsed
                        if remaining <= 0:
                            await self._finalize_no_steal()
                            return

                        if self.message is not None:
                            try:
                                await self.message.edit(embed=self.build_steal_embed(remaining), view=self)
                            except (discord.NotFound, discord.HTTPException):
                                # Message gone — finalize immediately
                                await self._finalize_no_steal()
                                return

                        await asyncio.sleep(min(TRIVIA_PROGRESS_UPDATE_INTERVAL, max(0.1, remaining)))
                except Exception:
                    logger.exception("Steal countdown task crashed — forcing cleanup")
                    await self._finalize_no_steal()

            self._countdown_task = asyncio.create_task(_steal_countdown())
        except Exception:
            logger.exception("Failed to enter steal phase — releasing trivia slot")
            self.stop()
            await self.trivia_cog._release_trivia_slot(self.trivia_token)

    async def _finalize_no_steal(self):
        """End the game after the steal window expires with no successful steal."""
        async with self._result_lock:
            if self._phase_finalized:
                return
            self._phase_finalized = True
            self._result_processed = True

        try:
            for item in self.children:
                if isinstance(item, TriviaButton):
                    item.disabled = True
                    if item.answer_index == self.correct_index:
                        item.style = discord.ButtonStyle.success

            if self.message is not None:
                embed = self.build_steal_embed(0)
                embed.colour = discord.Colour.red()
                penalty = self._requester_penalty
                new_balance = self._requester_new_balance
                penalty_line = (
                    f"Requester lost **{penalty} Bot Bucks**. Balance: **{new_balance}**"
                    if penalty > 0
                    else f"Requester had no Bot Bucks to lose. Balance: **{new_balance}**"
                )
                embed.add_field(
                    name="Steal Phase Over",
                    value=f"Nobody stole the answer! The correct answer was **{self.correct_answer}**.\n{penalty_line}",
                    inline=False,
                )
                if self._requester_audit_id:
                    footer_text = embed.footer.text or ""
                    audit_text = f"Requester Transaction ID: {self._requester_audit_id}"
                    embed.set_footer(text=f"{footer_text} | {audit_text}" if footer_text else audit_text)
                try:
                    await self.message.edit(embed=embed, view=self)
                except (discord.NotFound, discord.HTTPException):
                    pass
        finally:
            self.stop()
            await self.trivia_cog._release_trivia_slot(self.trivia_token)

    async def handle_answer(self, interaction: discord.Interaction, answer_index: int, *, deferred: bool = True):
        async with self._result_lock:
            steal_active = self._steal_phase_active
        if steal_active:
            if interaction.user.id == self.user_id:
                if deferred:
                    return await safe_send_interaction_message(
                        interaction,
                        embed=build_status_embed("⚠️ You already had your chance! Others can now steal the reward."),
                        ephemeral=True,
                    )
                return
            await self._handle_steal_answer(interaction, answer_index)
        else:
            if interaction.user.id != self.user_id:
                if deferred:
                    return await safe_send_interaction_message(
                        interaction,
                        embed=build_status_embed("🚫 This is not your trivia question!"),
                        ephemeral=True,
                    )
                return
            await self._handle_requester_answer(interaction, answer_index)

    async def _handle_requester_answer(self, interaction: discord.Interaction, answer_index: int):
        logger.debug(
            "Trivia _handle_requester_answer: user=%s answer_index=%s correct_index=%s",
            interaction.user.id, answer_index, self.correct_index,
        )
        async with self._result_lock:
            already_handled = (
                self._result_processed or self._steal_phase_active or self._phase_finalized
            )
            if already_handled:
                logger.debug("Trivia _handle_requester_answer: already processed (result=%s steal=%s final=%s)",
                             self._result_processed, self._steal_phase_active, self._phase_finalized)
            else:
                self._result_processed = True
                self._phase_finalized = True

        if already_handled:
            # Send the ephemeral *outside* the lock so concurrent button clicks
            # aren't serialized on a Discord HTTP round-trip.
            await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("⏳ This trivia question is no longer active."),
                ephemeral=True,
            )
            return

        try:
            if self._countdown_task and not self._countdown_task.done():
                self._countdown_task.cancel()

            is_correct = answer_index == self.correct_index

            for item in self.children:
                if isinstance(item, TriviaButton):
                    item.disabled = True
                    if item.answer_index == self.correct_index:
                        item.style = discord.ButtonStyle.success
                    elif item.answer_index == answer_index and not is_correct:
                        item.style = discord.ButtonStyle.danger

            # Build a fresh embed from stored data to avoid stale interaction.message state
            embed = self.build_embed(0)

            if is_correct:
                current_streak = self.trivia_cog._trivia_streaks.get(self.user_id, 0) + 1
                self.trivia_cog._trivia_streaks[self.user_id] = current_streak

                now = time.time()
                cooldown_end = self.trivia_cog._trivia_streak_cooldowns.get(self.user_id, 0.0)
                on_cooldown = now < cooldown_end
                cooldown_remaining = max(0, int(cooldown_end - now))
                mins, secs = divmod(cooldown_remaining, 60)

                streak_text = ""
                bonus_payout = 0
                if current_streak == 10:
                    if on_cooldown:
                        streak_text = (
                            f"\n🔥 **10 in a row!** — streak cooldown active, "
                            f"no bonus this time ({mins}:{secs:02d} left)."
                        )
                    else:
                        bonus_payout = TRIVIA_STREAK_10_BONUS
                        self.trivia_cog._trivia_streak_cooldowns[self.user_id] = (
                            now + TRIVIA_STREAK_COOLDOWN_SECONDS
                        )
                        streak_text = (
                            f"\n🏆✨ **LEGENDARY TRIVIA STREAK!!** ✨🏆\n"
                            f"You got **10** right in a row and won a massive "
                            f"**{TRIVIA_STREAK_10_BONUS:,} Buck** bonus!"
                        )
                    # Reset either way — the round is complete
                    self.trivia_cog._trivia_streaks[self.user_id] = 0
                elif current_streak == 5:
                    if on_cooldown:
                        streak_text = (
                            f"\n🔥 Streak: **5/10** — streak cooldown active, "
                            f"no bonus ({mins}:{secs:02d} left). Keep going for **10**!"
                        )
                    else:
                        bonus_payout = TRIVIA_STREAK_5_BONUS
                        streak_text = (
                            f"\n🔥 **TRIVIA STREAK!** You got 5 right in a row "
                            f"and won a **{TRIVIA_STREAK_5_BONUS:,} Buck** bonus! "
                            f"Keep going for **10**..."
                        )
                elif current_streak < 5:
                    streak_text = f"\n🔥 Streak: **{current_streak}/5**"
                else:  # 6, 7, 8, 9
                    streak_text = f"\n🔥 Streak: **{current_streak}/10**"

                w_mult, w_penalties = await self.leaderboard_cog._get_winnings_multiplier(self.user_id)
                effective_reward = self.leaderboard_cog._apply_multiplier(self.reward, w_mult)
                # 📜 Pandora's Pact: 🎲 Trivia Frenzy doubles trivia rewards while active
                pact = self.leaderboard_cog.get_active_pact() if hasattr(self.leaderboard_cog, "get_active_pact") else None
                if pact and pact.get("event_key") == "trivia_2x":
                    effective_reward *= 2
                # Apply Intelligence bonus on top of the base trivia payout
                try:
                    from utils.rpg_stats import int_trivia_bonus_multiplier, get_effective_stat
                    rpg = await self.leaderboard_cog.server_leaderboard.get_rpg_stats(self.user_id)
                    int_mult = int_trivia_bonus_multiplier(
                        get_effective_stat(rpg, "intelligence", rpg.get("perks", []))
                    )
                    if int_mult > 1.0:
                        effective_reward = int(effective_reward * int_mult)
                except Exception:
                    logger.exception(
                        "Trivia INT bonus lookup failed for user=%s — awarding base reward",
                        self.user_id,
                    )

                total_payout = effective_reward + bonus_payout
                result = await self.leaderboard_cog.server_leaderboard.modify_currency(self.user_id, total_payout)

                await self.leaderboard_cog.server_leaderboard.record_game_result(self.user_id, self.game_key, True)
                audit_result = await self.leaderboard_cog._record_audited_transaction(
                    user_id=self.user_id,
                    user_identity=self.leaderboard_cog._get_audit_identity(interaction.user),
                    game_key=self.game_key,
                    amount_delta=total_payout,
                    balance_before=result["previous_balance"],
                    balance_after=result["new_balance"],
                    outcome="win",
                )
                try:
                    await self.leaderboard_cog.server_leaderboard.award_rpg_xp(self.user_id, 15)
                except Exception:
                    logger.exception(
                        "Trivia RPG XP award failed for user=%s — currency already paid out",
                        self.user_id,
                    )
                embed.colour = discord.Colour.gold() if bonus_payout == TRIVIA_STREAK_10_BONUS else discord.Colour.green()
                embed.add_field(
                    name="Correct!",
                    value=f"You won **{effective_reward} Bot Bucks**!\nWallet: **{result['new_balance']}**{streak_text}\n🔮 **+15 RPG XP**",
                    inline=False,
                )
                self.leaderboard_cog._append_penalty_notice(embed, w_mult, w_penalties)
            else:
                # 🛟 Streak Saver: if the user has one and their current streak is ≥ 3,
                # auto-consume it instead of resetting the streak. Penalty is still applied.
                current_streak = int(self.trivia_cog._trivia_streaks.get(self.user_id, 0))
                streak_saved = False
                if current_streak >= 3:
                    streak_saved = await self.leaderboard_cog.server_leaderboard.consume_inventory_item(
                        self.user_id, "streak_save"
                    )
                if not streak_saved:
                    self.trivia_cog._trivia_streaks[self.user_id] = 0

                penalty, new_balance = await self._apply_loss_penalty()
                await self.leaderboard_cog.server_leaderboard.record_game_result(self.user_id, self.game_key, False)
                audit_result = await self.leaderboard_cog._record_audited_transaction(
                    user_id=self.user_id,
                    user_identity=self.leaderboard_cog._get_audit_identity(interaction.user),
                    game_key=self.game_key,
                    amount_delta=-penalty,
                    balance_before=new_balance + penalty,
                    balance_after=new_balance,
                    outcome="loss_streak_saved" if streak_saved else "loss",
                )
                embed.colour = discord.Colour.red()
                penalty_line = (
                    f"You lost **{penalty} Bot Bucks**.\nWallet: **{new_balance}**"
                    if penalty > 0
                    else f"You had no Bot Bucks to lose.\nBalance: **{new_balance}**"
                )
                streak_save_line = (
                    f"\n🛟 **Streak Saver consumed!** Your streak of **{current_streak}** is preserved."
                    if streak_saved else ""
                )
                embed.add_field(
                    name="Incorrect!",
                    value=f"The right answer was **{self.correct_answer}**.\n{penalty_line}{streak_save_line}",
                    inline=False,
                )

            self._apply_warning_field(embed, audit_result["show_warning"])
            footer_text = embed.footer.text or ""
            audit_text = f"Requester Transaction ID: {audit_result['audit_id']}"
            embed.set_footer(text=f"{footer_text} | {audit_text}" if footer_text else audit_text)
            # Primary: resolve the deferred interaction via the interaction endpoint
            edit_result = await safe_edit_interaction_message(interaction, embed=embed, view=self)
            if edit_result is None:
                # Fallback: interaction endpoint failed — edit message directly
                logger.warning("Trivia requester answer: interaction edit failed, falling back to message.edit()")
                try:
                    if self.message is not None:
                        await self.message.edit(embed=embed, view=self)
                except (discord.NotFound, discord.HTTPException):
                    logger.warning("Trivia requester answer: message.edit() fallback also failed")
        finally:
            self.stop()
            await self.trivia_cog._release_trivia_slot(self.trivia_token)

    async def _handle_steal_answer(self, interaction: discord.Interaction, answer_index: int):
        if answer_index != self.correct_index:
            await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ Wrong answer — but no penalty for you! The steal window is still open."),
                ephemeral=True,
            )
            return

        async with self._result_lock:
            already_stolen = self._phase_finalized
            if not already_stolen:
                self._phase_finalized = True
                self._result_processed = True

        if already_stolen:
            await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("⚠️ Someone else already stole it!"),
                ephemeral=True,
            )
            return

        try:
            if self._countdown_task and not self._countdown_task.done():
                self._countdown_task.cancel()

            stealer_user_id = interaction.user.id
            stealer_identity = self.leaderboard_cog._get_audit_identity(interaction.user)

            for item in self.children:
                if isinstance(item, TriviaButton):
                    item.disabled = True
                    if item.answer_index == self.correct_index:
                        item.style = discord.ButtonStyle.success

            s_mult, s_penalties = await self.leaderboard_cog._get_winnings_multiplier(stealer_user_id)
            effective_steal_reward = self.leaderboard_cog._apply_multiplier(self.reward, s_mult)
            result = await self.leaderboard_cog.server_leaderboard.modify_currency(stealer_user_id, effective_steal_reward)
            await self.leaderboard_cog.server_leaderboard.record_game_result(stealer_user_id, self.game_key, True)
            stealer_audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=stealer_user_id,
                user_identity=stealer_identity,
                game_key=self.game_key,
                amount_delta=effective_steal_reward,
                balance_before=result["previous_balance"],
                balance_after=result["new_balance"],
                outcome="steal_win",
            )

            embed = self.build_steal_embed(0)
            embed.colour = discord.Colour.green()
            embed.add_field(
                name="Stolen!",
                value=(
                    f"{interaction.user.mention} stole the answer and won **{effective_steal_reward} Bot Bucks**!\n"
                    f"Wallet: **{result['new_balance']}**"
                ),
                inline=False,
            )
            self.leaderboard_cog._append_penalty_notice(embed, s_mult, s_penalties)
            self._apply_warning_field(embed, stealer_audit_result["show_warning"])

            footer_text = embed.footer.text or ""
            audit_parts = []
            if self._requester_audit_id:
                audit_parts.append(f"Requester Transaction ID: {self._requester_audit_id}")
            audit_parts.append(f"Stealer Transaction ID: {stealer_audit_result['audit_id']}")
            audit_text = " | ".join(audit_parts)
            embed.set_footer(text=f"{footer_text} | {audit_text}" if footer_text else audit_text)

            edit_result = await safe_edit_interaction_message(interaction, embed=embed, view=self)
            if edit_result is None:
                logger.warning("Trivia steal answer: interaction edit failed, falling back to message.edit()")
                try:
                    if self.message is not None:
                        await self.message.edit(embed=embed, view=self)
                except (discord.NotFound, discord.HTTPException):
                    logger.warning("Trivia steal answer: message.edit() fallback also failed")
        finally:
            self.stop()
            await self.trivia_cog._release_trivia_slot(self.trivia_token)

    async def on_timeout(self):
        if self._countdown_task and not self._countdown_task.done():
            self._countdown_task.cancel()

        await self._finalize_no_steal()


class TriviaAllView(discord.ui.View):
    """Open trivia — anyone can answer, no steal phase, no miss penalty."""

    def __init__(
        self,
        trivia_cog,
        trivia_token: object,
        correct_answer: str,
        reward: int,
        question_text: str,
        category: str,
        difficulty: str,
        *,
        game_key: str = "triviaall",
        embed_title: str = "🌐 Everyone Trivia!",
    ):
        super().__init__(timeout=TRIVIA_TIMEOUT_SECONDS)
        self.trivia_cog = trivia_cog
        self.leaderboard_cog = trivia_cog.lb
        self.trivia_token = trivia_token
        self.correct_answer = correct_answer
        self.game_key = game_key
        self.embed_title = embed_title
        self.answers: list[str] = []
        self.correct_index: int = -1
        self.reward = reward
        self.question_text = question_text
        self.category = category
        self.difficulty = difficulty
        self.message: discord.Message | None = None
        self.started_at = time.monotonic()
        self._countdown_task: asyncio.Task | None = None
        self._result_processed = False
        self._result_lock = asyncio.Lock()
        self._guessed_users: set[int] = set()

    def set_answers(self, answers: list[str], correct_index: int):
        """Store the full answer list and the pre-computed correct index."""
        self.answers = answers
        self.correct_index = correct_index

    def _apply_warning_field(self, embed: discord.Embed, should_warn: bool):
        if not should_warn:
            return
        name, value = self.leaderboard_cog._select_random_gambling_warning()
        embed.add_field(name=name, value=value, inline=False)

    @staticmethod
    def _build_progress_bar(elapsed_seconds: float, total_seconds: float) -> str:
        if total_seconds <= 0:
            filled_length = 0
        else:
            progress = max(0.0, min(float(elapsed_seconds) / float(total_seconds), 1.0))
            filled_length = int(TRIVIA_PROGRESS_BAR_LENGTH * progress)
        filled_length = max(0, min(filled_length, TRIVIA_PROGRESS_BAR_LENGTH))
        return "█" * filled_length + "░" * (TRIVIA_PROGRESS_BAR_LENGTH - filled_length)

    def build_embed(self, remaining_seconds: float) -> discord.Embed:
        total_seconds = float(TRIVIA_TIMEOUT_SECONDS)
        remaining_seconds = max(0.0, min(float(remaining_seconds), total_seconds))
        elapsed_seconds = total_seconds - remaining_seconds
        bar = self._build_progress_bar(elapsed_seconds, total_seconds)
        display_seconds = max(0, int(remaining_seconds + 0.999))
        embed = discord.Embed(
            title=self.embed_title,
            description=(
                f"**{self.question_text}**\n\n"
                f"Time remaining: **{display_seconds}s**\n"
                f"`{bar}`"
            ),
            colour=discord.Colour.blurple(),
        )
        footer_parts = [
            f"Category: {self.category}",
            f"Difficulty: {self.difficulty.capitalize()}",
            f"Reward: {self.reward} Bucks",
            "No miss penalty",
            "Anyone can answer!",
            f"Timer: {TRIVIA_TIMEOUT_SECONDS}s",
        ]
        if len(self.answers) > 4:
            footer_parts.insert(0, f"{len(self.answers)} options")
        embed.set_footer(text=" | ".join(footer_parts))
        return embed

    async def start_countdown(self):
        if self.message is None:
            return

        async def _run():
            try:
                while not self.is_finished():
                    if self._result_processed:
                        return
                    elapsed_seconds = time.monotonic() - self.started_at
                    remaining_seconds = TRIVIA_TIMEOUT_SECONDS - elapsed_seconds
                    if remaining_seconds <= 0:
                        await self._finalize_timeout()
                        return
                    if self.message is not None:
                        try:
                            await self.message.edit(embed=self.build_embed(remaining_seconds), view=self)
                        except (discord.NotFound, discord.HTTPException):
                            # Message gone — finalize immediately
                            await self._finalize_timeout()
                            return
                    await asyncio.sleep(min(TRIVIA_PROGRESS_UPDATE_INTERVAL, max(0.1, remaining_seconds)))
            except Exception:
                logger.exception("TriviaAll countdown task crashed — forcing cleanup")
                self.stop()
                await self.trivia_cog._release_trivia_slot(self.trivia_token)

        self._countdown_task = asyncio.create_task(_run())

    async def _finalize_timeout(self):
        async with self._result_lock:
            if self._result_processed:
                return
            self._result_processed = True

        try:
            if self._countdown_task and not self._countdown_task.done():
                self._countdown_task.cancel()

            for item in self.children:
                if isinstance(item, TriviaButton):
                    item.disabled = True
                    if item.answer_index == self.correct_index:
                        item.style = discord.ButtonStyle.success

            if self.message is not None:
                embed = self.build_embed(0)
                embed.colour = discord.Colour.red()
                embed.add_field(
                    name="Time's Up!",
                    value=f"Nobody answered in time! The correct answer was **{self.correct_answer}**.\nNo penalty applied.",
                    inline=False,
                )
                try:
                    await self.message.edit(embed=embed, view=self)
                except (discord.NotFound, discord.HTTPException):
                    pass
        finally:
            self.stop()
            await self.trivia_cog._release_trivia_slot(self.trivia_token)

    async def handle_answer(self, interaction: discord.Interaction, answer_index: int, *, deferred: bool = True):
        # Decide outcome under the lock, then do any HTTP replies *outside* the
        # lock so concurrent button clicks don't serialize on Discord round-trips.
        reply_embed: discord.Embed | None = None
        is_correct_winner = False
        async with self._result_lock:
            if self._result_processed:
                reply_embed = build_status_embed("⚠️ Someone else already got it!")
            elif interaction.user.id in self._guessed_users:
                reply_embed = build_status_embed("❌ You already guessed! Each player only gets one attempt.")
            else:
                self._guessed_users.add(interaction.user.id)
                if answer_index != self.correct_index:
                    reply_embed = build_status_embed("❌ Wrong answer! You've used your one guess.")
                else:
                    self._result_processed = True
                    is_correct_winner = True

        if not is_correct_winner:
            if deferred and reply_embed is not None:
                await safe_send_interaction_message(
                    interaction,
                    embed=reply_embed,
                    ephemeral=True,
                )
            return

        try:
            if self._countdown_task and not self._countdown_task.done():
                self._countdown_task.cancel()

            winner_id = interaction.user.id
            winner_identity = self.leaderboard_cog._get_audit_identity(interaction.user)

            for item in self.children:
                if isinstance(item, TriviaButton):
                    item.disabled = True
                    if item.answer_index == self.correct_index:
                        item.style = discord.ButtonStyle.success

            w_mult, w_penalties = await self.leaderboard_cog._get_winnings_multiplier(winner_id)
            effective_reward = self.leaderboard_cog._apply_multiplier(self.reward, w_mult)
            # Apply Intelligence bonus on top of the base trivia payout
            try:
                from utils.rpg_stats import int_trivia_bonus_multiplier, get_effective_stat
                rpg = await self.leaderboard_cog.server_leaderboard.get_rpg_stats(winner_id)
                int_mult = int_trivia_bonus_multiplier(
                    get_effective_stat(rpg, "intelligence", rpg.get("perks", []))
                )
                if int_mult > 1.0:
                    effective_reward = int(effective_reward * int_mult)
            except Exception:
                logger.exception(
                    "TriviaAll INT bonus lookup failed for user=%s — awarding base reward",
                    winner_id,
                )
            result = await self.leaderboard_cog.server_leaderboard.modify_currency(winner_id, effective_reward)
            await self.leaderboard_cog.server_leaderboard.record_game_result(winner_id, self.game_key, True)
            audit_result = await self.leaderboard_cog._record_audited_transaction(
                user_id=winner_id,
                user_identity=winner_identity,
                game_key=self.game_key,
                amount_delta=effective_reward,
                balance_before=result["previous_balance"],
                balance_after=result["new_balance"],
                outcome="win",
            )
            try:
                await self.leaderboard_cog.server_leaderboard.award_rpg_xp(winner_id, 15)
            except Exception:
                logger.exception(
                    "TriviaAll RPG XP award failed for user=%s — currency already paid out",
                    winner_id,
                )

            # Build fresh embed to avoid stale interaction.message state
            embed = self.build_embed(0)
            embed.colour = discord.Colour.green()
            embed.add_field(
                name="Correct!",
                value=(
                    f"{interaction.user.mention} got it first and won **{effective_reward} Bot Bucks**!\n"
                    f"Wallet: **{result['new_balance']}**\n🔮 **+15 RPG XP**"
                ),
                inline=False,
            )
            self.leaderboard_cog._append_penalty_notice(embed, w_mult, w_penalties)
            self._apply_warning_field(embed, audit_result["show_warning"])
            footer_text = embed.footer.text or ""
            audit_text = f"Winner Transaction ID: {audit_result['audit_id']}"
            embed.set_footer(text=f"{footer_text} | {audit_text}" if footer_text else audit_text)

            edit_result = await safe_edit_interaction_message(interaction, embed=embed, view=self)
            if edit_result is None:
                logger.warning("TriviaAll answer: interaction edit failed, falling back to message.edit()")
                try:
                    if self.message is not None:
                        await self.message.edit(embed=embed, view=self)
                except (discord.NotFound, discord.HTTPException):
                    logger.warning("TriviaAll answer: message.edit() fallback also failed")
        finally:
            self.stop()
            await self.trivia_cog._release_trivia_slot(self.trivia_token)

    async def on_timeout(self):
        if self._countdown_task and not self._countdown_task.done():
            self._countdown_task.cancel()
        await self._finalize_timeout()


class Trivia(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._rng = create_rng()
        self._trivia_cooldowns = {}
        self._triviaall_cooldowns = {}
        self._aitrivia_cooldowns = {}
        self._aitriviaall_cooldowns = {}
        self._trivia_streaks = {}
        self._trivia_streak_cooldowns: dict[int, float] = {}
        self._trivia_state_lock = asyncio.Lock()
        self._active_trivia_token = None

    def reset_trivia_cooldown(self, user_id: int | None = None) -> int:
        """Reset trivia cooldown. If user_id is None, reset all. Returns count cleared."""
        if user_id is not None:
            removed = 1 if self._trivia_cooldowns.pop(user_id, None) is not None else 0
            return removed
        count = len(self._trivia_cooldowns)
        self._trivia_cooldowns.clear()
        return count

    def reset_triviaall_cooldown(self, user_id: int | None = None) -> int:
        """Reset triviaall cooldown. If user_id is None, reset all. Returns count cleared."""
        if user_id is not None:
            removed = 1 if self._triviaall_cooldowns.pop(user_id, None) is not None else 0
            return removed
        count = len(self._triviaall_cooldowns)
        self._triviaall_cooldowns.clear()
        return count

    def reset_aitrivia_cooldown(self, user_id: int | None = None) -> int:
        """Reset aitrivia cooldown. If user_id is None, reset all. Returns count cleared."""
        if user_id is not None:
            removed = 1 if self._aitrivia_cooldowns.pop(user_id, None) is not None else 0
            return removed
        count = len(self._aitrivia_cooldowns)
        self._aitrivia_cooldowns.clear()
        return count

    def reset_aitriviaall_cooldown(self, user_id: int | None = None) -> int:
        """Reset aitriviaall cooldown. If user_id is None, reset all. Returns count cleared."""
        if user_id is not None:
            removed = 1 if self._aitriviaall_cooldowns.pop(user_id, None) is not None else 0
            return removed
        count = len(self._aitriviaall_cooldowns)
        self._aitriviaall_cooldowns.clear()
        return count

    @commands.Cog.listener()
    async def on_ready(self):
        if self.bot.get_cog('Leaderboard') is None:
            logger.error(
                "%s cog requires Leaderboard cog but it is not loaded. "
                "Commands will not function correctly.",
                self.__class__.__name__,
            )

    async def cog_check(self, ctx):
        lb = self.bot.get_cog("Leaderboard")
        if lb and lb._is_high_roller_channel(ctx.channel):
            await lb._send_response(ctx, "❌ This command is not available in the **High Roller Club**. This channel is for high-stakes gambling only!")
            return False
        return True

    @property
    def lb(self):
        """Shortcut to the Leaderboard cog (loaded before this cog)."""
        return self.bot.get_cog('Leaderboard')

    async def _claim_trivia_slot(self) -> object | None:
        async with self._trivia_state_lock:
            if self._active_trivia_token is not None:
                return None

            token = object()
            self._active_trivia_token = token
            return token

    async def _release_trivia_slot(self, token: object | None):
        if token is None:
            return

        async with self._trivia_state_lock:
            if self._active_trivia_token is token:
                self._active_trivia_token = None

    @staticmethod
    def _get_trivia_reward_for_difficulty(difficulty: str) -> int:
        difficulty_key = (difficulty or "").strip().lower()
        if difficulty_key == "hard":
            return TRIVIA_HARD_REWARD_AMOUNT
        if difficulty_key == "medium":
            return TRIVIA_MEDIUM_REWARD_AMOUNT
        return TRIVIA_EASY_REWARD_AMOUNT

    @commands.hybrid_command(name='trivia', aliases=['t','T'])
    async def trivia(self, ctx, *, subcommand: str = None):
        """Start a single-player trivia question for Bucks, with cooldowns and streak bonuses."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return

        # Admin-only kill subcommand: force-clear a stuck trivia lock without
        # restarting the bot. Usage: !trivia kill
        if subcommand and subcommand.strip().lower() == "kill":
            if not lb._is_admin_user(ctx.author.id):
                return await lb._send_response(ctx, "❌ Only admins can use `!trivia kill`.")
            async with self._trivia_state_lock:
                was_active = self._active_trivia_token is not None
                self._active_trivia_token = None
            if was_active:
                return await lb._send_response(
                    ctx, "✅ Trivia lock force-cleared. The stuck session has been killed — players can start a new question now."
                )
            else:
                return await lb._send_response(ctx, "ℹ️ No active trivia session to kill.")

        if not await lb._check_game_enabled(ctx, "trivia"):
            return

        trivia_token = await self._claim_trivia_slot()
        if trivia_token is None:
            embed = discord.Embed(title="🔒 Trivia Busy", colour=discord.Colour.orange())
            embed.description = "A trivia question is already in progress. Wait for it to finish (or be stolen) before starting a new one."
            return await lb._send_response(ctx, embed=embed)

        now = time.time()
        last_used = self._trivia_cooldowns.get(ctx.author.id, 0)
        if now - last_used < TRIVIA_COOLDOWN_SECONDS:
            remaining = int(TRIVIA_COOLDOWN_SECONDS - (now - last_used))
            await self._release_trivia_slot(trivia_token)
            spam_penalty_applied = await lb._check_and_maybe_apply_spam_penalty(ctx.author.id)
            embed = discord.Embed(title="⏳ Trivia on Cooldown", colour=discord.Colour.orange())
            embed.description = f"Please wait **{remaining}s** before requesting another trivia question!"
            if spam_penalty_applied:
                embed.add_field(
                    name="⚠️ Spam Penalty Applied!",
                    value=(
                        f"You hit the trivia cooldown **{RAPID_SPAM_COOLDOWN_THRESHOLD}** times in under a minute.\n"
                        f"Your winnings are reduced to **{int(RAPID_SPAM_PENALTY_MULTIPLIER * 100)}%** "
                        f"for the next **{RAPID_SPAM_PENALTY_DURATION_SECONDS // 60} minutes**."
                    ),
                    inline=False,
                )
            stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
            current_balance = stats["currency"]
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="trivia",
                amount_delta=0,
                balance_before=current_balance,
                balance_after=current_balance,
                outcome="cooldown_no_outcome",
            )
            lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
            lb._append_audit_footer(embed, audit_result["audit_id"])
            return await lb._send_response(ctx, embed=embed)

        # `handed_off_to_view` flips true once the View's countdown task is in
        # flight — at that point the View owns the slot's lifecycle. Until then,
        # any exception in setup must release the slot here or it wedges trivia.
        handed_off_to_view = False
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get("https://opentdb.com/api.php?amount=1&type=multiple") as resp:
                    if resp.status != 200:
                        return await lb._send_response(ctx, "⚠️ The Trivia API is currently down. Try again later!")
                    data = await resp.json()

            if not data or data.get("response_code", 0) != 0 or not data.get("results"):
                return await lb._send_response(ctx, "⚠️ Could not fetch a trivia question. Try again later!")

            question_data = data["results"][0]
            question_text = html.unescape(question_data["question"])
            correct = html.unescape(question_data["correct_answer"])
            incorrect = [html.unescape(ans) for ans in question_data["incorrect_answers"]]
            difficulty = question_data["difficulty"]
            reward = self._get_trivia_reward_for_difficulty(difficulty)

            answers = incorrect + [correct]
            correct_original_idx = len(incorrect)
            order = list(range(len(answers)))
            self._rng.shuffle(order)
            answers = [answers[i] for i in order]
            correct_idx = order.index(correct_original_idx)

            view = TriviaView(
                self,
                trivia_token,
                ctx.author.id,
                lb._get_audit_identity(ctx.author),
                correct,
                reward=reward,
                question_text=question_text,
                category=question_data["category"],
                difficulty=difficulty,
            )
            view.set_answers(answers, correct_idx)
            for idx, ans in enumerate(answers):
                view.add_item(TriviaButton(label=ans, answer_index=idx))

            msg = await lb._send_response(ctx, embed=view.build_embed(TRIVIA_TIMEOUT_SECONDS), view=view)
            view.message = msg
            # Combo-bonus failures must not wedge the slot — log and continue.
            try:
                casino = self.bot.get_cog('Casino')
                if casino:
                    count, bonus = await casino.track_combo_external(ctx.author.id, "trivia")
                    if bonus > 0:
                        await lb.server_leaderboard.modify_currency(ctx.author.id, bonus)
            except Exception:
                logger.exception("Trivia combo bonus failed for user=%s — continuing setup", ctx.author.id)
            await view.start_countdown()
            # Stamp the cooldown only once the countdown task is in flight, so
            # a crash during setup doesn't burn the user's cooldown.
            self._trivia_cooldowns[ctx.author.id] = now
            handed_off_to_view = True
        finally:
            if not handed_off_to_view:
                await self._release_trivia_slot(trivia_token)

    @commands.hybrid_command(name='triviaall', aliases=['ta', 'TA'])
    async def triviaall(self, ctx):
        """Start an open trivia question where anyone can answer first for the reward."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "triviaall"):
            return

        trivia_token = await self._claim_trivia_slot()
        if trivia_token is None:
            embed = discord.Embed(title="🔒 Trivia Busy", colour=discord.Colour.orange())
            embed.description = "A trivia question is already in progress. Wait for it to finish before starting a new one."
            return await lb._send_response(ctx, embed=embed)

        now = time.time()
        last_used = self._triviaall_cooldowns.get(ctx.author.id, 0)
        if now - last_used < TRIVIA_ALL_COOLDOWN_SECONDS:
            remaining = int(TRIVIA_ALL_COOLDOWN_SECONDS - (now - last_used))
            await self._release_trivia_slot(trivia_token)
            spam_penalty_applied = await lb._check_and_maybe_apply_spam_penalty(ctx.author.id)
            embed = discord.Embed(title="⏳ Trivia on Cooldown", colour=discord.Colour.orange())
            embed.description = f"Please wait **{remaining}s** before starting another everyone trivia!"
            if spam_penalty_applied:
                embed.add_field(
                    name="⚠️ Spam Penalty Applied!",
                    value=(
                        f"You hit the trivia cooldown **{RAPID_SPAM_COOLDOWN_THRESHOLD}** times in under a minute.\n"
                        f"Your winnings are reduced to **{int(RAPID_SPAM_PENALTY_MULTIPLIER * 100)}%** "
                        f"for the next **{RAPID_SPAM_PENALTY_DURATION_SECONDS // 60} minutes**."
                    ),
                    inline=False,
                )
            stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
            current_balance = stats["currency"]
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="triviaall",
                amount_delta=0,
                balance_before=current_balance,
                balance_after=current_balance,
                outcome="cooldown_no_outcome",
            )
            lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
            lb._append_audit_footer(embed, audit_result["audit_id"])
            return await lb._send_response(ctx, embed=embed)

        handed_off_to_view = False
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get("https://opentdb.com/api.php?amount=1&type=multiple") as resp:
                    if resp.status != 200:
                        return await lb._send_response(ctx, "⚠️ The Trivia API is currently down. Try again later!")
                    data = await resp.json()

            if not data or data.get("response_code", 0) != 0 or not data.get("results"):
                return await lb._send_response(ctx, "⚠️ Could not fetch a trivia question. Try again later!")

            question_data = data["results"][0]
            question_text = html.unescape(question_data["question"])
            correct = html.unescape(question_data["correct_answer"])
            incorrect = [html.unescape(ans) for ans in question_data["incorrect_answers"]]
            difficulty = question_data["difficulty"]
            reward = self._get_trivia_reward_for_difficulty(difficulty)

            answers = incorrect + [correct]
            correct_original_idx = len(incorrect)
            order = list(range(len(answers)))
            self._rng.shuffle(order)
            answers = [answers[i] for i in order]
            correct_idx = order.index(correct_original_idx)

            view = TriviaAllView(
                self,
                trivia_token,
                correct,
                reward=reward,
                question_text=question_text,
                category=question_data["category"],
                difficulty=difficulty,
            )
            view.set_answers(answers, correct_idx)
            for idx, ans in enumerate(answers):
                view.add_item(TriviaButton(label=ans, answer_index=idx))

            msg = await lb._send_response(ctx, embed=view.build_embed(TRIVIA_TIMEOUT_SECONDS), view=view)
            view.message = msg
            try:
                casino = self.bot.get_cog('Casino')
                if casino:
                    count, bonus = await casino.track_combo_external(ctx.author.id, "triviaall")
                    if bonus > 0:
                        await lb.server_leaderboard.modify_currency(ctx.author.id, bonus)
            except Exception:
                logger.exception("TriviaAll combo bonus failed for user=%s — continuing setup", ctx.author.id)
            await view.start_countdown()
            self._triviaall_cooldowns[ctx.author.id] = now
            handed_off_to_view = True
        finally:
            if not handed_off_to_view:
                await self._release_trivia_slot(trivia_token)


    # ------------------------------------------------------------------
    # AI Trivia helpers
    # ------------------------------------------------------------------

    async def _pulse_ai_status(self, status_msg, start_time: float, stop_event: asyncio.Event):
        """Background task: update the generating embed every 5s with elapsed time and model status."""
        model_is_loaded = False
        while not stop_event.is_set():
            await asyncio.sleep(5)
            if stop_event.is_set():
                break

            elapsed = int(time.time() - start_time)
            minutes, seconds = divmod(elapsed, 60)
            time_str = f"{minutes}m {seconds}s" if minutes else f"{seconds}s"

            if not model_is_loaded:
                loaded = await check_model_loaded()
                if loaded is True:
                    model_is_loaded = True
                elif loaded is None:
                    title = "⏳ Connecting to AI..."
                    desc = (
                        "Waiting for the AI server to become reachable...\n"
                        f"This is normal on first startup.\n\n⏱ **{time_str} elapsed...**"
                    )
                else:
                    title = "⏳ Loading AI model..."
                    desc = (
                        "The AI model is loading into memory — this can take 1-2 minutes on first use.\n"
                        f"Once loaded, trivia generation will begin.\n\n⏱ **{time_str} elapsed...**"
                    )

            if model_is_loaded:
                title = "🤖 Generating Trivia Question..."
                desc = f"The AI is crafting a unique question just for you.\n\n⏱ **{time_str} elapsed...**"

            try:
                embed = discord.Embed(title=title, description=desc, colour=discord.Colour.blurple())
                embed.set_footer(text="Powered by local AI (Ollama)")
                await status_msg.edit(embed=embed)
            except Exception:
                break

    async def _run_ai_trivia(self, ctx, *, is_all: bool = False):
        """Shared implementation for !aitrivia and !aitriviaall."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return

        game_key = "aitriviaall" if is_all else "aitrivia"
        if not await lb._check_game_enabled(ctx, game_key):
            return

        # ── help keyword ────────────────────────────────────────
        # (checked via ctx.message.content since the command has no args)
        raw_content = getattr(ctx.message, "content", "")
        if raw_content.strip().lower().endswith("help"):
            p = getattr(self.bot, "command_prefix", "!") or "!"
            cmd = f"{p}aitriviaall" if is_all else f"{p}aitrivia"
            alias = f"{p}aita" if is_all else f"{p}ait"
            mode_desc = (
                "Anyone can answer — first correct answer wins! No penalty for wrong guesses."
                if is_all
                else "Only you can answer (with a steal phase if you time out). Wrong answers cost Bucks."
            )
            embed = discord.Embed(
                title=f"🤖 {'AI Everyone Trivia' if is_all else 'AI Trivia'} — Help",
                description=(
                    f"**Usage:** `{cmd}` (alias: `{alias}`)\n\n"
                    f"A trivia question is generated on the fly by the local AI (Ollama). "
                    f"Questions are unique every time and span many categories.\n\n"
                    f"**How it works:**\n"
                    f"• The AI randomly picks **4 to 6** answer options (more than regular trivia!)\n"
                    f"• {mode_desc}\n"
                    f"• Same rewards and streaks as regular trivia\n"
                    f"• Generation may take 10-30 seconds — a status message will keep you updated\n\n"
                    f"**Cooldown:** {TRIVIA_COOLDOWN_SECONDS if not is_all else TRIVIA_ALL_COOLDOWN_SECONDS}s"
                ),
                colour=discord.Colour.blurple(),
            )
            return await lb._send_response(ctx, embed=embed)

        # ── claim trivia slot ───────────────────────────────────
        trivia_token = await self._claim_trivia_slot()
        if trivia_token is None:
            embed = discord.Embed(title="🔒 Trivia Busy", colour=discord.Colour.orange())
            embed.description = "A trivia question is already in progress. Wait for it to finish before starting a new one."
            return await lb._send_response(ctx, embed=embed)

        # ── cooldown check ──────────────────────────────────────
        cooldown_dict = self._aitriviaall_cooldowns if is_all else self._aitrivia_cooldowns
        cooldown_secs = TRIVIA_ALL_COOLDOWN_SECONDS if is_all else TRIVIA_COOLDOWN_SECONDS
        now = time.time()
        last_used = cooldown_dict.get(ctx.author.id, 0)
        if now - last_used < cooldown_secs:
            remaining = int(cooldown_secs - (now - last_used))
            await self._release_trivia_slot(trivia_token)
            spam_penalty_applied = await lb._check_and_maybe_apply_spam_penalty(ctx.author.id)
            embed = discord.Embed(title="⏳ AI Trivia on Cooldown", colour=discord.Colour.orange())
            embed.description = f"Please wait **{remaining}s** before requesting another AI trivia question!"
            if spam_penalty_applied:
                embed.add_field(
                    name="⚠️ Spam Penalty Applied!",
                    value=(
                        f"You hit the trivia cooldown **{RAPID_SPAM_COOLDOWN_THRESHOLD}** times in under a minute.\n"
                        f"Your winnings are reduced to **{int(RAPID_SPAM_PENALTY_MULTIPLIER * 100)}%** "
                        f"for the next **{RAPID_SPAM_PENALTY_DURATION_SECONDS // 60} minutes**."
                    ),
                    inline=False,
                )
            stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
            current_balance = stats["currency"]
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key=game_key,
                amount_delta=0,
                balance_before=current_balance,
                balance_after=current_balance,
                outcome="cooldown_no_outcome",
            )
            lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
            lb._append_audit_footer(embed, audit_result["audit_id"])
            return await lb._send_response(ctx, embed=embed)

        # ── show generating status & call LLM ───────────────────
        # Defer the slash interaction *before* any slow awaits (Ollama health
        # check, LLM generation) so we don't blow past Discord's 3-second
        # interaction deadline. For prefix invocation this is a no-op.
        try:
            if ctx.interaction is not None and not ctx.interaction.response.is_done():
                await ctx.defer()
        except (discord.HTTPException, AttributeError):
            logger.debug("aitrivia: ctx.defer() failed or unavailable", exc_info=True)

        model_loaded = await check_model_loaded()
        if model_loaded is None:
            gen_title = "⏳ Connecting to AI..."
            gen_desc = "Waiting for the AI server to become reachable...\nThis is normal on first startup."
        elif not model_loaded:
            gen_title = "⏳ Loading AI model..."
            gen_desc = "The AI model is loading into memory — this can take 1-2 minutes on first use.\nOnce loaded, trivia generation will begin."
        else:
            gen_title = "🤖 Generating Trivia Question..."
            gen_desc = "The AI is crafting a unique question just for you.\nThis may take a moment, please wait."

        status_embed = discord.Embed(title=gen_title, description=gen_desc, colour=discord.Colour.blurple())
        status_embed.set_footer(text="Powered by local AI (Ollama)")
        status_msg = await lb._send_response(ctx, embed=status_embed)

        gen_start = time.time()
        gen_stop = asyncio.Event()
        gen_timer = asyncio.create_task(self._pulse_ai_status(status_msg, gen_start, gen_stop))

        # Random 4-6 options
        num_options = self._rng.randint(4, 6)

        try:
            trivia_data = await generate_trivia_json(num_options=num_options)
        finally:
            gen_stop.set()
            gen_timer.cancel()

        if trivia_data is None:
            reason = getattr(generate_trivia_json, "last_error", None) or "Unknown error"
            await self._release_trivia_slot(trivia_token)
            fail_embed = discord.Embed(
                title="❌ AI Trivia Generation Failed",
                description=f"**Reason:** {reason}\n\nYour cooldown has **not** been applied.",
                colour=discord.Colour.red(),
            )
            fail_embed.set_footer(text="Check that Ollama is running and the model is pulled.")
            await status_msg.edit(content=None, embed=fail_embed)
            return

        # ── build question from LLM response ────────────────────
        question_text = trivia_data["question"]
        correct = trivia_data["correct_answer"]
        incorrect = trivia_data["incorrect_answers"]
        difficulty = trivia_data["difficulty"]
        category = trivia_data.get("category", "AI Generated")
        reward = self._get_trivia_reward_for_difficulty(difficulty)

        answers = incorrect + [correct]
        correct_original_idx = len(incorrect)
        order = list(range(len(answers)))
        self._rng.shuffle(order)
        answers = [answers[i] for i in order]
        correct_idx = order.index(correct_original_idx)

        embed_title = "🤖 AI Everyone Trivia!" if is_all else "🤖 AI Trivia Time!"

        handed_off_to_view = False
        try:
            if is_all:
                view = TriviaAllView(
                    self,
                    trivia_token,
                    correct,
                    reward=reward,
                    question_text=question_text,
                    category=category,
                    difficulty=difficulty,
                    game_key=game_key,
                    embed_title=embed_title,
                )
            else:
                view = TriviaView(
                    self,
                    trivia_token,
                    ctx.author.id,
                    lb._get_audit_identity(ctx.author),
                    correct,
                    reward=reward,
                    question_text=question_text,
                    category=category,
                    difficulty=difficulty,
                    game_key=game_key,
                    embed_title=embed_title,
                )

            view.set_answers(answers, correct_idx)
            for idx, ans in enumerate(answers):
                view.add_item(TriviaButton(label=ans, answer_index=idx))

            await status_msg.edit(
                content=None,
                embed=view.build_embed(TRIVIA_TIMEOUT_SECONDS),
                view=view,
            )
            view.message = status_msg
            try:
                casino = self.bot.get_cog('Casino')
                if casino:
                    count, bonus = await casino.track_combo_external(ctx.author.id, game_key)
                    if bonus > 0:
                        await lb.server_leaderboard.modify_currency(ctx.author.id, bonus)
            except Exception:
                logger.exception("AI trivia combo bonus failed for user=%s — continuing setup", ctx.author.id)
            await view.start_countdown()
            cooldown_dict[ctx.author.id] = time.time()
            handed_off_to_view = True
        finally:
            if not handed_off_to_view:
                await self._release_trivia_slot(trivia_token)

    @commands.hybrid_command(name='aitrivia', aliases=['ait'])
    async def aitrivia(self, ctx):
        """AI-generated trivia question — unique every time! (Powered by Ollama)"""
        await self._run_ai_trivia(ctx, is_all=False)

    @commands.hybrid_command(name='aitriviaall', aliases=['aita'])
    async def aitriviaall(self, ctx):
        """AI-generated trivia for everyone — first correct answer wins! (Powered by Ollama)"""
        await self._run_ai_trivia(ctx, is_all=True)


async def setup(bot):
    await bot.add_cog(Trivia(bot))
