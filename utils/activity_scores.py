"""Persistent best-lap-time store for the Discord Activity driving sim.

Keeps each user's best lap per track in a JSON file, mirroring the atomic-write /
versioned-envelope / asyncio.Lock pattern used by the other utility modules
(GameMgmt, GamblingAudit, ...). Owned by the ActivityAPI cog.
"""

import asyncio
import json
import logging
import os
import tempfile
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

CURRENT_SCHEMA_VERSION = 1
ACTIVITY_SCORES_FILE = "data/activity_scores.json"

# Tracks the driving sim knows about. Submissions for other tracks are rejected.
# Keep in sync with TRACKS in activity/src/games/driving/scene.ts.
KNOWN_TRACKS = frozenset({"oval", "circuit"})
# Sanity bounds on a submitted lap (ms): 1s .. 1h. Anything outside is ignored.
MIN_LAP_MS = 1_000
MAX_LAP_MS = 3_600_000


def _unwrap(raw):
    if isinstance(raw, dict) and "schema_version" in raw:
        return raw.get("data", {})
    return raw if isinstance(raw, dict) else {}


def _wrap(data):
    return {"schema_version": CURRENT_SCHEMA_VERSION, "data": data}


def _write_json(path: str, data) -> None:
    target_dir = os.path.dirname(os.path.abspath(path))
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=target_dir, suffix=".tmp", delete=False, encoding="utf-8"
        ) as tmp:
            tmp_path = tmp.name
            json.dump(data, tmp, indent=2, sort_keys=True)
        os.replace(tmp_path, path)
    except Exception:
        logger.exception("Failed to write activity scores to %s", path)
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


class ActivityScores:
    """Best lap time per (track, user). Lower is better."""

    def __init__(self, data_file: str = ACTIVITY_SCORES_FILE):
        self.data_file = data_file
        self._lock = asyncio.Lock()
        # { track: { user_id(str): {"best_ms": int, "username": str, "updated": iso} } }
        self._data: dict[str, dict[str, dict]] = self._load()

    def _load(self) -> dict:
        if not os.path.exists(self.data_file):
            return {}
        try:
            with open(self.data_file, "r", encoding="utf-8") as fh:
                return _unwrap(json.load(fh))
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Could not read %s: %s — starting empty", self.data_file, exc)
            return {}

    async def submit_lap(self, user_id: int, username: str, track: str, time_ms: int) -> dict:
        """Record a lap; keep it only if it beats the user's existing best.

        Returns ``{"accepted": bool, "improved": bool, "best_ms": int, "reason"?: str}``.
        """
        track = str(track).lower()
        if track not in KNOWN_TRACKS:
            return {"accepted": False, "improved": False, "best_ms": 0, "reason": "unknown_track"}
        try:
            time_ms = int(time_ms)
        except (TypeError, ValueError):
            return {"accepted": False, "improved": False, "best_ms": 0, "reason": "bad_time"}
        if not (MIN_LAP_MS <= time_ms <= MAX_LAP_MS):
            return {"accepted": False, "improved": False, "best_ms": 0, "reason": "out_of_range"}

        async with self._lock:
            board = self._data.setdefault(track, {})
            uid = str(user_id)
            prev = board.get(uid, {}).get("best_ms")
            improved = prev is None or time_ms < prev
            if improved:
                board[uid] = {
                    "best_ms": time_ms,
                    "username": username or f"user{uid}",
                    "updated": datetime.fromtimestamp(time.time(), tz=timezone.utc).isoformat(),
                }
                await asyncio.to_thread(_write_json, self.data_file, _wrap(self._data))
            return {
                "accepted": True,
                "improved": improved,
                "best_ms": board[uid]["best_ms"],
            }

    def get_leaderboard(self, track: str, limit: int = 10) -> list[dict]:
        """Return the fastest laps for a track, ascending. Read-only (no lock)."""
        track = str(track).lower()
        board = self._data.get(track, {})
        rows = [
            {"user_id": int(uid), "username": rec.get("username", f"user{uid}"), "best_ms": rec["best_ms"]}
            for uid, rec in board.items()
            if isinstance(rec, dict) and "best_ms" in rec
        ]
        rows.sort(key=lambda r: r["best_ms"])
        return rows[: max(1, min(int(limit), 100))]

    # ── generic score tracks (solitaire moves, crossy distance, ...) ──────
    # Same per-(track, user) storage, but for arbitrary metrics: callers name
    # their own track (validated by prefix, not the driving KNOWN_TRACKS) and
    # choose the direction ("lower" keeps the smallest value, "higher" the
    # largest). Stored under the same "best_ms" field for storage compat.
    SCORE_TRACK_PREFIXES = ("solitaire-", "crossy", "aimtrainer")

    async def submit_score(self, user_id: int, username: str, track: str,
                           value: int, *, direction: str = "lower") -> dict:
        track = str(track).lower()
        if not track.startswith(self.SCORE_TRACK_PREFIXES):
            return {"accepted": False, "improved": False, "best": 0, "reason": "unknown_track"}
        try:
            value = int(value)
        except (TypeError, ValueError):
            return {"accepted": False, "improved": False, "best": 0, "reason": "bad_value"}
        if not (0 <= value <= 10_000_000):
            return {"accepted": False, "improved": False, "best": 0, "reason": "out_of_range"}

        async with self._lock:
            board = self._data.setdefault(track, {})
            uid = str(user_id)
            prev = board.get(uid, {}).get("best_ms")
            improved = prev is None or (value > prev if direction == "higher" else value < prev)
            if improved:
                board[uid] = {
                    "best_ms": value,
                    "username": username or f"user{uid}",
                    "updated": datetime.fromtimestamp(time.time(), tz=timezone.utc).isoformat(),
                }
                await asyncio.to_thread(_write_json, self.data_file, _wrap(self._data))
            return {"accepted": True, "improved": improved, "best": board[uid]["best_ms"]}

    def get_score_leaderboard(self, track: str, limit: int = 10, *,
                              direction: str = "lower") -> list[dict]:
        """Leaderboard for a generic score track, best-first."""
        track = str(track).lower()
        board = self._data.get(track, {})
        rows = [
            {"user_id": int(uid), "username": rec.get("username", f"user{uid}"),
             "best": rec["best_ms"]}
            for uid, rec in board.items()
            if isinstance(rec, dict) and "best_ms" in rec
        ]
        rows.sort(key=lambda r: r["best"], reverse=(direction == "higher"))
        return rows[: max(1, min(int(limit), 100))]
