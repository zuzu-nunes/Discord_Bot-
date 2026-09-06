"""JSON-backed store of saved Custom Wheel presets, keyed by Discord user id.

The Custom Wheel lobby is in-memory and dies the moment the last player leaves
(and again on every bot restart), so this is the *only* thing that lets a wheel
come back the next day. Presets are per-user rather than per-guild: a save is
"my lineup", it stays private to the person who saved it, and they can reload it
into any lobby they're the wheelmaster of.

Server-side rather than localStorage on purpose — the Activity runs inside
Discord's embedded webview, where storage is partitioned per client and gets
cleared out from under you, and a save that only exists on one device isn't
"come back another day" at all.

Treated as the data boundary for presets (like the other ``utils`` stores):
callers mutate state only through these async methods, which serialize writes
behind an ``asyncio.Lock`` and persist atomically.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import time

logger = logging.getLogger(__name__)

WHEEL_PRESETS_FILE = os.path.join("data", "wheel_presets.json")
# Slots per user. Surfaced to the client as `saved_max` in the wheel state frame
# so the UI never hardcodes it.
MAX_PER_USER = 5
MAX_ITEMS = 30    # mirrors ActivityAPI.WHEEL_MAX_ITEMS
MAX_NAME = 40
MAX_LABEL = 60    # mirrors ActivityAPI.WHEEL_MAX_LABEL


class WheelPresets:
    def __init__(self, data_file: str = WHEEL_PRESETS_FILE,
                 max_per_user: int = MAX_PER_USER):
        self.data_file = data_file
        self.max_per_user = int(max_per_user)
        self._lock = asyncio.Lock()
        # user_id -> [{id, seq, name, theme, items: [label], saved_at}]
        self._presets: dict[int, list[dict]] = self._load()
        self._seq = max(
            (int(p.get("seq", 0)) for lst in self._presets.values() for p in lst),
            default=0,
        )

    def _load(self) -> dict[int, list[dict]]:
        try:
            with open(self.data_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                out: dict[int, list[dict]] = {}
                for k, lst in data.items():
                    if not isinstance(lst, list):
                        continue
                    kept = [p for p in lst if isinstance(p, dict) and p.get("items")]
                    if kept:
                        out[int(k)] = kept
                return out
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
                json.dump({str(k): v for k, v in self._presets.items()}, tmp, indent=2)
            os.replace(tmp_path, self.data_file)
        except Exception:
            logger.exception("Failed to save wheel presets to %s", self.data_file)
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    # ── reads (sync: the wheel's per-recipient state frame is built synchronously,
    # and the list is only ever swapped wholesale under the lock) ──────────────
    def list_for(self, user_id: int) -> list[dict]:
        """This user's presets, oldest save first. Copies so callers can't mutate."""
        return [dict(p) for p in self._presets.get(int(user_id), [])]

    def find(self, user_id: int, preset_id) -> "dict | None":
        if not isinstance(preset_id, str):
            return None
        for p in self._presets.get(int(user_id), []):
            if p["id"] == preset_id:
                return dict(p)
        return None

    # ── writes ────────────────────────────────────────────────────────────────
    async def save(self, user_id: int, *, name: str, items, theme: str) -> dict:
        """Store a wheel in one of this user's slots.

        Re-using an existing name (case-insensitively) OVERWRITES that slot
        rather than consuming a new one — otherwise "save my updated wheel"
        would burn through all five slots with near-duplicates. Returns
        ``{"success": False, "reason": "full"}`` when a genuinely new name
        doesn't fit, so the caller can tell the user to delete one first.
        """
        labels = [
            " ".join(str(x).split()).strip()[:MAX_LABEL]
            for x in (items or [])
        ]
        labels = [x for x in labels if x][:MAX_ITEMS]
        if not labels:
            return {"success": False, "reason": "empty"}
        clean_name = " ".join(str(name).split()).strip()[:MAX_NAME] or f"Wheel of {len(labels)}"
        async with self._lock:
            uid = int(user_id)
            slots = self._presets.setdefault(uid, [])
            existing = next(
                (p for p in slots if p["name"].casefold() == clean_name.casefold()), None
            )
            if existing is None and len(slots) >= self.max_per_user:
                if not slots:
                    self._presets.pop(uid, None)
                return {"success": False, "reason": "full", "max": self.max_per_user}
            self._seq += 1
            entry = {
                "id": f"ws{self._seq}",
                "seq": self._seq,
                "name": clean_name,
                "theme": str(theme),
                "items": labels,
                "saved_at": time.time(),
            }
            if existing is None:
                slots.append(entry)
            else:
                # Keep the slot's position in the bar so it doesn't jump around.
                slots[slots.index(existing)] = entry
            await asyncio.to_thread(self._save)
            return {"success": True, "preset": dict(entry),
                    "overwrote": existing is not None}

    async def delete(self, user_id: int, preset_id) -> bool:
        if not isinstance(preset_id, str):
            return False
        async with self._lock:
            uid = int(user_id)
            slots = self._presets.get(uid)
            if not slots:
                return False
            kept = [p for p in slots if p["id"] != preset_id]
            if len(kept) == len(slots):
                return False
            if kept:
                self._presets[uid] = kept
            else:
                self._presets.pop(uid, None)
            await asyncio.to_thread(self._save)
            return True
