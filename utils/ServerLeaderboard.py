import asyncio
import json
import logging
import os
import tempfile
import time
import random
from datetime import datetime, timedelta

from utils.rng import create_rng

logger = logging.getLogger(__name__)


LEADERBOARD_DATA_FILE = "data/server_leaderboard_data.json"
MAX_STRIKES_BEFORE_PENALTY = 3
SOCIAL_SCORE_PENALTY = 1
HEARD_MESSAGES_PER_SOCIAL_SCORE = 15
SOCIAL_SCORE_REWARD = 1
VOICE_MINUTES_PER_SOCIAL_SCORE = 60
VOICE_BUCKS_PER_MINUTE = 1
DAILY_REWARD_AMOUNT = 100       # How many Bot Bucks they get
DAILY_RESET_HOUR = 8            # Local host time hour for the daily reset
DAILY_RESET_MINUTE = 0          # Local host time minute for the daily reset
# Activity earning — Bucks for time spent playing tracked games (Overwatch, etc.)
# Reset window is UTC midnight (calendar day) — see utils/activity_tracker.py.
ACTIVITY_PAYOUT_PER_TICK = 300
ACTIVITY_TICK_MINUTES = 15
ACTIVITY_DAILY_CAP = 5_000
ACTIVITY_VOICE_MULTIPLIER = 1.5
QUEST_COOLDOWN_SECONDS = 1800   # 30 minutes in seconds (legacy, used by do_quest)
QUEST_SUCCESS_CHANCE = 0.8
QUEST_REWARD_MIN = 50
QUEST_REWARD_MAX = 250
CYOA_QUEST_COOLDOWN_SECONDS = 2700  # 45 minutes in seconds
TRIVIA_TIMEOUT_SECONDS = 15
TRIVIA_STEAL_WINDOW_SECONDS = 10
TRIVIA_EASY_REWARD_AMOUNT = 50
TRIVIA_MEDIUM_REWARD_AMOUNT = 150
TRIVIA_HARD_REWARD_AMOUNT = 250
TRIVIA_LOSS_PENALTY_AMOUNT = 25
TRIVIA_STREAK_5_BONUS = 1000       # Bonus for 5 correct in a row (fires once at exactly 5)
TRIVIA_STREAK_10_BONUS = 5000      # Bonus for 10 correct in a row (fires at 10, then cooldown)
TRIVIA_STREAK_COOLDOWN_SECONDS = 600  # Cooldown after a 10-streak bonus pays out
TRANSFER_COOLDOWN_SECONDS = 600  # 10 minute cooldown for transfers
GAMBLE_WIN_PAYOUT = 2.0  # 50/50 flip pays 2.0x (fair odds, anti-farm cooldown handles edge)
CRAPS_PAYOUT_OVER_UNDER = 2
CRAPS_PAYOUT_EXACT = 5
SLOTS_SYMBOLS = ["🍒", "🍋", "🍊", "🍇", "🍉", "🔔", "💎", "7️⃣", "⭐"]
SLOTS_JACKPOT_MULTIPLIER = 20
SLOTS_TWO_MATCH_MULTIPLIER = 2
SLOTS_SCATTER_SYMBOL = "⭐"
SLOTS_FREE_SPIN_COUNT = 3
SLOTS_MULTILINE_MAX = 3
HIGHLOW_PAYOUT = 2
HIGHLOW_DECK_SIZE = 52
COINFLIP_PAYOUT = 2
WAR_PAYOUT = 2
NUMGUESS_EXACT_PAYOUT = 8
NUMGUESS_ADJACENT_PAYOUT = 2
NUMGUESS_RANGE = 10
PICKDOOR_PAYOUT = 2
DISPATCH_COOLDOWN_SECONDS = 3600 # 1 hour
HORSE_RACING_NAMES = (
    # (display_name, emoji) — pool to draw from each race
    ("Thunderbolt",   "⚡"),
    ("Silver Streak", "🌊"),
    ("Dark Shadow",   "🌑"),
    ("Lucky Star",    "⭐"),
    ("Iron Hoof",     "🔩"),
    ("Desert Wind",   "🌵"),
    ("Golden Mane",   "👑"),
    ("Night Rider",   "🌙"),
    ("Storm Chaser",  "🌪️"),
    ("Blazing Trail", "🔥"),
)
HORSE_RACING_TIERS = (
    # (payout_multiplier, win_weight) — shuffled and paired with names each race
    (1.5, 45),  # Favorite
    (2.0, 30),  # Contender
    (4.0, 17),  # Dark Horse
    (8.0,  8),  # Longshot
)
HORSE_RACE_STEPS = 3        # number of intermediate visual updates between start and finish
HORSE_RACE_STEP_DELAY = 1.2 # seconds between each visual update
HORSE_RACE_BAR_LENGTH = 14  # progress bar width in characters
# Keno
KENO_MAX_PICKS = 10
KENO_BOARD_SIZE = 80
KENO_DRAW_COUNT = 20
KENO_PAYTABLE = (
    # Index = picks (0 unused), sub-tuple index = matches
    (),                                                    # 0 picks (unused)
    (0, 3),                                                # 1 pick
    (0, 0, 9),                                             # 2 picks
    (0, 0, 2, 25),                                         # 3 picks
    (0, 0, 1, 5, 60),                                      # 4 picks
    (0, 0, 0, 3, 15, 200),                                 # 5 picks
    (0, 0, 0, 2, 6, 50, 500),                              # 6 picks
    (0, 0, 0, 1, 4, 20, 100, 1000),                        # 7 picks
    (0, 0, 0, 0, 3, 10, 50, 250, 2000),                    # 8 picks
    (0, 0, 0, 0, 2, 5, 25, 100, 750, 4000),                # 9 picks
    (0, 0, 0, 0, 0, 3, 15, 50, 250, 1500, 10000),          # 10 picks
)

# Video Poker
VIDEOPOKER_MAX_DOUBLES = 1   # max consecutive double-or-nothing rounds (BALANCE_PLAN #8)
VIDEOPOKER_TIPS_PAYOUT_MULTIPLIER = 0.75  # -t flag trades 25% of winning profit for strategy help

# Video Poker (Jacks or Better) — 9/6 paytable
# Values are total-return multipliers. 1 = push (return exact bet, no profit).
VIDEOPOKER_PAYTABLE = {
    "royal_flush":    250,
    "straight_flush":  50,
    "four_of_a_kind":  25,
    "full_house":       9,
    "flush":            6,
    "straight":         4,
    "three_of_a_kind":  3,
    "two_pair":         2,
    "jacks_or_better":  1,
}
VIDEOPOKER_HAND_DISPLAY = {
    "royal_flush":    "Royal Flush",
    "straight_flush": "Straight Flush",
    "four_of_a_kind": "Four of a Kind",
    "full_house":     "Full House",
    "flush":          "Flush",
    "straight":       "Straight",
    "three_of_a_kind":"Three of a Kind",
    "two_pair":       "Two Pair",
    "jacks_or_better":"Jacks or Better",
    "loss":           "No Winning Hand",
}

# Mines
MINES_GRID_SIZE = 24           # 5x5 minus one slot for Cash Out button
MINES_DEFAULT_COUNT = 5        # default mine count
MINES_MIN_COUNT = 1            # minimum mines allowed
MINES_MAX_COUNT = 23           # maximum mines (must leave at least 1 safe tile)
MINES_HOUSE_EDGE = 0.04        # 4% house edge

# RPG progression defaults
RPG_DEFAULT_STATS = {
    "level": 1,
    "xp": 0,
    "strength": 5,
    "agility": 5,
    "intelligence": 5,
    "luck": 5,
    "degenerate": 0,        # starts at 0; raised via stat allocation or evil quest choices
    "unspent_stat_points": 0,
    "perk_points": 0,
    "perks": [],
}
RPG_STAT_NAMES = ("strength", "agility", "intelligence", "luck", "degenerate")

# Shop buff state — see cogs/leaderboard.py SHOP_ITEMS for the items that drive these.
# Expiry timestamps use time.time() seconds; 0.0 = inactive.
DEFAULT_BUFFS: dict = {
    "luck_charm_expires_at": 0.0,
    "immunity_expires_at": 0.0,
    "curse_expires_at": 0.0,
    "flair_text": "",
    "flair_expires_at": 0.0,
    "echo_expires_at": 0.0,
    "echo_last_post_date": "",          # ISO date (UTC) of last echo post
    "trigger_keyword": "",
    "trigger_expires_at": 0.0,
    "activity_extend_bonus": 0,         # extra Bucks added to today's cap
    "activity_extend_date": "",         # ISO date (UTC) the bonus applies to
    "activity_double_pending": False,   # next tick pays 2x
    "lotto_boost_pending": False,       # next ticket purchase counts 10x
    "loan_owed": 0,                     # current debt to loan shark
    "loan_due_at": 0.0,                 # when 1.5x repayment is due
    "loan_locked_until": 0.0,           # blocked from new loan until this time
    "wordle_hint_date": "",             # ISO date of last wordle hint use
    "bounty_target_id": 0,              # id of the user this player has placed a bounty on
    "bounty_pot": 0,
    "bounty_expires_at": 0.0,
    "vice_luck_mult": 1.0,              # casino bar/dealer "vice" luck buff (stacks, decays)
    "vice_luck_expires_at": 0.0,
}
SHOP_LUCK_CHARM_MULTIPLIER = 1.10
SHOP_LUCK_CHARM_DURATION = 60 * 60          # 60 minutes
SHOP_IMMUNITY_DURATION = 24 * 60 * 60       # 24 hours
SHOP_CURSE_DURATION = 24 * 60 * 60          # 24 hours
SHOP_FLAIR_DURATION = 7 * 24 * 60 * 60      # 7 days
SHOP_ECHO_DURATION = 7 * 24 * 60 * 60       # 7 days
SHOP_TRIGGER_DURATION = 24 * 60 * 60        # 24 hours
SHOP_BOUNTY_DURATION = 48 * 60 * 60         # 48 hours
SHOP_LOAN_TERM_SECONDS = 7 * 24 * 60 * 60   # 7 days to repay
SHOP_LOAN_LOCK_SECONDS = 30 * 24 * 60 * 60  # 30 day lockout on default
SHOP_LOAN_MAX_PRINCIPAL = 250_000
SHOP_LOAN_REPAY_MULTIPLIER = 1.5
SHOP_LOAN_DEFAULT_SOCIAL_PCT = 0.25
SHOP_ACTIVITY_EXTEND_BONUS_PER_USE = 2_000
SHOP_LOTTO_BOOST_MULTIPLIER = 10
SHOP_CURSE_LOSS_CAP = 5_000
SHOP_ROUND_PAYOUT_PER_USER = 500
SHOP_ROUND_MAX_RECIPIENTS = 20
SHOP_ROUND_ACTIVITY_WINDOW_SECONDS = 60 * 60
SHOP_HEIST_SUCCESS_CHANCE = 0.30
SHOP_HEIST_MIN_PCT = 0.01
SHOP_HEIST_MAX_PCT = 0.15
SHOP_HEIST_FAIL_SOCIAL_LOSS = 5
SHOP_PACT_DURATION = 60 * 60                # 1 hour

MINES_TIMEOUT_SECONDS = 300    # 5 minutes before auto-cashout

# Hangman
HANGMAN_HOUSE_EDGE = 0.04          # 4% house edge, same as mines
HANGMAN_TIMEOUT_SECONDS = 300      # 5 minutes per guess before auto-loss (resets on each guess)
HANGMAN_DIFFICULTIES = {
    "easy":   {"max_wrong": 7, "payout": 1.15, "word_len": "7-8"},
    "medium": {"max_wrong": 6, "payout": 1.3,  "word_len": "9-11"},
    "hard":   {"max_wrong": 5, "payout": 1.5,  "word_len": "12+"},
}

# Blackjack
BLACKJACK_INSURANCE_PAYOUT = 2        # 2:1 on insurance
BLACKJACK_PERFECT_PAIR_PAYOUT = 25    # 25:1 same suit pair
BLACKJACK_COLORED_PAIR_PAYOUT = 12    # 12:1 same color different suit
BLACKJACK_MIXED_PAIR_PAYOUT = 5       # 5:1 different color pair

# Baccarat
BACCARAT_PAYOUT_PLAYER = 1.0      # 1:1 even money
BACCARAT_PAYOUT_BANKER = 0.95     # 0.95:1 (5% commission)
BACCARAT_PAYOUT_TIE = 8.0         # 8:1

# Scratch Cards
SCRATCH_GRID_SIZE = 9              # 3x3 grid (default)
SCRATCH_SYMBOLS = ["🍒", "🍋", "🍊", "🍇", "💎", "7️⃣", "⭐", "🔔"]
SCRATCH_PAYTABLE = {
    # symbol: total-return multiplier when 3 matched (includes original bet)
    "🍒": 2,
    "🍋": 3,
    "🍊": 4,
    "🍇": 5,
    "🔔": 8,
    "⭐": 12,
    "7️⃣": 20,
    "💎": 50,
}
# Explicit symbol selection weights for base paytable (heavily favor low-payout symbols)
SCRATCH_WIN_WEIGHTS = {
    "🍒": 0.40, "🍋": 0.25, "🍊": 0.15, "🍇": 0.10,
    "🔔": 0.05, "⭐": 0.03, "7️⃣": 0.015, "💎": 0.005,
}
SCRATCH_TIMEOUT_SECONDS = 120      # 2 minutes to scratch all tiles

# High-roller paytables (total-return multipliers) — ceilings reduced for balance
SCRATCH_COSMIC_PAYTABLE = {
    "🌙": 2, "⭐": 3, "🪐": 5, "🌠": 8,
    "🚀": 15, "👾": 25, "🌌": 40, "🛸": 60,
}
SCRATCH_COSMIC_WIN_WEIGHTS = {
    "🌙": 0.35, "⭐": 0.25, "🪐": 0.15, "🌠": 0.10,
    "🚀": 0.06, "👾": 0.04, "🌌": 0.03, "🛸": 0.02,
}
# Ruby Bingo: payout multiplier per completed line (rows/cols/diagonals in 4×4 grid)
SCRATCH_BINGO_PAYOUTS = {1: 2, 2: 4, 3: 8, 4: 15, 5: 25, 6: 40, 7: 60, 8: 80, 9: 100, 10: 150}
# Ruby Bingo: probability of getting exactly N complete lines (pre-determined)
SCRATCH_BINGO_LINE_PROBS = [0.7369, 0.20, 0.04, 0.015, 0.005, 0.002, 0.001, 0.00005, 0.00002, 0.00002, 0.00001]
SCRATCH_EMERALD_PAYTABLE = {
    "💚": 2, "🌿": 3, "🍀": 5, "🌳": 8,
    "🐍": 12, "🌊": 20, "🔮": 35, "💫": 60,
}
SCRATCH_EMERALD_WIN_WEIGHTS = {
    "💚": 0.35, "🌿": 0.25, "🍀": 0.15, "🌳": 0.10,
    "🐍": 0.06, "🌊": 0.04, "🔮": 0.03, "💫": 0.02,
}
SCRATCH_PLATINUM_PAYTABLE = {
    "💰": 3, "👑": 5, "🏆": 10, "🌟": 25, "🎰": 50, "💎": 75,
}
SCRATCH_PLATINUM_WIN_WEIGHTS = {
    "💰": 0.35, "👑": 0.25, "🏆": 0.18, "🌟": 0.12, "🎰": 0.07, "💎": 0.03,
}

SCRATCH_TIERS = {
    # ── Classic tiers (matching game) ─────────────────────────────────────
    # Outcomes are pre-determined: multi_win_probs = [P(0 wins), P(1 win), P(2 wins), P(3 wins)]
    # win_weights control which symbol is picked per win. EV targets: 0.80-0.90.
    "bronze": {
        "min_bet": 1,
        "max_bet": 5_000,
        "win_chance": 0.21,          # display only — derived from 1 - multi_win_probs[0]
        "game_type": "matching",
        "paytable_mult": 1.0,
        "wilds": 0,
        "multi_win_probs": [0.793, 0.189, 0.016, 0.002],
        "win_weights": SCRATCH_WIN_WEIGHTS,
        "color": 0xCD7F32,
        "theme": "🍒 Match 3 symbols to win!",
    },
    "silver": {
        "min_bet": 50,
        "max_bet": 25_000,
        "win_chance": 0.13,
        "game_type": "matching",
        "paytable_mult": 1.5,
        "wilds": 1,
        "multi_win_probs": [0.867, 0.120, 0.012, 0.001],
        "win_weights": SCRATCH_WIN_WEIGHTS,
        "color": 0xC0C0C0,
        "theme": "🍒 Match 3 with 1 wild — 1.5x payouts!",
    },
    "gold": {
        "min_bet": 200,
        "max_bet": 100_000,
        "win_chance": 0.10,
        "game_type": "matching",
        "paytable_mult": 2.0,
        "wilds": 2,
        "multi_win_probs": [0.903, 0.088, 0.008, 0.001],
        "win_weights": SCRATCH_WIN_WEIGHTS,
        "color": 0xFFD700,
        "theme": "🍒 Match 3 with 2 wilds — 2x payouts!",
    },
    "diamond": {
        "min_bet": 500,
        "max_bet": 250_000,
        "win_chance": 0.08,
        "game_type": "matching",
        "paytable_mult": 2.5,
        "wilds": 0,
        "all_match_bonus": 3,
        "all_match_chance": 0.005,
        "multi_win_probs": [0.923, 0.070, 0.006, 0.001],
        "win_weights": SCRATCH_WIN_WEIGHTS,
        "color": 0xB9F2FF,
        "theme": "💎 2.5x payouts + all-match bonus!",
    },
    # ── High-roller tiers ─────────────────────────────────────────────────
    "cosmic": {
        "min_bet": 1_000,
        "max_bet": 500_000,
        "win_chance": 0.11,
        "game_type": "matching",
        "paytable": SCRATCH_COSMIC_PAYTABLE,
        "paytable_mult": 1.0,
        "wilds": 2,
        "all_match_bonus": 2,
        "all_match_chance": 0.005,
        "multi_win_probs": [0.892, 0.097, 0.010, 0.001],
        "win_weights": SCRATCH_COSMIC_WIN_WEIGHTS,
        "color": 0x1A0A4E,
        "theme": "🚀 Space theme — multiple trios can pay!",
    },
    "ruby": {
        "min_bet": 10_000,
        "max_bet": 1_000_000,
        "win_chance": 0.26,          # display: 1 - bingo_line_probs[0]
        "game_type": "bingo",
        "grid_size": 16,             # 4x4 grid
        "bingo_line_probs": SCRATCH_BINGO_LINE_PROBS,
        "color": 0x9B111E,
        "theme": "🔴 Bingo — complete rows, columns & diagonals!",
    },
    "emerald": {
        "min_bet": 100_000,
        "max_bet": 5_000_000,
        "win_chance": 0.33,          # display: effective P(>=1 strip wins) = 1-(1-0.125)^3
        "row_win_chance": 0.125,     # per-strip win chance (3 strips independent)
        "game_type": "quick_rip",
        "paytable": SCRATCH_EMERALD_PAYTABLE,
        "paytable_mult": 1.0,
        "win_weights": SCRATCH_EMERALD_WIN_WEIGHTS,
        "color": 0x50C878,
        "theme": "💚 Quick Rip — 3 independent strips, each can win!",
    },
    "platinum": {
        "min_bet": 1_000_000,
        "max_bet": 10_000_000,
        "win_chance": 0.06,
        "game_type": "matching",
        "paytable": SCRATCH_PLATINUM_PAYTABLE,
        "paytable_mult": 1.0,
        "wilds": 1,
        "all_match_bonus": 3,
        "all_match_chance": 0.005,
        "multi_win_probs": [0.940, 0.055, 0.004, 0.001],
        "win_weights": SCRATCH_PLATINUM_WIN_WEIGHTS,
        "color": 0xE5E4E2,
        "theme": "💎 Jackpot — ultra-rare, massive payouts!",
    },
}

# Xtreme Hold'em
XTREME_HOLDEM_ANTE_MULTIPLIER = 1  # Ante and Blind are equal
XTREME_HOLDEM_PLAY_MULTIPLIERS = {
    "preflop": 4,    # 4x Ante if betting before flop
    "flop": 2,       # 2x Ante if betting after flop
    "river": 1,      # 1x Ante if betting after river
}
XTREME_HOLDEM_BLIND_PAYTABLE = {
    # Blind pays bonus on strong hands regardless of dealer result
    "royal_flush":     500,
    "straight_flush":   50,
    "four_of_a_kind":   10,
    "full_house":        3,
    "flush":             1.5,
    "straight":          1,
}
XTREME_HOLDEM_TRIPS_PAYTABLE = {
    # Optional Trips side bet — pays on player's hand strength
    "royal_flush":     50,
    "straight_flush":  40,
    "four_of_a_kind":  30,
    "full_house":       8,
    "flush":            6,
    "straight":         5,
    "three_of_a_kind":  3,
}
XTREME_HOLDEM_WHEEL_SEGMENTS = [
    # (label, multiplier, weight) for the bonus wheel
    ("2x",   2,  30),
    ("3x",   3,  25),
    ("5x",   5,  20),
    ("8x",   8,  12),
    ("10x", 10,   8),
    ("25x", 25,   4),
    ("50x", 50,   1),
]
XTREME_HOLDEM_WHEEL_DELAY = 0.8   # seconds between wheel animation frames
XTREME_HOLDEM_TIMEOUT = 180        # 3 minutes for game decisions
XTREME_HOLDEM_PLAYER_BONUS_PAYTABLE = {
    # Optional side bet — pays on player's final hand strength regardless of dealer
    "royal_flush":     500,
    "straight_flush":   50,
    "four_of_a_kind":   10,
    "full_house":        3,
    "flush":             1.5,
    "straight":          1,
    "three_of_a_kind":   3,
}
XTREME_HOLDEM_SPADES_PAYTABLE = {
    # Spadez side bet — count ♠️ across all 9 dealt cards (2 player + 2 dealer + 5 community)
    9: 1000,
    8:  100,
    7:   20,
    6:    8,
    5:    3,
}
XTREME_HOLDEM_SPIN_SEGMENTS = [
    # (label, multiplier, weight) for Bonus Spin Xtreme wheel (triggered by qualifying flop)
    ("5x",    5,  35),
    ("10x",  10,  25),
    ("20x",  20,  18),
    ("50x",  50,  12),
    ("100x", 100,  7),
    ("250x", 250,   2),
    ("500x", 500,   1),
]

# Pai Gow Poker
PAIGOW_COMMISSION = 0.05           # 5% commission on wins
PAIGOW_TIMEOUT = 180               # 3 minutes to set hand

# Three Card Poker
THREE_CARD_POKER_ANTE_BONUS = {
    "straight_flush":  40,
    "three_of_a_kind": 30,
    "straight":         6,
    "flush":            3,
    "pair":             1,
}
THREE_CARD_POKER_PAIR_PLUS = {
    "straight_flush":  40,
    "three_of_a_kind": 30,
    "straight":         6,
    "flush":            4,
    "pair":             1,
}
THREE_CARD_POKER_HAND_DISPLAY = {
    "straight_flush":  "Straight Flush",
    "three_of_a_kind": "Three of a Kind",
    "straight":        "Straight",
    "flush":           "Flush",
    "pair":            "Pair",
    "high_card":       "High Card",
}
THREE_CARD_POKER_TIMEOUT = 60

# Caribbean Stud Poker
CARIBBEAN_STUD_RAISE_MULT = 2
CARIBBEAN_STUD_RAISE_PAYTABLE = {
    "royal_flush":    100,
    "straight_flush":  50,
    "four_of_a_kind":  20,
    "full_house":       7,
    "flush":            5,
    "straight":         4,
    "three_of_a_kind":  3,
    "two_pair":         2,
    "one_pair":         1,
    "high_card":        1,
}
CARIBBEAN_STUD_PROGRESSIVE_SEED = 5000
CARIBBEAN_STUD_PROGRESSIVE_CONTRIBUTION = 0.05  # 5% of each progressive bet
CARIBBEAN_STUD_PROGRESSIVE_PAYTABLE = {
    "royal_flush":    1.0,    # 100% of pool
    "straight_flush": 0.10,   # 10% of pool
    "four_of_a_kind": 500,    # fixed
    "full_house":     100,    # fixed
    "flush":           50,    # fixed
}
CARIBBEAN_STUD_TIMEOUT = 60        # 60 seconds to Raise or Fold

# Let It Ride
LET_IT_RIDE_PAYTABLE = {
    "royal_flush":    1000,
    "straight_flush":  200,
    "four_of_a_kind":   50,
    "full_house":       11,
    "flush":             8,
    "straight":          5,
    "three_of_a_kind":   3,
    "two_pair":          2,
    "jacks_or_better":   1,  # 10s or better in traditional, but jacks_or_better from evaluator
}
LET_IT_RIDE_TIMEOUT = 60

# Video Poker variants
VIDEOPOKER_DEUCES_WILD_PAYTABLE = {
    "natural_royal_flush": 250,
    "four_deuces":        200,
    "wild_royal_flush":    25,
    "five_of_a_kind":      15,
    "straight_flush":      9,
    "four_of_a_kind":      5,
    "full_house":          3,
    "flush":               2,
    "straight":            2,
    "three_of_a_kind":     1,
}
VIDEOPOKER_DEUCES_WILD_DISPLAY = {
    "natural_royal_flush": "Natural Royal Flush",
    "four_deuces":        "Four Deuces",
    "wild_royal_flush":   "Wild Royal Flush",
    "five_of_a_kind":     "Five of a Kind",
    "straight_flush":     "Straight Flush",
    "four_of_a_kind":     "Four of a Kind",
    "full_house":         "Full House",
    "flush":              "Flush",
    "straight":           "Straight",
    "three_of_a_kind":    "Three of a Kind",
    "loss":               "No Winning Hand",
}
VIDEOPOKER_BONUS_PAYTABLE = {
    "royal_flush":         250,
    "straight_flush":       50,
    "four_aces":            80,
    "four_2_3_4":           40,
    "four_of_a_kind":       25,
    "full_house":            8,
    "flush":                 5,
    "straight":              4,
    "three_of_a_kind":       3,
    "two_pair":              2,
    "jacks_or_better":       1,
}
VIDEOPOKER_BONUS_DISPLAY = {
    "royal_flush":      "Royal Flush",
    "straight_flush":   "Straight Flush",
    "four_aces":        "Four Aces",
    "four_2_3_4":       "Four 2s, 3s, or 4s",
    "four_of_a_kind":   "Four of a Kind",
    "full_house":       "Full House",
    "flush":            "Flush",
    "straight":         "Straight",
    "three_of_a_kind":  "Three of a Kind",
    "two_pair":         "Two Pair",
    "jacks_or_better":  "Jacks or Better",
    "loss":             "No Winning Hand",
}

# Roulette expanded bet payouts
ROULETTE_COLUMN_PAYOUT = 3         # 2:1 (return + 2x profit = 3x total)
ROULETTE_STREET_PAYOUT = 12        # 11:1
ROULETTE_SPLIT_PAYOUT = 18         # 17:1
ROULETTE_CORNER_PAYOUT = 9         # 8:1

# Slots progressive jackpot
SLOTS_PROGRESSIVE_CONTRIBUTION = 0.02  # 2% of each bet goes to jackpot pool
SLOTS_PROGRESSIVE_SEED = 1000          # Starting jackpot

# Horse Racing
HORSE_EXACTA_PAYOUT_MULT = 3       # Exacta pays 3x the horse payout
HORSE_TRIFECTA_PAYOUT_MULT = 8     # Trifecta pays 8x the horse payout

# Sic Bo
SICBO_PAYOUT_BIG_SMALL = 1         # 1:1 (even money)
SICBO_PAYOUT_SPECIFIC_DOUBLE = 10  # 10:1
SICBO_PAYOUT_ANY_TRIPLE = 30       # 30:1
SICBO_PAYOUT_SPECIFIC_TRIPLE = 180 # 180:1
SICBO_PAYOUT_TOTAL = {             # Total-based payouts
    4: 60, 5: 30, 6: 17, 7: 12, 8: 8, 9: 6, 10: 6,
    11: 6, 12: 6, 13: 8, 14: 12, 15: 17, 16: 30, 17: 60,
}

# Wheel of Fortune / Big Six
WHEEL_SEGMENTS = [
    # (label, multiplier, count_on_wheel) — 54 segments total
    ("$1",   2,  24),  # 1:1, 24 segments
    ("$2",   3,  15),  # 2:1, 15 segments
    ("$5",   6,   7),  # 5:1, 7 segments
    ("$10", 11,   4),  # 10:1, 4 segments
    ("$20", 21,   2),  # 20:1, 2 segments
    ("🃏",  40,   1),  # Joker, 1 segment
    ("🎰",  40,   1),  # Logo, 1 segment
]
WHEEL_SPIN_FRAMES = 8
WHEEL_FRAME_DELAY = 0.7

# Plinko
PLINKO_ROWS = 10               # number of peg rows the ball drops through
PLINKO_STEP_DELAY = 1.0        # seconds between animation frames
PLINKO_RISK_LEVELS = {
    # 11 buckets (PLINKO_ROWS + 1), symmetric. Balanced against the binomial
    # landing distribution so RTP climbs smoothly: ~97.6% / ~94.6% / ~91.9%
    # (house edge ~2.4% / ~5.4% / ~8.1%) — standard casino plinko territory.
    "low":    {"label": "Low Risk",    "multipliers": (2.5, 1.3, 1.2, 1.1, 1.0, 0.7, 1.0, 1.1, 1.2, 1.3, 2.5)},
    "medium": {"label": "Medium Risk", "multipliers": (5.0, 2.0, 1.5, 1.2, 1.0, 0.3, 1.0, 1.2, 1.5, 2.0, 5.0)},
    "high":   {"label": "High Risk",   "multipliers": (15.0, 5.0, 2.0, 1.3, 0.7, 0.1, 0.7, 1.3, 2.0, 5.0, 15.0)},
}

NEGATIVE_SCORE_WINNINGS_MULTIPLIER = 0.5   # 50% winnings when social score < 0

# Social score tier thresholds and perks
SOCIAL_TIERS = (
    {"name": "Regular",   "emoji": "👤", "threshold": 0,    "daily_bonus": 0,   "cooldown_reduction": 0.0},
    {"name": "Trusted",   "emoji": "✅", "threshold": 150,  "daily_bonus": 25,  "cooldown_reduction": 0.05},
    {"name": "Beloved",   "emoji": "💖", "threshold": 300,  "daily_bonus": 50,  "cooldown_reduction": 0.10},
    {"name": "Champion",  "emoji": "🏆", "threshold": 600,  "daily_bonus": 75,  "cooldown_reduction": 0.15},
    {"name": "Icon",      "emoji": "💎", "threshold": 800,  "daily_bonus": 100, "cooldown_reduction": 0.20},
    {"name": "Legend",    "emoji": "⭐", "threshold": 1000, "daily_bonus": 150, "cooldown_reduction": 0.25},
    {"name": "Mythic",    "emoji": "🔱", "threshold": 2000, "daily_bonus": 200, "cooldown_reduction": 0.30},
)

def get_social_tier(social_score: int) -> dict:
    """Return the highest tier a player qualifies for."""
    tier = SOCIAL_TIERS[0]
    for t in SOCIAL_TIERS:
        if social_score >= t["threshold"]:
            tier = t
    return tier
RAPID_SPAM_PENALTY_MULTIPLIER = 0.25        # 25% winnings (75% reduction) for spamming cooldown commands
RAPID_SPAM_PENALTY_DURATION_SECONDS = 600   # How long the spam penalty lasts (seconds)
RAPID_SPAM_COOLDOWN_WINDOW_SECONDS = 60     # Rolling window in which violations are counted
RAPID_SPAM_COOLDOWN_THRESHOLD = 10          # Number of cooldown violations in the window before penalty applies

# Command-flood anti-spam: triggers when a user fires too many commands in a short burst
CMD_FLOOD_PENALTY_MULTIPLIER = 0.20         # 20% winnings (80% reduction) for command flooding
CMD_FLOOD_PENALTY_DURATION_SECONDS = 600    # 10 minutes
CMD_FLOOD_WINDOW_SECONDS = 5               # Rolling window for counting commands
CMD_FLOOD_THRESHOLD = 5                    # Max commands allowed in the window before penalty
CMD_FLOOD_THROTTLE_SECONDS = 5             # During penalty, allow only 1 command per this many seconds
CMD_FLOOD_SOCIAL_PENALTY = 5               # Social score deducted when flood penalty is applied

# ── Economy Rules ─────────────────────────────────────────────────────
# 1. WAGER ENTRY: Commands that require an upfront wager (gamble, roulette,
#    blackjack, slots, etc.) must verify balance >= wager amount before
#    allowing play. Players with negative balance are blocked from these.
#
# 2. LOSS DEDUCTION: Losses are ALWAYS deducted, even if it takes the
#    balance negative. A player is never excused from a loss just because
#    it would make them go negative. Use allow_negative=True for all loss
#    deduction paths.
#
# 3. FREE-ENTRY GAMES: Games with no upfront wager (trivia, quests) are
#    available to all players regardless of balance. Losses from these
#    games still deduct via allow_negative=True.
#
# 4. NEGATIVE BALANCE RESTRICTION: Players with balance < 0 cannot enter
#    wager-required games. They CAN play free-entry games to earn their
#    way back to positive.
# ──────────────────────────────────────────────────────────────────────

CURRENT_SCHEMA_VERSION = 1

# Migration functions keyed by source version.  Each function receives the data
# dict/object and returns the migrated data for the next version.
# Example for future use:
#   0: _migrate_v0_to_v1,
_MIGRATIONS: dict[int, callable] = {}



def _unwrap_versioned(raw):
    """Unwrap a potentially versioned JSON envelope, applying migrations if needed.

    Returns the inner data object ready for use.
    """
    if isinstance(raw, dict) and "schema_version" in raw:
        version = raw["schema_version"]
        data = raw["data"]
    else:
        # Legacy (unversioned) format — treat as version 0
        version = 0
        data = raw

    # Apply any pending migrations in order
    while version < CURRENT_SCHEMA_VERSION:
        migration = _MIGRATIONS.get(version)
        if migration is not None:
            data = migration(data)
        version += 1

    return data


def _wrap_versioned(data):
    """Wrap data in a versioned envelope for writing."""
    return {"schema_version": CURRENT_SCHEMA_VERSION, "data": data}


class ServerLeaderboard:
    """Persistent strike and social score tracking for server events."""

    def __init__(self, data_file: str = LEADERBOARD_DATA_FILE):
        self.data_file = data_file
        self._lock = asyncio.Lock()
        self._rng = create_rng()
        self._data = self._load_data()
        self._stats_cache: dict[int, dict] = {}       # user_id -> last computed summary
        self._stats_cache_dirty: dict[int, bool] = {}  # user_id -> needs refresh

    def _load_data(self) -> dict:
        backup_file = self.data_file + ".bak"

        # Try loading the primary file
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, "r", encoding="utf-8") as file_handle:
                    raw = json.load(file_handle)
                    data = _unwrap_versioned(raw)
                    if isinstance(data, dict):
                        # Successful load — save a known-good backup
                        try:
                            with open(backup_file, "w", encoding="utf-8") as bak:
                                json.dump(_wrap_versioned(data), bak, indent=2, sort_keys=True)
                        except OSError:
                            logger.warning("Failed to write backup file %s", backup_file)
                        return data
            except json.JSONDecodeError:
                logger.warning("Corrupted JSON in %s, attempting backup recovery", self.data_file)
            except FileNotFoundError:
                logger.warning("Data file %s disappeared before read", self.data_file)

        # Try loading from backup
        if os.path.exists(backup_file):
            try:
                with open(backup_file, "r", encoding="utf-8") as file_handle:
                    raw = json.load(file_handle)
                    data = _unwrap_versioned(raw)
                    if isinstance(data, dict):
                        logger.info("Recovered data from backup %s", backup_file)
                        return data
            except (json.JSONDecodeError, FileNotFoundError):
                logger.warning("Backup file %s is also unusable, falling back to empty state", backup_file)

        return {}

    def _save_data(self):
        target_dir = os.path.dirname(os.path.abspath(self.data_file))
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode='w', dir=target_dir, suffix='.tmp',
                delete=False, encoding='utf-8'
            ) as tmp:
                temp_path = tmp.name
                json.dump(_wrap_versioned(self._data), tmp, indent=2, sort_keys=True)
            os.replace(temp_path, self.data_file)
        except Exception:
            logger.exception("Failed to save data to %s", self.data_file)
            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
            raise

    @staticmethod
    def _get_daily_claim_window(now: float | None = None) -> tuple[float, float]:
        """Return the current claim window start and next reset time as unix timestamps."""
        current_time = time.time() if now is None else float(now)
        local_now = datetime.fromtimestamp(current_time).astimezone()
        reset_today = local_now.replace(
            hour=DAILY_RESET_HOUR,
            minute=DAILY_RESET_MINUTE,
            second=0,
            microsecond=0,
        )

        if local_now >= reset_today:
            window_start = reset_today
            next_reset = reset_today + timedelta(days=1)
        else:
            window_start = reset_today - timedelta(days=1)
            next_reset = reset_today

        return window_start.timestamp(), next_reset.timestamp()

    @staticmethod
    def _build_default_game_stats() -> dict:
        return {
            "gamble": {"wins": 0, "losses": 0},
            "roulette": {"wins": 0, "losses": 0},
            "blackjack": {"wins": 0, "losses": 0},
            "craps": {"wins": 0, "losses": 0},
            "slots": {"wins": 0, "losses": 0},
            "highlow": {"wins": 0, "losses": 0},
            "coinflip": {"wins": 0, "losses": 0},
            "war": {"wins": 0, "losses": 0},
            "numguess": {"wins": 0, "losses": 0},
            "pickdoor": {"wins": 0, "losses": 0},
            "horserace": {"wins": 0, "losses": 0},
            "keno": {"wins": 0, "losses": 0},
            "videopoker": {"wins": 0, "losses": 0},
            "dispatch": {"wins": 0, "losses": 0},
            "mines": {"wins": 0, "losses": 0},
            "plinko": {"wins": 0, "losses": 0},
            "hangman": {"wins": 0, "losses": 0},
            "trivia": {"wins": 0, "losses": 0},
            "triviaall": {"wins": 0, "losses": 0},
            "quest": {"wins": 0, "losses": 0},
            "poker": {"wins": 0, "losses": 0},
            "lottery": {"wins": 0, "losses": 0},
            "rpgquest": {"wins": 0, "losses": 0},
            "jeffprady": {"wins": 0, "losses": 0},
            "baccarat": {"wins": 0, "losses": 0},
            "scratch": {"wins": 0, "losses": 0},
            "xtremeholdem": {"wins": 0, "losses": 0},
            "paigow": {"wins": 0, "losses": 0},
            "sicbo": {"wins": 0, "losses": 0},
            "wheel": {"wins": 0, "losses": 0},
            "threecardpoker": {"wins": 0, "losses": 0},
            "caribbeanstud": {"wins": 0, "losses": 0},
            "letitride": {"wins": 0, "losses": 0},
            "owquiz": {"wins": 0, "losses": 0},
            "fortnitequiz": {"wins": 0, "losses": 0},
            "pets": {"wins": 0, "losses": 0},
            "duel": {"wins": 0, "losses": 0},
            "wordle": {"wins": 0, "losses": 0},
            "activity_earn": {"wins": 0, "losses": 0},
            "visualxtremeholdem": {"wins": 0, "losses": 0},
            "visualpoker": {"wins": 0, "losses": 0},
            "drivingsim": {"wins": 0, "losses": 0},
            "visualcoinflip": {"wins": 0, "losses": 0},
            "visualvideopoker": {"wins": 0, "losses": 0},
            "visualblackjack": {"wins": 0, "losses": 0},
            "visualslots": {"wins": 0, "losses": 0},
            "visualhighlow": {"wins": 0, "losses": 0},
            "visualhorserace": {"wins": 0, "losses": 0},
            "visualwar": {"wins": 0, "losses": 0},
            "visualbaccarat": {"wins": 0, "losses": 0},
            "visualroulette": {"wins": 0, "losses": 0},
            "visualkeno": {"wins": 0, "losses": 0},
            "visualplinko": {"wins": 0, "losses": 0},
            "visualmines": {"wins": 0, "losses": 0},
            "visualcraps": {"wins": 0, "losses": 0},
            "visualscratch": {"wins": 0, "losses": 0},
            "wavelength": {"wins": 0, "losses": 0},
            "cribbage": {"wins": 0, "losses": 0},
            "ginrummy": {"wins": 0, "losses": 0},
            "risk": {"wins": 0, "losses": 0},
            "liarsdice": {"wins": 0, "losses": 0},
            "battleship": {"wins": 0, "losses": 0},
            "pettourney": {"wins": 0, "losses": 0},
            "horselive": {"wins": 0, "losses": 0},
            "tower": {"wins": 0, "losses": 0},
            "solitaire": {"wins": 0, "losses": 0},
            "puzzle2048": {"wins": 0, "losses": 0},
            "imposter": {"wins": 0, "losses": 0},
            "pokertourney": {"wins": 0, "losses": 0},
            "codenames": {"wins": 0, "losses": 0},
            "gauntlet": {"wins": 0, "losses": 0},
            "wrestling": {"wins": 0, "losses": 0},
            "royale": {"wins": 0, "losses": 0},
            "prophunt": {"wins": 0, "losses": 0},
            "marblerace": {"wins": 0, "losses": 0},
            "crossy": {"wins": 0, "losses": 0},
            "dogbowl": {"wins": 0, "losses": 0},
            "orbital_golf": {"wins": 0, "losses": 0},
            "aimtrainer": {"wins": 0, "losses": 0},
            "apologies": {"wins": 0, "losses": 0},
        }

    def _normalize_game_stats(self, entry: dict) -> dict:
        existing_stats = entry.get("game_stats", {})
        normalized = self._build_default_game_stats()

        if isinstance(existing_stats, dict):
            for game_key in normalized:
                game_entry = existing_stats.get(game_key, {})
                if isinstance(game_entry, dict):
                    normalized[game_key]["wins"] = int(game_entry.get("wins", 0))
                    normalized[game_key]["losses"] = int(game_entry.get("losses", 0))

        entry["game_stats"] = normalized
        return normalized

    @staticmethod
    def _seed_transactions_from_game_stats(raw_game_stats: dict) -> int:
        """Sum wins+losses across all games in the raw (pre-normalised) game_stats dict.

        Used as a one-time backfill when total_gambling_transactions is absent from an
        existing leaderboard entry — e.g. when loading a config file from an older install.
        Quest entries added after this field was introduced won't be reflected, but that
        matches what the audit-log approach would have given too.
        """
        if not isinstance(raw_game_stats, dict):
            return 0
        total = 0
        for game_entry in raw_game_stats.values():
            if isinstance(game_entry, dict):
                total += int(game_entry.get("wins", 0))
                total += int(game_entry.get("losses", 0))
        return total

    def _get_or_create_entry(self, user_id: int) -> dict:
        user_key = str(user_id)
        entry = self._data.get(user_key)
        if not isinstance(entry, dict):
            entry = {
                "heard_messages": 0, "strikes": 0, "social_score": 0,
                "voice_seconds": 0, "currency": 0, "last_daily_claim": 0.0,
                "last_quest_time": 0.0, "last_transfer_time": 0.0, "inventory": {},
                "total_gambling_transactions": 0,
                "penalty_multiplier": 1.0,
                "penalty_expires_at": 0.0,
                "penalty_reason": "",
                "game_stats": self._build_default_game_stats(),
                "rpg": dict(RPG_DEFAULT_STATS),
                "buffs": dict(DEFAULT_BUFFS),
            }
            self._data[user_key] = entry
        else:
            entry["heard_messages"] = int(entry.get("heard_messages", 0))
            entry["strikes"] = int(entry.get("strikes", 0))
            entry["social_score"] = int(entry.get("social_score", 0))
            entry["voice_seconds"] = int(entry.get("voice_seconds", 0))
            entry["currency"] = int(entry.get("currency", 0))
            entry["last_daily_claim"] = float(entry.get("last_daily_claim", 0.0))
            entry["last_quest_time"] = float(entry.get("last_quest_time", 0.0))
            entry["last_transfer_time"] = float(entry.get("last_transfer_time", 0.0))
            # Migrate single dispatch timestamp → per-soldier cooldown dict
            if "dispatch_cooldowns" not in entry or not isinstance(entry.get("dispatch_cooldowns"), dict):
                entry["dispatch_cooldowns"] = {}
            if "last_dispatch_time" in entry:
                del entry["last_dispatch_time"]

            if "total_gambling_transactions" in entry:
                entry["total_gambling_transactions"] = int(entry.get("total_gambling_transactions", 0))
            else:
                # Backfill from existing win/loss tallies — works on any install without
                # requiring the audit log file to be present.
                entry["total_gambling_transactions"] = self._seed_transactions_from_game_stats(
                    entry.get("game_stats", {})
                )
            
            # Make sure older users get an inventory too!
            if "inventory" not in entry:
                entry["inventory"] = {}

            # Backfill timed-penalty fields added in later versions
            entry["penalty_multiplier"] = float(entry.get("penalty_multiplier", 1.0))
            entry["penalty_expires_at"] = float(entry.get("penalty_expires_at", 0.0))
            if "penalty_reason" not in entry:
                entry["penalty_reason"] = ""

            self._normalize_game_stats(entry)

            # Backfill RPG progression sub-dict for older users
            if "rpg" not in entry:
                entry["rpg"] = dict(RPG_DEFAULT_STATS)
            else:
                # Backfill new RPG fields added in later versions
                rpg = entry["rpg"]
                rpg.setdefault("degenerate", 0)
                rpg.setdefault("unspent_stat_points", 0)
                rpg.setdefault("perk_points", 0)
                rpg.setdefault("perks", [])

            # Backfill shop buff state (added with the chaos/PvP shop expansion)
            if "buffs" not in entry or not isinstance(entry.get("buffs"), dict):
                entry["buffs"] = dict(DEFAULT_BUFFS)
            else:
                for key, default in DEFAULT_BUFFS.items():
                    entry["buffs"].setdefault(key, default)

        return entry

    @staticmethod
    def _summarize_game_stats(game_stats: dict) -> dict:
        summary = {}
        total_wins = 0
        total_losses = 0

        for game_key, game_entry in game_stats.items():
            wins = int(game_entry.get("wins", 0))
            losses = int(game_entry.get("losses", 0))
            total = wins + losses
            win_rate = (wins / total * 100.0) if total > 0 else 0.0
            loss_rate = (losses / total * 100.0) if total > 0 else 0.0

            summary[game_key] = {
                "wins": wins,
                "losses": losses,
                "total": total,
                "win_rate": win_rate,
                "loss_rate": loss_rate,
            }
            total_wins += wins
            total_losses += losses

        total_games = total_wins + total_losses
        summary["overall"] = {
            "wins": total_wins,
            "losses": total_losses,
            "total": total_games,
            "win_rate": (total_wins / total_games * 100.0) if total_games > 0 else 0.0,
            "loss_rate": (total_losses / total_games * 100.0) if total_games > 0 else 0.0,
        }
        return summary

    def _invalidate_stats_cache(self, user_id: int) -> None:
        """Mark a user's game-stats summary cache as stale."""
        self._stats_cache_dirty[user_id] = True

    def _get_cached_game_stats_summary(self, user_id: int, game_stats: dict) -> dict:
        """Return a cached game-stats summary, recomputing only when dirty or missing."""
        if not self._stats_cache_dirty.get(user_id, True):
            cached = self._stats_cache.get(user_id)
            if cached is not None:
                return cached
        summary = self._summarize_game_stats(game_stats)
        self._stats_cache[user_id] = summary
        self._stats_cache_dirty[user_id] = False
        return summary

    async def register_heard_message(self, user_id: int) -> dict:
        """Record a server message and award social score after a threshold."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            entry["heard_messages"] += 1

            reward_applied = False
            if entry["heard_messages"] % HEARD_MESSAGES_PER_SOCIAL_SCORE == 0:
                entry["social_score"] += SOCIAL_SCORE_REWARD
                reward_applied = True

            self._save_data()
            return {
                "user_id": user_id,
                "heard_messages": entry["heard_messages"],
                "social_score": entry["social_score"],
                "reward_applied": reward_applied,
                "heard_messages_per_social_score": HEARD_MESSAGES_PER_SOCIAL_SCORE,
                "social_score_reward": SOCIAL_SCORE_REWARD,
            }

    async def register_voice_seconds(self, user_id: int, elapsed_seconds: int) -> dict:
        """Record voice activity time and award social score + 1 buck per minute.

        Returns a dict including ``currency_awarded`` (total Bucks granted by this
        call) and ``currency_before`` / ``currency_after`` so callers can write an
        audit entry with matching balance snapshots.
        """
        seconds_to_add = max(0, int(elapsed_seconds))

        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            previous_voice_seconds = entry["voice_seconds"]
            entry["voice_seconds"] += seconds_to_add

            # --- BOT BUCKS LOGIC (1 per minute) ---
            previous_minutes = previous_voice_seconds // 60
            current_minutes = entry["voice_seconds"] // 60
            minutes_earned = current_minutes - previous_minutes

            currency_before = int(entry["currency"])
            currency_awarded = 0
            if minutes_earned > 0:
                currency_awarded = minutes_earned * VOICE_BUCKS_PER_MINUTE
                entry["currency"] += currency_awarded

            # --- SOCIAL SCORE LOGIC ---
            reward_threshold_seconds = VOICE_MINUTES_PER_SOCIAL_SCORE * 60
            previous_rewards = previous_voice_seconds // reward_threshold_seconds
            current_rewards = entry["voice_seconds"] // reward_threshold_seconds
            rewards_earned = current_rewards - previous_rewards

            if rewards_earned > 0:
                entry["social_score"] += rewards_earned * SOCIAL_SCORE_REWARD

            # --- VOICE RPG XP (1 per 10-minute block) ---
            xp_threshold_seconds = 10 * 60
            previous_xp_intervals = previous_voice_seconds // xp_threshold_seconds
            current_xp_intervals = entry["voice_seconds"] // xp_threshold_seconds
            voice_xp_to_award = max(0, current_xp_intervals - previous_xp_intervals)

            self._save_data()
            return {
                "user_id": user_id,
                "voice_seconds": entry["voice_seconds"],
                "voice_minutes": current_minutes,
                "social_score": entry["social_score"],
                "currency": entry["currency"],
                "currency_before": currency_before,
                "currency_after": int(entry["currency"]),
                "currency_awarded": currency_awarded,
                "minutes_earned": minutes_earned,
                "voice_xp_to_award": voice_xp_to_award,
            }

    async def register_invalid_music_usage(self, user_id: int) -> dict:
        """Record an invalid music-bot usage event and return the updated status."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            entry["strikes"] += 1

            penalty_applied = False
            if entry["strikes"] >= MAX_STRIKES_BEFORE_PENALTY:
                entry["social_score"] -= SOCIAL_SCORE_PENALTY
                entry["strikes"] = 0
                penalty_applied = True

            self._save_data()
            return {
                "user_id": user_id,
                "strikes": entry["strikes"],
                "social_score": entry["social_score"],
                "penalty_applied": penalty_applied,
                "max_strikes": MAX_STRIKES_BEFORE_PENALTY,
                "social_score_penalty": SOCIAL_SCORE_PENALTY,
            }

    async def reset_strikes(self, user_id: int) -> dict:
        """Reset only a user's strike count. Returns updated strikes and social score."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            entry["strikes"] = 0
            self._save_data()
            return {"strikes": 0, "social_score": entry["social_score"]}

    async def reset_social_score(self, user_id: int, social_score: int = 0) -> dict:
        """Reset a user's score progress, strikes, and social score."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            entry["heard_messages"] = 0
            entry["social_score"] = int(social_score)
            entry["strikes"] = 0
            entry["voice_seconds"] = 0
            self._save_data()
            return {
                "user_id": user_id,
                "heard_messages": entry["heard_messages"],
                "strikes": entry["strikes"],
                "social_score": entry["social_score"],
                "voice_seconds": entry["voice_seconds"],
                "voice_minutes": entry["voice_seconds"] // 60,
            }

    async def modify_social_score(self, user_id: int, delta: int) -> dict:
        """Add or subtract from a user's social score. Score can go negative."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            previous = entry["social_score"]
            entry["social_score"] += int(delta)
            self._save_data()
            return {
                "user_id": user_id,
                "previous_score": previous,
                "new_score": entry["social_score"],
                "delta": int(delta),
            }

    async def try_award_generosity_score(self, user_id: int) -> bool:
        """Award +1 social score for generosity (tip/donate), once per calendar day.

        Returns True if the score was awarded, False if already claimed today.
        """
        import datetime
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            last_ts = float(entry.get("last_generosity_score", 0.0))
            now = time.time()
            # Check if the last award was on a different calendar day (local time)
            last_date = datetime.datetime.fromtimestamp(last_ts).date() if last_ts else None
            today = datetime.datetime.fromtimestamp(now).date()
            if last_date == today:
                return False
            entry["last_generosity_score"] = now
            entry["social_score"] += 1
            self._save_data()
            return True

    async def reset_economy_state(self) -> dict:
        """Nuclear wipe of the economy surface of every user entry.

        Preserves: social_score, rpg stats/level/perks/quest progress,
        heard_messages, strikes, voice_seconds. Wipes everything else that
        represents earned or purchased state.

        Called by the !reseteconomy command guarded by ECONOMY_GODS. Idempotent:
        running on an already-empty economy produces zero-delta results.

        Returns a summary dict:
            wallets_reset: int — number of users whose currency was > 0
            total_currency_wiped: int — sum of all wallet balances zeroed
            entries_touched: int — total number of user entries processed
        """
        async with self._lock:
            wallets_reset = 0
            total_currency_wiped = 0
            entries_touched = 0

            for user_key, entry in list(self._data.items()):
                if not isinstance(entry, dict):
                    continue
                entries_touched += 1

                current_currency = int(entry.get("currency", 0) or 0)
                if current_currency > 0:
                    wallets_reset += 1
                    total_currency_wiped += current_currency

                # Wipe economy fields in-place. Preserve social_score, rpg,
                # voice_seconds, heard_messages, strikes — these are activity
                # or progression markers, not currency/economy state.
                entry["currency"] = 0
                entry["last_daily_claim"] = 0.0
                entry["last_quest_time"] = 0.0
                entry["last_transfer_time"] = 0.0
                entry["dispatch_cooldowns"] = {}
                entry["inventory"] = {}
                entry["total_gambling_transactions"] = 0
                entry["penalty_multiplier"] = 1.0
                entry["penalty_expires_at"] = 0.0
                entry["penalty_reason"] = ""
                entry["game_stats"] = self._build_default_game_stats()

            # Invalidate every stats cache so subsequent reads reflect the wipe.
            self._stats_cache.clear()
            self._stats_cache_dirty.clear()
            self._save_data()

            return {
                "wallets_reset": wallets_reset,
                "total_currency_wiped": total_currency_wiped,
                "entries_touched": entries_touched,
            }

    async def modify_currency(self, user_id: int, amount: int, allow_negative: bool = False) -> dict:
        """Safely add or subtract currency. Use negative amounts to subtract.

        ``allow_negative`` (aka *allow overdraft*) permits the balance to go
        below zero.  Used by gambling game deductions where the bet was already
        validated at command time but the balance could change before settlement.
        """
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            previous_balance = entry["currency"]
            
            # Prevent subtraction if they don't have enough money
            if amount < 0 and not allow_negative and entry["currency"] < abs(amount):
                return {"success": False, "reason": "Insufficient funds."}
                
            entry["currency"] += amount
            self._save_data()
            
            return {
                "success": True, 
                "amount_changed": amount,
                "previous_balance": previous_balance,
                "new_balance": entry["currency"],
            }
    async def set_currency(self, user_id: int, amount: int) -> dict:
        """Force a user's balance to an exact number."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            previous_balance = entry["currency"]
            
            # Prevent negative balances
            entry["currency"] = max(0, int(amount))
            self._save_data()
            
            return {
                "success": True,
                "previous_balance": previous_balance,
                "new_balance": entry["currency"],
            }    

    async def transfer_currency(self, from_user_id: int, to_user_id: int, amount: int) -> dict:
        """Transfer currency from one user to another, with cooldown check."""
        if amount <= 0:
            return {"success": False, "reason": "Transfer amount must be positive."}
        if from_user_id == to_user_id:
            return {"success": False, "reason": "Cannot transfer to yourself."}

        async with self._lock:
            from_entry = self._get_or_create_entry(from_user_id)
            to_entry = self._get_or_create_entry(to_user_id)

            # Check balance
            if from_entry["currency"] < amount:
                return {"success": False, "reason": "Insufficient funds."}

            # Check cooldown
            now = time.time()
            if now - from_entry["last_transfer_time"] < TRANSFER_COOLDOWN_SECONDS:
                remaining = int(TRANSFER_COOLDOWN_SECONDS - (now - from_entry["last_transfer_time"]))
                return {"success": False, "reason": "Transfer on cooldown.", "remaining_seconds": remaining}

            # Perform transfer
            from_entry["currency"] -= amount
            to_entry["currency"] += amount
            from_entry["last_transfer_time"] = now

            self._save_data()

            return {
                "success": True,
                "from_user_id": from_user_id,
                "to_user_id": to_user_id,
                "amount": amount,
                "from_balance": from_entry["currency"],
                "to_balance": to_entry["currency"],
            }

    async def get_user_stats(self, user_id: int) -> dict:
        """Fetch a single user's score, Bot Bucks, and inventory."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            game_stats = self._normalize_game_stats(entry)
            return {
                "social_score": entry["social_score"],
                "currency": entry["currency"],
                "heard_messages": entry["heard_messages"],
                "voice_minutes": entry["voice_seconds"] // 60,
                "inventory": entry["inventory"],
                "total_gambling_transactions": entry["total_gambling_transactions"],
                "game_stats": self._get_cached_game_stats_summary(user_id, game_stats),
            }

    async def increment_gambling_transactions(self, user_id: int, amount: int = 1) -> dict:
        """Persist a running total of gambling transactions per user."""
        increment_by = max(0, int(amount))
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            entry["total_gambling_transactions"] += increment_by
            self._save_data()
            return {
                "user_id": user_id,
                "incremented_by": increment_by,
                "total_gambling_transactions": entry["total_gambling_transactions"],
            }
        
    async def modify_inventory(self, user_id: int, item_id: str, amount: int) -> dict:
        """Safely add or remove an item from a user's inventory."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            current_amount = entry["inventory"].get(item_id, 0)
            
            if amount < 0 and current_amount < abs(amount):
                return {"success": False, "reason": "Insufficient inventory."}
                
            entry["inventory"][item_id] = current_amount + amount
            
            # Clean up empty item slots so the database stays tidy
            if entry["inventory"][item_id] <= 0:
                del entry["inventory"][item_id]
                
            self._save_data()
            return {"success": True, "new_amount": entry["inventory"].get(item_id, 0)}
        
    async def gamble_currency(self, user_id: int, amount: int, winnings_multiplier: float = 1.0,
                              payout_rate: float | None = None) -> dict:
        """Handles a 50/50 gamble. Returns dict with success status and new balance.

        *payout_rate* overrides the global ``GAMBLE_WIN_PAYOUT`` when supplied
        (used by the anti-farm cooldown system).
        """
        if amount <= 0:
            return {"success": False, "reason": "You must bet a positive amount!"}

        effective_payout = payout_rate if payout_rate is not None else GAMBLE_WIN_PAYOUT

        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            previous_balance = entry["currency"]

            if entry["currency"] < amount:
                return {"success": False, "reason": "Insufficient funds."}

            # 50/50 Coin Flip
            won = self._rng.choice([True, False])
            winnings = max(0, int(amount * (effective_payout - 1.0) * max(0.0, float(winnings_multiplier)))) if won else 0

            if won:
                entry["currency"] += winnings
            else:
                entry["currency"] -= amount

            game_stats = self._normalize_game_stats(entry)
            if won:
                game_stats["gamble"]["wins"] += 1
            else:
                game_stats["gamble"]["losses"] += 1

            self._invalidate_stats_cache(user_id)
            self._save_data()
            return {
                "success": True,
                "won": won,
                "amount_gambled": amount,
                "payout": winnings + amount if won else 0,
                "amount_delta": winnings if won else -amount,
                "previous_balance": previous_balance,
                "new_balance": entry["currency"],
            }

    async def record_game_result(self, user_id: int, game_key: str, won: bool) -> dict:
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            game_stats = self._normalize_game_stats(entry)

            if game_key not in game_stats:
                return {"success": False, "reason": f"Unknown game type: {game_key}"}

            key = "wins" if won else "losses"
            game_stats[game_key][key] += 1
            self._invalidate_stats_cache(user_id)
            self._save_data()

            return {
                "success": True,
                "game_name": game_key,
                "wins": game_stats[game_key]["wins"],
                "losses": game_stats[game_key]["losses"],
            }
        
    async def do_quest(self, user_id: int, winnings_multiplier: float = 1.0) -> dict:
        """Handles the 30-minute RPG quest logic."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            now = time.time()
            last_quest = entry.get("last_quest_time", 0.0)
            previous_balance = entry["currency"]

            # Check if 30 minutes have passed
            if now - last_quest < QUEST_COOLDOWN_SECONDS:
                return {
                    "success": False,
                    "on_cooldown": True,
                    "remaining_seconds": QUEST_COOLDOWN_SECONDS - (now - last_quest),
                    "previous_balance": previous_balance,
                    "new_balance": previous_balance,
                }

            # Update their quest timer immediately
            entry["last_quest_time"] = now

            # 80% chance to succeed, 20% chance to fail
            is_success = self._rng.random() < QUEST_SUCCESS_CHANCE
            base_reward = self._rng.randint(QUEST_REWARD_MIN, QUEST_REWARD_MAX) if is_success else 0
            effective_reward = max(0, int(base_reward * max(0.0, float(winnings_multiplier)))) if is_success else 0

            if is_success:
                entry["currency"] += effective_reward

            self._save_data()

            return {
                "success": True,
                "on_cooldown": False,
                "quest_success": is_success,
                "reward": effective_reward,
                "base_reward": base_reward,
                "previous_balance": previous_balance,
                "new_balance": entry["currency"]
            }

    async def check_and_set_quest_cooldown(self, user_id: int, cooldown_reduction: float = 0.0) -> dict:
        """Check and set the 45-minute cooldown for the random CYOA quest command."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            now = time.time()
            last_quest = entry.get("last_quest_time", 0.0)
            effective_cd = CYOA_QUEST_COOLDOWN_SECONDS * (1.0 - cooldown_reduction)

            if now - last_quest < effective_cd:
                return {
                    "on_cooldown": True,
                    "remaining_seconds": effective_cd - (now - last_quest),
                }

            entry["last_quest_time"] = now
            self._save_data()
            return {"on_cooldown": False}

    async def reset_quest_cooldown(self, user_id: int) -> None:
        """Reset the CYOA quest cooldown so the user can try again immediately."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            entry["last_quest_time"] = 0.0
            self._save_data()

    async def reset_transfer_cooldown(self, user_id: int) -> None:
        """Reset the transfer cooldown so the user can transfer immediately."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            entry["last_transfer_time"] = 0.0
            self._save_data()

    async def reset_daily_cooldown(self, user_id: int) -> None:
        """Reset the daily claim so the user can claim again immediately."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            entry["last_daily_claim"] = 0.0
            self._save_data()

    async def reset_dispatch_cooldowns(self, user_id: int) -> None:
        """Reset all dispatch (crew) soldier cooldowns for the user."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            if isinstance(entry.get("dispatch_cooldowns"), dict):
                for key in entry["dispatch_cooldowns"]:
                    entry["dispatch_cooldowns"][key] = 0.0
            self._save_data()

    async def reset_cooldown(self, user_id: int, cooldown_key: str) -> dict:
        """Reset a single cooldown for one user (daily/quest/transfer/dispatch)."""
        field_map = {
            "quest": "last_quest_time",
            "rpgquest": "last_quest_time",
            "transfer": "last_transfer_time",
            "daily": "last_daily_claim",
        }
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            if cooldown_key == "dispatch":
                if isinstance(entry.get("dispatch_cooldowns"), dict):
                    for key in entry["dispatch_cooldowns"]:
                        entry["dispatch_cooldowns"][key] = 0.0
                self._save_data()
                return {"success": True, "kind": "dispatch"}
            field = field_map.get(cooldown_key)
            if not field:
                return {"success": False, "reason": "unknown_cooldown"}
            entry[field] = 0.0
            self._save_data()
            return {"success": True, "kind": cooldown_key}

    async def reset_all_cooldowns_for_key(self, cooldown_key: str) -> int:
        """Reset a specific cooldown for ALL users. Returns count of users affected."""
        field_map = {
            "quest": "last_quest_time",
            "rpgquest": "last_quest_time",
            "transfer": "last_transfer_time",
            "daily": "last_daily_claim",
        }
        field = field_map.get(cooldown_key)
        count = 0
        async with self._lock:
            if cooldown_key in ("dispatch",):
                for uid, entry in self.data.items():
                    if uid == "__schema_version__":
                        continue
                    if isinstance(entry.get("dispatch_cooldowns"), dict):
                        had_cd = any(v > 0 for v in entry["dispatch_cooldowns"].values())
                        if had_cd:
                            for key in entry["dispatch_cooldowns"]:
                                entry["dispatch_cooldowns"][key] = 0.0
                            count += 1
            elif field:
                for uid, entry in self.data.items():
                    if uid == "__schema_version__":
                        continue
                    if entry.get(field, 0.0) > 0:
                        entry[field] = 0.0
                        count += 1
            self._save_data()
        return count

    async def claim_daily(self, user_id: int, luck_multiplier: float = 1.0) -> dict:
        """Handles the fixed-time daily reward logic.

        luck_multiplier: RPG Luck bonus applied to the base reward (fetch before calling).
        """
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            now = time.time()
            last_claim = entry.get("last_daily_claim", 0.0)
            current_window_start, next_reset = self._get_daily_claim_window(now)

            # A user may claim once per reset window.
            if last_claim < current_window_start:
                tier = get_social_tier(entry["social_score"])
                tier_bonus = tier["daily_bonus"]
                base_with_tier = DAILY_REWARD_AMOUNT + tier_bonus
                bonus_reward = max(base_with_tier, int(base_with_tier * luck_multiplier))
                entry["currency"] += bonus_reward
                entry["last_daily_claim"] = now
                self._save_data()

                return {
                    "success": True,
                    "reward": bonus_reward,
                    "base_reward": DAILY_REWARD_AMOUNT,
                    "tier_bonus": tier_bonus,
                    "tier_name": tier["name"],
                    "luck_bonus": bonus_reward - base_with_tier,
                    "new_balance": entry["currency"],
                }

            remaining = max(0.0, next_reset - now)
            return {
                "success": False,
                "remaining_seconds": remaining,
            }

    async def get_daily_status(self, user_id: int) -> dict:
        """Read-only daily-claim status (no mutation/payout).

        Returns whether the reward is claimable now and, if not, how many
        seconds remain until the next reset window.
        """
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            now = time.time()
            last_claim = entry.get("last_daily_claim", 0.0)
            window_start, next_reset = self._get_daily_claim_window(now)
            claimable = last_claim < window_start
            return {
                "claimable": claimable,
                "remaining_seconds": 0.0 if claimable else max(0.0, next_reset - now),
                "next_reset": next_reset,
            }

    async def get_winnings_multiplier(self, user_id: int) -> tuple[float, list[dict]]:
        """Return the effective winnings multiplier and a list of active penalty descriptors for a user.

        The effective multiplier is the minimum across all active penalty sources (negative social
        score and any active timed penalty), then multiplied up by any active buff (luck_charm).
        A pending ☠️ curse (from the shop) takes priority and zeros the multiplier; the curse is
        consumed in that call. 1.0 means no penalty/buff.
        """
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            now = time.time()
            penalties: list[dict] = []
            effective = 1.0

            if entry["social_score"] < 0:
                effective = min(effective, NEGATIVE_SCORE_WINNINGS_MULTIPLIER)
                penalties.append({
                    "type": "negative_social_score",
                    "multiplier": NEGATIVE_SCORE_WINNINGS_MULTIPLIER,
                    "social_score": entry["social_score"],
                })

            if entry["penalty_expires_at"] > now:
                effective = min(effective, entry["penalty_multiplier"])
                remaining = int(entry["penalty_expires_at"] - now)
                reason = entry.get("penalty_reason", "rapid_spam")
                penalties.append({
                    "type": reason,
                    "multiplier": entry["penalty_multiplier"],
                    "expires_at": entry["penalty_expires_at"],
                    "remaining_seconds": remaining,
                })

            buffs = entry.setdefault("buffs", dict(DEFAULT_BUFFS))
            # Curse: voids the next win and is consumed here.
            if buffs.get("curse_expires_at", 0.0) > now:
                buffs["curse_expires_at"] = 0.0
                penalties.append({"type": "curse_applied", "multiplier": 0.0})
                self._save_data()
                return 0.0, penalties

            # Luck charm: multiplicative bonus while active (not consumed).
            if buffs.get("luck_charm_expires_at", 0.0) > now:
                effective = effective * SHOP_LUCK_CHARM_MULTIPLIER
                penalties.append({
                    "type": "luck_charm",
                    "multiplier": SHOP_LUCK_CHARM_MULTIPLIER,
                    "remaining_seconds": int(buffs["luck_charm_expires_at"] - now),
                })

            # Vice luck: small stacking bonus from casino drinks/drugs (not consumed).
            if buffs.get("vice_luck_expires_at", 0.0) > now:
                vm = float(buffs.get("vice_luck_mult", 1.0))
                if vm > 1.0:
                    effective = effective * vm
                    penalties.append({
                        "type": "vice_luck",
                        "multiplier": vm,
                        "remaining_seconds": int(buffs["vice_luck_expires_at"] - now),
                    })

            return effective, penalties

    # ------------------------------------------------------------------
    # Shop buff helpers
    # ------------------------------------------------------------------

    async def get_buffs(self, user_id: int) -> dict:
        """Return a snapshot copy of the user's shop buff state."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            return dict(entry.get("buffs", DEFAULT_BUFFS))

    async def set_buff(self, user_id: int, **fields) -> dict:
        """Atomically update one or more buff fields. Returns the new buff dict."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            buffs = entry.setdefault("buffs", dict(DEFAULT_BUFFS))
            buffs.update(fields)
            self._save_data()
            return dict(buffs)

    async def consume_immunity(self, user_id: int) -> bool:
        """If the user has active immunity, consume it and return True."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            buffs = entry.setdefault("buffs", dict(DEFAULT_BUFFS))
            if buffs.get("immunity_expires_at", 0.0) > time.time():
                buffs["immunity_expires_at"] = 0.0
                self._save_data()
                return True
            return False

    async def consume_inventory_item(self, user_id: int, item_id: str) -> bool:
        """Decrement a single instance of ``item_id`` from inventory. Returns True on success."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            inventory = entry.setdefault("inventory", {})
            count = int(inventory.get(item_id, 0))
            if count <= 0:
                return False
            new_count = count - 1
            if new_count <= 0:
                inventory.pop(item_id, None)
            else:
                inventory[item_id] = new_count
            self._save_data()
            return True

    async def set_timed_winnings_penalty(
        self, user_id: int, multiplier: float, duration_seconds: int,
        *, reason: str = "rapid_spam",
    ) -> dict:
        """Apply a timed winnings-reduction penalty to a user.

        If a harsher (lower-multiplier) penalty is already active **and** has more
        remaining time, the new penalty is silently ignored so that a mild penalty
        cannot overwrite a harsh one mid-timer.  Otherwise the new values are written.
        """
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            now = time.time()
            new_expires = now + max(1, int(duration_seconds))
            clamped = max(0.0, min(1.0, float(multiplier)))

            # Keep the harsher penalty if it still has time left
            existing_active = entry["penalty_expires_at"] > now
            if existing_active and entry["penalty_multiplier"] < clamped:
                # Existing penalty is harsher — don't overwrite
                return {
                    "user_id": user_id,
                    "penalty_multiplier": entry["penalty_multiplier"],
                    "penalty_expires_at": entry["penalty_expires_at"],
                    "duration_seconds": int(entry["penalty_expires_at"] - now),
                    "reason": entry.get("penalty_reason", "rapid_spam"),
                    "kept_existing": True,
                }

            entry["penalty_multiplier"] = clamped
            entry["penalty_expires_at"] = new_expires
            entry["penalty_reason"] = reason
            self._save_data()
            return {
                "user_id": user_id,
                "penalty_multiplier": clamped,
                "penalty_expires_at": new_expires,
                "duration_seconds": duration_seconds,
                "reason": reason,
                "kept_existing": False,
            }

    async def clear_timed_winnings_penalty(self, user_id: int) -> dict:
        """Clear any active timed winnings penalty for a user.

        Returns whether a penalty was active before clearing, along with the
        prior multiplier / reason for reporting.
        """
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            now = time.time()
            was_active = entry["penalty_expires_at"] > now
            prior = {
                "was_active": was_active,
                "multiplier": entry["penalty_multiplier"],
                "reason": entry.get("penalty_reason", ""),
                "remaining_seconds": max(0, int(entry["penalty_expires_at"] - now)),
            }
            entry["penalty_multiplier"] = 1.0
            entry["penalty_expires_at"] = 0.0
            entry["penalty_reason"] = ""
            self._save_data()
            return prior

    async def get_all_active_penalties(self) -> list[dict]:
        """Return every user who currently has at least one active winnings penalty."""
        async with self._lock:
            now = time.time()
            result = []
            for user_key, value in self._data.items():
                if not isinstance(value, dict):
                    continue
                try:
                    user_id = int(user_key)
                except (TypeError, ValueError):
                    continue

                entry = self._get_or_create_entry(user_id)
                penalties: list[dict] = []

                if entry["social_score"] < 0:
                    penalties.append({
                        "type": "negative_social_score",
                        "multiplier": NEGATIVE_SCORE_WINNINGS_MULTIPLIER,
                        "social_score": entry["social_score"],
                    })

                if entry["penalty_expires_at"] > now:
                    remaining = int(entry["penalty_expires_at"] - now)
                    penalties.append({
                        "type": "rapid_spam",
                        "multiplier": entry["penalty_multiplier"],
                        "remaining_seconds": remaining,
                    })

                if penalties:
                    effective = min(p["multiplier"] for p in penalties)
                    result.append({
                        "user_id": user_id,
                        "penalties": penalties,
                        "effective_multiplier": effective,
                        "social_score": entry["social_score"],
                    })
            return result

    async def get_social_score_leaderboard(self, limit: int = 10, sort_by: str = "social_score") -> list[dict]:
        """Return users ordered by social score or currency, highest first."""
        async with self._lock:
            entries = []
            for user_key, value in self._data.items():
                if not isinstance(value, dict):
                    continue

                try:
                    user_id = int(user_key)
                except (TypeError, ValueError):
                    continue

                entry = self._get_or_create_entry(user_id)
                entries.append(
                    {
                        "user_id": user_id,
                        "social_score": entry["social_score"],
                        "currency": entry["currency"],
                        "heard_messages": entry["heard_messages"],
                        "voice_seconds": entry["voice_seconds"],
                        "strikes": entry["strikes"],
                    }
                )

            if sort_by == "currency":
                entries.sort(key=lambda item: (-item["currency"], item["user_id"]))
            else:
                entries.sort(
                    key=lambda item: (
                        -item["social_score"],
                        -item["heard_messages"],
                        -item["voice_seconds"],
                        item["user_id"],
                    )
                )
            return entries[: max(1, int(limit))]

    # ---------------------------------------------------------
    # RPG PROGRESSION
    # ---------------------------------------------------------

    async def get_rpg_stats(self, user_id: int) -> dict:
        """Return a copy of the user's RPG stats dict."""
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            return dict(entry["rpg"])

    async def award_rpg_xp(self, user_id: int, xp_gained: int) -> dict:
        """Add XP to user, handle leveling.  Returns a summary dict.

        The returned dict contains:
            leveled_up (bool), levels_gained (int), new_level (int),
            xp (int), xp_to_next (int), unspent_stat_points (int),
            perk_points (int), and the full rpg stats dict.

        On level-up, stat points are banked for manual allocation via the
        skill tree instead of being auto-assigned.
        Handles multi-level-ups when XP exceeds multiple thresholds.
        """
        from utils.rpg_stats import STAT_POINT_PER_LEVEL, perk_point_earned_at

        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            rpg = entry["rpg"]
            rpg["xp"] = rpg.get("xp", 0) + max(0, int(xp_gained))

            leveled_up = False
            levels_gained = 0

            while rpg["xp"] >= rpg["level"] * 100:
                xp_needed = rpg["level"] * 100
                rpg["xp"] -= xp_needed
                rpg["level"] += 1
                levels_gained += 1
                leveled_up = True
                # Bank stat points for manual allocation via !skilltree
                rpg["unspent_stat_points"] = rpg.get("unspent_stat_points", 0) + STAT_POINT_PER_LEVEL
                # Award a perk point every PERK_EVERY_N_LEVELS levels
                if perk_point_earned_at(rpg["level"]):
                    rpg["perk_points"] = rpg.get("perk_points", 0) + 1

            self._save_data()
            return {
                "leveled_up": leveled_up,
                "levels_gained": levels_gained,
                "new_level": rpg["level"],
                "xp": rpg["xp"],
                "xp_to_next": rpg["level"] * 100,
                "unspent_stat_points": rpg.get("unspent_stat_points", 0),
                "perk_points": rpg.get("perk_points", 0),
                "rpg": dict(rpg),
                # Kept for backward compatibility — stats are now manually allocated via !skilltree
                "stat_increased": None,
                "stats_increased": [],
            }

    async def modify_rpg_stat(self, user_id: int, stat: str, amount: int) -> dict:
        """Permanently add *amount* to a user's RPG stat (can be negative).

        Returns ``{"stat": stat, "new_value": int}``.
        Raises ValueError for unknown stat names.
        """
        if stat not in RPG_STAT_NAMES:
            raise ValueError(f"Invalid RPG stat: {stat!r}. Must be one of {RPG_STAT_NAMES}")
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            rpg = entry["rpg"]
            rpg[stat] = max(0, rpg.get(stat, 5) + amount)
            self._save_data()
            return {"stat": stat, "new_value": rpg[stat]}

    async def spend_stat_point(self, user_id: int, stat: str) -> dict:
        """Spend one banked stat point on the given stat.

        Returns ``{"success": bool, "stat": stat, "new_value": int,
                   "remaining_points": int}`` or ``{"success": False, "reason": str}``.
        """
        if stat not in RPG_STAT_NAMES:
            return {"success": False, "reason": f"Unknown stat `{stat}`."}
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            rpg = entry["rpg"]
            if rpg.get("unspent_stat_points", 0) <= 0:
                return {"success": False, "reason": "You have no unspent stat points."}
            rpg["unspent_stat_points"] -= 1
            default = 0 if stat == "degenerate" else 5
            rpg[stat] = rpg.get(stat, default) + 1
            self._save_data()
            return {
                "success": True,
                "stat": stat,
                "new_value": rpg[stat],
                "remaining_points": rpg["unspent_stat_points"],
            }

    async def unlock_perk(self, user_id: int, perk_id: str) -> dict:
        """Spend one perk point and permanently add perk_id to the user's perk list.

        Returns ``{"success": bool, "perks": list[str]}`` or
        ``{"success": False, "reason": str}``.
        """
        from utils.rpg_stats import PERK_CATALOG
        if perk_id not in PERK_CATALOG:
            return {"success": False, "reason": f"Unknown perk `{perk_id}`."}
        async with self._lock:
            entry = self._get_or_create_entry(user_id)
            rpg = entry["rpg"]
            if rpg.get("perk_points", 0) <= 0:
                return {"success": False, "reason": "You have no perk points to spend."}
            if perk_id in rpg.get("perks", []):
                return {"success": False, "reason": "You already own that perk."}
            rpg["perk_points"] -= 1
            rpg.setdefault("perks", []).append(perk_id)
            self._save_data()
            return {"success": True, "perks": list(rpg["perks"])}
