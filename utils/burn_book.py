"""JSON-backed store for the Burn Book (!burn / !burnbook / !forgetburns).

Each entry is one LLM-generated one-liner logged against a target user_id,
along with who summoned it and when. Capped per user so the file stays
bounded; oldest entries drop off once the cap is hit.
"""

import asyncio
import json
import logging
import os
import tempfile
import time

logger = logging.getLogger(__name__)

_MAX_ENTRIES_PER_USER = 50


class BurnBook:
    def __init__(self, path: str = "data/burn_book.json") -> None:
        self._path = path
        self._lock = asyncio.Lock()
        self._data: dict[str, list[dict]] = self._load()

    def _load(self) -> dict[str, list[dict]]:
        for candidate in (self._path, self._path + ".bak"):
            if not os.path.exists(candidate):
                continue
            try:
                with open(candidate, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    if candidate != self._path:
                        logger.warning("Recovered burn book from %s", candidate)
                    return loaded
                logger.warning("Burn book in %s is not an object — ignoring", candidate)
            except (json.JSONDecodeError, OSError):
                logger.exception("Could not read burn book from %s", candidate)
        return {}

    async def add_entry(
        self, target_id: int, text: str, author_id: int, author_name: str
    ) -> None:
        async with self._lock:
            entries = self._data.setdefault(str(target_id), [])
            entries.append({
                "text": text,
                "ts": time.time(),
                "author_id": author_id,
                "author_name": author_name,
            })
            if len(entries) > _MAX_ENTRIES_PER_USER:
                del entries[: len(entries) - _MAX_ENTRIES_PER_USER]
            self._save()

    def get_entries(self, target_id: int) -> list[dict]:
        """Newest-first list of burns logged against *target_id*."""
        return list(reversed(self._data.get(str(target_id), [])))

    async def clear(self, target_id: int) -> int:
        """Wipe all burns for *target_id*. Returns how many were removed."""
        async with self._lock:
            removed = self._data.pop(str(target_id), [])
            if removed:
                self._save()
            return len(removed)

    def _save(self) -> None:
        """Atomically persist to disk. Deliberately does NOT raise."""
        target_dir = os.path.dirname(os.path.abspath(self._path))
        temp_path = None
        try:
            os.makedirs(target_dir, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w", dir=target_dir, suffix=".tmp", delete=False, encoding="utf-8"
            ) as tmp:
                temp_path = tmp.name
                json.dump(self._data, tmp, indent=2)
            if os.path.exists(self._path):
                try:
                    os.replace(self._path, self._path + ".bak")
                except OSError:
                    pass  # a missing backup is survivable; a lost write isn't
            os.replace(temp_path, self._path)
        except Exception:
            logger.exception("Failed to save burn book to %s", self._path)
            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
