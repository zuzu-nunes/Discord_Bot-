# utils/game_ranks.py
# JSON-backed store mapping Discord user_id -> {game_key: rank_text}. Backs the
# self-reported rank flex for !rank. Mirrors the atomic-write + asyncio.Lock
# convention used by utils/steam_links.py and friends.

import asyncio
import json
import logging
import os
import tempfile

logger = logging.getLogger(__name__)

GAME_RANKS_FILE = os.path.join("data", "game_ranks.json")

# Canonical game_key -> display name. Also drives !squad's team sizes.
GAMES: dict[str, str] = {
    "lol": "League of Legends",
    "apex": "Apex Legends",
    "rivals": "Marvel Rivals",
}

TEAM_SIZE: dict[str, int] = {
    "lol": 5,
    "apex": 3,
    "rivals": 6,
}

# Loose input -> canonical game_key, so "!rank set league of legends ..." and
# "!rank set lol ..." both resolve. Matched against the input with spaces
# stripped and lowercased.
GAME_ALIASES: dict[str, str] = {
    "lol": "lol", "leagueoflegends": "lol", "league": "lol",
    "apex": "apex", "apexlegends": "apex",
    "rivals": "rivals", "marvelrivals": "rivals", "mr": "rivals",
}


def resolve_game(text: str) -> str | None:
    """Resolve loose user input to a canonical game_key, or None if unknown."""
    return GAME_ALIASES.get(text.lower().replace(" ", ""))


class GameRankStore:
    def __init__(self, data_file: str = GAME_RANKS_FILE):
        self.data_file = data_file
        self._lock = asyncio.Lock()
        self._ranks: dict[int, dict[str, str]] = self._load()

    def _load(self) -> dict[int, dict[str, str]]:
        try:
            with open(self.data_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                out: dict[int, dict[str, str]] = {}
                for k, v in data.items():
                    if isinstance(v, dict):
                        out[int(k)] = {str(gk): str(gv) for gk, gv in v.items()}
                return out
        except (OSError, json.JSONDecodeError, ValueError):
            pass
        return {}

    def _save(self) -> None:
        target_dir = os.path.dirname(self.data_file) or "."
        os.makedirs(target_dir, exist_ok=True)
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", dir=target_dir, suffix=".tmp", delete=False, encoding="utf-8"
            ) as tmp:
                tmp_path = tmp.name
                json.dump({str(k): v for k, v in self._ranks.items()}, tmp, indent=2)
            os.replace(tmp_path, self.data_file)
        except Exception:
            logger.exception("Failed to save game ranks to %s", self.data_file)
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    def get(self, user_id: int) -> dict[str, str]:
        """{game_key: rank_text} for this user. Empty dict if nothing set."""
        return dict(self._ranks.get(int(user_id), {}))

    async def set_rank(self, user_id: int, game_key: str, rank_text: str) -> None:
        async with self._lock:
            entry = self._ranks.setdefault(int(user_id), {})
            entry[game_key] = rank_text
            await asyncio.to_thread(self._save)

    async def clear_rank(self, user_id: int, game_key: str) -> bool:
        """Remove one game's rank for this user. Returns whether anything was removed."""
        async with self._lock:
            entry = self._ranks.get(int(user_id))
            if entry and game_key in entry:
                del entry[game_key]
                if not entry:
                    del self._ranks[int(user_id)]
                await asyncio.to_thread(self._save)
                return True
            return False
