"""Lightweight JSON-backed store for Discord Activity bug reports.

Treated as the data boundary for bug reports (like the other ``utils`` stores):
callers mutate state only through these async methods, which serialize writes
behind an ``asyncio.Lock`` and persist atomically. Newest reports are kept; the
store is capped at ``MAX_REPORTS`` to bound the file size.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import time

logger = logging.getLogger(__name__)

BUG_REPORTS_FILE = "data/bug_reports.json"
MAX_REPORTS = 500
MAX_TEXT = 2000


class BugReports:
    def __init__(self, data_file: str = BUG_REPORTS_FILE):
        self.data_file = data_file
        self._lock = asyncio.Lock()
        self._reports: list[dict] = self._load()
        self._seq = max((int(r.get("seq", 0)) for r in self._reports), default=0)

    def _load(self) -> list[dict]:
        try:
            with open(self.data_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self) -> None:
        target_dir = os.path.dirname(self.data_file) or "."
        os.makedirs(target_dir, exist_ok=True)
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile("w", dir=target_dir, suffix=".tmp",
                                             delete=False, encoding="utf-8") as tmp:
                tmp_path = tmp.name
                json.dump(self._reports, tmp, indent=2)
            os.replace(tmp_path, self.data_file)
        except Exception:
            logger.exception("Failed to save bug reports to %s", self.data_file)
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    async def add(self, *, user_id: int, username: str | None, text: str, context: str | None) -> dict:
        async with self._lock:
            self._seq += 1
            entry = {
                "id": f"BUG-{self._seq:04d}",
                "seq": self._seq,
                "user_id": int(user_id),
                "username": username or f"user{user_id}",
                "text": str(text)[:MAX_TEXT],
                "context": (str(context)[:MAX_TEXT] if context else None),
                "ts": time.time(),
                "resolved": False,
            }
            self._reports.append(entry)
            self._reports = self._reports[-MAX_REPORTS:]
            await asyncio.to_thread(self._save)
            return entry

    async def recent(self, limit: int = 50) -> list[dict]:
        async with self._lock:
            return list(reversed(self._reports[-limit:]))

    async def set_resolved(self, report_id: str, resolved: bool = True) -> dict:
        async with self._lock:
            for e in self._reports:
                if e["id"] == report_id:
                    e["resolved"] = bool(resolved)
                    await asyncio.to_thread(self._save)
                    return {"success": True, "id": report_id, "resolved": e["resolved"]}
            return {"success": False, "reason": "not_found"}
