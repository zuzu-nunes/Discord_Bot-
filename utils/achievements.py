"""Achievement definitions and evaluation logic.

Achievements are milestone-based unlocks checked against user stats.
Each achievement has a unique ID, display info, a check function, and an
optional title the user can display on their rank card.
"""

from __future__ import annotations

import json
import logging
import os
import asyncio
import tempfile

logger = logging.getLogger(__name__)

ACHIEVEMENTS_FILE = os.path.join("data", "achievements.json")

# ---------------------------------------------------------------------------
# Achievement definitions
# ---------------------------------------------------------------------------

ACHIEVEMENTS: list[dict] = [
    # ── Gambling win milestones ───────────────────────────────────────
    {"id": "first_win", "name": "Baby Steps", "emoji": "👶",
     "description": "Win your first game", "title": None,
     "check": lambda s: s["overall_wins"] >= 1},
    {"id": "wins_50", "name": "On a Roll", "emoji": "🎲",
     "description": "Win 50 games", "title": None,
     "check": lambda s: s["overall_wins"] >= 50},
    {"id": "wins_100", "name": "Centurion", "emoji": "💯",
     "description": "Win 100 games", "title": "Centurion",
     "check": lambda s: s["overall_wins"] >= 100},
    {"id": "wins_500", "name": "Veteran Gambler", "emoji": "🎖️",
     "description": "Win 500 games", "title": "Veteran Gambler",
     "check": lambda s: s["overall_wins"] >= 500},
    {"id": "wins_1000", "name": "High Roller", "emoji": "🎰",
     "description": "Win 1,000 games", "title": "High Roller",
     "check": lambda s: s["overall_wins"] >= 1000},
    {"id": "wins_5000", "name": "Casino Royale", "emoji": "👑",
     "description": "Win 5,000 games", "title": "Casino Royale",
     "check": lambda s: s["overall_wins"] >= 5000},
    {"id": "wins_10000", "name": "Untouchable", "emoji": "🏛️",
     "description": "Win 10,000 games", "title": "Untouchable",
     "check": lambda s: s["overall_wins"] >= 10000},

    # ── Loss milestones ───────────────────────────────────────────────
    {"id": "first_loss", "name": "Tough Break", "emoji": "😢",
     "description": "Lose your first game", "title": None,
     "check": lambda s: s["overall_losses"] >= 1},
    {"id": "losses_100", "name": "Punching Bag", "emoji": "🥊",
     "description": "Lose 100 games", "title": None,
     "check": lambda s: s["overall_losses"] >= 100},
    {"id": "losses_500", "name": "Glutton for Punishment", "emoji": "🩹",
     "description": "Lose 500 games", "title": "Glutton for Punishment",
     "check": lambda s: s["overall_losses"] >= 500},
    {"id": "losses_1000", "name": "Pain Connoisseur", "emoji": "💀",
     "description": "Lose 1,000 games", "title": "Pain Connoisseur",
     "check": lambda s: s["overall_losses"] >= 1000},
    {"id": "losses_5000", "name": "Embracing the Void", "emoji": "🕳️",
     "description": "Lose 5,000 games", "title": "Embracing the Void",
     "check": lambda s: s["overall_losses"] >= 5000},

    # ── Wealth milestones ─────────────────────────────────────────────
    {"id": "bucks_10k", "name": "Making Moves", "emoji": "💵",
     "description": "Have 10,000 Bucks in your wallet", "title": None,
     "check": lambda s: s["currency"] >= 10_000},
    {"id": "bucks_100k", "name": "Six Figures", "emoji": "💰",
     "description": "Have 100,000 Bucks in your wallet", "title": "Six Figures",
     "check": lambda s: s["currency"] >= 100_000},
    {"id": "bucks_1m", "name": "Millionaire", "emoji": "🤑",
     "description": "Have 1,000,000 Bucks in your wallet", "title": "Millionaire",
     "check": lambda s: s["currency"] >= 1_000_000},
    {"id": "bucks_10m", "name": "Tycoon", "emoji": "🏦",
     "description": "Have 10,000,000 Bucks in your wallet", "title": "Tycoon",
     "check": lambda s: s["currency"] >= 10_000_000},
    {"id": "bucks_100m", "name": "Obscenely Wealthy", "emoji": "💎",
     "description": "Have 100,000,000 Bucks in your wallet", "title": "Obscenely Wealthy",
     "check": lambda s: s["currency"] >= 100_000_000},
    {"id": "broke", "name": "Rock Bottom", "emoji": "📉",
     "description": "Have 0 Bucks in your wallet after losing a bet", "title": None,
     "check": lambda s: s["currency"] == 0 and s["overall_losses"] >= 1},

    # ── Social milestones ─────────────────────────────────────────────
    {"id": "social_50", "name": "Good Neighbor", "emoji": "🤝",
     "description": "Reach 50 social score", "title": None,
     "check": lambda s: s["social_score"] >= 50},
    {"id": "social_150", "name": "Community Pillar", "emoji": "🏆",
     "description": "Reach 150 social score", "title": "Community Pillar",
     "check": lambda s: s["social_score"] >= 150},
    {"id": "social_300", "name": "Beloved", "emoji": "💖",
     "description": "Reach 300 social score", "title": "Beloved",
     "check": lambda s: s["social_score"] >= 300},
    {"id": "social_600", "name": "Champion of the People", "emoji": "🏅",
     "description": "Reach 600 social score", "title": "Champion of the People",
     "check": lambda s: s["social_score"] >= 600},
    {"id": "social_1000", "name": "Living Legend", "emoji": "⭐",
     "description": "Reach 1,000 social score", "title": "Living Legend",
     "check": lambda s: s["social_score"] >= 1000},
    {"id": "social_2000", "name": "Mythic Presence", "emoji": "🔱",
     "description": "Reach 2,000 social score", "title": "Mythic Presence",
     "check": lambda s: s["social_score"] >= 2000},

    # ── Activity milestones ───────────────────────────────────────────
    {"id": "messages_100", "name": "Finding My Voice", "emoji": "🗣️",
     "description": "Have 100 messages counted", "title": None,
     "check": lambda s: s["heard_messages"] >= 100},
    {"id": "messages_1000", "name": "Chatterbox", "emoji": "💬",
     "description": "Have 1,000 messages counted", "title": None,
     "check": lambda s: s["heard_messages"] >= 1000},
    {"id": "messages_10000", "name": "Motormouth", "emoji": "📢",
     "description": "Have 10,000 messages counted", "title": "Motormouth",
     "check": lambda s: s["heard_messages"] >= 10000},
    {"id": "messages_50000", "name": "Town Crier", "emoji": "📯",
     "description": "Have 50,000 messages counted", "title": "Town Crier",
     "check": lambda s: s["heard_messages"] >= 50000},
    {"id": "voice_hours_1", "name": "Mic Check", "emoji": "🎙️",
     "description": "Spend 1 hour in voice channels", "title": None,
     "check": lambda s: s["voice_minutes"] >= 60},
    {"id": "voice_hours_10", "name": "Hangin' Out", "emoji": "🎤",
     "description": "Spend 10 hours in voice channels", "title": None,
     "check": lambda s: s["voice_minutes"] >= 600},
    {"id": "voice_hours_100", "name": "Voice Regular", "emoji": "🎧",
     "description": "Spend 100 hours in voice channels", "title": "Voice Regular",
     "check": lambda s: s["voice_minutes"] >= 6000},
    {"id": "voice_hours_500", "name": "Eternal Presence", "emoji": "👻",
     "description": "Spend 500 hours in voice channels", "title": "Eternal Presence",
     "check": lambda s: s["voice_minutes"] >= 30000},

    # ── Transaction milestones ────────────────────────────────────────
    {"id": "transactions_100", "name": "Frequent Flyer", "emoji": "🎫",
     "description": "Make 100 total transactions", "title": None,
     "check": lambda s: s["total_gambling_transactions"] >= 100},
    {"id": "transactions_1000", "name": "Transaction Machine", "emoji": "⚙️",
     "description": "Make 1,000 total transactions", "title": "Transaction Machine",
     "check": lambda s: s["total_gambling_transactions"] >= 1000},
    {"id": "transactions_5000", "name": "Can't Stop", "emoji": "🔄",
     "description": "Make 5,000 total transactions", "title": "Can't Stop",
     "check": lambda s: s["total_gambling_transactions"] >= 5000},
    {"id": "transactions_10000", "name": "Degenerate", "emoji": "🔥",
     "description": "Make 10,000 total transactions", "title": "Degenerate",
     "check": lambda s: s["total_gambling_transactions"] >= 10000},

    # ── Game variety ──────────────────────────────────────────────────
    {"id": "games_played_3", "name": "Curious", "emoji": "🔍",
     "description": "Play 3 different games", "title": None,
     "check": lambda s: s["unique_games_played"] >= 3},
    {"id": "games_played_5", "name": "Explorer", "emoji": "🗺️",
     "description": "Play 5 different games", "title": None,
     "check": lambda s: s["unique_games_played"] >= 5},
    {"id": "games_played_10", "name": "Sampler Platter", "emoji": "🍱",
     "description": "Play 10 different games", "title": None,
     "check": lambda s: s["unique_games_played"] >= 10},
    {"id": "games_played_15", "name": "Jack of All Trades", "emoji": "🃏",
     "description": "Play 15 different games", "title": "Jack of All Trades",
     "check": lambda s: s["unique_games_played"] >= 15},
    {"id": "games_played_20", "name": "Connoisseur", "emoji": "🎩",
     "description": "Play 20 different games", "title": "Connoisseur",
     "check": lambda s: s["unique_games_played"] >= 20},
    {"id": "games_played_25", "name": "Master of All", "emoji": "🌟",
     "description": "Play every game", "title": "Master of All",
     "check": lambda s: s["unique_games_played"] >= 25},

    # ── Game-specific: Blackjack ──────────────────────────────────────
    {"id": "bj_wins_10", "name": "Card Sharp", "emoji": "🃏",
     "description": "Win 10 blackjack hands", "title": None,
     "check": lambda s: s["game_wins"].get("blackjack", 0) >= 10},
    {"id": "bj_wins_100", "name": "Card Counter", "emoji": "🧮",
     "description": "Win 100 blackjack hands", "title": "Card Counter",
     "check": lambda s: s["game_wins"].get("blackjack", 0) >= 100},
    {"id": "bj_wins_500", "name": "Blackjack Savant", "emoji": "🖤",
     "description": "Win 500 blackjack hands", "title": "Blackjack Savant",
     "check": lambda s: s["game_wins"].get("blackjack", 0) >= 500},

    # ── Game-specific: Roulette ───────────────────────────────────────
    {"id": "roulette_wins_50", "name": "Wheel Watcher", "emoji": "🎡",
     "description": "Win 50 roulette spins", "title": None,
     "check": lambda s: s["game_wins"].get("roulette", 0) >= 50},
    {"id": "roulette_wins_200", "name": "Roulette Royalty", "emoji": "👸",
     "description": "Win 200 roulette spins", "title": "Roulette Royalty",
     "check": lambda s: s["game_wins"].get("roulette", 0) >= 200},

    # ── Game-specific: Slots ──────────────────────────────────────────
    {"id": "slots_wins_50", "name": "Lucky Pull", "emoji": "🍒",
     "description": "Win 50 slot spins", "title": None,
     "check": lambda s: s["game_wins"].get("slots", 0) >= 50},
    {"id": "slots_wins_200", "name": "Slot Jockey", "emoji": "🎰",
     "description": "Win 200 slot spins", "title": "Slot Jockey",
     "check": lambda s: s["game_wins"].get("slots", 0) >= 200},

    # ── Game-specific: Poker variants ─────────────────────────────────
    {"id": "poker_wins_25", "name": "Poker Face", "emoji": "😶",
     "description": "Win 25 poker games", "title": "Poker Face",
     "check": lambda s: s["game_wins"].get("poker", 0) >= 25},
    {"id": "vpoker_wins_50", "name": "Video Poker Pro", "emoji": "📺",
     "description": "Win 50 video poker hands", "title": None,
     "check": lambda s: s["game_wins"].get("videopoker", 0) >= 50},
    {"id": "holdem_wins_25", "name": "Xtreme Winner", "emoji": "🤠",
     "description": "Win 25 Xtreme Hold'em hands", "title": None,
     "check": lambda s: s["game_wins"].get("xtremeholdem", 0) >= 25},

    # ── Game-specific: Coinflip ───────────────────────────────────────
    {"id": "coinflip_wins_50", "name": "Two-Face", "emoji": "🪙",
     "description": "Win 50 coinflips", "title": None,
     "check": lambda s: s["game_wins"].get("coinflip", 0) >= 50},
    {"id": "coinflip_wins_200", "name": "Coin Whisperer", "emoji": "🌀",
     "description": "Win 200 coinflips", "title": "Coin Whisperer",
     "check": lambda s: s["game_wins"].get("coinflip", 0) >= 200},

    # ── Game-specific: Mines ──────────────────────────────────────────
    {"id": "mines_wins_25", "name": "Minesweeper", "emoji": "💣",
     "description": "Win 25 mines games", "title": None,
     "check": lambda s: s["game_wins"].get("mines", 0) >= 25},
    {"id": "mines_wins_100", "name": "Bomb Defuser", "emoji": "🧨",
     "description": "Win 100 mines games", "title": "Bomb Defuser",
     "check": lambda s: s["game_wins"].get("mines", 0) >= 100},

    # ── Game-specific: Trivia ─────────────────────────────────────────
    {"id": "trivia_wins_25", "name": "Know-It-All", "emoji": "🧠",
     "description": "Answer 25 trivia questions correctly", "title": None,
     "check": lambda s: s["game_wins"].get("trivia", 0) >= 25},
    {"id": "trivia_wins_100", "name": "Trivia Titan", "emoji": "🏛️",
     "description": "Answer 100 trivia questions correctly", "title": "Trivia Titan",
     "check": lambda s: s["game_wins"].get("trivia", 0) >= 100},
    {"id": "trivia_wins_500", "name": "Omniscient", "emoji": "🔮",
     "description": "Answer 500 trivia questions correctly", "title": "Omniscient",
     "check": lambda s: s["game_wins"].get("trivia", 0) >= 500},

    # ── Game-specific: Hangman ────────────────────────────────────────
    {"id": "hangman_wins_25", "name": "Wordsmith", "emoji": "📖",
     "description": "Win 25 hangman games", "title": None,
     "check": lambda s: s["game_wins"].get("hangman", 0) >= 25},
    {"id": "hangman_wins_100", "name": "Lexicon Lord", "emoji": "📚",
     "description": "Win 100 hangman games", "title": "Lexicon Lord",
     "check": lambda s: s["game_wins"].get("hangman", 0) >= 100},

    # ── Game-specific: Horse Racing ───────────────────────────────────
    {"id": "horse_wins_25", "name": "Stable Hand", "emoji": "🐴",
     "description": "Win 25 horse races", "title": None,
     "check": lambda s: s["game_wins"].get("horserace", 0) >= 25},
    {"id": "horse_wins_100", "name": "Jockey", "emoji": "🏇",
     "description": "Win 100 horse races", "title": "Jockey",
     "check": lambda s: s["game_wins"].get("horserace", 0) >= 100},

    # ── Game-specific: Duel ───────────────────────────────────────────
    {"id": "duel_wins_10", "name": "Duelist", "emoji": "⚔️",
     "description": "Win 10 duels", "title": "Duelist",
     "check": lambda s: s["game_wins"].get("duel", 0) >= 10},
    {"id": "duel_wins_50", "name": "Gladiator", "emoji": "🗡️",
     "description": "Win 50 duels", "title": "Gladiator",
     "check": lambda s: s["game_wins"].get("duel", 0) >= 50},

    # ── Game-specific: Wordle ─────────────────────────────────────────
    {"id": "wordle_wins_5", "name": "Word Nerd", "emoji": "📝",
     "description": "Solve 5 Wordles", "title": None,
     "check": lambda s: s["game_wins"].get("wordle", 0) >= 5},
    {"id": "wordle_wins_30", "name": "Wordler", "emoji": "🔤",
     "description": "Solve 30 Wordles", "title": "Wordler",
     "check": lambda s: s["game_wins"].get("wordle", 0) >= 30},

    # ── Game-specific: Scratch Cards ──────────────────────────────────
    {"id": "scratch_wins_25", "name": "Scratch Fever", "emoji": "🎟️",
     "description": "Win 25 scratch cards", "title": None,
     "check": lambda s: s["game_wins"].get("scratch", 0) >= 25},
    {"id": "scratch_wins_100", "name": "Scratch Addict", "emoji": "✨",
     "description": "Win 100 scratch cards", "title": "Scratch Addict",
     "check": lambda s: s["game_wins"].get("scratch", 0) >= 100},

    # ── Game-specific: High-Low ───────────────────────────────────────
    {"id": "highlow_wins_50", "name": "Fortuneteller", "emoji": "🔮",
     "description": "Win 50 high-low games", "title": None,
     "check": lambda s: s["game_wins"].get("highlow", 0) >= 50},

    # ── Game-specific: Baccarat ───────────────────────────────────────
    {"id": "baccarat_wins_50", "name": "James Bond", "emoji": "🕴️",
     "description": "Win 50 baccarat hands", "title": "James Bond",
     "check": lambda s: s["game_wins"].get("baccarat", 0) >= 50},

    # ── Game-specific: Keno ───────────────────────────────────────────
    {"id": "keno_wins_50", "name": "Number Cruncher", "emoji": "🔢",
     "description": "Win 50 keno draws", "title": None,
     "check": lambda s: s["game_wins"].get("keno", 0) >= 50},

    # ── Game-specific: Plinko ─────────────────────────────────────────
    {"id": "plinko_wins_50", "name": "Plink Plonk", "emoji": "📍",
     "description": "Win 50 plinko drops", "title": None,
     "check": lambda s: s["game_wins"].get("plinko", 0) >= 50},

    # ── RPG milestones ────────────────────────────────────────────────
    {"id": "rpg_level_5", "name": "Novice", "emoji": "🗡️",
     "description": "Reach RPG level 5", "title": None,
     "check": lambda s: s["rpg_level"] >= 5},
    {"id": "rpg_level_10", "name": "Adventurer", "emoji": "⚔️",
     "description": "Reach RPG level 10", "title": "Adventurer",
     "check": lambda s: s["rpg_level"] >= 10},
    {"id": "rpg_level_25", "name": "Hero", "emoji": "🛡️",
     "description": "Reach RPG level 25", "title": "Hero",
     "check": lambda s: s["rpg_level"] >= 25},
    {"id": "rpg_level_50", "name": "Legend", "emoji": "🐉",
     "description": "Reach RPG level 50", "title": "Legend",
     "check": lambda s: s["rpg_level"] >= 50},
    {"id": "rpg_quest_wins_25", "name": "Quest Runner", "emoji": "🏃",
     "description": "Complete 25 RPG quests", "title": None,
     "check": lambda s: s["game_wins"].get("rpgquest", 0) >= 25},
    {"id": "rpg_quest_wins_100", "name": "Questaholic", "emoji": "📜",
     "description": "Complete 100 RPG quests", "title": "Questaholic",
     "check": lambda s: s["game_wins"].get("rpgquest", 0) >= 100},
    {"id": "rpg_stat_30", "name": "Peak Performance", "emoji": "💪",
     "description": "Get any RPG stat to 30", "title": None,
     "check": lambda s: s["rpg_max_stat"] >= 30},
    {"id": "rpg_stat_50", "name": "Demigod", "emoji": "⚡",
     "description": "Get any RPG stat to 50", "title": "Demigod",
     "check": lambda s: s["rpg_max_stat"] >= 50},

    # ── Inventory / shop ──────────────────────────────────────────────
    {"id": "items_owned_5", "name": "Collector", "emoji": "🎒",
     "description": "Own 5 different items", "title": None,
     "check": lambda s: s["unique_items_owned"] >= 5},
    {"id": "items_owned_10", "name": "Hoarder", "emoji": "🏠",
     "description": "Own 10 different items", "title": "Hoarder",
     "check": lambda s: s["unique_items_owned"] >= 10},

    # ── Win rate ──────────────────────────────────────────────────────
    {"id": "win_rate_60", "name": "Hot Hand", "emoji": "🔥",
     "description": "Maintain a 60%+ win rate over 100+ games", "title": "Hot Hand",
     "check": lambda s: (s["overall_wins"] + s["overall_losses"]) >= 100
     and s["overall_wins"] / max(s["overall_wins"] + s["overall_losses"], 1) >= 0.60},
    {"id": "win_rate_70", "name": "Born Winner", "emoji": "🌠",
     "description": "Maintain a 70%+ win rate over 200+ games", "title": "Born Winner",
     "check": lambda s: (s["overall_wins"] + s["overall_losses"]) >= 200
     and s["overall_wins"] / max(s["overall_wins"] + s["overall_losses"], 1) >= 0.70},

    # ── Dedication / grind ────────────────────────────────────────────
    {"id": "total_played_500", "name": "Dedicated", "emoji": "🏋️",
     "description": "Play 500 total games (wins + losses)", "title": None,
     "check": lambda s: (s["overall_wins"] + s["overall_losses"]) >= 500},
    {"id": "total_played_2000", "name": "No Life", "emoji": "🧟",
     "description": "Play 2,000 total games", "title": "No Life",
     "check": lambda s: (s["overall_wins"] + s["overall_losses"]) >= 2000},
    {"id": "total_played_10000", "name": "Eternal Grinder", "emoji": "♾️",
     "description": "Play 10,000 total games", "title": "Eternal Grinder",
     "check": lambda s: (s["overall_wins"] + s["overall_losses"]) >= 10000},
]

ACHIEVEMENT_MAP: dict[str, dict] = {a["id"]: a for a in ACHIEVEMENTS}


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

class AchievementManager:
    """Tracks which achievements each user has unlocked."""

    def __init__(self, data_file: str = ACHIEVEMENTS_FILE):
        self.data_file = data_file
        self._lock = asyncio.Lock()
        self._data: dict[str, dict] = self._load()

    def _load(self) -> dict:
        if not os.path.exists(self.data_file):
            return {}
        try:
            with open(self.data_file, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            return raw if isinstance(raw, dict) else {}
        except (json.JSONDecodeError, OSError):
            logger.warning("Failed to load achievements file %s", self.data_file)
            return {}

    def _save(self):
        target_dir = os.path.dirname(self.data_file) or "."
        os.makedirs(target_dir, exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", dir=target_dir, suffix=".tmp",
                delete=False, encoding="utf-8",
            ) as tmp:
                temp_path = tmp.name
                json.dump(self._data, tmp, indent=2)
            os.replace(temp_path, self.data_file)
        except Exception:
            logger.exception("Failed to save achievements to %s", self.data_file)
            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass

    def _get_user(self, user_id: int) -> dict:
        key = str(user_id)
        if key not in self._data:
            self._data[key] = {"unlocked": [], "selected_title": None}
        user = self._data[key]
        user.setdefault("unlocked", [])
        user.setdefault("selected_title", None)
        return user

    async def evaluate(self, user_id: int, stats: dict) -> list[dict]:
        """Check all achievements against stats. Returns list of newly unlocked."""
        async with self._lock:
            user = self._get_user(user_id)
            newly_unlocked = []
            for ach in ACHIEVEMENTS:
                if ach["id"] in user["unlocked"]:
                    continue
                try:
                    if ach["check"](stats):
                        user["unlocked"].append(ach["id"])
                        newly_unlocked.append(ach)
                except Exception:
                    continue
            if newly_unlocked:
                self._save()
            return newly_unlocked

    async def get_unlocked(self, user_id: int) -> list[str]:
        async with self._lock:
            user = self._get_user(user_id)
            return list(user["unlocked"])

    async def get_selected_title(self, user_id: int) -> str | None:
        async with self._lock:
            user = self._get_user(user_id)
            return user.get("selected_title")

    async def set_selected_title(self, user_id: int, title: str | None) -> bool:
        async with self._lock:
            user = self._get_user(user_id)
            if title is not None:
                available = [
                    ACHIEVEMENT_MAP[aid]["title"]
                    for aid in user["unlocked"]
                    if aid in ACHIEVEMENT_MAP and ACHIEVEMENT_MAP[aid].get("title")
                ]
                if title not in available:
                    return False
            user["selected_title"] = title
            self._save()
            return True

    async def get_progress(self, user_id: int, stats: dict) -> list[dict]:
        """Return all achievements with unlocked status for display."""
        async with self._lock:
            user = self._get_user(user_id)
            result = []
            for ach in ACHIEVEMENTS:
                entry = {
                    "id": ach["id"],
                    "name": ach["name"],
                    "emoji": ach["emoji"],
                    "description": ach["description"],
                    "title": ach["title"],
                    "unlocked": ach["id"] in user["unlocked"],
                }
                result.append(entry)
            return result


def build_achievement_stats(user_stats: dict, rpg_stats: dict) -> dict:
    """Build the stats dict that achievement checks expect from user + RPG data."""
    game_stats = user_stats.get("game_stats", {})
    overall = game_stats.get("overall", {})
    unique_games = sum(
        1 for key, val in game_stats.items()
        if key != "overall" and isinstance(val, dict)
        and (val.get("wins", 0) + val.get("losses", 0)) > 0
    )
    game_wins = {
        key: val.get("wins", 0)
        for key, val in game_stats.items()
        if key != "overall" and isinstance(val, dict)
    }
    inventory = user_stats.get("inventory", {})
    rpg_stat_names = ("strength", "agility", "intelligence", "luck", "degenerate")
    rpg_max_stat = max((rpg_stats.get(s, 0) for s in rpg_stat_names), default=0)
    return {
        "overall_wins": overall.get("wins", 0),
        "overall_losses": overall.get("losses", 0),
        "currency": user_stats.get("currency", 0),
        "social_score": user_stats.get("social_score", 0),
        "heard_messages": user_stats.get("heard_messages", 0),
        "voice_minutes": user_stats.get("voice_minutes", 0),
        "total_gambling_transactions": user_stats.get("total_gambling_transactions", 0),
        "unique_games_played": unique_games,
        "rpg_level": rpg_stats.get("level", 1),
        "rpg_max_stat": rpg_max_stat,
        "game_wins": game_wins,
        "unique_items_owned": len(inventory),
    }
