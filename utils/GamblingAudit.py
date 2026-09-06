import asyncio
import collections
import json
import logging
import os
import tempfile
import time
import uuid
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

CURRENT_SCHEMA_VERSION = 1

# Migration functions keyed by source version.  Each function receives the data
# object and returns the migrated data for the next version.
# Example for future use:
#   0: _migrate_v0_to_v1,
_MIGRATIONS: dict[int, callable] = {}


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


GAMBLING_AUDIT_FILE = "data/server_gambling_log.json"
GAMBLING_LOG_RETENTION_DAYS = 31  # Reduced from 60; stats are only shown for the last month
RAPID_GAMBLING_WINDOW_SECONDS = 3600
RAPID_GAMBLING_THRESHOLD = 50
_PURGE_INTERVAL_SECONDS = 3600  # Purge expired entries at most once per hour


def _write_json_file(file_path: str, data) -> None:
    """Atomic synchronous JSON write — runs in a thread pool via asyncio.to_thread."""
    target_dir = os.path.dirname(os.path.abspath(file_path))
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=target_dir, suffix=".tmp", delete=False, encoding="utf-8"
        ) as tmp:
            temp_path = tmp.name
            json.dump(data, tmp, indent=2, sort_keys=True)
        os.replace(temp_path, file_path)
    except Exception:
        logger.exception("Failed to write audit file %s", file_path)
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        raise


class GamblingAudit:
    """Persists gambling outcomes for later auditing and light-rate tracking."""

    def __init__(
        self,
        data_file: str = GAMBLING_AUDIT_FILE,
        retention_days: int = GAMBLING_LOG_RETENTION_DAYS,
    ):
        self.data_file = data_file
        self.retention_days = max(1, int(retention_days))
        self._lock = asyncio.Lock()
        self._last_purge_time: float = 0.0
        self._data = self._load_data()
        # Build O(1) audit_id lookup index from loaded data.
        self._index: dict[str, dict] = {
            e["audit_id"]: e for e in self._data if "audit_id" in e
        }
        # Per-user deque of unix timestamps for fast recent-transaction counting.
        self._recent_timestamps: dict[int, collections.deque] = {}
        self._build_recent_timestamps()

    def _build_recent_timestamps(self) -> None:
        """Populate _recent_timestamps from loaded _data."""
        self._recent_timestamps.clear()
        for entry in self._data:
            uid = int(entry.get("user_id", 0))
            ts = float(entry.get("timestamp_unix", 0.0))
            if uid not in self._recent_timestamps:
                self._recent_timestamps[uid] = collections.deque()
            self._recent_timestamps[uid].append(ts)

    def _load_data(self) -> list[dict]:
        backup_file = self.data_file + ".bak"
        data = self._try_load_json(self.data_file)
        if data is None:
            # Primary file missing or corrupt — attempt backup recovery.
            logger.warning(
                "Primary audit file %s unreadable; trying backup %s",
                self.data_file,
                backup_file,
            )
            data = self._try_load_json(backup_file)
            if data is None:
                logger.warning(
                    "Backup audit file %s also unreadable; starting with empty audit log",
                    backup_file,
                )
                return []

        # Successful load — save a known-good backup.
        try:
            _write_json_file(backup_file, _wrap_versioned(data))
        except Exception:
            logger.warning("Could not write backup file %s", backup_file, exc_info=True)

        return data

    @staticmethod
    def _try_load_json(path: str) -> list[dict] | None:
        """Try to load and validate a JSON audit file. Returns None on failure."""
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except (json.JSONDecodeError, FileNotFoundError, OSError):
            return None
        data = _unwrap_versioned(raw)
        if not isinstance(data, list):
            return None
        return [entry for entry in data if isinstance(entry, dict)]

    async def _save_data(self) -> None:
        """Write current data to disk in a thread pool, keeping the event loop responsive."""
        snapshot = list(self._data)
        await asyncio.to_thread(_write_json_file, self.data_file, _wrap_versioned(snapshot))

    async def clear_all(self) -> dict:
        """Nuclear wipe of the audit log. Called by the !reseteconomy command.

        Clears the in-memory data, the audit_id index, and the per-user
        recent-timestamps cache, then saves an empty file. Idempotent.

        Returns a summary dict:
            entries_cleared: int — number of audit rows that existed before the wipe
        """
        async with self._lock:
            entries_cleared = len(self._data)
            self._data = []
            self._index = {}
            self._recent_timestamps.clear()
            await self._save_data()
            return {"entries_cleared": entries_cleared}

    def _purge_expired_entries(self, now: float) -> bool:
        cutoff = now - (self.retention_days * 86400)
        original_count = len(self._data)
        self._data = [
            entry
            for entry in self._data
            if float(entry.get("timestamp_unix", 0.0)) >= cutoff
        ]
        if len(self._data) != original_count:
            # Rebuild the lookup index to drop references to removed entries.
            self._index = {e["audit_id"]: e for e in self._data if "audit_id" in e}
            # Rebuild per-user timestamp index to match.
            self._build_recent_timestamps()
            return True
        return False

    async def _maybe_purge(self, now: float) -> None:
        """Purge expired entries at most once per hour; saves if any were removed."""
        if now - self._last_purge_time < _PURGE_INTERVAL_SECONDS:
            return
        self._last_purge_time = now
        if self._purge_expired_entries(now):
            await self._save_data()

    @staticmethod
    def _build_audit_id() -> str:
        return uuid.uuid4().hex[:8].upper()

    def _find_entry(self, audit_id: str) -> dict | None:
        """O(1) lookup by audit_id using the in-memory index."""
        return self._index.get(str(audit_id).strip().upper())

    async def record_result(
        self,
        *,
        user_id: int,
        username: str | None,
        display_name: str | None = None,
        global_name: str | None = None,
        nickname: str | None = None,
        game: str,  # game_key: canonical game identifier from KNOWN_GAMES
        amount_delta: int,
        balance_before: int,
        balance_after: int,
        outcome: str,
    ) -> dict:
        async with self._lock:
            now = time.time()
            await self._maybe_purge(now)

            timestamp = datetime.fromtimestamp(now, tz=timezone.utc).isoformat()
            audit_id = self._build_audit_id()
            entry = {
                "audit_id": audit_id,
                "timestamp": timestamp,
                "timestamp_unix": now,
                "user_id": int(user_id),
                "username": username,
                "display_name": display_name,
                "global_name": global_name,
                "nickname": nickname,
                "game": str(game),
                "outcome": str(outcome),
                "amount_delta": int(amount_delta),
                "balance_before": int(balance_before),
                "balance_after": int(balance_after),
                "invalidated": False,
                "refund_in_progress": False,
            }
            self._data.append(entry)
            self._index[audit_id] = entry

            # Update per-user timestamp index.
            target_uid = int(user_id)
            if target_uid not in self._recent_timestamps:
                self._recent_timestamps[target_uid] = collections.deque()
            self._recent_timestamps[target_uid].append(now)

            # Count recent transactions from the per-user deque (much smaller than full log).
            window_start = now - RAPID_GAMBLING_WINDOW_SECONDS
            user_deque = self._recent_timestamps[target_uid]
            # Trim expired entries from the left of the deque.
            while user_deque and user_deque[0] < window_start:
                user_deque.popleft()
            recent_count = len(user_deque)

            await self._save_data()
            return {
                "audit_id": audit_id,
                "timestamp": timestamp,
                "recent_count": recent_count,
                "show_warning": recent_count > RAPID_GAMBLING_THRESHOLD,
            }

    async def get_entry_by_audit_id(self, audit_id: str) -> dict | None:
        async with self._lock:
            await self._maybe_purge(time.time())
            entry = self._find_entry(audit_id)
            return dict(entry) if entry is not None else None

    async def claim_refund_target(self, audit_id: str, admin_user_id: int) -> dict:
        """Atomically claim an audit row for refund so duplicate refunds cannot race."""
        async with self._lock:
            now = time.time()
            await self._maybe_purge(now)

            entry = self._find_entry(audit_id)
            if entry is None:
                return {"success": False, "reason": "not_found"}

            if bool(entry.get("invalidated", False)):
                return {
                    "success": False,
                    "reason": "already_invalidated",
                    "refund_audit_id": entry.get("refunded_by_audit_id"),
                }

            if bool(entry.get("refund_in_progress", False)):
                return {
                    "success": False,
                    "reason": "refund_in_progress",
                    "claimed_by_user_id": entry.get("refund_claimed_by_user_id"),
                }

            entry["refund_in_progress"] = True
            entry["refund_claimed_by_user_id"] = int(admin_user_id)
            entry["refund_claimed_at_unix"] = now
            await self._save_data()
            return {"success": True, "entry": dict(entry)}

    async def release_refund_claim(self, audit_id: str, admin_user_id: int | None = None) -> dict:
        """Release a temporary refund claim when reversal could not be completed."""
        async with self._lock:
            entry = self._find_entry(audit_id)
            if entry is None:
                return {"success": False, "reason": "not_found"}

            if not bool(entry.get("refund_in_progress", False)):
                return {"success": True, "released": False}

            claimed_by = entry.get("refund_claimed_by_user_id")
            if admin_user_id is not None and claimed_by is not None and int(claimed_by) != int(admin_user_id):
                return {"success": False, "reason": "claimed_by_other"}

            entry["refund_in_progress"] = False
            entry.pop("refund_claimed_by_user_id", None)
            entry.pop("refund_claimed_at_unix", None)
            await self._save_data()
            return {"success": True, "released": True}

    async def finalize_refund_invalidation(
        self,
        audit_id: str,
        *,
        admin_user_id: int,
        refund_audit_id: str,
        reason: str | None = None,
    ) -> dict:
        async with self._lock:
            now = time.time()
            entry = self._find_entry(audit_id)
            if entry is None:
                return {"success": False, "reason": "not_found"}

            if bool(entry.get("invalidated", False)):
                return {
                    "success": False,
                    "reason": "already_invalidated",
                    "refund_audit_id": entry.get("refunded_by_audit_id"),
                }

            if not bool(entry.get("refund_in_progress", False)):
                return {"success": False, "reason": "not_claimed"}

            claimed_by = entry.get("refund_claimed_by_user_id")
            if claimed_by is not None and int(claimed_by) != int(admin_user_id):
                return {"success": False, "reason": "claimed_by_other"}

            entry["refund_in_progress"] = False
            entry.pop("refund_claimed_by_user_id", None)
            entry.pop("refund_claimed_at_unix", None)
            entry["invalidated"] = True
            entry["outcome"] = "invalidated"
            entry["invalidated_by_user_id"] = int(admin_user_id)
            entry["invalidated_at_unix"] = now
            entry["invalidated_at"] = datetime.fromtimestamp(now, tz=timezone.utc).isoformat()
            entry["refunded_by_audit_id"] = str(refund_audit_id).strip().upper()
            if reason:
                entry["refund_reason"] = str(reason)

            await self._save_data()
            return {"success": True, "entry": dict(entry)}

    async def get_recent_transaction_count(self, user_id: int, window_seconds: int = RAPID_GAMBLING_WINDOW_SECONDS) -> int:
        """Return this user's transaction count in the rolling window."""
        async with self._lock:
            now = time.time()
            await self._maybe_purge(now)

            window_start = now - max(1, int(window_seconds))
            target_uid = int(user_id)
            user_deque = self._recent_timestamps.get(target_uid)
            if not user_deque:
                return 0
            # Trim expired entries from the left of the deque.
            while user_deque and user_deque[0] < window_start:
                user_deque.popleft()
            return len(user_deque)

    async def get_recent_entries(
        self,
        *,
        limit: int = 10,
        user_id: int | None = None,
        game_filter: str | None = None,
        outcome_filter: str | None = None,
        status_filter: str | None = None,
    ) -> list[dict]:
        """Return newest audit entries, optionally filtered by user/game/outcome/status."""
        async with self._lock:
            await self._maybe_purge(time.time())

            normalized_limit = max(1, min(int(limit), 200))
            filtered_entries = self._data

            if user_id is not None:
                filtered_entries = [
                    entry for entry in filtered_entries
                    if int(entry.get("user_id", 0)) == int(user_id)
                ]

            if game_filter is not None:
                game_lower = game_filter.lower()
                filtered_entries = [
                    entry for entry in filtered_entries
                    if str(entry.get("game", "")).lower() == game_lower
                ]

            if outcome_filter is not None:
                outcome_lower = outcome_filter.lower()
                filtered_entries = [
                    entry for entry in filtered_entries
                    if str(entry.get("outcome", "")).lower() == outcome_lower
                    or str(entry.get("outcome", "")).lower().startswith(outcome_lower + "_")
                ]

            if status_filter is not None:
                status_lower = status_filter.lower()
                if status_lower == "active":
                    filtered_entries = [
                        entry for entry in filtered_entries
                        if not bool(entry.get("invalidated", False))
                    ]
                elif status_lower == "invalidated":
                    filtered_entries = [
                        entry for entry in filtered_entries
                        if bool(entry.get("invalidated", False))
                    ]
                # "all" intentionally applies no additional filtering.

            # Data is append-only, so reverse iteration yields newest first.
            newest_first = list(reversed(filtered_entries))
            return newest_first[:normalized_limit]

    async def get_entries_since(self, since_unix: float, user_id: int | None = None) -> list[dict]:
        """Return all retained audit entries since the given unix timestamp."""
        async with self._lock:
            await self._maybe_purge(time.time())

            min_since = float(since_unix)
            entries = [entry for entry in self._data if float(entry.get("timestamp_unix", 0.0)) >= min_since]
            if user_id is not None:
                entries = [entry for entry in entries if int(entry.get("user_id", 0)) == int(user_id)]
            return [dict(entry) for entry in entries]

    # Game keys that are not gambling — exclude from house profit calculations.
    # Also filtered out of gamestats summaries (see cogs/leaderboard.py
    # _summarize_audit_entries) so they don't clutter the by-game breakdown.
    _NON_GAMBLING_KEYS = frozenset({
        "bank_deposit", "bank_withdrawal", "shop",
        "vice",  # casino bar/dealer drink & drug purchases (a spend, not a wager)
        "fire_alarm",  # activity fire-alarm pull-station fine (a penalty, not a wager)
        "roadkill",  # activity: hit by an NPC car on the strip (a penalty, not a wager)
        "bathroom_toss",  # activity paper-towel toss first-shot reward (a gag, not a wager)
        "strip_tip",  # activity strip-club crowd tip for a hot show (a payout, not a wager)
        "strip_tip_room",  # activity private-room tip: a spectator pays a performer (a transfer, not a wager)
        "admin_givebucks", "admin_setbucks", "admin_refund",
        "tip", "lottery_donate",
        "pet_shop",
        "voice_time",
        "daily_challenge_bonus",
        "combo_bonus",
        "economy_reset",
        "gift",
        "wordle",
        "activity_earn",
        # Daily puzzle / arcade rewards (no stake) — house-funded like wordle.
        "solitaire",
        "puzzle2048",
        "crossy",
        "aimtrainer",
        "fortnitequiz",
        "owquiz",      # no-stake reward quiz (same pattern as fortnitequiz)
        "pets",        # PvE battle — reward only, no stake deducted
        # Minecraft economy bridge: money crossing between a Minecraft server's
        # bank and this one. Real money, but never a wager -- counting it as house
        # profit would make !house track the Minecraft economy's net flow.
        "minecraft",
    })

    async def get_house_profit(self, since_unix: float = 0) -> dict:
        """Aggregate house profit from all active (non-invalidated) entries.

        Non-gambling entries (bank transactions, shop purchases) are excluded.

        Returns dict with:
            house_profit: int — net house earnings (positive = house won)
            house_collected: int — total house winnings (from games where house profited)
            house_dispersed: int — total house payouts (from games where players profited)
            total_transactions: int
            by_game: dict[str, dict] — per-game {collected, dispersed, net}
            by_user: dict[int, dict] — per-user breakdown with user_id, display_name, delta
        """
        async with self._lock:
            await self._maybe_purge(time.time())

            house_profit = 0
            house_collected = 0
            house_dispersed = 0
            by_game: dict[str, dict] = {}
            by_user: dict[int, dict] = {}
            total = 0

            for entry in self._data:
                if entry.get("invalidated"):
                    continue
                if since_unix and float(entry.get("timestamp_unix", 0.0)) < since_unix:
                    continue
                game = entry.get("game", "unknown")
                if game in self._NON_GAMBLING_KEYS:
                    continue
                if entry.get("outcome") == "wager_placed":
                    continue  # Paired with resolution entry; skip to avoid double-counting
                delta = int(entry.get("amount_delta", 0))
                uid = int(entry.get("user_id", 0))
                display = entry.get("display_name") or entry.get("username") or str(uid)

                house_delta = -delta  # house gains what players lose
                house_profit += house_delta
                if house_delta > 0:
                    house_collected += house_delta
                else:
                    house_dispersed += house_delta  # negative value
                if game not in by_game:
                    by_game[game] = {"collected": 0, "dispersed": 0, "net": 0}
                by_game[game]["net"] += house_delta
                if house_delta > 0:
                    by_game[game]["collected"] += house_delta
                else:
                    by_game[game]["dispersed"] += house_delta
                total += 1

                if uid not in by_user:
                    by_user[uid] = {"display_name": display, "delta": 0, "games": 0}
                by_user[uid]["delta"] += delta
                by_user[uid]["games"] += 1
                by_user[uid]["display_name"] = display  # keep latest name

            return {
                "house_profit": house_profit,
                "house_collected": house_collected,
                "house_dispersed": house_dispersed,
                "total_transactions": total,
                "by_game": by_game,
                "by_user": by_user,
            }
