import asyncio
import datetime
import json
import logging
import os
import platform
import random
import re

from utils.rng import create_rng
import socket
import time

logger = logging.getLogger(__name__)

import discord
from discord import app_commands
from discord.ext import commands

from cogs.lottery import DRAW_TIME_DISPLAY as _DRAW_TIME_DISPLAY
from utils.constants import VIEW_TIMEOUT_MEDIUM
from utils.GamblingAudit import GamblingAudit
from utils.llm import generate_text as ollama_generate_text, check_model_loaded, check_ollama_health
from utils.GameMgmt import KNOWN_GAMES, GameMgmt
from utils.achievements import AchievementManager, ACHIEVEMENTS, ACHIEVEMENT_MAP, build_achievement_stats
from utils.steam_links import SteamLinks
from utils.steam_api import SteamAPI, SteamAPIError, SteamNotConfigured, SteamNotFound
from utils.embed_helpers import safe_add_fields, safe_description, _truncate, _FIELD_VALUE_MAX, build_status_embed
from utils.interaction_helpers import safe_edit_interaction_message, safe_send_interaction_message
from utils.ServerLeaderboard import (
    ACTIVITY_DAILY_CAP,
    ACTIVITY_PAYOUT_PER_TICK,
    ACTIVITY_TICK_MINUTES,
    ACTIVITY_VOICE_MULTIPLIER,
    DEFAULT_BUFFS,
    SHOP_ACTIVITY_EXTEND_BONUS_PER_USE,
    SHOP_BOUNTY_DURATION,
    SHOP_CURSE_DURATION,
    SHOP_CURSE_LOSS_CAP,
    SHOP_ECHO_DURATION,
    SHOP_FLAIR_DURATION,
    SHOP_HEIST_FAIL_SOCIAL_LOSS,
    SHOP_HEIST_MAX_PCT,
    SHOP_HEIST_MIN_PCT,
    SHOP_HEIST_SUCCESS_CHANCE,
    SHOP_IMMUNITY_DURATION,
    SHOP_LOAN_DEFAULT_SOCIAL_PCT,
    SHOP_LOAN_LOCK_SECONDS,
    SHOP_LOAN_MAX_PRINCIPAL,
    SHOP_LOAN_REPAY_MULTIPLIER,
    SHOP_LOAN_TERM_SECONDS,
    SHOP_LOTTO_BOOST_MULTIPLIER,
    SHOP_LUCK_CHARM_DURATION,
    SHOP_LUCK_CHARM_MULTIPLIER,
    SHOP_PACT_DURATION,
    SHOP_ROUND_ACTIVITY_WINDOW_SECONDS,
    SHOP_ROUND_MAX_RECIPIENTS,
    SHOP_ROUND_PAYOUT_PER_USER,
    SHOP_TRIGGER_DURATION,
    DAILY_REWARD_AMOUNT,
    DAILY_RESET_HOUR,
    MAX_STRIKES_BEFORE_PENALTY,
    SOCIAL_TIERS,
    get_social_tier,
    DAILY_RESET_MINUTE,
    HEARD_MESSAGES_PER_SOCIAL_SCORE,
    QUEST_COOLDOWN_SECONDS,
    QUEST_REWARD_MAX,
    QUEST_REWARD_MIN,
    QUEST_SUCCESS_CHANCE,
    SOCIAL_SCORE_PENALTY,
    SOCIAL_SCORE_REWARD,
    ServerLeaderboard,
    TRIVIA_EASY_REWARD_AMOUNT,
    TRIVIA_HARD_REWARD_AMOUNT,
    TRIVIA_LOSS_PENALTY_AMOUNT,
    TRIVIA_MEDIUM_REWARD_AMOUNT,
    TRIVIA_STREAK_5_BONUS,
    TRIVIA_STREAK_10_BONUS,
    TRIVIA_TIMEOUT_SECONDS,
    TRIVIA_STEAL_WINDOW_SECONDS,
    VOICE_BUCKS_PER_MINUTE,
    VOICE_MINUTES_PER_SOCIAL_SCORE,
    TRANSFER_COOLDOWN_SECONDS,
    CRAPS_PAYOUT_OVER_UNDER,
    CRAPS_PAYOUT_EXACT,
    SLOTS_SYMBOLS,
    SLOTS_JACKPOT_MULTIPLIER,
    SLOTS_TWO_MATCH_MULTIPLIER,
    SLOTS_FREE_SPIN_COUNT,
    HIGHLOW_PAYOUT,
    HIGHLOW_DECK_SIZE,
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
    NEGATIVE_SCORE_WINNINGS_MULTIPLIER,
    RAPID_SPAM_PENALTY_MULTIPLIER,
    RAPID_SPAM_PENALTY_DURATION_SECONDS,
    RAPID_SPAM_COOLDOWN_WINDOW_SECONDS,
    RAPID_SPAM_COOLDOWN_THRESHOLD,
    CMD_FLOOD_PENALTY_MULTIPLIER,
    CMD_FLOOD_PENALTY_DURATION_SECONDS,
    CMD_FLOOD_WINDOW_SECONDS,
    CMD_FLOOD_THRESHOLD,
    CMD_FLOOD_THROTTLE_SECONDS,
    CMD_FLOOD_SOCIAL_PENALTY,
    KENO_MAX_PICKS,
    KENO_BOARD_SIZE,
    KENO_DRAW_COUNT,
    VIDEOPOKER_PAYTABLE,
    VIDEOPOKER_HAND_DISPLAY,
    MINES_GRID_SIZE,
    MINES_DEFAULT_COUNT,
    MINES_HOUSE_EDGE,
    BACCARAT_PAYOUT_TIE,
    SCRATCH_PAYTABLE,
    SCRATCH_TIERS,
    SCRATCH_BINGO_PAYOUTS,
    XTREME_HOLDEM_BLIND_PAYTABLE,
    BACCARAT_PAYOUT_PLAYER,
    BACCARAT_PAYOUT_BANKER,
    PAIGOW_COMMISSION,
    HANGMAN_DIFFICULTIES,
    HANGMAN_HOUSE_EDGE,
    PLINKO_ROWS,
    SICBO_PAYOUT_BIG_SMALL,
    SICBO_PAYOUT_ANY_TRIPLE,
    SICBO_PAYOUT_SPECIFIC_TRIPLE,
    WHEEL_SEGMENTS,
    HORSE_EXACTA_PAYOUT_MULT,
    HORSE_TRIFECTA_PAYOUT_MULT,
    ROULETTE_SPLIT_PAYOUT,
    ROULETTE_STREET_PAYOUT,
    ROULETTE_CORNER_PAYOUT,
    ROULETTE_COLUMN_PAYOUT,
)
from utils.constants import (
    BANK_INTEREST_RATE,
    BANK_INTEREST_CAP,
    BANK_WITHDRAWAL_COOLDOWN,
    BOND_TYPES,
    BOND_EARLY_WITHDRAWAL_PENALTY,
    BOND_MAX_ACTIVE_PER_USER,
    UPDATE_REBOOT_EXIT_CODE,
    LOTTERY_DIGITS,
    LOTTERY_MAX_TICKETS_PER_DRAW,
)

SHOP_ITEMS = {
    "flex": {
        "name": "💎 The VIP Role",
        "cost": 1000000,
        "desc": "Gain the exclusive 'Bot VIP' role.",
    },
    "rename": {
        "name": "🏷️ 1-Day Rename Token",
        "cost": 250000,
        "desc": "Force someone's nickname for 24 hours. Changing it early = -15 social score.\n*Format: !use rename @user NewName*",
    },
    "rename_5day": {
        "name": "🏷️ 5-Day Rename Token",
        "cost": 750000,
        "desc": "Force someone's nickname for 5 days. Changing it early = -15 social score.\n*Format: !use rename_5day @user NewName*",
    },
    "timeout": {
        "name": "🛑 Timeout Ticket",
        "cost": 50000,
        "desc": "Mute a user of your choice for 60 seconds. \n*Format: !use timeout @user*",
    },
    "anon_msg": {
        "name": "📨 Anonymous Message",
        "cost": 1000000,
        "desc": "Send a mystery message to this channel as the bot — no one knows it was you.\n*Format: !use anon_msg Your message here*",
    },
    # --- Tier 1 Crew (1,500 Bucks) ---
    "merc": {
        "name": "⚔️ Mercenary",
        "cost": 1500,
        "desc": "Combat specialist. High success rate on assault missions.",
        "tier": 1, "power": 55, "stealth": 20, "tech": 15, "luck": 20,
        "cooldown": 3600,
    },
    "hacker": {
        "name": "💻 Hacker",
        "cost": 1500,
        "desc": "Tech specialist. Bypasses digital security with ease.",
        "tier": 1, "power": 15, "stealth": 20, "tech": 55, "luck": 20,
        "cooldown": 3600,
    },
    "thief": {
        "name": "🥷 Thief",
        "cost": 1500,
        "desc": "Stealth specialist. Gets in and out unseen.",
        "tier": 1, "power": 20, "stealth": 55, "tech": 15, "luck": 20,
        "cooldown": 3600,
    },
    # --- Tier 2 Crew (5,000–6,000 Bucks) ---
    "sniper": {
        "name": "🎯 Sniper",
        "cost": 6000,
        "desc": "Precision eliminator. Lethal at range, invisible in shadows. Good at combat & stealth.",
        "tier": 2, "power": 70, "stealth": 60, "tech": 25, "luck": 35,
        "cooldown": 7200,
    },
    "engineer": {
        "name": "🔧 Combat Engineer",
        "cost": 5500,
        "desc": "Field technician. Handles explosives, fortifications, and heavy resistance.",
        "tier": 2, "power": 60, "stealth": 25, "tech": 70, "luck": 30,
        "cooldown": 7200,
    },
    "con_artist": {
        "name": "🎭 Con Artist",
        "cost": 5000,
        "desc": "Social engineering expert. Slips through security with charm and misdirection.",
        "tier": 2, "power": 20, "stealth": 65, "tech": 60, "luck": 45,
        "cooldown": 7200,
    },
    # --- Tier 3 Crew (20,000–40,000 Bucks) ---
    "assassin": {
        "name": "🗡️ Assassin",
        "cost": 20000,
        "desc": "Elite contractor. Thrives in the most lethal and high-stakes operations.",
        "tier": 3, "power": 85, "stealth": 80, "tech": 35, "luck": 55,
        "cooldown": 14400,
    },
    "ghost": {
        "name": "👻 Ghost",
        "cost": 28000,
        "desc": "Untraceable phantom. No alarm, no trace, no witnesses. Master of stealth.",
        "tier": 3, "power": 45, "stealth": 95, "tech": 60, "luck": 65,
        "cooldown": 14400,
    },
    "mastermind": {
        "name": "🧠 Mastermind",
        "cost": 40000,
        "desc": "The best in the business. Adapts to any mission type with elite efficiency.",
        "tier": 3, "power": 80, "stealth": 80, "tech": 85, "luck": 75,
        "cooldown": 18000,
    },
    # --- Pet Eggs ---
    "pet_egg_common": {
        "name": "🥚 Common Pet Egg",
        "cost": 10000,
        "desc": "Hatches a random common pet. Use `!hatchegg common` after buying.",
    },
    "pet_egg_uncommon": {
        "name": "🥚 Uncommon Pet Egg",
        "cost": 50000,
        "desc": "Hatches a random uncommon pet. Use `!hatchegg uncommon` after buying.",
    },
    "pet_egg_rare": {
        "name": "🥚 Rare Pet Egg",
        "cost": 200000,
        "desc": "Guaranteed rare pet. Use `!hatchegg rare` after buying.",
    },
    "pet_slot": {
        "name": "📦 Pet Slot Expansion",
        "cost": 15000,
        "desc": "Adds +1 pet storage slot (max 12). Applied instantly on purchase.",
    },
    "pet_energy": {
        "name": "⚡ Battle Energy x5",
        "cost": 2500,
        "desc": "Grants 5 extra PvE pet battles for today. Applied instantly on purchase.",
    },
    # --- Pet Equipment ---
    "iron_collar": {
        "name": "🛡️ Iron Collar",
        "cost": 3000,
        "desc": "+5 Defense. Equip to a pet with `!pet equip <pet> iron_collar`.",
    },
    "swift_boots": {
        "name": "👟 Swift Boots",
        "cost": 3000,
        "desc": "+5 Speed. Equip to a pet with `!pet equip <pet> swift_boots`.",
    },
    "power_fang": {
        "name": "🦷 Power Fang",
        "cost": 3000,
        "desc": "+5 Attack. Equip to a pet with `!pet equip <pet> power_fang`.",
    },
    "vitality_gem": {
        "name": "💎 Vitality Gem",
        "cost": 5000,
        "desc": "+10 HP. Equip to a pet with `!pet equip <pet> vitality_gem`.",
    },
    "type_charm": {
        "name": "🔮 Type Charm",
        "cost": 8000,
        "desc": "+10% type damage. Equip to a pet with `!pet equip <pet> type_charm`.",
    },
    # --- Pet Toys (consumable, used via !pet toy) ---
    "toy_ball": {
        "name": "🎾 Rubber Ball",
        "cost": 500,
        "desc": "Play fetch with your pet! Use `!pet toy toy_ball` to start a mini-game. +20 happiness per hit, +15 XP per hit. (6h cooldown)",
    },
    "toy_rope": {
        "name": "🪢 Rope Toy",
        "cost": 1_000,
        "desc": "Tug-of-war action! Use `!pet toy toy_rope` to start a mini-game. +30 happiness per hit, +20 XP per hit. (6h cooldown)",
    },
    "toy_puzzle": {
        "name": "🧩 Puzzle Feeder",
        "cost": 2_500,
        "desc": "Brain training for your pet! Use `!pet toy toy_puzzle` to start a mini-game. +40 happiness per hit, +30 XP per hit. (6h cooldown)",
    },
    # --- Buffs & Boosts ---
    "wordle_hint": {
        "name": "🔍 Wordle Hint",
        "cost": 15_000,
        "desc": "Reveal one unrevealed letter in today's Wordle (does not count as a guess). One per puzzle.\n*Format: !use wordle_hint*",
    },
    "luck_charm": {
        "name": "🍀 Lucky Charm",
        "cost": 25_000,
        "desc": "+10% to all gambling wins for 60 minutes. Re-using resets the timer.\n*Format: !use luck_charm*",
    },
    "activity_extend": {
        "name": "⏱️ Time Extension",
        "cost": 30_000,
        "desc": "+2,000 to today's activity-earning daily cap. Stackable. Resets at UTC midnight.\n*Format: !use activity_extend*",
    },
    "streak_save": {
        "name": "🛟 Streak Saver",
        "cost": 40_000,
        "desc": "Auto-consumed when a wrong trivia answer would break a streak ≥3. Buy and forget — it triggers automatically.",
    },
    "activity_double": {
        "name": "2️⃣ Double Tap",
        "cost": 50_000,
        "desc": "Your next activity-earning tick pays 2× (before voice multiplier).\n*Format: !use activity_double*",
    },
    "flair": {
        "name": "🎨 Profile Flair",
        "cost": 75_000,
        "desc": "Custom title shown under your name in !rank / !mystats for 7 days.\n*Format: !use flair Your Title Here*",
    },
    "immunity": {
        "name": "🛡️ Diplomatic Immunity",
        "cost": 200_000,
        "desc": "Blocks the next incoming rename or timeout used against you. 24h shield, auto-consumed on trigger.\n*Format: !use immunity*",
    },
    # --- Chaos / Gambling ---
    "mystery_box": {
        "name": "🎁 Mystery Box",
        "cost": 25_000,
        "desc": "Opens to a random reward: 1K–100K Bucks, a crew member, a pet egg, a charm, or *cursed* (lose 50% of box value).\n*Format: !use mystery_box*",
    },
    "wish": {
        "name": "🪙 Wishing Well",
        "cost": 100_000,
        "desc": "Rolls 0×–10× payout on a heavy-curve RNG. Median ~0.5×, rare 10× jackpot.\n*Format: !use wish*",
    },
    "pact": {
        "name": "📜 Pandora's Pact",
        "cost": 500_000,
        "desc": "Triggers a randomly-chosen 1-hour server-wide chaos event. Announcement goes to lottery channels. RNG picks the event — not you.\n*Format: !use pact*",
    },
    # --- PvP & Schemes ---
    "lotto_boost": {
        "name": "🍀 Lottery Multiplier",
        "cost": 50_000,
        "desc": "Your next lottery ticket purchase counts as 10 tickets for the draw.\n*Format: !use lotto_boost*",
    },
    "bounty": {
        "name": "🎯 Bounty Poster",
        "cost": 50_000,
        "desc": "Post a wanted poster on a target with a custom prize pot. First player to beat them in gambling head-to-head within 48h collects.\n*Format: !use bounty @user <pot_amount>*",
    },
    "heist": {
        "name": "🦝 Heist Kit",
        "cost": 75_000,
        "desc": "Attempt to steal 1–15% of a target's wallet. 30% success. On failure: lose the kit + 5 social score, target gets DM'd. **Usable in DM.**\n*Format: !use heist @user*",
    },
    "curse": {
        "name": "☠️ Curse",
        "cost": 100_000,
        "desc": "Target's next gambling win is voided — they keep playing, but the payout vanishes (they lose the bet). Target is DM'd with no attribution. **Usable in DM.**\n*Format: !use curse @user*",
    },
    "loan": {
        "name": "🦈 Loan Shark Voucher",
        "cost": 5_000,
        "desc": "Service fee for the loan shark. Then `!use loan <amount>` borrows up to 250,000. Repay 1.5× within 7 days or lose 25% social score and lock for 30 days.\n*Format: !use loan <amount>* — `!repay` to settle.",
    },
    # --- Personality / Social ---
    "echo": {
        "name": "📢 Echo",
        "cost": 30_000,
        "desc": "For 7 days, once a day the bot reposts a random recent message of yours (no attribution) into a random allowed channel.\n*Format: !use echo*",
    },
    "trigger": {
        "name": "🎤 Custom Trigger",
        "cost": 75_000,
        "desc": "For 24h, bot reacts with 🎯 whenever you send a message containing your chosen keyword.\n*Format: !use trigger <keyword>*",
    },
    "round": {
        "name": "🍻 Round on the House",
        "cost": 100_000,
        "desc": "Drops +500 Bucks to every user active in this channel in the last 60 minutes (capped at 20 recipients).\n*Format: !use round*",
    },
}

# All soldier/crew item IDs ordered by tier for consistent display
CREW_ITEM_IDS = ["merc", "hacker", "thief", "sniper", "engineer", "con_artist", "assassin", "ghost", "mastermind"]

DISPATCH_MISSIONS = [
    # Low-stakes
    {"name": "Corporate Surveillance",  "type": "tech",    "emoji": "📡",
     "desc": "Monitor comms from a corporate office. Routine intel gathering, minimal risk.",
     "base_reward": (200, 400), "base_penalty": (80, 180)},
    {"name": "Cargo Escort",            "type": "combat",  "emoji": "🚛",
     "desc": "Guard a shipment through rough territory. Enemies are predictable but persistent.",
     "base_reward": (200, 400), "base_penalty": (80, 180)},
    {"name": "Pocket the Keycard",      "type": "stealth", "emoji": "🃏",
     "desc": "Lift an access card off a VIP at a crowded gala. Surgical precision only.",
     "base_reward": (200, 400), "base_penalty": (80, 180)},
    # Mid-tier
    {"name": "Infiltrate the Mainframe","type": "tech",    "emoji": "💾",
     "desc": "Corporate servers hold valuable intel. Get in, extract, and vanish without a trace.",
     "base_reward": (350, 700), "base_penalty": (150, 320)},
    {"name": "Assault the Compound",    "type": "combat",  "emoji": "💥",
     "desc": "A rival faction has fortified their HQ. Break through their defenses and clear the building.",
     "base_reward": (350, 700), "base_penalty": (150, 320)},
    {"name": "Steal the Artifact",      "type": "stealth", "emoji": "🏺",
     "desc": "A priceless relic sits behind laser grids and pressure sensors. Silent extraction only.",
     "base_reward": (350, 700), "base_penalty": (150, 320)},
    {"name": "Rescue the Asset",        "type": "combat",  "emoji": "🚁",
     "desc": "An informant is being held in a black site. Bring them back alive at all costs.",
     "base_reward": (400, 750), "base_penalty": (180, 350)},
    {"name": "Plant the Bug",           "type": "tech",    "emoji": "🐛",
     "desc": "Slip a listening device into a heavily monitored boardroom. One shot, no mistakes.",
     "base_reward": (400, 750), "base_penalty": (180, 350)},
    {"name": "Smuggle the Cargo",       "type": "stealth", "emoji": "📦",
     "desc": "Move a hot shipment through three security checkpoints. Every guard is watching.",
     "base_reward": (400, 750), "base_penalty": (180, 350)},
    # High-stakes
    {"name": "Crack the Black Market",  "type": "tech",    "emoji": "🌐",
     "desc": "Trace deep-web transactions to expose a criminal syndicate from the inside.",
     "base_reward": (600, 1100), "base_penalty": (280, 550)},
    {"name": "Eliminate the Target",    "type": "combat",  "emoji": "🎯",
     "desc": "High-value target confirmed at location. Neutralize with extreme prejudice. No witnesses.",
     "base_reward": (650, 1200), "base_penalty": (300, 600)},
    {"name": "Ghost the Safe House",    "type": "stealth", "emoji": "👻",
     "desc": "Enemy intelligence cell must be shut down permanently. Leave no trace, no survivors.",
     "base_reward": (600, 1100), "base_penalty": (280, 550)},
]

DISPATCH_COMPLICATIONS = {
    "combat": {
        "text": "🚨 **Mid-op alert:** Reinforcements have been called in and are en route!",
        "choices": [
            ("⚡ Press the assault before they arrive", +0.5),
            ("🛡️ Hold position and engage on your terms", 0.0),
            ("🔙 Fall back and find a safer extraction route", -0.25),
        ],
    },
    "tech": {
        "text": "🔒 **Alert:** A secondary intrusion detection system has been triggered!",
        "choices": [
            ("💀 Force override — brute-force through the barrier", +0.5),
            ("🔍 Search for an alternate data pathway", 0.0),
            ("🔄 Wipe session traces and re-enter through a proxy", -0.25),
        ],
    },
    "stealth": {
        "text": "👁️ **Spotted:** An off-schedule patrol is heading directly toward your position!",
        "choices": [
            ("🔪 Take them out quietly before they radio in", +0.5),
            ("🪨 Freeze and wait — hope they don't check the shadows", 0.0),
            ("🚪 Fall back and locate an alternate entry point", -0.25),
        ],
    },
}

_CONFIG_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "config.json")

def _load_config():
    if os.path.exists(_CONFIG_FILE):
        try:
            with open(_CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            logger.warning("Failed to load %s, using defaults", _CONFIG_FILE)
    return {}


def _save_config():
    """Persist the current config lists to disk."""
    data = {
        "allowed_text_channel_ids": list(ALLOWED_TEXT_CHANNEL_IDS),
        "admin_user_ids": list(ADMIN_USER_IDS),
        "high_roller_channel_ids": list(HIGH_ROLLER_CHANNEL_IDS),
    }
    try:
        with open(_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except OSError:
        logger.error("Failed to save config to %s", _CONFIG_FILE, exc_info=True)


from utils.constants import DEFAULT_ALLOWED_TEXT_CHANNEL_IDS, DEFAULT_ADMIN_USER_IDS, DEFAULT_HIGH_ROLLER_CHANNEL_IDS, HIGH_ROLLER_MIN_BET, ECONOMY_GODS

_config = _load_config()

# Merge config with defaults — config.json adds to defaults, not replaces
_config_channels = _config.get("allowed_text_channel_ids", [])
ALLOWED_TEXT_CHANNEL_IDS = list(set(DEFAULT_ALLOWED_TEXT_CHANNEL_IDS) | set(_config_channels))
_config_admins = _config.get("admin_user_ids", [])
ADMIN_USER_IDS = list(set(DEFAULT_ADMIN_USER_IDS) | set(_config_admins))
_config_hr = _config.get("high_roller_channel_ids", [])
HIGH_ROLLER_CHANNEL_IDS = list(set(DEFAULT_HIGH_ROLLER_CHANNEL_IDS) | set(_config_hr))

RAPID_GAMBLING_WARNINGS = [
    {
        "name": "Slow Down, High Roller",
        "value": "You have logged more than 50 gambling results in the last hour. The casino recommends touching grass.",
    },
    {
        "name": "Time to Stretch",
        "value": "You’ve hit 50 bets in the last hour. Consider taking a 5-minute break and staying hydrated.",
    },
    {
        "name": "Caution: Frequent Spinner",
        "value": "Your wagering pace is a red flag. Maybe step away from the table and breathe for a moment.",
    },
    {
        "name": "Slow Your Roll",
        "value": "Over 50 results in an hour is too many. Don’t forget: house odds don’t care who’s tired.",
    },
    {
        "name": "Responsible-ish Gambling Notice",
        "value": "You’re in a hot streak of 50+ actions this hour. Set a timer and take a break after the next round.",
    },
    {
        "name": "Head’s Up, Big Spender",
        "value": "You’re above 50 transactions/hour. This is your sign to pause and maybe do something non-gambling for a bit.",
    },
    {
        "name": "Take Five",
        "value": "The casino suggests you step away and touch grass after 50+ bets in the last hour.",
    },
    {
        "name": "Set a Pace",
        "value": "50+ gambling results in an hour may lead to burnout. Slow down, thinker, and play safer.",
    },
]

MESSAGE_COUNT_COOLDOWN_SECONDS = 20
VOICE_TRACKING_INTERVAL_SECONDS = 60
SOCIAL_SCORE_LEADERBOARD_SIZE = 10
REPLY_TO_COMMANDS = True  # Toggle inline replies for command responses


class HelpView(discord.ui.View):
    """Interactive paginated help menu."""

    CATEGORIES = [
        ("🎶", "Music",    "music"),
        ("💰", "Economy",  "economy"),
        ("🏦", "Bank",     "bank"),
        ("🎰", "Casino 1", "casino"),
        ("🎰", "Casino 2", "casino2"),
        ("🃏", "Poker",    "poker"),
        ("🎟️", "Lottery",  "lottery"),
        ("🛒", "Shop",     "shop"),
        ("🐉", "RPG",      "rpg"),
        ("🐾", "Pets",     "pets"),
        ("🎮", "Overwatch", "overwatch"),
        ("🤖", "AI",        "assistant"),
        ("🕹️", "Games",    "games"),
    ]
    ADMIN_CATEGORY = ("🛠️", "Admin", "admin")

    def __init__(self, leaderboard_cog, ctx, is_admin: bool, initial_page: str = "home"):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.is_admin = is_admin
        self.prefix = ctx.clean_prefix

        all_cats = self.CATEGORIES + ([self.ADMIN_CATEGORY] if is_admin else [])

        home_btn = discord.ui.Button(
            label="📋 Home", style=discord.ButtonStyle.primary, row=0
        )
        home_btn.callback = self._make_callback("home")
        self.add_item(home_btn)

        for i, (emoji, label, cat_id) in enumerate(all_cats):
            row = 1 + i // 4
            btn = discord.ui.Button(
                label=f"{emoji} {label}", style=discord.ButtonStyle.secondary, row=row
            )
            btn.callback = self._make_callback(cat_id)
            self.add_item(btn)

    def _make_callback(self, cat_id: str):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ This help menu belongs to someone else. Run `!cmdhelp` yourself!"),
                    ephemeral=True,
                )
            embed = self.build_embed(cat_id)
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        return callback

    def build_embed(self, page: str) -> discord.Embed:
        p = self.prefix
        if page == "home":
            return self._home_embed(p)
        elif page == "music":
            return self._music_embed(p)
        elif page == "economy":
            return self._economy_embed(p)
        elif page == "bank":
            return self._bank_embed(p)
        elif page == "casino":
            return self._casino_embed(p)
        elif page == "casino2":
            return self._casino_embed_2(p)
        elif page == "poker":
            return self._poker_embed(p)
        elif page == "lottery":
            return self._lottery_embed(p)
        elif page == "shop":
            return self._shop_embed(p)
        elif page == "rpg":
            return self._rpg_embed(p)
        elif page == "pets":
            return self._pets_embed(p)
        elif page == "overwatch":
            return self._overwatch_embed(p)
        elif page == "assistant":
            return self._assistant_embed(p)
        elif page == "games":
            return self._games_embed(p)
        elif page == "admin" and self.is_admin:
            return self._admin_embed(p)
        return self._home_embed(p)

    def _home_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(
            title="📋 Bot Commands — Category Directory",
            description="Click a button below to browse commands by category, or use `!cmdhelp <category>` directly.\n",
            colour=discord.Colour.blurple(),
        )
        embed.add_field(
            name="Categories",
            value=(
                f"🎶 **Music** — Play, skip, queue\n"
                f"💰 **Economy** — Daily bucks, rank, transfers\n"
                f"🏦 **Bank** — Deposits, interest, bonds, stocks\n"
                f"🎰 **Casino 1** — Cards, spin & dice · **Casino 2** — Strategy & activities\n"
                f"🃏 **Poker** — Multiplayer Texas Hold'em\n"
                f"🎟️ **Lottery** — Daily jackpot draw\n"
                f"🛒 **Shop** — Browse and use items\n"
                f"🐉 **RPG** — CYOA quests and RPG shop\n"
                f"🐾 **Pets** — Collectible battle pets\n"
                f"🎮 **Overwatch** — Hero info, meta stats, maps\n"
                f"🤖 **AI** — Roast bot, chat, per-user memory\n"
                f"🕹️ **Games** — Rank flex ({p}gamerank) + random squad-maker (LoL, Apex, Rivals)"
                + (f"\n🛠️ **Admin** — Management commands" if self.is_admin else "")
            ),
            inline=False,
        )
        embed.set_footer(text="Tip: !cmdhelp casino | !cmdhelp rpg | !cmdhelp poker | !cmdhelp lottery …")
        return embed

    def _music_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(title="🎶 Music Commands", colour=discord.Colour.purple())
        embed.add_field(
            name="Playback",
            value=(
                f"**{p}play** / **{p}p** `<URL or search>` — Play or queue a track\n"
                f"**{p}skip** / **{p}s** — Skip the current track\n"
                f"**{p}seek** `<mm:ss>` — Jump to a position in the current song\n"
                f"**{p}stop** — Stop playback and disconnect"
            ),
            inline=False,
        )
        embed.add_field(
            name="Queue",
            value=(
                f"**{p}queue** / **{p}q** — Show the current playlist\n"
            ),
            inline=False,
        )
        embed.add_field(
            name="📻 Radio",
            value=(
                f"**{p}radio** — List all stations (GTA V/IV, Saints Row 2/3 + custom)\n"
                f"**{p}radio** `<station>` — Tune in (endless, random start like GTA)\n"
                f"**{p}radio off** — Turn the radio off\n"
                f"**{p}radio np** — What's on air right now\n"
                f"**{p}radio import** `<YouTube URL> <name>` — Make a station from a playlist\n"
                f"**{p}radio remove** `<name>` — Delete a custom station\n"
                f"*Also on the Activity's Music screen — dial, on-air track and switch-off.*"
            ),
            inline=False,
        )
        embed.add_field(
            name="🔊 Game Voice",
            value=(
                f"**{p}gamevc** / **{p}gvc** `[game|breakout] [max#] [@friends]` — Spawn a "
                "temporary voice channel (`game-voice-00N` or `breakout-voice-00N`); you're "
                "pulled in and anyone you @mention gets a **Join** button to confirm (admins "
                "skip the confirm). Optional number caps the room size. Open to everyone; it "
                f"deletes itself when the last person leaves. e.g. `{p}gamevc breakout 5 @ann`"
            ),
            inline=False,
        )
        return embed

    def _economy_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(title="💰 Economy Commands", colour=discord.Colour.gold())
        embed.add_field(
            name="Earning & Wallet",
            value=(
                f"**{p}daily** / **{p}d** — Claim {DAILY_REWARD_AMOUNT} free Bot Bucks after the daily {self.leaderboard_cog._format_daily_reset_time()} reset\n"
                f"**{p}activity** — Track today's Bucks from playing tracked games (Overwatch, Fortnite, etc.)\n"
                f"**{p}activity help** — Full payout rates, AFK rules, tracked games, and shop buffs\n"
                f"**{p}playtime** `[@user]` — Lifetime playtime + Bucks earned per game\n"
                f"**{p}gameleaderboard** `[game]` — Top players by playtime\n"
                f"**{p}rank** / **{p}stats** `[@user]` — Check your (or another user's) wallet, social score, and game records\n"
                f"**{p}mystats** / **{p}dashboard** `[@user]` — Comprehensive stats dashboard with top games and profit breakdown\n"
                f"**{p}currency** — How bucks and social score are earned"
            ),
            inline=False,
        )
        embed.add_field(
            name="Transfers & Gifts",
            value=(
                f"**{p}transfer** `@user <amount>` — Send bucks to another member\n"
                f"**{p}gift** `@user <item_id> [qty]` — Gift an inventory item to another player\n"
                f"**{p}tip** `<amount>` — Donate bucks split evenly among bot admins\n"
                f"**{p}donate** / **{p}givelotto** `<amount>` — Donate bucks to the lottery pot\n"
                f"**{p}leaderboard bucks** — See the richest members (wallet only)\n"
                f"**{p}leaderboard networth** — See the richest members (wallet + bank + investments)\n"
                f"**{p}leaderboard social** — See the highest-scoring members"
            ),
            inline=False,
        )
        embed.add_field(
            name="Stats & Progress",
            value=(
                f"**{p}gamestats** `[hour|day|week|month] [me|@user]` — Betting stats and win/loss rates\n"
                f"**{p}weekly** / **{p}recap** `[@user]` — 7-day stats recap with P&L\n"
                f"**{p}achievements** / **{p}ach** `[@user]` — View achievement progress\n"
                f"**{p}title** `[name]` — Equip an unlocked achievement title\n"
                f"**{p}penalty** / **{p}penalties** `[help]` — Check your active winnings penalties"
            ),
            inline=False,
        )
        embed.add_field(
            name="Shop & Loans",
            value=(
                f"**{p}shop** — Browse the shop (paginated) — buffs, chaos, PvP, personality items\n"
                f"**{p}buy** `<item_id> [qty]` — Purchase an item · **{p}use** `<item_id> [args]` — Activate it\n"
                f"**{p}inventory** / **{p}inv** — Items + active buff timers\n"
                f"**{p}bounties** — Active bounty contracts · **{p}repay** — Settle a loan-shark debt"
            ),
            inline=False,
        )
        embed.add_field(
            name="Bug Reports",
            value=(
                f"**{p}report** `<tx_id> <reason>` — Report a bugged transaction for admin review\n"
                f"**{p}myreports** `[count]` — View your submitted reports"
            ),
            inline=False,
        )
        embed.add_field(
            name="Steam",
            value=(
                f"**{p}steam** — Show your linked Steam profile\n"
                f"**{p}steam link** `<id/url>` — Link your Steam (for the Custom Wheel shared games)\n"
                f"**{p}steam unlink** — Remove your Steam link"
            ),
            inline=False,
        )
        embed.add_field(
            name="About",
            value=(
                f"**{p}loc** / **{p}linesofcode** — How many lines of code power the bot + the build version"
            ),
            inline=False,
        )
        return embed

    def _bank_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(title="🏦 Banking & Investment Commands", colour=discord.Colour.gold())
        embed.add_field(
            name="Banking",
            value=(
                f"**{p}deposit** / **{p}dep** `<amount>` — Deposit Bucks into the bank\n"
                f"**{p}withdraw** / **{p}wd** `<amount>` — Withdraw Bucks to your wallet\n"
                f"**{p}bank** — View bank balance and investments\n"
                f"**{p}portfolio** / **{p}bank portfolio** — Full investment portfolio with live P&L"
            ),
            inline=False,
        )
        embed.add_field(
            name="Bonds",
            value=(
                f"**{p}bond** `<short|medium|long> <amount>` — Purchase a bond\n"
                f"**{p}bonds** — View your active bonds\n"
                f"**{p}cashbond** `<bond_id>` — Cash out a bond (early or at maturity)"
            ),
            inline=False,
        )
        embed.add_field(
            name="Stock Trading",
            value=(
                f"**{p}stock buy** `<ticker> <shares>` — Buy shares with bank balance\n"
                f"**{p}stock sell** `<position_id>` — Sell a stock position\n"
                f"**{p}stock check** `[ticker]` — Check price or view portfolio"
            ),
            inline=False,
        )
        embed.add_field(
            name="Cryptocurrency",
            value=(
                f"**{p}crypto buy** `<coin> <amount>` — Buy crypto with bank balance\n"
                f"**{p}crypto sell** `<position_id>` — Sell a crypto position\n"
                f"**{p}crypto check** `[coin]` — Check price or view holdings\n"
                f"**{p}crypto list** — Show available coins and prices"
            ),
            inline=False,
        )
        embed.add_field(
            name="Commodities & Metals",
            value=(
                f"**{p}commodity buy** `<asset> <amount>` — Buy commodity with bank balance\n"
                f"**{p}commodity sell** `<position_id>` — Sell a commodity position\n"
                f"**{p}commodity check** `[asset]` — Check price or view holdings\n"
                f"**{p}commodity list** — Show available assets · Aliases: `{p}comm`, `{p}metal`"
            ),
            inline=False,
        )
        embed.add_field(
            name="Index Funds",
            value=(
                f"**{p}index buy** `<fund> <shares>` — Buy index fund shares\n"
                f"**{p}index sell** `<position_id>` — Sell index fund position\n"
                f"**{p}index list** — Show available funds and prices\n"
                f"**{p}index check** — View your index fund portfolio"
            ),
            inline=False,
        )
        embed.add_field(
            name="Gains & History",
            value=(
                f"**{p}gains** / **{p}earnings** / **{p}pnl** — View all investment gains summary\n"
                f"**{p}banktx** / **{p}bankhistory** — View recent economy transactions\n"
                f"**{p}bankaudit** `<tx_id>` — Look up a specific transaction\n"
                f"**{p}bankstats** — View economy-wide banking statistics *(Admin only)*"
            ),
            inline=False,
        )
        embed.add_field(
            name="Minecraft",
            value=(
                f"**{p}mclink** `<uuid>` — Link a Minecraft account to your bank\n"
                f"**{p}mclink** — Show your current link\n"
                f"**{p}mclink help** — How to find your UUID\n"
                f"**{p}mcunlink** — Remove the link (your balance is untouched)"
            ),
            inline=False,
        )
        embed.set_footer(text="Bank funds are separate from wallet — gambling uses wallet only")
        return embed

    def _casino_embed(self, p: str) -> discord.Embed:
        """Returns page 1 of casino help. Use _casino_embed_2 for page 2."""
        embed = discord.Embed(title="🎰 Casino Games (1/2)", colour=discord.Colour.dark_gold())
        embed.add_field(
            name="Card Games",
            value=(
                f"**{p}blackjack** / **{p}bj** `<bet>` — Beat the dealer to 21 (double down & split!)\n"
                f"**{p}baccarat** / **{p}bac** `<bet>` `[player/banker/tie]` — Up to **{int(BACCARAT_PAYOUT_TIE)}:1** on ties\n"
                f"**{p}war** `<bet>` — Highest card wins\n"
                f"**{p}highlow** / **{p}hl** `<bet>` `[h/l]` — Higher or lower\n"
                f"**{p}videopoker** / **{p}vp** `<bet>` `[jacks/deuces/bonus]` `[-t]` — 3 variants, up to **{VIDEOPOKER_PAYTABLE['royal_flush']}x** · `-t` adds tips (profit paid at 75%)\n"
                f"**{p}xtremeholdem** / **{p}xh** `<ante> [trips] [spades] [hcb] [spin]` — Persistent table (up to 6), continue/join/leave between rounds\n"
                f"**{p}paigow** / **{p}pg** `<bet>` — 7-card split, high & low hands\n"
                f"**{p}threecardpoker** / **{p}tcp** `<ante> [pair_plus]` — 3-card poker vs dealer + Pair Plus side bet\n"
                f"**{p}caribbeanstud** / **{p}csp** `<ante>` — 5-card stud + progressive jackpot\n"
                f"**{p}letitride** / **{p}lir** `<bet>` — Pull back or ride as cards reveal"
            ),
            inline=False,
        )
        embed.add_field(
            name="Spin & Chance",
            value=(
                f"**{p}gamble** / **{p}g** `<bet>` — 50/50 coin flip, 2x payout (anti-farm cooldown)\n"
                f"**{p}roulette** / **{p}rt** `<bet>` `<space>` — Expanded bets: splits, streets, corners\n"
                f"**{p}slots** / **{p}sl** `<bet>` — Progressive jackpot on triple 7s!\n"
                f"**{p}coinflip** / **{p}cf** `<bet>` `[h/t]` — Call the flip\n"
                f"**{p}wheel** / **{p}wof** `<bet>` `<segment>` — Big Six Wheel, up to **39:1**"
            ),
            inline=False,
        )
        embed.add_field(
            name="Dice & Numbers",
            value=(
                f"**{p}craps** / **{p}cr** `<bet>` `<over/under/exact>` — Dice sum vs 7\n"
                f"**{p}sicbo** / **{p}sb** `<bet>` `<type>` — 3-dice, up to **{SICBO_PAYOUT_SPECIFIC_TRIPLE}:1**\n"
                f"**{p}numguess** / **{p}ng** `<bet>` `<1–{NUMGUESS_RANGE}>` — Up to **{NUMGUESS_EXACT_PAYOUT}x**\n"
                f"**{p}keno** / **{p}ke** `<bet>` `<nums>` — Up to **10,000x**"
            ),
            inline=False,
        )
        embed.set_footer(text="Click 🎰 Casino 2 for more games →")
        return embed

    def _casino_embed_2(self, p: str) -> discord.Embed:
        embed = discord.Embed(title="🎰 Casino Games (2/2)", colour=discord.Colour.dark_gold())
        embed.add_field(
            name="Strategy & Skill",
            value=(
                f"**{p}pickdoor** / **{p}door** `<bet>` — Monty Hall for **{PICKDOOR_PAYOUT}x**\n"
                f"**{p}race** / **{p}hr** `<bet>` `[horse]` — Horse race + exacta/trifecta\n"
                f"**{p}mines** `<bet>` `[mines]` — Minesweeper, cash out anytime\n"
                f"**{p}plinko** / **{p}pl** `<bet>` `[risk]` — Ball drop, up to **10x**\n"
                f"**{p}hangman** / **{p}hm** `<bet>` `[diff]` — Guess the word, up to **3x**\n"
                f"**{p}scratch** / **{p}sc** `<bet>` — Match 3 for up to **{max(SCRATCH_PAYTABLE.values())}x**"
            ),
            inline=False,
        )
        embed.add_field(
            name="Activities",
            value=(
                f"**{p}trivia** / **{p}t** — Trivia for bucks\n"
                f"**{p}triviaall** / **{p}ta** — Open trivia: race to answer\n"
                f"**{p}aitrivia** / **{p}ait** — AI-generated trivia\n"
                f"**{p}aitriviaall** / **{p}aita** — AI trivia for everyone\n"
                f"**{p}quest** / **{p}qs** — CYOA adventure (see RPG tab)\n"
                f"**{p}dispatch** — Crew mission for bucks\n"
                f"**{p}challenge** / **{p}dc** — Today's featured game (1.25x bonus!)\n"
                f"**{p}combo** — Combo bonus progress (play 3/5 different games)\n"
                f"**{p}duel** `@player <wager>` — PvP best-of-3 high card\n"
                f"**{p}wordle** — Daily word puzzle (free, BSB reward)\n"
                f"**{p}house** — Casino profit report & leaderboards\n"
                f"**{p}insult** / **{p}roastme** — AI roast\n"
                f"**{p}jeffprady** / **{p}jp** — Multiplayer Jeopardy"
            ),
            inline=False,
        )
        embed.set_footer(text="← Click 🎰 Casino 1 for card/spin/dice games")
        return embed

    def _poker_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(title="🃏 Poker — Texas Hold'em", colour=discord.Colour.dark_green())
        embed.add_field(
            name="Starting a Game",
            value=(
                f"**{p}poker** / **{p}holdem** `<buy_in>` — Open a lobby; others join via button\n"
                f"You must have at least the buy-in amount to host. Max 8 players."
            ),
            inline=False,
        )
        embed.add_field(
            name="During the Game",
            value=(
                f"🫣 **Peek Hand** — See your hole cards privately (only you see it)\n"
                f"**Fold** — Give up your hand\n"
                f"**Call / Check** — Match the current bet or check if no bet\n"
                f"**Raise** — Raise the pot (enter an amount in the popup)"
            ),
            inline=False,
        )
        embed.add_field(
            name="Rules",
            value=(
                f"Buy-in is committed upfront. Each player has **{TURN_TIMER_SECONDS}s** per turn before being auto-folded.\n"
                f"The winner's net gain/loss is settled at the end; a full audit trail is posted."
            ),
            inline=False,
        )
        embed.add_field(
            name="Admin",
            value=f"**{p}poker kill** — Force-close all active poker tables and refund bets *(Admin only)*",
            inline=False,
        )
        return embed

    def _lottery_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(title="🎟️ Daily Lottery", colour=discord.Colour.teal())
        embed.add_field(
            name="Entering",
            value=(
                f"**{p}buyticket** / **{p}buytickets** `[amount]` — Buy Quick Pick tickets\n"
                f"Each ticket costs **100 Bucks** and gets a random {LOTTERY_DIGITS}-digit number.\n"
                f"Everyone is capped at **{LOTTERY_MAX_TICKETS_PER_DRAW:,}** tickets a night, so "
                f"nobody can buy a guaranteed jackpot."
            ),
            inline=False,
        )
        embed.add_field(
            name="Weekly Promotions",
            value=(
                "🎁 **Free Ticket Sunday** — everyone gets a free Quick Pick for the Sunday "
                "draw, entered automatically. No claiming, no command, nothing to opt into.\n"
                "🏷️ **Half-price Sunday & Monday** — tickets cost 50 Bucks, and prizes still "
                "pay out at the full ticket price."
            ),
            inline=False,
        )
        embed.add_field(
            name="Checking Your Tickets",
            value=(
                f"**{p}lottery** — View the current jackpot size and your ticket numbers\n"
                f"**{p}ticket** / **{p}tickets** / **{p}mytickets** — Full list of your tickets for tonight"
            ),
            inline=False,
        )
        embed.add_field(
            name="Donating",
            value=(
                f"**{p}donate** / **{p}givelotto** `<amount>` — Donate Bucks directly to the lottery pot\n"
                f"Donations increase the jackpot but do **not** buy tickets."
            ),
            inline=False,
        )
        embed.add_field(
            name="How the Draw Works",
            value=(
                f"The draw runs every night at **{_DRAW_TIME_DISPLAY}**.\n"
                f"There's a **1-in-30** chance a winner is drawn each night.\n"
                f"If nobody wins, all tickets are burned and the pot **rolls over**.\n"
                f"The jackpot hits roughly once a month!"
            ),
            inline=False,
        )
        return embed

    def _shop_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(title="🛒 Shop Commands", colour=discord.Colour.og_blurple())
        embed.add_field(
            name="Browsing & Buying",
            value=(
                f"**{p}shop** / **{p}store** — Browse available items and their IDs\n"
                f"**{p}buy** `<ID>` `[qty]` — Purchase an item from the shop"
            ),
            inline=False,
        )
        embed.add_field(
            name="Inventory",
            value=(
                f"**{p}inventory** / **{p}inv** / **{p}bag** — View items in your bag\n"
                f"**{p}use** `<ID>` `[@user]` — Activate an item from your inventory"
            ),
            inline=False,
        )
        return embed

    def _rpg_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(title="🐉 RPG — CYOA Quests", colour=discord.Colour.dark_purple())
        embed.add_field(
            name="Questing",
            value=(
                f"**{p}quest** — Random adventure (45-min cooldown) · **{p}quest** `<quest_id>` — Custom quest\n"
                f"**{p}quest available** — List custom quests · **{p}quest help** — Full usage info\n"
                f"Aliases: `quest`, `qs`, `adventure`, `sq`, `startquest`"
            ),
            inline=False,
        )
        embed.add_field(
            name="Skill Tree",
            value=(
                f"**{p}skilltree** — Allocate stat points and select perks after leveling up\n"
                f"Stats: ⚔️ STR · 🏃 AGI · 🧠 INT · 🍀 LCK · 😈 DEGEN\n"
                f"Aliases: `st`, `allocate`, `skills`, `perks`"
            ),
            inline=False,
        )
        embed.add_field(
            name="RPG Shop",
            value=(
                f"**{p}rpgshop** — Browse RPG equipment and consumables\n"
                f"**{p}rpgshop buy** `<item> [qty]` — Purchase an item\n"
                f"**{p}rpgshop sell** `<item> [qty]` — Sell an item or quest trophy for Bucks"
            ),
            inline=False,
        )
        embed.add_field(
            name="Admin",
            value=(
                f"**{p}generatequest** / **{p}gq** `<quest_id>` `<theme>` — Generate a new AI quest (Admin)"
            ),
            inline=False,
        )
        return embed

    def _pets_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(title="🐾 Battle Pets", colour=discord.Colour.dark_purple())
        embed.add_field(
            name="Getting Pets",
            value=(
                f"**{p}adopt** — Browse & adopt real animals (cats, dogs, rabbits, etc.) directly!\n"
                f"**{p}buy pet_egg_common** — Buy a Common Egg (10,000 Bucks)\n"
                f"**{p}buy pet_egg_uncommon** — Buy an Uncommon Egg (50,000 Bucks)\n"
                f"**{p}buy pet_egg_rare** — Buy a Rare Egg (200,000 Bucks)\n"
                f"**{p}hatchegg** `<common|uncommon|rare>` — Hatch an egg from your inventory"
            ),
            inline=False,
        )
        embed.add_field(
            name="Collection",
            value=(
                f"**{p}pet** / **{p}pets** — View your pet collection\n"
                f"**{p}pet info** `<name>` — Detailed pet stats\n"
                f"**{p}pet active** `<name>` — Set active battle pet\n"
                f"**{p}pet nickname** `<name> <new>` — Rename a pet\n"
                f"**{p}pet release** `<name>` — Release a pet"
            ),
            inline=False,
        )
        embed.add_field(
            name="PvE Battles",
            value=(
                f"**{p}petbattle** / **{p}pb** — PvE battle with active pet\n"
                f"**{p}petbattle** `<wager>` — Wager Bucks (win = 2x, max 50K)\n"
                f"10 free battles/day · 60s cooldown"
            ),
            inline=False,
        )
        embed.add_field(
            name="PvP Battles",
            value=(
                f"**{p}petfight** / **{p}pf** `@opponent [wager]` — Challenge another player\n"
                f"**{p}petrank** / **{p}petleaderboard** — PvP leaderboard\n"
                f"30s turns · 5-min cooldown · 2 AFK timeouts = forfeit"
            ),
            inline=False,
        )
        embed.add_field(
            name="Evolution & Moves",
            value=(
                f"**{p}pet evolve** `<name>` — Evolve a pet at the right level\n"
                f"**{p}pet moves** `<name>` — View move pool\n"
                f"**{p}pet swap** `<name> <old> <new>` — Swap a move slot"
            ),
            inline=False,
        )
        embed.add_field(
            name="Care & Tamagotchi",
            value=(
                f"**{p}pet care** `[name]` — Hunger/happiness/hygiene/energy dashboard\n"
                f"**{p}pet feed** — Feed pet (+100 Bucks +15 XP, 24h)\n"
                f"**{p}pet walk** — Walk pet (+100 Bucks, 24h)\n"
                f"**{p}pet play** — Playtime (+50 Bucks +20 XP, 24h)\n"
                f"**{p}pet groom** — Groom pet (+75 Bucks +10 XP, 24h)\n"
                f"**{p}pet toy** `[toy_id]` — Mini-game with a toy (6h) · buy toys: `{p}buy toy_ball/toy_rope/toy_puzzle`"
            ),
            inline=False,
        )
        embed.add_field(
            name="Breeding & Gear",
            value=(
                f"**{p}pet breed** `<pet1> <pet2>` — Breed Lv.50 pets\n"
                f"**{p}pet equip** `<pet> <item>` — Equip gear"
            ),
            inline=False,
        )
        embed.add_field(
            name="Raids, Tournaments & Types",
            value=(
                f"**{p}bossbattle** — Attack raid boss · **{p}pettournament** — Tournaments\n"
                f"**{p}typelist** — View all types · **{p}typechart** `<type>` — Matchups"
            ),
            inline=False,
        )
        embed.add_field(
            name="Reference",
            value=(
                f"**{p}bestiary** / **{p}pokedex** — Browse all species\n"
                f"**{p}bestiary** `<name>` — View species details"
            ),
            inline=False,
        )
        embed.add_field(
            name="Community Proposals",
            value=(
                f"**{p}petpropose** `pet <args>` — Propose a custom pet species\n"
                f"**{p}petpropose** `move <args>` — Propose a custom move\n"
                f"**{p}petpropose** `status` — Check your proposals\n"
                f"**{p}typepropose** `<args>` — Propose a custom type\n"
                f"Use `{p}petpropose help` / `{p}typepropose help` for full syntax"
            ),
            inline=False,
        )
        embed.add_field(
            name="Admin — Custom Content",
            value=(
                f"**{p}petcreate** — Create a custom pet species\n"
                f"**{p}movecreate** — Create a custom move\n"
                f"**{p}typecreate** / **{p}typedelete** — Create/delete custom types\n"
                f"**{p}petreview** — Review/approve/reject community proposals"
            ),
            inline=False,
        )
        return embed

    def _overwatch_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(title="🎮 Overwatch Commands", colour=discord.Colour.orange())
        embed.add_field(
            name="Hero Info",
            value=(
                f"**{p}hero** `<name>` — Quick hero card with stats\n"
                f"**{p}herodetails** / **{p}hd** `<name>` — Full profile + lore\n"
                f"**{p}abilities** / **{p}abs** `<name>` — Ability deep dive\n"
                f"**{p}herolist** / **{p}heroes** `[role]` — Browse all heroes\n"
                f"**{p}roles** — Tank, Damage, Support overview"
            ),
            inline=False,
        )
        embed.add_field(
            name="Meta, Counters & Stats",
            value=(
                f"**{p}owmeta** / **{p}meta** `[flags]` — Competitive meta snapshot\n"
                f"**{p}pickrate** / **{p}pr** `[hero]` — Pick rate display\n"
                f"**{p}winrate** / **{p}wr** `[hero]` — Win rate display\n"
                f"**{p}owcompare** / **{p}owvs** `<h1> <h2>` — Hero comparison\n"
                f"**{p}counter** `<hero>` — Counter matchups · **{p}owswap** `<hero>` — Swap tips"
            ),
            inline=False,
        )
        embed.add_field(
            name="Players, Maps & Fun",
            value=(
                f"**{p}owprofile** `[tag]` — Ranks · **{p}owstats** `[tag]` — Stats · **{p}owlink** — Link tag\n"
                f"**{p}owmodes** — Game modes · **{p}maplist** `[mode]` — Maps\n"
                f"**{p}owrandom** `[role]` — Random hero · **{p}owquiz** — Quiz (5-20 Bucks)\n"
                f"**{p}stadium** `<hero>` — Stadium powers · **{p}owrotation** — Daily digest"
            ),
            inline=False,
        )
        embed.set_footer(text=f"Tip: Use {p}owhelp for the full detailed Overwatch help menu")
        return embed

    def _assistant_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(
            title="🤖 Professor Spanks",
            description=(
                "Sharp-tongued insult comic. Summon-only — no passive listening.\n"
                "He roasts everyone equally. Nobody gets a pass."
            ),
            colour=discord.Colour.dark_red(),
        )
        embed.add_field(
            name="Summon",
            value=(
                f"**@mention** — tag the bot anywhere in an allowed channel\n"
                f"**{p}ai** `<message>` — say something, get roasted back\n"
                f"**{p}roast** `[@user]` — sic him on someone (or yourself)\n"
                f"**{p}greet** `[@user or name]` — a warm, polite welcome instead"
            ),
            inline=False,
        )
        embed.add_field(
            name="Burn Book",
            value=(
                f"**{p}burn** `[@user]` — logs one permanent one-liner about them\n"
                f"**{p}burnbook** `[@user]` — read someone's page (or your own)\n"
                f"**{p}forgetburns** — wipe every entry logged about you"
            ),
            inline=False,
        )
        embed.add_field(
            name="Memory",
            value=(
                "Professor Spanks remembers each person individually (Mem0 + local Ollama). "
                f"The longer you talk to him, the more specific the burns get.\n"
                f"**{p}forgetme** — wipe your memory namespace and start fresh."
            ),
            inline=False,
        )
        embed.set_footer(text="Requires: ollama pull nomic-embed-text  |  pip install mem0ai chromadb")
        return embed

    def _games_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(
            title="🕹️ Games — LoL / Apex / Marvel Rivals",
            description="No API keys needed — self-reported ranks and a random team-maker.",
            colour=discord.Colour.blurple(),
        )
        embed.add_field(
            name="Rank Flex",
            value=(
                f"**{p}gamerank** `[@user]` — show your (or someone's) ranks\n"
                f"**{p}gamerank set** `<lol|apex|rivals> <rank>` — set your rank for a game\n"
                f"**{p}gamerank clear** `<lol|apex|rivals>` — clear your rank for a game"
            ),
            inline=False,
        )
        embed.add_field(
            name="Squad Maker",
            value=(
                f"**{p}squad** `<lol|apex|rivals>` — randomly splits your current "
                f"voice channel into teams sized for that game "
                f"(LoL: 5, Rivals: 6, Apex: 3)"
            ),
            inline=False,
        )
        return embed

    def _admin_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(title="🛠️ Admin Commands", colour=discord.Colour.red())
        embed.add_field(
            name="Currency Management",
            value=(
                f"**{p}givebucks** `@user <amount>` — Grant Bot Bucks to a user\n"
                f"**{p}setbucks** `@user <amount>` — Force-set a user's balance to an exact amount\n"
                f"**{p}resetscore** `@user [score]` — Reset a user's social score (and strikes)\n"
                f"**{p}bankstats** — View economy-wide banking totals and transaction counts"
            ),
            inline=False,
        )
        embed.add_field(
            name="Audit & Refunds",
            value=(
                f"**{p}audit** `[me|@user] [limit] [game:<name>] [outcome:<type>] [status:<type>]` — View gambling log\n"
                f"Run `{p}audit help` for full filter list and examples.\n"
                f"**{p}refund** `<audit_id> [reason]` — Reverse a transaction and invalidate the record\n"
                f"**{p}refunddryrun** `<audit_id>` — Preview whether a refund would pass or fail\n"
                f"**{p}refund help** — Refund command examples and guardrails"
            ),
            inline=False,
        )
        embed.add_field(
            name="Penalties & Game Management",
            value=(
                f"**{p}penalties @user** — Check a specific user's penalties\n"
                f"**{p}penalties server** — View all users with active penalties\n"
                f"**{p}resetpenalties** `@user` — Clear a user's resettable penalties (flood/spam/strikes)\n"
                f"**{p}manage** — Show all games and their enabled/disabled state\n"
                f"**{p}manage <game> <enable|disable>** — Toggle a game (`e`/`d` shorthand)\n"
                f"**{p}resetcooldown** `<key> [@user]` — Reset a game cooldown (alias: `{p}rcd`)\n"
                f"**{p}resetcooldown help** — List valid cooldown keys\n"
                f"**{p}poker kill** — Force-close all poker tables, refund bets\n"
                f"**{p}xh kill** — Force-close all Xtreme Hold'em tables, refund bets"
            ),
            inline=False,
        )
        embed.add_field(
            name="Lottery Admin",
            value=(
                f"**{p}setlotterychannel** `<add|remove|list|help>` — Manage lottery announcement channels\n"
                f"**{p}forcelottery** — Immediately trigger the lottery drawing"
            ),
            inline=False,
        )
        embed.add_field(
            name="Enforcement",
            value=(
                f"**{p}enforcementchannel** `<add|remove|list|help>` — Manage enforcement channels (alias: `{p}ec`)\n"
                f"**{p}enforcements** `[me|@user] [limit] [type:<name>]` — Browse enforcement log (alias: `{p}eflog`)\n"
                f"**{p}forceenforcement** — Trigger an immediate enforcement check (alias: `{p}fe`)"
            ),
            inline=False,
        )
        embed.add_field(
            name="Bot Configuration",
            value=(
                f"**{p}config show** — Display current config (channels, admins)\n"
                f"**{p}config addchannel** `<id>` — Add an allowed channel\n"
                f"**{p}config removechannel** `<id>` — Remove an allowed channel\n"
                f"**{p}config addadmin** `<id>` — Add an admin user\n"
                f"**{p}config removeadmin** `<id>` — Remove an admin user"
            ),
            inline=False,
        )
        embed.add_field(
            name="Music Queue",
            value=(
                f"**{p}savequeue** / **{p}saveq** — Save current music queue to file\n"
                f"**{p}loadqueue** / **{p}loadq** — Load saved queue (replace, prepend, append, or delete)"
            ),
            inline=False,
        )
        embed.add_field(
            name="Reports",
            value=(
                f"**{p}getreports** / **{p}showreports** `[count]` — View all user-submitted bug reports"
            ),
            inline=False,
        )
        embed.add_field(
            name="Host & Maintenance",
            value=(
                f"**{p}host** / **{p}hostinfo** — Show bot host environment (hostname, OS, uptime, Docker, RAM, LLM status)\n"
                f"**{p}updatereboot** / **{p}ur** — Pull latest code from git and restart the bot (Docker)\n"
                f"**{p}aiload** — Pre-load the Ollama AI model into memory for 10 min (used by RPG, trivia, insults)"
            ),
            inline=False,
        )
        return embed

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        try:
            if hasattr(self, "message") and self.message:
                await self.message.edit(view=self)
        except discord.HTTPException:
            logger.debug("Failed to disable help view buttons on timeout", exc_info=True)


HELP_CATEGORY_ALIASES = {
    "music": "music",
    "economy": "economy", "eco": "economy",
    "bank": "bank", "banking": "bank", "invest": "bank", "stocks": "bank", "bonds": "bank",
    "crypto": "bank", "commodity": "bank", "commodities": "bank", "index": "bank", "portfolio": "bank",
    "casino": "casino", "casino1": "casino", "games": "casino", "gambling": "casino",
    "casino2": "casino2",
    "poker": "poker", "holdem": "poker",
    "lottery": "lottery", "lotto": "lottery",
    "shop": "shop", "store": "shop",
    "rpg": "rpg", "quest": "rpg", "quests": "rpg", "cyoa": "rpg",
    "pets": "pets", "pet": "pets", "petbattle": "pets", "bestiary": "pets",
    "overwatch": "overwatch", "ow": "overwatch", "ow2": "overwatch",
    "assistant": "assistant", "ai": "assistant", "roast": "assistant", "chat": "assistant",
    "greet": "assistant", "burn": "assistant", "burnbook": "assistant",
    "games": "games", "gamerank": "games", "squad": "games",
    "lol": "games", "apex": "games", "rivals": "games",
    "admin": "admin", "administration": "admin",
}

# Imported by the poker embed builder
try:
    from cogs.poker import TURN_TIMER_SECONDS as _POKER_TURN_TIMER
    TURN_TIMER_SECONDS = _POKER_TURN_TIMER
except ImportError:
    TURN_TIMER_SECONDS = 15


class RatesView(discord.ui.View):
    """Paginated rates/odds/payouts reference with category buttons."""

    CATEGORIES = [
        ("📥", "Earning",     "earning"),
        ("🃏", "Card Games",  "cards"),
        ("🎲", "Table Games", "table"),
        ("🎰", "Slots/Keno",  "slots"),
        ("🏇", "Other",       "other"),
        ("🏆", "Social",      "social"),
        ("🏦", "Banking",     "banking"),
        ("🎫", "Scratch",     "scratch"),
    ]

    def __init__(self, leaderboard_cog, ctx, initial_page: str = "earning"):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.leaderboard_cog = leaderboard_cog
        self.ctx = ctx
        self.prefix = ctx.clean_prefix

        for i, (emoji, label, cat_id) in enumerate(self.CATEGORIES):
            row = i // 4
            btn = discord.ui.Button(
                label=f"{emoji} {label}", style=discord.ButtonStyle.secondary, row=row
            )
            btn.callback = self._make_callback(cat_id)
            self.add_item(btn)

    def _make_callback(self, cat_id: str):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ This rates menu belongs to someone else. Run `!rates` yourself!"),
                    ephemeral=True,
                )
            embed = self.build_embed(cat_id)
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        return callback

    def build_embed(self, page: str) -> discord.Embed:
        p = self.prefix
        builder = {
            "earning": self._earning_embed,
            "cards": self._cards_embed,
            "table": self._table_embed,
            "slots": self._slots_embed,
            "other": self._other_embed,
            "social": self._social_embed,
            "banking": self._banking_embed,
            "scratch": self._scratch_embed,
        }
        return builder.get(page, self._earning_embed)(p)

    def _earning_embed(self, p: str) -> discord.Embed:
        daily_reset_time = self.leaderboard_cog._format_daily_reset_time()
        quest_cooldown_minutes = QUEST_COOLDOWN_SECONDS // 60
        quest_success_percent = int(QUEST_SUCCESS_CHANCE * 100)
        embed = discord.Embed(
            title="💰 Rates & Odds — Earning Bucks",
            colour=discord.Colour.gold(),
        )
        embed.add_field(
            name="📥 Passive & Daily",
            value=(
                f"Voice chat: **{VOICE_BUCKS_PER_MINUTE}**/min\n"
                f"Daily: **{DAILY_REWARD_AMOUNT:,}** after {daily_reset_time} reset (`{p}daily`)\n"
                f"**Game activity:** **{ACTIVITY_PAYOUT_PER_TICK}**/{ACTIVITY_TICK_MINUTES}min for tracked games "
                f"(×{ACTIVITY_VOICE_MULTIPLIER:g} in VC, **{ACTIVITY_DAILY_CAP:,}**/day cap) — `{p}activity`\n"
                f"Transfer: `{p}transfer @user amount` — 10-min cooldown"
            ),
            inline=False,
        )
        embed.add_field(
            name="❓ Trivia",
            value=(
                f"Easy **{TRIVIA_EASY_REWARD_AMOUNT}** · Medium **{TRIVIA_MEDIUM_REWARD_AMOUNT}** · Hard **{TRIVIA_HARD_REWARD_AMOUNT}**\n"
                f"Wrong/timeout: **-{TRIVIA_LOSS_PENALTY_AMOUNT}**\n"
                f"5-streak bonus: **{TRIVIA_STREAK_5_BONUS:,}** · 10-streak: **{TRIVIA_STREAK_10_BONUS:,}**"
            ),
            inline=False,
        )
        embed.add_field(
            name="⚔️ Quest & Dispatch",
            value=(
                f"Quest: **{QUEST_REWARD_MIN}–{QUEST_REWARD_MAX}** bucks, **{quest_success_percent}%** success, {quest_cooldown_minutes}m cooldown\n"
                f"Dispatch: Send crew on missions for variable rewards"
            ),
            inline=False,
        )
        embed.add_field(
            name="⭐ Daily Challenge & 🎯 Combo Bonus",
            value=(
                f"**Daily Challenge** (`{p}challenge`) — One featured game per day gets **1.25x** payout boost!\n"
                f"**Combo Bonus** (`{p}combo`) — Play **3** different games: **+100** Bucks · **5** games: **+500** Bucks\n"
                f"Combos track across ALL game types (casino, trivia, RPG, poker) · Resets daily"
            ),
            inline=False,
        )
        embed.set_footer(text="Click a category button to view different sections")
        return embed

    def _cards_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(
            title="💰 Rates & Odds — Card Games",
            colour=discord.Colour.gold(),
        )
        embed.add_field(
            name="🃏 Blackjack",
            value=(
                f"`{p}bj <bet> [pairs_bet]` — Dealer stands on 17\n"
                f"Natural 21: **1.5x** · Win: **1x** · Ties push\n"
                f"**Double Down** · **Split** · **Insurance** (2:1 vs dealer Ace)\n"
                f"**Surrender** (forfeit half) · **Perfect Pairs** side bet (25:1/12:1/5:1)"
            ),
            inline=False,
        )
        embed.add_field(
            name="🃏 Baccarat",
            value=(
                f"`{p}bac` — Player: **{BACCARAT_PAYOUT_PLAYER}:1** · Banker: **{BACCARAT_PAYOUT_BANKER}:1** (5% commission)\n"
                f"Tie: **{BACCARAT_PAYOUT_TIE}:1** · Ties return player/banker bets\n"
                f"House edge: ~**1.1%** (banker), ~**1.2%** (player), ~**14.4%** (tie)"
            ),
            inline=False,
        )
        embed.add_field(
            name="🃏 Other Card Games",
            value=(
                f"**High-Low** (`{p}hl`) — **{HIGHLOW_PAYOUT}x** · ~46% win\n"
                f"**War** (`{p}war`) — **{WAR_PAYOUT}x** · Ties go to war\n"
                f"**Video Poker** (`{p}vp`) — 3 variants + **Double-or-Nothing** (up to 3x)\n"
                f"  Royal Flush up to **{VIDEOPOKER_PAYTABLE['royal_flush']}x** · Four Aces (Bonus) **80x**\n"
                f"**Three Card Poker** (`{p}tcp`) — Play/Fold, Pair Plus side bet (SF **40:1**)\n"
                f"**Caribbean Stud** (`{p}csp`) — Raise/Fold + progressive jackpot\n"
                f"**Let It Ride** (`{p}lir`) — Pull back or ride (Royal **1000:1**)"
            ),
            inline=False,
        )
        embed.add_field(
            name="♠️ Xtreme Hold'em — Table",
            value=(
                f"`{p}xh <ante> [trips] [spades] [hcb] [spin]`\n"
                f"Opens a lobby — up to **6 players** join then play vs the same dealer\n"
                f"Ante + mandatory X-tra Bonus · Play bet 4x/2x/1x\n"
                f"X-tra Bonus: RF **500:1** · SF **50:1** · 4oaK **10:1** (beats dealer)\n"
                f"🎡 Bonus Wheel on 3oaK+ wins · Side bets: Player Bonus · Spadez · HCB · Bonus Spin"
            ),
            inline=False,
        )
        embed.add_field(
            name="🀄 Pai Gow Poker",
            value=(
                f"`{p}pg` — Split 7 cards into high (5) and low (2) hands\n"
                f"Win both → **1:1** (5% commission) · Split → push · Lose both → loss\n"
                f"House Way auto-set available · Ties go to dealer"
            ),
            inline=False,
        )
        embed.set_footer(text="Click a category button to view different sections")
        return embed

    def _table_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(
            title="💰 Rates & Odds — Table Games",
            colour=discord.Colour.gold(),
        )
        embed.add_field(
            name="🪙 Simple Bets",
            value=(
                f"**Coinflip** (`{p}cf`) — **{COINFLIP_PAYOUT}x** · 50% win · 0% house edge\n"
                f"**Pick a Door** (`{p}door`) — **{PICKDOOR_PAYOUT}x** · Switch: 66.7% · Stay: 33.3%"
            ),
            inline=False,
        )
        embed.add_field(
            name="🎲 Craps & Roulette",
            value=(
                f"**Craps** (`{p}cr`) — Over/Under 7: **{CRAPS_PAYOUT_OVER_UNDER}x** (~41.7%)\n"
                f"  Exact 7: **{CRAPS_PAYOUT_EXACT}x** (~16.7%) · House edge: ~17%\n"
                f"**Roulette** (`{p}rt`) — Red/Black **2x** · Number **36x** · Green **18x**\n"
                f"  Columns **{ROULETTE_COLUMN_PAYOUT}x** · Split **{ROULETTE_SPLIT_PAYOUT}x** · Street **{ROULETTE_STREET_PAYOUT}x** · Corner **{ROULETTE_CORNER_PAYOUT}x**\n"
                f"  **La Partage**: even-money bets return half on 0/00"
            ),
            inline=False,
        )
        embed.add_field(
            name="🎲 Sic Bo",
            value=(
                f"`{p}sb` — Three dice: Big/Small **{SICBO_PAYOUT_BIG_SMALL + 1}x** · Any Triple **{SICBO_PAYOUT_ANY_TRIPLE}x**\n"
                f"Specific Triple **{SICBO_PAYOUT_SPECIFIC_TRIPLE}x** · Totals **6x–60x**"
            ),
            inline=False,
        )
        embed.add_field(
            name="🎡 Wheel of Fortune",
            value=(
                f"`{p}wof` — 54 segments: $1 (1:1) · $2 (2:1) · $5 (5:1)\n"
                f"$10 (10:1) · $20 (20:1) · Joker/Logo (39:1)"
            ),
            inline=False,
        )
        embed.set_footer(text="Click a category button to view different sections")
        return embed

    def _slots_embed(self, p: str) -> discord.Embed:
        num_symbols = len(SLOTS_SYMBOLS)
        jackpot_pct = 1 / (num_symbols ** 3) * 100
        two_match_pct = (3 * (num_symbols - 1)) / (num_symbols ** 2) * 100
        numguess_exact_pct = 1 / NUMGUESS_RANGE * 100
        numguess_adj_pct = 2 / NUMGUESS_RANGE * 100
        keno_1pick_pct = KENO_DRAW_COUNT / KENO_BOARD_SIZE * 100

        embed = discord.Embed(
            title="💰 Rates & Odds — Slots & Keno",
            colour=discord.Colour.gold(),
        )
        embed.add_field(
            name="🎰 Slots (Progressive Jackpot!)",
            value=(
                f"`{p}slots <bet> [1/3]` — {num_symbols} symbols\n"
                f"3-match: **{SLOTS_JACKPOT_MULTIPLIER}x** · 2-match: **{SLOTS_TWO_MATCH_MULTIPLIER}x**\n"
                f"Triple 7️⃣ = **Progressive Jackpot** · 3-line mode: 3×3 grid\n"
                f"⭐ Scatter: 3 stars = **{SLOTS_FREE_SPIN_COUNT} free spins!**"
            ),
            inline=True,
        )
        embed.add_field(
            name="🔢 Number Guess",
            value=(
                f"`{p}ng` — Pick 1–{NUMGUESS_RANGE}\n"
                f"Exact: **{NUMGUESS_EXACT_PAYOUT}x** ({numguess_exact_pct:.0f}%)\n"
                f"±1: **{NUMGUESS_ADJACENT_PAYOUT}x** (~{numguess_adj_pct:.0f}%)"
            ),
            inline=True,
        )
        embed.add_field(
            name="🎱 Keno",
            value=(
                f"`{p}ke` — Pick 1–{KENO_MAX_PICKS} from 1–{KENO_BOARD_SIZE}, {KENO_DRAW_COUNT} drawn\n"
                f"1-pick win: **{keno_1pick_pct:.0f}%** at **3x** · Up to **10,000x** for 10/10\n"
                f"House edge: ~25–28%"
            ),
            inline=False,
        )
        embed.set_footer(text="Click a category button to view different sections")
        return embed

    def _scratch_embed(self, p: str) -> discord.Embed:
        bronze = SCRATCH_TIERS["bronze"]
        silver = SCRATCH_TIERS["silver"]
        gold   = SCRATCH_TIERS["gold"]
        diamond = SCRATCH_TIERS["diamond"]
        cosmic  = SCRATCH_TIERS["cosmic"]
        ruby    = SCRATCH_TIERS["ruby"]
        emerald = SCRATCH_TIERS["emerald"]
        platinum = SCRATCH_TIERS["platinum"]
        bingo_max = max(SCRATCH_BINGO_PAYOUTS.values())
        base_max = max(SCRATCH_PAYTABLE.values())
        embed = discord.Embed(
            title="💰 Rates & Odds — Scratch Cards",
            colour=discord.Colour.gold(),
        )
        cosmic_max = max(SCRATCH_TIERS["cosmic"].get("paytable", SCRATCH_PAYTABLE).values())
        emerald_max = max(SCRATCH_TIERS["emerald"].get("paytable", SCRATCH_PAYTABLE).values())
        plat_max = max(SCRATCH_TIERS["platinum"].get("paytable", SCRATCH_PAYTABLE).values())
        embed.add_field(
            name="🎫 Classic Tiers  (`!sc <bet> [tier]`)",
            value=(
                f"🟫 **Bronze** (1–{bronze['max_bet']:,}) · {int(bronze['win_chance']*100)}% win · match-3 · up to **{base_max}x**\n"
                f"🩶 **Silver** (50–{silver['max_bet']:,}) · {int(silver['win_chance']*100)}% win · 1 🃏 wild · **1.5x** payouts\n"
                f"🟡 **Gold** (200–{gold['max_bet']:,}) · {int(gold['win_chance']*100)}% win · 2 🃏 wilds · **2x** payouts\n"
                f"💠 **Diamond** (500–{diamond['max_bet']:,}) · {int(diamond['win_chance']*100)}% win · **2.5x** payouts · all-match = **{diamond['all_match_bonus']}x bonus**"
            ),
            inline=False,
        )
        embed.add_field(
            name="🚀 High-Roller Tiers",
            value=(
                f"🚀 **Cosmic** (1K–{cosmic['max_bet']:,}) · {int(cosmic['win_chance']*100)}% win · 2 🃏 wilds · up to **{cosmic_max}x** · all-match = **{cosmic['all_match_bonus']}x**\n"
                f"🔴 **Ruby** (10K–{ruby['max_bet']:,}) · 4×4 Bingo · {int(ruby['win_chance']*100)}% line win · 1 line: **{SCRATCH_BINGO_PAYOUTS[1]}x** … 10 lines: **{bingo_max:,}x**\n"
                f"💚 **Emerald** (100K–{emerald['max_bet']:,}) · 3 quick-rip strips · {int(emerald['win_chance']*100)}% any win · up to **{emerald_max}x** per strip\n"
                f"💎 **Platinum** (1M–{platinum['max_bet']:,}) · {int(platinum['win_chance']*100)}% win · 1 🃏 wild · up to **{plat_max}x** · all-match = **{platinum['all_match_bonus']}x bonus**"
            ),
            inline=False,
        )
        embed.set_footer(text="Click a category button to view different sections")
        return embed

    def _other_embed(self, p: str) -> discord.Embed:
        tier_odds = " · ".join(f"**{pay}x** ~{w}%" for pay, w in HORSE_RACING_TIERS)
        mines_pct = MINES_HOUSE_EDGE * 100
        hangman_pct = HANGMAN_HOUSE_EDGE * 100
        embed = discord.Embed(
            title="💰 Rates & Odds — Other Games",
            colour=discord.Colour.gold(),
        )
        embed.add_field(
            name="🏇 Horse Race",
            value=(
                f"`{p}race` — 4 horses, odds shuffled each race\n"
                f"{tier_odds}\n"
                f"**Exacta** ({HORSE_EXACTA_PAYOUT_MULT}x) · **Trifecta** ({HORSE_TRIFECTA_PAYOUT_MULT}x)\n"
                f"📊 **Form system**: horses track performance (🔥/🧊) · ⭐ **Daily featured** horse +1.5x"
            ),
            inline=False,
        )
        embed.add_field(
            name="💣 Mines",
            value=(
                f"`{p}mines <bet> [mines]` — {MINES_GRID_SIZE}-tile grid, default {MINES_DEFAULT_COUNT} mines\n"
                f"Multiplier grows each safe reveal · Cash out anytime\n"
                f"**Rush Mode**: `{p}mines <bet> <mines> rush <tiles>` — instant resolve!\n"
                f"House edge: **{mines_pct:.0f}%**"
            ),
            inline=True,
        )
        embed.add_field(
            name="📍 Plinko",
            value=(
                f"`{p}pl` — Ball drops through {PLINKO_ROWS} rows of pegs\n"
                f"Low: 0.3x–1.5x · Med: 0.2x–4x · High: 0.1x–10x"
            ),
            inline=True,
        )
        embed.add_field(
            name="🔤 Hangman",
            value=(
                f"`{p}hm` — Guess the word\n"
                + " · ".join(f"**{d.title()}** {v['word_len']}ltrs {v['payout']}x ({v['max_wrong']} wrong)" for d, v in HANGMAN_DIFFICULTIES.items())
                + f"\nHouse edge: **{hangman_pct:.0f}%**"
            ),
            inline=False,
        )
        embed.add_field(
            name="🐾 Pet Battles",
            value=(
                f"`{p}pb [wager]` — PvE battle · `{p}pf @user [wager]` — PvP battle\n"
                f"**PvE:** Win **200–950** Bucks (level-scaled) · Wager: **2x** (max 50K) · 10/day · 60s CD\n"
                f"**PvP:** Win = wager×2 or **100** base · No wager cap · 30s turns · 5min CD\n"
                f"Type advantage: **1.5x** dmg · Disadvantage: **0.67x** dmg"
            ),
            inline=False,
        )
        embed.set_footer(text="Click a category button to view different sections")
        return embed

    def _social_embed(self, p: str) -> discord.Embed:
        embed = discord.Embed(
            title="💰 Rates & Odds — Social Score & Penalties",
            colour=discord.Colour.gold(),
        )
        embed.add_field(
            name="🏆 Social Score",
            value=(
                f"+{SOCIAL_SCORE_REWARD} per {HEARD_MESSAGES_PER_SOCIAL_SCORE} messages (1 counted every {MESSAGE_COUNT_COOLDOWN_SECONDS}s)\n"
                f"+{SOCIAL_SCORE_REWARD} per {VOICE_MINUTES_PER_SOCIAL_SCORE} min in voice\n"
                f"-{SOCIAL_SCORE_PENALTY} after {MAX_STRIKES_BEFORE_PENALTY} wrong-channel strikes\n"
                f"Negative score = **{int(NEGATIVE_SCORE_WINNINGS_MULTIPLIER * 100)}%** gambling winnings"
            ),
            inline=False,
        )
        perk_lines = "\n".join(
            f"{t['emoji']} **{t['name']}** ({t['threshold']}+) — +{t['daily_bonus']} daily, {int(t['cooldown_reduction']*100)}% shorter CDs"
            if t["daily_bonus"] > 0 else
            f"{t['emoji']} **{t['name']}** ({t['threshold']}+)"
            for t in SOCIAL_TIERS
        )
        embed.add_field(
            name="🎖️ Social Tiers",
            value=perk_lines,
            inline=False,
        )
        embed.add_field(
            name="⚠️ Rapid Gambling Penalty",
            value=(
                f"Over **{RAPID_SPAM_COOLDOWN_THRESHOLD}** bets in 1 hour → **{int(RAPID_SPAM_PENALTY_MULTIPLIER * 100)}%** winnings\n"
                f"Penalty lasts **{RAPID_SPAM_PENALTY_DURATION_SECONDS // 60}** minutes"
            ),
            inline=False,
        )
        embed.set_footer(text="Click a category button to view different sections")
        return embed

    def _banking_embed(self, p: str) -> discord.Embed:
        try:
            from cogs.economy import get_effective_daily_interest_rate
            daily_rate = get_effective_daily_interest_rate()
            weekly_rate = daily_rate * 7 * 100
            rate_str = f"**{weekly_rate:.2f}%** weekly ({daily_rate*100:.4f}%/day) — *tracks US T-bill*"
        except Exception:
            rate_str = f"**{BANK_INTEREST_RATE*100:.1f}%** daily (fallback)"

        bond_lines = " · ".join(
            f"**{v['display'].split('(')[0].strip()}** ({v['yield_rate']*100:.0f}%, {v['duration_days']}d)"
            for v in BOND_TYPES.values()
        )

        embed = discord.Embed(
            title="💰 Rates & Odds — Banking & Investments",
            colour=discord.Colour.gold(),
        )
        embed.add_field(
            name="🏦 Banking",
            value=(
                f"Interest: {rate_str} (cap **{BANK_INTEREST_CAP:,}**/day)\n"
                f"Withdrawal cooldown: **{BANK_WITHDRAWAL_COOLDOWN // 60}** minutes"
            ),
            inline=False,
        )
        embed.add_field(
            name="📜 Bonds",
            value=(
                f"{bond_lines}\n"
                f"Early cash-out penalty: **{int(BOND_EARLY_WITHDRAWAL_PENALTY*100)}%** of earned interest\n"
                f"Max **{BOND_MAX_ACTIVE_PER_USER}** active bonds"
            ),
            inline=False,
        )
        embed.add_field(
            name="📊 Investments",
            value=(
                f"**Stocks** — Real market prices · `{p}stock`\n"
                f"**Crypto** — 8 coins via CoinGecko · `{p}crypto`\n"
                f"**Commodities** — Metals, energy, agriculture · `{p}commodity`\n"
                f"**Index Funds** — SPY, QQQ, etc. · `{p}index`\n"
                f"All investments use **bank balance** (1 USD = 1 Buck)"
            ),
            inline=False,
        )
        embed.set_footer(text="Click a category button to view different sections")
        return embed


class LeaderboardView(discord.ui.View):
    """Interactive leaderboard with buttons to switch between score, bucks, and net worth."""

    MODES = [
        ("social_score", "🏆 Social Score", discord.ButtonStyle.primary),
        ("currency",     "💰 Bucks",        discord.ButtonStyle.secondary),
        ("networth",     "💎 Net Worth",     discord.ButtonStyle.secondary),
    ]

    def __init__(self, leaderboard_cog, ctx, initial_mode: str = "social_score"):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.cog = leaderboard_cog
        self.ctx = ctx
        self.current_mode = initial_mode

        for mode_key, label, _ in self.MODES:
            style = discord.ButtonStyle.primary if mode_key == initial_mode else discord.ButtonStyle.secondary
            btn = discord.ui.Button(label=label, style=style, row=0)
            btn.callback = self._make_callback(mode_key)
            self.add_item(btn)

    def _rebuild_buttons(self):
        """Update button styles to highlight the active mode."""
        for child, (mode_key, _, _) in zip(self.children, self.MODES):
            child.style = discord.ButtonStyle.primary if mode_key == self.current_mode else discord.ButtonStyle.secondary

    def _make_callback(self, mode_key: str):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ This leaderboard belongs to someone else. Run `!lb` yourself!"),
                    ephemeral=True,
                )
            self.current_mode = mode_key
            self._rebuild_buttons()

            if mode_key == "networth":
                # Show loading state, then edit with results
                loading_embed = discord.Embed(
                    title="💎 Net Worth Leaderboard",
                    description="Fetching live prices — this may take a moment...",
                    colour=discord.Colour.gold(),
                )
                await safe_edit_interaction_message(interaction, embed=loading_embed, view=self)
                embed = await self._build_networth_embed()
                await interaction.message.edit(embed=embed, view=self)
            else:
                embed = await self._build_standard_embed(mode_key)
                await safe_edit_interaction_message(interaction, embed=embed, view=self)
        return callback

    async def _build_standard_embed(self, sort_key: str) -> discord.Embed:
        lb_data = await self.cog.server_leaderboard.get_social_score_leaderboard(
            SOCIAL_SCORE_LEADERBOARD_SIZE, sort_by=sort_key,
        )
        if not lb_data:
            return discord.Embed(
                title="🏆 Leaderboard", description="ℹ️ The leaderboard is empty right now.",
                colour=discord.Colour.gold(),
            )

        lines = []
        for index, entry in enumerate(lb_data, start=1):
            uid = entry["user_id"]
            if sort_key == "currency":
                lines.append(f"**{index}.** <@{uid}> | Bucks: **{entry['currency']:,}**")
            else:
                lines.append(f"**{index}.** <@{uid}> | Score: **{entry['social_score']:,}** | Bucks: **{entry['currency']:,}**")

        title = "💰 Bot Bucks Leaderboard" if sort_key == "currency" else "🏆 Social Score Leaderboard"
        embed = discord.Embed(title=title, colour=discord.Colour.gold())
        safe_description(embed, "\n".join(lines))
        embed.set_footer(text=f"Showing top {min(len(lb_data), SOCIAL_SCORE_LEADERBOARD_SIZE)} users")
        return embed

    async def _build_networth_embed(self) -> discord.Embed:
        economy_cog = self.cog.bot.get_cog("Economy")
        if not economy_cog:
            return discord.Embed(
                title="💎 Net Worth Leaderboard",
                description="❌ Economy system is not loaded.",
                colour=discord.Colour.red(),
            )

        all_entries = await self.cog.server_leaderboard.get_social_score_leaderboard(
            limit=999, sort_by="social_score",
        )
        user_ids = {e["user_id"] for e in all_entries}

        net_worths: list[tuple[int, int]] = []
        for uid in user_ids:
            nw = await economy_cog.compute_user_net_worth(uid)
            net_worths.append((uid, nw))

        net_worths.sort(key=lambda x: (-x[1], x[0]))
        top = net_worths[:SOCIAL_SCORE_LEADERBOARD_SIZE]

        if not top:
            return discord.Embed(
                title="💎 Net Worth Leaderboard",
                description="ℹ️ No users found.",
                colour=discord.Colour.gold(),
            )

        lines = []
        for index, (uid, nw) in enumerate(top, start=1):
            lines.append(f"**{index}.** <@{uid}> | Net Worth: **{nw:,}** Bucks")

        embed = discord.Embed(title="💎 Net Worth Leaderboard", colour=discord.Colour.gold())
        safe_description(embed, "\n".join(lines))
        embed.set_footer(text=f"Showing top {len(top)} · Includes wallet + bank + all investments at live prices")
        return embed


SHOP_CATEGORY_ORDER = [
    "✨ General",
    "🍀 Buffs & Boosts",
    "🌀 Chaos & Gambling",
    "🗡️ PvP & Schemes",
    "🎭 Personality & Social",
    "⚔️ Crew — Tier 1",
    "⚔️ Crew — Tier 2",
    "⚔️ Crew — Tier 3",
    "🥚 Pet Eggs",
    "🐾 Pet Utilities",
    "🛡️ Pet Equipment",
    "🎾 Pet Toys",
]

_BUFF_ITEMS = {"wordle_hint", "luck_charm", "activity_extend", "streak_save",
               "activity_double", "flair", "immunity"}
_CHAOS_ITEMS = {"mystery_box", "wish", "pact"}
_PVP_ITEMS = {"lotto_boost", "bounty", "heist", "curse", "loan"}
_PERSONALITY_ITEMS = {"echo", "trigger", "round"}
_PET_EQUIP_ITEMS = {"iron_collar", "swift_boots", "power_fang", "vitality_gem", "type_charm"}


def _shop_category_for(item_id: str, item: dict) -> str:
    if item_id in CREW_ITEM_IDS:
        tier = item.get("tier", 0)
        return f"⚔️ Crew — Tier {tier}" if tier else "⚔️ Crew"
    if item_id.startswith("pet_egg_"):
        return "🥚 Pet Eggs"
    if item_id.startswith("toy_"):
        return "🎾 Pet Toys"
    if item_id in _PET_EQUIP_ITEMS:
        return "🛡️ Pet Equipment"
    if item_id.startswith("pet_"):
        return "🐾 Pet Utilities"
    if item_id in _BUFF_ITEMS:
        return "🍀 Buffs & Boosts"
    if item_id in _CHAOS_ITEMS:
        return "🌀 Chaos & Gambling"
    if item_id in _PVP_ITEMS:
        return "🗡️ PvP & Schemes"
    if item_id in _PERSONALITY_ITEMS:
        return "🎭 Personality & Social"
    return "✨ General"


# Pages map: list of (page_title, [category, category, ...]). Pages are chosen
# so each fits well under Discord's 6000-char / 25-field embed limit.
SHOP_PAGE_LAYOUT = [
    ("✨ General & Buffs",        ["✨ General", "🍀 Buffs & Boosts"]),
    ("🌀 Chaos & 🗡️ PvP",         ["🌀 Chaos & Gambling", "🗡️ PvP & Schemes"]),
    ("🎭 Personality & ⚔️ Crew",  ["🎭 Personality & Social",
                                    "⚔️ Crew — Tier 1", "⚔️ Crew — Tier 2", "⚔️ Crew — Tier 3"]),
    ("🐾 Pets",                   ["🥚 Pet Eggs", "🐾 Pet Utilities",
                                    "🛡️ Pet Equipment", "🎾 Pet Toys"]),
]


def _build_shop_pages() -> list[discord.Embed]:
    """Build the paginated shop embeds. Returns one embed per page."""
    grouped: dict[str, list[tuple[str, dict]]] = {}
    for item_id, item in SHOP_ITEMS.items():
        grouped.setdefault(_shop_category_for(item_id, item), []).append((item_id, item))

    pages: list[discord.Embed] = []
    total_pages = len(SHOP_PAGE_LAYOUT)

    for page_idx, (page_title, categories) in enumerate(SHOP_PAGE_LAYOUT, start=1):
        embed = discord.Embed(
            title=f"🛒 The Bot Shop — {page_title}",
            description=(
                "Spend your hard-earned bucks here!\n"
                "`!buy <ID>` to purchase · `!buy help` for details · `!use <ID>` to activate."
            ),
            colour=discord.Colour.fuchsia(),
        )
        for category in categories:
            if category not in grouped:
                continue
            items = sorted(grouped[category], key=lambda kv: kv[1]["cost"])
            lines = [
                f"{item['name']} — 💰 **{item['cost']:,}** · `{item_id}`"
                for item_id, item in items
            ]
            embed.add_field(name=category, value="\n".join(lines), inline=False)
        embed.set_footer(text=f"Page {page_idx}/{total_pages} · Use ◀ ▶ to browse")
        pages.append(embed)

    # Surface any unexpected categories on the last page so nothing disappears.
    leftover = [c for c in grouped if c not in SHOP_CATEGORY_ORDER]
    if leftover and pages:
        last = pages[-1]
        for category in leftover:
            items = sorted(grouped[category], key=lambda kv: kv[1]["cost"])
            lines = [
                f"{item['name']} — 💰 **{item['cost']:,}** · `{item_id}`"
                for item_id, item in items
            ]
            last.add_field(name=category, value="\n".join(lines), inline=False)

    return pages


class ShopPagesView(discord.ui.View):
    """Prev/next paginator for the shop embed."""

    def __init__(self, owner_id: int, pages: list[discord.Embed], rejection_label: str = "shop view"):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.owner_id = owner_id
        self.pages = pages
        self.page = 0
        self.message = None
        self._rejection_label = rejection_label

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def prev_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner_id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed(f"❌ Not your {self._rejection_label}."), ephemeral=True,
            )
        self.page = (self.page - 1) % len(self.pages)
        await safe_edit_interaction_message(interaction, embed=self.pages[self.page], view=self)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def next_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner_id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed(f"❌ Not your {self._rejection_label}."), ephemeral=True,
            )
        self.page = (self.page + 1) % len(self.pages)
        await safe_edit_interaction_message(interaction, embed=self.pages[self.page], view=self)

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass


def _build_buy_help_pages(prefix: str) -> list[discord.Embed]:
    """Build the paginated `!buy help` embeds — one page per shop layout group,
    with each item rendered as its own field so the full description fits.
    """
    grouped: dict[str, list[tuple[str, dict]]] = {}
    for item_id, item in SHOP_ITEMS.items():
        grouped.setdefault(_shop_category_for(item_id, item), []).append((item_id, item))

    pages: list[discord.Embed] = []
    total_pages = len(SHOP_PAGE_LAYOUT)

    for page_idx, (page_title, categories) in enumerate(SHOP_PAGE_LAYOUT, start=1):
        embed = discord.Embed(
            title=f"🛒 Buy Command — {page_title}",
            description=(
                f"`{prefix}buy <item_id>` — buy 1 · `{prefix}buy <item_id> <qty>` — buy multiple\n"
                f"`{prefix}buy help` — this guide · `{prefix}shop` — quick list · `{prefix}use <item_id>` — activate"
            ),
            colour=discord.Colour.fuchsia(),
        )
        for category in categories:
            if category not in grouped:
                continue
            # Category header — a thin separator field so users can see groupings
            # when there are multiple categories on a single page.
            embed.add_field(name=f"── {category} ──", value="​", inline=False)
            for item_id, item in sorted(grouped[category], key=lambda kv: kv[1]["cost"]):
                cost_str = f"💰 {item['cost']:,}" if item['cost'] > 0 else "💰 free"
                name = f"{item['name']}  ·  `{item_id}`  ·  {cost_str}"
                # Discord field-name cap is 256; clamp defensively.
                name = name if len(name) <= 256 else name[:253] + "..."
                value = item.get("desc", "")
                if not value:
                    value = "*(No description set.)*"
                if len(value) > 1024:
                    value = value[:1020] + "..."
                embed.add_field(name=name, value=value, inline=False)
        embed.set_footer(text=f"Page {page_idx}/{total_pages} · Use ◀ ▶ to browse")
        pages.append(embed)

    return pages


class AchievementPagesView(discord.ui.View):
    """Simple prev/next paginator for the achievements embed."""

    def __init__(self, owner_id: int, pages: list[discord.Embed]):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.owner_id = owner_id
        self.pages = pages
        self.page = 0
        self.message = None

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def prev_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner_id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Not your list."), ephemeral=True,
            )
        self.page = (self.page - 1) % len(self.pages)
        await safe_edit_interaction_message(interaction, embed=self.pages[self.page], view=self)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def next_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner_id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Not your list."), ephemeral=True,
            )
        self.page = (self.page + 1) % len(self.pages)
        await safe_edit_interaction_message(interaction, embed=self.pages[self.page], view=self)

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass


class DispatchQuestView(discord.ui.View):
    """3-phase dispatch UI: crew selection → approach → complication → resolution."""

    def __init__(self, cog, ctx, crew_inventory, mission, dispatch_cooldowns):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.cog = cog
        self.ctx = ctx
        self.crew_inventory = crew_inventory
        self.mission = mission                 # dict from DISPATCH_MISSIONS
        self.dispatch_cooldowns = dispatch_cooldowns  # {soldier_id: timestamp}
        self.selected_crew = None
        self.risk_multiplier = 1.0
        self._build_crew_select()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _cooldown_str(seconds: int) -> str:
        h, r = divmod(max(0, seconds), 3600)
        m, s = divmod(r, 60)
        return f"{h}h {m}m" if h else f"{m}m {s}s"

    # ------------------------------------------------------------------
    # Phase 1 — Crew Selection
    # ------------------------------------------------------------------

    def _build_crew_select(self):
        now = time.time()
        options = []
        for sid in CREW_ITEM_IDS:
            if self.crew_inventory.get(sid, 0) <= 0:
                continue
            soldier = SHOP_ITEMS[sid]
            cd = soldier.get("cooldown", 3600)
            last_used = self.dispatch_cooldowns.get(sid, 0.0)
            if now - last_used < cd:
                continue  # on cooldown — excluded from dropdown
            tier = soldier.get("tier", 1)
            desc = (
                f"T{tier} | ⚔️{soldier.get('power', 0)} "
                f"🥷{soldier.get('stealth', 0)} "
                f"💻{soldier.get('tech', 0)} "
                f"🍀{soldier.get('luck', 0)}"
            )
            options.append(discord.SelectOption(
                label=soldier["name"],
                value=sid,
                description=desc[:100],
            ))

        select = discord.ui.Select(placeholder="Choose your operative...", options=options)
        select.callback = self.select_callback
        self.add_item(select)

    async def select_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your mission!"),
                ephemeral=True,
            )

        soldier_id = interaction.data["values"][0]
        now = time.time()

        # Authoritative cooldown gate: re-read the fresh cooldowns dict under
        # the server leaderboard lock and re-validate before writing. The
        # earlier read in the dispatch command (cogs/leaderboard.py:3909) is
        # just for UI rendering — this check is the one that actually gates
        # double-dispatch under concurrency. Two parallel selections of the
        # same soldier serialize here: the first writes the new timestamp,
        # the second sees it and returns the cooldown error below. Keep the
        # check-and-write together inside the `async with` block or the
        # guarantee is lost.
        async with self.cog.server_leaderboard._lock:
            entry = self.cog.server_leaderboard._get_or_create_entry(self.ctx.author.id)
            if not isinstance(entry.get("dispatch_cooldowns"), dict):
                entry["dispatch_cooldowns"] = {}
            cd = SHOP_ITEMS[soldier_id].get("cooldown", 3600)
            last_used = entry["dispatch_cooldowns"].get(soldier_id, 0.0)
            if now - last_used < cd:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ That operative just went on cooldown. Choose another."),
                    ephemeral=True,
                )
            entry["dispatch_cooldowns"][soldier_id] = now
            self.cog.server_leaderboard._save_data()

        self.selected_crew = soldier_id
        self.clear_items()

        soldier = SHOP_ITEMS[soldier_id]
        tier = soldier.get("tier", 1)

        # Phase 2 — Approach buttons
        btn_cautious = discord.ui.Button(
            label="🛡️ Cautious — Lower risk, lower reward",
            style=discord.ButtonStyle.success,
        )
        btn_standard = discord.ui.Button(
            label="⚖️ By the Book — Standard risk/reward",
            style=discord.ButtonStyle.primary,
        )
        btn_aggressive = discord.ui.Button(
            label="⚡ All-In — 2× reward, much worse odds",
            style=discord.ButtonStyle.danger,
        )
        btn_cautious.callback = self._make_approach_cb(0.7)
        btn_standard.callback = self._make_approach_cb(1.0)
        btn_aggressive.callback = self._make_approach_cb(2.0)
        self.add_item(btn_cautious)
        self.add_item(btn_standard)
        self.add_item(btn_aggressive)

        embed = interaction.message.embeds[0]
        embed.description = (
            f"**Operative:** {soldier['name']} (Tier {tier})\n"
            f"⚔️ `{soldier.get('power', 0)}` Power  "
            f"🥷 `{soldier.get('stealth', 0)}` Stealth  "
            f"💻 `{soldier.get('tech', 0)}` Tech  "
            f"🍀 `{soldier.get('luck', 0)}` Luck\n\n"
            f"Choose your operational approach:"
        )
        await safe_edit_interaction_message(interaction, embed=embed, view=self)

    # ------------------------------------------------------------------
    # Phase 2 — Approach
    # ------------------------------------------------------------------

    def _make_approach_cb(self, risk_multiplier: float):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ Not your mission!"),
                    ephemeral=True,
                )
            self.risk_multiplier = risk_multiplier
            self.clear_items()
            await self._show_complication(interaction)
        return callback

    # ------------------------------------------------------------------
    # Phase 3 — Complication
    # ------------------------------------------------------------------

    async def _show_complication(self, interaction: discord.Interaction):
        complication = DISPATCH_COMPLICATIONS[self.mission["type"]]
        approach_label = {0.7: "Cautious", 1.0: "By the Book", 2.0: "All-In"}.get(
            self.risk_multiplier, f"{self.risk_multiplier:.1f}×"
        )
        embed = interaction.message.embeds[0]
        embed.description = (
            f"**Approach:** {approach_label}\n\n"
            f"{complication['text']}\n\n"
            f"How does your operative respond?"
        )
        for label, delta in complication["choices"]:
            btn = discord.ui.Button(label=label, style=discord.ButtonStyle.secondary)
            btn.callback = self._make_complication_cb(delta)
            self.add_item(btn)
        await safe_edit_interaction_message(interaction, embed=embed, view=self)

    def _make_complication_cb(self, risk_delta: float):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ Not your mission!"),
                    ephemeral=True,
                )
            # Clamp final risk_multiplier between 0.5 and 3.0
            self.risk_multiplier = max(0.5, min(3.0, self.risk_multiplier + risk_delta))
            self.clear_items()
            embed = interaction.message.embeds[0]
            embed.description = "⏱️ **Mission in progress... awaiting sitrep.**"
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
            self.cog.bot.loop.create_task(self._resolve_mission(interaction))
        return callback

    # ------------------------------------------------------------------
    # Resolution
    # ------------------------------------------------------------------

    async def _resolve_mission(self, interaction: discord.Interaction):
        await asyncio.sleep(2)

        user_id = self.ctx.author.id
        soldier = SHOP_ITEMS[self.selected_crew]
        mission = self.mission

        # Stat-based success calculation
        stat_key_map = {"combat": "power", "tech": "tech", "stealth": "stealth"}
        soldier_stat = soldier.get(stat_key_map.get(mission["type"], "power"), 30)
        luck = soldier.get("luck", 20)
        # stat=0 → 20% base; stat=100 → 80% base; luck adds up to 8%
        base_chance = 0.20 + (soldier_stat / 100) * 0.60
        luck_bonus = (luck / 100) * 0.08
        success_chance = min(0.92, (base_chance + luck_bonus) / self.risk_multiplier)

        is_success = self.cog._rng.random() < success_chance

        # Scale rewards by tier and risk
        tier_mult = {1: 1.0, 2: 1.5, 3: 2.5}.get(soldier.get("tier", 1), 1.0)
        r_min, r_max = mission["base_reward"]
        p_min, p_max = mission["base_penalty"]

        identity = self.cog._get_audit_identity(self.ctx.author)

        # Apply the same winnings-penalty multiplier as every other gambling command.
        multiplier, penalties = await self.cog._get_winnings_multiplier(user_id)

        cd_secs = soldier.get("cooldown", 3600)
        cd_label = self._cooldown_str(cd_secs)

        if is_success:
            base_winnings = int(self.cog._rng.randint(r_min, r_max) * tier_mult * self.risk_multiplier)
            winnings = self.cog._apply_multiplier(base_winnings, multiplier)
            res = await self.cog.server_leaderboard.modify_currency(user_id, winnings)
            audit_result = await self.cog._record_audited_transaction(
                user_id=user_id, user_identity=identity, game_key="dispatch",
                amount_delta=winnings, balance_before=res["previous_balance"],
                balance_after=res["new_balance"], outcome="win",
            )
            await self.cog.server_leaderboard.record_game_result(user_id, "dispatch", True)
            final_embed = discord.Embed(
                title=f"✅ {mission['emoji']} Mission Success!",
                description=(
                    f"**{soldier['name']}** executed the mission flawlessly.\n\n"
                    f"💰 **+{winnings:,} Bucks** earned\n"
                    f"⏳ Operative on cooldown for **{cd_label}**"
                ),
                color=discord.Color.green(),
            )
            self.cog._append_penalty_notice(final_embed, multiplier, penalties)
            self.cog._append_rapid_gambling_warning(final_embed, audit_result["show_warning"])
            self.cog._append_audit_footer(final_embed, audit_result["audit_id"])
        else:
            losses = int(self.cog._rng.randint(p_min, p_max) * tier_mult * self.risk_multiplier)
            # allow_negative: dispatch penalty is intentional and bounded
            res = await self.cog.server_leaderboard.modify_currency(user_id, -losses, allow_negative=True)
            audit_result = await self.cog._record_audited_transaction(
                user_id=user_id, user_identity=identity, game_key="dispatch",
                amount_delta=-losses, balance_before=res["previous_balance"],
                balance_after=res["new_balance"], outcome="loss",
            )
            await self.cog.server_leaderboard.record_game_result(user_id, "dispatch", False)
            final_embed = discord.Embed(
                title=f"❌ {mission['emoji']} Mission Failed",
                description=(
                    f"Things went south. **{soldier['name']}** didn't make it out clean.\n\n"
                    f"💸 **-{losses:,} Bucks** lost in damages/bribes\n"
                    f"⏳ Operative on cooldown for **{cd_label}**"
                ),
                color=discord.Color.red(),
            )
            self.cog._append_rapid_gambling_warning(final_embed, audit_result["show_warning"])
            self.cog._append_audit_footer(final_embed, audit_result["audit_id"])

        await interaction.message.edit(embed=final_embed, view=None)

    async def on_timeout(self):
        self.clear_items()
        try:
            if hasattr(self, "message") and self.message:
                await self.message.edit(view=self)
        except discord.HTTPException:
            logger.debug("Failed to clear dispatch view on timeout", exc_info=True)


class EconomyResetConfirmView(discord.ui.View):
    """Two-stage confirmation flow for the !reseteconomy nuclear command.

    Stage 1: lists everything that will be wiped, "Continue" / "Cancel" buttons.
    Stage 2 (on Continue): final warning, "☠️ Reset" / "Cancel" buttons.
    On Reset: calls the cog's _execute_economy_reset to do the actual wipe.

    Only the user who invoked the command can click the buttons. Any other
    user gets an ephemeral "this isn't your command" message.
    """

    def __init__(self, cog, ctx):
        # 60s first timeout; stage 2 resets it below.
        super().__init__(timeout=60.0)
        self.cog = cog
        self.ctx = ctx
        self.message = None
        self._stage = 1
        self._finalized = False

    def _disable_all(self):
        for child in self.children:
            if hasattr(child, "disabled"):
                child.disabled = True

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.author.id:
            await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ Only the invoking ECONOMY_GOD may confirm this."),
                ephemeral=True,
            )
            return False
        return True

    @staticmethod
    def _build_stage_one_embed() -> discord.Embed:
        embed = discord.Embed(
            title="⚠️ ECONOMY RESET — confirmation 1 of 2",
            description=(
                "You are about to **zero out the entire bot economy**. "
                "This is irreversible. There is no backup. There is no undo."
            ),
            colour=discord.Colour.orange(),
        )
        embed.add_field(
            name="Will be wiped",
            value=(
                "• All wallet balances\n"
                "• Bank deposits, bonds, stock/crypto/commodity positions\n"
                "• Portfolio snapshots and transaction history\n"
                "• Every per-game win/loss/big-win counter\n"
                "• The entire gambling audit log\n"
                "• Every pet, pet slot, and pet battle state\n"
                "• All inventory items (rename tokens, crew, RPG items, etc.)\n"
                "• Lottery pot and outstanding tickets\n"
                "• Daily/quest/transfer/dispatch cooldown timestamps\n"
                "• Active spam penalties and farm-cooldown trackers"
            ),
            inline=False,
        )
        embed.add_field(
            name="Will be preserved",
            value=(
                "• Social score\n"
                "• RPG level, XP, stat points, perks, quest progress\n"
                "• Voice time and heard-message counters (activity trackers)\n"
                "• Strike counts and enforcement audit\n"
                "• Music queues, allowed-channel config, game enable/disable"
            ),
            inline=False,
        )
        embed.set_footer(text="Click Continue to advance to the final confirmation. 60s timeout.")
        return embed

    @staticmethod
    def _build_stage_two_embed() -> discord.Embed:
        embed = discord.Embed(
            title="☠️ ECONOMY RESET — FINAL CONFIRMATION",
            description=(
                "**Last chance.**\n\n"
                "Click **☠️ Reset** to execute the wipe. This cannot be undone "
                "and there is no backup. Every player's wallet, bank, investments, "
                "pets, and audit history go to zero the moment you click.\n\n"
                "Click Cancel if you need to think about it."
            ),
            colour=discord.Colour.red(),
        )
        embed.set_footer(text="30s timeout. After that, you'll need to re-run !reseteconomy.")
        return embed

    @discord.ui.button(label="Continue", style=discord.ButtonStyle.primary)
    async def continue_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self._stage != 1 or self._finalized:
            return
        self._stage = 2
        # Swap out the view's buttons for the final-confirmation pair. Clearing
        # and re-adding is simpler than toggling visibility.
        self.clear_items()
        reset_btn = discord.ui.Button(label="☠️ Reset", style=discord.ButtonStyle.danger)
        reset_btn.callback = self._final_reset_callback
        self.add_item(reset_btn)
        cancel_btn = discord.ui.Button(label="Cancel", style=discord.ButtonStyle.secondary)
        cancel_btn.callback = self._cancel_callback
        self.add_item(cancel_btn)
        # Tighten the timeout window for stage 2.
        self.timeout = 30.0
        await safe_edit_interaction_message(
            interaction,
            embed=self._build_stage_two_embed(),
            view=self,
        )

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._cancel_callback(interaction)

    async def _cancel_callback(self, interaction: discord.Interaction):
        if self._finalized:
            return
        self._finalized = True
        self._disable_all()
        embed = discord.Embed(
            title="Cancelled",
            description="Economy reset aborted. Nothing was changed.",
            colour=discord.Colour.light_grey(),
        )
        await safe_edit_interaction_message(interaction, embed=embed, view=self)
        self.stop()

    async def _final_reset_callback(self, interaction: discord.Interaction):
        if self._stage != 2 or self._finalized:
            return
        self._finalized = True
        self._disable_all()
        # Acknowledge immediately so we don't hit the 3s interaction deadline
        # while the wipe runs.
        try:
            await interaction.response.defer()
        except discord.InteractionResponded:
            pass
        except discord.HTTPException:
            logger.debug("Reset defer failed; proceeding anyway", exc_info=True)

        try:
            summary = await self.cog._execute_economy_reset(self.ctx.author)
        except Exception:
            logger.exception("Economy reset failed during execution")
            embed = discord.Embed(
                title="❌ Reset failed",
                description=(
                    "Something went wrong mid-wipe. Check the logs and verify state "
                    "manually — some surfaces may have been partially reset. "
                    "Do NOT re-run blindly."
                ),
                colour=discord.Colour.red(),
            )
            try:
                await interaction.edit_original_response(embed=embed, view=self)
            except discord.HTTPException:
                pass
            self.stop()
            return

        embed = self.cog._build_reset_result_embed(summary, self.ctx.author)
        try:
            await interaction.edit_original_response(embed=embed, view=self)
        except discord.HTTPException:
            if self.message:
                try:
                    await self.message.edit(embed=embed, view=self)
                except discord.HTTPException:
                    pass
        self.stop()

    async def on_timeout(self):
        if self._finalized:
            return
        self._finalized = True
        self._disable_all()
        embed = discord.Embed(
            title="⏱️ Timed out",
            description="Economy reset confirmation timed out. Nothing was changed.",
            colour=discord.Colour.light_grey(),
        )
        try:
            if self.message:
                await self.message.edit(embed=embed, view=self)
        except discord.HTTPException:
            logger.debug("Reset timeout edit failed", exc_info=True)


class Leaderboard(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._rng = create_rng()
        self.server_leaderboard = ServerLeaderboard()
        self.gambling_audit = GamblingAudit()
        self.game_mgmt = GameMgmt()
        self.achievement_mgr = AchievementManager()
        # Steam linking (data boundary shared with the Activity API via self.lb):
        # the JSON store maps discord uid -> SteamID64; the API client resolves
        # vanity names + fetches owned games (needs STEAM_API_KEY; degrades cleanly).
        self.steam_links = SteamLinks()
        self.steam_api = SteamAPI()
        self._last_heard_message_at = {}
        self._voice_session_started_at = {}
        self._voice_tracking_task = None
        self._gamestats_cache = {
            "entries": [],
            "refreshed_at": 0.0,
        }
        self._gamestats_cache_lock = asyncio.Lock()
        self._cooldown_violations: dict[int, list[float]] = {}
        self._cmd_flood_timestamps: dict[int, list[float]] = {}
        self._cmd_flood_penalised: set[int] = set()  # users with active flood penalty (suppress repeat warnings)
        self._cmd_flood_last_allowed: dict[int, float] = {}  # last allowed command timestamp during throttle
        self._cmd_flood_last_warn: dict[int, float] = {}    # last throttle-warning timestamp (one per window)
        self._insult_cooldowns: dict[int, float] = {}
        self._cog_loaded_at = datetime.datetime.now(datetime.timezone.utc)
        # Shop expansion state (in-memory)
        self._active_pact: dict | None = None      # server-wide Pandora's Pact event
        self._echo_buffer: dict[int, list[str]] = {}  # user_id -> rolling list of recent message contents
        self._echo_last_post_date: dict[int, str] = {}  # in-memory per-day echo dedupe
        self._loan_default_task: asyncio.Task | None = None  # background scan for loan defaults
        # RPG gambling XP tracking (in-memory, resets on restart)
        self._gambling_xp_tracker: dict[int, tuple] = {}   # user_id -> (window_start, xp_awarded)
        self._loss_streak: dict[int, int] = {}              # user_id -> consecutive loss count
        self._broke_gambling_counter: dict[int, tuple] = {} # user_id -> (window_start, loss_count)

    async def cog_unload(self):
        # Close the Steam API's aiohttp session (lazily created; no-op if unused).
        try:
            await self.steam_api.close()
        except Exception:
            logger.exception("Failed to close Steam API session on unload")

    async def _send_response(self, ctx, *args, **kwargs):
        """Send a response that optionally replies to the user's command.
        
        If REPLY_TO_COMMANDS is True, sends as an inline reply; otherwise sends normally.
        Accepts all parameters that ctx.send() accepts.
        """
        if args and isinstance(args[0], str) and kwargs.get("embed") is None:
            kwargs["embed"] = build_status_embed(args[0])
            args = args[1:]

        if isinstance(kwargs.get("content"), str) and kwargs.get("embed") is None:
            kwargs["embed"] = build_status_embed(kwargs.pop("content"))

        if REPLY_TO_COMMANDS:
            return await ctx.reply(*args, **kwargs)
        return await ctx.send(*args, **kwargs)

    # ------------------------------------------------------------------
    # Wager deduction helper
    # ------------------------------------------------------------------

    async def _deduct_and_audit_wager(self, ctx, game_key: str, bet: int) -> dict:
        """Deduct a wager and immediately record it in the audit log.

        Returns the same dict as ``modify_currency``.  On failure the dict
        contains ``success=False`` and no audit entry is recorded.  On success
        a ``wager_placed`` audit entry is created so the bet deduction always
        has a paper trail even if the game view fails to send or the game
        crashes before resolution.  Aggregate calculations (``!house``,
        ``!gamestats``) filter out ``wager_placed`` entries to avoid
        double-counting with the resolution entry.
        """
        deduct_result = await self.server_leaderboard.modify_currency(ctx.author.id, -bet)
        if not deduct_result["success"]:
            return deduct_result
        await self._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=self._get_audit_identity(ctx.author),
            game_key=game_key,
            amount_delta=-bet,
            balance_before=deduct_result['previous_balance'],
            balance_after=deduct_result['new_balance'],
            outcome="wager_placed",
        )
        return deduct_result

    # ------------------------------------------------------------------
    # Penalty helpers
    # ------------------------------------------------------------------

    async def _get_winnings_multiplier(self, user_id: int) -> tuple[float, list[dict]]:
        """Return (effective_multiplier, penalty_list) for a user's gambling winnings.

        Penalty multipliers (< 1.0) reduce winnings due to social score or spam.
        RPG stat bonuses (luck, degenerate) are **not** applied to gambling — removed
        2026-04-11 per ECONOMY_GODS review. They were accidentally pushing near-breakeven
        skill games (blackjack, video poker 9/6) to player-positive EV, which created
        the primary farming vector. Luck and degenerate still affect RPG quests;
        luck still affects the daily claim and the lottery payout.
        """
        return await self.server_leaderboard.get_winnings_multiplier(user_id)

    def _apply_multiplier(self, base_amount: int, multiplier: float) -> int:
        """Scale base_amount by multiplier.

        Handles penalties (multiplier < 1.0) and RPG stat bonuses (multiplier > 1.0).
        Also layers the active 🍀 Lucky Hour Pact event (+20% to wins) when relevant.
        Returns base_amount unchanged for the exact 1.0 case with no pact bonus.
        """
        pact = self.get_active_pact() if hasattr(self, "get_active_pact") else None
        pact_bonus = 1.2 if (pact and pact.get("event_key") == "lucky_hour") else 1.0
        effective = multiplier * pact_bonus
        if effective == 1.0:
            return base_amount
        return max(0, int(base_amount * effective))

    def _record_cooldown_violation(self, user_id: int) -> bool:
        """Record one cooldown violation and return True if the spam threshold was reached."""
        now = time.time()
        violations = self._cooldown_violations.setdefault(user_id, [])
        cutoff = now - RAPID_SPAM_COOLDOWN_WINDOW_SECONDS
        violations[:] = [t for t in violations if t >= cutoff]
        violations.append(now)
        return len(violations) >= RAPID_SPAM_COOLDOWN_THRESHOLD

    async def _check_and_maybe_apply_spam_penalty(self, user_id: int) -> bool:
        """Apply the rapid-spam penalty if the violation threshold was hit.

        Returns True when the penalty was freshly applied this call.
        """
        if self._record_cooldown_violation(user_id):
            await self.server_leaderboard.set_timed_winnings_penalty(
                user_id, RAPID_SPAM_PENALTY_MULTIPLIER, RAPID_SPAM_PENALTY_DURATION_SECONDS
            )
            self._cooldown_violations[user_id] = []
            return True
        return False

    def _select_random_gambling_warning(self) -> tuple[str, str]:
        """Return a randomly chosen quick gambling warning title and message."""
        if not RAPID_GAMBLING_WARNINGS:
            return (
                "Slow Down, High Roller",
                "You have logged more than 50 gambling results in the last hour. The casino recommends touching grass.",
            )
        selected = self._rng.choice(RAPID_GAMBLING_WARNINGS)
        return selected["name"], selected["value"]

    @staticmethod
    def _append_penalty_notice(embed: discord.Embed, multiplier: float, penalties: list[dict]):
        """Add a multiplier notice to an embed for penalties (< 1.0) or RPG bonuses (> 1.0)."""
        if multiplier < 1.0 and penalties:
            effective_pct = int(multiplier * 100)
            lines = [f"**Effective rate: {effective_pct}% of normal winnings**"]
            for p in penalties:
                if p["type"] == "negative_social_score":
                    lines.append(
                        f"📉 Negative social score ({p['social_score']})"
                    )
                elif p["type"] == "cmd_flood":
                    rem = p["remaining_seconds"]
                    mins, secs = divmod(rem, 60)
                    time_str = f"{mins}m {secs}s" if mins else f"{secs}s"
                    lines.append(
                        f"\U0001F6A8 Command-flood penalty (expires in {time_str})"
                    )
                elif p["type"] == "rapid_spam":
                    rem = p["remaining_seconds"]
                    mins, secs = divmod(rem, 60)
                    time_str = f"{mins}m {secs}s" if mins else f"{secs}s"
                    lines.append(
                        f"⚠️ Cooldown-spam penalty (expires in {time_str})"
                    )
            if lines:
                embed.add_field(
                    name="🔻 Winnings Penalty Active",
                    value="\n".join(lines),
                    inline=False,
                )
        elif multiplier > 1.0:
            bonus_pct = round((multiplier - 1.0) * 100, 1)
            # Strip trailing .0 for clean display
            bonus_str = f"{bonus_pct:g}"
            embed.add_field(
                name="🍀 RPG Bonus Active",
                value=f"**+{bonus_str}% winnings** from Luck & Degenerate stats",
                inline=False,
            )

    # ------------------------------------------------------------------

    @staticmethod
    def _append_audit_footer(embed: discord.Embed, audit_id: str):
        embed.set_footer(text=f"Transaction ID: {audit_id}")

    def _append_rapid_gambling_warning(self, embed: discord.Embed, should_warn: bool):
        if not should_warn:
            return
        name, value = self._select_random_gambling_warning()
        embed.add_field(
            name=name,
            value=value,
            inline=False,
        )

    async def _get_cached_audit_entries(self, max_age_seconds: int = 30 * 24 * 3600) -> list[dict]:
        """Return audit entries cached for a short window to reduce repeated disk reads."""
        now = time.time()
        async with self._gamestats_cache_lock:
            if self._gamestats_cache["entries"] and (now - self._gamestats_cache["refreshed_at"] < 10):
                return self._gamestats_cache["entries"]

            since = max(0, now - int(max_age_seconds))
            entries = await self.gambling_audit.get_entries_since(since)
            self._gamestats_cache["entries"] = entries
            self._gamestats_cache["refreshed_at"] = now
            return entries

    @staticmethod
    def _summarize_audit_entries(entries: list[dict]) -> dict:
        # Non-gambling game keys (voice time, bank transactions, shop, admin
        # actions) are filtered out of gamestats so the per-game breakdown
        # and win rate only reflect actual gambling activity. These entries
        # still live in the audit log and are looked up by !audit <id>.
        from utils.GamblingAudit import GamblingAudit
        non_gambling = GamblingAudit._NON_GAMBLING_KEYS

        total = 0
        win = 0
        loss = 0
        other = 0
        game_breakdown: dict[str, dict[str, int]] = {}

        for entry in entries:
            game = str(entry.get("game", "unknown")).lower()
            if game in non_gambling:
                continue
            outcome = str(entry.get("outcome", "unknown")).lower()
            if outcome == "wager_placed":
                continue  # Wager entries are paired with resolution entries; skip to avoid double-counting

            total += 1
            if outcome == "win" or outcome.startswith("win_"):
                win += 1
                result_key = "win"
            elif outcome == "loss" or outcome.startswith("loss_"):
                loss += 1
                result_key = "loss"
            else:
                other += 1
                result_key = "other"

            game_stats = game_breakdown.setdefault(
                game,
                {"total": 0, "win": 0, "loss": 0, "other": 0},
            )
            game_stats["total"] += 1
            game_stats[result_key] += 1

        effective = win + loss
        win_rate = (win / effective * 100.0) if effective > 0 else 0.0

        return {
            "total": total,
            "win": win,
            "loss": loss,
            "other": other,
            "win_rate": win_rate,
            "games": game_breakdown,
        }

    @staticmethod
    def _render_audit_summary(summary: dict) -> str:
        if summary["total"] == 0:
            return "No transactions in this period."

        game_emojis = {
            "gamble": "🎲", "roulette": "🎰", "trivia": "🧠", "triviaall": "🌐",
            "aitrivia": "🤖", "aitriviaall": "🤖",
            "bank_deposit": "🏦", "bank_withdrawal": "🏦",
            "quest": "⚔️", "dispatch": "🗺️", "craps": "🎲", "slots": "🎰", "highlow": "🃏", "poker": "♠️",
            "blackjack": "🃏", "coinflip": "🪙", "war": "⚔️", "numguess": "🔢",
            "pickdoor": "🚪", "horserace": "🏇", "keno": "🎱", "videopoker": "🃏",
            "mines": "💣", "plinko": "📍", "hangman": "🔤", "lottery": "🎟️", "shop": "🛒",
            "rpgquest": "🐉", "jeffprady": "📺",
            "baccarat": "🃏", "scratch": "🎫", "xtremeholdem": "♠️",
            "paigow": "🀄", "sicbo": "🎲", "wheel": "🎡",
            "threecardpoker": "🃏", "caribbeanstud": "🏝️", "letitride": "🎰",
            "owquiz": "🎮", "fortnitequiz": "🛒",
            "pets": "🐾", "pet_battle": "🐾", "pet_shop": "🥚",
            "duel": "⚔️", "wordle": "📝", "gift": "🎁",
            "activity_earn": "🎮",
            "visualxtremeholdem": "🎮", "visualpoker": "🎮", "drivingsim": "🏎️",
            "visualcoinflip": "🪙", "visualvideopoker": "🃏",
            "visualblackjack": "🃏", "visualslots": "🎰", "visualhighlow": "🔼",
            "visualhorserace": "🏇",
            "visualwar": "⚔️", "visualbaccarat": "🃏", "visualroulette": "🎡",
            "visualkeno": "🎱", "visualplinko": "📍", "visualmines": "💣",
            "wavelength": "🌈", "cribbage": "📌", "ginrummy": "🍸", "risk": "🗺️",
            "liarsdice": "🎲", "battleship": "🚢", "pettourney": "🏆", "horselive": "🏇",
            "tower": "🗼", "solitaire": "🃏", "puzzle2048": "🔢",
            "imposter": "🕵️", "pokertourney": "🏆", "codenames": "🔤", "gauntlet": "🎪",
            "wrestling": "🤼", "royale": "🔫", "prophunt": "🎭", "crossy": "🐔",
            "dogbowl": "🎳", "orbital_golf": "🌌",
            "aimtrainer": "🎯", "apologies": "🎯",
        }

        other_str = f" · ↔️ {summary['other']} other" if summary["other"] > 0 else ""
        lines = [
            f"**{summary['total']}** transactions — ✅ {summary['win']} / ❌ {summary['loss']}{other_str} · **{summary['win_rate']:.1f}%** win rate",
        ]

        for game, g in sorted(summary["games"].items(), key=lambda kv: (-kv[1]["total"], kv[0])):
            effective = g["win"] + g["loss"]
            game_win_rate = (g["win"] / effective * 100.0) if effective > 0 else 0.0
            emoji = game_emojis.get(game, "🎮")
            other_part = f" ↔️{g['other']}" if g["other"] > 0 else ""
            lines.append(
                f"{emoji} **{game.capitalize()}**: ✅{g['win']} ❌{g['loss']}{other_part} ({game_win_rate:.1f}%)"
            )

        return _truncate("\n".join(lines), _FIELD_VALUE_MAX)

    @commands.hybrid_command(name='ping')
    async def ping(self, ctx):
        """Check if the bot is alive and show round-trip latency."""
        ws_latency = round(self.bot.latency * 1000)
        sent = ctx.message.created_at
        msg = await ctx.send(embed=discord.Embed(
            title="Pong!",
            description="Measuring...",
            colour=discord.Colour.green(),
        ))
        rt = round((msg.created_at - sent).total_seconds() * 1000)
        embed = discord.Embed(title="🏓 Pong!", colour=discord.Colour.green())
        embed.add_field(name="WebSocket", value=f"`{ws_latency}ms`", inline=True)
        embed.add_field(name="Round-trip", value=f"`{rt}ms`", inline=True)
        await msg.edit(embed=embed)
        logger.info("Ping from %s (ID: %s) — WS: %dms, RT: %dms", ctx.author, ctx.author.id, ws_latency, rt)

    # Defined period presets for gamestats — name → (label, seconds) windows to show
    _GAMESTATS_PERIODS = {
        "hour":  [("Last minute", 60), ("Last 30 minutes", 30 * 60), ("Last hour", 3600)],
        "day":   [("Last hour", 3600), ("Last 6 hours", 6 * 3600), ("Last day", 86400)],
        "week":  [("Last day", 86400), ("Last 3 days", 3 * 86400), ("Last week", 7 * 86400)],
        "month": [("Last week", 7 * 86400), ("Last 2 weeks", 14 * 86400), ("Last month", 30 * 86400)],
    }
    _GAMESTATS_DEFAULT_WINDOWS = [("Last hour", 3600), ("Last day", 86400)]

    @commands.command(name="weekly", aliases=["recap"])
    async def weekly_cmd(self, ctx, member: discord.Member | None = None):
        """Show your weekly stats recap — P&L, best/worst game, and activity."""
        if not await self._ensure_allowed_channel(ctx):
            return

        target = member or ctx.author
        now = time.time()
        week_ago = now - 7 * 86400
        entries = await self.gambling_audit.get_entries_since(week_ago, user_id=target.id)

        if not entries:
            return await self._send_response(ctx, embed=build_status_embed(
                f"📊 No activity found for **{target.display_name}** this week."
            ))

        non_gambling_keys = self.gambling_audit._NON_GAMBLING_KEYS
        total_pnl = 0
        games_played = 0
        wins = 0
        losses = 0
        by_game: dict[str, dict] = {}
        best_single = None
        worst_single = None

        for entry in entries:
            if entry.get("invalidated"):
                continue
            game = entry.get("game", "unknown")
            if game in non_gambling_keys:
                continue
            outcome = entry.get("outcome", "")
            if outcome == "wager_placed":
                continue

            delta = int(entry.get("amount_delta", 0))
            total_pnl += delta
            games_played += 1

            is_win = outcome == "win" or outcome.startswith("win_")
            is_loss = outcome == "loss" or outcome.startswith("loss_")
            if is_win:
                wins += 1
            if is_loss:
                losses += 1

            if game not in by_game:
                by_game[game] = {"pnl": 0, "count": 0, "wins": 0}
            by_game[game]["pnl"] += delta
            by_game[game]["count"] += 1
            if is_win:
                by_game[game]["wins"] += 1

            if best_single is None or delta > best_single["amount_delta"]:
                best_single = entry
            if worst_single is None or delta < worst_single["amount_delta"]:
                worst_single = entry

        pnl_emoji = "📈" if total_pnl >= 0 else "📉"
        pnl_sign = "+" if total_pnl >= 0 else ""
        win_rate = (wins / games_played * 100) if games_played > 0 else 0

        embed = discord.Embed(
            title=f"📊 {target.display_name}'s Weekly Recap",
            colour=discord.Colour.green() if total_pnl >= 0 else discord.Colour.red(),
        )
        embed.add_field(
            name=f"{pnl_emoji} Net P&L",
            value=f"**{pnl_sign}{total_pnl:,}** Bucks",
            inline=True,
        )
        embed.add_field(
            name="🎮 Games Played",
            value=f"**{games_played:,}**",
            inline=True,
        )
        embed.add_field(
            name="📈 Win Rate",
            value=f"**{win_rate:.1f}%** ({wins}W / {losses}L)",
            inline=True,
        )

        if by_game:
            sorted_games = sorted(by_game.items(), key=lambda kv: kv[1]["pnl"], reverse=True)
            best_game = sorted_games[0]
            worst_game = sorted_games[-1]
            g_sign = "+" if best_game[1]["pnl"] >= 0 else ""
            embed.add_field(
                name="🏆 Best Game",
                value=f"**{best_game[0].capitalize()}** ({g_sign}{best_game[1]['pnl']:,}, {best_game[1]['count']} plays)",
                inline=True,
            )
            if len(sorted_games) > 1:
                w_sign = "+" if worst_game[1]["pnl"] >= 0 else ""
                embed.add_field(
                    name="💀 Worst Game",
                    value=f"**{worst_game[0].capitalize()}** ({w_sign}{worst_game[1]['pnl']:,}, {worst_game[1]['count']} plays)",
                    inline=True,
                )

        if best_single and best_single.get("amount_delta", 0) > 0:
            embed.add_field(
                name="🎯 Biggest Win",
                value=f"**+{best_single['amount_delta']:,}** in {best_single.get('game', '?').capitalize()}",
                inline=True,
            )
        if worst_single and worst_single.get("amount_delta", 0) < 0:
            embed.add_field(
                name="💸 Biggest Loss",
                value=f"**{worst_single['amount_delta']:,}** in {worst_single.get('game', '?').capitalize()}",
                inline=True,
            )

        unique_games = len(by_game)
        embed.set_footer(text=f"{unique_games} different game(s) played this week")
        await self._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='gamestats')
    @app_commands.describe(period_or_target="Time period (hour/day/week/month) or @user/me", target="@user when period is specified")
    async def gamestats(self, ctx, period_or_target: str | None = None, target: str | None = None):
        """Show game win/loss stats over recent time windows for the server or a specific user."""
        if not await self._ensure_allowed_channel(ctx):
            return

        p = ctx.clean_prefix
        period_keys = list(self._GAMESTATS_PERIODS.keys())

        if period_or_target and period_or_target.lower() == "help":
            embed = discord.Embed(
                title="🎮 GameStats Help",
                description="See per-window transaction counts and win/loss rates across games.",
                colour=discord.Colour.blurple(),
            )
            embed.add_field(
                name="Usage",
                value=(
                    f"`{p}gamestats` — Quick summary (last hour & day)\n"
                    f"`{p}gamestats <period>` — Detailed view for a time period\n"
                    f"`{p}gamestats <period> me` — Your stats for a period\n"
                    f"`{p}gamestats <period> @user` — Another member's stats\n"
                    f"`{p}gamestats me` — Quick summary for yourself\n"
                    f"`{p}gamestats help` — This help text"
                ),
                inline=False,
            )
            embed.add_field(
                name="Periods",
                value=" · ".join(f"`{k}`" for k in period_keys),
                inline=False,
            )
            embed.add_field(
                name="Notes",
                value="Data is cached for 10 seconds to preserve performance on busy servers.",
                inline=False,
            )
            return await self._send_response(ctx, embed=embed)

        # Parse arguments: figure out which is the period and which is the target
        period = None
        target_str = target  # may be None

        if period_or_target:
            low = period_or_target.lower()
            if low in self._GAMESTATS_PERIODS:
                period = low
            else:
                # Not a period — treat as target; target arg should be None
                target_str = period_or_target

        windows = self._GAMESTATS_PERIODS.get(period) if period else self._GAMESTATS_DEFAULT_WINDOWS
        max_seconds = max(dur for _, dur in windows)

        # Resolve target user
        target_user_id = None
        scope_name = "Server-wide"

        if target_str:
            if target_str.lower() == "me":
                target_user_id = ctx.author.id
                scope_name = ctx.author.display_name
            else:
                try:
                    member = await commands.MemberConverter().convert(ctx, target_str)
                    target_user_id = member.id
                    scope_name = member.display_name
                except commands.BadArgument:
                    return await self._send_response(
                        ctx,
                        f"❌ Invalid target or period. Use `{p}gamestats help` to see usage.",
                    )

        now = time.time()
        entries = await self._get_cached_audit_entries(max_seconds)
        if target_user_id is not None:
            entries = [e for e in entries if int(e.get("user_id", 0)) == target_user_id]

        period_label = f" ({period})" if period else ""
        embed = discord.Embed(
            title=f"🎮 Game Stats — {scope_name}{period_label}",
            colour=discord.Colour.blue(),
            timestamp=datetime.datetime.now(datetime.timezone.utc),
        )

        gamestats_fields = []
        for label, duration in windows:
            window_entries = [
                e for e in entries if float(e.get("timestamp_unix", 0.0)) >= now - duration
            ]
            summary = self._summarize_audit_entries(window_entries)
            value = self._render_audit_summary(summary)
            gamestats_fields.append((label, value, False))

        safe_add_fields(embed, gamestats_fields)
        hint = f"Use `{p}gamestats help` for more periods and options."
        embed.set_footer(text=hint)
        await self._send_response(ctx, embed=embed)

    @commands.command(name='house', aliases=['houseprofit', 'casinoprofit'])
    async def house(self, ctx):
        """Show how much money the house has won/lost from all gambling."""
        if not await self._ensure_allowed_channel(ctx):
            return

        import time as _time
        since = _time.time() - 31 * 86400  # 31-day retention window
        data = await self.gambling_audit.get_house_profit(since)

        embed = discord.Embed(title="🏛️ House Profit Report", colour=discord.Colour.dark_gold())
        embed.description = f"Tracking **{data['total_transactions']:,}** gambling transactions over the last 31 days."

        # Collected / dispersed / net
        collected = data['house_collected']
        dispersed = data['house_dispersed']  # negative value
        profit = data['house_profit']
        embed.add_field(name="💰 Total House Collected", value=f"**+{collected:,}** Bucks", inline=True)
        embed.add_field(name="💸 Total House Dispersed", value=f"**{dispersed:,}** Bucks", inline=True)
        if profit > 0:
            embed.add_field(name="📈 Net House Profit", value=f"**+{profit:,}** Bucks", inline=False)
        elif profit < 0:
            embed.add_field(name="📉 Net House Profit", value=f"**{profit:,}** Bucks (players winning!)", inline=False)
        else:
            embed.add_field(name="↔️ Net House Profit", value="**Break even**", inline=False)

        # By game breakdown (top 10 by absolute net profit) — table format
        if data['by_game']:
            sorted_games = sorted(data['by_game'].items(), key=lambda x: abs(x[1]['net']), reverse=True)[:10]
            game_display = {
                "blackjack": "🃏 Blackjack", "roulette": "🎰 Roulette", "slots": "🎰 Slots",
                "videopoker": "🃏 Video Poker", "mines": "💣 Mines", "horserace": "🏇 Horse Race",
                "coinflip": "🪙 Coin Flip", "craps": "🎲 Craps", "highlow": "🔢 High-Low",
                "hangman": "📝 Hangman", "scratch": "🎫 Scratch", "plinko": "📍 Plinko",
                "keno": "🎱 Keno", "baccarat": "🃏 Baccarat", "war": "⚔️ War",
                "numguess": "🔢 Num Guess", "pickdoor": "🚪 Pick Door", "sicbo": "🎲 Sic Bo",
                "wheel": "🎡 Wheel", "xtremeholdem": "♠️ Xtreme Hold'em", "paigow": "🀄 Pai Gow",
                "gamble": "🎲 Gamble", "poker": "♠️ Poker", "lottery": "🎟️ Lottery",
                "threecardpoker": "🃏 Three Card", "caribbeanstud": "🃏 Caribbean Stud",
                "letitride": "🃏 Let It Ride", "hot_streak_bonus": "🔥 Hot Streak",
                "trivia": "🧠 Trivia", "triviaall": "🌐 Trivia All",
                "aitrivia": "🤖 AI Trivia", "aitriviaall": "🤖 AI Trivia All",
                "quest": "⚔️ Quest", "rpgquest": "⚔️ RPG Quest",
                "dispatch": "🗺️ Dispatch", "jeffprady": "📺 Jeff Prady",
            }
            # Build a code-block table for aligned columns
            header = f"{'Game':<18} {'Collected':>11} {'Dispersed':>11} {'Net':>11}"
            sep = "─" * len(header)
            rows = [header, sep]
            for game, gdata in sorted_games:
                name = game_display.get(game, game.title())
                # Strip emoji prefix for the table to keep alignment
                short_name = name.split(" ", 1)[-1] if name and name[0] not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" else name
                c = f"+{gdata['collected']:,}" if gdata['collected'] else "0"
                d = f"{gdata['dispersed']:,}" if gdata['dispersed'] else "0"
                n = f"+{gdata['net']:,}" if gdata['net'] > 0 else f"{gdata['net']:,}" if gdata['net'] < 0 else "0"
                rows.append(f"{short_name:<18} {c:>11} {d:>11} {n:>11}")
            embed.add_field(name="By Game", value=f"```\n" + "\n".join(rows) + "\n```", inline=False)

        # Top losers (players who lost the most — negative delta = house profit)
        if data['by_user']:
            sorted_users = sorted(data['by_user'].items(), key=lambda x: x[1]['delta'])
            top_losers = [(uid, info) for uid, info in sorted_users if info['delta'] < 0][:5]
            top_winners = [(uid, info) for uid, info in reversed(sorted_users) if info['delta'] > 0][:5]

            if top_losers:
                loser_lines = []
                for i, (uid, info) in enumerate(top_losers, 1):
                    loser_lines.append(f"{i}. **{info['display_name']}** — {info['delta']:,} ({info['games']} games)")
                embed.add_field(name="🏚️ Biggest Losers to the House", value="\n".join(loser_lines), inline=True)

            if top_winners:
                winner_lines = []
                for i, (uid, info) in enumerate(top_winners, 1):
                    winner_lines.append(f"{i}. **{info['display_name']}** — +{info['delta']:,} ({info['games']} games)")
                embed.add_field(name="🤑 Biggest Winners vs the House", value="\n".join(winner_lines), inline=True)

        embed.set_footer(text="Data from gambling audit log (31-day retention)")
        await self._send_response(ctx, embed=embed)

    @staticmethod
    def _get_audit_identity(user: discord.abc.User | discord.Member | None) -> dict:
        if user is None:
            return {
                "username": None,
                "display_name": None,
                "global_name": None,
                "nickname": None,
            }

        return {
            "username": getattr(user, "name", None),
            "display_name": getattr(user, "display_name", None),
            "global_name": getattr(user, "global_name", None),
            "nickname": getattr(user, "nick", None),
        }

    @staticmethod
    def _get_audit_identity_from_entry(entry: dict) -> dict:
        return {
            "username": entry.get("username"),
            "display_name": entry.get("display_name"),
            "global_name": entry.get("global_name"),
            "nickname": entry.get("nickname"),
        }

    async def _maybe_award_gambling_xp(self, user_id: int, game_key: str, won: bool, balance_before: int) -> tuple:
        """Award RPG XP for gambling wins and track degenerate triggers.

        Returns (xp_awarded: int, degen_gained: bool).
        """
        from utils.rpg_stats import GAMBLING_XP_TABLE, GAMBLING_XP_HOURLY_CAP, _GAMBLING_XP_SOURCES, _DEGEN_TRACKING_GAMES

        if game_key not in _GAMBLING_XP_SOURCES and game_key not in _DEGEN_TRACKING_GAMES:
            return 0, False

        now = time.monotonic()
        xp_awarded = 0
        degen_gained = False

        # --- Award XP on wins (hourly cap) ---
        if won and game_key in _GAMBLING_XP_SOURCES:
            xp_per_win = GAMBLING_XP_TABLE.get(game_key, 0)
            if xp_per_win > 0:
                window_start, xp_so_far = self._gambling_xp_tracker.get(user_id, (now, 0))
                if now - window_start > 3600:
                    window_start, xp_so_far = now, 0
                if xp_so_far < GAMBLING_XP_HOURLY_CAP:
                    actual_xp = min(xp_per_win, GAMBLING_XP_HOURLY_CAP - xp_so_far)
                    xp_so_far += actual_xp
                    self._gambling_xp_tracker[user_id] = (window_start, xp_so_far)
                    await self.server_leaderboard.award_rpg_xp(user_id, actual_xp)
                    xp_awarded = actual_xp

        # --- Degen triggers ---
        if game_key in _DEGEN_TRACKING_GAMES:
            if not won:
                # Trigger 1: 5 consecutive losses
                streak = self._loss_streak.get(user_id, 0) + 1
                self._loss_streak[user_id] = streak
                if streak >= 5:
                    self._loss_streak[user_id] = 0
                    await self.server_leaderboard.modify_rpg_stat(user_id, "degenerate", 1)
                    degen_gained = True

                # Trigger 2: gambling while broke (< 500) and lose 3× in 1 hour
                if balance_before < 500:
                    w_start, count = self._broke_gambling_counter.get(user_id, (now, 0))
                    if now - w_start > 3600:
                        w_start, count = now, 0
                    count += 1
                    if count >= 3:
                        self._broke_gambling_counter[user_id] = (now, 0)
                        await self.server_leaderboard.modify_rpg_stat(user_id, "degenerate", 1)
                        degen_gained = True
                    else:
                        self._broke_gambling_counter[user_id] = (w_start, count)
            else:
                # Win resets consecutive loss streak
                self._loss_streak[user_id] = 0

        return xp_awarded, degen_gained

    async def _record_audited_transaction(
        self,
        *,
        user_id: int,
        user_identity: dict,
        game_key: str,
        amount_delta: int,
        balance_before: int,
        balance_after: int,
        outcome: str,
    ) -> dict:
        # Cooldown-only entries are informational — don't count against the persistent total.
        if outcome != "cooldown_no_outcome":
            await self.server_leaderboard.increment_gambling_transactions(user_id)
        result = await self.gambling_audit.record_result(
            user_id=user_id,
            username=user_identity.get("username"),
            display_name=user_identity.get("display_name"),
            global_name=user_identity.get("global_name"),
            nickname=user_identity.get("nickname"),
            game=game_key,
            amount_delta=amount_delta,
            balance_before=balance_before,
            balance_after=balance_after,
            outcome=outcome,
        )
        # Award RPG XP for gambling wins / track degenerate triggers
        won = outcome == "win" or outcome.startswith("win_")
        xp_gained, degen_gained = await self._maybe_award_gambling_xp(user_id, game_key, won, balance_before)
        result["rpg_xp_gained"] = xp_gained
        result["degen_gained"] = degen_gained
        return result

    async def check_achievements(self, ctx_or_channel, user: discord.Member | discord.User) -> list[dict]:
        """Evaluate achievements for a user and announce any new unlocks."""
        stats = await self.server_leaderboard.get_user_stats(user.id)
        rpg = await self.server_leaderboard.get_rpg_stats(user.id)
        ach_stats = build_achievement_stats(stats, rpg)
        newly = await self.achievement_mgr.evaluate(user.id, ach_stats)
        if newly:
            lines = [f"{a['emoji']} **{a['name']}** — {a['description']}" for a in newly]
            embed = discord.Embed(
                title=f"🏅 Achievement{'s' if len(newly) > 1 else ''} Unlocked!",
                description="\n".join(lines),
                colour=discord.Colour.gold(),
            )
            titles = [a["title"] for a in newly if a.get("title")]
            if titles:
                embed.set_footer(text=f"New title{'s' if len(titles) > 1 else ''} available: {', '.join(titles)} — use !title to equip")
            channel = getattr(ctx_or_channel, "channel", ctx_or_channel)
            try:
                await channel.send(content=user.mention, embed=embed)
            except Exception:
                pass
        return newly

    @staticmethod
    def _is_allowed_text_channel(channel) -> bool:
        if not ALLOWED_TEXT_CHANNEL_IDS:
            return True
        if channel is None:
            return False

        channel_id = getattr(channel, "id", None)
        parent_id = getattr(channel, "parent_id", None)
        return channel_id in ALLOWED_TEXT_CHANNEL_IDS or parent_id in ALLOWED_TEXT_CHANNEL_IDS

    @staticmethod
    def _is_high_roller_channel(channel) -> bool:
        """Check if a channel is a High Roller Club channel."""
        channel_id = getattr(channel, "id", None)
        return channel_id in HIGH_ROLLER_CHANNEL_IDS

    async def _ensure_high_roller_min_bet(self, source, amount: int) -> bool:
        """Enforce 500K minimum bet in the High Roller Club. Returns True if OK."""
        channel = getattr(source, "channel", None)
        if not self._is_high_roller_channel(channel):
            return True
        if amount < HIGH_ROLLER_MIN_BET:
            await self._send_response(
                source,
                f"❌ The **High Roller Club** requires a minimum bet of **{HIGH_ROLLER_MIN_BET:,}** Bucks!",
            )
            return False
        return True

    async def _ensure_not_high_roller_channel(self, source) -> bool:
        """Block non-gambling commands in the High Roller Club. Returns True if OK."""
        channel = getattr(source, "channel", None)
        if not self._is_high_roller_channel(channel):
            return True
        await self._send_response(
            source,
            "❌ This command is not available in the **High Roller Club**. This channel is for high-stakes gambling only!",
        )
        return False

    @staticmethod
    def _allowed_channel_hint() -> str:
        if not ALLOWED_TEXT_CHANNEL_IDS:
            return ""
        channel_mentions = ", ".join(f"<#{channel_id}>" for channel_id in ALLOWED_TEXT_CHANNEL_IDS)
        return f" Please use {channel_mentions}."

    @staticmethod
    def _format_record_line(label: str, record: dict) -> str:
        return (
            f"{label}: "
            f"{record['wins']}W-{record['losses']}L "
            f"({record['win_rate']:.1f}% W / {record['loss_rate']:.1f}% L)"
        )

    @staticmethod
    def _format_daily_reset_time() -> str:
        return f"{DAILY_RESET_HOUR % 24:02d}:{DAILY_RESET_MINUTE:02d}"

    @staticmethod
    def _paginate_text_lines(lines: list[str], max_chars: int = 3500) -> list[str]:
        pages: list[str] = []
        current_lines: list[str] = []
        current_length = 0

        for line in lines:
            line_length = len(line)
            projected_length = current_length + line_length + (1 if current_lines else 0)
            if current_lines and projected_length > max_chars:
                pages.append("\n".join(current_lines))
                current_lines = [line]
                current_length = line_length
            else:
                current_lines.append(line)
                current_length = projected_length

        if current_lines:
            pages.append("\n".join(current_lines))

        return pages

    async def _parse_audit_args(self, ctx, args: tuple) -> dict | None:
        """
        Parse !audit *args into a structured options dict.

        Returns {"help": True} when the user asked for help.
        Returns a full options dict on success:
            {
                "help": False,
                "member": ...,
                "limit": ...,
                "game_filter": ...,
                "outcome_filter": ...,
                "status_filter": ...,
            }
        Returns None when an unrecognised token is found (caller should show usage hint).

        Supported tokens (any order after optional target):
          me | @mention    → target user  (at most one)
          <integer>        → result limit (last one wins)
          game:<name>      → game filter
          outcome:<type>   → outcome filter
          status:<type>    → status filter (active|invalidated|all)
          help             → show help embed (only valid as first token)
        """
        if args and args[0].lower() == "help":
            return {"help": True}

        member = None
        limit = 10
        game_filter = None
        outcome_filter = None
        status_filter = None

        for token in args:
            # --- key:value filters ---
            if ":" in token:
                key, _, val = token.partition(":")
                key_lower = key.strip().lower()
                val_clean = val.strip().lower()
                if key_lower == "game":
                    game_filter = val_clean
                elif key_lower == "outcome":
                    outcome_filter = val_clean
                elif key_lower == "status":
                    if val_clean not in {"active", "invalidated", "all"}:
                        return None
                    status_filter = val_clean
                else:
                    return None  # unknown filter key
                continue

            # --- "me" shorthand ---
            if token.lower() == "me":
                if member is not None:
                    return None  # duplicate target
                member = ctx.author
                continue

            # --- plain integer → limit ---
            if token.isdigit():
                limit = int(token)
                continue

            # --- member mention or name ---
            try:
                resolved = await commands.MemberConverter().convert(ctx, token)
                if member is not None:
                    return None  # duplicate target
                member = resolved
                continue
            except commands.BadArgument:
                pass

            # Unrecognised token
            return None

        return {
            "help": False,
            "member": member,
            "limit": limit,
            "game_filter": game_filter,
            "outcome_filter": outcome_filter,
            "status_filter": status_filter,
        }

    @staticmethod
    def _build_audit_help_embed(prefix: str) -> discord.Embed:
        embed = discord.Embed(
            title="🔍 Audit Command — Usage Guide",
            description="View the server gambling transaction log. **Admin only.**",
            colour=discord.Colour.dark_teal(),
        )
        embed.add_field(
            name="Basic Usage",
            value=(
                f"`{prefix}audit` — Last 10 transactions server-wide\n"
                f"`{prefix}audit <limit>` — Last N transactions (max 100)\n"
                f"`{prefix}audit me` — Your own last 10 transactions\n"
                f"`{prefix}audit me <limit>` — Your own last N\n"
                f"`{prefix}audit @user` — A specific user's last 10\n"
                f"`{prefix}audit @user <limit>` — A specific user's last N"
            ),
            inline=False,
        )
        embed.add_field(
            name="Filters  *(append to any command above)*",
            value=(
                "`game:<name>` — Filter by game name\n"
                "➥ `gamble` · `roulette` · `blackjack` · `craps` · `slots` · `highlow` · `coinflip` · `war` · `numguess` · `pickdoor` · `horserace` · `keno` · `videopoker` · `mines` · `plinko` · `trivia` · `triviaall` · `quest` · `dispatch` · `poker` · `lottery` · `rpgquest` · `shop` · `transfer` · `admin_refund` · `admin_setbucks` · `admin_givebucks`\n\n"
                "`outcome:<type>` — Filter by outcome (prefix match)\n"
                "➥ `win` · `loss` · `push` · `timeout` · `exact` · `adjacent` · `miss` · `purchase` · `item_use` · `cooldown_no_outcome` · `transfer_out` · `transfer_in` · `refund_reversal` · `admin_override` · `admin_grant` · `invalidated`\n\n"
                "`status:<type>` — Filter by entry status\n"
                "➥ `active` · `invalidated` · `all`"
            ),
            inline=False,
        )
        embed.add_field(
            name="Examples",
            value=(
                f"`{prefix}audit 25` — Last 25 server-wide entries\n"
                f"`{prefix}audit me game:quest` — Your quest entries\n"
                f"`{prefix}audit @user 20 outcome:win` — A user's last 20 wins\n"
                f"`{prefix}audit game:gamble outcome:loss` — Recent gamble losses server-wide\n"
                f"`{prefix}audit me outcome:cooldown_no_outcome` — Your cooldown hits\n"
                f"`{prefix}audit game:lottery outcome:purchase` — Lottery ticket purchases\n"
                f"`{prefix}audit game:shop outcome:item_use` — Shop item activations\n"
                f"`{prefix}audit game:transfer` — Recent currency transfers\n"
                f"`{prefix}audit status:invalidated` — Refunded/invalidated entries\n"
                f"`{prefix}audit @user status:active` — Only refundable-style active entries"
            ),
            inline=False,
        )
        embed.set_footer(
            text="Filters can be combined freely and placed in any order after the target/limit."
        )
        return embed

    @staticmethod
    def _build_refund_help_embed(prefix: str) -> discord.Embed:
        embed = discord.Embed(
            title="Refund Command - Usage Guide",
            description="Reverse a single audited transaction by its ID. **Admin only.**",
            colour=discord.Colour.dark_teal(),
        )
        embed.add_field(
            name="Usage",
            value=(
                f"`{prefix}refund <audit_id> [reason]`\n"
                f"`{prefix}refunddryrun <audit_id>`\n"
                f"`{prefix}refund help`"
            ),
            inline=False,
        )
        embed.add_field(
            name="Behavior",
            value=(
                "- Reverses the original `amount_delta` exactly (win -> take back, loss -> return funds).\n"
                "- Marks the original transaction as invalidated so it cannot be refunded twice.\n"
                "- Creates a new audit row with outcome `refund_reversal` linked to the original ID."
            ),
            inline=False,
        )
        embed.add_field(
            name="Guardrails",
            value=(
                "- Refunding `admin_refund` / `refund_reversal` entries is blocked.\n"
                "- Invalidated entries cannot be refunded again.\n"
                "- Refunds that would overdraw the wallet fail (no forced negative balance)."
            ),
            inline=False,
        )
        embed.add_field(
            name="Examples",
            value=(
                f"`{prefix}refund A1B2C3D4 duplicate payout`\n"
                f"`{prefix}refunddryrun A1B2C3D4`\n"
                f"`{prefix}audit status:invalidated`"
            ),
            inline=False,
        )
        return embed

    @staticmethod
    def _normalize_audit_id(raw_audit_id: str | None) -> str | None:
        if raw_audit_id is None:
            return None
        normalized = raw_audit_id.strip().upper()
        if not re.fullmatch(r"[A-F0-9]{8}", normalized):
            return None
        return normalized

    @staticmethod
    def _refund_block_reason(target_entry: dict, refund_delta: int) -> str | None:
        target_game = str(target_entry.get("game", "")).lower()
        target_outcome = str(target_entry.get("outcome", "")).lower()

        if target_game == "admin_refund" or target_outcome == "refund_reversal":
            return "refund_chain"
        if target_outcome == "invalidated" or bool(target_entry.get("invalidated", False)):
            return "already_invalidated"
        if refund_delta == 0:
            return "zero_delta"
        return None

    async def _send_not_allowed_message(self, source, message: str):
        embed = build_status_embed(message, title="Not Allowed", colour=discord.Colour.red())
        if isinstance(source, discord.Interaction):
            await safe_send_interaction_message(source, embed=embed, ephemeral=True)
            return

        await source.send(embed=embed)

    @staticmethod
    def _resolve_source_member(source):
        if isinstance(source, discord.Interaction):
            return source.user if isinstance(source.user, discord.Member) else None
        return getattr(source, "author", None)

    async def _handle_invalid_channel_usage(self, source):
        member = self._resolve_source_member(source)
        if member is None:
            await self._send_not_allowed_message(
                source,
                "This bot can only be used in the allowed bot channels."
                f"{self._allowed_channel_hint()}",
            )
            return

        result = await self.server_leaderboard.register_invalid_music_usage(member.id)
        message = (
            "This bot can only be used in the allowed bot channels. "
            f"Strike {result['strikes']}/{result['max_strikes']}."
        )

        if result["penalty_applied"]:
            message = (
                "This bot can only be used in the allowed bot channels. "
                f"You reached {result['max_strikes']} strikes, so your social score was reduced by "
                f"{result['social_score_penalty']} to {result['social_score']}."
            )

            if member.voice and member.voice.channel:
                try:
                    await member.move_to(
                        None,
                        reason="Exceeded invalid bot channel usage strike limit.",
                    )
                    message += " You were disconnected from voice."
                except discord.HTTPException:
                    message += " I tried to disconnect you from voice, but Discord didn't let me. You're lucky."
        else:
            message += f" Social score: {result['social_score']}."

        message += self._allowed_channel_hint()

        await self._send_not_allowed_message(source, message)

    async def _ensure_allowed_channel(self, source) -> bool:
        channel = getattr(source, "channel", None)
        if self._is_allowed_text_channel(channel):
            return True

        await self._handle_invalid_channel_usage(source)
        return False

    @staticmethod
    def _is_admin_user(user_id: int) -> bool:
        return user_id in ADMIN_USER_IDS

    async def _check_game_enabled(self, ctx, game_key: str) -> bool:
        """Return True if the game is enabled. Sends an error and returns False if disabled."""
        if not self.game_mgmt.is_enabled(game_key):
            display = KNOWN_GAMES.get(game_key, game_key.title())
            await self._send_response(ctx, f"❌ **{display}** is currently disabled. Ask an admin to re-enable it.")
            return False
        return True

    async def _check_not_in_debt(self, ctx) -> bool:
        """Check if user has negative balance. Returns True if OK to play, False if in debt."""
        stats = await self.server_leaderboard.get_user_stats(ctx.author.id)
        balance = int(stats.get("currency", 0))
        if balance < 0:
            embed = discord.Embed(
                description=f"💸 You're in debt (**{balance:,}** bucks)! "
                            f"Play trivia or complete quests to earn your way back.",
                colour=discord.Colour.red()
            )
            await ctx.send(embed=embed, ephemeral=True)
            return False
        return True

    def _flood_throttle_status(self, user_id: int) -> str:
        """Check flood-throttle state for *user_id*.

        Returns:
            ``"ok"``    — not throttled, command may proceed.
            ``"warn"``  — throttled; first blocked attempt in this 5-s window (show message).
            ``"silent"``— throttled; already warned this window (drop silently).
        """
        if user_id not in self._cmd_flood_penalised:
            return "ok"
        now = time.time()
        last = self._cmd_flood_last_allowed.get(user_id, 0.0)
        if now - last >= CMD_FLOOD_THROTTLE_SECONDS:
            # Enough time has passed — allow this command
            self._cmd_flood_last_allowed[user_id] = now
            return "ok"
        # Still within the throttle window — have we already warned?
        warned_at = self._cmd_flood_last_warn.get(user_id, 0.0)
        if now - warned_at >= CMD_FLOOD_THROTTLE_SECONDS:
            self._cmd_flood_last_warn[user_id] = now
            return "warn"
        return "silent"

    async def _global_flood_throttle_check(self, ctx) -> bool:
        """Global bot check — blocks prefix commands from throttled users."""
        status = self._flood_throttle_status(ctx.author.id)
        if status == "ok":
            return True
        if status == "warn":
            try:
                await ctx.send(
                    f"🚫 You are rate-limited to **1 command every {CMD_FLOOD_THROTTLE_SECONDS} seconds**.",
                    delete_after=5,
                )
            except discord.HTTPException:
                pass
        return False

    async def cog_load(self):
        # Register a global check that throttles flood-penalised users (prefix commands)
        self.bot.add_check(self._global_flood_throttle_check)

        # Override the app-command tree's interaction_check to throttle slash commands too
        original_tree_check = self.bot.tree.interaction_check
        cog_ref = self  # prevent closure over self changing

        async def _tree_flood_check(interaction: discord.Interaction) -> bool:
            status = cog_ref._flood_throttle_status(interaction.user.id)
            if status == "ok":
                return await original_tree_check(interaction)
            # Throttled — interactions always need a response to avoid
            # Discord's "interaction failed" error
            try:
                if status == "warn":
                    await interaction.response.send_message(
                        f"🚫 You are rate-limited to **1 command every {CMD_FLOOD_THROTTLE_SECONDS} seconds**.",
                        ephemeral=True,
                    )
                else:
                    await interaction.response.defer(ephemeral=True)
            except discord.HTTPException:
                pass
            return False

        self.bot.tree.interaction_check = _tree_flood_check  # type: ignore[assignment]
        self._original_tree_check = original_tree_check

        async def _set_when_ready():
            await self.bot.wait_until_ready()
            self._initialize_active_voice_sessions()

            if self._voice_tracking_task is None or self._voice_tracking_task.done():
                self._voice_tracking_task = self.bot.loop.create_task(self._voice_tracking_loop())
            if self._loan_default_task is None or self._loan_default_task.done():
                self._loan_default_task = self.bot.loop.create_task(self._loan_default_loop())

        self.bot.loop.create_task(_set_when_ready())

    def cog_unload(self):
        if self._voice_tracking_task and not self._voice_tracking_task.done():
            self._voice_tracking_task.cancel()
        if self._loan_default_task and not self._loan_default_task.done():
            self._loan_default_task.cancel()
        # Restore original tree check and remove global bot check
        self.bot.remove_check(self._global_flood_throttle_check)
        if hasattr(self, "_original_tree_check"):
            self.bot.tree.interaction_check = self._original_tree_check  # type: ignore[assignment]

    async def _loan_default_loop(self):
        """Periodically scan for loans that passed their due date and apply the default penalty."""
        try:
            while not self.bot.is_closed():
                await asyncio.sleep(3600)  # check hourly
                try:
                    await self._sweep_loan_defaults()
                except Exception:
                    logger.exception("Loan default sweep crashed")
        except asyncio.CancelledError:
            return

    async def _sweep_loan_defaults(self):
        now = time.time()
        for user_key, entry in list(self.server_leaderboard._data.items()):
            buffs = entry.get("buffs") or {}
            owed = int(buffs.get("loan_owed", 0))
            due = float(buffs.get("loan_due_at", 0.0))
            if owed <= 0 or due <= 0.0 or due > now:
                continue
            user_id = int(user_key)
            # Default penalty: lose SHOP_LOAN_DEFAULT_SOCIAL_PCT of social score, lock for 30 days,
            # zero out the loan (bot eats the debt — the social hit is the consequence).
            social_now = int(entry.get("social_score", 0))
            loss = int(abs(social_now) * SHOP_LOAN_DEFAULT_SOCIAL_PCT) if social_now != 0 else 0
            if loss > 0:
                await self.server_leaderboard.modify_social_score(user_id, -loss)
            await self.server_leaderboard.set_buff(
                user_id,
                loan_owed=0,
                loan_due_at=0.0,
                loan_locked_until=now + SHOP_LOAN_LOCK_SECONDS,
            )
            await self._record_audited_transaction(
                user_id=user_id,
                user_identity={"display_name": f"user_{user_id}"},
                game_key="shop",
                amount_delta=0,
                balance_before=0,
                balance_after=0,
                outcome=f"loan_default_owed_{owed}_socialloss_{loss}",
            )

    def _initialize_active_voice_sessions(self):
        now = time.monotonic()
        for guild in self.bot.guilds:
            for voice_channel in guild.voice_channels:
                for member in voice_channel.members:
                    if getattr(member, "bot", False):
                        continue
                    self._voice_session_started_at.setdefault(member.id, now)

    async def _flush_voice_time(self, user_id: int, *, end_session: bool = False):
        started_at = self._voice_session_started_at.get(user_id)
        if started_at is None:
            return

        now = time.monotonic()
        elapsed_seconds = int(now - started_at)

        if elapsed_seconds > 0:
            voice_result = await self.server_leaderboard.register_voice_seconds(user_id, elapsed_seconds)
            voice_xp = voice_result.get("voice_xp_to_award", 0)
            if voice_xp > 0:
                await self.server_leaderboard.award_rpg_xp(user_id, voice_xp)

            # Audit passive voice-time earnings so the telemetry is complete.
            # voice_time is in _NON_GAMBLING_KEYS, so it's excluded from house
            # profit and from the gamestats breakdown.
            currency_awarded = int(voice_result.get("currency_awarded", 0) or 0)
            if currency_awarded > 0:
                minutes_earned = int(voice_result.get("minutes_earned", 0) or 0)
                user = self.bot.get_user(user_id)
                try:
                    await self._record_audited_transaction(
                        user_id=user_id,
                        user_identity=self._get_audit_identity(user) if user else {
                            "username": None,
                            "display_name": None,
                            "global_name": None,
                            "nickname": None,
                        },
                        game_key="voice_time",
                        amount_delta=currency_awarded,
                        balance_before=int(voice_result.get("currency_before", 0) or 0),
                        balance_after=int(voice_result.get("currency_after", 0) or 0),
                        outcome=f"voice_earn_{minutes_earned}m",
                    )
                except Exception:
                    logger.exception(
                        "Voice audit logging failed for user %s", user_id,
                    )

        if end_session:
            self._voice_session_started_at.pop(user_id, None)
        else:
            self._voice_session_started_at[user_id] = now

    async def _voice_tracking_loop(self):
        try:
            while not self.bot.is_closed():
                await asyncio.sleep(VOICE_TRACKING_INTERVAL_SECONDS)
                for user_id in list(self._voice_session_started_at):
                    await self._flush_voice_time(user_id)
        except asyncio.CancelledError:
            return

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.guild is None:
            return

        if getattr(message.author, "bot", False):
            return

        # Don't count bot commands toward social score
        prefix = self.bot.command_prefix
        if isinstance(prefix, str):
            prefixes = (prefix,)
        else:
            prefixes = tuple(prefix)
        content = message.content.lstrip()
        is_command = bool(content) and any(content.startswith(p) for p in prefixes)

        # Shop hooks: 🎤 Custom Trigger react + 📢 Echo buffer + lazy daily repost.
        # These run on every non-bot message (commands included) so triggers fire
        # even on commands.
        if message.content:
            await self._handle_shop_message_hooks(message)

        if is_command:
            return

        now = time.monotonic()
        last_counted_at = self._last_heard_message_at.get(message.author.id)
        if last_counted_at is not None and now - last_counted_at < MESSAGE_COUNT_COOLDOWN_SECONDS:
            return

        self._last_heard_message_at[message.author.id] = now
        await self.server_leaderboard.register_heard_message(message.author.id)

    async def _handle_shop_message_hooks(self, message: discord.Message) -> None:
        """Run the 🎤 Custom Trigger react and 📢 Echo buffer/repost on every message."""
        try:
            buffs = await self.server_leaderboard.get_buffs(message.author.id)
        except Exception:
            return
        now = time.time()

        # 🎤 Custom Trigger — react with 🎯 if the user's keyword appears.
        trigger_kw = (buffs.get("trigger_keyword") or "").strip().lower()
        if trigger_kw and buffs.get("trigger_expires_at", 0.0) > now:
            content_lc = message.content.lower()
            if trigger_kw in content_lc:
                try:
                    await message.add_reaction("🎯")
                except (discord.Forbidden, discord.HTTPException):
                    pass

        # 📢 Echo — buffer recent messages while active, fire a random repost once a day.
        if buffs.get("echo_expires_at", 0.0) > now:
            buf = self._echo_buffer.setdefault(message.author.id, [])
            if len(message.content) >= 8 and not message.content.startswith(("http://", "https://")):
                buf.append(message.content[:280])
                if len(buf) > 25:
                    buf.pop(0)
            today_iso = datetime.datetime.utcnow().strftime("%Y-%m-%d")
            already_posted = self._echo_last_post_date.get(message.author.id) == today_iso \
                or buffs.get("echo_last_post_date") == today_iso
            # Pick a random message between hours 12–23 UTC, ~1 in 40 chance per message.
            if not already_posted and buf and 12 <= datetime.datetime.utcnow().hour <= 23 and random.random() < 0.025:
                pick = random.choice(buf)
                channel = self._pick_echo_channel(message.guild)
                if channel is not None:
                    try:
                        embed = discord.Embed(
                            description=f"*{pick}*",
                            colour=discord.Colour.dark_grey(),
                        )
                        embed.set_footer(text="📢 Echo")
                        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
                        self._echo_last_post_date[message.author.id] = today_iso
                        await self.server_leaderboard.set_buff(
                            message.author.id, echo_last_post_date=today_iso,
                        )
                    except (discord.Forbidden, discord.HTTPException):
                        pass

    def _pick_echo_channel(self, guild: discord.Guild | None) -> discord.TextChannel | None:
        """Pick a random allowed text channel in the guild for the Echo repost."""
        if guild is None:
            return None
        candidates = []
        for ch in guild.text_channels:
            if self._is_allowed_text_channel(ch):
                candidates.append(ch)
        if not candidates:
            return None
        return random.choice(candidates)

    async def _check_cmd_flood(self, user_id: int, display_name: str, send_callback) -> bool:
        """Shared flood-detection logic for both prefix and slash commands.

        Records a timestamp for *user_id* and, if the flood threshold is reached,
        applies the penalty, sends the warning via *send_callback*, and returns True.
        """
        now = time.time()
        timestamps = self._cmd_flood_timestamps.setdefault(user_id, [])
        cutoff = now - CMD_FLOOD_WINDOW_SECONDS
        timestamps[:] = [t for t in timestamps if t >= cutoff]
        timestamps.append(now)

        if len(timestamps) < CMD_FLOOD_THRESHOLD:
            return False

        # Reset so the warning doesn't fire on every subsequent command
        self._cmd_flood_timestamps[user_id] = []

        # Don't stack repeat warnings if still penalised
        if user_id in self._cmd_flood_penalised:
            return True

        await self.server_leaderboard.set_timed_winnings_penalty(
            user_id,
            CMD_FLOOD_PENALTY_MULTIPLIER,
            CMD_FLOOD_PENALTY_DURATION_SECONDS,
            reason="cmd_flood",
        )
        score_result = await self.server_leaderboard.modify_social_score(user_id, -CMD_FLOOD_SOCIAL_PENALTY)
        self._cmd_flood_penalised.add(user_id)

        penalty_pct = int(CMD_FLOOD_PENALTY_MULTIPLIER * 100)
        penalty_mins = CMD_FLOOD_PENALTY_DURATION_SECONDS // 60
        new_score = score_result["new_score"]
        embed = discord.Embed(
            title="\U0001F6A8 Command Flood Detected",
            description=(
                f"**{display_name}**, you sent **{CMD_FLOOD_THRESHOLD} commands "
                f"in under {CMD_FLOOD_WINDOW_SECONDS} seconds**.\n\n"
                f"This kind of spam degrades the experience for everyone and risks "
                f"locking up the bot.\n\n"
                f"**Your gambling winnings are now reduced to {penalty_pct}% for the "
                f"next {penalty_mins} minutes.**\n\n"
                f"You are also rate-limited to **1 command every {CMD_FLOOD_THROTTLE_SECONDS} "
                f"seconds** for the duration of the penalty.\n\n"
                f"📉 **-{CMD_FLOOD_SOCIAL_PENALTY} social score** (now {new_score})\n\n"
                f"Slow down and play normally."
            ),
            colour=discord.Colour.dark_red(),
        )
        embed.set_footer(text="Repeated abuse may result in further penalties.")
        try:
            await send_callback(embed=embed)
        except discord.HTTPException:
            pass

        # Schedule clearing the penalised flag and throttle state after penalty expires
        async def _clear_flag():
            await asyncio.sleep(CMD_FLOOD_PENALTY_DURATION_SECONDS)
            self._cmd_flood_penalised.discard(user_id)
            self._cmd_flood_last_allowed.pop(user_id, None)
            self._cmd_flood_last_warn.pop(user_id, None)

        self.bot.loop.create_task(_clear_flag())
        return True

    @commands.Cog.listener()
    async def on_command(self, ctx):
        """Track prefix-command invocations for flood detection."""
        if ctx.guild is None or getattr(ctx.author, "bot", False):
            return
        await self._check_cmd_flood(ctx.author.id, ctx.author.display_name, ctx.send)

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        """Track slash/hybrid-command invocations for flood detection.

        Only application-command interactions are counted (buttons, modals, and
        autocomplete are ignored so normal gameplay isn't penalised).
        """
        if interaction.type != discord.InteractionType.application_command:
            return
        if interaction.guild is None or getattr(interaction.user, "bot", False):
            return

        async def _respond(**kwargs):
            # Interactions may or may not have been responded to yet
            if interaction.response.is_done():
                await interaction.followup.send(**kwargs)
            else:
                await interaction.response.send_message(**kwargs)

        await self._check_cmd_flood(
            interaction.user.id, interaction.user.display_name, _respond
        )

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if getattr(member, "bot", False):
            return

        was_in_voice = before.channel is not None
        is_in_voice = after.channel is not None

        if not was_in_voice and is_in_voice:
            self._voice_session_started_at[member.id] = time.monotonic()
            return

        if was_in_voice and not is_in_voice:
            await self._flush_voice_time(member.id, end_session=True)

    @commands.command(name='resetscore')
    async def reset_score(self, ctx, members: commands.Greedy[discord.Member], score: int = 0):
        """Reset a user's social score and strikes to a chosen value. Admin only."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if not self._is_admin_user(ctx.author.id):
            await self._send_response(ctx, "🚫 You are not allowed to use this command.")
            return

        target = members[0] if members else ctx.author
        result = await self.server_leaderboard.reset_social_score(target.id, score)
        await self._send_response(ctx,
            f"✅ Reset social score for **{target.display_name}**. "
            f"Social score: {result['social_score']}, strikes: {result['strikes']}."
        )

    @commands.hybrid_command(name='givebucks')
    @app_commands.describe(member="User to give bucks to", amount="Amount of bucks to give")
    async def givebucks(self, ctx, member: discord.Member, amount: int):
        """Grant Bot Bucks directly to a user. Admin only."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if not self._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ You are not allowed to use this command.")

        if amount <= 0:
            return await self._send_response(ctx, "❌ Amount must be greater than 0.")

        result = await self.server_leaderboard.modify_currency(member.id, amount)
        if not result.get("success"):
            return await self._send_response(ctx, f"❌ Failed to grant bucks: {result.get('reason', 'Unknown error.')}")

        audit_result = await self._record_audited_transaction(
            user_id=member.id,
            user_identity=self._get_audit_identity(member),
            game_key="admin_givebucks",
            amount_delta=amount,
            balance_before=result["previous_balance"],
            balance_after=result["new_balance"],
            outcome="admin_grant",
        )

        embed = discord.Embed(title="Bucks Granted", colour=discord.Colour.green())
        embed.add_field(name="Recipient", value=f"{member.mention}", inline=True)
        embed.add_field(name="Granted", value=f"**{amount:,}** Bucks", inline=True)
        embed.add_field(name="New Wallet Balance", value=f"**{result['new_balance']}**", inline=False)
        self._append_audit_footer(embed, audit_result["audit_id"])
        await self._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='setbucks')
    @app_commands.describe(member="User to set balance for", amount="New balance amount")
    async def setbucks(self, ctx, member: discord.Member, amount: int):
        """Forcefully overwrite a user's Bot Bucks balance. Admin only."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if not self._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ You are not allowed to use this command.")

        if amount < 0:
            return await self._send_response(ctx, "❌ Cannot set a negative balance. Use `0` to zero out a wallet.")

        result = await self.server_leaderboard.set_currency(member.id, amount)
        
        # Log the admin override in the secure audit ledger
        audit_result = await self._record_audited_transaction(
            user_id=member.id,
            user_identity=self._get_audit_identity(member),
            game_key="admin_setbucks",
            amount_delta=result["new_balance"] - result["previous_balance"],
            balance_before=result["previous_balance"],
            balance_after=result["new_balance"],
            outcome="admin_override",
        )

        embed = discord.Embed(title="💳 Wallet Balance Overwritten", colour=discord.Colour.green())
        embed.add_field(name="User", value=f"{member.mention}", inline=True)
        embed.add_field(name="Previous Wallet Balance", value=f"**{result['previous_balance']}**", inline=True)
        embed.add_field(name="New Wallet Balance", value=f"**{result['new_balance']}**", inline=False)
        self._append_audit_footer(embed, audit_result["audit_id"])
        
        await self._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='manage', aliases=['gamemanage', 'gamemgmt'])
    @app_commands.describe(game="Game name to manage", action="enable or disable")
    async def manage(self, ctx, game: str | None = None, action: str | None = None):
        """View or toggle enabled game states for the server. Admin only."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if not self._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ You are not allowed to use this command.")

        prefix = ctx.clean_prefix

        if game is None or action is None:
            states = self.game_mgmt.get_all_states()
            lines = []
            for key, display in KNOWN_GAMES.items():
                status = "✅ Enabled" if states.get(key, True) else "❌ Disabled"
                lines.append(f"**{display}** (`{key}`) — {status}")
            embed = discord.Embed(
                title="🎮 Game Management",
                description="\n".join(lines),
                colour=discord.Colour.blurple(),
            )
            embed.add_field(
                name="Usage",
                value=(
                    f"`{prefix}manage <game> <enable|disable>`\n"
                    f"`{prefix}manage <game> e` — shorthand for enable\n"
                    f"`{prefix}manage <game> d` — shorthand for disable\n\n"
                    f"Game names are case-insensitive. Run `{prefix}manage` with no args to see this status screen."
                ),
                inline=False,
            )
            return await self._send_response(ctx, embed=embed)

        game_key = game.lower()
        if game_key not in KNOWN_GAMES:
            known_list = ", ".join(f"`{k}`" for k in KNOWN_GAMES)
            return await self._send_response(
                ctx, f"❌ Unknown game `{game}`. Known games: {known_list}"
            )

        action_lower = action.lower()
        if action_lower in ("e", "enable"):
            enabled = True
        elif action_lower in ("d", "disable"):
            enabled = False
        else:
            return await self._send_response(
                ctx, f"❌ Unknown action `{action}`. Use `enable`/`e` or `disable`/`d`."
            )

        result = await self.game_mgmt.set_enabled(game_key, enabled)
        if not result["success"]:
            return await self._send_response(ctx, f"❌ Failed to update game state: {result.get('reason')}")

        display = KNOWN_GAMES[game_key]
        status_str = "✅ **enabled**" if enabled else "❌ **disabled**"
        embed = discord.Embed(
            title="🎮 Game Updated",
            description=f"{display} is now {status_str}.",
            colour=discord.Colour.green() if enabled else discord.Colour.red(),
        )
        await self._send_response(ctx, embed=embed)

    @commands.command(name='config', aliases=['botconfig'])
    async def config_cmd(self, ctx, subcommand: str | None = None, value: str | None = None):
        """View or modify bot configuration (admin only)."""
        global ALLOWED_TEXT_CHANNEL_IDS, ADMIN_USER_IDS, HIGH_ROLLER_CHANNEL_IDS

        if not self._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ You are not allowed to use this command.")

        prefix = ctx.clean_prefix

        # --- show ---
        if subcommand is None or subcommand.lower() == "show":
            channel_lines = []
            for cid in ALLOWED_TEXT_CHANNEL_IDS:
                channel_lines.append(f"<#{cid}> (`{cid}`)")
            admin_lines = []
            for uid in ADMIN_USER_IDS:
                admin_lines.append(f"<@{uid}> (`{uid}`)")
            hr_lines = []
            for cid in HIGH_ROLLER_CHANNEL_IDS:
                hr_lines.append(f"<#{cid}> (`{cid}`)")
            embed = discord.Embed(title="⚙️ Bot Configuration", colour=discord.Colour.blurple())
            embed.add_field(
                name="Allowed Channels",
                value="\n".join(channel_lines) if channel_lines else "None",
                inline=False,
            )
            embed.add_field(
                name=f"High Roller Channels (min bet {HIGH_ROLLER_MIN_BET:,})",
                value="\n".join(hr_lines) if hr_lines else "None",
                inline=False,
            )
            embed.add_field(
                name="Admin Users",
                value="\n".join(admin_lines) if admin_lines else "None",
                inline=False,
            )
            embed.set_footer(
                text=f"{prefix}config addchannel/removechannel | addhighrollerchannel/removehighrollerchannel | addadmin/removeadmin"
            )
            return await self._send_response(ctx, embed=embed)

        sub = subcommand.lower()

        # For channel subcommands, default to the current channel if no ID given
        channel_subs = ("addchannel", "removechannel", "addhighrollerchannel", "removehighrollerchannel")
        if sub in channel_subs and value is None:
            value = str(ctx.channel.id)

        # Admin subcommands always require an explicit ID
        if sub in ("addadmin", "removeadmin") and value is None:
            return await self._send_response(
                ctx, f"❌ Usage: `{prefix}config {sub} <user_id>`"
            )

        # Validate snowflake-like ID
        if value is not None:
            if not value.isdigit() or len(value) < 15 or len(value) > 21:
                return await self._send_response(
                    ctx, "❌ That doesn't look like a valid Discord snowflake ID. Must be a 15-21 digit integer."
                )
            parsed_id = int(value)

        if sub == "addchannel":
            if parsed_id in ALLOWED_TEXT_CHANNEL_IDS:
                return await self._send_response(ctx, f"ℹ️ Channel `{parsed_id}` is already in the allowed list.")
            ALLOWED_TEXT_CHANNEL_IDS.append(parsed_id)
            _save_config()
            embed = discord.Embed(
                title="✅ Channel Added",
                description=f"<#{parsed_id}> (`{parsed_id}`) has been added to the allowed channels list.",
                colour=discord.Colour.green(),
            )
            return await self._send_response(ctx, embed=embed)

        elif sub == "removechannel":
            if parsed_id not in ALLOWED_TEXT_CHANNEL_IDS:
                return await self._send_response(ctx, f"❌ Channel `{parsed_id}` is not in the allowed list.")
            if len(ALLOWED_TEXT_CHANNEL_IDS) <= 1:
                return await self._send_response(ctx, "❌ Cannot remove the last allowed channel. At least one must remain.")
            ALLOWED_TEXT_CHANNEL_IDS.remove(parsed_id)
            _save_config()
            embed = discord.Embed(
                title="✅ Channel Removed",
                description=f"Channel `{parsed_id}` has been removed from the allowed channels list.",
                colour=discord.Colour.orange(),
            )
            return await self._send_response(ctx, embed=embed)

        elif sub == "addadmin":
            if parsed_id in ADMIN_USER_IDS:
                return await self._send_response(ctx, f"ℹ️ User `{parsed_id}` is already an admin.")
            ADMIN_USER_IDS.append(parsed_id)
            _save_config()
            embed = discord.Embed(
                title="✅ Admin Added",
                description=f"<@{parsed_id}> (`{parsed_id}`) has been added to the admin list.",
                colour=discord.Colour.green(),
            )
            return await self._send_response(ctx, embed=embed)

        elif sub == "removeadmin":
            if parsed_id not in ADMIN_USER_IDS:
                return await self._send_response(ctx, f"❌ User `{parsed_id}` is not in the admin list.")
            if len(ADMIN_USER_IDS) <= 1:
                return await self._send_response(ctx, "❌ Cannot remove the last admin. At least one admin must remain.")
            ADMIN_USER_IDS.remove(parsed_id)
            _save_config()
            embed = discord.Embed(
                title="✅ Admin Removed",
                description=f"User `{parsed_id}` has been removed from the admin list.",
                colour=discord.Colour.orange(),
            )
            return await self._send_response(ctx, embed=embed)

        elif sub == "addhighrollerchannel":
            if parsed_id in HIGH_ROLLER_CHANNEL_IDS:
                return await self._send_response(ctx, f"ℹ️ Channel `{parsed_id}` is already a high roller channel.")
            HIGH_ROLLER_CHANNEL_IDS.append(parsed_id)
            # Also add to allowed channels so the channel passes _ensure_allowed_channel
            if parsed_id not in ALLOWED_TEXT_CHANNEL_IDS:
                ALLOWED_TEXT_CHANNEL_IDS.append(parsed_id)
            _save_config()
            embed = discord.Embed(
                title="✅ High Roller Channel Added",
                description=(
                    f"<#{parsed_id}> (`{parsed_id}`) is now a **High Roller Club** channel.\n"
                    f"Minimum bet: **{HIGH_ROLLER_MIN_BET:,}** Bucks. Non-gambling commands blocked."
                ),
                colour=discord.Colour.green(),
            )
            return await self._send_response(ctx, embed=embed)

        elif sub == "removehighrollerchannel":
            if parsed_id not in HIGH_ROLLER_CHANNEL_IDS:
                return await self._send_response(ctx, f"❌ Channel `{parsed_id}` is not a high roller channel.")
            HIGH_ROLLER_CHANNEL_IDS.remove(parsed_id)
            _save_config()
            embed = discord.Embed(
                title="✅ High Roller Channel Removed",
                description=f"Channel `{parsed_id}` is no longer a High Roller Club channel.",
                colour=discord.Colour.orange(),
            )
            return await self._send_response(ctx, embed=embed)

        else:
            return await self._send_response(
                ctx,
                f"❌ Unknown subcommand `{sub}`. Use: `show`, `addchannel`, `removechannel`, "
                f"`addhighrollerchannel`, `removehighrollerchannel`, `addadmin`, `removeadmin`."
            )

    @commands.command(name='resetstrikes')
    async def resetstrikes(self, ctx, user: str | None = None):
        """Reset a user's channel-violation strikes (admin only)."""
        if not self._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ You are not allowed to use this command.")

        if user is None or user.lower() == 'help':
            p = ctx.clean_prefix
            embed = discord.Embed(title="🔄 Reset Strikes", colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `{p}resetstrikes <@user or user_id>`\n\n"
                "Resets a user's channel-violation strike counter to 0.\n"
                "This does **not** restore social score already lost from penalties."
            )
            return await self._send_response(ctx, embed=embed)

        # Resolve user ID from mention or raw ID
        user_id = None
        if ctx.message.mentions:
            user_id = ctx.message.mentions[0].id
        else:
            try:
                user_id = int(user.strip("<@!>"))
            except ValueError:
                return await self._send_response(ctx, "❌ Please mention a user or provide a valid user ID.")

        result = await self.server_leaderboard.reset_strikes(user_id)
        member = ctx.guild.get_member(user_id)
        name = member.display_name if member else f"User {user_id}"
        embed = discord.Embed(
            title="🔄 Strikes Reset",
            description=f"**{name}**'s strikes have been reset to 0.\nSocial score: **{result['social_score']}**",
            colour=discord.Colour.green(),
        )
        await self._send_response(ctx, embed=embed)

    @commands.command(name='resetpenalties', aliases=['resetpen'])
    async def resetpenalties(self, ctx, user: str | None = None):
        """Clear a user's resettable penalties: timed winnings penalty, strikes,
        command-flood throttle, and rapid-spam tracking (admin only).

        Does NOT restore social score lost from prior penalties.
        """
        if not self._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ You are not allowed to use this command.")

        if user is None or user.lower() == 'help':
            p = ctx.clean_prefix
            embed = discord.Embed(title="🧹 Reset Penalties", colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `{p}resetpenalties <@user or user_id>`\n\n"
                "Clears everything a penalty can set:\n"
                "• Active timed winnings penalty (command flood / rapid spam)\n"
                "• Command-flood throttle state\n"
                "• Rapid-spam violation history\n"
                "• Channel-violation strikes\n\n"
                "This does **not** restore social score already lost from prior penalties."
            )
            return await self._send_response(ctx, embed=embed)

        user_id = None
        if ctx.message.mentions:
            user_id = ctx.message.mentions[0].id
        else:
            try:
                user_id = int(user.strip("<@!>"))
            except ValueError:
                return await self._send_response(ctx, "❌ Please mention a user or provide a valid user ID.")

        timed = await self.server_leaderboard.clear_timed_winnings_penalty(user_id)
        strikes_result = await self.server_leaderboard.reset_strikes(user_id)

        had_flood = user_id in self._cmd_flood_penalised
        self._cmd_flood_penalised.discard(user_id)
        self._cmd_flood_timestamps.pop(user_id, None)
        self._cmd_flood_last_allowed.pop(user_id, None)
        self._cmd_flood_last_warn.pop(user_id, None)
        had_spam = bool(self._cooldown_violations.pop(user_id, None))

        member = ctx.guild.get_member(user_id) if ctx.guild else None
        name = member.display_name if member else f"User {user_id}"

        cleared_lines = []
        if timed["was_active"]:
            reason = timed["reason"] or "unknown"
            mins = timed["remaining_seconds"] // 60
            secs = timed["remaining_seconds"] % 60
            cleared_lines.append(
                f"✅ Timed winnings penalty (`{reason}`, {int(timed['multiplier']*100)}%) — had {mins}m {secs}s left"
            )
        if had_flood:
            cleared_lines.append("✅ Command-flood throttle state")
        if had_spam:
            cleared_lines.append("✅ Rapid-spam violation history")
        cleared_lines.append("✅ Channel-violation strikes reset to 0")

        embed = discord.Embed(
            title="🧹 Penalties Reset",
            description=f"Cleared resettable penalties for **{name}**.",
            colour=discord.Colour.green(),
        )
        embed.add_field(name="Cleared", value="\n".join(cleared_lines), inline=False)
        embed.add_field(
            name="Current state",
            value=f"Strikes: **{strikes_result['strikes']}**\nSocial score: **{strikes_result['social_score']}** (unchanged)",
            inline=False,
        )
        await self._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='shop', aliases=['store'])
    async def shop(self, ctx):
        """Browse the main shop inventory and item IDs (paginated)."""
        if not await self._ensure_allowed_channel(ctx):
            return
        if not await self._ensure_not_high_roller_channel(ctx):
            return

        pages = _build_shop_pages()
        view = ShopPagesView(owner_id=ctx.author.id, pages=pages)
        msg = await self._send_response(ctx, embed=pages[0], view=view)
        view.message = msg

    @commands.hybrid_command(name='buy')
    @app_commands.describe(item_id="Item ID from the shop", quantity="Number to buy (default 1)")
    async def buy(self, ctx, item_id: str | None = None, quantity: int = 1):
        """Buy one or more items from the main shop."""
        if not await self._ensure_allowed_channel(ctx):
            return
        if not await self._ensure_not_high_roller_channel(ctx):
            return

        if not item_id or item_id.lower() == "help":
            return await self._send_buy_help(ctx)

        if quantity <= 0:
            return await self._send_response(ctx, "❌ You must buy at least 1 of that item!")
        if quantity > 100:
            return await self._send_response(ctx, "❌ You can only buy up to **100** of an item at a time.")

        item_id = item_id.lower()
        if item_id not in SHOP_ITEMS:
            return await self._send_response(ctx, "❌ I don't sell that! Use `!shop` to see what's in stock.")

        item = SHOP_ITEMS[item_id]
        total_cost = item["cost"] * quantity

        deduct_result = await self.server_leaderboard.modify_currency(ctx.author.id, -total_cost)
        if not deduct_result["success"]:
            return await self._send_response(ctx, f"❌ You are too broke! You need **{total_cost:,}** Bot Bucks to buy {quantity} of those.")

        await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, quantity)

        audit_result = await self._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=self._get_audit_identity(ctx.author),
            game_key="shop",
            amount_delta=-total_cost,
            balance_before=deduct_result["previous_balance"],
            balance_after=deduct_result["new_balance"],
            outcome=f"purchase_{item_id}_x{quantity}",
        )

        embed = discord.Embed(title="🛍️ Purchase Successful!", colour=discord.Colour.green())
        plural = "s" if quantity > 1 else ""
        embed.description = (
            f"Added **{quantity}x {item['name']}{plural}** to your inventory!\n"
            f"Type `!inventory` to view your bag, or `!use {item_id}` to activate it."
        )
        self._append_audit_footer(embed, audit_result["audit_id"])
        await self._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='inventory', aliases=['inv', 'bag'])
    async def inventory(self, ctx):
        """View your wallet balance, items, and active buffs."""
        if not await self._ensure_allowed_channel(ctx):
            return

        stats = await self.server_leaderboard.get_user_stats(ctx.author.id)
        buffs = await self.server_leaderboard.get_buffs(ctx.author.id)

        embed = discord.Embed(title=f"🎒 {ctx.author.display_name}'s Inventory", colour=discord.Colour.dark_teal())
        embed.add_field(name="💰 Wallet", value=f"**{stats['currency']:,}** Bot Bucks", inline=False)

        if not stats["inventory"]:
            embed.add_field(name="Items", value="*Your bag is completely empty. Go buy something!*", inline=False)
        else:
            inv_text = ""
            for item_id, count in stats["inventory"].items():
                item_name = SHOP_ITEMS[item_id]["name"] if item_id in SHOP_ITEMS else item_id
                inv_text += f"**{count}x** {item_name} (ID: `{item_id}`)\n"
            embed.add_field(name="📦 Items", value=_truncate(inv_text.rstrip(), _FIELD_VALUE_MAX), inline=False)

        # Active shop buffs
        buff_lines = self._format_active_buffs(buffs)
        if buff_lines:
            embed.add_field(name="✨ Active Buffs", value="\n".join(buff_lines), inline=False)

        await self._send_response(ctx, embed=embed)

    @staticmethod
    def _format_active_buffs(buffs: dict) -> list[str]:
        """Return human-readable lines for any non-default buff fields that are still active."""
        now = time.time()
        lines: list[str] = []

        def _fmt_remaining(seconds: float) -> str:
            seconds = int(max(0, seconds))
            if seconds < 3600:
                return f"{seconds // 60}m"
            if seconds < 86_400:
                return f"{seconds // 3600}h {(seconds % 3600) // 60}m"
            return f"{seconds // 86_400}d {(seconds % 86_400) // 3600}h"

        if buffs.get("luck_charm_expires_at", 0.0) > now:
            lines.append(f"🍀 Lucky Charm — {_fmt_remaining(buffs['luck_charm_expires_at'] - now)} left")
        if buffs.get("immunity_expires_at", 0.0) > now:
            lines.append(f"🛡️ Diplomatic Immunity — {_fmt_remaining(buffs['immunity_expires_at'] - now)} left")
        if buffs.get("curse_expires_at", 0.0) > now:
            lines.append(f"☠️ Cursed — next gambling win voided ({_fmt_remaining(buffs['curse_expires_at'] - now)} window)")
        if buffs.get("flair_text") and buffs.get("flair_expires_at", 0.0) > now:
            lines.append(f"🎨 Flair: “{buffs['flair_text']}” — {_fmt_remaining(buffs['flair_expires_at'] - now)} left")
        if buffs.get("echo_expires_at", 0.0) > now:
            lines.append(f"📢 Echo — {_fmt_remaining(buffs['echo_expires_at'] - now)} left")
        if buffs.get("trigger_keyword") and buffs.get("trigger_expires_at", 0.0) > now:
            lines.append(f"🎤 Trigger: “{buffs['trigger_keyword']}” — {_fmt_remaining(buffs['trigger_expires_at'] - now)} left")
        if buffs.get("activity_double_pending"):
            lines.append("2️⃣ Double Tap — primed (next activity tick)")
        if buffs.get("lotto_boost_pending"):
            lines.append("🍀 Lottery Multiplier — primed (next ticket purchase)")
        today = datetime.datetime.utcnow().strftime("%Y-%m-%d")
        if buffs.get("activity_extend_date") == today and buffs.get("activity_extend_bonus", 0) > 0:
            lines.append(f"⏱️ Time Extension — +{buffs['activity_extend_bonus']:,} to today's activity cap")
        if buffs.get("loan_owed", 0) > 0 and buffs.get("loan_due_at", 0.0) > 0:
            remaining = buffs["loan_due_at"] - now
            label = f"due in {_fmt_remaining(remaining)}" if remaining > 0 else "**OVERDUE**"
            lines.append(f"🦈 Loan owed: **{buffs['loan_owed']:,}** Bucks ({label}) — use `!repay`")
        if buffs.get("bounty_target_id"):
            lines.append(f"🎯 Bounty posted on <@{buffs['bounty_target_id']}> — pot **{buffs.get('bounty_pot', 0):,}**")
        return lines

    # Items that may be activated from a DM channel (so the user isn't exposed
    # in a public channel). Curse/heist/bounty are PvP and benefit from anonymity.
    DM_ALLOWED_USE_ITEMS = {"curse", "heist", "bounty"}

    @commands.hybrid_command(name='use')
    @app_commands.describe(item_id="Item ID to use", member="Target user (for rename/timeout items)", extra_args="Additional arguments (e.g. new nickname)")
    async def use(self, ctx, item_id: str | None = None, member: discord.Member | None = None, *, extra_args: str | None = None):
        """Use an item from your inventory."""
        is_dm = ctx.guild is None
        normalized_item_id = item_id.lower() if isinstance(item_id, str) else None

        if not is_dm:
            if not await self._ensure_allowed_channel(ctx):
                return
            if not await self._ensure_not_high_roller_channel(ctx):
                return
        else:
            # DM context: only a small allowlist of items may be activated here.
            if normalized_item_id not in self.DM_ALLOWED_USE_ITEMS and normalized_item_id not in {None, "help"}:
                return await self._send_response(
                    ctx,
                    f"❌ **`{normalized_item_id}`** can't be used in DMs. Run this in a server channel.\n"
                    f"DM-supported items: {', '.join(sorted(self.DM_ALLOWED_USE_ITEMS))}.",
                )

        if not item_id or item_id.lower() == "help":
            return await self._send_response(ctx, embed=self._build_use_help_embed(ctx.clean_prefix))

        item_id = item_id.lower()

        if item_id not in SHOP_ITEMS:
            return await self._send_response(ctx, f"❌ **{item_id}** isn't a valid item. Check `!use help` for available items.")

        # 1. Try to take the item out of their bag
        use_result = await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, -1)
        if not use_result["success"]:
            return await self._send_response(ctx, "❌ You don't have any of those in your inventory! Go buy one first.")

        # --- 🛡️ THE ADMIN SHIELD ---
        if member and self._is_admin_user(member.id):
            await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1) # Refund Item
            return await self._send_response(ctx, "🛡️ **Nice try.** You expected me to be so foolish to let you change me? *(Item returned to bag).*")
        # ---------------------------

        item_name = SHOP_ITEMS[item_id]["name"] if item_id in SHOP_ITEMS else item_id
        embed = discord.Embed(title="✨ Item Activated!", colour=discord.Colour.gold())

        # 2. Apply the Discord effects
        if item_id == "flex":
            role = discord.utils.get(ctx.guild.roles, name="Bot VIP") 
            if not role:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1) # Refund Item
                return await self._send_response(ctx, "❌ The 'Bot VIP' role doesn't exist in the server! Tell an admin to create it. (Item returned to bag).")
            
            await ctx.author.add_roles(role)
            embed.description = f"You used a **{item_name}**!\nEnjoy your shiny new VIP status."

        elif item_id == "timeout":
            if not member:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1) # Refund Item
                return await self._send_response(ctx, "❌ You need to tag someone to timeout! Example: `!use timeout @user` (Item returned to bag).")

            # 🛡️ Diplomatic Immunity: if target has active immunity, consume it and fizzle.
            if await self.server_leaderboard.consume_immunity(member.id):
                embed.colour = discord.Colour.gold()
                embed.description = (
                    f"🛡️ **Immunity!** {member.mention} had Diplomatic Immunity active and absorbed the timeout. "
                    f"Your ticket is gone, their shield is consumed."
                )
            else:
                try:
                    duration = discord.utils.utcnow() + datetime.timedelta(seconds=60)
                    await member.timeout(duration, reason=f"Timeout item used by {ctx.author.display_name}")
                    embed.description = f"You used a **{item_name}** and sent {member.mention} to the shadow realm for 60 seconds!"
                except discord.Forbidden:
                    await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1) # Refund Item
                    return await self._send_response(ctx, "❌ I don't have permission to timeout that user! They might have higher privileges than me. (Item returned to bag).")

        elif item_id in ("pet_egg_common", "pet_egg_uncommon", "pet_egg_rare"):
            # Eggs are hatched via !hatchegg — put it back and redirect
            await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
            rarity = item_id.replace("pet_egg_", "")
            return await self._send_response(ctx, f"🥚 Use `!hatchegg {rarity}` to hatch your egg!")

        elif item_id in ("iron_collar", "swift_boots", "power_fang", "vitality_gem", "type_charm"):
            # Equipment is applied via !pet equip — put it back and redirect
            await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
            return await self._send_response(ctx, f"🛡️ Use `!pet equip <pet_name> {item_id}` to equip this item!")

        elif item_id in ("toy_ball", "toy_rope", "toy_puzzle"):
            # Toys are used via !pet toy — put it back and redirect
            await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
            return await self._send_response(ctx, f"🎾 Use `{ctx.clean_prefix}pet toy {item_id}` to play with your active pet!")

        elif item_id == "pet_slot":
            pets_cog = self.bot.get_cog("Pets")
            if pets_cog:
                async with pets_cog._lock:
                    user_data = pets_cog._get_user_data(ctx.author.id)
                    if user_data["max_slots"] >= 12:
                        await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                        return await self._send_response(ctx, "❌ You already have the max pet slots (12)! (Item returned to bag).")
                    user_data["max_slots"] += 1
                    pets_cog._save_data()
                embed.description = f"You used a **{item_name}**!\nPet storage expanded to **{user_data['max_slots']}** slots."
            else:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(ctx, "❌ Pet system is not available right now. (Item returned to bag).")

        elif item_id == "pet_energy":
            pets_cog = self.bot.get_cog("Pets")
            if pets_cog:
                async with pets_cog._lock:
                    user_data = pets_cog._get_user_data(ctx.author.id)
                    pets_cog._check_daily_reset(user_data)
                    user_data["extra_energy"] = user_data.get("extra_energy", 0) + 5
                    pets_cog._save_data()
                embed.description = f"You used a **{item_name}**!\nYou gained **5** extra pet battles for today."
            else:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(ctx, "❌ Pet system is not available right now. (Item returned to bag).")

        elif item_id in ("rename", "rename_5day"):
            if not member or not extra_args:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1) # Refund Item
                return await self._send_response(ctx, f"❌ You need to tag someone and provide a name! Example: `!use {item_id} @user NewName` (Item returned to bag).")

            # 🛡️ Diplomatic Immunity: if target has active immunity, consume it and fizzle.
            if await self.server_leaderboard.consume_immunity(member.id):
                embed.colour = discord.Colour.gold()
                embed.description = (
                    f"🛡️ **Immunity!** {member.mention} had Diplomatic Immunity active and absorbed the rename. "
                    f"Your token is gone, their shield is consumed."
                )
                # Fall through to common audit + send (no rename performed).
                target_suffix = f"_immunity_blocked_on_{member.id}"
                audit_result = await self._record_audited_transaction(
                    user_id=ctx.author.id,
                    user_identity=self._get_audit_identity(ctx.author),
                    game_key="shop",
                    amount_delta=0,
                    balance_before=0,
                    balance_after=0,
                    outcome=f"item_use_{item_id}{target_suffix}",
                )
                self._append_audit_footer(embed, audit_result["audit_id"])
                return await self._send_response(ctx, embed=embed)

            try:
                clean_name = extra_args[:32]
                original_nick = member.nick
                await member.edit(nick=clean_name)

                # Register with enforcement cog for nickname monitoring
                enforcement_cog = self.bot.get_cog("Enforcement")
                duration_label = "24 hours" if item_id == "rename" else "5 days"
                if enforcement_cog:
                    result = await enforcement_cog.register_rename(
                        target_user_id=member.id,
                        applied_by_user_id=ctx.author.id,
                        guild_id=ctx.guild.id,
                        original_nick=original_nick,
                        enforced_nick=clean_name,
                        token_type=item_id,
                    )
                    duration_label = result.get("duration_label", duration_label)

                embed.description = (
                    f"You used a **{item_name}** and forcefully changed {member.mention}'s name to **{clean_name}**!\n\n"
                    f"This nickname is enforced for **{duration_label}**. "
                    f"If they change it early, they lose **15 social score** and it gets changed back."
                )
            except discord.Forbidden:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1) # Refund Item
                return await self._send_response(ctx, "❌ I don't have permission to rename that user! They might be the server owner or an admin. (Item returned to bag).")
        elif item_id == "anon_msg":
            message_text = extra_args
            if not message_text:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(ctx, "❌ You need to provide a message! Example: `!use anon_msg Hello everyone` (Item returned to bag).")

            message_text = message_text[:500]

            # Delete the command message first so the sender stays anonymous
            try:
                await ctx.message.delete()
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                pass

            anon_embed = discord.Embed(
                description=f"*{message_text}*",
                colour=discord.Colour.dark_grey(),
            )
            anon_embed.set_author(name="📨 Anonymous Message")
            anon_embed.set_footer(text="Someone spent 1,000,000 Bucks to say this. Who could it be? 👀")
            await ctx.channel.send(embed=anon_embed, allowed_mentions=discord.AllowedMentions.none())

            # Audit and DM confirmation — can't reply to a deleted message
            audit_result = await self._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=self._get_audit_identity(ctx.author),
                game_key="shop",
                amount_delta=0,
                balance_before=0,
                balance_after=0,
                outcome="item_use_anon_msg",
            )
            confirm_embed = discord.Embed(
                title="✨ Anonymous Message Sent!",
                description=f"Your message was delivered to **#{ctx.channel.name}**. Nobody knows it was you.",
                colour=discord.Colour.gold(),
            )
            self._append_audit_footer(confirm_embed, audit_result["audit_id"])
            try:
                await ctx.author.send(embed=confirm_embed)
            except discord.Forbidden:
                pass  # DMs closed — confirmation is silent, anonymity is preserved
            return

        elif item_id == "luck_charm":
            await self.server_leaderboard.set_buff(
                ctx.author.id,
                luck_charm_expires_at=time.time() + SHOP_LUCK_CHARM_DURATION,
            )
            mins = SHOP_LUCK_CHARM_DURATION // 60
            embed.description = (
                f"🍀 **Lucky Charm** activated! +{int((SHOP_LUCK_CHARM_MULTIPLIER - 1) * 100)}% to all "
                f"gambling wins for the next **{mins} minutes**."
            )

        elif item_id == "immunity":
            await self.server_leaderboard.set_buff(
                ctx.author.id,
                immunity_expires_at=time.time() + SHOP_IMMUNITY_DURATION,
            )
            embed.description = (
                f"🛡️ **Diplomatic Immunity** raised for **24h**. The next incoming rename or timeout "
                f"item used against you will fizzle and be wasted."
            )

        elif item_id == "flair":
            if not extra_args or not extra_args.strip():
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, "❌ You need to provide a title! Example: `!use flair Bot Whale` (Item returned to bag).",
                )
            flair_text = extra_args.strip()[:32]
            await self.server_leaderboard.set_buff(
                ctx.author.id,
                flair_text=flair_text,
                flair_expires_at=time.time() + SHOP_FLAIR_DURATION,
            )
            embed.description = (
                f"🎨 **Profile Flair** set to **“{flair_text}”** for **7 days**. "
                f"Shows under your name on `!rank` and `!mystats`."
            )

        elif item_id == "activity_extend":
            today = datetime.datetime.utcnow().strftime("%Y-%m-%d")
            buffs = await self.server_leaderboard.get_buffs(ctx.author.id)
            current = int(buffs.get("activity_extend_bonus", 0)) if buffs.get("activity_extend_date") == today else 0
            new_bonus = current + SHOP_ACTIVITY_EXTEND_BONUS_PER_USE
            await self.server_leaderboard.set_buff(
                ctx.author.id,
                activity_extend_bonus=new_bonus,
                activity_extend_date=today,
            )
            embed.description = (
                f"⏱️ **Time Extension** applied! Today's activity cap is now +**{new_bonus:,}** Bucks "
                f"above the base. Resets at UTC midnight."
            )

        elif item_id == "activity_double":
            await self.server_leaderboard.set_buff(ctx.author.id, activity_double_pending=True)
            embed.description = "2️⃣ **Double Tap** primed. Your next activity-earning tick pays 2× (before voice multiplier)."

        elif item_id == "lotto_boost":
            await self.server_leaderboard.set_buff(ctx.author.id, lotto_boost_pending=True)
            embed.description = (
                f"🍀 **Lottery Multiplier** primed. Your next `!buyticket` purchase counts as "
                f"**{SHOP_LOTTO_BOOST_MULTIPLIER}×** the tickets in tonight's draw."
            )

        elif item_id == "wordle_hint":
            today = datetime.datetime.utcnow().strftime("%Y-%m-%d")
            buffs = await self.server_leaderboard.get_buffs(ctx.author.id)
            if buffs.get("wordle_hint_date") == today:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, "❌ You've already used a Wordle hint today. (Item returned to bag).",
                )
            casino_cog = self.bot.get_cog("Casino")
            wordle_state = getattr(casino_cog, "_wordle_states", {}).get(ctx.author.id) if casino_cog else None
            if not wordle_state:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, "❌ Start a `!wordle` game first, then use this hint mid-game. (Item returned to bag).",
                )
            revealed = wordle_state.reveal_random_letter() if hasattr(wordle_state, "reveal_random_letter") else None
            if not revealed:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, "❌ No letters left to reveal! (Item returned to bag).",
                )
            await self.server_leaderboard.set_buff(ctx.author.id, wordle_hint_date=today)
            embed.description = (
                f"🔍 **Wordle Hint** used. The answer contains the letter **{revealed.upper()}**. "
                f"This doesn't count as a guess."
            )

        elif item_id == "mystery_box":
            roll = random.random()
            cost = SHOP_ITEMS["mystery_box"]["cost"]
            if roll < 0.30:
                # Cursed: lose half the box value
                penalty = cost // 2
                bal = await self.server_leaderboard.modify_currency(ctx.author.id, -penalty, allow_negative=True)
                await self._record_audited_transaction(
                    user_id=ctx.author.id,
                    user_identity=self._get_audit_identity(ctx.author),
                    game_key="shop",
                    amount_delta=-penalty,
                    balance_before=bal["previous_balance"],
                    balance_after=bal["new_balance"],
                    outcome="mystery_box_cursed",
                )
                embed.colour = discord.Colour.dark_red()
                embed.description = (
                    f"☠️ **CURSED BOX!** A puff of black smoke! You lost **{penalty:,}** Bucks.\n"
                    f"💰 Wallet: {bal['new_balance']:,}"
                )
            elif roll < 0.60:
                amount = random.randint(1000, 100000)
                bal = await self.server_leaderboard.modify_currency(ctx.author.id, amount)
                await self._record_audited_transaction(
                    user_id=ctx.author.id,
                    user_identity=self._get_audit_identity(ctx.author),
                    game_key="shop",
                    amount_delta=amount,
                    balance_before=bal["previous_balance"],
                    balance_after=bal["new_balance"],
                    outcome=f"mystery_box_cash_{amount}",
                )
                embed.description = f"💰 **CASH!** You found **{amount:,}** Bucks!\nWallet: {bal['new_balance']:,}"
            elif roll < 0.80:
                pool = [c for c in CREW_ITEM_IDS]
                drop = random.choice(pool)
                await self.server_leaderboard.modify_inventory(ctx.author.id, drop, 1)
                embed.description = f"🎖️ **CREW DROP!** You found a **{SHOP_ITEMS[drop]['name']}** (`{drop}`)!"
            elif roll < 0.92:
                drop = random.choice(["pet_egg_common", "pet_egg_uncommon"])
                await self.server_leaderboard.modify_inventory(ctx.author.id, drop, 1)
                embed.description = f"🥚 **EGG DROP!** You found a **{SHOP_ITEMS[drop]['name']}** (`{drop}`)!"
            else:
                drop = random.choice(["luck_charm", "streak_save", "wordle_hint", "activity_double"])
                await self.server_leaderboard.modify_inventory(ctx.author.id, drop, 1)
                embed.description = f"✨ **RARE DROP!** You found a **{SHOP_ITEMS[drop]['name']}** (`{drop}`)!"

        elif item_id == "wish":
            cost = SHOP_ITEMS["wish"]["cost"]
            # Heavy-curve roll: median ~0.5x, rare 10x jackpot.
            roll = random.random() ** 2.5
            multiplier = round(roll * 10, 2)
            payout = int(cost * multiplier)
            if payout > 0:
                bal = await self.server_leaderboard.modify_currency(ctx.author.id, payout)
                await self._record_audited_transaction(
                    user_id=ctx.author.id,
                    user_identity=self._get_audit_identity(ctx.author),
                    game_key="shop",
                    amount_delta=payout,
                    balance_before=bal["previous_balance"],
                    balance_after=bal["new_balance"],
                    outcome=f"wish_payout_{multiplier:g}x",
                )
                wallet_line = f"💰 Wallet: {bal['new_balance']:,}"
            else:
                wallet_line = ""
            net = payout - cost
            sign = "+" if net >= 0 else ""
            embed.colour = discord.Colour.gold() if multiplier >= 5 else discord.Colour.green() if net > 0 else discord.Colour.red()
            embed.description = (
                f"🪙 **Wish granted!** The well returned **{multiplier:g}×** = **{payout:,}** Bucks "
                f"(net {sign}{net:,}).\n{wallet_line}"
            )

        elif item_id == "echo":
            await self.server_leaderboard.set_buff(
                ctx.author.id, echo_expires_at=time.time() + SHOP_ECHO_DURATION,
            )
            embed.description = (
                "📢 **Echo** activated. For the next **7 days**, once a day the bot will repost "
                "one of your recent messages without attribution into a random allowed channel. Have fun."
            )

        elif item_id == "trigger":
            if not extra_args or not extra_args.strip():
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, "❌ You need a keyword! Example: `!use trigger pineapple` (Item returned to bag).",
                )
            keyword = extra_args.strip().split()[0][:20].lower()
            if len(keyword) < 3:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, "❌ Keyword must be at least 3 characters. (Item returned to bag).",
                )
            await self.server_leaderboard.set_buff(
                ctx.author.id,
                trigger_keyword=keyword,
                trigger_expires_at=time.time() + SHOP_TRIGGER_DURATION,
            )
            embed.description = (
                f"🎤 **Custom Trigger** set to **“{keyword}”** for **24h**. "
                f"The bot will react with 🎯 whenever you send a message containing this word."
            )

        elif item_id == "round":
            recipients = await self._collect_round_recipients(ctx)
            if not recipients:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, "❌ No active users in this channel in the last hour. (Item returned to bag).",
                )
            paid = 0
            for uid in recipients:
                pay = await self.server_leaderboard.modify_currency(uid, SHOP_ROUND_PAYOUT_PER_USER)
                paid += SHOP_ROUND_PAYOUT_PER_USER
                await self._record_audited_transaction(
                    user_id=uid,
                    user_identity={"display_name": f"user_{uid}"},
                    game_key="shop",
                    amount_delta=SHOP_ROUND_PAYOUT_PER_USER,
                    balance_before=pay["previous_balance"],
                    balance_after=pay["new_balance"],
                    outcome=f"round_received_from_{ctx.author.id}",
                )
            embed.description = (
                f"🍻 **A round on {ctx.author.display_name}!** "
                f"+{SHOP_ROUND_PAYOUT_PER_USER:,} Bucks dropped to **{len(recipients)}** active "
                f"members of this channel (total payout **{paid:,}**)."
            )

        elif item_id == "pact":
            event = await self._trigger_pandoras_pact(ctx)
            embed.colour = discord.Colour.purple()
            embed.description = (
                f"📜 **PANDORA'S PACT OPENED!**\n\n"
                f"For the next **{SHOP_PACT_DURATION // 60} minutes**, the server is under:\n"
                f"### {event['title']}\n{event['desc']}\n\n"
                f"*Announcements broadcast to all lottery channels.*"
            )

        elif item_id == "loan":
            # The voucher buy already happened (cost = service fee). `!use loan <amount>` borrows.
            if not extra_args:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, f"❌ Specify how much to borrow. Example: `!use loan 100000` (max {SHOP_LOAN_MAX_PRINCIPAL:,}). (Item returned to bag).",
                )
            try:
                principal = int(extra_args.strip().split()[0].replace(",", ""))
            except ValueError:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(ctx, "❌ Borrow amount must be a number. (Item returned to bag).")
            if principal <= 0 or principal > SHOP_LOAN_MAX_PRINCIPAL:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, f"❌ Borrow amount must be between 1 and {SHOP_LOAN_MAX_PRINCIPAL:,}. (Item returned to bag).",
                )
            now = time.time()
            buffs = await self.server_leaderboard.get_buffs(ctx.author.id)
            if buffs.get("loan_owed", 0) > 0:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, f"❌ You already owe **{buffs['loan_owed']:,}** Bucks. `!repay` first. (Item returned to bag).",
                )
            if buffs.get("loan_locked_until", 0.0) > now:
                lock_h = int((buffs["loan_locked_until"] - now) // 3600)
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, f"❌ You defaulted on a loan recently. Locked out for **{lock_h}h** more. (Item returned to bag).",
                )
            owed = int(principal * SHOP_LOAN_REPAY_MULTIPLIER)
            due_at = now + SHOP_LOAN_TERM_SECONDS
            bal = await self.server_leaderboard.modify_currency(ctx.author.id, principal)
            await self._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=self._get_audit_identity(ctx.author),
                game_key="shop",
                amount_delta=principal,
                balance_before=bal["previous_balance"],
                balance_after=bal["new_balance"],
                outcome=f"loan_borrow_{principal}_owe_{owed}",
            )
            await self.server_leaderboard.set_buff(
                ctx.author.id, loan_owed=owed, loan_due_at=due_at,
            )
            due_label = datetime.datetime.utcfromtimestamp(due_at).strftime("%Y-%m-%d %H:%M UTC")
            embed.description = (
                f"🦈 **Loan extended.** You received **{principal:,}** Bucks. "
                f"Owe **{owed:,}** (×{SHOP_LOAN_REPAY_MULTIPLIER}) by **{due_label}**.\n"
                f"Use `!repay` to settle early. Defaulting costs **{int(SHOP_LOAN_DEFAULT_SOCIAL_PCT * 100)}%** of your social score.\n"
                f"💰 Wallet: {bal['new_balance']:,}"
            )

        elif item_id == "bounty":
            target_user = await self._resolve_dm_target(ctx, member, extra_args)
            if not target_user:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, "❌ Tag a target and optional pot. Example: `!use bounty @user 50000`. (Item returned to bag).",
                )
            if target_user.id == ctx.author.id:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(ctx, "❌ You can't put a bounty on yourself. (Item returned to bag).")
            # Optional pot is the trailing integer in extra_args
            pot = 0
            if extra_args:
                tokens = extra_args.strip().split()
                for tok in tokens[::-1]:
                    cleaned = tok.replace(",", "")
                    if cleaned.lstrip("-").isdigit():
                        pot = max(0, int(cleaned))
                        break
            if pot > 0:
                deduct = await self.server_leaderboard.modify_currency(ctx.author.id, -pot)
                if not deduct["success"]:
                    await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                    return await self._send_response(
                        ctx, f"❌ You don't have **{pot:,}** Bucks for that pot. (Item returned to bag).",
                    )
                await self._record_audited_transaction(
                    user_id=ctx.author.id,
                    user_identity=self._get_audit_identity(ctx.author),
                    game_key="shop",
                    amount_delta=-pot,
                    balance_before=deduct["previous_balance"],
                    balance_after=deduct["new_balance"],
                    outcome=f"bounty_posted_target_{target_user.id}_pot_{pot}",
                )
            await self.server_leaderboard.set_buff(
                ctx.author.id,
                bounty_target_id=int(target_user.id),
                bounty_pot=pot,
                bounty_expires_at=time.time() + SHOP_BOUNTY_DURATION,
            )
            target_name = getattr(target_user, "display_name", target_user.name)
            embed.colour = discord.Colour.red()
            embed.description = (
                f"🎯 **WANTED:** {target_name} — bounty posted by {ctx.author.display_name}.\n"
                f"Pot: **{pot:,}** Bucks. First player to beat **{target_name}** in any head-to-head "
                f"gambling game in the next **48h** claims it.\n"
                f"Check active bounties with `!bounties`."
            )

        elif item_id == "heist":
            target_user = await self._resolve_dm_target(ctx, member, extra_args)
            if not target_user:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, "❌ Tag a target. Example: `!use heist @user` (DM: `!use heist <user_id>`). (Item returned to bag).",
                )
            if target_user.id == ctx.author.id:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(ctx, "❌ You can't heist yourself. (Item returned to bag).")
            if self._is_admin_user(target_user.id):
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(ctx, "🛡️ The target is an admin. They smelled you coming. (Item returned to bag).")
            target_stats = await self.server_leaderboard.get_user_stats(target_user.id)
            target_balance = int(target_stats.get("currency", 0))
            success = random.random() < SHOP_HEIST_SUCCESS_CHANCE
            if success and target_balance > 0:
                pct = random.uniform(SHOP_HEIST_MIN_PCT, SHOP_HEIST_MAX_PCT)
                stolen = max(1, int(target_balance * pct))
                victim_bal = await self.server_leaderboard.modify_currency(target_user.id, -stolen, allow_negative=True)
                thief_bal = await self.server_leaderboard.modify_currency(ctx.author.id, stolen)
                await self._record_audited_transaction(
                    user_id=target_user.id,
                    user_identity={"display_name": getattr(target_user, "display_name", target_user.name)},
                    game_key="shop",
                    amount_delta=-stolen,
                    balance_before=victim_bal["previous_balance"],
                    balance_after=victim_bal["new_balance"],
                    outcome=f"heist_victim_thief_{ctx.author.id}",
                )
                await self._record_audited_transaction(
                    user_id=ctx.author.id,
                    user_identity=self._get_audit_identity(ctx.author),
                    game_key="shop",
                    amount_delta=stolen,
                    balance_before=thief_bal["previous_balance"],
                    balance_after=thief_bal["new_balance"],
                    outcome=f"heist_success_target_{target_user.id}",
                )
                embed.colour = discord.Colour.gold()
                embed.description = (
                    f"🦝 **Heist SUCCESS!** You lifted **{stolen:,}** Bucks ({pct*100:.1f}%) "
                    f"from your target. They have no idea who hit them."
                )
                # Notify target without revealing identity
                try:
                    notice = discord.Embed(
                        title="💸 Pickpocketed!",
                        description=f"Someone just heisted **{stolen:,}** Bucks from your wallet. No fingerprints.",
                        colour=discord.Colour.dark_grey(),
                    )
                    await target_user.send(embed=notice)
                except (discord.Forbidden, AttributeError, discord.HTTPException):
                    pass
            else:
                await self.server_leaderboard.modify_social_score(ctx.author.id, -SHOP_HEIST_FAIL_SOCIAL_LOSS)
                embed.colour = discord.Colour.dark_red()
                embed.description = (
                    f"🚨 **Heist FAILED!** The mark spotted you and called the cops. "
                    f"You lost the kit and **−{SHOP_HEIST_FAIL_SOCIAL_LOSS}** social score. Your target was notified — *with your name attached.*"
                )
                try:
                    notice = discord.Embed(
                        title="🚨 Heist Attempt!",
                        description=f"**{ctx.author.display_name}** just tried to rob you and got caught.",
                        colour=discord.Colour.red(),
                    )
                    await target_user.send(embed=notice)
                except (discord.Forbidden, AttributeError, discord.HTTPException):
                    pass

        elif item_id == "curse":
            target_user = await self._resolve_dm_target(ctx, member, extra_args)
            if not target_user:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(
                    ctx, "❌ Tag a target. Example: `!use curse @user` (DM: `!use curse <user_id>`). (Item returned to bag).",
                )
            if target_user.id == ctx.author.id:
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(ctx, "❌ You can't curse yourself. (Item returned to bag).")
            if self._is_admin_user(target_user.id):
                await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await self._send_response(ctx, "🛡️ Admins are warded. (Item returned to bag).")
            await self.server_leaderboard.set_buff(
                target_user.id,
                curse_expires_at=time.time() + SHOP_CURSE_DURATION,
            )
            target_name = getattr(target_user, "display_name", target_user.name)
            embed.colour = discord.Colour.dark_purple()
            embed.description = (
                f"☠️ **Curse cast** on **{target_name}**. Their next gambling win in the next 24h "
                f"will vanish. They've been DM'd with no attribution. "
                f"{'(Used in DM — your identity is safe.)' if is_dm else ''}"
            )
            try:
                notice = discord.Embed(
                    title="☠️ You've been cursed",
                    description=(
                        f"A shadowy figure cast a curse on you. Your next gambling win in the next 24h "
                        f"will vanish into thin air. No idea who did it."
                    ),
                    colour=discord.Colour.dark_purple(),
                )
                await target_user.send(embed=notice)
            except (discord.Forbidden, AttributeError, discord.HTTPException):
                pass

        else:
            await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1) # Refund Item
            return await self._send_response(ctx, f"❌ This item (`{item_id}`) doesn't have an effect programmed yet! (Item returned to bag).")

        target_suffix = f"_on_{member.id}" if member else ""
        audit_result = await self._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=self._get_audit_identity(ctx.author),
            game_key="shop",
            amount_delta=0,
            balance_before=0,
            balance_after=0,
            outcome=f"item_use_{item_id}{target_suffix}",
        )
        self._append_audit_footer(embed, audit_result["audit_id"])
        await self._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # Shop item helpers
    # ------------------------------------------------------------------

    async def _resolve_dm_target(self, ctx, member, extra_args):
        """Resolve a target user from either a guild Member arg or a user-id in extra_args.

        Returns a discord.User-like object (Member when in guild, fetched User in DM) or None.
        """
        if member is not None:
            return member
        if not extra_args:
            return None
        token = extra_args.strip().split()[0]
        # Strip mention wrappers <@123> / <@!123>
        if token.startswith("<@") and token.endswith(">"):
            token = token[2:-1].lstrip("!&")
        if not token.isdigit():
            return None
        try:
            user_id = int(token)
        except ValueError:
            return None
        # Try the cache first, then a fetch
        user = self.bot.get_user(user_id)
        if user is not None:
            return user
        try:
            return await self.bot.fetch_user(user_id)
        except (discord.NotFound, discord.HTTPException):
            return None

    async def _collect_round_recipients(self, ctx) -> list[int]:
        """Return user ids of distinct non-bot authors active in the channel within the last hour."""
        if ctx.guild is None or ctx.channel is None:
            return []
        cutoff = discord.utils.utcnow() - datetime.timedelta(seconds=SHOP_ROUND_ACTIVITY_WINDOW_SECONDS)
        seen: list[int] = []
        try:
            async for msg in ctx.channel.history(limit=200, after=cutoff):
                if msg.author.bot or msg.author.id == ctx.author.id:
                    continue
                if msg.author.id in seen:
                    continue
                seen.append(msg.author.id)
                if len(seen) >= SHOP_ROUND_MAX_RECIPIENTS:
                    break
        except discord.Forbidden:
            return []
        return seen

    PANDORAS_PACT_EVENTS = [
        {
            "key": "trivia_2x",
            "title": "🎲 Trivia Frenzy",
            "desc": "All trivia question rewards are **doubled** for the next hour. Get on `!trivia` now.",
        },
        {
            "key": "daily_2x",
            "title": "🎁 Generous Hour",
            "desc": "The next `!daily` claim pays **double** for everyone who claims in this window.",
        },
        {
            "key": "lucky_hour",
            "title": "🍀 Lucky Hour",
            "desc": "All gambling wins get a **+20% multiplier** for the next hour. Hit the casino.",
        },
        {
            "key": "lottery_double",
            "title": "🎟️ Double-Draw Lottery",
            "desc": "Tonight's lottery draw will pay the winner **2×** the pot. Buy more tickets.",
        },
    ]

    async def _trigger_pandoras_pact(self, ctx) -> dict:
        """Pick + activate a random Pact event, broadcast it, return the chosen event dict."""
        event = random.choice(self.PANDORAS_PACT_EVENTS)
        expires_at = time.time() + SHOP_PACT_DURATION
        self._active_pact = {
            "event_key": event["key"],
            "title": event["title"],
            "desc": event["desc"],
            "started_by": ctx.author.id,
            "started_by_name": getattr(ctx.author, "display_name", str(ctx.author)),
            "expires_at": expires_at,
        }
        # Broadcast to lottery channels (reused as global announcement channels)
        lottery_cog = self.bot.get_cog("Lottery")
        announce = discord.Embed(
            title="📜 PANDORA'S PACT OPENED!",
            description=(
                f"**{self._active_pact['started_by_name']}** spent 500,000 Bucks to unleash chaos.\n\n"
                f"### {event['title']}\n{event['desc']}\n\n"
                f"Duration: **{SHOP_PACT_DURATION // 60} minutes**."
            ),
            colour=discord.Colour.purple(),
        )
        if lottery_cog and hasattr(lottery_cog, "_get_lottery_channels") and hasattr(lottery_cog, "_send_to_channels"):
            try:
                channels = lottery_cog._get_lottery_channels()
                await lottery_cog._send_to_channels(channels, embed=announce)
            except Exception:
                logger.exception("Failed to broadcast Pandora's Pact")
        return event

    def get_active_pact(self) -> dict | None:
        """Return the active pact event dict or None if expired/missing.

        Public hook used by other cogs (trivia, casino, lottery) to check the buff.
        """
        pact = getattr(self, "_active_pact", None)
        if not pact:
            return None
        if pact["expires_at"] <= time.time():
            self._active_pact = None
            return None
        return pact

    async def collect_bounties_on(self, winner_id: int, loser_id: int) -> list[dict]:
        """Pay out every active bounty where ``loser_id`` is the target. Returns paid bounties.

        Each bounty is consumed once (cleared from the poster's buffs). The pot was already
        debited from the poster when the bounty was placed, so this is a pure credit to the
        winner plus a clear of the poster's bounty fields.
        """
        now = time.time()
        collected: list[dict] = []
        # We copy the data ref deliberately — the lock is held only inside the SL helpers.
        for user_key, entry in list(self.server_leaderboard._data.items()):
            buffs = entry.get("buffs") or {}
            if int(buffs.get("bounty_target_id", 0)) != int(loser_id):
                continue
            if float(buffs.get("bounty_expires_at", 0.0)) <= now:
                continue
            pot = int(buffs.get("bounty_pot", 0))
            poster_id = int(user_key)
            collected.append({"poster_id": poster_id, "pot": pot})
            await self.server_leaderboard.set_buff(
                poster_id,
                bounty_target_id=0,
                bounty_pot=0,
                bounty_expires_at=0.0,
            )
            if pot > 0:
                pay_result = await self.server_leaderboard.modify_currency(winner_id, pot)
                await self._record_audited_transaction(
                    user_id=winner_id,
                    user_identity={"display_name": f"user_{winner_id}"},
                    game_key="shop",
                    amount_delta=pot,
                    balance_before=pay_result["new_balance"] - pot,
                    balance_after=pay_result["new_balance"],
                    outcome=f"bounty_claim_target_{loser_id}_poster_{poster_id}",
                )
        return collected

    @commands.hybrid_command(name='repay')
    async def repay_loan(self, ctx):
        """Repay your active loan shark debt in full."""
        if not await self._ensure_allowed_channel(ctx):
            return
        buffs = await self.server_leaderboard.get_buffs(ctx.author.id)
        owed = int(buffs.get("loan_owed", 0))
        if owed <= 0:
            return await self._send_response(ctx, "✅ You don't owe the loan shark anything right now.")
        deduct = await self.server_leaderboard.modify_currency(ctx.author.id, -owed)
        if not deduct["success"]:
            return await self._send_response(
                ctx, f"❌ You need **{owed:,}** Bucks to repay. Wallet too low.",
            )
        await self.server_leaderboard.set_buff(
            ctx.author.id, loan_owed=0, loan_due_at=0.0,
        )
        await self._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=self._get_audit_identity(ctx.author),
            game_key="shop",
            amount_delta=-owed,
            balance_before=deduct["previous_balance"],
            balance_after=deduct["new_balance"],
            outcome="loan_repaid",
        )
        embed = discord.Embed(
            title="🦈 Loan Repaid",
            description=f"Debt of **{owed:,}** Bucks cleared. The shark waves you off.\n💰 Wallet: {deduct['new_balance']:,}",
            colour=discord.Colour.green(),
        )
        await self._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='bounties')
    async def list_bounties(self, ctx):
        """List active bounty contracts."""
        if not await self._ensure_allowed_channel(ctx):
            return
        now = time.time()
        active = []
        for user_key, entry in self.server_leaderboard._data.items():
            buffs = entry.get("buffs") or {}
            expires = float(buffs.get("bounty_expires_at", 0.0))
            target_id = int(buffs.get("bounty_target_id", 0))
            if expires <= now or target_id == 0:
                continue
            active.append({
                "poster_id": int(user_key),
                "target_id": target_id,
                "pot": int(buffs.get("bounty_pot", 0)),
                "expires_at": expires,
            })
        embed = discord.Embed(title="🎯 Active Bounties", colour=discord.Colour.red())
        if not active:
            embed.description = "*No bounties posted right now. Buy and use a `bounty` to start the hunt.*"
        else:
            active.sort(key=lambda b: -b["pot"])
            lines = []
            for b in active[:20]:
                remaining_h = max(0, int((b["expires_at"] - now) // 3600))
                lines.append(
                    f"• <@{b['target_id']}> — pot **{b['pot']:,}** · posted by <@{b['poster_id']}> · **{remaining_h}h** left"
                )
            embed.description = "\n".join(lines)
            embed.set_footer(text="Beat a target head-to-head in any gambling game to claim the pot.")
        await self._send_response(ctx, embed=embed, allowed_mentions=discord.AllowedMentions.none())

    async def _send_buy_help(self, ctx):
        """Send the paginated `!buy help` view, owned by the invoker."""
        pages = _build_buy_help_pages(ctx.clean_prefix)
        view = ShopPagesView(owner_id=ctx.author.id, pages=pages, rejection_label="buy help view")
        msg = await self._send_response(ctx, embed=pages[0], view=view)
        view.message = msg

    @buy.error
    async def buy_error(self, ctx, error):
        if isinstance(error, commands.BadArgument):
            return await self._send_buy_help(ctx)

    @use.error
    async def use_error(self, ctx, error):
        if isinstance(error, commands.BadArgument):
            return await self._send_response(ctx, embed=self._build_use_help_embed(ctx.clean_prefix))

    @staticmethod
    def _build_use_help_embed(prefix: str) -> discord.Embed:
        embed = discord.Embed(
            title="✨ Use Command — Usage Guide",
            colour=discord.Colour.gold(),
        )
        embed.add_field(
            name="Usage",
            value=(
                f"`{prefix}use <item_id>` — Use an item (if no target needed)\n"
                f"`{prefix}use <item_id> @user` — Use an item on someone\n"
                f"`{prefix}use help` — Show this help"
            ),
            inline=False,
        )
        embed.add_field(
            name="Classic Items",
            value=(
                f"• `{prefix}use flex` — Gain the Bot VIP role\n"
                f"• `{prefix}use timeout @user` — Mute someone for 60 seconds\n"
                f"• `{prefix}use rename @user NewName` — Force-rename for 24 hours\n"
                f"• `{prefix}use rename_5day @user NewName` — Force-rename for 5 days\n"
                f"• `{prefix}use anon_msg Your message here` — Anonymous message to channel\n"
                f"• `{prefix}use pet_slot` — +1 pet storage slot\n"
                f"• `{prefix}use pet_energy` — +5 extra pet battles today"
            ),
            inline=False,
        )
        embed.add_field(
            name="🍀 Buffs & Boosts",
            value=(
                f"• `{prefix}use luck_charm` — +10% gambling wins for 60 min\n"
                f"• `{prefix}use flair Custom Title` — Title under your name for 7 days\n"
                f"• `{prefix}use immunity` — 24h shield vs rename/timeout\n"
                f"• `{prefix}use streak_save` — *(passive)* auto-saves trivia streaks\n"
                f"• `{prefix}use wordle_hint` — Reveal a letter in your active Wordle\n"
                f"• `{prefix}use activity_extend` — +2,000 to today's activity cap\n"
                f"• `{prefix}use activity_double` — Next activity tick pays 2×\n"
                f"• `{prefix}use lotto_boost` — Next lottery ticket counts 10×"
            ),
            inline=False,
        )
        embed.add_field(
            name="🌀 Chaos",
            value=(
                f"• `{prefix}use mystery_box` — Random reward (with cursed outcomes)\n"
                f"• `{prefix}use wish` — Heavy-curve 0×–10× payout\n"
                f"• `{prefix}use pact` — 1-hour random server-wide chaos event"
            ),
            inline=False,
        )
        embed.add_field(
            name="🗡️ PvP & Schemes",
            value=(
                f"• `{prefix}use bounty @user 50000` — Wanted poster + pot\n"
                f"• `{prefix}use heist @user` — Steal 1–15% (30% success) **DM-OK**\n"
                f"• `{prefix}use curse @user` — Void target's next gambling win **DM-OK**\n"
                f"• `{prefix}use loan 100000` — Borrow from the loan shark · `{prefix}repay` to settle"
            ),
            inline=False,
        )
        embed.add_field(
            name="🎭 Personality",
            value=(
                f"• `{prefix}use echo` — Bot reposts your random messages for 7 days\n"
                f"• `{prefix}use trigger <word>` — Bot reacts 🎯 to your keyword for 24h\n"
                f"• `{prefix}use round` — Tip every active member in this channel"
            ),
            inline=False,
        )
        embed.add_field(
            name="Pet Eggs & Toys",
            value=(
                f"Pet eggs: use `{prefix}hatchegg <common|uncommon|rare>` (not `{prefix}use`).\n"
                f"Pet toys (`toy_ball`, `toy_rope`, `toy_puzzle`): use `{prefix}pet toy <toy_id>` to play!"
            ),
            inline=False,
        )
        embed.set_footer(text="!inventory shows items + active buffs. DM-OK items work in bot DMs to stay anonymous.")
        return embed

    @commands.hybrid_command(name="dispatch")
    async def dispatch(self, ctx):
        """Send one of your hired crew members on a mission for a chance at big rewards."""
        if not await self._ensure_allowed_channel(ctx):
            return
        if not await self._check_game_enabled(ctx, "dispatch"):
            return

        user_id = ctx.author.id

        # Load per-soldier cooldowns
        async with self.server_leaderboard._lock:
            entry = self.server_leaderboard._get_or_create_entry(user_id)
            dispatch_cooldowns = dict(entry.get("dispatch_cooldowns", {}))

        # Check crew inventory
        stats = await self.server_leaderboard.get_user_stats(user_id)
        crew_inv = {k: v for k, v in stats["inventory"].items() if k in CREW_ITEM_IDS}

        if not crew_inv:
            type_lines = "\n".join(
                f"• {SHOP_ITEMS[s]['name']} — **{SHOP_ITEMS[s]['cost']:,}** Bucks  *(Tier {SHOP_ITEMS[s].get('tier', 1)})*"
                for s in CREW_ITEM_IDS
            )
            embed = discord.Embed(
                title="🚫 No Crew Available",
                description=f"You have no specialists hired. Visit `!shop` to recruit one.\n\n**Available operatives:**\n{type_lines}",
                color=discord.Color.red(),
            )
            return await self._send_response(ctx, embed=embed)

        # Determine which soldiers are available vs. on cooldown
        now = time.time()
        available = []
        on_cooldown_lines = []
        for sid in CREW_ITEM_IDS:
            if crew_inv.get(sid, 0) <= 0:
                continue
            soldier = SHOP_ITEMS[sid]
            cd = soldier.get("cooldown", 3600)
            last_used = dispatch_cooldowns.get(sid, 0.0)
            elapsed = now - last_used
            if elapsed >= cd:
                available.append(sid)
            else:
                rem = int(cd - elapsed)
                h, r = divmod(rem, 3600)
                m, s = divmod(r, 60)
                time_str = f"{h}h {m}m" if h else f"{m}m {s}s"
                on_cooldown_lines.append(f"• {soldier['name']}: `{time_str}` remaining")

        if not available:
            embed = discord.Embed(
                title="⏳ All Operatives Resting",
                description="All your specialists are on cooldown:\n\n" + "\n".join(on_cooldown_lines),
                color=discord.Color.orange(),
            )
            return await self._send_response(ctx, embed=embed)

        # Pick a random mission
        mission = self._rng.choice(DISPATCH_MISSIONS)
        type_label = {"combat": "⚔️ Combat", "tech": "💻 Tech", "stealth": "🥷 Stealth"}.get(
            mission["type"], mission["type"].title()
        )

        # Show available operatives with their primary stat for this mission
        stat_key_map = {"combat": "power", "tech": "tech", "stealth": "stealth"}
        pk = stat_key_map.get(mission["type"], "power")
        stat_label = {"combat": "Power", "tech": "Tech", "stealth": "Stealth"}.get(mission["type"], "Stat")
        avail_lines = [
            f"• {SHOP_ITEMS[s]['name']} (T{SHOP_ITEMS[s].get('tier', 1)}) — {stat_label}: `{SHOP_ITEMS[s].get(pk, 0)}`"
            for s in available
        ]

        desc = f"{mission['desc']}\n\n**Type:** {type_label}\n\n**Available operatives:**\n" + "\n".join(avail_lines)
        if on_cooldown_lines:
            desc += "\n\n**On cooldown:** " + " | ".join(
                f"{SHOP_ITEMS[s]['name']} (`{l.split('`')[1]}`)" for s, l in zip(
                    [sid for sid in CREW_ITEM_IDS if crew_inv.get(sid, 0) > 0 and sid not in available],
                    on_cooldown_lines,
                )
            )

        embed = discord.Embed(
            title=f"{mission['emoji']} New Contract: {mission['name']}",
            description=desc,
            color=discord.Color.blue(),
        )
        embed.set_footer(text="Select an operative from the dropdown to begin.")

        view = DispatchQuestView(self, ctx, crew_inv, mission, dispatch_cooldowns)
        msg = await self._send_response(ctx, embed=embed, view=view)
        view.message = msg

    @commands.hybrid_command(name='daily', aliases=['payday','d','D'])
    async def daily(self, ctx):
        """Claim your daily free Bucks reward once per reset window."""
        if not await self._ensure_allowed_channel(ctx):
            return
        if not await self._ensure_not_high_roller_channel(ctx):
            return

        from utils.rpg_stats import luck_bonus_multiplier, get_effective_stat
        rpg = await self.server_leaderboard.get_rpg_stats(ctx.author.id)
        luck = get_effective_stat(rpg, "luck", rpg.get("perks", []))
        luck_mult = luck_bonus_multiplier(luck)

        result = await self.server_leaderboard.claim_daily(ctx.author.id, luck_multiplier=luck_mult)
        reset_time_display = self._format_daily_reset_time()

        embed = discord.Embed(title="Daily Reward", colour=discord.Colour.blue())
        if result["success"]:
            await self.server_leaderboard.award_rpg_xp(ctx.author.id, 7)
            # 📜 Pandora's Pact: 🎁 Generous Hour doubles the daily payout.
            pact = self.get_active_pact()
            pact_bonus = 0
            if pact and pact.get("event_key") == "daily_2x":
                pact_bonus = int(result["reward"])
                bal = await self.server_leaderboard.modify_currency(ctx.author.id, pact_bonus)
                result["new_balance"] = bal["new_balance"]
            embed.colour = discord.Colour.green()
            luck_bonus = result.get("luck_bonus", 0)
            tier_bonus = result.get("tier_bonus", 0)
            bonus_line = f"\n🍀 **+{luck_bonus} Luck bonus** (LCK {luck})" if luck_bonus > 0 else ""
            tier_line = f"\n{result.get('tier_name', 'Regular')} tier bonus: **+{tier_bonus}**" if tier_bonus > 0 else ""
            pact_line = f"\n📜 **+{pact_bonus} Pandora's Pact (Generous Hour)** doubled the payout!" if pact_bonus > 0 else ""
            embed.description = (
                f"PAYDAY! You claimed your daily **{result['reward']}** bucks!{bonus_line}{tier_line}{pact_line}\n"
                f"New Wallet Balance: **{result['new_balance']}**\n"
                f"🔮 **+7 RPG XP** earned\n"
                f"Next Reset: {reset_time_display} local host time"
            )
        else:
            embed.colour = discord.Colour.orange()
            rem = int(result["remaining_seconds"])
            hours, remainder = divmod(rem, 3600)
            minutes, seconds = divmod(remainder, 60)
            embed.description = (
                "You already claimed your daily reward.\n"
                f"Come back in **{hours}h {minutes}m {seconds}s**.\n"
                f"Daily Reset Time: {reset_time_display} local host time"
            )
        await self._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='currency', aliases=['rates', 'economy', 'odds'])
    async def currency(self, ctx):
        """Show the bot's earning methods, odds, payouts, and economy reference info."""
        if not await self._ensure_allowed_channel(ctx):
            return

        view = RatesView(self, ctx)
        embed = view.build_embed("earning")
        await self._send_response(ctx, embed=embed, view=view)

    @commands.hybrid_command(name='transfer')
    @app_commands.describe(target="User to transfer bucks to", amount="Amount to transfer")
    async def transfer(self, ctx, target: discord.Member, amount: int):
        """Transfer Bucks from your wallet to another member, subject to cooldowns and checks."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if amount <= 0:
            embed = discord.Embed(
                title="Transfer Failed",
                description="Transfer amount must be positive.",
                colour=discord.Colour.red(),
            )
            return await self._send_response(ctx, embed=embed)

        transfer_result = await self.server_leaderboard.transfer_currency(ctx.author.id, target.id, amount)
        if not transfer_result["success"]:
            reason = transfer_result["reason"]
            embed = discord.Embed(
                title="Transfer Failed",
                description=reason,
                colour=discord.Colour.red(),
            )
            if "remaining_seconds" in transfer_result:
                minutes = transfer_result["remaining_seconds"] // 60
                seconds = transfer_result["remaining_seconds"] % 60
                embed.add_field(name="Cooldown Remaining", value=f"{minutes}m {seconds}s", inline=False)
            return await self._send_response(ctx, embed=embed)

        # Record in audit for sender
        sender_identity = self._get_audit_identity(ctx.author)
        sender_audit = await self._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=sender_identity,
            game_key="transfer",
            amount_delta=-amount,
            balance_before=transfer_result["from_balance"] + amount,
            balance_after=transfer_result["from_balance"],
            outcome="transfer_out",
        )

        # Record in audit for receiver
        receiver_identity = self._get_audit_identity(target)
        receiver_audit = await self._record_audited_transaction(
            user_id=target.id,
            user_identity=receiver_identity,
            game_key="transfer",
            amount_delta=amount,
            balance_before=transfer_result["to_balance"] - amount,
            balance_after=transfer_result["to_balance"],
            outcome="transfer_in",
        )

        embed = discord.Embed(
            title="Transfer Successful",
            description=f"Transferred **{amount:,}** Bot Bucks to {target.mention}.",
            colour=discord.Colour.green(),
        )
        embed.add_field(name="Your New Wallet Balance", value=f"**{transfer_result['from_balance']}** bucks", inline=True)
        embed.add_field(name=f"{target.display_name}'s New Wallet Balance", value=f"**{transfer_result['to_balance']}** bucks", inline=True)
        embed.add_field(name="Transaction ID", value=f"`{sender_audit['audit_id']}`", inline=False)
        embed.set_footer(text="Transfers have a 10-minute cooldown. Use !rates for more info.")
        await self._send_response(ctx, embed=embed)

    NON_GIFTABLE_ITEMS = frozenset({"flex", "pet_slot", "pet_energy"})

    @commands.command(name="gift")
    async def gift_cmd(self, ctx, target: discord.Member = None, item_id: str = None, qty: int = 1):
        """Gift an inventory item to another player."""
        if not await self._ensure_allowed_channel(ctx):
            return

        prefix = ctx.clean_prefix
        if target is None or item_id is None:
            embed = discord.Embed(
                title="🎁 Gift — Usage",
                description=f"`{prefix}gift @user <item_id> [qty]`\nSee `{prefix}shop` for item IDs or `{prefix}inventory` to see what you own.",
                colour=discord.Colour.gold(),
            )
            return await self._send_response(ctx, embed=embed)

        if target.id == ctx.author.id:
            return await self._send_response(ctx, embed=build_status_embed("❌ You can't gift items to yourself."))
        if target.bot:
            return await self._send_response(ctx, embed=build_status_embed("❌ You can't gift items to bots."))

        item_id = item_id.lower()
        if item_id not in SHOP_ITEMS:
            return await self._send_response(ctx, embed=build_status_embed(f"❌ Unknown item `{item_id}`. Check `{prefix}shop`."))
        if item_id in self.NON_GIFTABLE_ITEMS:
            return await self._send_response(ctx, embed=build_status_embed(f"❌ **{SHOP_ITEMS[item_id]['name']}** cannot be gifted."))

        qty = max(1, qty)
        remove_result = await self.server_leaderboard.modify_inventory(ctx.author.id, item_id, -qty)
        if not remove_result["success"]:
            return await self._send_response(ctx, embed=build_status_embed(
                f"❌ You don't have **{qty}x** of that item. Check `{prefix}inventory`."
            ))

        await self.server_leaderboard.modify_inventory(target.id, item_id, qty)

        sender_audit = await self._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=self._get_audit_identity(ctx.author),
            game_key="gift",
            amount_delta=0,
            balance_before=0,
            balance_after=0,
            outcome=f"gift_out_{item_id}_x{qty}",
        )

        await self._record_audited_transaction(
            user_id=target.id,
            user_identity=self._get_audit_identity(target),
            game_key="gift",
            amount_delta=0,
            balance_before=0,
            balance_after=0,
            outcome=f"gift_in_{item_id}_x{qty}",
        )

        item_name = SHOP_ITEMS[item_id]["name"]
        embed = discord.Embed(
            title="🎁 Gift Sent!",
            description=f"{ctx.author.mention} gifted **{qty}x {item_name}** to {target.mention}!",
            colour=discord.Colour.green(),
        )
        embed.add_field(name="Transaction ID", value=f"`{sender_audit['audit_id']}`", inline=False)
        await self._send_response(ctx, embed=embed)

    @commands.command(name='tip')
    async def tip(self, ctx, *, amount_str: str = None):
        """Tip the bot admins by splitting a donation evenly among their wallets."""
        if not await self._ensure_allowed_channel(ctx):
            return

        prefix = ctx.clean_prefix

        # Handle help subcommand
        if amount_str and amount_str.strip().lower() == "help":
            embed = discord.Embed(
                title="💝 Tip Command — Usage Guide",
                description="Donate Bucks from your wallet, split evenly among the bot admins.",
                colour=discord.Colour.magenta(),
            )
            embed.add_field(
                name="Usage",
                value=(
                    f"`{prefix}tip <amount>` — Split the amount evenly among all admins\n"
                    f"`{prefix}tip help` — This help text"
                ),
                inline=False,
            )
            embed.add_field(
                name="Details",
                value=(
                    "The amount is divided evenly among all configured admins.\n"
                    "Any remainder (from integer division) stays in your wallet.\n"
                    "You must have enough Bucks in your wallet to cover the full tip."
                ),
                inline=False,
            )
            return await self._send_response(ctx, embed=embed)

        if amount_str is None:
            return await self._send_response(ctx, f"❌ Usage: `{prefix}tip <amount>` or `{prefix}tip help`")

        try:
            amount = int(amount_str.replace(",", ""))
        except ValueError:
            return await self._send_response(ctx, f"❌ Invalid amount. Usage: `{prefix}tip <amount>`")

        if amount <= 0:
            return await self._send_response(ctx, "❌ Tip amount must be positive.")

        admin_ids = [aid for aid in ADMIN_USER_IDS if aid != ctx.author.id]
        if not admin_ids:
            return await self._send_response(ctx, "❌ No admins configured to receive tips.")

        per_admin = amount // len(admin_ids)
        if per_admin <= 0:
            return await self._send_response(ctx, f"❌ Amount too small to split among {len(admin_ids)} admins.")

        actual_total = per_admin * len(admin_ids)

        # Deduct from tipper
        res = await self.server_leaderboard.modify_currency(ctx.author.id, -actual_total)
        if not res["success"]:
            return await self._send_response(ctx, f"❌ You don't have enough Bucks! You need **{actual_total:,}**.")

        # Audit the tip out
        sender_identity = self._get_audit_identity(ctx.author)
        audit = await self._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=sender_identity,
            game_key="tip",
            amount_delta=-actual_total,
            balance_before=res["previous_balance"],
            balance_after=res["new_balance"],
            outcome="tip_out",
        )

        # Resolve admin members before moving money
        resolved_admins = []
        for aid in admin_ids:
            member = ctx.guild.get_member(aid)
            if member is None:
                try:
                    member = await ctx.guild.fetch_member(aid)
                except discord.HTTPException:
                    member = None
            resolved_admins.append((aid, member))

        valid_admins = [(aid, m) for aid, m in resolved_admins if m is not None]
        if not valid_admins:
            # Refund — no admins could be resolved
            await self.server_leaderboard.modify_currency(ctx.author.id, actual_total)
            return await self._send_response(ctx, "❌ Could not find any admin members in this server. Tip refunded.")

        # Refund the share for any admins that couldn't be resolved
        unresolved_count = len(admin_ids) - len(valid_admins)
        if unresolved_count > 0:
            refund = per_admin * unresolved_count
            await self.server_leaderboard.modify_currency(ctx.author.id, refund)
            actual_total -= refund
            tipper_stats = await self.server_leaderboard.get_user_stats(ctx.author.id)
            res["new_balance"] = tipper_stats["currency"]

        # Credit each resolved admin
        admin_mentions = []
        for aid, member in valid_admins:
            admin_res = await self.server_leaderboard.modify_currency(aid, per_admin)
            admin_mentions.append(member.mention)
            admin_identity = self._get_audit_identity(member)
            await self._record_audited_transaction(
                user_id=aid,
                user_identity=admin_identity,
                game_key="tip",
                amount_delta=per_admin,
                balance_before=admin_res["previous_balance"],
                balance_after=admin_res["new_balance"],
                outcome="tip_in",
            )

        # Award +1 social score (once per calendar day across tip/donate)
        scored = await self.server_leaderboard.try_award_generosity_score(ctx.author.id)

        embed = discord.Embed(
            title="💝 Thank You for the Tip!",
            description=f"{ctx.author.mention} generously tipped **{actual_total:,}** Bot Bucks!",
            colour=discord.Colour.magenta(),
        )
        embed.add_field(name="Split Among", value=", ".join(admin_mentions), inline=False)
        embed.add_field(name="Each Admin Received", value=f"**{per_admin:,}** Bucks", inline=True)
        embed.add_field(name="Your New Balance", value=f"**{res['new_balance']:,}** Bucks", inline=True)
        if scored:
            embed.add_field(name="Social Score", value="+1 for your generosity!", inline=True)
        embed.add_field(name="Transaction ID", value=f"`{audit['audit_id']}`", inline=False)
        embed.set_footer(text="Your generosity is appreciated! 💖")
        await self._send_response(ctx, embed=embed)

    @commands.command(name='donate', aliases=['givelotto'])
    async def donate(self, ctx, *, amount_str: str = None):
        """Donate Bucks from your wallet directly into the lottery jackpot."""
        if not await self._ensure_allowed_channel(ctx):
            return

        prefix = ctx.clean_prefix

        # Handle help subcommand
        if amount_str and amount_str.strip().lower() == "help":
            embed = discord.Embed(
                title="🎁 Donate Command — Usage Guide",
                description="Donate Bucks from your wallet directly into the lottery pot.",
                colour=discord.Colour.teal(),
            )
            embed.add_field(
                name="Usage",
                value=(
                    f"`{prefix}donate <amount>` — Add Bucks to the lottery jackpot\n"
                    f"`{prefix}givelotto <amount>` — Same command, different name\n"
                    f"`{prefix}donate help` — This help text"
                ),
                inline=False,
            )
            embed.add_field(
                name="Details",
                value=(
                    "The full amount is deducted from your wallet and added to tonight's lottery pot.\n"
                    "This does **not** buy you tickets — use `!buyticket` for that.\n"
                    "Your donation makes the jackpot bigger for everyone!"
                ),
                inline=False,
            )
            return await self._send_response(ctx, embed=embed)

        if amount_str is None:
            return await self._send_response(ctx, f"❌ Usage: `{prefix}donate <amount>` or `{prefix}donate help`")

        try:
            amount = int(amount_str.replace(",", ""))
        except ValueError:
            return await self._send_response(ctx, f"❌ Invalid amount. Usage: `{prefix}donate <amount>`")

        if amount <= 0:
            return await self._send_response(ctx, "❌ Donation amount must be positive.")

        lottery_cog = self.bot.get_cog("Lottery")
        if not lottery_cog:
            return await self._send_response(ctx, "❌ The lottery system is not available right now.")

        # Pay-to-win guard: if the donor already holds tickets in the current
        # draw, block the donation. Otherwise a player could pump the pot they're
        # competing for. Point them at !tip instead (which is a peer-to-peer
        # transfer, not a pot-pumping action).
        current_tickets = lottery_cog.data.get("tickets", [])
        if any(int(t.get("user_id", 0)) == ctx.author.id for t in current_tickets):
            return await self._send_response(
                ctx,
                "❌ You already hold tickets in tonight's lottery — donating now "
                "would pump a pot you're competing for. Try `!tip` instead if you "
                "want to gift Bucks to another player.",
            )

        # Deduct from donor
        res = await self.server_leaderboard.modify_currency(ctx.author.id, -amount)
        if not res["success"]:
            return await self._send_response(ctx, f"❌ You don't have enough Bucks! You need **{amount:,}**.")

        # Add to lottery pot
        lottery_cog.data["pot"] += amount
        lottery_cog.save_data()

        # Audit the donation
        sender_identity = self._get_audit_identity(ctx.author)
        audit = await self._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=sender_identity,
            game_key="lottery_donate",
            amount_delta=-amount,
            balance_before=res["previous_balance"],
            balance_after=res["new_balance"],
            outcome="donation",
        )

        # Award +1 social score (once per calendar day across tip/donate)
        scored = await self.server_leaderboard.try_award_generosity_score(ctx.author.id)

        embed = discord.Embed(
            title="🎁 Thank You for Your Generosity!",
            description=f"{ctx.author.mention} donated **{amount:,}** Bot Bucks to the lottery pot!",
            colour=discord.Colour.teal(),
        )
        embed.add_field(name="New Jackpot", value=f"**{lottery_cog.data['pot']:,}** Bot Bucks", inline=True)
        embed.add_field(name="Your New Balance", value=f"**{res['new_balance']:,}** Bucks", inline=True)
        if scored:
            embed.add_field(name="Social Score", value="+1 for your generosity!", inline=True)
        embed.add_field(name="Transaction ID", value=f"`{audit['audit_id']}`", inline=False)
        embed.set_footer(text="The jackpot grows! Everyone playing tonight thanks you! 🎟️")
        await self._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='rank', aliases=['bal', 'balance', 'score', 'stats', 'statistics', 'rpgstats', 'rpgprofile', 'charstats'])
    @app_commands.describe(member="User to check (defaults to yourself)")
    async def rank(self, ctx, member: discord.Member | None = None):
        """Show a quick snapshot of wallet, social score, activity, and game records."""
        if not await self._ensure_allowed_channel(ctx):
            return

        target = member or ctx.author
        stats = await self.server_leaderboard.get_user_stats(target.id)
        recent_transactions = await self.gambling_audit.get_recent_transaction_count(target.id)
        overall_record = stats["game_stats"]["overall"]

        selected_title = await self.achievement_mgr.get_selected_title(target.id)
        title_suffix = f" — {selected_title}" if selected_title else ""
        embed = discord.Embed(title=f"{target.display_name}'s Stats{title_suffix}", colour=discord.Colour.green())
        tier = get_social_tier(stats["social_score"])
        embed.add_field(name="🏆 Social Score", value=f"**{stats['social_score']}** — {tier['emoji']} {tier['name']}", inline=True)
        embed.add_field(name="💰 Bot Bucks", value=f"**{stats['currency']}**", inline=True)
        embed.add_field(name="🧾 Transactions", value=f"Last hour: **{recent_transactions}**\nTotal: **{stats['total_gambling_transactions']}**", inline=True)
        embed.add_field(name="📊 Activity", value=f"Messages: {stats['heard_messages']} | Voice: {stats['voice_minutes']} mins", inline=False)
        embed.add_field(
            name="📈 Overall Record",
            value=self._format_record_line("Total", overall_record),
            inline=False,
        )

        # Display labels for each game key
        game_display_names = {
            "gamble": "Gamble", "roulette": "Roulette", "blackjack": "Blackjack",
            "craps": "Craps", "slots": "Slots", "highlow": "High-Low",
            "coinflip": "Coinflip", "war": "War", "numguess": "Num Guess",
            "pickdoor": "Pick-a-Door", "horserace": "Horse Race", "keno": "Keno",
            "videopoker": "Video Poker", "mines": "Mines", "plinko": "Plinko",
            "hangman": "Hangman", "baccarat": "Baccarat", "scratch": "Scratch Cards",
            "xtremeholdem": "Xtreme Hold'em", "paigow": "Pai Gow",
            "sicbo": "Sic Bo", "wheel": "Wheel of Fortune",
            "threecardpoker": "Three Card Poker", "caribbeanstud": "Caribbean Stud",
            "letitride": "Let It Ride",
            "trivia": "Trivia", "triviaall": "Trivia All",
            "aitrivia": "AI Trivia", "aitriviaall": "AI Trivia All",
            "quest": "Quest",
            "poker": "Poker", "lottery": "Lottery", "dispatch": "Dispatch",
            "rpgquest": "RPG Quest", "jeffprady": "Jeffprady",
            "owquiz": "OW Quiz",
            "fortnitequiz": "Fortnite Quiz",
            "pets": "Pet Battles",
            "duel": "Duel",
            "wordle": "Wordle",
            "visualxtremeholdem": "Xtreme Hold'em (Activity)",
            "visualpoker": "Poker (Activity)",
            "drivingsim": "Driving Sim (Activity)",
            "visualcoinflip": "Coin Flip (Activity)",
            "visualvideopoker": "Video Poker (Activity)",
            "visualblackjack": "Blackjack (Activity)",
            "visualslots": "Slots (Activity)",
            "visualhighlow": "High-Low (Activity)",
            "visualhorserace": "Horse Race (Activity)",
            "visualwar": "War (Activity)", "visualbaccarat": "Baccarat (Activity)",
            "visualroulette": "Roulette (Activity)", "visualkeno": "Keno (Activity)",
            "visualplinko": "Plinko (Activity)", "visualmines": "Mines (Activity)",
            "wavelength": "Wavelength (Activity)",
            "cribbage": "Cribbage (Activity)", "ginrummy": "Gin Rummy (Activity)",
            "risk": "Risk (Activity)",
            "liarsdice": "Liar's Dice (Activity)", "battleship": "Battleship (Activity)",
            "pettourney": "Pet Tournament (Activity)", "horselive": "Live Derby (Activity)",
            "tower": "The Tower (Activity)", "solitaire": "Solitaire (Activity)",
            "puzzle2048": "2048 (Activity)", "imposter": "Imposter (Activity)",
            "pokertourney": "Poker Tournament (Activity)", "codenames": "Codenames (Activity)",
            "gauntlet": "Gauntlet (Activity)", "wrestling": "Wrestling Ring (Activity)",
            "royale": "Bucks Royale (Activity)",
            "prophunt": "Hide & Hunt (Activity)",
            "crossy": "Crossy Bucks (Activity)",
            "dogbowl": "Dogbowl (Activity)",
            "orbital_golf": "Orbital Golf (Activity)",
            "apologies": "Apologies (Activity)",
            "aimtrainer": "Aim Trainer (Activity)",
        }
        # Only show games the user has actually played
        game_lines = []
        for key, label in game_display_names.items():
            record = stats["game_stats"].get(key)
            if record and record.get("total", 0) > 0:
                game_lines.append(self._format_record_line(label, record))

        if game_lines:
            embed.add_field(name="🎲 Game Records", value=_truncate("\n".join(game_lines), _FIELD_VALUE_MAX), inline=False)
        else:
            embed.add_field(name="🎲 Game Records", value="No games played yet.", inline=False)

        # RPG stats section
        rpg = await self.server_leaderboard.get_rpg_stats(target.id)
        rpg_level = rpg.get("level", 1)
        rpg_xp = rpg.get("xp", 0)
        rpg_xp_next = rpg_level * 100
        rpg_progress = min(rpg_xp / rpg_xp_next, 1.0) if rpg_xp_next > 0 else 0
        rpg_bar_filled = int(rpg_progress * 10)
        rpg_bar = "█" * rpg_bar_filled + "░" * (10 - rpg_bar_filled)
        unspent = rpg.get("unspent_stat_points", 0)
        perk_pts = rpg.get("perk_points", 0)
        rpg_value = (
            f"**Level {rpg_level}** — {rpg_bar} {rpg_xp}/{rpg_xp_next} XP\n"
            f"⚔️ STR {rpg.get('strength', 5)} · "
            f"🏃 AGI {rpg.get('agility', 5)} · "
            f"🧠 INT {rpg.get('intelligence', 5)} · "
            f"🍀 LCK {rpg.get('luck', 5)} · "
            f"😈 DEGEN {rpg.get('degenerate', 0)}"
            + (f"\n✨ **{unspent} unspent stat point(s)** — use `!skilltree`" if unspent > 0 else "")
            + (f"\n🌟 **{perk_pts} perk point(s)** available — use `!skilltree`" if perk_pts > 0 else "")
        )
        embed.add_field(name="⚔️ RPG Profile", value=rpg_value, inline=False)

        unlocked_ids = await self.achievement_mgr.get_unlocked(target.id)
        total_achievements = len(ACHIEVEMENTS)
        unlocked_count = len(unlocked_ids)
        if unlocked_count > 0:
            embed.add_field(
                name="🏅 Achievements",
                value=f"**{unlocked_count}/{total_achievements}** unlocked — use `!achievements` to view",
                inline=False,
            )

        await self._send_response(ctx, embed=embed)
        if target.id == ctx.author.id:
            await self.check_achievements(ctx, ctx.author)

    @commands.command(name="achievements", aliases=["ach"])
    async def achievements_cmd(self, ctx, member: discord.Member | None = None):
        """View your achievement progress and unlocked milestones."""
        if not await self._ensure_allowed_channel(ctx):
            return

        target = member or ctx.author
        stats = await self.server_leaderboard.get_user_stats(target.id)
        rpg = await self.server_leaderboard.get_rpg_stats(target.id)
        ach_stats = build_achievement_stats(stats, rpg)
        progress = await self.achievement_mgr.get_progress(target.id, ach_stats)

        unlocked = [a for a in progress if a["unlocked"]]
        locked = [a for a in progress if not a["unlocked"]]

        selected = await self.achievement_mgr.get_selected_title(target.id)
        all_items = (
            [f"{a['emoji']} **{a['name']}** — {a['description']}" for a in unlocked]
            + [f"🔒 {a['name']} — {a['description']}" for a in locked]
        )
        per_page = 15
        pages: list[discord.Embed] = []
        for i in range(0, max(len(all_items), 1), per_page):
            chunk = all_items[i : i + per_page]
            page_num = (i // per_page) + 1
            total_pages = max(1, -(-len(all_items) // per_page))
            embed = discord.Embed(
                title=f"🏅 {target.display_name}'s Achievements — {len(unlocked)}/{len(progress)}",
                description="\n".join(chunk) if chunk else "No achievements yet.",
                colour=discord.Colour.gold(),
            )
            footer_parts = [f"Page {page_num}/{total_pages}"]
            if selected:
                footer_parts.append(f"Active title: {selected}")
            elif target.id == ctx.author.id:
                titles = [a["title"] for a in unlocked if a.get("title")]
                if titles:
                    footer_parts.append(f"{len(titles)} title(s) available — use !title <name>")
            embed.set_footer(text=" | ".join(footer_parts))
            pages.append(embed)

        if len(pages) <= 1:
            await self._send_response(ctx, embed=pages[0])
        else:
            view = AchievementPagesView(ctx.author.id, pages)
            msg = await self._send_response(ctx, embed=pages[0], view=view)
            view.message = msg

        if target.id == ctx.author.id:
            await self.check_achievements(ctx, ctx.author)

    @commands.command(name="title")
    async def title_cmd(self, ctx, *, title_name: str | None = None):
        """Select an achievement title to display on your rank card, or clear it."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if title_name is None or title_name.lower() in ("help", "list"):
            unlocked_ids = await self.achievement_mgr.get_unlocked(ctx.author.id)
            titles = [
                ACHIEVEMENT_MAP[aid]["title"]
                for aid in unlocked_ids
                if aid in ACHIEVEMENT_MAP and ACHIEVEMENT_MAP[aid].get("title")
            ]
            selected = await self.achievement_mgr.get_selected_title(ctx.author.id)
            if not titles:
                return await self._send_response(ctx, embed=build_status_embed(
                    "🏅 You haven't unlocked any titles yet. Keep playing to earn them!"
                ))
            lines = []
            for t in titles:
                marker = " ✅" if t == selected else ""
                lines.append(f"• **{t}**{marker}")
            embed = discord.Embed(
                title="🏅 Available Titles",
                description="\n".join(lines),
                colour=discord.Colour.gold(),
            )
            embed.set_footer(text="Use !title <name> to equip, or !title clear to remove")
            return await self._send_response(ctx, embed=embed)

        if title_name.lower() in ("clear", "none", "remove"):
            await self.achievement_mgr.set_selected_title(ctx.author.id, None)
            return await self._send_response(ctx, embed=build_status_embed("✅ Title cleared."))

        success = await self.achievement_mgr.set_selected_title(ctx.author.id, title_name)
        if success:
            await self._send_response(ctx, embed=build_status_embed(f"✅ Title set to **{title_name}**."))
        else:
            await self._send_response(ctx, embed=build_status_embed(
                f"❌ You don't have the title **{title_name}**. Use `!title list` to see available titles."
            ))

    @commands.hybrid_command(name='mystats', aliases=['dashboard'])
    @app_commands.describe(member="User to check (defaults to yourself)")
    async def mystats(self, ctx, member: discord.Member | None = None):
        """Show a comprehensive personal statistics dashboard."""
        if not await self._ensure_allowed_channel(ctx):
            return

        target = member or ctx.author
        stats = await self.server_leaderboard.get_user_stats(target.id)
        game_stats = stats["game_stats"]
        overall = game_stats.get("overall", {})

        # Check if user has any activity at all
        has_activity = (
            overall.get("total", 0) > 0
            or stats["heard_messages"] > 0
            or stats["voice_minutes"] > 0
        )
        if not has_activity:
            embed = discord.Embed(
                title=f"{target.display_name}'s Dashboard",
                description=(
                    f"{target.display_name} hasn't done anything yet! "
                    "Play some games or chat to build up stats."
                ),
                colour=discord.Colour.greyple(),
            )
            return await self._send_response(ctx, embed=embed)

        embed = discord.Embed(
            title=f"{target.display_name}'s Dashboard",
            colour=discord.Colour.blurple(),
        )

        # --- Wallet & Social Score ---
        embed.add_field(
            name="💰 Wallet & Social Score",
            value=(
                f"Wallet: **{stats['currency']:,}** Bucks\n"
                f"Social Score: **{stats['social_score']}**"
            ),
            inline=True,
        )

        # --- Overall Record ---
        total_wins = overall.get("wins", 0)
        total_losses = overall.get("losses", 0)
        total_games = overall.get("total", 0)
        win_rate = overall.get("win_rate", 0.0)
        overall_text = (
            f"**{total_wins}**W / **{total_losses}**L"
            f" ({total_games} total, {win_rate:.1f}% win rate)"
        )
        embed.add_field(name="📈 Overall Record", value=overall_text, inline=True)

        # --- Activity ---
        activity_lines = [
            f"Messages: **{stats['heard_messages']}**",
            f"Voice: **{stats['voice_minutes']}** mins",
            f"Total Transactions: **{stats['total_gambling_transactions']}**",
        ]
        embed.add_field(
            name="📊 Activity",
            value="\n".join(activity_lines),
            inline=True,
        )

        # --- Per-Game Breakdown ---
        game_display_names = {
            "gamble": "Gamble", "roulette": "Roulette", "blackjack": "Blackjack",
            "craps": "Craps", "slots": "Slots", "highlow": "High-Low",
            "coinflip": "Coinflip", "war": "War", "numguess": "Num Guess",
            "pickdoor": "Pick-a-Door", "horserace": "Horse Race", "keno": "Keno",
            "videopoker": "Video Poker", "mines": "Mines", "plinko": "Plinko",
            "hangman": "Hangman", "baccarat": "Baccarat", "scratch": "Scratch Cards",
            "xtremeholdem": "Xtreme Hold'em", "paigow": "Pai Gow",
            "sicbo": "Sic Bo", "wheel": "Wheel of Fortune",
            "threecardpoker": "Three Card Poker", "caribbeanstud": "Caribbean Stud",
            "letitride": "Let It Ride",
            "trivia": "Trivia", "triviaall": "Trivia All",
            "aitrivia": "AI Trivia", "aitriviaall": "AI Trivia All",
            "quest": "Quest",
            "poker": "Poker", "lottery": "Lottery", "dispatch": "Dispatch",
            "rpgquest": "RPG Quest", "jeffprady": "Jeffprady",
            "pets": "Pet Battles",
            "visualxtremeholdem": "Xtreme Hold'em (Activity)",
            "visualpoker": "Poker (Activity)",
            "drivingsim": "Driving Sim (Activity)",
            "visualcoinflip": "Coin Flip (Activity)",
            "visualvideopoker": "Video Poker (Activity)",
            "visualblackjack": "Blackjack (Activity)",
            "visualslots": "Slots (Activity)",
            "visualhighlow": "High-Low (Activity)",
            "visualhorserace": "Horse Race (Activity)",
            "visualwar": "War (Activity)", "visualbaccarat": "Baccarat (Activity)",
            "visualroulette": "Roulette (Activity)", "visualkeno": "Keno (Activity)",
            "visualplinko": "Plinko (Activity)", "visualmines": "Mines (Activity)",
            "wavelength": "Wavelength (Activity)",
            "cribbage": "Cribbage (Activity)", "ginrummy": "Gin Rummy (Activity)",
            "risk": "Risk (Activity)",
            "liarsdice": "Liar's Dice (Activity)", "battleship": "Battleship (Activity)",
            "pettourney": "Pet Tournament (Activity)", "horselive": "Live Derby (Activity)",
            "tower": "The Tower (Activity)", "solitaire": "Solitaire (Activity)",
            "puzzle2048": "2048 (Activity)", "imposter": "Imposter (Activity)",
            "pokertourney": "Poker Tournament (Activity)", "codenames": "Codenames (Activity)",
            "gauntlet": "Gauntlet (Activity)", "wrestling": "Wrestling Ring (Activity)",
            "royale": "Bucks Royale (Activity)",
            "prophunt": "Hide & Hunt (Activity)",
            "crossy": "Crossy Bucks (Activity)",
            "dogbowl": "Dogbowl (Activity)",
            "orbital_golf": "Orbital Golf (Activity)",
            "apologies": "Apologies (Activity)",
            "aimtrainer": "Aim Trainer (Activity)",
        }

        game_lines = []
        for key, label in game_display_names.items():
            record = game_stats.get(key)
            if record and record.get("total", 0) > 0:
                game_lines.append(
                    f"**{label}**: {record['wins']}W-{record['losses']}L "
                    f"({record['win_rate']:.1f}%)"
                )

        if game_lines:
            if len(game_lines) > 8:
                mid = (len(game_lines) + 1) // 2
                embed.add_field(
                    name="🎲 Game Breakdown (1/2)",
                    value=_truncate("\n".join(game_lines[:mid]), _FIELD_VALUE_MAX),
                    inline=True,
                )
                embed.add_field(
                    name="🎲 Game Breakdown (2/2)",
                    value=_truncate("\n".join(game_lines[mid:]), _FIELD_VALUE_MAX),
                    inline=True,
                )
            else:
                embed.add_field(
                    name="🎲 Game Breakdown",
                    value=_truncate("\n".join(game_lines), _FIELD_VALUE_MAX),
                    inline=False,
                )
        else:
            embed.add_field(
                name="🎲 Game Breakdown",
                value="No games played yet.",
                inline=False,
            )

        # --- Best / Worst from audit log (retained window) ---
        audit_entries = await self.gambling_audit.get_recent_entries(
            limit=200, user_id=target.id,
        )
        if audit_entries:
            valid = [
                e for e in audit_entries
                if not e.get("invalidated", False)
                and isinstance(e.get("amount_delta"), (int, float))
            ]
            if valid:
                best = max(valid, key=lambda e: e["amount_delta"])
                worst = min(valid, key=lambda e: e["amount_delta"])
                best_game = game_display_names.get(
                    best.get("game", ""), best.get("game", "Unknown"),
                )
                worst_game = game_display_names.get(
                    worst.get("game", ""), worst.get("game", "Unknown"),
                )
                bw_lines = []
                if best["amount_delta"] > 0:
                    bw_lines.append(
                        f"Best Win: **+{best['amount_delta']}** ({best_game})"
                    )
                if worst["amount_delta"] < 0:
                    bw_lines.append(
                        f"Worst Loss: **{worst['amount_delta']}** ({worst_game})"
                    )
                if bw_lines:
                    embed.add_field(
                        name="🏅 Best / Worst (last 31 days)",
                        value="\n".join(bw_lines),
                        inline=False,
                    )

        # --- Inventory snapshot ---
        inv = stats.get("inventory", {})
        if inv:
            inv_items = [
                f"{item}: **{qty}**" for item, qty in inv.items() if qty > 0
            ]
            if inv_items:
                embed.add_field(
                    name="📦 Inventory",
                    value=_truncate(", ".join(inv_items), _FIELD_VALUE_MAX),
                    inline=False,
                )

        embed.set_footer(text="Use !rank for a quick summary")
        await self._send_response(ctx, embed=embed)

    @commands.command(name='audit', aliases=['auditlog'])
    async def audit(self, ctx, *args):
        """Browse recent gambling audit log entries with optional target and filter arguments. Admin only."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if not self._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ You are not allowed to use this command.")

        parsed = await self._parse_audit_args(ctx, args)
        if parsed is None:
            return await self._send_response(ctx,
                f"❌ Invalid arguments. Run `{ctx.clean_prefix}audit help` for usage info."
            )

        if parsed.get("help"):
            return await self._send_response(ctx, embed=self._build_audit_help_embed(ctx.clean_prefix))

        member = parsed["member"]
        normalized_limit = max(1, min(int(parsed["limit"]), 100))
        game_filter = parsed["game_filter"]
        outcome_filter = parsed["outcome_filter"]
        status_filter = parsed["status_filter"]
        target_user_id = member.id if member is not None else None

        entries = await self.gambling_audit.get_recent_entries(
            limit=normalized_limit,
            user_id=target_user_id,
            game_filter=game_filter,
            outcome_filter=outcome_filter,
            status_filter=status_filter,
        )

        if not entries:
            scope_parts = []
            if member is not None:
                scope_parts.append(member.mention)
            if game_filter:
                scope_parts.append(f"game `{game_filter}`")
            if outcome_filter:
                scope_parts.append(f"outcome `{outcome_filter}`")
            if status_filter:
                scope_parts.append(f"status `{status_filter}`")
            scope_desc = " / ".join(scope_parts) if scope_parts else "server-wide"
            return await self._send_response(ctx,
                f"No transactions found for {scope_desc} in the retained audit window."
            )

        title_parts = ["Recent Transactions"]
        if member is not None:
            title_parts.append(member.display_name)
        if game_filter:
            title_parts.append(game_filter.capitalize())
        if outcome_filter:
            title_parts.append(outcome_filter.replace("_", " ").title())
        if status_filter:
            title_parts.append(f"Status: {status_filter.title()}")
        title = " — ".join(title_parts)

        lines = []
        # Track balance gaps between consecutive entries (entries are newest-first).
        # A gap means balance_after of the OLDER entry doesn't match balance_before
        # of the NEWER entry — currency changed without an audit trail.
        gap_warnings: list[str] = []
        for index, entry in enumerate(entries, start=1):
            user_id = int(entry.get("user_id", 0))
            game = str(entry.get("game", "unknown")).capitalize()
            outcome = str(entry.get("outcome", "unknown"))
            amount_delta = int(entry.get("amount_delta", 0))
            balance_before = int(entry.get("balance_before", 0))
            balance_after = int(entry.get("balance_after", 0))
            audit_id = str(entry.get("audit_id", "N/A"))
            timestamp_unix = int(float(entry.get("timestamp_unix", 0.0)))
            invalidated_marker = " | INVALIDATED" if bool(entry.get("invalidated", False)) else ""
            refund_link = f" | Refund ID: `{entry.get('refunded_by_audit_id')}`" if entry.get("refunded_by_audit_id") else ""

            lines.append(
                f"**{index}.** <@{user_id}> | {game} | {outcome} | "
                f"Delta: **{amount_delta:+}** | {balance_before}→{balance_after} | "
                f"<t:{timestamp_unix}:R> | ID: `{audit_id}`{invalidated_marker}{refund_link}"
            )

            # Check gap: this entry (newer) vs the next entry (older) in the list.
            if index < len(entries):
                older_entry = entries[index]  # index is 1-based, entries is 0-based
                older_after = int(older_entry.get("balance_after", 0))
                older_user = int(older_entry.get("user_id", 0))
                # Only flag gaps when both entries are for the same user
                if user_id == older_user and balance_before != older_after:
                    gap_amount = balance_before - older_after
                    gap_warnings.append(
                        f"Between TX {index + 1} and TX {index}: "
                        f"**{gap_amount:+,}** unaccounted ({older_after:,} → {balance_before:,})"
                    )

        paged_descriptions = self._paginate_text_lines(lines)
        total_pages = len(paged_descriptions)

        for page_number, description in enumerate(paged_descriptions, start=1):
            embed = discord.Embed(
                title=title if total_pages == 1 else f"{title} (Page {page_number}/{total_pages})",
                description=description,
                colour=discord.Colour.dark_teal(),
            )
            # Show balance gap warnings on the first page
            if page_number == 1 and gap_warnings:
                embed.colour = discord.Colour.red()
                warning_text = "\n".join(gap_warnings[:10])
                if len(gap_warnings) > 10:
                    warning_text += f"\n... and {len(gap_warnings) - 10} more"
                embed.add_field(
                    name="⚠️ Balance Discrepancies Detected",
                    value=warning_text,
                    inline=False,
                )
            embed.set_footer(
                text=(
                    f"Showing {len(entries)} of the most recent retained transactions. "
                    f"Page {page_number}/{total_pages}"
                )
            )
            await self._send_response(ctx, embed=embed)

    # ── Economy reset (nuclear option, ECONOMY_GODS only) ─────────────────

    @commands.command(name="reseteconomy")
    async def reseteconomy(self, ctx):
        """Zero out every balance, bank account, investment, audit row,
        per-game stat, pet, and in-memory cooldown. ECONOMY_GODS only.

        Protected by a two-step button confirmation. No warning is issued
        before execution — this is deliberate per BALANCE_PLAN Phase 2.
        See `docs/BALANCE_PLAN.md` for the confirmed wipe/preserve list.
        """
        if ctx.author.id not in ECONOMY_GODS:
            embed = discord.Embed(
                title="⛔ Access denied",
                description=(
                    "Only the ECONOMY_GODS may wield `!reseteconomy`. "
                    "Your user ID is not in the allow-list."
                ),
                colour=discord.Colour.red(),
            )
            return await self._send_response(ctx, embed=embed)

        view = EconomyResetConfirmView(self, ctx)
        embed = view._build_stage_one_embed()
        msg = await self._send_response(ctx, embed=embed, view=view)
        view.message = msg

    async def _execute_economy_reset(self, invoker) -> dict:
        """Perform the actual wipe across every economy surface. Returns a
        summary dict used to build the results embed and the on-disk log row.
        Assumes the caller has already confirmed via the two-step flow and
        that the user is in ECONOMY_GODS.
        """
        logger.warning(
            "ECONOMY RESET starting — invoker=%s (id=%s)",
            getattr(invoker, "display_name", "?"),
            getattr(invoker, "id", "?"),
        )

        # 1. Core per-user wallet/economy state
        sl_summary = await self.server_leaderboard.reset_economy_state()

        # 2. Gambling audit log (must come before anything that would write a
        # new audit row, so the reset's own audit entry becomes the first row
        # of the fresh log).
        audit_summary = await self.gambling_audit.clear_all()

        # 3. Banking / investments ledger
        economy_cog = self.bot.get_cog("Economy")
        if economy_cog is not None and hasattr(economy_cog, "ledger"):
            ledger_summary = await economy_cog.ledger.clear_all()
        else:
            ledger_summary = {
                "accounts_cleared": 0,
                "transactions_cleared": 0,
                "snapshots_cleared": 0,
                "total_bank_balance_wiped": 0,
            }

        # 4. Pet inventories
        pets_cog = self.bot.get_cog("Pets")
        if pets_cog is not None and hasattr(pets_cog, "reset_all_inventories"):
            pets_summary = await pets_cog.reset_all_inventories()
        else:
            pets_summary = {"users_cleared": 0, "pets_cleared": 0}

        # 5. Lottery state
        lottery_cog = self.bot.get_cog("Lottery")
        if lottery_cog is not None and hasattr(lottery_cog, "reset_lottery_state"):
            lottery_summary = lottery_cog.reset_lottery_state()
        else:
            lottery_summary = {"tickets_cleared": 0, "pot_wiped": 0}

        # 6. In-memory transient state across every cog that holds cooldown
        # or streak dicts. We touch these via attribute access rather than
        # adding a reset method on each cog — they're all plain dicts and
        # clearing them is a one-liner per cog.
        casino_cog = self.bot.get_cog("Casino")
        if casino_cog is not None:
            for attr in (
                "_gamble_win_times", "_gamble_cooldown_until",
                "_hot_streak_wins", "_hot_streak_last_fired",
                "_combo_tracker",
                "_active_blackjack_players", "_active_mines_players",
                "_active_hangman_players", "_active_xtreme_players",
                "_active_xh_lobbies",
            ):
                target = getattr(casino_cog, attr, None)
                if isinstance(target, dict):
                    target.clear()
                elif isinstance(target, set):
                    target.clear()

        trivia_cog = self.bot.get_cog("Trivia")
        if trivia_cog is not None:
            for attr in (
                "_trivia_streaks", "_trivia_streak_cooldowns",
                "_trivia_cooldowns", "_triviaall_cooldowns",
                "_aitrivia_cooldowns", "_aitriviaall_cooldowns",
            ):
                target = getattr(trivia_cog, attr, None)
                if isinstance(target, dict):
                    target.clear()

        # Leaderboard's own transient trackers
        for attr in (
            "_gambling_xp_tracker", "_loss_streak", "_broke_gambling_counter",
            "_cooldown_violations", "_cmd_flood_timestamps", "_cmd_flood_last_allowed",
            "_cmd_flood_last_warn", "_insult_cooldowns",
        ):
            target = getattr(self, attr, None)
            if isinstance(target, dict):
                target.clear()
        if isinstance(getattr(self, "_cmd_flood_penalised", None), set):
            self._cmd_flood_penalised.clear()

        # 7. Record the reset in the freshly-empty audit log so there IS a
        # first-row record of the event. Uses a dedicated game_key that's in
        # _NON_GAMBLING_KEYS-style territory — we'll add it below.
        reset_audit_id = None
        try:
            reset_audit_row = await self._record_audited_transaction(
                user_id=invoker.id,
                user_identity=self._get_audit_identity(invoker),
                game_key="economy_reset",
                amount_delta=0,
                balance_before=0,
                balance_after=0,
                outcome=(
                    f"wiped_{sl_summary['wallets_reset']}_wallets"
                    f"_{sl_summary['total_currency_wiped']}_bucks"
                ),
            )
            reset_audit_id = reset_audit_row.get("audit_id")
        except Exception:
            logger.exception("Failed to record economy_reset audit row")

        # 8. Persist the full summary to disk for post-hoc verification.
        reset_log_path = os.path.join("data", "economy_reset_log.json")
        try:
            existing_log: list[dict] = []
            if os.path.exists(reset_log_path):
                with open(reset_log_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, list):
                        existing_log = loaded
            log_entry = {
                "timestamp_unix": time.time(),
                "timestamp_iso": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "executor_id": int(invoker.id),
                "executor_display_name": getattr(invoker, "display_name", None),
                "audit_id": reset_audit_id,
                "server_leaderboard": sl_summary,
                "gambling_audit": audit_summary,
                "economy_ledger": ledger_summary,
                "pets": pets_summary,
                "lottery": lottery_summary,
            }
            existing_log.append(log_entry)
            os.makedirs(os.path.dirname(reset_log_path) or ".", exist_ok=True)
            with open(reset_log_path, "w", encoding="utf-8") as f:
                json.dump(existing_log, f, indent=2, default=str)
        except OSError:
            logger.exception("Failed to write economy_reset_log.json")

        summary = {
            "server_leaderboard": sl_summary,
            "gambling_audit": audit_summary,
            "economy_ledger": ledger_summary,
            "pets": pets_summary,
            "lottery": lottery_summary,
            "audit_id": reset_audit_id,
        }
        logger.warning("ECONOMY RESET complete — %s", summary)
        return summary

    @staticmethod
    def _build_reset_result_embed(summary: dict, invoker) -> discord.Embed:
        sl = summary["server_leaderboard"]
        audit = summary["gambling_audit"]
        ledger = summary["economy_ledger"]
        pets = summary["pets"]
        lottery = summary["lottery"]

        embed = discord.Embed(
            title="💥 Economy reset complete",
            description=(
                f"Executed by **{getattr(invoker, 'display_name', '?')}** "
                "at the stroke of the ECONOMY_GODS."
            ),
            colour=discord.Colour.dark_red(),
        )
        embed.add_field(
            name="Wallets",
            value=(
                f"**{sl['wallets_reset']:,}** wallets zeroed\n"
                f"**{sl['total_currency_wiped']:,}** Bucks wiped\n"
                f"**{sl['entries_touched']:,}** entries touched"
            ),
            inline=True,
        )
        embed.add_field(
            name="Bank / Investments",
            value=(
                f"**{ledger['accounts_cleared']:,}** accounts\n"
                f"**{ledger['total_bank_balance_wiped']:,}** Bucks from banks\n"
                f"**{ledger['transactions_cleared']:,}** ledger txns\n"
                f"**{ledger['snapshots_cleared']:,}** portfolio snapshots"
            ),
            inline=True,
        )
        embed.add_field(
            name="Audit / Pets / Lottery",
            value=(
                f"**{audit['entries_cleared']:,}** audit rows\n"
                f"**{pets['pets_cleared']:,}** pets ({pets['users_cleared']} users)\n"
                f"**{lottery['tickets_cleared']:,}** lottery tickets\n"
                f"**{lottery['pot_wiped']:,}** Bucks from lottery pot"
            ),
            inline=True,
        )
        if summary.get("audit_id"):
            embed.set_footer(text=f"Reset audit ID: {summary['audit_id']}")
        return embed

    @commands.hybrid_command(name='refund', aliases=['refundtx'])
    @app_commands.describe(audit_id="Transaction ID to refund", reason="Reason for the refund")
    async def refund(self, ctx, audit_id: str, *, reason: str | None = None):
        """Reverse a refundable audited transaction by ID and invalidate the original entry. Admin only."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if not self._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ You are not allowed to use this command.")

        if audit_id.lower() == "help":
            return await self._send_response(ctx, embed=self._build_refund_help_embed(ctx.clean_prefix))

        normalized_audit_id = self._normalize_audit_id(audit_id)
        if normalized_audit_id is None:
            return await self._send_response(ctx, "❌ Invalid audit ID format. Expected 8 hexadecimal characters, for example `A1B2C3D4`.")

        trimmed_reason = reason.strip()[:500] if reason else None
        claim_result = await self.gambling_audit.claim_refund_target(normalized_audit_id, ctx.author.id)
        if not claim_result.get("success"):
            reason_code = claim_result.get("reason")
            if reason_code == "not_found":
                return await self._send_response(ctx, f"❌ Audit ID `{normalized_audit_id}` was not found.")
            if reason_code == "already_invalidated":
                refunded_by = claim_result.get("refund_audit_id")
                suffix = f" (Refund transaction: `{refunded_by}`)" if refunded_by else ""
                return await self._send_response(ctx, f"❌ Audit ID `{normalized_audit_id}` has already been invalidated and cannot be refunded again.{suffix}")
            return await self._send_response(ctx, f"❌ Audit ID `{normalized_audit_id}` is currently being refunded by another admin. Try again in a moment.")

        target_entry = claim_result["entry"]
        target_user_id = int(target_entry.get("user_id", 0))
        original_delta = int(target_entry.get("amount_delta", 0))
        refund_delta = -original_delta

        block_reason = self._refund_block_reason(target_entry, refund_delta)
        if block_reason == "refund_chain":
            await self.gambling_audit.release_refund_claim(normalized_audit_id, ctx.author.id)
            return await self._send_response(ctx, "❌ Refund entries cannot be refunded again. This blocks refund-chaining abuse.")
        if block_reason == "already_invalidated":
            await self.gambling_audit.release_refund_claim(normalized_audit_id, ctx.author.id)
            return await self._send_response(ctx, "❌ This transaction is already invalidated and cannot be refunded again.")
        if block_reason == "zero_delta":
            await self.gambling_audit.release_refund_claim(normalized_audit_id, ctx.author.id)
            return await self._send_response(ctx, "❌ This transaction has a zero delta, so there is nothing to refund.")

        target_member = ctx.guild.get_member(target_user_id) if ctx.guild else None
        user_identity = self._get_audit_identity(target_member) if target_member else self._get_audit_identity_from_entry(target_entry)

        balance_result = None
        refund_audit_result = None
        reversal_applied = False
        invalidation_completed = False
        try:
            balance_result = await self.server_leaderboard.modify_currency(
                target_user_id,
                refund_delta,
            )
            if not balance_result.get("success"):
                raise RuntimeError(balance_result.get("reason", "Currency reversal failed."))
            reversal_applied = True

            refund_audit_result = await self._record_audited_transaction(
                user_id=target_user_id,
                user_identity=user_identity,
                game_key="admin_refund",
                amount_delta=refund_delta,
                balance_before=balance_result["previous_balance"],
                balance_after=balance_result["new_balance"],
                outcome="refund_reversal",
            )

            finalize_result = await self.gambling_audit.finalize_refund_invalidation(
                normalized_audit_id,
                admin_user_id=ctx.author.id,
                refund_audit_id=refund_audit_result["audit_id"],
                reason=trimmed_reason,
            )
            if not finalize_result.get("success"):
                raise RuntimeError("Refund completed but audit invalidation failed; manual review required.")
            invalidation_completed = True
        except Exception as error:
            if not reversal_applied:
                await self.gambling_audit.release_refund_claim(normalized_audit_id, ctx.author.id)
            elif not invalidation_completed:
                return await self._send_response(ctx,
                    f"❌ Refund partially completed for `{normalized_audit_id}`: {error}. "
                    "The claim is intentionally left locked to prevent duplicate refunds; resolve manually."
                )
            return await self._send_response(ctx, f"❌ Refund failed for `{normalized_audit_id}`: {error}")

        embed = discord.Embed(title="Refund Completed", colour=discord.Colour.green())
        embed.add_field(name="Target User", value=f"<@{target_user_id}> (`{target_user_id}`)", inline=False)
        embed.add_field(name="Original Transaction", value=f"`{normalized_audit_id}` | Delta: **{original_delta:+}**", inline=False)
        embed.add_field(name="Refund Delta Applied", value=f"**{refund_delta:+}** Bucks", inline=True)
        embed.add_field(name="New Wallet Balance", value=f"**{balance_result['new_balance']}**", inline=True)
        embed.add_field(name="Refund Audit ID", value=f"`{refund_audit_result['audit_id']}`", inline=False)
        if trimmed_reason:
            embed.add_field(name="Reason", value=trimmed_reason, inline=False)
        await self._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='refunddryrun', aliases=['refundcheck'])
    @app_commands.describe(audit_id="Transaction ID to check")
    async def refund_dryrun(self, ctx, audit_id: str):
        """Preview whether a refund would succeed for a given audit ID without applying it. Admin only."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if not self._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ You are not allowed to use this command.")

        normalized_audit_id = self._normalize_audit_id(audit_id)
        if normalized_audit_id is None:
            return await self._send_response(ctx, "❌ Invalid audit ID format. Expected 8 hexadecimal characters, for example `A1B2C3D4`.")

        target_entry = await self.gambling_audit.get_entry_by_audit_id(normalized_audit_id)
        if target_entry is None:
            return await self._send_response(ctx, f"❌ Audit ID `{normalized_audit_id}` was not found.")

        target_user_id = int(target_entry.get("user_id", 0))
        original_delta = int(target_entry.get("amount_delta", 0))
        refund_delta = -original_delta
        block_reason = self._refund_block_reason(target_entry, refund_delta)

        embed = discord.Embed(title="Refund Dry Run", colour=discord.Colour.blurple())
        embed.add_field(name="Audit ID", value=f"`{normalized_audit_id}`", inline=True)
        embed.add_field(name="Target User", value=f"<@{target_user_id}> (`{target_user_id}`)", inline=True)
        embed.add_field(name="Original Delta", value=f"**{original_delta:+}**", inline=True)
        embed.add_field(name="Refund Delta", value=f"**{refund_delta:+}**", inline=True)

        if block_reason == "refund_chain":
            embed.colour = discord.Colour.red()
            embed.add_field(name="Result", value="Would fail: this is already a refund-style transaction.", inline=False)
            return await self._send_response(ctx, embed=embed)
        if block_reason == "already_invalidated":
            embed.colour = discord.Colour.red()
            refunded_by = target_entry.get("refunded_by_audit_id")
            extra = f" Linked refund: `{refunded_by}`." if refunded_by else ""
            embed.add_field(name="Result", value=f"Would fail: transaction is already invalidated.{extra}", inline=False)
            return await self._send_response(ctx, embed=embed)
        if block_reason == "zero_delta":
            embed.colour = discord.Colour.orange()
            embed.add_field(name="Result", value="Would fail: transaction delta is zero, so there is nothing to reverse.", inline=False)
            return await self._send_response(ctx, embed=embed)

        stats = await self.server_leaderboard.get_user_stats(target_user_id)
        current_balance = int(stats.get("currency", 0))
        would_overdraw = refund_delta < 0 and current_balance < abs(refund_delta)
        projected_balance = current_balance + refund_delta

        if would_overdraw:
            embed.colour = discord.Colour.red()
            embed.add_field(
                name="Result",
                value=(
                    "Would fail: insufficient funds for reversal. "
                    f"Current balance **{current_balance}**, required debit **{abs(refund_delta)}**."
                ),
                inline=False,
            )
        else:
            embed.colour = discord.Colour.green()
            in_progress = bool(target_entry.get("refund_in_progress", False))
            note = " Another admin currently has a refund claim on this ID." if in_progress else ""
            embed.add_field(
                name="Result",
                value=(
                    f"Would pass all current checks. Projected balance: **{projected_balance}**."
                    f"{note}"
                ),
                inline=False,
            )

        await self._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='penalty', aliases=['penalties'])
    @app_commands.describe(target="User to check penalties for")
    async def penalties_cmd(self, ctx, *, target: str | None = None):
        """Show active winnings penalties for yourself, a specific user (admin), or the whole server (admin)."""
        if not await self._ensure_allowed_channel(ctx):
            return

        prefix = ctx.clean_prefix

        if target and target.lower() == "help":
            embed = discord.Embed(
                title="🔻 Penalty Command — Usage Guide",
                description="Shows active winnings-reduction penalties.",
                colour=discord.Colour.dark_orange(),
            )
            embed.add_field(
                name="Penalty Conditions",
                value=(
                    f"**Negative Social Score** — Winnings reduced to "
                    f"**{int(NEGATIVE_SCORE_WINNINGS_MULTIPLIER * 100)}%** while your score is below 0.\n"
                    f"**Cooldown Spam** — Hitting a command cooldown **{RAPID_SPAM_COOLDOWN_THRESHOLD}+ times "
                    f"in {RAPID_SPAM_COOLDOWN_WINDOW_SECONDS}s** reduces winnings to "
                    f"**{int(RAPID_SPAM_PENALTY_MULTIPLIER * 100)}%** for "
                    f"{RAPID_SPAM_PENALTY_DURATION_SECONDS // 60} minutes.\n"
                    f"**Command Flood** — Sending **{CMD_FLOOD_THRESHOLD}+ commands "
                    f"in {CMD_FLOOD_WINDOW_SECONDS}s** reduces winnings to "
                    f"**{int(CMD_FLOOD_PENALTY_MULTIPLIER * 100)}%** for "
                    f"{CMD_FLOOD_PENALTY_DURATION_SECONDS // 60} minutes.\n"
                    "Penalties stack — the harshest multiplier applies."
                ),
                inline=False,
            )
            embed.add_field(
                name="Usage",
                value=(
                    f"`{prefix}penalty` — Your current penalties\n"
                    f"`{prefix}penalties @user` — A specific user's penalties *(admin only)*\n"
                    f"`{prefix}penalties server` — All users with active penalties *(admin only)*\n"
                    f"`{prefix}penalties help` — This help text"
                ),
                inline=False,
            )
            return await self._send_response(ctx, embed=embed)

        # --- server-wide view (admin only) ---
        if target and target.lower() == "server":
            if not self._is_admin_user(ctx.author.id):
                return await self._send_response(ctx, "❌ Only admins can view server-wide penalties.")

            active = await self.server_leaderboard.get_all_active_penalties()
            embed = discord.Embed(
                title="🔻 Active Penalties — Server Overview",
                colour=discord.Colour.dark_orange(),
            )
            if not active:
                embed.description = "✅ No users currently have active winnings penalties."
            else:
                lines = []
                for entry in active:
                    uid = entry["user_id"]
                    eff = int(entry["effective_multiplier"] * 100)
                    parts = []
                    for p in entry["penalties"]:
                        if p["type"] == "negative_social_score":
                            parts.append(f"negative score ({p['social_score']})")
                        elif p["type"] == "cmd_flood":
                            rem = p["remaining_seconds"]
                            mins, secs = divmod(rem, 60)
                            parts.append(f"command flood ({mins}m {secs}s left)")
                        elif p["type"] == "rapid_spam":
                            rem = p["remaining_seconds"]
                            mins, secs = divmod(rem, 60)
                            parts.append(f"spam penalty ({mins}m {secs}s left)")
                    lines.append(f"<@{uid}> — **{eff}%** winnings — {', '.join(parts)}")
                safe_description(embed, "\n".join(lines))
            embed.set_footer(text=f"Total penalised users: {len(active)}")
            return await self._send_response(ctx, embed=embed)

        # --- specific user (admin only) ---
        if target:
            if not self._is_admin_user(ctx.author.id):
                return await self._send_response(ctx, "❌ Only admins can check another user's penalties. Run `!penalty` to see your own.")
            try:
                member = await commands.MemberConverter().convert(ctx, target)
            except commands.BadArgument:
                return await self._send_response(ctx, "❌ Could not find that user.")
            target_user_id = member.id
            target_name = member.display_name
        else:
            target_user_id = ctx.author.id
            target_name = ctx.author.display_name

        multiplier, active_penalties = await self.server_leaderboard.get_winnings_multiplier(target_user_id)

        embed = discord.Embed(
            title=f"🔻 Winnings Penalties — {target_name}",
            colour=discord.Colour.dark_orange() if active_penalties else discord.Colour.green(),
        )

        if not active_penalties:
            embed.description = "✅ No active penalties. Winnings are at **100%**."
        else:
            eff_pct = int(multiplier * 100)
            embed.description = f"Effective winnings multiplier: **{eff_pct}%**"
            for p in active_penalties:
                if p["type"] == "negative_social_score":
                    score = p["social_score"]
                    pct = int(p["multiplier"] * 100)
                    embed.add_field(
                        name="📉 Negative Social Score",
                        value=(
                            f"Your social score is **{score}**.\n"
                            f"Winnings reduced to **{pct}%** until your score reaches 0 or above.\n"
                            f"Earn social score by chatting or spending time in voice."
                        ),
                        inline=False,
                    )
                elif p["type"] == "rapid_spam":
                    rem = p["remaining_seconds"]
                    mins, secs = divmod(rem, 60)
                    time_str = f"{mins}m {secs}s" if mins else f"{secs}s"
                    pct = int(p["multiplier"] * 100)
                    embed.add_field(
                        name="⚠️ Cooldown Spam Penalty",
                        value=(
                            f"You triggered this penalty by hitting a command cooldown "
                            f"{RAPID_SPAM_COOLDOWN_THRESHOLD}+ times in {RAPID_SPAM_COOLDOWN_WINDOW_SECONDS}s.\n"
                            f"Winnings reduced to **{pct}%**.\n"
                            f"Expires in **{time_str}**."
                        ),
                        inline=False,
                    )

        embed.set_footer(text=f"Run `{prefix}penalties help` for more info.")
        await self._send_response(ctx, embed=embed)

    @commands.hybrid_command(name='leaderboard', aliases=['socialleaderboard', 'scores', 'lb'])
    @app_commands.describe(sort_type="Sort by: score, bucks, networth, or social")
    async def leaderboard(self, ctx, sort_type: str = "score"):
        """Display the server leaderboard sorted by social score, wallet balance, or net worth."""
        if not await self._ensure_allowed_channel(ctx):
            return

        sort_lower = sort_type.lower()

        # --- Help mode ---
        if sort_lower in ("help", "h", "?"):
            p = getattr(self.bot, "command_prefix", "!") or "!"
            embed = discord.Embed(
                title="🏆 Leaderboard — Help",
                colour=discord.Colour.blurple(),
            )
            embed.description = (
                f"**Usage:** `{p}lb <sort_type>`\n\n"
                f"**Sort options:**\n"
                f"• `{p}lb` / `{p}lb score` / `{p}lb social` — Social score (default)\n"
                f"• `{p}lb bucks` / `{p}lb money` / `{p}lb currency` — Wallet balance only\n"
                f"• `{p}lb networth` / `{p}lb nw` / `{p}lb rich` — Total net worth "
                f"(wallet + bank + bonds + stocks + crypto + commodities + index funds at live prices)\n\n"
                f"**Aliases:** `{p}leaderboard`, `{p}lb`, `{p}scores`"
            )
            return await self._send_response(ctx, embed=embed)

        # Determine initial mode for the interactive view
        if sort_lower in ("networth", "net", "nw", "worth", "rich"):
            initial_mode = "networth"
        elif sort_lower in ("bucks", "money", "currency"):
            initial_mode = "currency"
        else:
            initial_mode = "social_score"

        view = LeaderboardView(self, ctx, initial_mode=initial_mode)

        # For net worth, show a loading embed then edit with results
        if initial_mode == "networth":
            loading_embed = discord.Embed(
                title="💎 Net Worth Leaderboard",
                description="Fetching live prices — this may take a moment...",
                colour=discord.Colour.gold(),
            )
            msg = await self._send_response(ctx, embed=loading_embed, view=view)
            embed = await view._build_networth_embed()
            await msg.edit(embed=embed, view=view)
        else:
            embed = await view._build_standard_embed(initial_mode)
            await self._send_response(ctx, embed=embed, view=view)

    # ------------------------------------------------------------------
    # Host info (admin)
    # ------------------------------------------------------------------

    @staticmethod
    def _is_docker() -> bool:
        """Detect whether the bot is running inside a Docker container."""
        if os.path.exists('/.dockerenv'):
            return True
        try:
            with open('/proc/1/cgroup', 'r') as f:
                contents = f.read()
                if 'docker' in contents or 'containerd' in contents:
                    return True
        except (FileNotFoundError, PermissionError):
            pass
        if os.environ.get('container'):
            return True
        return False

    INSULT_COOLDOWN_SECONDS = 900  # 15 minutes

    @commands.hybrid_command(name='insult', aliases=['roastme'])
    async def insult(self, ctx):
        """Generate a personalized insult based on your stats. 15-minute cooldown."""
        if not await self._ensure_allowed_channel(ctx):
            return

        # Per-user cooldown check (in-memory)
        now = time.time()
        last_used = self._insult_cooldowns.get(ctx.author.id, 0.0)
        remaining = self.INSULT_COOLDOWN_SECONDS - (now - last_used)
        if remaining > 0:
            minutes, seconds = divmod(int(remaining), 60)
            embed = discord.Embed(
                title="🤐 Patience, loser",
                description=f"You can get roasted again in **{minutes}m {seconds}s**.",
                colour=discord.Colour.orange(),
            )
            return await self._send_response(ctx, embed=embed)

        self._insult_cooldowns[ctx.author.id] = now

        # Gather stats for the prompt
        user_stats = await self.server_leaderboard.get_user_stats(ctx.author.id)
        rpg_stats = await self.server_leaderboard.get_rpg_stats(ctx.author.id)
        game_stats = user_stats.get("game_stats", {})
        overall = game_stats.get("overall", {})

        # Build a stats summary to feed the LLM
        stats_summary = (
            f"Player: {ctx.author.display_name}\n"
            f"Bucks balance: {user_stats.get('currency', 0)}\n"
            f"Social score: {user_stats.get('social_score', 0)}\n"
            f"Messages sent: {user_stats.get('heard_messages', 0)}\n"
            f"Voice chat minutes: {user_stats.get('voice_minutes', 0)}\n"
            f"Total gambling transactions: {user_stats.get('total_gambling_transactions', 0)}\n"
            f"Overall win rate: {overall.get('win_rate', 0):.1f}% ({overall.get('wins', 0)}W / {overall.get('losses', 0)}L)\n"
            f"RPG stats: STR {rpg_stats.get('strength', 5)}, AGI {rpg_stats.get('agility', 5)}, "
            f"INT {rpg_stats.get('intelligence', 5)}, LCK {rpg_stats.get('luck', 5)}, "
            f"DEGEN {rpg_stats.get('degenerate', 0)}, Level {rpg_stats.get('level', 1)}\n"
        )

        # Add per-game breakdown for their worst games
        game_lines = []
        for game_key, gdata in game_stats.items():
            if game_key == "overall":
                continue
            total = gdata.get("total", 0)
            if total > 0:
                game_lines.append(f"  {game_key}: {gdata['win_rate']:.0f}% win rate ({gdata['wins']}W/{gdata['losses']}L)")
        if game_lines:
            stats_summary += "Game breakdown:\n" + "\n".join(game_lines) + "\n"

        prompt = f'''You are a savage, uncensored roast comedian in a Discord server. Generate ONE short, brutal, funny insult (2-3 sentences max) for this player based on their stats below. Be creative and vulgar. Use profanity freely. Mock their failures, poverty, bad luck, low stats, or anything pathetic about their numbers. If they have a terrible win rate, destroy them for it. If they're broke, humiliate them. If they have low RPG stats, call them weak. Do NOT hold back. Do NOT be wholesome. Do NOT include any disclaimers or apologies. Just the raw insult, nothing else.

{stats_summary}'''

        # Show a phased "thinking" embed — check if model is loaded first
        model_loaded = await check_model_loaded()
        if model_loaded:
            phase_desc = f"Gathering dirt on **{ctx.author.display_name}**..."
            phase_title = "🔥 Generating roast..."
        elif model_loaded is False:
            phase_desc = (
                "The AI model is loading into memory — this may take a minute on first use.\n"
                f"Once loaded, it will gather dirt on **{ctx.author.display_name}**..."
            )
            phase_title = "⏳ Loading AI model..."
        else:
            # Server unreachable
            phase_desc = f"Attempting to reach the AI server...\nGathering dirt on **{ctx.author.display_name}**..."
            phase_title = "⏳ Connecting to AI..."

        thinking_embed = discord.Embed(
            title=phase_title,
            description=phase_desc,
            colour=discord.Colour.dark_red(),
        )
        msg = await self._send_response(ctx, embed=thinking_embed)

        insult_text = await ollama_generate_text(prompt, temperature=0.95)

        if not insult_text:
            # Refund cooldown on failure
            self._insult_cooldowns[ctx.author.id] = 0.0
            embed = discord.Embed(
                title="❌ Roast Failed",
                description="The roast machine is broken. Try again later.",
                colour=discord.Colour.red(),
            )
            return await msg.edit(embed=embed)

        embed = discord.Embed(
            title=f"🔥 Roast of {ctx.author.display_name}",
            description=insult_text,
            colour=discord.Colour.dark_red(),
        )
        embed.set_footer(text="15-minute cooldown · !insult to get roasted")
        await msg.edit(embed=embed)

    @staticmethod
    def _get_host_ram() -> str:
        """Return a human-readable string of total / used / free RAM.

        Tries /proc/meminfo (Linux/Docker), then Windows ctypes API, then
        psutil as a last resort.
        """
        def _fmt_bytes(b: int) -> str:
            gb = b / (1024 ** 3)
            if gb >= 1:
                return f"{gb:.1f} GB"
            return f"{b / (1024 ** 2):.0f} MB"

        # --- Linux / Docker: /proc/meminfo ---
        try:
            with open("/proc/meminfo", "r") as f:
                info = {}
                for line in f:
                    parts = line.split()
                    if len(parts) >= 2:
                        info[parts[0].rstrip(":")] = int(parts[1])  # kB
            total = info.get("MemTotal", 0) * 1024
            available = info.get("MemAvailable", 0) * 1024
            used = total - available
            return f"{_fmt_bytes(used)} / {_fmt_bytes(total)} ({_fmt_bytes(available)} free)"
        except (FileNotFoundError, PermissionError, ValueError):
            pass

        # --- Windows: ctypes GlobalMemoryStatusEx ---
        try:
            import ctypes
            import ctypes.wintypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.wintypes.DWORD),
                    ("dwMemoryLoad", ctypes.wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_uint64),
                    ("ullAvailPhys", ctypes.c_uint64),
                    ("ullTotalPageFile", ctypes.c_uint64),
                    ("ullAvailPageFile", ctypes.c_uint64),
                    ("ullTotalVirtual", ctypes.c_uint64),
                    ("ullAvailVirtual", ctypes.c_uint64),
                    ("ullAvailExtendedVirtual", ctypes.c_uint64),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total = stat.ullTotalPhys
                available = stat.ullAvailPhys
                used = total - available
                return f"{_fmt_bytes(used)} / {_fmt_bytes(total)} ({_fmt_bytes(available)} free)"
        except (AttributeError, OSError):
            # Not Windows or API call failed
            pass

        # --- Fallback: psutil ---
        try:
            import psutil
            mem = psutil.virtual_memory()
            return f"{_fmt_bytes(mem.used)} / {_fmt_bytes(mem.total)} ({_fmt_bytes(mem.available)} free)"
        except ImportError:
            pass

        return "N/A"

    # Mapping of cooldown keys to human-readable names.  Keys that correspond
    # to KNOWN_GAMES use the same key; additional non-game cooldowns are added
    # at the end.  This is the single source of truth for !resetcooldown.
    COOLDOWN_KEYS: dict[str, str] = {
        "trivia":       "Trivia",
        "triviaall":    "Everyone Trivia",
        "aitrivia":     "AI Trivia",
        "aitriviaall":  "AI Everyone Trivia",
        "quest":        "Quest (Random/CYOA)",
        "rpgquest":     "Quest (Random/CYOA)",   # alias → same cooldown as quest
        "transfer":     "Transfer",
        "daily":        "Daily Claim",
        "dispatch":     "Crew Dispatch",
    }

    @commands.hybrid_command(name='resetcooldown', aliases=['rcd'])
    @app_commands.describe(
        key="Cooldown to reset (trivia, triviaall, quest, transfer, daily, dispatch, or help)",
        member="User to reset (omit to reset ALL users)",
    )
    async def reset_cooldown(self, ctx, key: str | None = None, member: discord.Member | None = None):
        """Reset a game cooldown for a player or all players. (Admin Only)"""
        if not await self._ensure_allowed_channel(ctx):
            return
        if not self._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ You are not allowed to use this command.")

        p = getattr(self.bot, "command_prefix", "!") or "!"

        # ── help ────────────────────────────────────────────────────
        if key is None or key.strip().lower() == "help":
            lines = [f"`{k}` — {v}" for k, v in self.COOLDOWN_KEYS.items() if k != "rpgquest"]
            embed = discord.Embed(
                title="🔄 Reset Cooldown — Help",
                description=(
                    f"**Usage:**\n"
                    f"`{p}resetcooldown <key> @player` — Reset one player's cooldown\n"
                    f"`{p}resetcooldown <key>` — Reset ALL players' cooldowns for that key\n"
                    f"`{p}resetcooldown help` — This help message\n\n"
                    f"**Alias:** `{p}rcd`\n\n"
                    f"**Valid cooldown keys:**\n" + "\n".join(lines)
                ),
                colour=discord.Colour.blurple(),
            )
            return await self._send_response(ctx, embed=embed)

        key = key.strip().lower()
        if key not in self.COOLDOWN_KEYS:
            return await self._send_response(
                ctx,
                f"❌ Unknown cooldown key `{key}`. Use `{p}resetcooldown help` for valid keys.",
            )

        display_name = self.COOLDOWN_KEYS[key]

        # ── per-user reset ──────────────────────────────────────────
        if member is not None:
            count = await self._do_reset_cooldown(key, member.id)
            emoji = "✅" if count else "ℹ️"
            msg = (
                f"{emoji} **{display_name}** cooldown cleared for **{member.display_name}**."
                if count
                else f"ℹ️ **{member.display_name}** was not on cooldown for **{display_name}**."
            )
            return await self._send_response(ctx, msg)

        # ── all-users reset ─────────────────────────────────────────
        count = await self._do_reset_cooldown_all(key)
        if count:
            return await self._send_response(
                ctx,
                f"✅ **{display_name}** cooldown cleared for **{count}** user{'s' if count != 1 else ''}.",
            )
        return await self._send_response(
            ctx,
            f"ℹ️ No users were on cooldown for **{display_name}**.",
        )

    async def _do_reset_cooldown(self, key: str, user_id: int) -> int:
        """Reset a single user's cooldown. Returns 1 if cleared, 0 if not on cooldown."""
        # Trivia cooldowns live in the Trivia cog (in-memory)
        if key == "trivia":
            trivia_cog = self.bot.get_cog("Trivia")
            return trivia_cog.reset_trivia_cooldown(user_id) if trivia_cog else 0
        if key == "triviaall":
            trivia_cog = self.bot.get_cog("Trivia")
            return trivia_cog.reset_triviaall_cooldown(user_id) if trivia_cog else 0
        if key == "aitrivia":
            trivia_cog = self.bot.get_cog("Trivia")
            return trivia_cog.reset_aitrivia_cooldown(user_id) if trivia_cog else 0
        if key == "aitriviaall":
            trivia_cog = self.bot.get_cog("Trivia")
            return trivia_cog.reset_aitriviaall_cooldown(user_id) if trivia_cog else 0

        # ServerLeaderboard-backed cooldowns
        if key in ("quest", "rpgquest"):
            await self.server_leaderboard.reset_quest_cooldown(user_id)
            return 1
        if key == "transfer":
            await self.server_leaderboard.reset_transfer_cooldown(user_id)
            return 1
        if key == "daily":
            await self.server_leaderboard.reset_daily_cooldown(user_id)
            return 1
        if key == "dispatch":
            await self.server_leaderboard.reset_dispatch_cooldowns(user_id)
            return 1
        return 0

    async def _do_reset_cooldown_all(self, key: str) -> int:
        """Reset a cooldown for ALL users. Returns count of users cleared."""
        if key == "trivia":
            trivia_cog = self.bot.get_cog("Trivia")
            return trivia_cog.reset_trivia_cooldown(None) if trivia_cog else 0
        if key == "triviaall":
            trivia_cog = self.bot.get_cog("Trivia")
            return trivia_cog.reset_triviaall_cooldown(None) if trivia_cog else 0
        if key == "aitrivia":
            trivia_cog = self.bot.get_cog("Trivia")
            return trivia_cog.reset_aitrivia_cooldown(None) if trivia_cog else 0
        if key == "aitriviaall":
            trivia_cog = self.bot.get_cog("Trivia")
            return trivia_cog.reset_aitriviaall_cooldown(None) if trivia_cog else 0

        if key in ("quest", "rpgquest", "transfer", "daily", "dispatch"):
            return await self.server_leaderboard.reset_all_cooldowns_for_key(key)
        return 0

    @commands.hybrid_command(name='host', aliases=['hostinfo'])
    async def host_info(self, ctx):
        """Show the bot's host environment info. Admin only."""
        if not await self._ensure_allowed_channel(ctx):
            return

        if not self._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ You are not allowed to use this command.")

        now = datetime.datetime.now(datetime.timezone.utc)
        delta = now - self._cog_loaded_at
        days = delta.days
        hours, remainder = divmod(delta.seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        uptime_parts = []
        if days:
            uptime_parts.append(f"{days}d")
        if hours:
            uptime_parts.append(f"{hours}h")
        if minutes:
            uptime_parts.append(f"{minutes}m")
        uptime_parts.append(f"{seconds}s")
        uptime_str = " ".join(uptime_parts)

        docker = self._is_docker()
        docker_str = "📦 Yes — container" if docker else "🖥️ No — bare metal"

        # Gather LLM status without triggering a model load
        ollama_healthy = await check_ollama_health()
        if ollama_healthy:
            model_loaded = await check_model_loaded()
            if model_loaded is True:
                llm_status = "✅ Online — model loaded"
            elif model_loaded is False:
                llm_status = "⚠️ Online — model **not** loaded (will load on first use)"
            else:
                llm_status = "⚠️ Online — status unknown"
        else:
            llm_status = "❌ Unreachable"

        # Bot version — read from the build stamp (git is stripped in the
        # container); shared with !loc and the Activity "About" page.
        from utils.build_meta import format_version
        bot_version = format_version()

        embed = discord.Embed(title="🛠️ Host Environment", colour=discord.Colour.blurple())
        embed.add_field(name="Bot Version", value=f"`{bot_version}`", inline=True)
        embed.add_field(name="Hostname", value=socket.gethostname(), inline=True)
        embed.add_field(name="Running in Docker", value=docker_str, inline=True)
        embed.add_field(name="OS", value=platform.platform(), inline=False)
        embed.add_field(name="Python Version", value=platform.python_version(), inline=True)
        embed.add_field(name="Bot Uptime", value=uptime_str, inline=True)
        embed.add_field(name="Host RAM", value=self._get_host_ram(), inline=True)
        embed.add_field(name="Ollama LLM", value=llm_status, inline=False)
        embed.set_footer(text=f"Requested by {ctx.author.display_name}")

        await self._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !loc — lines of code + bot version (everyone)
    # ------------------------------------------------------------------

    @commands.command(name="loc", aliases=["linesofcode"])
    async def lines_of_code(self, ctx):
        """Show how many lines of code power the bot, plus the build version."""
        if not await self._ensure_allowed_channel(ctx):
            return

        from utils.build_meta import format_version, get_loc

        loc = get_loc()
        total = loc.get("total", 0)
        files = loc.get("files", 0)
        by_lang = loc.get("by_language", {}) or {}

        # Friendly labels for the languages we count.
        lang_names = {
            ".py": "🐍 Python", ".pyi": "🐍 Python stubs",
            ".tsx": "⚛️ React (TSX)", ".ts": "🔷 TypeScript",
            ".jsx": "⚛️ React (JSX)", ".js": "🟨 JavaScript",
            ".mjs": "🟨 JavaScript", ".cjs": "🟨 JavaScript",
            ".css": "🎨 CSS", ".scss": "🎨 SCSS", ".html": "🌐 HTML",
            ".sh": "🐚 Shell", ".bash": "🐚 Shell",
        }
        # Merge duplicate display labels (e.g. .js/.mjs/.cjs all "JavaScript").
        merged: dict[str, int] = {}
        for ext, lines in by_lang.items():
            label = lang_names.get(ext, ext)
            merged[label] = merged.get(label, 0) + lines

        embed = discord.Embed(
            title="📏 Lines of Code",
            description=f"This bot is built from **{total:,}** lines of code "
                        f"across **{files:,}** files.",
            colour=discord.Colour.blurple(),
        )
        if merged:
            breakdown = "\n".join(
                f"{label} — {lines:,}"
                for label, lines in sorted(merged.items(), key=lambda kv: -kv[1])
            )
            embed.add_field(name="Breakdown", value=breakdown, inline=False)
        embed.add_field(name="Bot Version", value=f"`{format_version()}`", inline=False)
        embed.set_footer(text=f"Requested by {ctx.author.display_name}")

        await self._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !steam — link a Steam account (powers the Custom Wheel shared games)
    # ------------------------------------------------------------------

    @commands.command(name="steam")
    async def steam_link_cmd(self, ctx, action: str | None = None, *, value: str | None = None):
        """Link your Steam account for the Custom Wheel's shared-games feature.

        Usage:
          !steam                 — show your linked Steam profile
          !steam link <id/url>   — link (SteamID64, profile URL, or vanity name)
          !steam unlink          — remove your link
        """
        if not await self._ensure_allowed_channel(ctx):
            return

        uid = ctx.author.id
        act = (action or "").lower()
        p = ctx.clean_prefix

        async def _enrich(embed, sid, *, title_prefix):
            """Best-effort: fold the persona name / avatar / privacy note into an embed."""
            if not self.steam_api.configured:
                return
            try:
                s = await self.steam_api.get_summary(sid)
            except SteamAPIError:
                return
            embed.title = f"{title_prefix} — {s['name']}"
            if s.get("avatar"):
                embed.set_thumbnail(url=s["avatar"])
            if s.get("url"):
                embed.add_field(name="Profile", value=s["url"], inline=False)
            if not s.get("public"):
                embed.add_field(
                    name="⚠️ Private library",
                    value="Your games are private, so shared-game detection can't see them. "
                          "Set **game details** to Public in your Steam privacy settings.",
                    inline=False,
                )

        # ── status (no action) ──
        if not action:
            sid = self.steam_links.get(uid)
            if not sid:
                embed = discord.Embed(
                    title="🎮 Steam — not linked",
                    description=f"Link your account with `{p}steam link <SteamID64, profile URL, or vanity name>`.\n"
                                "It powers the **Custom Wheel** shared-games feature in the Activity.",
                    colour=discord.Colour.greyple(),
                )
                return await self._send_response(ctx, embed=embed)
            embed = discord.Embed(title="🎮 Steam — linked", colour=discord.Colour.blue())
            embed.add_field(name="SteamID64", value=f"`{sid}`", inline=False)
            await _enrich(embed, sid, title_prefix="🎮 Steam")
            embed.set_footer(text=f"{p}steam unlink to remove")
            return await self._send_response(ctx, embed=embed)

        # ── unlink ──
        if act == "unlink":
            removed = await self.steam_links.remove_link(uid)
            return await self._send_response(
                ctx, "✅ Your Steam link was removed." if removed else "You don't have a Steam account linked.")

        # ── link ──
        if act == "link":
            if not value:
                return await self._send_response(
                    ctx, f"❌ Usage: `{p}steam link <SteamID64, profile URL, or vanity name>`")
            try:
                sid = await self.steam_api.resolve(value.strip())
            except SteamNotConfigured:
                # No API key → accept only a raw SteamID64 (no vanity resolution).
                kind, val = SteamAPI.parse_input(value.strip())
                if kind != "id64":
                    return await self._send_response(
                        ctx, "❌ Steam name lookup isn't configured on this server — link with your numeric "
                             "**SteamID64** (the 17-digit id in your profile URL).")
                sid = val
            except SteamNotFound as exc:
                return await self._send_response(ctx, f"❌ {exc}")
            except SteamAPIError as exc:
                return await self._send_response(ctx, f"❌ {exc}")

            await self.steam_links.set_link(uid, sid)
            embed = discord.Embed(title="✅ Steam linked", colour=discord.Colour.green())
            embed.add_field(name="SteamID64", value=f"`{sid}`", inline=False)
            await _enrich(embed, sid, title_prefix="✅ Steam linked")
            embed.set_footer(text="Used by the Custom Wheel activity to find games everyone owns.")
            return await self._send_response(ctx, embed=embed)

        return await self._send_response(
            ctx, f"❌ Unknown action `{action}`. Use `link`, `unlink`, or nothing for status.")

    # ------------------------------------------------------------------
    # !updatereboot — pull latest code and restart (admin only, Docker)
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="updatereboot", aliases=["ur"])
    async def update_reboot(self, ctx):
        """Pull latest code from git and restart the bot. Admin only."""
        if not await self._ensure_allowed_channel(ctx):
            return
        if not self._is_admin_user(ctx.author.id):
            return await self._send_response(ctx, "❌ Admin only.")

        import subprocess, sys

        embed = discord.Embed(
            title="🔄 Update & Reboot",
            description="Pulling latest code from remote...",
            colour=discord.Colour.blurple(),
        )
        status_msg = await self._send_response(ctx, embed=embed)

        # Step 1: git pull --rebase
        try:
            pull_result = await asyncio.to_thread(
                subprocess.run,
                ["git", "pull", "--rebase"],
                capture_output=True, text=True, timeout=60,
            )
            pull_output = (pull_result.stdout + pull_result.stderr).strip()
            if pull_result.returncode != 0:
                embed.description = f"**Git pull failed (exit {pull_result.returncode}):**\n```\n{pull_output[:1500]}\n```"
                embed.colour = discord.Colour.red()
                if status_msg:
                    await status_msg.edit(embed=embed)
                return
        except subprocess.TimeoutExpired:
            embed.description = "**Git pull timed out** (60s). Aborting."
            embed.colour = discord.Colour.red()
            if status_msg:
                await status_msg.edit(embed=embed)
            return

        already_up_to_date = "already up to date" in pull_output.lower()

        # Step 2: pip install -r requirements.txt (skip if already up to date)
        pip_output = ""
        if not already_up_to_date:
            try:
                pip_result = await asyncio.to_thread(
                    subprocess.run,
                    [sys.executable, "-m", "pip", "install", "-r", "requirements.txt", "-q"],
                    capture_output=True, text=True, timeout=120,
                )
                pip_output = (pip_result.stdout + pip_result.stderr).strip()
                if pip_result.returncode != 0:
                    embed.description = (
                        f"**Git pull succeeded** but **pip install failed:**\n"
                        f"```\n{pip_output[:1500]}\n```\n"
                        f"Bot will restart anyway."
                    )
                    embed.colour = discord.Colour.orange()
            except subprocess.TimeoutExpired:
                pip_output = "pip install timed out (120s)"
                embed.colour = discord.Colour.orange()

        # Step 3: Report and restart
        if already_up_to_date:
            embed.description = (
                f"```\n{pull_output[:500]}\n```\n"
                f"Already up to date — no restart needed."
            )
            embed.colour = discord.Colour.green()
            if status_msg:
                await status_msg.edit(embed=embed)
            return

        embed.description = (
            f"**Git pull:**\n```\n{pull_output[:800]}\n```\n"
            + (f"**pip install:** {pip_output[:300]}\n\n" if pip_output else "")
            + "Restarting bot..."
        )
        embed.colour = discord.Colour.green()
        if status_msg:
            await status_msg.edit(embed=embed)

        # Graceful shutdown — close the bot, then exit with special code
        # Docker restart policy (unless-stopped) will bring it back up
        logger.info("Update & reboot triggered by %s — exiting with code %d",
                     ctx.author, UPDATE_REBOOT_EXIT_CODE)
        await self.bot.close()
        sys.exit(UPDATE_REBOOT_EXIT_CODE)

    @commands.hybrid_command(
        name='cmdhelp',
        aliases=['help', 'musichelp', 'helpmusic', 'helpcasino', 'helppoker', 'helplottery', 'helpeconomy', 'helpshop', 'helpadmin', 'helppets', 'petshelp'],
    )
    @app_commands.describe(category="Command category to view")
    async def help_cmd(self, ctx, *, category: str = None):
        """Browse bot commands by category. Use !cmdhelp <category> to jump straight to a section."""
        if not await self._ensure_allowed_channel(ctx):
            return

        is_admin = self._is_admin_user(ctx.author.id)

        # Resolve category from argument OR from the alias that was invoked
        page = "home"
        raw = (category or "").strip().lower()
        if not raw:
            # Check if a category-specific alias was used (e.g. !helpcasino)
            invoked = ctx.invoked_with.lower()
            for alias_key, resolved in HELP_CATEGORY_ALIASES.items():
                if invoked == f"help{alias_key}" or invoked == f"{alias_key}help":
                    page = resolved
                    break
        else:
            page = HELP_CATEGORY_ALIASES.get(raw, "home")

        if page == "admin" and not is_admin:
            page = "home"

        view = HelpView(self, ctx, is_admin, initial_page=page)
        embed = view.build_embed(page)
        msg = await self._send_response(ctx, embed=embed, view=view)
        if msg:
            view.message = msg


async def setup(bot):
    await bot.add_cog(Leaderboard(bot))