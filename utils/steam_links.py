# utils/steam_links.py
# JSON-backed store mapping a Discord user_id -> SteamID64. The data boundary for
# the Steam-linking feature: the !steam command and the Activity API both read/
# write through one instance (owned by the Leaderboard cog). Mirrors the atomic-
# write + asyncio.Lock convention used by the other utils/ stores.

import asyncio
import json
import logging
import os
import tempfile

logger = logging.getLogger(__name__)

STEAM_LINKS_FILE = os.path.join("data", "steam_links.json")


class SteamLinks:
    def __init__(self, data_file: str = STEAM_LINKS_FILE):
        self.data_file = data_file
        self._lock = asyncio.Lock()
        self._links: dict[int, str] = self._load()  # discord_user_id -> steamid64

    def _load(self) -> dict[int, str]:
        try:
            with open(self.data_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return {int(k): str(v) for k, v in data.items() if str(v)}
        except (OSError, json.JSONDecodeError, ValueError):
            pass
        return {}

    def _save(self) -> None:
        target_dir = os.path.dirname(self.data_file) or "."
        os.makedirs(target_dir, exist_ok=True)
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile("w", dir=target_dir, suffix=".tmp",
                                             delete=False, encoding="utf-8") as tmp:
                tmp_path = tmp.name
                json.dump({str(k): v for k, v in self._links.items()}, tmp, indent=2)
            os.replace(tmp_path, self.data_file)
        except Exception:
            logger.exception("Failed to save steam links to %s", self.data_file)
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    def get(self, user_id: int) -> str | None:
        """Synchronous read (callers often just need a peek; no lock needed for a
        single dict get on a value that's only swapped wholesale under the lock)."""
        return self._links.get(int(user_id))

    def get_many(self, user_ids) -> dict[int, str]:
        """{user_id: steamid64} for the linked subset of the given ids."""
        out = {}
        for uid in user_ids:
            sid = self._links.get(int(uid))
            if sid:
                out[int(uid)] = sid
        return out

    async def set_link(self, user_id: int, steamid64: str) -> None:
        async with self._lock:
            self._links[int(user_id)] = str(steamid64)
            await asyncio.to_thread(self._save)

    async def remove_link(self, user_id: int) -> bool:
        async with self._lock:
            if int(user_id) in self._links:
                del self._links[int(user_id)]
                await asyncio.to_thread(self._save)
                return True
            return False
