import asyncio
import logging
import math
import random
import re

from utils.rng import create_rng

logger = logging.getLogger(__name__)

import discord
from discord import app_commands
from discord.ext import commands

from utils.constants import VIEW_TIMEOUT_SHORT, VIEW_TIMEOUT_MEDIUM, DEFAULT_PROGRESS_BAR_LENGTH
from utils.embed_helpers import (
    safe_add_fields,
    build_game_result_embed,
    build_game_push_embed,
    build_game_timeout_embed,
    build_status_embed,
    BIG_WIN_THRESHOLD,
    BIG_WIN_MESSAGE,
)
from utils.interaction_helpers import (
    safe_edit_interaction_message,
    safe_send_interaction_message,
    safe_send_interaction_modal,
)
import time as _time

from utils.ServerLeaderboard import (
    GAMBLE_WIN_PAYOUT,
    CRAPS_PAYOUT_OVER_UNDER,
    CRAPS_PAYOUT_EXACT,
    SLOTS_SYMBOLS,
    SLOTS_JACKPOT_MULTIPLIER,
    SLOTS_TWO_MATCH_MULTIPLIER,
    SLOTS_SCATTER_SYMBOL,
    SLOTS_FREE_SPIN_COUNT,
    HIGHLOW_PAYOUT,
    COINFLIP_PAYOUT,
    WAR_PAYOUT,
    NUMGUESS_EXACT_PAYOUT,
    NUMGUESS_ADJACENT_PAYOUT,
    NUMGUESS_RANGE,
    PICKDOOR_PAYOUT,
    HORSE_RACING_NAMES,
    HORSE_RACING_TIERS,
    HORSE_RACE_STEPS,
    HORSE_RACE_STEP_DELAY,
    HORSE_RACE_BAR_LENGTH,
    RAPID_SPAM_COOLDOWN_THRESHOLD,
    RAPID_SPAM_PENALTY_MULTIPLIER,
    RAPID_SPAM_PENALTY_DURATION_SECONDS,
    KENO_MAX_PICKS,
    KENO_BOARD_SIZE,
    KENO_DRAW_COUNT,
    KENO_PAYTABLE,
    VIDEOPOKER_PAYTABLE,
    VIDEOPOKER_HAND_DISPLAY,
    VIDEOPOKER_MAX_DOUBLES,
    VIDEOPOKER_TIPS_PAYOUT_MULTIPLIER,
    MINES_GRID_SIZE,
    MINES_DEFAULT_COUNT,
    MINES_MIN_COUNT,
    MINES_MAX_COUNT,
    MINES_HOUSE_EDGE,
    MINES_TIMEOUT_SECONDS,
    PLINKO_ROWS,
    PLINKO_STEP_DELAY,
    PLINKO_RISK_LEVELS,
    HANGMAN_HOUSE_EDGE,
    HANGMAN_TIMEOUT_SECONDS,
    HANGMAN_DIFFICULTIES,
    BACCARAT_PAYOUT_PLAYER,
    BACCARAT_PAYOUT_BANKER,
    BACCARAT_PAYOUT_TIE,
    SCRATCH_PAYTABLE,
    SCRATCH_BINGO_PAYOUTS,
    SCRATCH_TIMEOUT_SECONDS,
    XTREME_HOLDEM_ANTE_MULTIPLIER,
    XTREME_HOLDEM_PLAY_MULTIPLIERS,
    XTREME_HOLDEM_BLIND_PAYTABLE,
    XTREME_HOLDEM_TRIPS_PAYTABLE,
    XTREME_HOLDEM_WHEEL_SEGMENTS,
    XTREME_HOLDEM_WHEEL_DELAY,
    XTREME_HOLDEM_TIMEOUT,
    XTREME_HOLDEM_PLAYER_BONUS_PAYTABLE,
    XTREME_HOLDEM_SPADES_PAYTABLE,
    XTREME_HOLDEM_SPIN_SEGMENTS,
    PAIGOW_COMMISSION,
    PAIGOW_TIMEOUT,
    VIDEOPOKER_DEUCES_WILD_PAYTABLE,
    VIDEOPOKER_DEUCES_WILD_DISPLAY,
    VIDEOPOKER_BONUS_PAYTABLE,
    VIDEOPOKER_BONUS_DISPLAY,
    ROULETTE_COLUMN_PAYOUT,
    ROULETTE_STREET_PAYOUT,
    ROULETTE_SPLIT_PAYOUT,
    ROULETTE_CORNER_PAYOUT,
    SLOTS_PROGRESSIVE_CONTRIBUTION,
    SLOTS_PROGRESSIVE_SEED,
    HORSE_EXACTA_PAYOUT_MULT,
    HORSE_TRIFECTA_PAYOUT_MULT,
    SICBO_PAYOUT_BIG_SMALL,
    SICBO_PAYOUT_SPECIFIC_DOUBLE,
    SICBO_PAYOUT_ANY_TRIPLE,
    SICBO_PAYOUT_SPECIFIC_TRIPLE,
    SICBO_PAYOUT_TOTAL,
    WHEEL_SEGMENTS,
    WHEEL_SPIN_FRAMES,
    WHEEL_FRAME_DELAY,
    BLACKJACK_INSURANCE_PAYOUT,
    BLACKJACK_PERFECT_PAIR_PAYOUT,
    BLACKJACK_COLORED_PAIR_PAYOUT,
    BLACKJACK_MIXED_PAIR_PAYOUT,
)
from utils.words import EASY_WORDS, MEDIUM_WORDS, HARD_WORDS
from utils.casino_logic.cards import (
    calculate_baccarat_score as _calculate_baccarat_score,
    calculate_bj_score as _calculate_bj_score,
    format_hand as _format_hand,
)
from utils.casino_logic.poker_hands import (
    evaluate_bonus_poker_hand as _evaluate_bonus_poker_hand,
    evaluate_deuces_wild_hand as _evaluate_deuces_wild_hand,
    evaluate_holdem_hand as _evaluate_holdem_hand,
    evaluate_paigow_low as _evaluate_paigow_low,
    evaluate_three_card_hand as _evaluate_three_card_hand,
    evaluate_video_poker_hand as _evaluate_video_poker_hand,
    set_paigow_house_way as _set_paigow_house_way,
)
from utils.casino_logic.side_bets import (
    evaluate_hole_card_bonus as _evaluate_hole_card_bonus,
    flop_qualifies_for_spin as _flop_qualifies_for_spin,
    hole_cards_are_pair as _hole_cards_are_pair,
)
from utils.casino_logic.models import TablePlayerState as _TablePlayerState
from cogs.casino_views import (
    BaccaratBetView,
    BlackjackView,
    CoinFlipView,
    HangmanView,
    HighLowView,
    HorseRaceView,
    MinesView,
    PaiGowView,
    PickDoorView,
    ScratchCardView,
    VideoPokerView,
)
from cogs.casino_views.skill_views import mines_multiplier
from cogs.casino_views.duel_view import DuelView
from cogs.casino_views.wordle_view import WordleView, get_daily_word
from cogs.casino_views.play_again_view import PlayAgainView


# ── Gamble anti-farm cooldown ────────────────────────────────────────
GAMBLE_FARM_WIN_THRESHOLD = 5       # wins within window to trigger cooldown
GAMBLE_FARM_WINDOW_SECONDS = 300    # 5-minute rolling window
GAMBLE_FARM_COOLDOWN_SECONDS = 900  # 15-minute cooldown once triggered
GAMBLE_FARM_PAYOUT = 1.10           # reduced payout during cooldown

# ── Hot Streak reward ────────────────────────────────────────────────
HOT_STREAK_WIN_THRESHOLD = 20       # wins across any casino game
HOT_STREAK_WINDOW_SECONDS = 600     # 10-minute rolling window
HOT_STREAK_BONUS = 250              # bonus Bucks awarded
HOT_STREAK_COOLDOWN_SECONDS = 600   # can't trigger again for 10 min after firing

HOLDEM_HAND_DISPLAY = {
    "royal_flush": "Royal Flush", "straight_flush": "Straight Flush",
    "four_of_a_kind": "Four of a Kind", "full_house": "Full House",
    "flush": "Flush", "straight": "Straight",
    "three_of_a_kind": "Three of a Kind", "two_pair": "Two Pair",
    "one_pair": "One Pair", "high_card": "High Card",
}


# Keep existing cogs.casino helper symbol names stable for imports/tests,
# but route execution through extracted utils.casino_logic implementations.
calculate_bj_score = _calculate_bj_score
format_hand = _format_hand
evaluate_video_poker_hand = _evaluate_video_poker_hand
evaluate_holdem_hand = _evaluate_holdem_hand
evaluate_three_card_hand = _evaluate_three_card_hand
evaluate_hole_card_bonus = _evaluate_hole_card_bonus
flop_qualifies_for_spin = _flop_qualifies_for_spin
hole_cards_are_pair = _hole_cards_are_pair
evaluate_paigow_low = _evaluate_paigow_low
set_paigow_house_way = _set_paigow_house_way
evaluate_deuces_wild_hand = _evaluate_deuces_wild_hand
evaluate_bonus_poker_hand = _evaluate_bonus_poker_hand
calculate_baccarat_score = _calculate_baccarat_score
TablePlayerState = _TablePlayerState


class DerbyLobbyView(discord.ui.View):
    """Lobby view for multiplayer derby — horse pick buttons + start button."""

    def __init__(self, casino_cog, leaderboard_cog, ctx, lobby: dict, timeout: int = 65):
        super().__init__(timeout=timeout)
        self.casino_cog = casino_cog
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.lobby = lobby
        self.message = None
        self._lock = asyncio.Lock()

        for i, h in enumerate(lobby["horses"]):
            name, emoji, payout = h[0], h[1], h[2]
            btn = discord.ui.Button(
                label=f"{emoji} {name} ({payout}x)",
                style=discord.ButtonStyle.primary,
                custom_id=f"derby_pick_{i}",
                row=i // 2,
            )
            btn.callback = self._make_pick_callback(i)
            self.add_item(btn)

        start_btn = discord.ui.Button(
            label="▶ Start Race", style=discord.ButtonStyle.success,
            custom_id="derby_start", row=2,
        )
        start_btn.callback = self._start_callback
        self.add_item(start_btn)

    def _make_pick_callback(self, horse_idx: int):
        async def callback(interaction: discord.Interaction):
            async with self._lock:
                lobby = self.lobby
                player = next((p for p in lobby["players"] if p["user_id"] == interaction.user.id), None)
                if player is None:
                    return await safe_send_interaction_message(
                        interaction, content="❌ Not in this derby! Use `!derby <bet>` to join.", ephemeral=True)
                player["horse_idx"] = horse_idx
                horse_name = lobby["horses"][horse_idx][0]
            if self.message:
                await self.message.edit(embed=self.casino_cog._build_derby_embed(lobby))
            await safe_send_interaction_message(interaction, content=f"✅ Picked **{horse_name}**!", ephemeral=True)
        return callback

    async def _start_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.lobby["host_id"]:
            return await safe_send_interaction_message(
                interaction, content="❌ Only the host can start early!", ephemeral=True)
        async with self._lock:
            if self.lobby["_started"]:
                return
            self.lobby["_started"] = True
        channel_id = self.ctx.channel.id
        self.casino_cog._active_derby_lobbies.pop(channel_id, None)
        await safe_send_interaction_message(interaction, content="🏁 Starting the race!", ephemeral=True)
        self.stop()
        await self.casino_cog._run_derby(self.ctx, self.lobby)

    async def on_timeout(self):
        pass  # auto_start task handles this


class Casino(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._rng = create_rng()
        self._active_mines_players: set[int] = set()
        self._active_hangman_players: set[int] = set()
        self._active_scratch_players: set[int] = set()
        self._active_paigow_players: set[int] = set()
        self._active_threecardpoker_players: set[int] = set()
        self._progressive_jackpot: float = SLOTS_PROGRESSIVE_SEED
        # Track active derby lobbies per channel
        self._active_derby_lobbies: dict[int, dict] = {}  # channel_id -> lobby dict
        # Horse Racing form system: tracks horse performance across races
        self._horse_form: dict[str, int] = {}  # horse_name -> form (-2 to +2)
        self._daily_featured_horse: str | None = None
        self._daily_featured_date: str | None = None
        # Daily Challenge: one featured game per day with 1.25x payout boost
        self._daily_challenge_game: str | None = None
        self._daily_challenge_date: str | None = None
        # Combo Bonus: track distinct games played per user per day
        self._combo_tracker: dict[int, dict] = {}  # user_id -> {"date": str, "games": set, "claimed_3": bool, "claimed_5": bool}
        # Gamble anti-farm: track recent win timestamps and cooldown expiry
        self._gamble_win_times: dict[int, list[float]] = {}  # user_id -> [timestamps]
        self._gamble_cooldown_until: dict[int, float] = {}   # user_id -> expiry timestamp
        # Hot Streak: track recent casino wins (any game) and last trigger time
        self._hot_streak_wins: dict[int, list[float]] = {}   # user_id -> [timestamps]
        self._hot_streak_last_fired: dict[int, float] = {}   # user_id -> last trigger time
        # Wordle: track who played today (resets on restart or date change)
        self._wordle_played_today: dict[int, dict] = {}   # user_id -> {date, guesses, answer, won}

    @commands.Cog.listener()
    async def on_ready(self):
        if self.bot.get_cog('Leaderboard') is None:
            logger.error(
                "%s cog requires Leaderboard cog but it is not loaded. "
                "Commands will not function correctly.",
                self.__class__.__name__,
            )

    @property
    def lb(self):
        """Shortcut to the Leaderboard cog (loaded before this cog)."""
        return self.bot.get_cog('Leaderboard')

    # ── Daily Challenge helpers ──────────────────────────────────────────

    # Games eligible for daily challenge (excludes poker/trivia which have their own flows).
    # Skill games (blackjack, videopoker, mines, hangman, highlow, pickdoor) are excluded
    # 2026-04-11 per BALANCE_PLAN S10: the 1.25x profit bonus pushed those near-breakeven
    # games into player-positive EV on their featured day, enabling a predictable calendar
    # farm. The remaining pool is pure-luck games with enough house edge to stay -EV even
    # with the bonus applied.
    _CHALLENGE_ELIGIBLE = [
        "roulette", "slots", "craps", "coinflip", "war", "numguess",
        "horserace", "keno", "plinko", "scratch", "baccarat", "sicbo", "wheel",
    ]
    _CHALLENGE_BOOST = 1.25
    _COMBO_BONUS_3 = 100
    _COMBO_BONUS_5 = 500

    def _get_daily_challenge_game(self) -> str:
        """Get today's featured challenge game, rotating daily."""
        import datetime
        today = datetime.date.today().isoformat()
        if self._daily_challenge_date != today:
            self._daily_challenge_game = self._rng.choice(self._CHALLENGE_ELIGIBLE)
            self._daily_challenge_date = today
        return self._daily_challenge_game

    def _get_daily_challenge_display(self, game_key: str) -> str:
        """Return a display name for a game key."""
        from utils.GameMgmt import KNOWN_GAMES
        return KNOWN_GAMES.get(game_key, game_key.title())

    async def _apply_daily_challenge_bonus(self, ctx, game_key: str, amount_delta: int, embed: discord.Embed) -> int:
        """If game_key matches today's daily challenge and the player won, credit a 25% bonus.
        Modifies the embed in place. Returns the bonus amount (0 if not applicable)."""
        if amount_delta <= 0:
            return 0
        challenge_game = self._get_daily_challenge_game()
        if game_key != challenge_game:
            return 0
        bonus = max(1, int(amount_delta * (self._CHALLENGE_BOOST - 1.0)))
        add_result = await self.lb.server_leaderboard.modify_currency(ctx.author.id, bonus)
        # Audit the bonus so it's visible in the transaction log.
        # "daily_challenge_bonus" is in _NON_GAMBLING_KEYS so it's excluded
        # from house profit and gamestats breakdowns (it's a bonus, not a
        # game round).
        try:
            await self.lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=self.lb._get_audit_identity(ctx.author),
                game_key="daily_challenge_bonus",
                amount_delta=bonus,
                balance_before=add_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=f"bonus_{game_key}",
            )
        except Exception:
            logger.exception(
                "Daily challenge bonus audit failed for user %s", ctx.author.id,
            )
        embed.add_field(
            name="⭐ Daily Challenge Bonus!",
            value=f"Today's featured game! **+{bonus:,}** bonus Bucks!",
            inline=False,
        )
        return bonus

    def _track_combo(self, user_id: int, game_key: str) -> tuple[int, int]:
        """Track a game played for combo bonus. Returns (distinct_count, bonus_awarded).
        bonus_awarded is non-zero only when a new threshold is crossed."""
        import datetime
        today = datetime.date.today().isoformat()
        entry = self._combo_tracker.get(user_id)
        if entry is None or entry.get("date") != today:
            entry = {"date": today, "games": set(), "claimed_3": False, "claimed_5": False}
            self._combo_tracker[user_id] = entry
        entry["games"].add(game_key)
        count = len(entry["games"])
        bonus = 0
        if count >= 5 and not entry["claimed_5"]:
            bonus = self._COMBO_BONUS_5
            entry["claimed_5"] = True
        elif count >= 3 and not entry["claimed_3"]:
            bonus = self._COMBO_BONUS_3
            entry["claimed_3"] = True
        return count, bonus

    async def _apply_combo_bonus(self, ctx, game_key: str, embed: discord.Embed) -> int:
        """Track combo progress and award bonus if threshold crossed. Returns bonus amount."""
        count, bonus = self._track_combo(ctx.author.id, game_key)
        if bonus > 0:
            add_result = await self.lb.server_leaderboard.modify_currency(ctx.author.id, bonus)
            # Audit the bonus — "combo_bonus" is in _NON_GAMBLING_KEYS.
            try:
                await self.lb._record_audited_transaction(
                    user_id=ctx.author.id,
                    user_identity=self.lb._get_audit_identity(ctx.author),
                    game_key="combo_bonus",
                    amount_delta=bonus,
                    balance_before=add_result["previous_balance"],
                    balance_after=add_result["new_balance"],
                    outcome=f"combo_{count}_games",
                )
            except Exception:
                logger.exception(
                    "Combo bonus audit failed for user %s", ctx.author.id,
                )
            threshold = 5 if bonus == self._COMBO_BONUS_5 else 3
            embed.add_field(
                name=f"🎯 Combo Bonus! ({count} games today)",
                value=f"Played **{threshold}+** different games today! **+{bonus:,}** Bucks!",
                inline=False,
            )
        return bonus

    def _make_play_again_view(self, ctx, game_command_name: str, bet: int, *,
                               param_name: str = "amount", param_type: type = str) -> PlayAgainView:
        """Create a PlayAgainView for attaching to a resolved game message."""
        return PlayAgainView(self, ctx, game_command_name, bet, param_name=param_name, param_type=param_type)

    async def _post_game(self, ctx, game_key: str, amount_delta: int, embed: discord.Embed):
        """Apply daily challenge bonus, track combo, and check hot streak after any game resolves.
        Call this right before sending the final game result embed."""
        await self._apply_daily_challenge_bonus(ctx, game_key, amount_delta, embed)
        await self._apply_combo_bonus(ctx, game_key, embed)
        if amount_delta > 0:
            await self._check_hot_streak(ctx, embed)

    async def _check_hot_streak(self, ctx, embed: discord.Embed):
        """Track a casino win and award the hot streak bonus if threshold is met."""
        user_id = ctx.author.id
        now = _time.monotonic()

        # Skip if hot streak fired recently for this user
        last_fired = self._hot_streak_last_fired.get(user_id, 0)
        if now - last_fired < HOT_STREAK_COOLDOWN_SECONDS:
            return

        cutoff = now - HOT_STREAK_WINDOW_SECONDS
        wins = self._hot_streak_wins.setdefault(user_id, [])
        wins[:] = [t for t in wins if t > cutoff]
        wins.append(now)

        if len(wins) >= HOT_STREAK_WIN_THRESHOLD:
            # Fire the hot streak reward
            self._hot_streak_last_fired[user_id] = now
            wins.clear()

            lb = self.lb
            add_result = await lb.server_leaderboard.modify_currency(user_id, HOT_STREAK_BONUS)
            audit_result = await lb._record_audited_transaction(
                user_id=user_id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="hot_streak_bonus",
                amount_delta=HOT_STREAK_BONUS,
                balance_before=add_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome="hot_streak_20_wins",
            )
            embed.add_field(
                name="🔥 HOT STREAK!",
                value=(
                    f"**{ctx.author.display_name}** is on fire — "
                    f"**{HOT_STREAK_WIN_THRESHOLD} wins** in {HOT_STREAK_WINDOW_SECONDS // 60} minutes!\n"
                    f"🎁 Bonus: **+{HOT_STREAK_BONUS:,}** Bucks! `{audit_result['audit_id']}`"
                ),
                inline=False,
            )

    async def track_combo_external(self, user_id: int, game_key: str) -> tuple[int, int]:
        """Public method for other cogs to track a game play for combo bonus.
        Returns (distinct_count, bonus_awarded). Caller credits the bonus."""
        return self._track_combo(user_id, game_key)

    @commands.command(name='challenge', aliases=['dailychallenge', 'dc'])
    async def daily_challenge(self, ctx):
        """See today's daily challenge game with a 1.25x payout bonus!"""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        game_key = self._get_daily_challenge_game()
        display_name = self._get_daily_challenge_display(game_key)
        embed = discord.Embed(
            title="⭐ Daily Challenge",
            colour=discord.Colour.gold(),
            description=(
                f"Today's featured game: **{display_name}**\n\n"
                f"Play **{display_name}** today and win to earn a "
                f"**{int((self._CHALLENGE_BOOST - 1.0) * 100)}% bonus** on your winnings!\n\n"
                f"This bonus stacks with your normal payout."
            ),
        )
        embed.set_footer(text="Resets daily at midnight · Bonus applied automatically on wins")
        await lb._send_response(ctx, embed=embed)

    @commands.command(name='combo', aliases=['combobonus', 'gamecombo'])
    async def combo(self, ctx):
        """Check your combo bonus progress — play different games for bonus Bucks!"""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        import datetime
        today = datetime.date.today().isoformat()
        entry = self._combo_tracker.get(ctx.author.id)
        if entry is None or entry.get("date") != today:
            games_played = set()
            claimed_3 = False
            claimed_5 = False
        else:
            games_played = entry["games"]
            claimed_3 = entry.get("claimed_3", False)
            claimed_5 = entry.get("claimed_5", False)

        count = len(games_played)
        embed = discord.Embed(title="🎯 Combo Bonus Progress", colour=discord.Colour.blurple())

        if games_played:
            game_list = ", ".join(
                self._get_daily_challenge_display(g) for g in sorted(games_played)
            )
            embed.add_field(name=f"Games Played Today ({count})", value=game_list, inline=False)
        else:
            embed.add_field(name="Games Played Today", value="None yet — go play some games!", inline=False)

        status_3 = "✅ Claimed!" if claimed_3 else f"{'🔓' if count >= 3 else '🔒'} {count}/3 — **{self._COMBO_BONUS_3:,}** Bucks"
        status_5 = "✅ Claimed!" if claimed_5 else f"{'🔓' if count >= 5 else '🔒'} {count}/5 — **{self._COMBO_BONUS_5:,}** Bucks"
        embed.add_field(name="Milestones", value=f"3 games: {status_3}\n5 games: {status_5}", inline=False)
        embed.set_footer(text="Resets daily at midnight · Bonuses awarded automatically when you play")
        await lb._send_response(ctx, embed=embed)

    # ── Gamble anti-farm helpers ───────────────────────────────────────

    def _gamble_effective_payout(self, user_id: int) -> tuple[float, bool]:
        """Return ``(payout_rate, is_cooled_down)`` for this user's next gamble."""
        now = _time.monotonic()
        cooldown_expiry = self._gamble_cooldown_until.get(user_id, 0)
        if now < cooldown_expiry:
            return GAMBLE_FARM_PAYOUT, True
        return GAMBLE_WIN_PAYOUT, False

    def _gamble_record_win(self, user_id: int) -> None:
        """Track a gamble win and activate cooldown if threshold is met."""
        now = _time.monotonic()
        cutoff = now - GAMBLE_FARM_WINDOW_SECONDS

        wins = self._gamble_win_times.setdefault(user_id, [])
        # Prune old timestamps
        wins[:] = [t for t in wins if t > cutoff]
        wins.append(now)

        # Check if already in cooldown — if so, reset the timer
        if now < self._gamble_cooldown_until.get(user_id, 0):
            self._gamble_cooldown_until[user_id] = now + GAMBLE_FARM_COOLDOWN_SECONDS
            return

        # Check threshold
        if len(wins) >= GAMBLE_FARM_WIN_THRESHOLD:
            self._gamble_cooldown_until[user_id] = now + GAMBLE_FARM_COOLDOWN_SECONDS

    @commands.hybrid_command(name='gamble', aliases=['bet', 'g', 'G'])
    @app_commands.describe(amount="Amount to gamble")
    async def gamble(self, ctx, amount: int | None = None):
        """Flip a coin against the house for a 50/50 bet with 2x payout (anti-farm cooldown applies)."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "gamble"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None:
            p = ctx.clean_prefix
            embed = discord.Embed(title="🎲 How to play Gamble", colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `{p}gamble <amount>` (aliases: `{p}bet`, `{p}g`)\n\n"
                "Flip a coin against the house. Heads wins, tails loses.\n"
                f"**Payout:** {GAMBLE_WIN_PAYOUT}x your bet on a win.\n\n"
                f"⚠️ **Anti-farm cooldown:** Winning {GAMBLE_FARM_WIN_THRESHOLD}+ times "
                f"within {GAMBLE_FARM_WINDOW_SECONDS // 60} minutes triggers a "
                f"{GAMBLE_FARM_COOLDOWN_SECONDS // 60}-minute cooldown where payout "
                f"drops to {GAMBLE_FARM_PAYOUT}x. Additional wins during cooldown "
                f"reset the timer."
            )
            return await lb._send_response(ctx, embed=embed)

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        payout_rate, on_cooldown = self._gamble_effective_payout(ctx.author.id)
        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)
        result = await lb.server_leaderboard.gamble_currency(
            ctx.author.id, amount, winnings_multiplier=multiplier, payout_rate=payout_rate,
        )
        if not result["success"]:
            return await lb._send_response(ctx, f"❌ {result['reason']}")

        # Track wins for anti-farm
        if result["won"]:
            self._gamble_record_win(ctx.author.id)

        embed = discord.Embed(
            title="🎲 Coinflip Gamble",
            colour=discord.Colour.red(),
        )

        if result["won"] and result["amount_delta"] >= max(BIG_WIN_THRESHOLD, amount):
            embed.colour = discord.Colour.gold()
            embed.description = (
                f"{BIG_WIN_MESSAGE}\n\n"
                f"**WINNER!** The coin landed in your favor.\n\n"
                f"📈 **Won:** {result['amount_delta']:,}\n💰 **Wallet:** {result['new_balance']:,}"
            )
        elif result["won"]:
            embed.colour = discord.Colour.green()
            embed.description = (
                f"**WINNER!** The coin landed in your favor.\n\n"
                f"📈 **Won:** {result['amount_delta']:,}\n💰 **Wallet:** {result['new_balance']:,}"
            )
        else:
            embed.description = (
                f"**BUST!** The house wins this time.\n\n"
                f"📉 **Lost:** {amount:,}\n💰 **Wallet:** {result['new_balance']:,}"
            )

        # Show cooldown notice
        if on_cooldown:
            remaining = self._gamble_cooldown_until.get(ctx.author.id, 0) - _time.monotonic()
            mins_left = max(1, int(remaining // 60))
            embed.add_field(
                name="🧊 Anti-Farm Cooldown Active",
                value=f"Payout reduced to **{GAMBLE_FARM_PAYOUT}x** · ~{mins_left}m remaining",
                inline=False,
            )
        elif result["won"]:
            # Check if this win just triggered cooldown
            new_payout, now_cooled = self._gamble_effective_payout(ctx.author.id)
            if now_cooled:
                embed.add_field(
                    name="🧊 Anti-Farm Cooldown Triggered",
                    value=(
                        f"Too many wins too fast! Payout reduced to **{GAMBLE_FARM_PAYOUT}x** "
                        f"for the next {GAMBLE_FARM_COOLDOWN_SECONDS // 60} minutes."
                    ),
                    inline=False,
                )

        lb._append_penalty_notice(embed, multiplier, penalties)
        audit_result = await lb._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=lb._get_audit_identity(ctx.author),
            game_key="gamble",
            amount_delta=result["amount_delta"],
            balance_before=result["previous_balance"],
            balance_after=result["new_balance"],
            outcome="win" if result["won"] else "loss",
        )
        lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        lb._append_audit_footer(embed, audit_result["audit_id"])
        await self._post_game(ctx, "gamble", result["amount_delta"], embed)
        await lb._send_response(ctx, embed=embed, view=self._make_play_again_view(ctx, "gamble", bet, param_type=int))

    @commands.hybrid_command(name='roulette', aliases=['rt'])
    @app_commands.describe(bet="Amount to bet", space="Bet type: red/black/odd/even/number/range")
    async def roulette(self, ctx, bet: int | None = None, *, space: str | None = None):
        """Bet on roulette numbers, colours, or ranges for payouts up to 35:1."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "roulette"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if bet is None or space is None:
            embed = discord.Embed(title="🎰 How to play Roulette", colour=discord.Colour.blurple())
            embed.description = "**Usage:** `!roulette <bet> <space>`\n\n**Payouts & Odds:**"
            embed.add_field(name="Straight Up (35:1)", value="Numbers `0`, `00`, or `1` through `36`\n`green` (`g`, `gr`) — 0 or 00, **18:1** payout", inline=False)
            embed.add_field(
                name="Outside Bets (1:1)",
                value="`red` (`r`) / `black` (`b`)\n`even` (`e`, `ev`) / `odd` (`o`, `od`)\n`high` (`h`, `hi`) 19-36 / `low` (`l`, `lo`) 1-18",
                inline=False,
            )
            embed.add_field(name="Dozens (2:1)", value="`1st12` (1-12)\n`2nd12` (13-24)\n`3rd12` (25-36)", inline=False)
            embed.add_field(name="Columns (2:1)", value="`col1` (1,4,7…34)\n`col2` (2,5,8…35)\n`col3` (3,6,9…36)", inline=False)
            embed.add_field(
                name="Inside Bets",
                value=(
                    "**Split (17:1):** `split:1,2` — two adjacent numbers\n"
                    "**Street (11:1):** `street:1` — row of 3 (1-3, 4-6, …34-36)\n"
                    "**Corner (8:1):** `corner:1,2,4,5` — block of 4 numbers"
                ),
                inline=False,
            )
            embed.add_field(
                name="La Partage Rule",
                value="When 0 or 00 hits on an even-money bet (red/black/even/odd/high/low), half your bet is returned.",
                inline=False,
            )
            return await lb._send_response(ctx, embed=embed)

        if bet <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, bet):
            return

        space_clean = space.lower().replace(" ", "").replace("st", "").replace("nd", "").replace("rd", "").replace("th", "")
        # Shorthands for outside bets
        roulette_shorthands = {
            "r": "red", "b": "black",
            "g": "green", "gr": "green",
            "ev": "even", "e": "even",
            "o": "odd", "od": "odd",
            "h": "high", "hi": "high",
            "l": "low", "lo": "low",
        }
        space_clean = roulette_shorthands.get(space_clean, space_clean)
        reds = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}
        all_numbers = [str(n) for n in range(1, 37)] + ["0", "00"]
        columns = {
            "col1": {n for n in range(1, 37) if n % 3 == 1},
            "col2": {n for n in range(1, 37) if n % 3 == 2},
            "col3": {n for n in range(1, 37) if n % 3 == 0},
        }

        # Parse inside bets (split:X,Y  street:X  corner:X,Y,Z,W)
        inside_bet = None
        inside_numbers = set()
        if space_clean.startswith("split:"):
            try:
                nums = [int(n) for n in space_clean[6:].split(",")]
                if len(nums) == 2 and all(1 <= n <= 36 for n in nums):
                    inside_bet = "split"
                    inside_numbers = set(nums)
            except ValueError:
                pass
        elif space_clean.startswith("street:"):
            try:
                start = int(space_clean[7:])
                if 1 <= start <= 34 and (start - 1) % 3 == 0:
                    inside_bet = "street"
                    inside_numbers = {start, start + 1, start + 2}
            except ValueError:
                pass
        elif space_clean.startswith("corner:"):
            try:
                nums = [int(n) for n in space_clean[7:].split(",")]
                if len(nums) == 4 and all(1 <= n <= 36 for n in nums):
                    inside_bet = "corner"
                    inside_numbers = set(nums)
            except ValueError:
                pass

        valid_bets = all_numbers + ["red", "black", "even", "odd", "high", "low", "112", "212", "312", "green", "col1", "col2", "col3"]
        if space_clean not in valid_bets and inside_bet is None:
            return await lb._send_response(ctx, "❌ Invalid bet! Type `!rt` by itself to see all valid betting options.")

        display_names = {"112": "1ST 12", "212": "2ND 12", "312": "3RD 12",
                         "col1": "Column 1", "col2": "Column 2", "col3": "Column 3"}
        if inside_bet:
            display_space = f"{inside_bet.upper()} {','.join(str(n) for n in sorted(inside_numbers))}"
        else:
            display_space = display_names.get(space_clean, space_clean.upper())

        deduct_result = await lb._deduct_and_audit_wager(ctx, "roulette", bet)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{bet:,}** Bot Bucks to bet!")

        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)

        embed = discord.Embed(title="🎰 Roulette", colour=discord.Colour.gold())
        embed.description = f"**{ctx.author.display_name}** bet **{bet:,}** bucks on **{display_space}**.\n\n🎡 *The wheel is spinning...*"
        embed.set_image(url="https://media.giphy.com/media/26FPon5f89KixBvDW/giphy.gif")
        msg = await lb._send_response(ctx, embed=embed)

        await asyncio.sleep(3)

        result_num = self._rng.choice(all_numbers)
        if result_num in ["0", "00"]:
            result_color = "green"
            color_emoji = "🟢"
        elif int(result_num) in reds:
            result_color = "red"
            color_emoji = "🔴"
        else:
            result_color = "black"
            color_emoji = "⚫"

        payout_mult = 0
        result_int = int(result_num) if result_num not in ["0", "00"] else 0

        if inside_bet:
            if result_int > 0 and result_int in inside_numbers:
                if inside_bet == "split":
                    payout_mult = ROULETTE_SPLIT_PAYOUT
                elif inside_bet == "street":
                    payout_mult = ROULETTE_STREET_PAYOUT
                elif inside_bet == "corner":
                    payout_mult = ROULETTE_CORNER_PAYOUT
        elif space_clean in all_numbers:
            if space_clean == result_num:
                payout_mult = 36
        elif space_clean == "green":
            if result_color == "green":
                payout_mult = 19  # 18:1 net (bet + 18x profit)
        elif space_clean in ["red", "black"]:
            if space_clean == result_color:
                payout_mult = 2
        elif space_clean in ["even", "odd"] and result_color != "green":
            is_even = int(result_num) % 2 == 0
            if (is_even and space_clean == "even") or (not is_even and space_clean == "odd"):
                payout_mult = 2
        elif space_clean in ["high", "low"] and result_color != "green":
            val = int(result_num)
            if (val <= 18 and space_clean == "low") or (val >= 19 and space_clean == "high"):
                payout_mult = 2
        elif space_clean in ["112", "212", "312"] and result_color != "green":
            val = int(result_num)
            if (
                (space_clean == "112" and 1 <= val <= 12)
                or (space_clean == "212" and 13 <= val <= 24)
                or (space_clean == "312" and 25 <= val <= 36)
            ):
                payout_mult = 3
        elif space_clean in columns and result_int > 0:
            if result_int in columns[space_clean]:
                payout_mult = ROULETTE_COLUMN_PAYOUT

        # La Partage: even-money bets get half back when result is green (0/00)
        even_money_bets = {"red", "black", "even", "odd", "high", "low"}
        la_partage = (result_color == "green" and payout_mult == 0
                      and space_clean in even_money_bets)
        partage_refund = bet // 2 if la_partage else 0

        raw_payout = bet * payout_mult
        effective_payout = lb._apply_multiplier(raw_payout, multiplier) if raw_payout > 0 else 0
        embed.set_image(url=None)
        embed.description = f"**{ctx.author.display_name}** bet **{bet:,}** bucks on **{display_space}**."
        embed.add_field(name="The Spin", value=f"The ball landed on... **{color_emoji} {result_num} {result_color.upper()}**!", inline=False)

        if effective_payout > 0:
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
            await lb.server_leaderboard.record_game_result(ctx.author.id, "roulette", True)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="roulette",
                amount_delta=effective_payout - bet,
                balance_before=deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome="win",
            )
            if effective_payout - bet >= max(BIG_WIN_THRESHOLD, bet):
                embed.colour = discord.Colour.gold()
                embed.description = f"{BIG_WIN_MESSAGE}\n\n{embed.description}"
            else:
                embed.colour = discord.Colour.green()
            embed.add_field(
                name="Result",
                value=f"🎉 **WINNER!** You won **{effective_payout:,}** Bucks! (net +{effective_payout - bet:,})\n💰 **Wallet:** {add_result['new_balance']:,}",
                inline=False,
            )
            lb._append_penalty_notice(embed, multiplier, penalties)
        elif la_partage:
            # La Partage — return half the bet
            refund_result = await lb.server_leaderboard.modify_currency(ctx.author.id, partage_refund)
            await lb.server_leaderboard.record_game_result(ctx.author.id, "roulette", False)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="roulette",
                amount_delta=-(bet - partage_refund),
                balance_before=deduct_result["previous_balance"],
                balance_after=refund_result["new_balance"],
                outcome="loss_la_partage",
            )
            embed.colour = discord.Colour.dark_gold()
            embed.add_field(
                name="Result",
                value=(
                    f"🟢 **La Partage!** The ball landed on green with an even-money bet.\n"
                    f"Half your bet returned: **+{partage_refund:,}** Bucks.\n"
                    f"📉 Net loss: **{bet - partage_refund:,}** · 💰 **Wallet:** {refund_result['new_balance']:,}"
                ),
                inline=False,
            )
        else:
            await lb.server_leaderboard.record_game_result(ctx.author.id, "roulette", False)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="roulette",
                amount_delta=-bet,
                balance_before=deduct_result["previous_balance"],
                balance_after=deduct_result["new_balance"],
                outcome="loss",
            )
            embed.colour = discord.Colour.red()
            embed.add_field(
                name="Result",
                value=f"📉 **BUST!** You lost your bet.\n💰 **Wallet:** {deduct_result['new_balance']:,}",
                inline=False,
            )
            # raw_payout > 0 means they'd have won but penalty zeroed it out — still notify
            if raw_payout > 0 and effective_payout == 0:
                lb._append_penalty_notice(embed, multiplier, penalties)

        lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        lb._append_audit_footer(embed, audit_result["audit_id"])
        rt_delta = effective_payout - bet if effective_payout > 0 else (-(bet - partage_refund) if la_partage else -bet)
        await self._post_game(ctx, "roulette", rt_delta, embed)
        await msg.edit(embed=embed, view=self._make_play_again_view(ctx, "roulette", amount, param_name="bet", param_type=int))

    @commands.hybrid_command(name='blackjack', aliases=['bj'])
    @app_commands.describe(bet="Amount to bet", pairs_bet="Optional Perfect Pairs side bet")
    async def blackjack(self, ctx, bet: int | None = None, pairs_bet: int | None = None):
        """Play blackjack against the dealer and try to get closest to 21 without busting."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "blackjack"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if bet is None or str(bet).lower() == 'help':
            embed = discord.Embed(title="🃏 How to play Blackjack", colour=discord.Colour.blurple())
            embed.description = (
                "**Usage:** `!blackjack <bet> [pairs_bet]`\n\n**Rules:**\n"
                "- Get closer to 21 than the dealer without going over.\n"
                "- Blackjack (Natural 21) pays **1.5x** your bet.\n"
                "- Normal wins pay **1x** your bet.\n"
                "- Ties push (refund).\n"
                "- Dealer stands on 17.\n\n"
                "**Actions:**\n"
                "**Double Down** — On your first 2 cards, double your bet for exactly 1 more card.\n"
                "**Split** — If your first 2 cards match rank, split into two hands (costs an extra bet).\n"
                "**Insurance** — When dealer shows an Ace, bet half your wager. Pays **2:1** if dealer has blackjack.\n"
                "**Surrender** — On your first 2 cards, forfeit half your bet and end the hand.\n\n"
                "**Perfect Pairs Side Bet:**\n"
                f"Add an optional `pairs_bet` — evaluated on your first 2 cards:\n"
                f"- Perfect Pair (same rank & suit): **{BLACKJACK_PERFECT_PAIR_PAYOUT}:1**\n"
                f"- Colored Pair (same rank & color): **{BLACKJACK_COLORED_PAIR_PAYOUT}:1**\n"
                f"- Mixed Pair (same rank, diff color): **{BLACKJACK_MIXED_PAIR_PAYOUT}:1**"
            )
            return await lb._send_response(ctx, embed=embed)

        if bet <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, bet):
            return

        if pairs_bet is not None and pairs_bet <= 0:
            return await lb._send_response(ctx, "❌ Pairs bet must be at least 1 Bot Buck!")

        total_deduct = bet + (pairs_bet or 0)
        deduct_result = await lb._deduct_and_audit_wager(ctx, "blackjack", total_deduct)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{total_deduct:,}** Bot Bucks to bet!")

        # Setup the deck
        suits = ['♠️', '♥️', '♣️', '♦️']
        ranks = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
        deck = [{'rank': r, 'suit': s} for s in suits for r in ranks]
        self._rng.shuffle(deck)

        player_hand = [deck.pop(), deck.pop()]
        dealer_hand = [deck.pop(), deck.pop()]

        # Evaluate Perfect Pairs side bet at deal time
        pairs_result = None
        pairs_payout = 0
        if pairs_bet:
            c1, c2 = player_hand[0], player_hand[1]
            if c1['rank'] == c2['rank']:
                red_suits = {'♥️', '♦️'}
                if c1['suit'] == c2['suit']:
                    pairs_result = "perfect"
                    pairs_payout = pairs_bet * BLACKJACK_PERFECT_PAIR_PAYOUT
                elif (c1['suit'] in red_suits) == (c2['suit'] in red_suits):
                    pairs_result = "colored"
                    pairs_payout = pairs_bet * BLACKJACK_COLORED_PAIR_PAYOUT
                else:
                    pairs_result = "mixed"
                    pairs_payout = pairs_bet * BLACKJACK_MIXED_PAIR_PAYOUT

            # Credit pairs winnings immediately (loss already deducted above)
            if pairs_payout > 0:
                await lb.server_leaderboard.modify_currency(ctx.author.id, pairs_payout)

        view = BlackjackView(lb, ctx, bet, deck, player_hand, dealer_hand, deduct_result,
                             pairs_bet=pairs_bet or 0, pairs_result=pairs_result, pairs_payout=pairs_payout)

        p_score = calculate_bj_score(player_hand)
        d_score = calculate_bj_score(dealer_hand)

        # Check for immediate Natural 21s
        if p_score == 21:
            if d_score == 21:
                await view._end_game(None, "push", 0, "double_blackjack")
            else:
                await view._end_game(None, "win", int(bet * 1.5), "natural_blackjack")
            return

        # Set initial button states
        for child in view.children:
            if isinstance(child, discord.ui.Button):
                if child.label == "Split":
                    child.disabled = not view._can_split()
                elif child.label == "Insurance":
                    child.disabled = not view._can_insure()
                elif child.label == "Surrender":
                    child.disabled = not view._can_surrender()

        embed = discord.Embed(title="🃏 Blackjack", colour=discord.Colour.blurple())
        embed.add_field(name="Your Hand", value=f"{format_hand(player_hand)}\nScore: **{p_score}**", inline=True)
        embed.add_field(name="Dealer's Hand", value=f"{format_hand(dealer_hand, hidden=True)}\nScore: **?**", inline=True)
        footer_text = f"Bet: {bet:,} Bucks"
        if pairs_bet:
            pairs_status = f" | Pairs: {pairs_bet:,}"
            if pairs_result:
                pairs_status += f" ({pairs_result.title()} Pair!)"
            else:
                pairs_status += " (no pair)"
            footer_text += pairs_status
        embed.set_footer(text=footer_text)

        msg = await lb._send_response(ctx, embed=embed, view=view)
        view.message = msg

    @commands.hybrid_command(name='craps', aliases=['cr'])
    @app_commands.describe(amount="Amount to bet", bet_type="over, under, or exact number (2-12)")
    async def craps(self, ctx, amount: str | None = None, bet_type: str | None = None):
        """Roll two dice and bet whether the total lands over, under, or exactly on seven."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "craps"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or bet_type is None or amount.lower() == 'help':
            embed = discord.Embed(title="🎲 How to play Craps", colour=discord.Colour.blurple())
            embed.description = "**Usage:** `!craps <amount> <bet_type>` (alias: `!cr`)\n**Shorthands:** `o` = over, `u` = under, `e` = exact\n\n**Bet Types & Payouts:**"
            embed.add_field(name="over", value=f"Bet the dice sum > 7, **{CRAPS_PAYOUT_OVER_UNDER}x** payout (~49% win chance)", inline=False)
            embed.add_field(name="under", value=f"Bet the dice sum < 7, **{CRAPS_PAYOUT_OVER_UNDER}x** payout (~49% win chance)", inline=False)
            embed.add_field(name="exact", value=f"Bet the dice sum = 7, **{CRAPS_PAYOUT_EXACT}x** payout (~17% win chance)", inline=False)
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount. Usage: `!craps <amount> <bet_type>`")

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        bet_type_clean = bet_type.lower()
        if bet_type_clean in ("o", "ov"):
            bet_type_clean = "over"
        elif bet_type_clean in ("u", "un"):
            bet_type_clean = "under"
        elif bet_type_clean in ("e", "ex"):
            bet_type_clean = "exact"
        if bet_type_clean not in ["over", "under", "exact"]:
            return await lb._send_response(ctx, "❌ Invalid bet type! Use 'over', 'under', or 'exact'.")

        deduct_result = await lb._deduct_and_audit_wager(ctx, "craps", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)

        dice1 = self._rng.randint(1, 6)
        dice2 = self._rng.randint(1, 6)
        total = dice1 + dice2

        won = False
        raw_payout = 0
        if bet_type_clean == "over" and total > 7:
            won = True
            raw_payout = amount * CRAPS_PAYOUT_OVER_UNDER
        elif bet_type_clean == "under" and total < 7:
            won = True
            raw_payout = amount * CRAPS_PAYOUT_OVER_UNDER
        elif bet_type_clean == "exact" and total == 7:
            won = True
            raw_payout = amount * CRAPS_PAYOUT_EXACT

        effective_payout = lb._apply_multiplier(raw_payout, multiplier) if won else 0

        if won:
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
            await lb.server_leaderboard.record_game_result(ctx.author.id, "craps", True)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="craps",
                amount_delta=effective_payout - amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=f"win_{bet_type_clean}_{total}",
            )
            embed = build_game_result_embed(
                "🎲 Craps",
                f"**{ctx.author.display_name}** bet **{amount:,}** bucks on **{bet_type_clean}**.\n\n🎲 Dice: **{dice1}** + **{dice2}** = **{total}**\n\n🎉 **WINNER!** You won **{effective_payout:,}** Bucks! (net +{effective_payout - amount:,})\n💰 **Wallet:** {add_result['new_balance']:,}",
                won=True,
                payout=effective_payout - amount,
            )
            lb._append_penalty_notice(embed, multiplier, penalties)
        else:
            await lb.server_leaderboard.record_game_result(ctx.author.id, "craps", False)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="craps",
                amount_delta=-amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=deduct_result["new_balance"],
                outcome=f"loss_{bet_type_clean}_{total}",
            )
            embed = build_game_result_embed(
                "🎲 Craps",
                f"**{ctx.author.display_name}** bet **{amount:,}** bucks on **{bet_type_clean}**.\n\n🎲 Dice: **{dice1}** + **{dice2}** = **{total}**\n\n📉 **BUST!** You lost your bet.\n💰 **Wallet:** {deduct_result['new_balance']:,}",
                won=False,
            )

        lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        lb._append_audit_footer(embed, audit_result["audit_id"])
        await self._post_game(ctx, "craps", effective_payout - amount if won else -amount, embed)
        await lb._send_response(ctx, embed=embed, view=self._make_play_again_view(ctx, "craps", amount))

    def _evaluate_slot_line(self, reels: list[str], bet: int) -> tuple[int, bool]:
        """Evaluate a single slot line. Returns (raw_payout, progressive_hit)."""
        r1, r2, r3 = reels
        if r1 == r2 == r3 == "7️⃣":
            return int(self._progressive_jackpot), True
        if r1 == r2 == r3:
            return bet * SLOTS_JACKPOT_MULTIPLIER, False
        if r1 == r2 or r1 == r3 or r2 == r3:
            return bet * SLOTS_TWO_MATCH_MULTIPLIER, False
        return 0, False

    @commands.hybrid_command(name='slots', aliases=['sl'])
    @app_commands.describe(amount="Amount to bet", lines="Number of lines (1 or 3)")
    async def slots(self, ctx, amount: int | None = None, lines: int | None = None):
        """Spin the slot machine for two-match and jackpot three-match payouts."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "slots"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or str(amount).lower() == 'help':
            embed = discord.Embed(title="🎰 How to play Slots", colour=discord.Colour.blurple())
            embed.description = (
                "**Usage:** `!slots <amount> [lines]` (alias: `!sl`)\n\n"
                "**Lines:** 1 (default) or 3 — cost is `bet × lines`\n"
                "3-line mode generates a 3×3 grid and evaluates top/middle/bottom rows.\n\n"
                "**Payouts:**"
            )
            embed.add_field(name="Three matching symbols", value=f"**{SLOTS_JACKPOT_MULTIPLIER}x** payout (~1.5% win chance)", inline=False)
            embed.add_field(name="Two matching symbols", value=f"**{SLOTS_TWO_MATCH_MULTIPLIER}x** payout (~25% win chance)", inline=False)
            embed.add_field(name="Three 7️⃣ — Progressive!", value=f"Win the **Progressive Jackpot** (currently **{int(self._progressive_jackpot):,}** Bucks!)\nProgressive only triggers on single-line mode.", inline=False)
            embed.add_field(name="No matches", value="Lose your bet", inline=False)
            embed.add_field(name="⭐ Free Spins", value=f"Three {SLOTS_SCATTER_SYMBOL} scatters in a grid (3-line) or all 3 reels (1-line) award **{SLOTS_FREE_SPIN_COUNT} free spins**!", inline=False)
            embed.add_field(name="Symbols", value=" | ".join(SLOTS_SYMBOLS), inline=False)
            return await lb._send_response(ctx, embed=embed)

        num_lines = lines if lines in (1, 3) else 1
        total_cost = amount * num_lines

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        deduct_result = await lb._deduct_and_audit_wager(ctx, "slots", total_cost)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{total_cost:,}** Bot Bucks to bet!")

        # Contribute to progressive jackpot (single-line only)
        if num_lines == 1:
            self._progressive_jackpot += amount * SLOTS_PROGRESSIVE_CONTRIBUTION

        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)

        # Generate reels
        if num_lines == 3:
            # 3×3 grid: 3 rows of 3 symbols
            grid = [[self._rng.choice(SLOTS_SYMBOLS) for _ in range(3)] for _ in range(3)]
            rows = grid  # top, middle, bottom
            grid_str = "\n".join(f"{'  |  '.join(row)}" for row in grid)

            # Evaluate each row
            total_raw = 0
            line_results = []
            for i, row in enumerate(rows):
                line_pay, _ = self._evaluate_slot_line(row, amount)
                # No progressive in multi-line
                if row[0] == row[1] == row[2] == "7️⃣":
                    line_pay = amount * SLOTS_JACKPOT_MULTIPLIER  # regular 3-match, not progressive
                total_raw += line_pay
                if line_pay > 0:
                    line_results.append(f"Row {i+1}: **{line_pay:,}** Bucks")

            # Check for free spins: 3 scatters anywhere in grid
            all_symbols = [s for row in grid for s in row]
            scatter_count = all_symbols.count(SLOTS_SCATTER_SYMBOL)
            free_spin_winnings = 0
            free_spin_details = []
            if scatter_count >= 3:
                for spin_num in range(SLOTS_FREE_SPIN_COUNT):
                    fs_grid = [[self._rng.choice(SLOTS_SYMBOLS) for _ in range(3)] for _ in range(3)]
                    fs_total = 0
                    for row in fs_grid:
                        lp, _ = self._evaluate_slot_line(row, amount)
                        if row[0] == row[1] == row[2] == "7️⃣":
                            lp = amount * SLOTS_JACKPOT_MULTIPLIER
                        fs_total += lp
                    free_spin_winnings += fs_total
                    fs_str = " | ".join("".join(row) for row in fs_grid)
                    if fs_total > 0:
                        free_spin_details.append(f"Spin {spin_num+1}: {fs_str} → **+{fs_total:,}**")
                    else:
                        free_spin_details.append(f"Spin {spin_num+1}: {fs_str} → 0")
                total_raw += free_spin_winnings

            raw_payout = total_raw
            progressive_hit = False
            reels_str = grid_str
        else:
            # Single line (original behavior)
            reel1, reel2, reel3 = self._rng.choices(SLOTS_SYMBOLS, k=3)
            reels_str = f"{reel1} | {reel2} | {reel3}"
            raw_payout, progressive_hit = self._evaluate_slot_line([reel1, reel2, reel3], amount)
            if progressive_hit:
                self._progressive_jackpot = SLOTS_PROGRESSIVE_SEED

            # Free spins: all 3 reels are scatter
            free_spin_winnings = 0
            free_spin_details = []
            scatter_count = 0
            line_results = []
            if reel1 == reel2 == reel3 == SLOTS_SCATTER_SYMBOL:
                scatter_count = 3
                for spin_num in range(SLOTS_FREE_SPIN_COUNT):
                    fs1, fs2, fs3 = self._rng.choices(SLOTS_SYMBOLS, k=3)
                    fs_pay, _ = self._evaluate_slot_line([fs1, fs2, fs3], amount)
                    # No progressive from free spins
                    if fs1 == fs2 == fs3 == "7️⃣":
                        fs_pay = amount * SLOTS_JACKPOT_MULTIPLIER
                    free_spin_winnings += fs_pay
                    if fs_pay > 0:
                        free_spin_details.append(f"Spin {spin_num+1}: {fs1} | {fs2} | {fs3} → **+{fs_pay:,}**")
                    else:
                        free_spin_details.append(f"Spin {spin_num+1}: {fs1} | {fs2} | {fs3} → 0")
                raw_payout += free_spin_winnings

        effective_payout = lb._apply_multiplier(raw_payout, multiplier) if raw_payout > 0 else 0
        won = raw_payout > 0

        if won:
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
            await lb.server_leaderboard.record_game_result(ctx.author.id, "slots", True)
            outcome_str = "win_progressive" if progressive_hit else f"win_{num_lines}line"
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="slots",
                amount_delta=effective_payout - total_cost,
                balance_before=deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=outcome_str,
            )

            desc_parts = [f"**{ctx.author.display_name}** bet **{total_cost:,}** bucks{f' ({num_lines} lines)' if num_lines > 1 else ''}.\n\n{reels_str}\n"]
            if progressive_hit:
                desc_parts.append(f"🎰🎰🎰 **PROGRESSIVE JACKPOT!!!** 🎰🎰🎰\nYou won **{effective_payout:,}** Bucks!")
            else:
                if line_results:
                    desc_parts.append("\n".join(line_results))
                net = effective_payout - total_cost
                if net >= 0:
                    desc_parts.append(f"\n🎉 **WINNER!** You won **{effective_payout:,}** Bucks! (net +{net:,})")
                else:
                    desc_parts.append(f"\n🎉 **Partial win!** Won **{effective_payout:,}** Bucks back. (net {net:,})")

            if scatter_count >= 3:
                desc_parts.append(f"\n\n⭐ **FREE SPINS!** {SLOTS_FREE_SPIN_COUNT} bonus spins:")
                desc_parts.append("\n".join(free_spin_details))
                desc_parts.append(f"Free spin winnings: **{free_spin_winnings:,}**")

            desc_parts.append(f"\n💰 **Wallet:** {add_result['new_balance']:,}")
            embed = build_game_result_embed("🎰 Slots", "\n".join(desc_parts), won=True, payout=effective_payout - total_cost)
            lb._append_penalty_notice(embed, multiplier, penalties)
        else:
            await lb.server_leaderboard.record_game_result(ctx.author.id, "slots", False)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="slots",
                amount_delta=-total_cost,
                balance_before=deduct_result["previous_balance"],
                balance_after=deduct_result["new_balance"],
                outcome=f"loss_{num_lines}line",
            )
            embed = build_game_result_embed(
                "🎰 Slots",
                f"**{ctx.author.display_name}** bet **{total_cost:,}** bucks{f' ({num_lines} lines)' if num_lines > 1 else ''}.\n\n{reels_str}\n\n📉 **BUST!** You lost your bet.\n💰 **Wallet:** {deduct_result['new_balance']:,}\n🎰 Progressive Jackpot: **{int(self._progressive_jackpot):,}** Bucks",
                won=False,
            )

        lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        lb._append_audit_footer(embed, audit_result["audit_id"])
        slots_delta = effective_payout - total_cost if won else -total_cost
        await self._post_game(ctx, "slots", slots_delta, embed)
        await lb._send_response(ctx, embed=embed, view=self._make_play_again_view(ctx, "slots", amount))

    @commands.hybrid_command(name='highlow', aliases=['hl'])
    @app_commands.describe(amount="Amount to bet", guess="high or low")
    async def highlow(self, ctx, amount: str | None = None, guess: str | None = None):
        """Draw a card, then guess whether the next card will be higher or lower."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "highlow"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or amount.lower() == 'help':
            embed = discord.Embed(title="🃏 How to play High-Low", colour=discord.Colour.blurple())
            embed.description = (
                "**Usage:** `!highlow <amount>` — draw a card, then choose via buttons (alias: `!hl`)\n"
                "**Usage:** `!highlow <amount> <guess>` — quick play in one command\n"
                "**Shorthands:** `h` = higher, `l` = lower\n\n"
                "**Guesses & Payouts:**"
            )
            embed.add_field(name="higher", value=f"Guess next card > first card, **{HIGHLOW_PAYOUT}x** payout (~50% win chance)", inline=False)
            embed.add_field(name="lower", value=f"Guess next card < first card, **{HIGHLOW_PAYOUT}x** payout (~50% win chance)", inline=False)
            embed.add_field(name="Note", value="Ties result in a push (no win/loss). Timed-out interactive games refund the bet.", inline=False)
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount. Usage: `!highlow <amount>`")

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        if guess is not None:
            guess_clean = guess.lower()
            if guess_clean in ("h", "hi", "high"):
                guess_clean = "higher"
            elif guess_clean in ("l", "lo", "low"):
                guess_clean = "lower"
            if guess_clean not in ["higher", "lower"]:
                return await lb._send_response(ctx, "❌ Invalid guess! Use 'higher' or 'lower'.")
        else:
            guess_clean = None

        deduct_result = await lb._deduct_and_audit_wager(ctx, "highlow", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        # Simplified deck: values 1-13, ignore suits
        deck = list(range(1, 14)) * 4  # 4 suits
        self._rng.shuffle(deck)
        first_card = deck.pop()

        # Interactive path: no guess provided — show first card with Higher/Lower buttons
        if guess_clean is None:
            embed = discord.Embed(
                title="🃏 High-Low",
                description=(
                    f"**{ctx.author.display_name}** drew their first card...\n\n"
                    f"🎴 **{first_card}**\n\n"
                    f"Will the next card be **higher** or **lower**?\n"
                    f"Bet: **{amount:,}** Bucks"
                ),
                colour=discord.Colour.blurple(),
            )
            view = HighLowView(lb, ctx, amount, first_card, deck, deduct_result)
            msg = await lb._send_response(ctx, embed=embed, view=view)
            view.message = msg
            return

        # Quick-play path: guess was provided inline
        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)

        second_card = deck.pop()

        won = False
        raw_payout = 0
        if (guess_clean == "higher" and second_card > first_card) or (guess_clean == "lower" and second_card < first_card):
            won = True
            raw_payout = amount * HIGHLOW_PAYOUT
        elif second_card == first_card:
            # Push: refund bet (no winnings, so no penalty applies)
            refund_result = await lb.server_leaderboard.modify_currency(ctx.author.id, amount)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="highlow",
                amount_delta=0,
                balance_before=deduct_result["previous_balance"],
                balance_after=refund_result["new_balance"],
                outcome=f"push_{first_card}_{second_card}",
            )
            embed = discord.Embed(
                title="🃏 High-Low",
                description=(
                    f"**{ctx.author.display_name}** bet **{amount:,}** bucks on **{guess_clean}**.\n\n"
                    f"First card: **{first_card}** → Second card: **{second_card}**\n\n"
                    f"🤝 **PUSH!** It's a tie, bet refunded.\n"
                    f"💰 **Wallet:** {refund_result['new_balance']:,}"
                ),
                colour=discord.Colour.blue(),
            )
            lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
            lb._append_audit_footer(embed, audit_result["audit_id"])
            await self._post_game(ctx, "highlow", 0, embed)
            return await lb._send_response(ctx, embed=embed)

        effective_payout = lb._apply_multiplier(raw_payout, multiplier) if won else 0

        if won:
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
            await lb.server_leaderboard.record_game_result(ctx.author.id, "highlow", True)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="highlow",
                amount_delta=effective_payout - amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=f"win_{guess_clean}_{first_card}_{second_card}",
            )
            embed = discord.Embed(
                title="🃏 High-Low",
                description=(
                    f"**{ctx.author.display_name}** bet **{amount:,}** bucks on **{guess_clean}**.\n\n"
                    f"First card: **{first_card}** → Second card: **{second_card}**\n\n"
                    f"🎉 **WINNER!** You won **{effective_payout:,}** Bucks! (net +{effective_payout - amount:,})\n"
                    f"💰 **Wallet:** {add_result['new_balance']:,}"
                ),
                colour=discord.Colour.green(),
            )
            lb._append_penalty_notice(embed, multiplier, penalties)
        else:
            await lb.server_leaderboard.record_game_result(ctx.author.id, "highlow", False)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="highlow",
                amount_delta=-amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=deduct_result["new_balance"],
                outcome=f"loss_{guess_clean}_{first_card}_{second_card}",
            )
            embed = discord.Embed(
                title="🃏 High-Low",
                description=(
                    f"**{ctx.author.display_name}** bet **{amount:,}** bucks on **{guess_clean}**.\n\n"
                    f"First card: **{first_card}** → Second card: **{second_card}**\n\n"
                    f"📉 **BUST!** You lost your bet.\n"
                    f"💰 **Wallet:** {deduct_result['new_balance']:,}"
                ),
                colour=discord.Colour.red(),
            )

        lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        lb._append_audit_footer(embed, audit_result["audit_id"])
        await self._post_game(ctx, "highlow", effective_payout - amount if won else -amount, embed)
        await lb._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='coinflip', aliases=['cf', 'flip'])
    @app_commands.describe(amount="Amount to bet", side="heads or tails")
    async def coinflip(self, ctx, amount: str | None = None, side: str | None = None):
        """Call heads or tails on a coin flip to double your bet."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "coinflip"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or amount.lower() == 'help':
            embed = discord.Embed(title="🪙 How to play Coin Flip", colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `!coinflip <amount>` — flip with buttons\n"
                f"**Usage:** `!coinflip <amount> <heads/tails>` — quick flip\n"
                f"**Shorthands:** `h` = heads, `t` = tails\n\n"
                f"Call it correctly for **{COINFLIP_PAYOUT}x** your bet. 50/50 odds."
            )
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        if side is not None:
            side_clean = side.lower()
            if side_clean in ("h", "head"):
                side_clean = "heads"
            elif side_clean in ("t", "tail"):
                side_clean = "tails"
            if side_clean not in ("heads", "tails"):
                return await lb._send_response(ctx, "❌ Invalid side! Use `heads` or `tails`.")
        else:
            side_clean = None

        deduct_result = await lb._deduct_and_audit_wager(ctx, "coinflip", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        if side_clean is None:
            # Interactive path — show heads/tails buttons
            embed = discord.Embed(
                title="🪙 Coin Flip",
                description=(
                    f"**{ctx.author.display_name}** is about to flip...\n\n"
                    f"Bet: **{amount:,}** Bucks — call it!"
                ),
                colour=discord.Colour.blurple(),
            )
            view = CoinFlipView(self, ctx, amount, deduct_result)
            msg = await lb._send_response(ctx, embed=embed, view=view)
            view.message = msg
            return

        # Quick-play path — animate the flip
        flip_embed = discord.Embed(
            title="🪙 Coin Flip",
            description=f"**{ctx.author.display_name}** called **{side_clean}**...\n\n🌀 *Flipping...*",
            colour=discord.Colour.blurple(),
        )
        msg = await lb._send_response(ctx, embed=flip_embed)
        await asyncio.sleep(1.5)
        await self._resolve_coinflip(ctx, msg, amount, side_clean, deduct_result)

    async def _resolve_coinflip(self, ctx, msg, amount: int, side_clean: str, deduct_result: dict,
                                 interaction: discord.Interaction | None = None):
        """Shared resolution logic for both quick-play and interactive coin flip."""
        lb = self.lb
        result = self._rng.choice(("heads", "tails"))
        won = result == side_clean
        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)

        result_emoji = "🟡" if result == "heads" else "⚫"
        result_label = result.capitalize()

        if won:
            raw_payout = amount * COINFLIP_PAYOUT
            effective_payout = lb._apply_multiplier(raw_payout, multiplier)
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
            await lb.server_leaderboard.record_game_result(ctx.author.id, "coinflip", True)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="coinflip",
                amount_delta=effective_payout - amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=f"win_{side_clean}_{result}",
            )
            embed = build_game_result_embed(
                "🪙 Coin Flip",
                (
                    f"**{ctx.author.display_name}** called **{side_clean}**.\n\n"
                    f"{result_emoji} It's **{result_label}**!\n\n"
                    f"🎉 **WINNER!** You won **{effective_payout:,}** Bucks! (net +{effective_payout - amount:,})\n"
                    f"💰 **Wallet:** {add_result['new_balance']:,}"
                ),
                won=True,
                payout=effective_payout - amount,
            )
            lb._append_penalty_notice(embed, multiplier, penalties)
        else:
            await lb.server_leaderboard.record_game_result(ctx.author.id, "coinflip", False)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="coinflip",
                amount_delta=-amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=deduct_result["new_balance"],
                outcome=f"loss_{side_clean}_{result}",
            )
            embed = build_game_result_embed(
                "🪙 Coin Flip",
                (
                    f"**{ctx.author.display_name}** called **{side_clean}**.\n\n"
                    f"{result_emoji} It's **{result_label}**!\n\n"
                    f"📉 **WRONG CALL!** You lost your bet.\n"
                    f"💰 **Wallet:** {deduct_result['new_balance']:,}"
                ),
                won=False,
            )

        lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        lb._append_audit_footer(embed, audit_result["audit_id"])
        await self._post_game(ctx, "coinflip", effective_payout - amount if won else -amount, embed)

        play_again = self._make_play_again_view(ctx, "coinflip", amount)
        if interaction:
            await safe_edit_interaction_message(interaction, embed=embed, view=play_again)
        else:
            await msg.edit(embed=embed, view=play_again)

    @commands.hybrid_command(name='war')
    @app_commands.describe(amount="Amount to bet")
    async def war(self, ctx, amount: str | None = None):
        """Draw against the dealer in War, with ties triggering an extra showdown."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "war"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or amount.lower() == 'help':
            embed = discord.Embed(title="⚔️ How to play War", colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `!war <amount>`\n\n"
                f"You and the dealer each draw a card (1–13). Highest card wins **{WAR_PAYOUT}x** your bet.\n"
                f"If it's a tie, both draw one more card — highest of those wins.\n"
                f"A second tie is a push (bet refunded)."
            )
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        deduct_result = await lb._deduct_and_audit_wager(ctx, "war", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)

        deck = list(range(1, 14)) * 4
        self._rng.shuffle(deck)
        player_card = deck.pop()
        dealer_card = deck.pop()

        war_line = ""
        outcome_suffix = f"{player_card}_{dealer_card}"

        if player_card == dealer_card:
            # Go to war — one redraw each
            war_player = deck.pop()
            war_dealer = deck.pop()
            war_line = f"\n⚔️ **WAR!** Redraw → You: **{war_player}** vs Dealer: **{war_dealer}**"
            outcome_suffix += f"_war_{war_player}_{war_dealer}"

            if war_player == war_dealer:
                # Double tie → push
                refund_result = await lb.server_leaderboard.modify_currency(ctx.author.id, amount)
                audit_result = await lb._record_audited_transaction(
                    user_id=ctx.author.id,
                    user_identity=lb._get_audit_identity(ctx.author),
                    game_key="war",
                    amount_delta=0,
                    balance_before=deduct_result["previous_balance"],
                    balance_after=refund_result["new_balance"],
                    outcome=f"push_{outcome_suffix}",
                )
                embed = build_game_push_embed(
                    "⚔️ War",
                    (
                        f"**{ctx.author.display_name}** bet **{amount:,}** Bucks.\n\n"
                        f"You: **{player_card}** vs Dealer: **{dealer_card}**"
                        f"{war_line}\n\n"
                        f"🤝 **DOUBLE TIE — PUSH!** Bet refunded.\n"
                        f"💰 **Wallet:** {refund_result['new_balance']:,}"
                    ),
                )
                lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
                lb._append_audit_footer(embed, audit_result["audit_id"])
                await self._post_game(ctx, "war", 0, embed)
                return await lb._send_response(ctx, embed=embed)

            player_card, dealer_card = war_player, war_dealer

        won = player_card > dealer_card

        if won:
            raw_payout = amount * WAR_PAYOUT
            effective_payout = lb._apply_multiplier(raw_payout, multiplier)
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
            await lb.server_leaderboard.record_game_result(ctx.author.id, "war", True)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="war",
                amount_delta=effective_payout - amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=f"win_{outcome_suffix}",
            )
            embed = build_game_result_embed(
                "⚔️ War",
                (
                    f"**{ctx.author.display_name}** bet **{amount:,}** Bucks.\n\n"
                    f"You: **{player_card}** vs Dealer: **{dealer_card}**"
                    f"{war_line}\n\n"
                    f"🎉 **VICTORY!** You won **{effective_payout:,}** Bucks! (net +{effective_payout - amount:,})\n"
                    f"💰 **Wallet:** {add_result['new_balance']:,}"
                ),
                won=True,
                payout=effective_payout - amount,
            )
            lb._append_penalty_notice(embed, multiplier, penalties)
        else:
            await lb.server_leaderboard.record_game_result(ctx.author.id, "war", False)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="war",
                amount_delta=-amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=deduct_result["new_balance"],
                outcome=f"loss_{outcome_suffix}",
            )
            embed = build_game_result_embed(
                "⚔️ War",
                (
                    f"**{ctx.author.display_name}** bet **{amount:,}** Bucks.\n\n"
                    f"You: **{player_card}** vs Dealer: **{dealer_card}**"
                    f"{war_line}\n\n"
                    f"📉 **DEFEATED!** You lost your bet.\n"
                    f"💰 **Wallet:** {deduct_result['new_balance']:,}"
                ),
                won=False,
            )

        lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        lb._append_audit_footer(embed, audit_result["audit_id"])
        await self._post_game(ctx, "war", effective_payout - amount if won else -amount, embed)
        await lb._send_response(ctx, embed=embed, view=self._make_play_again_view(ctx, "war", amount))

    @commands.hybrid_command(name='numguess', aliases=['ng', 'guess'])
    @app_commands.describe(amount="Amount to bet", number="Your guess (1-10)")
    async def numguess(self, ctx, amount: str | None = None, number: str | None = None):
        """Guess a secret number for an exact-match jackpot or a smaller adjacent payout."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "numguess"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or amount.lower() == 'help':
            embed = discord.Embed(title="🔢 How to play Number Guess", colour=discord.Colour.blurple())
            embed.description = f"**Usage:** `!numguess <amount> <1–{NUMGUESS_RANGE}>`\n\n**Payouts:**"
            embed.add_field(name="Exact match", value=f"**{NUMGUESS_EXACT_PAYOUT}x** payout", inline=False)
            embed.add_field(name="±1 (adjacent)", value=f"**{NUMGUESS_ADJACENT_PAYOUT}x** payout", inline=False)
            embed.add_field(name="Any other", value="Lose your bet", inline=False)
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        if number is None:
            return await lb._send_response(ctx, f"❌ Pick a number 1–{NUMGUESS_RANGE}! Usage: `!numguess <amount> <number>`")

        try:
            guess = int(number)
        except ValueError:
            return await lb._send_response(ctx, f"❌ That's not a valid number. Pick 1–{NUMGUESS_RANGE}.")

        if not 1 <= guess <= NUMGUESS_RANGE:
            return await lb._send_response(ctx, f"❌ Number must be between 1 and {NUMGUESS_RANGE}.")

        deduct_result = await lb._deduct_and_audit_wager(ctx, "numguess", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)
        drawn = self._rng.randint(1, NUMGUESS_RANGE)
        diff = abs(drawn - guess)

        if diff == 0:
            raw_payout = amount * NUMGUESS_EXACT_PAYOUT
            effective_payout = lb._apply_multiplier(raw_payout, multiplier)
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
            await lb.server_leaderboard.record_game_result(ctx.author.id, "numguess", True)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="numguess",
                amount_delta=effective_payout - amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=f"exact_{guess}_{drawn}",
            )
            if effective_payout - amount >= max(BIG_WIN_THRESHOLD, amount):
                embed = discord.Embed(
                    title="🔢 Number Guess",
                    description=(
                        f"{BIG_WIN_MESSAGE}\n\n"
                        f"**{ctx.author.display_name}** guessed **{guess}** — the number was **{drawn}**.\n\n"
                        f"🎯 **EXACT MATCH!** You won **{effective_payout:,}** Bucks! (net +{effective_payout - amount:,})\n"
                        f"💰 **Wallet:** {add_result['new_balance']:,}"
                    ),
                    colour=discord.Colour.gold(),
                )
            else:
                embed = discord.Embed(
                    title="🔢 Number Guess",
                    description=(
                        f"**{ctx.author.display_name}** guessed **{guess}** — the number was **{drawn}**.\n\n"
                        f"🎯 **EXACT MATCH!** You won **{effective_payout:,}** Bucks! (net +{effective_payout - amount:,})\n"
                        f"💰 **Wallet:** {add_result['new_balance']:,}"
                    ),
                    colour=discord.Colour.gold(),
                )
            lb._append_penalty_notice(embed, multiplier, penalties)
        elif diff == 1:
            raw_payout = amount * NUMGUESS_ADJACENT_PAYOUT
            effective_payout = lb._apply_multiplier(raw_payout, multiplier)
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
            await lb.server_leaderboard.record_game_result(ctx.author.id, "numguess", True)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="numguess",
                amount_delta=effective_payout - amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=f"adjacent_{guess}_{drawn}",
            )
            if effective_payout - amount >= max(BIG_WIN_THRESHOLD, amount):
                embed = discord.Embed(
                    title="🔢 Number Guess",
                    description=(
                        f"{BIG_WIN_MESSAGE}\n\n"
                        f"**{ctx.author.display_name}** guessed **{guess}** — the number was **{drawn}**.\n\n"
                        f"📍 **SO CLOSE! (±1)** You won **{effective_payout:,}** Bucks! (net +{effective_payout - amount:,})\n"
                        f"💰 **Wallet:** {add_result['new_balance']:,}"
                    ),
                    colour=discord.Colour.gold(),
                )
            else:
                embed = discord.Embed(
                    title="🔢 Number Guess",
                    description=(
                        f"**{ctx.author.display_name}** guessed **{guess}** — the number was **{drawn}**.\n\n"
                        f"📍 **SO CLOSE! (±1)** You won **{effective_payout:,}** Bucks! (net +{effective_payout - amount:,})\n"
                        f"💰 **Wallet:** {add_result['new_balance']:,}"
                    ),
                    colour=discord.Colour.green(),
                )
            lb._append_penalty_notice(embed, multiplier, penalties)
        else:
            await lb.server_leaderboard.record_game_result(ctx.author.id, "numguess", False)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="numguess",
                amount_delta=-amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=deduct_result["new_balance"],
                outcome=f"miss_{guess}_{drawn}",
            )
            embed = discord.Embed(
                title="🔢 Number Guess",
                description=(
                    f"**{ctx.author.display_name}** guessed **{guess}** — the number was **{drawn}**.\n\n"
                    f"❌ **MISS!** You lost your bet.\n"
                    f"💰 **Wallet:** {deduct_result['new_balance']:,}"
                ),
                colour=discord.Colour.red(),
            )

        lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        lb._append_audit_footer(embed, audit_result["audit_id"])
        await self._post_game(ctx, "numguess", effective_payout - amount if won else -amount, embed)
        await lb._send_response(ctx, embed=embed, view=self._make_play_again_view(ctx, "numguess", amount))

    @commands.hybrid_command(name='pickdoor', aliases=['door', 'monty'])
    @app_commands.describe(amount="Amount to bet")
    async def pickdoor(self, ctx, amount: str | None = None):
        """Play a Monty Hall-style door game where switching gives the better odds."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "pickdoor"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or amount.lower() == 'help':
            embed = discord.Embed(title="🚪 How to play Pick a Door", colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `!pickdoor <amount>`\n\n"
                f"Three doors: one hides a prize 💎, two hide goats 🐐.\n"
                f"Pick a door, one goat door is revealed, then choose to **stay** or **switch**.\n\n"
                f"Win payout: **{PICKDOOR_PAYOUT}x** your bet.\n"
                f"*Mathematically, switching wins 2 out of 3 times!*"
            )
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        deduct_result = await lb._deduct_and_audit_wager(ctx, "pickdoor", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        embed = discord.Embed(
            title="🚪 Pick a Door",
            description=(
                f"**{ctx.author.display_name}** steps up to the doors!\n\n"
                f"🚪 **Door 1** · 🚪 **Door 2** · 🚪 **Door 3**\n\n"
                f"One hides a **prize** 💎. The other two? **Goats** 🐐.\n"
                f"Choose a door to begin!\n\n"
                f"Bet: **{amount:,}** Bucks"
            ),
            colour=discord.Colour.blurple(),
        )
        view = PickDoorView(lb, ctx, amount, deduct_result, rng=self._rng)
        msg = await lb._send_response(ctx, embed=embed, view=view)
        view.message = msg

    _FORM_ICONS = {-2: "🧊", -1: "⬇️", 0: "➡️", 1: "⬆️", 2: "🔥"}

    def _get_daily_featured(self) -> str | None:
        """Get today's featured horse, rotating daily."""
        import datetime
        today = datetime.date.today().isoformat()
        if self._daily_featured_date != today:
            self._daily_featured_horse = self._rng.choice(HORSE_RACING_NAMES)[0]
            self._daily_featured_date = today
        return self._daily_featured_horse

    def _pick_race_horses(self) -> tuple:
        """Draw 4 random horses from the name pool and shuffle the odds tiers between them.
        Applies form modifier to weights."""
        names = self._rng.sample(HORSE_RACING_NAMES, len(HORSE_RACING_TIERS))
        tiers = list(HORSE_RACING_TIERS)
        self._rng.shuffle(tiers)
        horses = []
        for (name, emoji), (payout, weight) in zip(names, tiers):
            form = self._horse_form.get(name, 0)
            adjusted_weight = max(1, weight + form * 2)
            horses.append((name, emoji, payout, adjusted_weight, form))
        return tuple(horses)

    def _update_horse_form(self, horses: tuple, finish_order: list):
        """Update horse form after a race: winner gains form, last place loses form."""
        winner_name = horses[finish_order[0]][0]
        loser_name = horses[finish_order[-1]][0]
        self._horse_form[winner_name] = min(2, self._horse_form.get(winner_name, 0) + 1)
        self._horse_form[loser_name] = max(-2, self._horse_form.get(loser_name, 0) - 1)

    async def _run_horse_race(self, ctx, msg, horse_idx: int, amount: int, deduct_result: dict,
                               interaction: discord.Interaction | None = None,
                               horses: tuple | None = None,
                               exotic_bet: str | None = None,
                               exotic_picks: list | None = None):
        """Animate and resolve a horse race. Works for both button-driven and quick-play paths."""
        lb = self.lb
        if horses is None:
            horses = self._pick_race_horses()

        def race_bar(position: int) -> str:
            filled = round(position / 10 * HORSE_RACE_BAR_LENGTH)
            return "▓" * filled + "░" * (HORSE_RACE_BAR_LENGTH - filled)

        featured = self._get_daily_featured()

        def build_race_embed(title: str, positions: list, colour: discord.Colour,
                              result_text: str = "", show_winner: bool = False) -> discord.Embed:
            lines = []
            for i, horse_data in enumerate(horses):
                name, emoji, payout, _w = horse_data[0], horse_data[1], horse_data[2], horse_data[3]
                form = horse_data[4] if len(horse_data) > 4 else 0
                bar = race_bar(positions[i])
                pct = positions[i] * 10
                prefix = "▶ " if i == horse_idx else "  "
                crown = " 🏆" if show_winner and i == winner_idx else ""
                form_icon = self._FORM_ICONS.get(form, "➡️")
                star = "⭐" if name == featured else ""
                lines.append(f"{prefix}{emoji} **{name:<14}** {form_icon}{star} `{bar}` {pct:>3}%{crown}")
            embed = discord.Embed(title=f"🏇 {title}", colour=colour)
            embed.add_field(name="Track", value="\n".join(lines), inline=False)
            if result_text:
                embed.add_field(name="Result", value=result_text, inline=False)
            player_name, player_emoji, player_payout = horses[horse_idx][0], horses[horse_idx][1], horses[horse_idx][2]
            footer = f"Your horse: {player_emoji} {player_name} ({player_payout}x) · Bet: {amount:,} Bucks"
            if featured:
                footer += f" · ⭐ Featured: {featured}"
            embed.set_footer(text=footer)
            return embed

        async def show_step(embed: discord.Embed, first: bool = False):
            if interaction:
                await safe_edit_interaction_message(interaction, embed=embed, view=None)
            else:
                await msg.edit(embed=embed)

        # Determine full finishing order by weighted random
        weights = [h[3] for h in horses]
        finish_order = []
        remaining = list(range(len(horses)))
        remaining_weights = list(weights)
        for _ in range(len(horses)):
            idx = self._rng.choices(range(len(remaining)), weights=remaining_weights)[0]
            finish_order.append(remaining[idx])
            remaining.pop(idx)
            remaining_weights.pop(idx)
        winner_idx = finish_order[0]

        # Final positions: winner at 10, others in descending order
        final_positions = [0] * len(horses)
        for rank, horse_i in enumerate(finish_order):
            final_positions[horse_i] = 10 - rank  # 10, 9, 8, 7...

        # Pre-generate full monotonically-increasing track for every horse.
        # Each track: [0, step_1, step_2, ..., step_N, final]
        tracks = []
        for i, final in enumerate(final_positions):
            intermediates = sorted(self._rng.randint(0, max(1, final)) for _ in range(HORSE_RACE_STEPS))
            tracks.append([0] + [min(p, final) for p in intermediates] + [final])

        player_name, player_emoji = horses[horse_idx][0], horses[horse_idx][1]

        # Phase 0: gates open (all at 0%)
        start_embed = build_race_embed("They're Off!", [t[0] for t in tracks], discord.Colour.blurple())
        start_embed.description = f"🚩 {player_emoji} **{player_name}** bursts out of the gates!"
        await show_step(start_embed, first=True)

        # Phases 1..HORSE_RACE_STEPS: intermediate visual updates
        step_labels = [f"Lap {s} of {HORSE_RACE_STEPS}" for s in range(1, HORSE_RACE_STEPS + 1)]
        step_labels[-1] = "Final Stretch!"
        for step in range(1, HORSE_RACE_STEPS + 1):
            await asyncio.sleep(HORSE_RACE_STEP_DELAY)
            step_embed = build_race_embed(step_labels[step - 1], [t[step] for t in tracks], discord.Colour.yellow())
            await show_step(step_embed)

        # Final delay then resolve payouts and show finish
        await asyncio.sleep(HORSE_RACE_STEP_DELAY)
        # Update horse form based on race results
        self._update_horse_form(horses, finish_order)

        # Determine if bet won
        payout_mult = horses[horse_idx][2]
        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)

        # Daily featured bonus: 1.5x if player bet on today's featured horse and won
        featured_bonus = False

        if exotic_bet == "exacta":
            won = finish_order[:2] == exotic_picks
            if won:
                payout_mult = payout_mult * HORSE_EXACTA_PAYOUT_MULT
        elif exotic_bet == "trifecta":
            won = finish_order[:3] == exotic_picks
            if won:
                payout_mult = payout_mult * HORSE_TRIFECTA_PAYOUT_MULT
        else:
            won = horse_idx == winner_idx

        finish_str = " → ".join(f"{horses[i][1]} {horses[i][0]}" for i in finish_order)

        if won:
            winner_name, winner_emoji = horses[winner_idx][0], horses[winner_idx][1]
            # Apply daily featured bonus
            if player_name == featured and featured is not None:
                payout_mult = payout_mult * 1.5
                featured_bonus = True
            raw_payout = int(amount * payout_mult)
            effective_payout = lb._apply_multiplier(raw_payout, multiplier)
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
            await lb.server_leaderboard.record_game_result(ctx.author.id, "horserace", True)
            bet_type_str = exotic_bet or "win"
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="horserace",
                amount_delta=effective_payout - amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=f"win_{bet_type_str}_{player_name.replace(' ', '_')}",
            )
            win_label = f"**{exotic_bet.upper()}!**" if exotic_bet else "**YOUR HORSE WON!**"
            featured_line = "\n⭐ **Featured Horse Bonus: 1.5x!**" if featured_bonus else ""
            result_text = (
                f"🏆 **{winner_emoji} {winner_name}** wins the race!\n"
                f"📊 Finish: {finish_str}\n\n"
                f"🎉 {win_label} You earned **{effective_payout:,}** Bucks! (net +{effective_payout - amount:,}){featured_line}\n"
                f"💰 **Wallet:** {add_result['new_balance']:,}"
            )
            race_colour = discord.Colour.gold() if effective_payout - amount >= max(BIG_WIN_THRESHOLD, amount) else discord.Colour.green()
            if effective_payout - amount >= max(BIG_WIN_THRESHOLD, amount):
                result_text = f"{BIG_WIN_MESSAGE}\n\n{result_text}"
            final_embed = build_race_embed("Race Finished!", [t[-1] for t in tracks], race_colour,
                                           result_text, show_winner=True)
            lb._append_penalty_notice(final_embed, multiplier, penalties)
        else:
            actual_winner_name, actual_winner_emoji = horses[winner_idx][0], horses[winner_idx][1]
            await lb.server_leaderboard.record_game_result(ctx.author.id, "horserace", False)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="horserace",
                amount_delta=-amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=deduct_result["new_balance"],
                outcome=f"loss_{player_name.replace(' ', '_')}_won_{actual_winner_name.replace(' ', '_')}",
            )
            result_text = (
                f"🏆 **{actual_winner_emoji} {actual_winner_name}** wins the race!\n"
                f"📊 Finish: {finish_str}\n\n"
                f"📉 **{'Your exotic bet missed' if exotic_bet else 'Your horse did not place'}!** Better luck next time!\n"
                f"💰 **Wallet:** {deduct_result['new_balance']:,}"
            )
            final_embed = build_race_embed("Race Finished!", [t[-1] for t in tracks], discord.Colour.red(),
                                           result_text, show_winner=True)

        lb._append_rapid_gambling_warning(final_embed, audit_result["show_warning"])
        lb._append_audit_footer(final_embed, audit_result["audit_id"])
        await self._post_game(ctx, "horserace", effective_payout - amount if won else -amount, final_embed)
        await show_step(final_embed)

    @commands.hybrid_command(name='race', aliases=['horserace', 'horses', 'hr'])
    @app_commands.describe(amount="Amount to bet", horse="Horse number, or 'exacta 1,2' / 'trifecta 1,2,3'")
    async def race(self, ctx, amount: str | None = None, *, horse: str | None = None):
        """Bet on a horse race with randomized odds tiers and animated results."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "horserace"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or amount.lower() == 'help':
            embed = discord.Embed(title="🏇 How to play Horse Racing", colour=discord.Colour.blurple())
            tier_names = ["Favorite", "Contender", "Dark Horse", "Longshot"]
            embed.description = (
                f"**Usage:** `!race <amount>` — pick your horse via buttons\n"
                f"**Usage:** `!race <amount> <1–{len(HORSE_RACING_TIERS)}>` — quick play\n\n"
                f"Each race draws **4 random horses** from a pool of {len(HORSE_RACING_NAMES)} "
                f"and shuffles the odds between them — no two races are the same!\n\n"
                f"**Odds Tiers** *(randomly assigned each race):*"
            )
            for i, (payout, weight) in enumerate(HORSE_RACING_TIERS):
                embed.add_field(
                    name=tier_names[i],
                    value=f"**{payout}x** payout · ~{weight}% win chance",
                    inline=True,
                )
            embed.add_field(
                name="🏅 Exotic Bets",
                value=(
                    f"**Exacta** (`!race <amount> exacta <1st>,<2nd>`) — Pick top 2 in order → **{HORSE_EXACTA_PAYOUT_MULT}x** horse payout\n"
                    f"**Trifecta** (`!race <amount> trifecta <1st>,<2nd>,<3rd>`) — Pick top 3 in order → **{HORSE_TRIFECTA_PAYOUT_MULT}x** horse payout"
                ),
                inline=False,
            )
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        horse_idx = None
        exotic_bet = None  # None, "exacta", or "trifecta"
        exotic_picks = []
        if horse is not None:
            horse_parts = horse.strip().split()
            if horse_parts[0].lower() in ("exacta", "ex"):
                exotic_bet = "exacta"
                if len(horse_parts) < 2:
                    return await lb._send_response(ctx, "❌ Usage: `!race <amount> exacta <1st>,<2nd>`")
                try:
                    exotic_picks = [int(n) - 1 for n in horse_parts[1].split(",")]
                except ValueError:
                    return await lb._send_response(ctx, "❌ Provide horse numbers separated by commas, e.g. `exacta 1,3`")
                if len(exotic_picks) != 2 or not all(0 <= p < len(HORSE_RACING_TIERS) for p in exotic_picks):
                    return await lb._send_response(ctx, f"❌ Exacta needs 2 horse numbers (1–{len(HORSE_RACING_TIERS)}).")
                horse_idx = exotic_picks[0]  # primary horse for display
            elif horse_parts[0].lower() in ("trifecta", "tri"):
                exotic_bet = "trifecta"
                if len(horse_parts) < 2:
                    return await lb._send_response(ctx, "❌ Usage: `!race <amount> trifecta <1st>,<2nd>,<3rd>`")
                try:
                    exotic_picks = [int(n) - 1 for n in horse_parts[1].split(",")]
                except ValueError:
                    return await lb._send_response(ctx, "❌ Provide horse numbers separated by commas, e.g. `trifecta 1,3,2`")
                if len(exotic_picks) != 3 or not all(0 <= p < len(HORSE_RACING_TIERS) for p in exotic_picks):
                    return await lb._send_response(ctx, f"❌ Trifecta needs 3 horse numbers (1–{len(HORSE_RACING_TIERS)}).")
                horse_idx = exotic_picks[0]
            else:
                try:
                    horse_idx = int(horse_parts[0]) - 1
                except ValueError:
                    return await lb._send_response(ctx, f"❌ Invalid horse number. Use 1–{len(HORSE_RACING_TIERS)}.")
                if not 0 <= horse_idx < len(HORSE_RACING_TIERS):
                    return await lb._send_response(ctx, f"❌ Horse number must be between 1 and {len(HORSE_RACING_TIERS)}.")

        # Generate this race's field — same horses shown in buttons and run in the race
        horses = self._pick_race_horses()

        deduct_result = await lb._deduct_and_audit_wager(ctx, "horserace", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        if horse_idx is None:
            # Interactive: show horse selection buttons
            embed = discord.Embed(
                title="🏇 Horse Racing",
                description=f"**{ctx.author.display_name}** heads to the track!\n\nPick your horse to bet **{amount:,}** Bucks:",
                colour=discord.Colour.blurple(),
            )
            horse_fields = [(f"{h[1]} {h[0]}", f"**{h[2]}x** · ~{h[3]}% win", True) for h in horses]
            safe_add_fields(embed, horse_fields)
            view = HorseRaceView(self, ctx, amount, deduct_result, horses)
            msg = await lb._send_response(ctx, embed=embed, view=view)
            view.message = msg
            return

        # Quick-play: start the race animation directly
        horse_name, horse_emoji = horses[horse_idx][0], horses[horse_idx][1]
        bet_label = f"Exacta {','.join(str(p+1) for p in exotic_picks)}" if exotic_bet == "exacta" else \
                    f"Trifecta {','.join(str(p+1) for p in exotic_picks)}" if exotic_bet == "trifecta" else \
                    f"{horse_emoji} {horse_name}"
        start_embed = discord.Embed(
            title="🏇 Horse Race",
            description=f"**{ctx.author.display_name}** bets on {bet_label}!\n\n🚩 *Loading the track...*",
            colour=discord.Colour.blurple(),
        )
        msg = await lb._send_response(ctx, embed=start_embed)
        await self._run_horse_race(ctx, msg, horse_idx, amount, deduct_result, horses=horses,
                                   exotic_bet=exotic_bet, exotic_picks=exotic_picks)

    # ── Derby (Multiplayer Horse Race) ──────────────────────────────────

    _DERBY_LOBBY_TIMEOUT = 60
    _DERBY_MAX_PLAYERS = 8

    @commands.command(name='derby', aliases=['horselobby', 'multirace'])
    async def derby(self, ctx, amount: str | None = None, *, horse: str | None = None):
        """Multiplayer horse race! Open a lobby, everyone picks a horse, one race resolves all bets."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "horserace"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or str(amount).lower() == 'help':
            embed = discord.Embed(title="🏇 Derby — Multiplayer Horse Race", colour=discord.Colour.blurple())
            embed.description = (
                "**Usage:** `!derby <bet> [horse#]`\n\n"
                "Opens a lobby where up to **8 players** join and pick horses.\n"
                "If a lobby is already open, running `!derby <bet>` joins it.\n"
                "Pick a horse with the buttons or include the horse number.\n\n"
                "After 60s or when the host starts, **one race** runs for everyone.\n"
                "Form 🔥/🧊 and ⭐ daily featured bonus still apply!"
            )
            return await lb._send_response(ctx, embed=embed)

        try:
            bet = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")
        if bet <= 0:
            return await lb._send_response(ctx, "❌ Bet must be at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, bet):
            return

        channel_id = ctx.channel.id
        existing = self._active_derby_lobbies.get(channel_id)

        # Quick-join existing lobby
        if existing and not existing["_started"] and not existing["_cancelled"]:
            if ctx.author.id in {p["user_id"] for p in existing["players"]}:
                return await lb._send_response(ctx, "❌ You're already in this derby!")
            if len(existing["players"]) >= self._DERBY_MAX_PLAYERS:
                return await lb._send_response(ctx, "❌ Derby is full!")
            deduct = await lb._deduct_and_audit_wager(ctx, "horserace", bet)
            if not deduct["success"]:
                return await lb._send_response(ctx, f"❌ You need **{bet:,}** Bucks!")
            horse_idx = None
            if horse:
                try:
                    horse_idx = int(horse) - 1
                    if not 0 <= horse_idx < len(existing["horses"]):
                        horse_idx = None
                except ValueError:
                    horse_idx = None
            existing["players"].append({
                "user_id": ctx.author.id, "member": ctx.author,
                "bet": bet, "horse_idx": horse_idx, "deduct_result": deduct,
            })
            if existing.get("message"):
                await existing["message"].edit(embed=self._build_derby_embed(existing))
            pick_text = f" on horse #{horse_idx + 1}" if horse_idx is not None else ""
            return await lb._send_response(ctx, f"✅ Joined the derby{pick_text}! ({len(existing['players'])} players)")

        # Create new lobby
        deduct = await lb._deduct_and_audit_wager(ctx, "horserace", bet)
        if not deduct["success"]:
            return await lb._send_response(ctx, f"❌ You need **{bet:,}** Bucks!")

        horses = self._pick_race_horses()
        horse_idx = None
        if horse:
            try:
                horse_idx = int(horse) - 1
                if not 0 <= horse_idx < len(horses):
                    horse_idx = None
            except ValueError:
                horse_idx = None

        lobby = {
            "host_id": ctx.author.id, "horses": horses,
            "players": [{"user_id": ctx.author.id, "member": ctx.author,
                         "bet": bet, "horse_idx": horse_idx, "deduct_result": deduct}],
            "_started": False, "_cancelled": False, "message": None,
        }
        self._active_derby_lobbies[channel_id] = lobby

        view = DerbyLobbyView(self, lb, ctx, lobby)
        embed = self._build_derby_embed(lobby)
        msg = await lb._send_response(ctx, embed=embed, view=view)
        lobby["message"] = msg
        view.message = msg

        async def auto_start():
            await asyncio.sleep(self._DERBY_LOBBY_TIMEOUT)
            if not lobby["_started"] and not lobby["_cancelled"]:
                lobby["_started"] = True
                self._active_derby_lobbies.pop(channel_id, None)
                await self._run_derby(ctx, lobby)

        self.bot.loop.create_task(auto_start())

    def _build_derby_embed(self, lobby: dict) -> discord.Embed:
        horses = lobby["horses"]
        featured = self._get_daily_featured()
        embed = discord.Embed(title="🏇 Derby — Multiplayer Horse Race", colour=discord.Colour.blurple())
        horse_lines = []
        for i, h in enumerate(horses):
            name, emoji, payout = h[0], h[1], h[2]
            form = h[4] if len(h) > 4 else 0
            form_icon = self._FORM_ICONS.get(form, "➡️")
            star = " ⭐" if name == featured else ""
            horse_lines.append(f"**{i+1}.** {emoji} {name} ({payout}x) {form_icon}{star}")
        embed.add_field(name="Horses", value="\n".join(horse_lines), inline=False)
        player_lines = []
        for p in lobby["players"]:
            pick = f"Horse #{p['horse_idx']+1}" if p["horse_idx"] is not None else "Picking..."
            host_tag = " 👑" if p["user_id"] == lobby["host_id"] else ""
            player_lines.append(f"• **{p['member'].display_name}**{host_tag} — {p['bet']:,} on {pick}")
        embed.add_field(name=f"Players ({len(lobby['players'])}/{self._DERBY_MAX_PLAYERS})", value="\n".join(player_lines), inline=False)
        embed.set_footer(text=f"Join: !derby <bet> [horse#] · Host can ▶ Start · Auto-starts in {self._DERBY_LOBBY_TIMEOUT}s")
        return embed

    async def _run_derby(self, ctx, lobby: dict):
        """Run the derby race and resolve all player bets."""
        lb = self.lb
        horses = lobby["horses"]
        msg = lobby["message"]

        # Assign random horse to players who didn't pick
        for p in lobby["players"]:
            if p["horse_idx"] is None:
                p["horse_idx"] = self._rng.randint(0, len(horses) - 1)

        # Determine finish order
        weights = [h[3] for h in horses]
        finish_order = []
        remaining = list(range(len(horses)))
        remaining_weights = list(weights)
        for _ in range(len(horses)):
            idx = self._rng.choices(range(len(remaining)), weights=remaining_weights)[0]
            finish_order.append(remaining[idx])
            remaining.pop(idx)
            remaining_weights.pop(idx)
        winner_idx = finish_order[0]

        self._update_horse_form(horses, finish_order)
        featured = self._get_daily_featured()

        final_positions = [0] * len(horses)
        for rank, horse_i in enumerate(finish_order):
            final_positions[horse_i] = 10 - rank

        tracks = []
        for i, final in enumerate(final_positions):
            intermediates = sorted(self._rng.randint(0, max(1, final)) for _ in range(HORSE_RACE_STEPS))
            tracks.append([0] + [min(p, final) for p in intermediates] + [final])

        def race_bar(position: int) -> str:
            filled = round(position / 10 * HORSE_RACE_BAR_LENGTH)
            return "▓" * filled + "░" * (HORSE_RACE_BAR_LENGTH - filled)

        def build_embed(title, positions, colour, result_text="", show_winner=False):
            lines = []
            for i, h_data in enumerate(horses):
                name, emoji = h_data[0], h_data[1]
                bar = race_bar(positions[i])
                pct = positions[i] * 10
                crown = " 🏆" if show_winner and i == winner_idx else ""
                lines.append(f"{emoji} **{name:<14}** `{bar}` {pct:>3}%{crown}")
            e = discord.Embed(title=f"🏇 Derby — {title}", colour=colour)
            e.add_field(name="Track", value="\n".join(lines), inline=False)
            if result_text:
                e.add_field(name="Results", value=result_text, inline=False)
            return e

        # Animate
        await msg.edit(embed=build_embed("They're Off!", [t[0] for t in tracks], discord.Colour.blurple()), view=None)
        for step in range(1, HORSE_RACE_STEPS + 1):
            await asyncio.sleep(HORSE_RACE_STEP_DELAY)
            label = "Final Stretch!" if step == HORSE_RACE_STEPS else f"Lap {step} of {HORSE_RACE_STEPS}"
            await msg.edit(embed=build_embed(label, [t[step] for t in tracks], discord.Colour.yellow()))
        await asyncio.sleep(HORSE_RACE_STEP_DELAY)

        # Resolve all bets
        winner_name, winner_emoji = horses[winner_idx][0], horses[winner_idx][1]
        finish_str = " → ".join(f"{horses[i][1]} {horses[i][0]}" for i in finish_order)
        result_lines = [f"🏆 **{winner_emoji} {winner_name}** wins!\n📊 {finish_str}\n"]

        for p in lobby["players"]:
            hi = p["horse_idx"]
            bet = p["bet"]
            payout_mult = horses[hi][2]
            won = hi == winner_idx
            p_horse_name = horses[hi][0]
            if won and p_horse_name == featured:
                payout_mult *= 1.5

            multiplier, penalties = await lb._get_winnings_multiplier(p["user_id"])
            if won:
                raw_payout = int(bet * payout_mult)
                eff = lb._apply_multiplier(raw_payout, multiplier)
                add_r = await lb.server_leaderboard.modify_currency(p["user_id"], eff)
                await lb.server_leaderboard.record_game_result(p["user_id"], "horserace", True)
                delta = eff - bet
                ar = await lb._record_audited_transaction(
                    user_id=p["user_id"], user_identity=lb._get_audit_identity(p["member"]),
                    game_key="horserace", amount_delta=delta,
                    balance_before=p["deduct_result"]["previous_balance"],
                    balance_after=add_r["new_balance"], outcome=f"derby_win_{p_horse_name}",
                )
                result_lines.append(f"🎉 **{p['member'].display_name}** — {horses[hi][1]} — **+{delta:,}** `{ar['audit_id']}`")
            else:
                await lb.server_leaderboard.record_game_result(p["user_id"], "horserace", False)
                ar = await lb._record_audited_transaction(
                    user_id=p["user_id"], user_identity=lb._get_audit_identity(p["member"]),
                    game_key="horserace", amount_delta=-bet,
                    balance_before=p["deduct_result"]["previous_balance"],
                    balance_after=p["deduct_result"]["new_balance"], outcome=f"derby_loss_{p_horse_name}",
                )
                result_lines.append(f"📉 **{p['member'].display_name}** — {horses[hi][1]} — **-{bet:,}** `{ar['audit_id']}`")

        final_embed = build_embed("Race Finished!", [t[-1] for t in tracks], discord.Colour.gold(),
                                   "\n".join(result_lines), show_winner=True)
        await msg.edit(embed=final_embed)

    # ── Keno ───────────────────────────────────────────────────────────

    @commands.hybrid_command(name='keno', aliases=['ke'])
    @app_commands.describe(amount="Amount to bet", numbers="Pick up to 10 numbers from 1-40 (space-separated)")
    async def keno(self, ctx, amount: str | None = None, *, numbers: str | None = None):
        """Pick keno numbers and win based on how many hits the house draw matches."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "keno"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or amount.lower() == 'help':
            embed = discord.Embed(title="🎱 How to play Keno", colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `!keno <bet> <numbers...>`\n"
                f"Pick **1–{KENO_MAX_PICKS}** numbers from **1–{KENO_BOARD_SIZE}**. "
                f"The house draws **{KENO_DRAW_COUNT}** numbers. Payouts by matches:\n"
            )
            keno_fields = []
            for picks in range(1, KENO_MAX_PICKS + 1):
                row = KENO_PAYTABLE[picks]
                payouts = [f"{m} hits→**{row[m]}x**" for m in range(len(row)) if row[m] > 0]
                keno_fields.append((f"Pick {picks}", " · ".join(payouts), False))
            safe_add_fields(embed, keno_fields)
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        if numbers is None:
            return await lb._send_response(ctx, f"❌ Pick 1–{KENO_MAX_PICKS} numbers! Usage: `!keno <amount> <numbers...>`")

        # Parse numbers (support commas and/or spaces)
        raw_nums = re.split(r'[,\s]+', numbers.strip())
        parsed = []
        for tok in raw_nums:
            if not tok:
                continue
            try:
                n = int(tok)
            except ValueError:
                return await lb._send_response(ctx, f"❌ `{tok}` is not a valid number.")
            if not 1 <= n <= KENO_BOARD_SIZE:
                return await lb._send_response(ctx, f"❌ Numbers must be between 1 and {KENO_BOARD_SIZE}.")
            parsed.append(n)

        if len(parsed) != len(set(parsed)):
            return await lb._send_response(ctx, "❌ No duplicate numbers allowed!")
        if not 1 <= len(parsed) <= KENO_MAX_PICKS:
            return await lb._send_response(ctx, f"❌ Pick between 1 and {KENO_MAX_PICKS} numbers.")

        deduct_result = await lb._deduct_and_audit_wager(ctx, "keno", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)
        drawn = sorted(self._rng.sample(range(1, KENO_BOARD_SIZE + 1), KENO_DRAW_COUNT))
        hits = sorted(set(parsed) & set(drawn))
        num_picks = len(parsed)
        num_hits = len(hits)
        payout_mult = KENO_PAYTABLE[num_picks][num_hits]

        # Format drawn numbers with hits bolded
        drawn_display = " ".join(f"**{n}**" if n in hits else str(n) for n in drawn)
        picks_display = ", ".join(str(n) for n in sorted(parsed))
        hits_display = ", ".join(str(n) for n in hits) if hits else "None"

        if payout_mult > 0:
            raw_payout = amount * payout_mult
            effective_payout = lb._apply_multiplier(raw_payout, multiplier)
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
            await lb.server_leaderboard.record_game_result(ctx.author.id, "keno", True)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="keno",
                amount_delta=effective_payout - amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=f"win_{num_picks}pick_{num_hits}hit_{payout_mult}x",
            )
            if effective_payout - amount >= max(BIG_WIN_THRESHOLD, amount):
                colour = discord.Colour.gold()
                desc_prefix = f"{BIG_WIN_MESSAGE}\n\n"
            else:
                colour = discord.Colour.green()
                desc_prefix = ""
            embed = discord.Embed(
                title="🎱 Keno",
                description=(
                    f"{desc_prefix}"
                    f"**{ctx.author.display_name}** bet **{amount:,}** Bucks on **{num_picks}** numbers.\n\n"
                    f"**Your picks:** {picks_display}\n"
                    f"**Drawn:** {drawn_display}\n"
                    f"**Hits:** {hits_display} ({num_hits}/{num_picks})\n\n"
                    f"🎉 **{payout_mult}x WIN!** You won **{effective_payout:,}** Bucks! (net +{effective_payout - amount:,})\n"
                    f"💰 **Wallet:** {add_result['new_balance']:,}"
                ),
                colour=colour,
            )
            lb._append_penalty_notice(embed, multiplier, penalties)
        else:
            await lb.server_leaderboard.record_game_result(ctx.author.id, "keno", False)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="keno",
                amount_delta=-amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=deduct_result["new_balance"],
                outcome=f"loss_{num_picks}pick_{num_hits}hit",
            )
            embed = discord.Embed(
                title="🎱 Keno",
                description=(
                    f"**{ctx.author.display_name}** bet **{amount:,}** Bucks on **{num_picks}** numbers.\n\n"
                    f"**Your picks:** {picks_display}\n"
                    f"**Drawn:** {drawn_display}\n"
                    f"**Hits:** {hits_display} ({num_hits}/{num_picks})\n\n"
                    f"❌ **NO WIN.** You lost your bet.\n"
                    f"💰 **Wallet:** {deduct_result['new_balance']:,}"
                ),
                colour=discord.Colour.red(),
            )

        lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        lb._append_audit_footer(embed, audit_result["audit_id"])
        await self._post_game(ctx, "keno", effective_payout - amount if won else -amount, embed)
        await lb._send_response(ctx, embed=embed, view=self._make_play_again_view(ctx, "keno", amount))

    # ── Video Poker ────────────────────────────────────────────────────

    @commands.hybrid_command(name='videopoker', aliases=['vp'])
    @app_commands.describe(bet="Amount to bet", variant="Game variant: jacks, deuces, or bonus")
    async def videopoker(self, ctx, bet: str | None = None, variant: str | None = None):
        """Play video poker — Jacks or Better, Deuces Wild, or Bonus Poker."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "videopoker"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        variant_map = {
            "jacks": "jacks", "j": "jacks", "job": "jacks",
            "deuces": "deuces", "d": "deuces", "dw": "deuces", "wild": "deuces",
            "bonus": "bonus", "b": "bonus", "bp": "bonus",
        }

        # Parse the `-t` / `-tips` / `--t` / `--tips` flag. It can appear in
        # either positional slot, so strip flag tokens out and left-shift the
        # remaining args. Also scan ctx.message.content as a belt-and-
        # suspenders fallback (matches the xtreme_holdem parsing pattern).
        _TIP_FLAG_TOKENS = {'-t', '-tips', '--t', '--tips'}
        tips_enabled = False
        _raw_args = [bet, variant]
        _cleaned: list[str | None] = []
        for _a in _raw_args:
            if _a is not None and str(_a).strip().lower() in _TIP_FLAG_TOKENS:
                tips_enabled = True
            else:
                _cleaned.append(_a)
        while len(_cleaned) < 2:
            _cleaned.append(None)
        bet, variant = _cleaned[:2]

        if not tips_enabled and getattr(ctx, "message", None) is not None:
            content = getattr(ctx.message, "content", "") or ""
            tokens = [t.lower() for t in content.split()]
            if any(t in _TIP_FLAG_TOKENS for t in tokens):
                tips_enabled = True

        if bet is None or str(bet).lower() == 'help':
            embed = discord.Embed(title="🃏 How to play Video Poker", colour=discord.Colour.blurple())
            embed.description = (
                "**Usage:** `!vp <bet> [variant] [-t]`\n\n"
                "Toggle cards to **HOLD**, then press **Draw** to replace the rest.\n\n"
                "**Variants:**\n"
                "• `jacks` / `j` — **Jacks or Better** (default) · Royal Flush 250x\n"
                "• `deuces` / `d` — **Deuces Wild** · 2s are wild! · Natural Royal 250x\n"
                "• `bonus` / `b` — **Bonus Poker** · Four Aces 80x · Four 2-3-4 40x\n\n"
                "**Double or Nothing:** After a win, choose to **Double** (pick a card higher than the dealer's) "
                f"or **Collect** your winnings. "
                f"({VIDEOPOKER_MAX_DOUBLES} chance{'s' if VIDEOPOKER_MAX_DOUBLES != 1 else ''} per hand)\n\n"
                "💡 Add **`-t`** anywhere in the command (e.g. `!vp 100 -t`) to see a strategy "
                "tip on the deal showing the recommended cards to hold. "
                f"Trade-off: winning profit is paid at **{int(VIDEOPOKER_TIPS_PAYOUT_MULTIPLIER * 100)}%** "
                "while tips are on — losses and pushes are unaffected."
            )
            return await lb._send_response(ctx, embed=embed)

        try:
            bet_int = int(bet)
        except (TypeError, ValueError):
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")
        if bet_int <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, bet_int):
            return
        bet = bet_int

        var_key = "jacks"
        if variant is not None:
            var_key = variant_map.get(variant.lower())
            if not var_key:
                return await lb._send_response(ctx, "❌ Unknown variant! Use `jacks`, `deuces`, or `bonus`.")

        deduct_result = await lb._deduct_and_audit_wager(ctx, "videopoker", bet)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{bet:,}** Bot Bucks to bet!")

        suits = ['♠️', '♥️', '♣️', '♦️']
        ranks = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
        deck = [{'rank': r, 'suit': s} for s in suits for r in ranks]
        self._rng.shuffle(deck)
        hand = [deck.pop() for _ in range(5)]

        view = VideoPokerView(
            lb, ctx, bet, deck, hand, deduct_result,
            variant=var_key, rng=self._rng, show_tips=tips_enabled,
        )
        embed = view._build_deal_embed()
        try:
            msg = await lb._send_response(ctx, embed=embed, view=view)
        except Exception:
            logger.exception("videopoker: failed to send game view — refunding %s to user %s", bet, ctx.author.id)
            await lb.server_leaderboard.modify_currency(ctx.author.id, bet)
            return
        view.message = msg

        # Slash commands can deliver the ephemeral tip immediately via the
        # original interaction's webhook, before the player clicks anything.
        # Prefix invocations have no interaction yet — they'll get the tip
        # the first time the player clicks a card/draw button.
        if tips_enabled and getattr(ctx, "interaction", None) is not None:
            try:
                tip_msg = await ctx.interaction.followup.send(
                    embed=view._build_tip_embed(), ephemeral=True,
                )
                if tip_msg is not None:
                    view._tip_message = tip_msg
            except discord.HTTPException:
                logger.debug("videopoker: initial ephemeral tip send failed", exc_info=True)

    # ── Mines ──────────────────────────────────────────────────────────

    @commands.hybrid_command(name='mines', aliases=['mine', 'minesweeper'])
    @app_commands.describe(amount="Amount to bet", mine_count="Number of mines (3-20) or 'rush'", rush_tiles="Rush mode: number of tiles to auto-reveal")
    async def mines(self, ctx, amount: str | None = None, mine_count: str | None = None, rush_tiles: int | None = None):
        """Reveal safe tiles in Mines, growing your multiplier until you cash out or explode."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "mines"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or amount.lower() == 'help':
            # Build a sample multiplier table for default mine count
            embed = discord.Embed(title="💣 How to play Mines", colour=discord.Colour.blurple())
            sample_lines = []
            for r in [1, 3, 5, 8, 10, 15, 19]:
                m = mines_multiplier(MINES_GRID_SIZE, MINES_DEFAULT_COUNT, r)
                sample_lines.append(f"{r} tiles → **{m:.2f}x**")
            embed.description = (
                f"**Usage:** `!mines <bet> [mine_count]`\n"
                f"**Rush:** `!mines <bet> <mine_count> rush <tiles>`\n\n"
                f"A grid of {MINES_GRID_SIZE} tiles hides mines (default: {MINES_DEFAULT_COUNT}). "
                f"Reveal tiles — each safe reveal increases your multiplier. "
                f"**Cash Out** anytime to collect, or hit a mine and lose everything!\n\n"
                f"Mine count: {MINES_MIN_COUNT}–{MINES_MAX_COUNT} (more mines = higher multipliers)\n\n"
                f"**Rush Mode:** Instantly pick a number of tiles — all resolved at once. "
                f"If any tile is a mine, you lose. If all safe, you collect the multiplier.\n\n"
                f"**Sample payouts ({MINES_DEFAULT_COUNT} mines):**\n" + "\n".join(sample_lines)
            )
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        # Check for rush mode: !mines <bet> <mines> rush <tiles>
        # or via the rush_tiles parameter directly
        is_rush = rush_tiles is not None
        if mine_count is not None and mine_count.lower() == "rush":
            return await lb._send_response(ctx, "❌ Rush usage: `!mines <bet> <mine_count> rush <tiles>`")

        mc = MINES_DEFAULT_COUNT
        if mine_count is not None:
            try:
                mc = int(mine_count)
            except ValueError:
                return await lb._send_response(ctx, f"❌ Mine count must be a number ({MINES_MIN_COUNT}–{MINES_MAX_COUNT}).")
            if not MINES_MIN_COUNT <= mc <= MINES_MAX_COUNT:
                return await lb._send_response(ctx, f"❌ Mine count must be between {MINES_MIN_COUNT} and {MINES_MAX_COUNT}.")

        # Rush mode — instant resolution, no view
        if is_rush:
            max_safe = MINES_GRID_SIZE - mc
            if rush_tiles < 1 or rush_tiles > max_safe:
                return await lb._send_response(ctx, f"❌ Rush tiles must be 1–{max_safe} (grid has {MINES_GRID_SIZE} tiles minus {mc} mines).")

            deduct_result = await lb._deduct_and_audit_wager(ctx, "mines", amount)
            if not deduct_result["success"]:
                return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

            multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)

            # Place mines and pick tiles randomly
            all_positions = list(range(MINES_GRID_SIZE))
            mine_positions = set(self._rng.sample(all_positions, mc))
            picked = set(self._rng.sample(all_positions, rush_tiles))

            hit_mine = bool(picked & mine_positions)

            if hit_mine:
                await lb.server_leaderboard.record_game_result(ctx.author.id, "mines", False)
                audit_result = await lb._record_audited_transaction(
                    user_id=ctx.author.id,
                    user_identity=lb._get_audit_identity(ctx.author),
                    game_key="mines",
                    amount_delta=-amount,
                    balance_before=deduct_result["previous_balance"],
                    balance_after=deduct_result["new_balance"],
                    outcome=f"rush_loss_{rush_tiles}tiles_{mc}mines",
                )
                embed = discord.Embed(title="💣 Mines — Rush Mode", colour=discord.Colour.red())
                embed.description = f"Picked **{rush_tiles}** tiles with **{mc}** mines..."
                embed.add_field(name="Result", value=f"💥 **BOOM!** Hit a mine!\n📉 Lost **{amount:,}** Bucks.\n💰 **Wallet:** {deduct_result['new_balance']:,}", inline=False)
            else:
                mult = mines_multiplier(MINES_GRID_SIZE, mc, rush_tiles)
                raw_payout = int(amount * mult)
                effective_payout = lb._apply_multiplier(raw_payout, multiplier)
                add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
                await lb.server_leaderboard.record_game_result(ctx.author.id, "mines", True)
                net_profit = effective_payout - amount
                audit_result = await lb._record_audited_transaction(
                    user_id=ctx.author.id,
                    user_identity=lb._get_audit_identity(ctx.author),
                    game_key="mines",
                    amount_delta=net_profit,
                    balance_before=deduct_result["previous_balance"],
                    balance_after=add_result["new_balance"],
                    outcome=f"rush_win_{rush_tiles}tiles_{mc}mines",
                )
                embed = discord.Embed(title="💣 Mines — Rush Mode", colour=discord.Colour.green())
                embed.description = f"Picked **{rush_tiles}** tiles with **{mc}** mines..."
                embed.add_field(name="Result", value=f"💎 **ALL SAFE!** Multiplier: **{mult:.2f}x**\n🎉 Won **{net_profit:,}** Bucks!\n💰 **Wallet:** {add_result['new_balance']:,}", inline=False)
                lb._append_penalty_notice(embed, multiplier, penalties)

            lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
            lb._append_audit_footer(embed, audit_result["audit_id"])
            await self._post_game(ctx, "mines", net_profit if not hit_mine else -amount, embed)
            return await lb._send_response(ctx, embed=embed)

        # Prevent one player from running multiple mines games
        if ctx.author.id in self._active_mines_players:
            return await lb._send_response(ctx, "❌ You already have an active Mines game! Finish or cash out first.")

        deduct_result = await lb._deduct_and_audit_wager(ctx, "mines", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        self._active_mines_players.add(ctx.author.id)
        view = MinesView(lb, ctx, amount, mc, deduct_result, rng=self._rng)

        # Patch the view's stop to clean up the active set
        original_stop = view.stop
        def patched_stop():
            self._active_mines_players.discard(ctx.author.id)
            original_stop()
        view.stop = patched_stop

        embed = view._build_game_embed()
        msg = await lb._send_response(ctx, embed=embed, view=view)
        view.message = msg


    # ── Plinko ──────────────────────────────────────────────────────────

    @staticmethod
    def _build_plinko_board(row: int, col: int, total_rows: int) -> str:
        """Render the plinko board as a code-block string with the ball at (row, col).

        Row *r* has (r + 2) pegs.  Between/around those pegs are (r + 1) gap
        slots where the ball can sit.  The ball is shown at gap *col* in
        its current row.  All rows use the same peg·gap·peg pattern so widths
        stay consistent.
        """
        lines = []
        max_pegs = total_rows + 1  # widest row peg count
        for r in range(total_rows):
            pegs = r + 2
            padding = " " * (max_pegs - pegs)
            # Every row: peg space peg space ... peg
            # Ball row: the space at gap `col` becomes ●
            cells = []
            for p in range(pegs):
                cells.append("·")
                if p < pegs - 1:
                    if r == row and p == col:
                        cells.append("●")
                    else:
                        cells.append(" ")
            lines.append(padding + "".join(cells))
        return "```\n" + "\n".join(lines) + "\n```"

    def _simulate_plinko_path(self, total_rows: int) -> list[int]:
        """Simulate the ball's path. Returns the gap index at each row.

        At each row the ball drifts left (gap stays same) or right (gap += 1).
        Row *r* has (r + 1) possible gap positions (0 .. r).
        """
        path = []
        col = 0
        for r in range(total_rows):
            if r == 0:
                col = self._rng.choice([0, 1])
            else:
                col = col + self._rng.choice([0, 1])
            path.append(col)
        return path

    @commands.hybrid_command(name='plinko', aliases=['pl', 'plnk'])
    @app_commands.describe(amount="Amount to bet", risk="Risk level: low, medium, or high")
    async def plinko(self, ctx, amount: str | None = None, risk: str | None = None):
        """Drop a Plinko ball through the board and win based on the bucket it lands in."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "plinko"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        risk_keys = list(PLINKO_RISK_LEVELS.keys())
        if amount is None or amount.lower() == 'help':
            embed = discord.Embed(title="📍 How to play Plinko", colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `!plinko <amount> [risk]`\n\n"
                f"A ball drops through {PLINKO_ROWS} rows of pegs, bouncing left or right at each row, "
                f"and lands in a bucket at the bottom.\n\n"
                f"**Risk levels** change the payout spread:"
            )
            plinko_fields = []
            for key, info in PLINKO_RISK_LEVELS.items():
                mults = info["multipliers"]
                mult_str = " | ".join(f"{m}x" for m in mults)
                plinko_fields.append((info["label"], f"`{mult_str}`", False))
            safe_add_fields(embed, plinko_fields)
            embed.set_footer(text="Default risk: medium · Higher risk = bigger edge payouts but lower center payouts")
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        # Resolve risk level
        risk_key = "medium"
        if risk is not None:
            risk_lower = risk.lower()
            # Accept first-letter shortcuts
            for k in risk_keys:
                if risk_lower == k or risk_lower == k[0]:
                    risk_key = k
                    break
            else:
                return await lb._send_response(
                    ctx,
                    f"❌ Unknown risk level `{risk}`. Choose: {', '.join(risk_keys)}"
                )

        risk_info = PLINKO_RISK_LEVELS[risk_key]
        multipliers = risk_info["multipliers"]
        num_buckets = len(multipliers)

        # Deduct bet
        deduct_result = await lb._deduct_and_audit_wager(ctx, "plinko", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        # Simulate the full path
        path = self._simulate_plinko_path(PLINKO_ROWS)
        final_bucket = path[-1]  # 0..PLINKO_ROWS, maps into multipliers (PLINKO_ROWS+1 buckets)

        # Build bucket labels
        bucket_labels = " ".join(f"[{m}x]" for m in multipliers)

        def build_embed(title: str, step: int, colour: discord.Colour,
                        result_text: str = "") -> discord.Embed:
            board = self._build_plinko_board(step, path[step], PLINKO_ROWS)
            embed = discord.Embed(title=f"📍 {title}", colour=colour)
            embed.add_field(name="Board", value=board, inline=False)
            embed.add_field(name="Buckets", value=f"`{bucket_labels}`", inline=False)
            if result_text:
                embed.add_field(name="Result", value=result_text, inline=False)
            embed.set_footer(text=f"Risk: {risk_info['label']} · Bet: {amount:,} Bucks")
            return embed

        # Phase 0: ball enters
        msg = await lb._send_response(
            ctx,
            embed=build_embed("Ball Dropped!", 0, discord.Colour.blurple())
        )

        # Animate rows — show every 2nd row to keep it snappy, plus always show last
        show_steps = set(range(0, PLINKO_ROWS, 2))
        show_steps.add(PLINKO_ROWS - 1)

        for step in range(1, PLINKO_ROWS):
            if step not in show_steps:
                continue
            await asyncio.sleep(PLINKO_STEP_DELAY)
            embed = build_embed(f"Row {step + 1} of {PLINKO_ROWS}", step, discord.Colour.yellow())
            await msg.edit(embed=embed)

        # Resolve
        await asyncio.sleep(PLINKO_STEP_DELAY)
        hit_mult = multipliers[final_bucket]
        raw_payout = int(amount * hit_mult)
        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)

        if raw_payout > 0:
            effective_payout = lb._apply_multiplier(raw_payout, multiplier)
        else:
            effective_payout = 0

        won = effective_payout > amount
        net = effective_payout - amount

        if effective_payout > 0:
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
            new_balance = add_result["new_balance"]
        else:
            new_balance = deduct_result["new_balance"]

        await lb.server_leaderboard.record_game_result(ctx.author.id, "plinko", won)
        audit_result = await lb._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=lb._get_audit_identity(ctx.author),
            game_key="plinko",
            amount_delta=net,
            balance_before=deduct_result["previous_balance"],
            balance_after=new_balance,
            outcome=f"{'win' if won else 'loss'}_bucket_{hit_mult}x_{risk_key}",
        )

        # Highlight the landing bucket
        bucket_parts = []
        for i, m in enumerate(multipliers):
            if i == final_bucket:
                bucket_parts.append(f">>>{m}x<<<")
            else:
                bucket_parts.append(f"[{m}x]")
        final_bucket_str = " ".join(bucket_parts)

        if won:
            if net >= max(BIG_WIN_THRESHOLD, amount):
                result_text = (
                    f"{BIG_WIN_MESSAGE}\n\n"
                    f"🎉 The ball lands on **{hit_mult}x**!\n\n"
                    f"💰 You won **{effective_payout:,}** Bucks! (net +{net:,})\n"
                    f"💰 **Wallet:** {new_balance:,}"
                )
                colour = discord.Colour.gold()
            else:
                result_text = (
                    f"🎉 The ball lands on **{hit_mult}x**!\n\n"
                    f"💰 You won **{effective_payout:,}** Bucks! (net +{net:,})\n"
                    f"💰 **Wallet:** {new_balance:,}"
                )
                colour = discord.Colour.green()
        elif effective_payout == amount:
            result_text = (
                f"The ball lands on **{hit_mult}x** — you broke even!\n\n"
                f"↩️ **Returned:** {effective_payout:,} Bucks\n"
                f"💰 **Balance:** {new_balance:,}"
            )
            colour = discord.Colour.light_grey()
        else:
            result_text = (
                f"The ball lands on **{hit_mult}x**.\n\n"
                f"📉 You got back **{effective_payout:,}** Bucks (net {net:,})\n"
                f"💰 **Wallet:** {new_balance:,}"
            )
            colour = discord.Colour.red()

        final_embed = build_embed("Plinko — Result!", PLINKO_ROWS - 1, colour, result_text)
        # Replace bucket display with highlighted version
        final_embed.set_field_at(1, name="Buckets", value=f"`{final_bucket_str}`", inline=False)
        lb._append_penalty_notice(final_embed, multiplier, penalties)
        lb._append_rapid_gambling_warning(final_embed, audit_result["show_warning"])
        lb._append_audit_footer(final_embed, audit_result["audit_id"])
        await self._post_game(ctx, "plinko", net, final_embed)
        await msg.edit(embed=final_embed)


    # ── Hangman ──────────────────────────────────────────────────────────

    @commands.hybrid_command(name='hangman', aliases=['hm', 'hang'])
    @app_commands.describe(amount="Amount to bet", difficulty="easy, medium, or hard")
    async def hangman(self, ctx, amount: str | None = None, difficulty: str | None = None):
        """Guess the word letter by letter before you're hanged!"""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "hangman"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or amount.lower() == 'help':
            embed = discord.Embed(title="🔤 How to play Hangman", colour=discord.Colour.blurple())
            diff_lines = []
            for key, cfg in HANGMAN_DIFFICULTIES.items():
                payout = cfg["payout"]
                wrong = cfg["max_wrong"]
                word_len = cfg["word_len"]
                diff_lines.append(f"**{key.capitalize()}** — {word_len} letters, {wrong} wrong guesses, **{payout}x** payout")
            embed.description = (
                f"**Usage:** `!hangman <bet> [easy/medium/hard]`\n\n"
                f"A random word is chosen and you guess letters by pressing buttons. "
                f"Correct letters are revealed in the word. Wrong guesses build the hangman. "
                f"Solve the word before you run out of guesses to win!\n\n"
                f"**Q** and **Z** share one button — pressing it guesses both.\n\n"
                f"**Difficulties:**\n" + "\n".join(diff_lines) + "\n\n"
                f"Default difficulty: **Medium**"
            )
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        diff = "medium"
        if difficulty is not None:
            raw_diff = difficulty.strip().lower()
            diff_aliases = {"e": "easy", "m": "medium", "h": "hard"}
            diff = diff_aliases.get(raw_diff, raw_diff)
            if diff not in HANGMAN_DIFFICULTIES:
                return await lb._send_response(ctx, "❌ Difficulty must be `easy`/`e`, `medium`/`m`, or `hard`/`h`.")

        if ctx.author.id in self._active_hangman_players:
            return await lb._send_response(ctx, "❌ You already have an active Hangman game! Finish it first.")

        deduct_result = await lb._deduct_and_audit_wager(ctx, "hangman", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        word_list = {"easy": EASY_WORDS, "medium": MEDIUM_WORDS, "hard": HARD_WORDS}[diff]
        word = self._rng.choice(word_list)

        self._active_hangman_players.add(ctx.author.id)
        view = HangmanView(lb, ctx, amount, diff, word, deduct_result, rng=self._rng)

        original_stop = view.stop
        def patched_stop():
            self._active_hangman_players.discard(ctx.author.id)
            original_stop()
        view.stop = patched_stop

        embed = view._build_game_embed()
        remaining = view._expiry - _time.monotonic()
        embed.set_footer(text=view._build_timer_bar(remaining, HANGMAN_TIMEOUT_SECONDS))
        msg = await lb._send_response(ctx, embed=embed, view=view)
        view.message = msg
        view.start_countdown()


    # ── Baccarat ───────────────────────────────────────���─────────────────

    @commands.hybrid_command(name='baccarat', aliases=['bac', 'bacc'])
    @app_commands.describe(amount="Amount to bet", bet_on="player, banker, or tie")
    async def baccarat(self, ctx, amount: str | None = None, bet_on: str | None = None):
        """Classic Baccarat — bet on Player, Banker, or Tie."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "baccarat"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or str(amount).lower() == 'help':
            embed = discord.Embed(title="🃏 How to play Baccarat", colour=discord.Colour.blurple())
            embed.description = (
                "**Usage:** `!baccarat <amount> [player/banker/tie]`\n\n"
                "Two hands are dealt — **Player** and **Banker**. Closest to 9 wins.\n"
                "Face cards and 10s = 0, Aces = 1, others face value. Only ones digit counts.\n\n"
                "**Payouts:**\n"
                f"• **Player** wins: **{BACCARAT_PAYOUT_PLAYER}:1** (even money)\n"
                f"• **Banker** wins: **{BACCARAT_PAYOUT_BANKER}:1** (5% commission)\n"
                f"• **Tie**: **{BACCARAT_PAYOUT_TIE}:1**\n\n"
                "**Shorthands:** `p` = player, `b` = banker, `t` = tie\n"
                "Omit the bet choice to use the interactive selector."
            )
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        if bet_on is None:
            # Show interactive bet selector — no money taken yet
            embed = discord.Embed(
                title="🃏 Baccarat",
                description=f"Betting **{amount:,}** Bucks — choose your side!",
                colour=discord.Colour.blurple(),
            )
            embed.add_field(name="👤 Player", value=f"Pays **{BACCARAT_PAYOUT_PLAYER}:1**", inline=True)
            embed.add_field(name="🏦 Banker", value=f"Pays **{BACCARAT_PAYOUT_BANKER}:1** (5% fee)", inline=True)
            embed.add_field(name="🤝 Tie", value=f"Pays **{BACCARAT_PAYOUT_TIE}:1**", inline=True)
            view = BaccaratBetView(self, ctx, amount)
            msg = await lb._send_response(ctx, embed=embed, view=view)
            view.message = msg
            return

        bet_map = {"p": "player", "player": "player", "b": "banker", "banker": "banker", "t": "tie", "tie": "tie"}
        bet_clean = bet_map.get(bet_on.lower())
        if not bet_clean:
            return await lb._send_response(ctx, "❌ Invalid bet! Choose `player`, `banker`, or `tie` (or `p`/`b`/`t`).")

        bet_display = {"player": "Player", "banker": "Banker", "tie": "Tie"}[bet_clean]
        embed = discord.Embed(
            title="🃏 Baccarat",
            description=f"Betting **{amount:,}** on **{bet_display}**...",
            colour=discord.Colour.blurple(),
        )
        msg = await lb._send_response(ctx, embed=embed)
        await self._run_baccarat(msg, ctx, amount, bet_clean)

    async def _run_baccarat(self, msg, ctx, amount: int, bet_clean: str):
        """Deduct bet, deal cards, and progressively reveal the hand for suspense."""
        lb = self.lb
        DELAY = 0.8

        deduct_result = await lb._deduct_and_audit_wager(ctx, "baccarat", amount)
        if not deduct_result["success"]:
            embed = discord.Embed(
                title="🃏 Baccarat",
                description=f"❌ You don't have **{amount:,}** Bot Bucks to bet!",
                colour=discord.Colour.red(),
            )
            await msg.edit(embed=embed)
            return

        suits = ['♠️', '♥️', '♣️', '♦️']
        ranks = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
        deck = [{'rank': r, 'suit': s} for s in suits for r in ranks]
        self._rng.shuffle(deck)

        p1, b1, p2, b2 = deck.pop(), deck.pop(), deck.pop(), deck.pop()
        player_hand = [p1, p2]
        banker_hand = [b1, b2]

        p_score = calculate_baccarat_score(player_hand)
        b_score = calculate_baccarat_score(banker_hand)

        player_drew = None
        if p_score <= 5 and b_score < 8 and p_score < 8:
            player_drew = deck.pop()
            player_hand.append(player_drew)
            p_score = calculate_baccarat_score(player_hand)

        banker_drew = None
        if b_score < 8 and p_score < 8:
            if player_drew is None:
                if b_score <= 5:
                    banker_drew = deck.pop()
                    banker_hand.append(banker_drew)
                    b_score = calculate_baccarat_score(banker_hand)
            else:
                p3 = int(player_drew['rank']) if player_drew['rank'].isdigit() else (0 if player_drew['rank'] in ['10', 'J', 'Q', 'K'] else 1)
                draw = False
                if b_score <= 2:
                    draw = True
                elif b_score == 3 and p3 != 8:
                    draw = True
                elif b_score == 4 and p3 in [2, 3, 4, 5, 6, 7]:
                    draw = True
                elif b_score == 5 and p3 in [4, 5, 6, 7]:
                    draw = True
                elif b_score == 6 and p3 in [6, 7]:
                    draw = True
                if draw:
                    banker_drew = deck.pop()
                    banker_hand.append(banker_drew)
                    b_score = calculate_baccarat_score(banker_hand)

        if p_score > b_score:
            winner = "player"
        elif b_score > p_score:
            winner = "banker"
        else:
            winner = "tie"

        if bet_clean == winner:
            if winner == "player":
                base_profit = int(amount * BACCARAT_PAYOUT_PLAYER)
            elif winner == "banker":
                base_profit = int(amount * BACCARAT_PAYOUT_BANKER)
            else:
                base_profit = int(amount * BACCARAT_PAYOUT_TIE)
            outcome = "win"
        elif winner == "tie" and bet_clean != "tie":
            base_profit = 0
            outcome = "push"
        else:
            base_profit = 0
            outcome = "loss"

        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)
        effective_profit = lb._apply_multiplier(base_profit, multiplier) if outcome == 'win' else 0
        total_payout = amount + effective_profit if outcome in ['win', 'push'] else 0

        if total_payout > 0:
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, total_payout)
            new_balance = add_result['new_balance']
        else:
            new_balance = deduct_result['new_balance']

        if outcome in ['win', 'loss']:
            await lb.server_leaderboard.record_game_result(ctx.author.id, "baccarat", outcome == 'win')

        amount_delta = effective_profit if outcome == 'win' else (0 if outcome == 'push' else -amount)
        audit_result = await lb._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=lb._get_audit_identity(ctx.author),
            game_key="baccarat",
            amount_delta=amount_delta,
            balance_before=deduct_result['previous_balance'],
            balance_after=new_balance,
            outcome=f"{outcome}_{bet_clean}_vs_{winner}",
        )

        bet_display = {"player": "Player", "banker": "Banker", "tie": "Tie"}[bet_clean]

        def _reveal_embed(p_shown: list, b_shown: list) -> discord.Embed:
            e = discord.Embed(title="🃏 Baccarat", colour=discord.Colour.blurple())
            e.description = f"Bet: **{bet_display}** — **{amount:,}** Bucks"

            def fmt(shown, total):
                parts = [f"{c['rank']}{c['suit']}" for c in shown]
                parts += ["🎴"] * (total - len(shown))
                return " ".join(parts)

            e.add_field(name="🤵 Player", value=fmt(p_shown, len(player_hand)), inline=True)
            e.add_field(name="🏦 Banker", value=fmt(b_shown, len(banker_hand)), inline=True)
            return e

        # Progressive reveal: deal order P1, B1, P2, B2 [, P3] [, B3]
        reveal_steps = [
            ([], []),
            ([p1], []),
            ([p1], [b1]),
            ([p1, p2], [b1]),
            ([p1, p2], [b1, b2]),
        ]
        if player_drew:
            reveal_steps.append((player_hand[:], [b1, b2]))
        if banker_drew:
            reveal_steps.append((player_hand[:], banker_hand[:]))

        for p_shown, b_shown in reveal_steps:
            await msg.edit(embed=_reveal_embed(p_shown, b_shown))
            await asyncio.sleep(DELAY)

        # Final result
        winner_display = {"player": "Player", "banker": "Banker", "tie": "Tie"}[winner]
        embed = discord.Embed(title="🃏 Baccarat")
        embed.description = f"Bet: **{bet_display}** — **{amount:,}** Bucks"
        embed.add_field(
            name=f"🤵 Player {'👑' if winner == 'player' else ''}",
            value=f"{format_hand(player_hand)}\nScore: **{p_score}**",
            inline=True,
        )
        embed.add_field(
            name=f"🏦 Banker {'👑' if winner == 'banker' else ''}",
            value=f"{format_hand(banker_hand)}\nScore: **{b_score}**",
            inline=True,
        )

        if outcome == 'win':
            if effective_profit >= max(BIG_WIN_THRESHOLD, amount):
                embed.colour = discord.Colour.gold()
                embed.description = BIG_WIN_MESSAGE
            else:
                embed.colour = discord.Colour.green()
            embed.add_field(
                name="Result",
                value=f"**{winner_display}** wins! Your bet on **{bet_display}** pays **+{effective_profit:,}**!\n💰 **Wallet:** {new_balance:,}",
                inline=False,
            )
            lb._append_penalty_notice(embed, multiplier, penalties)
        elif outcome == 'push':
            embed.colour = discord.Colour.gold()
            embed.add_field(
                name="Result",
                value=f"**Tie!** Your **{bet_display}** bet is returned.\n💰 **Wallet:** {new_balance:,}",
                inline=False,
            )
        else:
            embed.colour = discord.Colour.red()
            embed.add_field(
                name="Result",
                value=f"**{winner_display}** wins. You bet on **{bet_display}** — lost **{amount:,}**.\n💰 **Wallet:** {new_balance:,}",
                inline=False,
            )

        lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        lb._append_audit_footer(embed, audit_result["audit_id"])
        bac_delta = effective_profit if outcome == 'win' else (0 if outcome == 'push' else -amount)
        await self._post_game(ctx, "baccarat", bac_delta, embed)
        await msg.edit(embed=embed, view=self._make_play_again_view(ctx, "baccarat", amount))

    # ── Scratch Cards ────────────────────────────────────────────────────

    @commands.hybrid_command(name='scratch', aliases=['scr', 'sc', 'scratchcard', 'scratcher'])
    @app_commands.describe(amount="Amount to bet", tier="Card tier: bronze, silver, gold, diamond, cosmic, ruby, emerald, or platinum")
    async def scratch(self, ctx, amount: str | None = None, tier: str | None = None):
        """Buy a scratch card and reveal tiles to win! Multiple game types at high-roller tiers."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "scratch"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        from utils.ServerLeaderboard import SCRATCH_TIERS

        if amount is None or str(amount).lower() == 'help':
            embed = discord.Embed(title="🎫 How to play Scratch Cards", colour=discord.Colour.blurple())
            classic_paytable = "\n".join(
                f"{sym} × 3 = **{mult}x**"
                for sym, mult in sorted(SCRATCH_PAYTABLE.items(), key=lambda x: x[1])
            )
            tier_lines = []
            for tname, tdata in SCRATCH_TIERS.items():
                gtype = tdata.get("game_type", "matching")
                extras = []
                if tdata.get("wilds"):
                    extras.append(f"{tdata['wilds']} wild(s)")
                if tdata.get("all_match_bonus"):
                    extras.append(f"all-match ×{tdata['all_match_bonus']}")
                if gtype == "bingo":
                    extras.append("4×4 bingo grid")
                elif gtype == "quick_rip":
                    extras.append("3 independent strips")
                extra_str = f" · {', '.join(extras)}" if extras else ""
                win_pct = int(tdata["win_chance"] * 100)
                pmult = tdata.get("paytable_mult", 1.0)
                pmult_str = f" · {pmult}x mult" if pmult != 1.0 else ""
                max_bet = tdata.get("max_bet")
                bet_range = f"**{tdata['min_bet']:,}**–**{max_bet:,}**" if max_bet else f"min **{tdata['min_bet']:,}**"
                tier_lines.append(
                    f"**{tname.title()}** [{gtype}] — {bet_range} · {win_pct}% win{pmult_str}{extra_str}"
                )
            bingo_lines = "\n".join(
                f"{n} line{'s' if n > 1 else ''} → **{m}x**"
                for n, m in sorted(SCRATCH_BINGO_PAYOUTS.items())
                if n <= 6
            ) + "\n*(more lines = bigger bonus)*"
            embed.description = (
                "**Usage:** `!scratch <amount> [tier]`\n\n"
                "**Classic (matching):** Scratch a 3×3 grid — match **3 of the same symbol** to win. "
                "Multiple trios can pay! 🃏 Wilds are cosmetic flair on winning cards.\n\n"
                "**Bingo (ruby):** 4×4 grid of ✅/🔴 tiles — complete **rows, columns & diagonals** of ✅ to win.\n\n"
                "**Quick Rip (emerald):** 3 independent strips of 3 — **each strip wins separately**!\n\n"
                f"**Tiers:**\n" + "\n".join(tier_lines) + "\n\n"
                f"**Classic Paytable (×3 match):**\n{classic_paytable}\n\n"
                f"**Bingo Paytable:**\n{bingo_lines}"
            )
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")

        # Parse tier
        tier_key = "bronze"
        if tier is not None:
            tier_key = tier.lower()
            if tier_key not in SCRATCH_TIERS:
                return await lb._send_response(ctx, f"❌ Unknown tier! Choose: {', '.join(SCRATCH_TIERS.keys())}")

        tier_data = SCRATCH_TIERS[tier_key]

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        if amount < tier_data["min_bet"]:
            return await lb._send_response(ctx, f"❌ **{tier_key.title()}** tier requires a minimum bet of **{tier_data['min_bet']:,}** Bucks!")

        max_bet = tier_data.get("max_bet")
        if max_bet and amount > max_bet:
            return await lb._send_response(ctx, f"❌ **{tier_key.title()}** tier has a maximum bet of **{max_bet:,}** Bucks!")

        if ctx.author.id in self._active_scratch_players:
            return await lb._send_response(ctx, "❌ You already have an active scratch card!")

        deduct_result = await lb._deduct_and_audit_wager(ctx, "scratch", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        # Generate pre-determined scratch card outcome and grid
        from utils.scratch_math import generate_matching_grid, generate_bingo_grid, generate_quick_rip_grid

        game_type = tier_data.get("game_type", "matching")
        if game_type == "bingo":
            outcome = generate_bingo_grid(self._rng, tier_data)
        elif game_type == "quick_rip":
            outcome = generate_quick_rip_grid(self._rng, tier_data)
        else:
            outcome = generate_matching_grid(self._rng, tier_data)
        grid = outcome["grid"]

        self._active_scratch_players.add(ctx.author.id)
        view = ScratchCardView(lb, ctx, amount, grid, deduct_result, rng=self._rng,
                               tier_key=tier_key, tier_data=tier_data, outcome=outcome)

        original_stop = view.stop
        def patched_stop():
            self._active_scratch_players.discard(ctx.author.id)
            original_stop()
        view.stop = patched_stop

        embed = view._build_game_embed()
        msg = await lb._send_response(ctx, embed=embed, view=view)
        view.message = msg

    # ── Pai Gow Poker ────────────────────────────────────────────────────

    @commands.hybrid_command(name='paigow', aliases=['pg', 'pgp', 'paigowpoker'])
    @app_commands.describe(amount="Amount to bet")
    async def paigow(self, ctx, amount: str | None = None):
        """Pai Gow Poker — split 7 cards into a high hand and low hand to beat the dealer."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "paigow"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or str(amount).lower() == 'help':
            embed = discord.Embed(title="🀄 How to play Pai Gow Poker", colour=discord.Colour.blurple())
            embed.description = (
                "**Usage:** `!paigow <amount>`\n\n"
                "You and the dealer each get **7 cards**.\n"
                "Split yours into a **5-card high hand** and a **2-card low hand**.\n"
                "Your high hand must outrank your low hand.\n\n"
                "**Winning:**\n"
                "• Beat both dealer hands → **WIN** (5% commission)\n"
                "• Lose both → **LOSS**\n"
                "• Split (one win, one loss) → **PUSH** (bet returned)\n\n"
                "Click cards to select your **2-card low hand**, then confirm.\n"
                "Or press **House Way** to auto-set optimally."
            )
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")

        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        if ctx.author.id in self._active_paigow_players:
            return await lb._send_response(ctx, "❌ You already have an active Pai Gow game!")

        deduct_result = await lb._deduct_and_audit_wager(ctx, "paigow", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        suits = ['♠️', '♥️', '♣️', '♦️']
        ranks = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
        deck = [{'rank': r, 'suit': s} for s in suits for r in ranks]
        self._rng.shuffle(deck)

        player_cards = [deck.pop() for _ in range(7)]
        dealer_cards = [deck.pop() for _ in range(7)]

        self._active_paigow_players.add(ctx.author.id)
        view = PaiGowView(lb, ctx, amount, player_cards, dealer_cards, deduct_result, rng=self._rng)

        original_stop = view.stop
        def patched_stop():
            self._active_paigow_players.discard(ctx.author.id)
            original_stop()
        view.stop = patched_stop

        embed = view._build_selection_embed()
        msg = await lb._send_response(ctx, embed=embed, view=view)
        view.message = msg

    # ── Sic Bo ────────────────────────────────────────────────────────

    @commands.hybrid_command(name='sicbo', aliases=['sb', 'dice3'])
    @app_commands.describe(amount="Amount to bet", bet_type="big, small, total:N, double:N, triple:N, anytriple")
    async def sicbo(self, ctx, amount: str | None = None, *, bet_type: str | None = None):
        """Sic Bo — bet on the outcome of three dice."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "sicbo"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        if amount is None or bet_type is None or str(amount).lower() == 'help':
            embed = discord.Embed(title="🎲 How to play Sic Bo", colour=discord.Colour.blurple())
            embed.description = (
                "**Usage:** `!sicbo <amount> <bet_type>`\n\n"
                "Three dice are rolled. Bet on the outcome!\n\n"
                "**Bet Types:**"
            )
            embed.add_field(name="Big / Small (1:1)", value="`big` (11-17) / `small` (4-10) — triples lose", inline=False)
            embed.add_field(name="Total (varies)", value="`total:4` through `total:17` — exact sum\nPayouts: 4/17=60x · 5/16=30x · 6/15=17x · 7/14=12x · 8/13=8x · 9-12=6x", inline=False)
            embed.add_field(name="Double (10:1)", value="`double:1` through `double:6` — specific pair appears", inline=False)
            embed.add_field(name="Triple (180:1)", value="`triple:1` through `triple:6` — all three match a number", inline=False)
            embed.add_field(name="Any Triple (30:1)", value="`anytriple` — any three of a kind", inline=False)
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")
        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        # Parse bet type
        bt = bet_type.lower().strip()
        payout_mult = 0
        display_bet = bt.upper()

        deduct_result = await lb._deduct_and_audit_wager(ctx, "sicbo", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        # Roll dice
        d1, d2, d3 = self._rng.randint(1, 6), self._rng.randint(1, 6), self._rng.randint(1, 6)
        total = d1 + d2 + d3
        is_triple = d1 == d2 == d3
        dice_str = f"🎲 **{d1}** · **{d2}** · **{d3}** = **{total}**"

        # Resolve bet
        if bt in ("big", "b"):
            display_bet = "BIG (11-17)"
            if not is_triple and 11 <= total <= 17:
                payout_mult = 1 + SICBO_PAYOUT_BIG_SMALL  # 2x total return
        elif bt in ("small", "sm", "s"):
            display_bet = "SMALL (4-10)"
            if not is_triple and 4 <= total <= 10:
                payout_mult = 1 + SICBO_PAYOUT_BIG_SMALL
        elif bt.startswith("total:"):
            try:
                target = int(bt.split(":")[1])
            except (ValueError, IndexError):
                return await lb._send_response(ctx, "❌ Usage: `total:4` through `total:17`")
            if target not in SICBO_PAYOUT_TOTAL:
                return await lb._send_response(ctx, f"❌ Total must be 4-17.")
            display_bet = f"TOTAL {target}"
            if total == target:
                payout_mult = SICBO_PAYOUT_TOTAL[target]
        elif bt.startswith("double:") or bt.startswith("d:"):
            try:
                target = int(bt.split(":")[1])
            except (ValueError, IndexError):
                return await lb._send_response(ctx, "❌ Usage: `double:1` through `double:6`")
            if not 1 <= target <= 6:
                return await lb._send_response(ctx, "❌ Double target must be 1-6.")
            display_bet = f"DOUBLE {target}"
            if [d1, d2, d3].count(target) >= 2:
                payout_mult = SICBO_PAYOUT_SPECIFIC_DOUBLE
        elif bt.startswith("triple:") or bt.startswith("t:"):
            try:
                target = int(bt.split(":")[1])
            except (ValueError, IndexError):
                return await lb._send_response(ctx, "❌ Usage: `triple:1` through `triple:6`")
            if not 1 <= target <= 6:
                return await lb._send_response(ctx, "❌ Triple target must be 1-6.")
            display_bet = f"TRIPLE {target}"
            if d1 == d2 == d3 == target:
                payout_mult = SICBO_PAYOUT_SPECIFIC_TRIPLE
        elif bt in ("anytriple", "any", "at"):
            display_bet = "ANY TRIPLE"
            if is_triple:
                payout_mult = SICBO_PAYOUT_ANY_TRIPLE
        else:
            # Refund invalid bet
            await lb.server_leaderboard.modify_currency(ctx.author.id, amount)
            return await lb._send_response(ctx, "❌ Unknown bet type! Type `!sicbo` for help.")

        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)
        raw_payout = amount * payout_mult if payout_mult > 0 else 0
        effective_payout = lb._apply_multiplier(raw_payout, multiplier) if raw_payout > 0 else 0
        won = effective_payout > 0

        embed = discord.Embed(title="🎲 Sic Bo")
        embed.add_field(name="The Roll", value=dice_str, inline=False)
        embed.add_field(name="Your Bet", value=f"**{display_bet}** for **{amount:,}** Bucks", inline=False)

        if won:
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
            await lb.server_leaderboard.record_game_result(ctx.author.id, "sicbo", True)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="sicbo",
                amount_delta=effective_payout - amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=f"win_{bt}_{total}",
            )
            net = effective_payout - amount
            if net >= max(BIG_WIN_THRESHOLD, amount):
                embed.colour = discord.Colour.gold()
                embed.description = BIG_WIN_MESSAGE
            else:
                embed.colour = discord.Colour.green()
            embed.add_field(name="Result", value=f"🎉 **WIN!** Payout: **{effective_payout:,}** (net +{net:,})\n💰 **Wallet:** {add_result['new_balance']:,}", inline=False)
            lb._append_penalty_notice(embed, multiplier, penalties)
        else:
            await lb.server_leaderboard.record_game_result(ctx.author.id, "sicbo", False)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="sicbo",
                amount_delta=-amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=deduct_result["new_balance"],
                outcome=f"loss_{bt}_{total}",
            )
            embed.colour = discord.Colour.red()
            embed.add_field(name="Result", value=f"📉 **LOSS.** Better luck next time.\n💰 **Wallet:** {deduct_result['new_balance']:,}", inline=False)

        lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        lb._append_audit_footer(embed, audit_result["audit_id"])
        await self._post_game(ctx, "sicbo", effective_payout - amount if won else -amount, embed)
        await lb._send_response(ctx, embed=embed, view=self._make_play_again_view(ctx, "sicbo", amount))

    # ── Wheel of Fortune ──────────────────────────────────────────────

    @commands.hybrid_command(name='wheel', aliases=['wof', 'bigsix', 'fortune'])
    @app_commands.describe(amount="Amount to bet", segment="Segment to bet on: $1, $2, $5, $10, $20, or joker")
    async def wheel(self, ctx, amount: str | None = None, segment: str | None = None):
        """Spin the Big Six Wheel and bet on which segment it lands on!"""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "wheel"):
            return
        if not await lb._check_not_in_debt(ctx):
            return

        seg_map = {
            "$1": 0, "1": 0,
            "$2": 1, "2": 1,
            "$5": 2, "5": 2,
            "$10": 3, "10": 3,
            "$20": 4, "20": 4,
            "joker": 5, "j": 5, "🃏": 5,
            "logo": 6, "🎰": 6,
        }

        if amount is None or segment is None or str(amount).lower() == 'help':
            seg_info = "\n".join(f"**{s[0]}** — {s[1]-1}:1 payout · {s[2]}/54 slots (~{s[2]/54*100:.1f}%)" for s in WHEEL_SEGMENTS)
            embed = discord.Embed(title="🎡 Wheel of Fortune", colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `!wheel <amount> <segment>`\n\n"
                f"The Big Six Wheel has **54 segments**. Pick one and spin!\n\n"
                f"**Segments & Payouts:**\n{seg_info}"
            )
            return await lb._send_response(ctx, embed=embed)

        try:
            amount = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid bet amount.")
        if amount <= 0:
            return await lb._send_response(ctx, "❌ You must bet at least 1 Bot Buck!")
        if not await lb._ensure_high_roller_min_bet(ctx, amount):
            return

        seg_idx = seg_map.get(segment.lower().strip())
        if seg_idx is None:
            return await lb._send_response(ctx, "❌ Invalid segment! Choose: `$1`, `$2`, `$5`, `$10`, `$20`, `joker`, or `logo`.")

        deduct_result = await lb._deduct_and_audit_wager(ctx, "wheel", amount)
        if not deduct_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have **{amount:,}** Bot Bucks to bet!")

        player_seg = WHEEL_SEGMENTS[seg_idx]

        # Build the weighted wheel and pick result
        wheel_pool = []
        for i, (label, mult, count) in enumerate(WHEEL_SEGMENTS):
            wheel_pool.extend([i] * count)
        result_idx = self._rng.choice(wheel_pool)
        result_seg = WHEEL_SEGMENTS[result_idx]

        # Animate the spin
        seg_labels = [s[0] for s in WHEEL_SEGMENTS]
        msg = None
        for frame in range(WHEEL_SPIN_FRAMES):
            pointer = self._rng.randint(0, len(seg_labels) - 1)
            display = " · ".join(f"**▶{l}◀**" if i == pointer else l for i, l in enumerate(seg_labels))
            spin_embed = discord.Embed(
                title="🎡 Wheel of Fortune — Spinning!",
                description=display,
                colour=discord.Colour.yellow(),
            )
            spin_embed.set_footer(text=f"Your bet: {player_seg[0]} for {amount:,} Bucks")
            if msg is None:
                msg = await lb._send_response(ctx, embed=spin_embed)
            else:
                await msg.edit(embed=spin_embed)
            await asyncio.sleep(WHEEL_FRAME_DELAY)

        # Resolve
        multiplier, penalties = await lb._get_winnings_multiplier(ctx.author.id)
        won = result_idx == seg_idx
        raw_payout = amount * result_seg[1] if won else 0
        effective_payout = lb._apply_multiplier(raw_payout, multiplier) if raw_payout > 0 else 0

        # Final display
        display = " · ".join(f"**▶▶{l}◀◀**" if i == result_idx else l for i, l in enumerate(seg_labels))
        embed = discord.Embed(title="🎡 Wheel of Fortune — Result!")
        embed.add_field(name="The Wheel", value=display, inline=False)

        if won:
            add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, effective_payout)
            await lb.server_leaderboard.record_game_result(ctx.author.id, "wheel", True)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="wheel",
                amount_delta=effective_payout - amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=add_result["new_balance"],
                outcome=f"win_{result_seg[0]}",
            )
            net = effective_payout - amount
            if net >= max(BIG_WIN_THRESHOLD, amount):
                embed.colour = discord.Colour.gold()
                embed.description = BIG_WIN_MESSAGE
            else:
                embed.colour = discord.Colour.green()
            embed.add_field(name="Result", value=f"🎉 Landed on **{result_seg[0]}** — your pick! **{result_seg[1]-1}:1** payout!\nYou won **{effective_payout:,}** Bucks (net +{net:,})\n💰 **Wallet:** {add_result['new_balance']:,}", inline=False)
            lb._append_penalty_notice(embed, multiplier, penalties)
        else:
            await lb.server_leaderboard.record_game_result(ctx.author.id, "wheel", False)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="wheel",
                amount_delta=-amount,
                balance_before=deduct_result["previous_balance"],
                balance_after=deduct_result["new_balance"],
                outcome=f"loss_{result_seg[0]}_wanted_{player_seg[0]}",
            )
            embed.colour = discord.Colour.red()
            embed.add_field(name="Result", value=f"Landed on **{result_seg[0]}** — you bet on **{player_seg[0]}**.\n📉 Lost **{amount:,}** Bucks.\n💰 **Wallet:** {deduct_result['new_balance']:,}", inline=False)

        lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        lb._append_audit_footer(embed, audit_result["audit_id"])
        await self._post_game(ctx, "wheel", effective_payout - amount if won else -amount, embed)
        await msg.edit(embed=embed, view=self._make_play_again_view(ctx, "wheel", amount))





    @commands.command(name="wordle")
    async def wordle_cmd(self, ctx):
        """Play the daily Wordle — one shared word per day, 6 guesses to solve it."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "wordle"):
            return

        from datetime import date
        today_str = date.today().isoformat()

        played_data = self._wordle_played_today.get(ctx.author.id)
        if played_data and played_data.get("date") == today_str:
            lines = []
            for guess, result in played_data["guesses"]:
                squares = "".join(result)
                letters = " ".join(f"**{c}**" for c in guess)
                lines.append(f"{squares}  {letters}")
            status = "Solved!" if played_data["won"] else "Not solved"
            embed = discord.Embed(
                title=f"📝 Your Wordle Recap — {status}",
                description="\n".join(lines),
                colour=discord.Colour.green() if played_data["won"] else discord.Colour.red(),
            )
            embed.add_field(
                name="Answer", value=f"||{played_data['answer']}||", inline=False,
            )
            embed.set_footer(text="Sent via DM so your guesses stay private.")
            try:
                await ctx.author.send(embed=embed)
                await ctx.send(
                    embed=build_status_embed("📝 Your Wordle recap has been sent to your DMs!"),
                    delete_after=8,
                )
            except discord.Forbidden:
                await ctx.send(
                    embed=build_status_embed("❌ I can't DM you — please enable DMs from server members to see your recap."),
                )
            return

        answer = get_daily_word()
        view = WordleView(self, ctx, answer)
        # Track active wordle views so the 🔍 Wordle Hint shop item can find them.
        if not hasattr(self, "_wordle_states"):
            self._wordle_states = {}
        self._wordle_states[ctx.author.id] = view
        embed = discord.Embed(
            title="📝 Daily Wordle",
            description=(
                "Guess the 5-letter word in 6 tries!\n\n"
                "🟩 = correct letter, correct spot\n"
                "🟨 = correct letter, wrong spot\n"
                "⬛ = letter not in word\n\n"
                "⬜⬜⬜⬜⬜\n⬜⬜⬜⬜⬜\n⬜⬜⬜⬜⬜\n⬜⬜⬜⬜⬜\n⬜⬜⬜⬜⬜\n⬜⬜⬜⬜⬜"
            ),
            colour=discord.Colour.blurple(),
        )
        embed.set_footer(text="Guess 0/6 — 6 remaining")
        msg = await lb._send_response(ctx, embed=embed, view=view)
        view.message = msg

    @commands.command(name="duel")
    async def duel(self, ctx, opponent: discord.Member = None, amount: str = None):
        """Challenge another player to a best-of-3 high card duel for Bucks."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "duel"):
            return

        prefix = ctx.clean_prefix
        if opponent is None or amount is None:
            embed = discord.Embed(
                title="⚔️ Duel — Help",
                description=(
                    f"Challenge another player to a best-of-3 high card showdown!\n\n"
                    f"**Usage:** `{prefix}duel @player <wager>`\n"
                    f"Both players put up the wager. Winner takes the pot.\n"
                    f"Three rounds of high card — first to 2 wins takes it all."
                ),
                colour=discord.Colour.gold(),
            )
            return await lb._send_response(ctx, embed=embed)

        if opponent.id == ctx.author.id:
            return await lb._send_response(ctx, embed=build_status_embed("❌ You can't duel yourself."))
        if opponent.bot:
            return await lb._send_response(ctx, embed=build_status_embed("❌ You can't duel a bot."))

        try:
            bet = int(amount.replace(",", "").replace("k", "000").replace("m", "000000"))
        except (ValueError, AttributeError):
            return await lb._send_response(ctx, embed=build_status_embed("❌ Invalid wager amount."))
        if bet <= 0:
            return await lb._send_response(ctx, embed=build_status_embed("❌ Wager must be positive."))

        # Validate challenger has enough
        c_stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
        if c_stats["currency"] < bet:
            return await lb._send_response(ctx, embed=build_status_embed("❌ You don't have enough Bucks for that wager."))

        # Validate opponent has enough
        o_stats = await lb.server_leaderboard.get_user_stats(opponent.id)
        if o_stats["currency"] < bet:
            return await lb._send_response(ctx, embed=build_status_embed(
                f"❌ **{opponent.display_name}** doesn't have enough Bucks for that wager."
            ))

        embed = discord.Embed(
            title="⚔️ Duel Challenge!",
            description=(
                f"**{ctx.author.display_name}** challenges **{opponent.display_name}** "
                f"to a duel for **{bet:,}** Bucks each!\n\n"
                f"Best of 3 high card rounds. Winner takes **{bet * 2:,}** Bucks.\n\n"
                f"{opponent.mention}, do you accept?"
            ),
            colour=discord.Colour.gold(),
        )
        view = DuelView(self, ctx, ctx.author, opponent, bet)
        msg = await lb._send_response(ctx, embed=embed, view=view)
        view.message = msg


async def setup(bot):
    await bot.add_cog(Casino(bot))
