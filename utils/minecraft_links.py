# utils/minecraft_links.py
# JSON-backed store mapping a Discord user_id <-> Minecraft UUID. The data boundary
# for the Minecraft economy bridge: the !mclink command and the Open MCEconomic API
# both read/write through one instance (owned by the Leaderboard cog). Mirrors the
# atomic-write + asyncio.Lock convention used by utils/steam_links.py.
#
# Unlike the Steam store this needs a REVERSE index as well: the Minecraft server
# identifies players by UUID and asks us who that is, so uuid -> discord_id is the
# hot lookup, not the other way round.

import asyncio
import json
import logging
import os
import re
import tempfile
import time

logger = logging.getLogger(__name__)

MC_LINKS_FILE = os.path.join("data", "minecraft_links.json")

# Canonical hyphenated form, as the protocol requires. Accepting the undashed form
# too costs nothing and saves an operator a confusing failure when they paste an id
# from a tool that strips them.
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_UUID_BARE_RE = re.compile(r"^[0-9a-f]{32}$")


def normalize_uuid(value) -> str | None:
    """Canonical lowercase hyphenated UUID, or None if it isn't one."""
    if not value:
        return None
    text = str(value).strip().lower()
    if _UUID_RE.match(text):
        return text
    if _UUID_BARE_RE.match(text):
        return (f"{text[0:8]}-{text[8:12]}-{text[12:16]}-{text[16:20]}-{text[20:32]}")
    return None


class MinecraftLinks:
    """discord_user_id <-> minecraft uuid, plus the last name we saw for display."""

    def __init__(self, data_file: str = MC_LINKS_FILE):
        self.data_file = data_file
        self._lock = asyncio.Lock()
        self._by_discord: dict[int, dict] = {}   # uid -> {uuid, name, linked_at}
        self._by_uuid: dict[str, int] = {}       # uuid -> uid
        self._load()

    # ---------------------------------------------------------------- storage --

    def _load(self) -> None:
        try:
            with open(self.data_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, json.JSONDecodeError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for raw_uid, record in data.items():
            try:
                uid = int(raw_uid)
            except (TypeError, ValueError):
                continue
            # Tolerate the flat "uid": "uuid" shape in case an early file was written
            # that way; the store has always meant the same thing.
            if isinstance(record, str):
                record = {"uuid": record}
            if not isinstance(record, dict):
                continue
            uuid = normalize_uuid(record.get("uuid"))
            if not uuid:
                continue
            self._by_discord[uid] = {
                "uuid": uuid,
                "name": str(record.get("name") or ""),
                "linked_at": float(record.get("linked_at") or 0.0),
            }
            self._by_uuid[uuid] = uid

    def _save(self) -> None:
        target_dir = os.path.dirname(self.data_file) or "."
        os.makedirs(target_dir, exist_ok=True)
        tmp_path = None
        try:
            payload = {str(uid): rec for uid, rec in self._by_discord.items()}
            with tempfile.NamedTemporaryFile("w", dir=target_dir, suffix=".tmp",
                                             delete=False, encoding="utf-8") as tmp:
                tmp_path = tmp.name
                json.dump(payload, tmp, indent=2)
            os.replace(tmp_path, self.data_file)
        except Exception:
            logger.exception("Failed to save Minecraft links to %s", self.data_file)
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    # ----------------------------------------------------------------- reads --

    def uuid_for(self, user_id: int) -> str | None:
        record = self._by_discord.get(int(user_id))
        return record["uuid"] if record else None

    def discord_id_for(self, uuid) -> int | None:
        """The hot path: the Minecraft server knows only a UUID."""
        normalized = normalize_uuid(uuid)
        return self._by_uuid.get(normalized) if normalized else None

    def name_for(self, user_id: int) -> str:
        record = self._by_discord.get(int(user_id))
        return record.get("name", "") if record else ""

    def record_for(self, user_id: int) -> dict | None:
        record = self._by_discord.get(int(user_id))
        return dict(record) if record else None

    def is_linked(self, user_id: int) -> bool:
        return int(user_id) in self._by_discord

    def count(self) -> int:
        return len(self._by_discord)

    # ---------------------------------------------------------------- writes --

    async def link(self, user_id: int, uuid, name: str = "") -> dict:
        """
        Bind a Minecraft UUID to a Discord account.

        One UUID maps to exactly one Discord user and vice versa: money moves
        between these two identities, so a many-to-one mapping either lets two
        people spend one balance or strands funds under an identity nobody owns.

        Returns {success, reason?, uuid?}.
        """
        normalized = normalize_uuid(uuid)
        if not normalized:
            return {"success": False, "reason": "That doesn't look like a Minecraft UUID."}
        uid = int(user_id)
        async with self._lock:
            owner = self._by_uuid.get(normalized)
            if owner is not None and owner != uid:
                return {
                    "success": False,
                    "reason": "That Minecraft account is already linked to someone else.",
                }
            # Re-linking replaces the old UUID rather than accumulating: the previous
            # one must stop resolving, or a stale id keeps reaching this balance.
            previous = self._by_discord.get(uid)
            if previous and previous["uuid"] != normalized:
                self._by_uuid.pop(previous["uuid"], None)
            self._by_discord[uid] = {
                "uuid": normalized,
                "name": str(name or ""),
                "linked_at": time.time(),
            }
            self._by_uuid[normalized] = uid
            self._save()
        return {"success": True, "uuid": normalized}

    async def unlink(self, user_id: int) -> bool:
        uid = int(user_id)
        async with self._lock:
            record = self._by_discord.pop(uid, None)
            if record is None:
                return False
            self._by_uuid.pop(record["uuid"], None)
            self._save()
        return True

    async def touch_name(self, uuid, name: str) -> None:
        """Refresh the cached Minecraft display name. Names change; UUIDs don't, so
        this is cosmetic and must never create or move a link."""
        normalized = normalize_uuid(uuid)
        if not normalized or not name:
            return
        async with self._lock:
            uid = self._by_uuid.get(normalized)
            if uid is None:
                return
            record = self._by_discord.get(uid)
            if record is None or record.get("name") == name:
                return
            record["name"] = str(name)
            self._save()
