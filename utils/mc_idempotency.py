# utils/mc_idempotency.py
# Idempotency records for the Open MCEconomic API. Maps a client-supplied key to
# the response it produced, so a repeated request returns the original answer
# instead of applying the operation twice.
#
# This is the single most important correctness guarantee the protocol asks of a
# server. A Minecraft server times out and retries; without this, a retried
# purchase is indistinguishable from a new one and the player is charged twice.
#
# Records are kept for MC_IDEMPOTENCY_RETENTION_HOURS (spec floor: 24) and purged
# lazily, matching the pattern in GamblingAudit/EconomyLedger.

import asyncio
import hashlib
import json
import logging
import os
import tempfile
import time

logger = logging.getLogger(__name__)

MC_IDEMPOTENCY_FILE = os.path.join("data", "mc_idempotency.json")

# Comfortably above the protocol's 24h floor: a Minecraft server can be down for a
# weekend, and a key that expires while its transaction is still being reconciled
# is exactly the case this store exists to cover.
RETENTION_HOURS = 72
RETENTION_SECONDS = RETENTION_HOURS * 3600

PURGE_INTERVAL_SECONDS = 3600


def body_fingerprint(payload: dict) -> str:
    """
    Stable hash of the parts of a request that make it *this* operation.

    Hashes the semantically meaningful fields rather than the raw bytes, because
    the protocol explicitly does not guarantee stable JSON key ordering across
    retries -- a raw-byte comparison would reject a client's own honest retry.
    """
    if not isinstance(payload, dict):
        return ""

    def party(value):
        if not isinstance(value, dict):
            return None
        return {
            "type": value.get("type"),
            "playerUuid": (value.get("playerUuid") or "").lower() or None,
            "id": value.get("id"),
        }

    fee = payload.get("fee") if isinstance(payload.get("fee"), dict) else {}
    material = {
        "type": payload.get("type"),
        "amount": payload.get("amount"),
        "currency": payload.get("currency"),
        "source": party(payload.get("source")),
        "destination": party(payload.get("destination")),
        "fee": fee.get("amount") if fee else None,
        # transactionId is what identifies a void's target, so it is material too.
        "transactionId": payload.get("transactionId"),
    }
    encoded = json.dumps(material, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class IdempotencyStore:
    """key -> {fingerprint, response, status, created_at}."""

    def __init__(self, data_file: str = MC_IDEMPOTENCY_FILE):
        self.data_file = data_file
        self._lock = asyncio.Lock()
        self._records: dict[str, dict] = self._load()
        self._last_purge = 0.0
        # Keys currently being processed, so a concurrent duplicate can be told to
        # retry rather than racing the first request into a double application.
        self._in_flight: set[str] = set()

    # ---------------------------------------------------------------- storage --

    def _load(self) -> dict:
        try:
            with open(self.data_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return {str(k): v for k, v in data.items() if isinstance(v, dict)}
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
                json.dump(self._records, tmp, indent=2)
            os.replace(tmp_path, self.data_file)
        except Exception:
            logger.exception("Failed to save idempotency records to %s", self.data_file)
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    def _purge(self, now: float) -> bool:
        cutoff = now - RETENTION_SECONDS
        stale = [k for k, rec in self._records.items()
                 if float(rec.get("created_at", 0.0)) < cutoff]
        for key in stale:
            self._records.pop(key, None)
        return bool(stale)

    # ------------------------------------------------------------------- API --

    async def lookup(self, key: str, fingerprint: str) -> dict:
        """
        Check a key before applying an operation.

        Returns one of:
          {"state": "new"}                       -- proceed, key reserved
          {"state": "replay", "response", "status"} -- return the stored response
          {"state": "conflict"}                  -- same key, different body
          {"state": "in_progress"}               -- first request still running
        """
        if not key:
            return {"state": "new"}
        async with self._lock:
            now = time.time()
            if now - self._last_purge > PURGE_INTERVAL_SECONDS:
                if self._purge(now):
                    self._save()
                self._last_purge = now

            record = self._records.get(key)
            if record is not None:
                if record.get("fingerprint") != fingerprint:
                    return {"state": "conflict"}
                return {
                    "state": "replay",
                    "response": record.get("response") or {},
                    "status": int(record.get("status", 200)),
                }
            if key in self._in_flight:
                return {"state": "in_progress"}
            self._in_flight.add(key)
            return {"state": "new"}

    async def peek(self, key: str) -> dict | None:
        """Look up a stored outcome by key alone, without reserving or comparing.

        This backs the protocol's recovery path: after a timeout the client asks
        "did this apply?" and has only the key. Comparing fingerprints there would
        reject the very question, and reserving the key would make a later genuine
        retry look like a concurrent duplicate.
        """
        if not key:
            return None
        async with self._lock:
            record = self._records.get(key)
            if record is None:
                return None
            return {
                "response": record.get("response") or {},
                "status": int(record.get("status", 200)),
            }

    async def store(self, key: str, fingerprint: str, response: dict, status: int = 200) -> None:
        """Record the outcome of an operation and release the in-flight reservation."""
        if not key:
            return
        async with self._lock:
            self._records[key] = {
                "fingerprint": fingerprint,
                "response": response,
                "status": int(status),
                "created_at": time.time(),
            }
            self._in_flight.discard(key)
            self._save()

    async def release(self, key: str) -> None:
        """Drop an in-flight reservation without storing a result.

        Used when a request fails in a way that should be retryable -- storing a
        transient failure would make it permanent for the life of the key.
        """
        if not key:
            return
        async with self._lock:
            self._in_flight.discard(key)

    def count(self) -> int:
        return len(self._records)
