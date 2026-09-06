import asyncio
import json
import logging
import os
import tempfile
import time
import uuid
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

ENFORCEMENT_AUDIT_FILE = "data/enforcement_log.json"
ENFORCEMENT_LOG_RETENTION_DAYS = 31

CURRENT_SCHEMA_VERSION = 1
_PURGE_INTERVAL_SECONDS = 3600


def _unwrap_versioned(raw):
    if isinstance(raw, dict) and "schema_version" in raw:
        return raw["data"]
    return raw


def _wrap_versioned(data):
    return {"schema_version": CURRENT_SCHEMA_VERSION, "data": data}


def _write_json_file(file_path: str, data) -> None:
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
        logger.exception("Failed to write enforcement audit file %s", file_path)
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        raise


class EnforcementAudit:
    """Persists enforcement actions for auditing."""

    def __init__(
        self,
        data_file: str = ENFORCEMENT_AUDIT_FILE,
        retention_days: int = ENFORCEMENT_LOG_RETENTION_DAYS,
    ):
        self.data_file = data_file
        self.retention_days = max(1, int(retention_days))
        self._lock = asyncio.Lock()
        self._last_purge_time: float = 0.0
        self._data = self._load_data()
        self._index: dict[str, dict] = {
            e["audit_id"]: e for e in self._data if "audit_id" in e
        }

    def _load_data(self) -> list[dict]:
        backup_file = self.data_file + ".bak"
        data = self._try_load_json(self.data_file)
        if data is None:
            logger.warning(
                "Primary enforcement audit file %s unreadable; trying backup %s",
                self.data_file, backup_file,
            )
            data = self._try_load_json(backup_file)
            if data is None:
                logger.warning(
                    "Backup enforcement audit file %s also unreadable; starting empty",
                    backup_file,
                )
                return []

        # Successful load — save a known-good backup.
        try:
            _write_json_file(backup_file, _wrap_versioned(data))
        except Exception:
            logger.warning("Could not write enforcement backup file %s", backup_file, exc_info=True)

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
        snapshot = list(self._data)
        await asyncio.to_thread(_write_json_file, self.data_file, _wrap_versioned(snapshot))

    def _purge_expired_entries(self, now: float) -> bool:
        cutoff = now - (self.retention_days * 86400)
        original_count = len(self._data)
        self._data = [
            entry for entry in self._data
            if float(entry.get("timestamp_unix", 0.0)) >= cutoff
        ]
        if len(self._data) != original_count:
            self._index = {e["audit_id"]: e for e in self._data if "audit_id" in e}
            return True
        return False

    async def _maybe_purge(self, now: float) -> None:
        if now - self._last_purge_time < _PURGE_INTERVAL_SECONDS:
            return
        self._last_purge_time = now
        if self._purge_expired_entries(now):
            await self._save_data()

    @staticmethod
    def _build_audit_id() -> str:
        return f"EF-{uuid.uuid4().hex[:6].upper()}"

    async def record_action(
        self,
        *,
        enforcement_type: str,
        target_user_id: int,
        target_username: str | None = None,
        applied_by_user_id: int | None = None,
        guild_id: int | None = None,
        details: str = "",
        social_score_penalty: int = 0,
        social_score_before: int = 0,
        social_score_after: int = 0,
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
                "enforcement_type": str(enforcement_type),
                "target_user_id": int(target_user_id),
                "target_username": target_username,
                "applied_by_user_id": int(applied_by_user_id) if applied_by_user_id else None,
                "guild_id": int(guild_id) if guild_id else None,
                "details": str(details),
                "social_score_penalty": int(social_score_penalty),
                "social_score_before": int(social_score_before),
                "social_score_after": int(social_score_after),
            }
            self._data.append(entry)
            self._index[audit_id] = entry

            await self._save_data()
            return {"audit_id": audit_id, "timestamp": timestamp}

    async def get_entry_by_id(self, audit_id: str) -> dict | None:
        async with self._lock:
            entry = self._index.get(str(audit_id).strip().upper())
            return dict(entry) if entry is not None else None

    async def get_recent_entries(
        self,
        *,
        limit: int = 10,
        user_id: int | None = None,
        type_filter: str | None = None,
    ) -> list[dict]:
        async with self._lock:
            await self._maybe_purge(time.time())

            normalized_limit = max(1, min(int(limit), 200))
            filtered = self._data

            if user_id is not None:
                filtered = [
                    e for e in filtered
                    if int(e.get("target_user_id", 0)) == int(user_id)
                ]

            if type_filter is not None:
                type_lower = type_filter.lower()
                filtered = [
                    e for e in filtered
                    if str(e.get("enforcement_type", "")).lower() == type_lower
                ]

            newest_first = list(reversed(filtered))
            return newest_first[:normalized_limit]
