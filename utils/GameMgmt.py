import asyncio
import json
import logging
import os
import tempfile
from typing import Callable

logger = logging.getLogger(__name__)

CURRENT_SCHEMA_VERSION = 1

# Migration functions keyed by source version.  Each function receives the data
# object and returns the migrated data for the next version.
# Example for future use:
#   0: _migrate_v0_to_v1,
_MIGRATIONS: dict[int, Callable] = {}


def _unwrap_versioned(raw):
    """Unwrap a potentially versioned JSON envelope, applying migrations.

    Returns the inner data object ready for use.
    """
    if isinstance(raw, dict) and "schema_version" in raw:
        version = raw["schema_version"]
        data = raw["data"]
    else:
        # Legacy (unversioned) format — treat as version 0
        version = 0
        data = raw

    while version < CURRENT_SCHEMA_VERSION:
        migration = _MIGRATIONS.get(version)
        if migration is not None:
            data = migration(data)
        version += 1

    return data


def _wrap_versioned(data):
    """Wrap data in a versioned envelope for writing."""
    return {"schema_version": CURRENT_SCHEMA_VERSION, "data": data}


GAME_STATES_FILE = "data/game_states.json"

# Canonical game keys → display names (order determines display order)
KNOWN_GAMES: dict[str, str] = {
    "gamble":    "🎲 Gamble",
    "roulette":  "🎰 Roulette",
    "blackjack": "🃏 Blackjack",
    "craps":     "🎲 Craps",
    "slots":     "🎰 Slots",
    "highlow":   "🃏 High Low",
    "coinflip":  "🪙 Coin Flip",
    "war":       "⚔️ War",
    "numguess":  "🔢 Number Guess",
    "pickdoor":  "🚪 Pick a Door",
    "horserace": "🏇 Horse Race",
    "keno":      "🎱 Keno",
    "videopoker":"🃏 Video Poker",
    "mines":     "💣 Mines",
    "plinko":    "📍 Plinko",
    "hangman":   "🔤 Hangman",
    "poker":     "🃏 Poker",
    "trivia":    "❓ Trivia",
    "triviaall": "🌐 Everyone Trivia",
    "aitrivia":     "🤖 AI Trivia",
    "aitriviaall":  "🤖 AI Everyone Trivia",
    "quest":     "🗡️ Quest",
    "dispatch":  "🗺️ Crew Dispatch",
    "lottery":   "🎟️ Mega Lottery",
    "rpgquest":  "🐉 RPG Quest",
    "rpgshop":   "🛒 RPG Shop",
    "bank":      "🏦 Banking",
    "investments": "📊 Investments",
    "jeffprady": "📺 Jeffprady",
    "tcg":       "🃏 Trading Cards",
    "baccarat":     "🃏 Baccarat",
    "scratch":      "🎫 Scratch Cards",
    "xtremeholdem": "♠️ Xtreme Hold'em",
    "paigow":       "🀄 Pai Gow Poker",
    "sicbo":        "🎲 Sic Bo",
    "wheel":        "🎡 Wheel of Fortune",
    "threecardpoker": "🃏 Three Card Poker",
    "caribbeanstud":  "🏝️ Caribbean Stud",
    "letitride":      "🎰 Let It Ride",
    "owquiz":         "🎮 OW Quiz",
    "pets":           "🐾 Battle Pets",
    "duel":           "⚔️ Duel",
    "wordle":         "📝 Wordle",
    "activity_earn":  "🎮 Game Activity Earning",
    # Discord Activity (embedded web app) games. Visual counterparts of bot
    # games reuse the bot's rules but run in the Activity iframe; they are
    # tracked separately via these "visual"-prefixed keys. See
    # docs/DISCORD_ACTIVITY_PLAN.md and cogs/activity_api.py.
    "visualxtremeholdem": "🎮 Xtreme Hold'em (Activity)",
    "visualpoker":        "🎮 Poker (Activity)",
    "drivingsim":         "🏎️ Driving Sim (Activity)",
    "visualcoinflip":     "🪙 Coin Flip (Activity)",
    "visualvideopoker":   "🃏 Video Poker (Activity)",
    "visualblackjack":    "🃏 Blackjack (Activity)",
    "visualslots":        "🎰 Slots (Activity)",
    "visualhighlow":      "🔼 High-Low (Activity)",
    "visualhorserace":    "🏇 Horse Race (Activity)",
    "visualwar":          "⚔️ War (Activity)",
    "visualbaccarat":     "🃏 Baccarat (Activity)",
    "visualroulette":     "🎡 Roulette (Activity)",
    "visualkeno":         "🎱 Keno (Activity)",
    "visualplinko":       "📍 Plinko (Activity)",
    "visualmines":        "💣 Mines (Activity)",
    "visualcraps":        "🎲 Craps (Activity)",
    "visualscratch":      "🎫 Scratch Cards (Activity)",
    "wavelength":         "🌈 Wavelength (Activity)",
    "cribbage":           "📌 Cribbage (Activity)",
    "ginrummy":           "🍸 Gin Rummy (Activity)",
    "risk":               "🗺️ Risk (Activity)",
    "liarsdice":          "🎲 Liar's Dice (Activity)",
    "battleship":         "🚢 Battleship (Activity)",
    "pettourney":         "🏆 Pet Tournament (Activity)",
    "horselive":          "🏇 Live Derby (Activity)",
    "tower":              "🗼 The Tower (Activity)",
    "solitaire":          "🃏 Solitaire (Activity)",
    "puzzle2048":         "🔢 2048 (Activity)",
    "imposter":           "🕵️ Imposter (Activity)",
    "pokertourney":       "🏆 Poker Tournament (Activity)",
    "codenames":          "🔤 Codenames (Activity)",
    "gauntlet":           "🎪 Game Show Gauntlet (Activity)",
    "wrestling":          "🤼 Wrestling Ring (Activity)",
    "royale":             "🔫 Bucks Royale (Activity)",
    "prophunt":           "🎭 Hide & Hunt (Activity)",
    "marblerace":         "🏁 Marble Race (Activity)",
    "crossy":             "🐔 Crossy Bucks (Activity)",
    "aimtrainer":         "🎯 Aim Trainer (Activity)",
    "fortnitequiz":       "🛒 Fortnite Quiz (Activity)",
    "dogbowl":            "🎳 Dogbowl (Activity)",
    "orbital_golf":       "🌌 Orbital Golf (Activity)",
    "theater":            "🎬 Watch Party (Activity)",
    "apologies":          "🎯 Apologies (Activity)",
}

# Default state: all enabled except gamble
DEFAULT_STATES: dict[str, bool] = {game_key: True for game_key in KNOWN_GAMES}
DEFAULT_STATES["gamble"] = False



class GameMgmt:
    """Manages per-game enable/disable states, persisted to a JSON file."""

    def __init__(self, data_file: str = GAME_STATES_FILE):
        self.data_file = data_file
        self._lock = asyncio.Lock()
        self._states: dict[str, bool] = self._load()

    def _load(self) -> dict[str, bool]:
        states = dict(DEFAULT_STATES)
        backup_file = self.data_file + ".bak"

        stored = self._try_load_json(self.data_file)
        if stored is None:
            # Primary file missing or corrupt — try backup
            stored = self._try_load_json(backup_file)
            if stored is None:
                logger.warning(
                    "Could not load %s or backup; using default states",
                    self.data_file,
                )
                return states
            logger.warning(
                "Loaded game states from backup %s", backup_file
            )

        if isinstance(stored, dict):
            for key, val in stored.items():
                if key in KNOWN_GAMES and isinstance(val, bool):
                    states[key] = val

        # Save a known-good backup
        try:
            with open(backup_file, "w", encoding="utf-8") as fh:
                json.dump(_wrap_versioned(states), fh, indent=2, sort_keys=True)
        except OSError:
            logger.warning("Failed to write backup file %s", backup_file)

        return states

    @staticmethod
    def _try_load_json(path: str):
        """Attempt to load JSON from *path*. Return parsed object or None."""
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            return _unwrap_versioned(raw)
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Failed to read %s: %s", path, exc)
            return None

    def _save(self):
        target_dir = os.path.dirname(self.data_file) or "."
        os.makedirs(target_dir, exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                dir=target_dir,
                suffix=".tmp",
                delete=False,
                encoding="utf-8",
            ) as tmp:
                temp_path = tmp.name
                json.dump(_wrap_versioned(self._states), tmp, indent=2, sort_keys=True)
            os.replace(temp_path, self.data_file)
        except Exception:
            logger.exception("Failed to save game states to %s", self.data_file)
            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
            raise

    def is_enabled(self, game_key: str) -> bool:
        """Return True if the game is enabled (unknown games are treated as enabled)."""
        return self._states.get(game_key.lower(), True)

    async def set_enabled(self, game_key: str, enabled: bool) -> dict:
        """Enable or disable a game. Returns a result dict."""
        key = game_key.lower()
        if key not in KNOWN_GAMES:
            return {"success": False, "reason": "unknown_game"}
        async with self._lock:
            self._states[key] = enabled
            await asyncio.to_thread(self._save)
        return {"success": True, "game": key, "enabled": enabled}

    def get_all_states(self) -> dict[str, bool]:
        """Return a copy of all game states."""
        return dict(self._states)
