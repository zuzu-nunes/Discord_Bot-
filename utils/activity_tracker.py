"""Activity earning tracker — detects what game members are playing
via Discord Rich Presence and pays Bucks for tracked playtime.

Pure logic + JSON persistence. The cog (``cogs/activity_earning.py``)
owns the Discord side (presence events, balance writes, audit logging).

Daily cap resets at **UTC midnight** (calendar day, not rolling 24h).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

ACTIVITY_DATA_FILE = "data/activity_sessions.json"
SCHEMA_VERSION = 1

# Canonical key → (display name, list of name aliases lowercased).
# Aliases match the raw activity.name string Discord sends, so include
# common spellings/launcher variants here.
TRACKED_GAMES: dict[str, dict] = {
    "overwatch": {
        "display": "Overwatch",
        "aliases": ["overwatch", "overwatch 2"],
    },
    "fortnite": {
        "display": "Fortnite",
        "aliases": ["fortnite"],
    },
    "arc_raiders": {
        "display": "ARC Raiders",
        "aliases": ["arc raiders", "arcraiders"],
    },
    "marvel_rivals": {
        "display": "Marvel Rivals",
        "aliases": ["marvel rivals"],
    },
    "minecraft": {
        "display": "Minecraft",
        "aliases": ["minecraft", "minecraft launcher", "minecraft: java edition", "minecraft for windows"],
    },
    "europa_universalis": {
        "display": "Europa Universalis",
        "aliases": ["europa universalis iv", "europa universalis v", "europa universalis", "eu4", "eu5"],
    },
    "civilization": {
        "display": "Civilization",
        "aliases": [
            "sid meier's civilization vi", "sid meier's civilization v",
            "sid meier's civilization vii", "civilization vi", "civilization v",
            "civilization vii", "civilization", "civ vi", "civ v", "civ vii",
        ],
    },
    "aimlabs": {
        "display": "Aim Lab",
        "aliases": ["aim lab", "aimlabs", "aim lab tournament"],
    },
}


def match_game(activity_name: str | None) -> str | None:
    """Resolve a Rich Presence activity name to a canonical game key.

    Returns the canonical key (e.g. ``"overwatch"``) or ``None`` if the
    activity name doesn't match the allowlist.
    """
    if not activity_name:
        return None
    name_lower = activity_name.strip().lower()
    if not name_lower:
        return None
    for key, cfg in TRACKED_GAMES.items():
        for alias in cfg["aliases"]:
            if name_lower == alias.lower():
                return key
    return None


def display_name(game_key: str) -> str:
    cfg = TRACKED_GAMES.get(game_key)
    return cfg["display"] if cfg else game_key


def utc_today_str(now: float | None = None) -> str:
    """Return the current UTC calendar date as ``YYYY-MM-DD``."""
    ts = now if now is not None else time.time()
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


@dataclass
class ActiveSession:
    """A user is currently playing a tracked game."""
    user_id: int
    guild_id: int
    game_key: str
    started_at: float        # unix seconds — when we observed the activity
    last_paid_at: float      # unix seconds — last tick payout (or session start)


@dataclass
class DailyTotals:
    """Per-user daily earnings — resets at UTC midnight."""
    date: str
    earned: int = 0
    by_game: dict[str, int] = field(default_factory=dict)


@dataclass
class LifetimeStats:
    """Cumulative per-game stats per user."""
    seconds: int = 0
    bucks: int = 0


class ActivityTracker:
    """In-memory + JSON-persisted state for the activity earning system."""

    def __init__(self, data_file: str = ACTIVITY_DATA_FILE):
        self.data_file = data_file
        self._lock = asyncio.Lock()
        self.active: dict[int, ActiveSession] = {}
        # user_id → DailyTotals
        self.daily: dict[int, DailyTotals] = {}
        # user_id → game_key → LifetimeStats
        self.lifetime: dict[int, dict[str, LifetimeStats]] = {}
        self._load()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load(self) -> None:
        if not os.path.exists(self.data_file):
            return
        try:
            with open(self.data_file, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Failed to load %s: %s — starting fresh", self.data_file, exc)
            return

        data = raw.get("data", raw) if isinstance(raw, dict) else {}

        for uid_str, sess in (data.get("active") or {}).items():
            try:
                uid = int(uid_str)
                self.active[uid] = ActiveSession(
                    user_id=uid,
                    guild_id=int(sess["guild_id"]),
                    game_key=str(sess["game_key"]),
                    started_at=float(sess["started_at"]),
                    last_paid_at=float(sess["last_paid_at"]),
                )
            except (KeyError, TypeError, ValueError):
                continue

        for uid_str, totals in (data.get("daily") or {}).items():
            try:
                uid = int(uid_str)
                self.daily[uid] = DailyTotals(
                    date=str(totals.get("date", "")),
                    earned=int(totals.get("earned", 0)),
                    by_game={k: int(v) for k, v in (totals.get("by_game") or {}).items()},
                )
            except (TypeError, ValueError):
                continue

        for uid_str, games in (data.get("lifetime") or {}).items():
            try:
                uid = int(uid_str)
            except (TypeError, ValueError):
                continue
            user_stats: dict[str, LifetimeStats] = {}
            for game_key, stats in (games or {}).items():
                try:
                    user_stats[str(game_key)] = LifetimeStats(
                        seconds=int(stats.get("seconds", 0)),
                        bucks=int(stats.get("bucks", 0)),
                    )
                except (TypeError, ValueError):
                    continue
            self.lifetime[uid] = user_stats

    def _serialize(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "data": {
                "active": {str(uid): asdict(s) for uid, s in self.active.items()},
                "daily": {str(uid): asdict(d) for uid, d in self.daily.items()},
                "lifetime": {
                    str(uid): {gk: asdict(ls) for gk, ls in games.items()}
                    for uid, games in self.lifetime.items()
                },
            },
        }

    def _save_sync(self) -> None:
        target_dir = os.path.dirname(self.data_file) or "."
        os.makedirs(target_dir, exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", dir=target_dir, suffix=".tmp", delete=False, encoding="utf-8"
            ) as tmp:
                temp_path = tmp.name
                json.dump(self._serialize(), tmp, indent=2, sort_keys=True)
            os.replace(temp_path, self.data_file)
        except Exception:
            logger.exception("Failed to save activity data to %s", self.data_file)
            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
            raise

    async def save(self) -> None:
        await asyncio.to_thread(self._save_sync)

    # ------------------------------------------------------------------
    # Daily totals
    # ------------------------------------------------------------------

    def _ensure_today(self, user_id: int, *, now: float | None = None) -> DailyTotals:
        """Return today's DailyTotals for this user, resetting if the date rolled over."""
        today = utc_today_str(now)
        totals = self.daily.get(user_id)
        if totals is None or totals.date != today:
            totals = DailyTotals(date=today)
            self.daily[user_id] = totals
        return totals

    def remaining_today(self, user_id: int, daily_cap: int, *, now: float | None = None) -> int:
        totals = self._ensure_today(user_id, now=now)
        return max(0, int(daily_cap) - int(totals.earned))

    def get_daily(self, user_id: int, *, now: float | None = None) -> DailyTotals:
        return self._ensure_today(user_id, now=now)

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    def start_session(
        self,
        *,
        user_id: int,
        guild_id: int,
        game_key: str,
        now: float | None = None,
    ) -> ActiveSession:
        ts = now if now is not None else time.time()
        session = ActiveSession(
            user_id=int(user_id),
            guild_id=int(guild_id),
            game_key=str(game_key),
            started_at=ts,
            last_paid_at=ts,
        )
        self.active[int(user_id)] = session
        return session

    def end_session(self, user_id: int) -> ActiveSession | None:
        return self.active.pop(int(user_id), None)

    def get_session(self, user_id: int) -> ActiveSession | None:
        return self.active.get(int(user_id))

    # ------------------------------------------------------------------
    # Payout math (pure)
    # ------------------------------------------------------------------

    @staticmethod
    def compute_pro_rata(
        elapsed_seconds: float,
        *,
        payout_per_tick: int,
        tick_minutes: int,
        voice_multiplier: float,
        in_voice: bool,
    ) -> int:
        """Bucks owed for a partial tick of ``elapsed_seconds``.

        Rounded down to whole Bucks. ``elapsed_seconds`` of 0 or less yields 0.
        """
        if elapsed_seconds <= 0:
            return 0
        tick_seconds = max(1, int(tick_minutes) * 60)
        rate_per_second = float(payout_per_tick) / float(tick_seconds)
        mult = float(voice_multiplier) if in_voice else 1.0
        return int(elapsed_seconds * rate_per_second * mult)

    def apply_payout(
        self,
        *,
        user_id: int,
        game_key: str,
        gross_bucks: int,
        elapsed_seconds: float,
        daily_cap: int,
        now: float | None = None,
    ) -> int:
        """Clamp ``gross_bucks`` against today's cap and update totals.

        Returns the actual Bucks paid (0 if already at cap or gross was 0).
        Caller is responsible for crediting the user's wallet and writing
        the audit log entry — this only mutates tracker state.
        """
        if gross_bucks <= 0:
            return 0
        totals = self._ensure_today(user_id, now=now)
        remaining = max(0, int(daily_cap) - int(totals.earned))
        paid = min(int(gross_bucks), remaining)
        if paid <= 0:
            return 0

        totals.earned += paid
        totals.by_game[game_key] = totals.by_game.get(game_key, 0) + paid

        user_lifetime = self.lifetime.setdefault(int(user_id), {})
        stats = user_lifetime.setdefault(game_key, LifetimeStats())
        stats.seconds += max(0, int(elapsed_seconds))
        stats.bucks += paid
        return paid

    # ------------------------------------------------------------------
    # Stats accessors
    # ------------------------------------------------------------------

    def get_lifetime(self, user_id: int) -> dict[str, LifetimeStats]:
        return dict(self.lifetime.get(int(user_id), {}))

    def all_lifetime(self) -> dict[int, dict[str, LifetimeStats]]:
        return self.lifetime
