import asyncio
import hashlib
from datetime import date

import discord

from utils.constants import VIEW_TIMEOUT_LONG
from utils.embed_helpers import build_status_embed
from utils.interaction_helpers import safe_send_interaction_message, safe_send_interaction_modal
from utils.wordle_words import WORDLE_ANSWERS, is_valid_guess

WORDLE_MAX_GUESSES = 6
WORDLE_REWARD_BASE = 500
WORDLE_GUESS_BONUS = [1000, 800, 600, 400, 200, 100]


def get_daily_word() -> str:
    seed = hashlib.sha256(date.today().isoformat().encode()).hexdigest()
    index = int(seed, 16) % len(WORDLE_ANSWERS)
    return WORDLE_ANSWERS[index]


def score_guess(guess: str, answer: str) -> list[str]:
    """Return list of emoji squares: green/yellow/black."""
    result = ["⬛"] * 5
    answer_chars = list(answer)

    # Green pass
    for i in range(5):
        if guess[i] == answer[i]:
            result[i] = "🟩"
            answer_chars[i] = None

    # Yellow pass
    for i in range(5):
        if result[i] == "🟩":
            continue
        if guess[i] in answer_chars:
            result[i] = "🟨"
            answer_chars[answer_chars.index(guess[i])] = None

    return result


class WordleGuessModal(discord.ui.Modal, title="Wordle — Enter Your Guess"):
    guess_input = discord.ui.TextInput(
        label="5-letter word",
        placeholder="Type your guess here...",
        min_length=5,
        max_length=5,
        required=True,
    )

    def __init__(self, wordle_view: "WordleView"):
        super().__init__()
        self.wordle_view = wordle_view

    async def on_submit(self, interaction: discord.Interaction):
        await self.wordle_view.process_guess(interaction, self.guess_input.value)


class WordleView(discord.ui.View):
    def __init__(self, casino_cog, ctx, answer: str):
        super().__init__(timeout=VIEW_TIMEOUT_LONG)
        self.casino_cog = casino_cog
        self.lb = casino_cog.lb
        self.ctx = ctx
        self.answer = answer
        self.guesses: list[tuple[str, list[str]]] = []
        self.message = None
        self._game_over = False
        self._lock = asyncio.Lock()
        self._private_msg = None
        self._private_interaction = None
        self._hint_revealed: set[str] = set()  # letters already revealed via 🔍 Wordle Hint

    def reveal_random_letter(self) -> str | None:
        """Used by the 🔍 Wordle Hint shop item. Returns one letter from the answer
        that hasn't been revealed yet (either by a guess or a previous hint), or None
        if every distinct letter is already known."""
        import random as _random
        already_known: set[str] = set(self._hint_revealed)
        for guess, score in self.guesses:
            for ch, sq in zip(guess.lower(), score):
                if sq in ("🟩", "🟨"):
                    already_known.add(ch)
        remaining = [ch for ch in set(self.answer.lower()) if ch not in already_known]
        if not remaining:
            return None
        pick = _random.choice(remaining)
        self._hint_revealed.add(pick)
        return pick

    def _save_result(self, won: bool):
        from datetime import date
        self.casino_cog._wordle_played_today[self.ctx.author.id] = {
            "date": date.today().isoformat(),
            "guesses": list(self.guesses),
            "answer": self.answer,
            "won": won,
        }

    def _build_board(self, show_letters: bool = False) -> str:
        lines = []
        for guess, result in self.guesses:
            squares = "".join(result)
            if show_letters:
                letters = " ".join(f"**{c}**" for c in guess)
                lines.append(f"{squares}  {letters}")
            else:
                lines.append(squares)
        remaining = WORDLE_MAX_GUESSES - len(self.guesses)
        for _ in range(remaining):
            lines.append("⬜⬜⬜⬜⬜")
        return "\n".join(lines)

    def _build_private_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title="📝 Your Guesses",
            description=self._build_board(show_letters=True),
            colour=discord.Colour.blurple(),
        )
        remaining = WORDLE_MAX_GUESSES - len(self.guesses)
        embed.set_footer(text=f"Only you can see this — {remaining} guesses remaining")
        return embed

    async def _update_private_board(self, interaction: discord.Interaction, game_over: bool = False):
        if self._private_msg and self._private_interaction:
            try:
                await self._private_interaction.followup.delete_message(self._private_msg.id)
            except Exception:
                pass
            self._private_msg = None
            self._private_interaction = None

        if not game_over:
            try:
                self._private_msg = await interaction.followup.send(
                    embed=self._build_private_embed(), ephemeral=True, wait=True,
                )
                self._private_interaction = interaction
            except Exception:
                pass

    def _build_embed(self, title_extra: str = "", colour: discord.Colour = None) -> discord.Embed:
        title = f"📝 Daily Wordle{title_extra}"
        embed = discord.Embed(
            title=title,
            description=self._build_board(),
            colour=colour or discord.Colour.blurple(),
        )
        remaining = WORDLE_MAX_GUESSES - len(self.guesses)
        embed.set_footer(text=f"Guess {len(self.guesses)}/{WORDLE_MAX_GUESSES} — {remaining} remaining")
        return embed

    @discord.ui.button(label="Guess", style=discord.ButtonStyle.primary, emoji="📝")
    async def guess_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ This isn't your game!"), ephemeral=True,
            )
        async with self._lock:
            if self._game_over:
                return
        modal = WordleGuessModal(self)
        await safe_send_interaction_modal(interaction, modal)

    async def process_guess(self, interaction: discord.Interaction, raw_guess: str):
        guess = raw_guess.upper().strip()
        if len(guess) != 5 or not guess.isalpha():
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Must be exactly 5 letters."), ephemeral=True,
            )
        if not is_valid_guess(guess):
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed(f"❌ **{guess}** isn't in the word list."), ephemeral=True,
            )

        async with self._lock:
            if self._game_over:
                return

            result = score_guess(guess, self.answer)
            self.guesses.append((guess, result))

            won = guess == self.answer
            out_of_guesses = len(self.guesses) >= WORDLE_MAX_GUESSES

            if won or out_of_guesses:
                self._game_over = True
                for child in self.children:
                    child.disabled = True
                # Drop from the active-states map so 🔍 Wordle Hint can't target a finished game.
                states = getattr(self.casino_cog, "_wordle_states", None)
                if isinstance(states, dict):
                    states.pop(self.ctx.author.id, None)

        if won:
            self._save_result(True)
            guess_num = len(self.guesses)
            reward = WORDLE_REWARD_BASE + WORDLE_GUESS_BONUS[guess_num - 1]
            add_result = await self.lb.server_leaderboard.modify_currency(self.ctx.author.id, reward)
            await self.lb.server_leaderboard.record_game_result(self.ctx.author.id, "wordle", True)

            audit_result = await self.lb._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.lb._get_audit_identity(self.ctx.author),
                game_key="wordle",
                amount_delta=reward,
                balance_before=add_result["new_balance"] - reward,
                balance_after=add_result["new_balance"],
                outcome=f"win_guess_{guess_num}",
            )

            embed = self._build_embed(f" — Solved in {guess_num}!", discord.Colour.green())
            embed.add_field(
                name="🎉 You got it!",
                value=f"+**{reward:,}** Bucks (base {WORDLE_REWARD_BASE} + guess bonus {WORDLE_GUESS_BONUS[guess_num-1]})\n💰 **Wallet:** {add_result['new_balance']:,}",
                inline=False,
            )
            self.lb._append_audit_footer(embed, audit_result["audit_id"])
            await interaction.response.edit_message(embed=embed, view=self)
            await self._update_private_board(interaction, game_over=True)

            try:
                await self.lb.check_achievements(self.ctx, self.ctx.author)
            except Exception:
                pass

        elif out_of_guesses:
            self._save_result(False)
            await self.lb.server_leaderboard.record_game_result(self.ctx.author.id, "wordle", False)
            audit_result = await self.lb._record_audited_transaction(
                user_id=self.ctx.author.id,
                user_identity=self.lb._get_audit_identity(self.ctx.author),
                game_key="wordle",
                amount_delta=0,
                balance_before=0,
                balance_after=0,
                outcome="loss",
            )
            embed = self._build_embed(" — Better luck tomorrow!", discord.Colour.red())
            embed.add_field(
                name="💀 Out of guesses!",
                value="Run `!wordle` again to see your results privately.",
                inline=False,
            )
            self.lb._append_audit_footer(embed, audit_result["audit_id"])
            await interaction.response.edit_message(embed=embed, view=self)
            await self._update_private_board(interaction, game_over=True)
        else:
            embed = self._build_embed(colour=discord.Colour.blurple())
            await interaction.response.edit_message(embed=embed, view=self)
            await self._update_private_board(interaction)

        self.stop() if self._game_over else None

    async def on_timeout(self):
        async with self._lock:
            if self._game_over:
                return
            self._game_over = True
            self._save_result(False)
            for child in self.children:
                child.disabled = True
            states = getattr(self.casino_cog, "_wordle_states", None)
            if isinstance(states, dict):
                states.pop(self.ctx.author.id, None)
        if self._private_msg and self._private_interaction:
            try:
                await self._private_interaction.followup.delete_message(self._private_msg.id)
            except Exception:
                pass
        if self.message:
            embed = self._build_embed(" — Timed Out", discord.Colour.greyple())
            embed.add_field(name="⏱️ Time's up!", value="Run `!wordle` again to see your results privately.", inline=False)
            try:
                await self.message.edit(embed=embed, view=self)
            except Exception:
                pass
