# utils/freedom250.py
# JSON-backed store + shared constants for the freedom250 July 4th group drinking
# challenge cog. The data boundary for the feature: the freedom250 cog reads/writes
# all challenge state through one FreedomStore instance. Mirrors the atomic-write +
# asyncio.Lock convention used by the other utils/ stores (see utils/steam_links.py).
#
# The running group total is ALWAYS computed by summing the submissions list — it is
# never cached as a bare int, so an undo (or a corrupt cached counter) can never drift
# from the source of truth.

import asyncio
import json
import logging
import os
import tempfile
import time
from datetime import datetime
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

FREEDOM250_FILE = os.path.join("data", "freedom250.json")

# ---------------------------------------------------------------------------
# Challenge parameters
# ---------------------------------------------------------------------------
GOAL = 250                       # beers to drink as a group
QUARTER = 25                     # every N beers (non-milestone) → a small hype ping
ET = ZoneInfo("America/New_York")
DEADLINE = datetime(2026, 7, 5, 23, 59, 59, tzinfo=ET)   # end of Sunday, July 5 2026 ET
DEADLINE_TS = DEADLINE.timestamp()


# Ordered ascending. `countdown_seconds` (proof-required milestones) opens a proof
# window; proof_required milestones track who posts proof and name delinquents.
MILESTONES = [
    {
        "key": "m50", "threshold": 50, "emoji": "🎇",
        "title": "SHOTGUN CHECKPOINT", "proof_required": False, "is_victory": False,
        "countdown_seconds": 0,
        "text": "**EVERYONE SHOTGUNS A BEER. RIGHT NOW.** Punch a hole, crack the top, "
                "and chug for your country. No stragglers. 🦅",
    },
    {
        "key": "m100", "threshold": 100, "emoji": "📸",
        "title": "PROOF OF PATRIOTISM", "proof_required": True, "is_victory": False,
        "countdown_seconds": 3600,
        "text": "Post a **PHOTO of your current drink within 1 HOUR** or face PUNISHMENT. "
                "Not drinking IS the punishment. Use `!proof` or drop a pic in here. 🇺🇸",
    },
    {
        "key": "m150", "threshold": 150, "emoji": "🚿",
        "title": "BEER SHOWER", "proof_required": True, "is_victory": False,
        "countdown_seconds": 3600,
        "text": "**BEER SHOWER TIME.** Crack one over your own head for the republic and "
                "post the proof within the hour. `!proof` or a pic. 🚿🦅",
    },
    {
        "key": "m200", "threshold": 200, "emoji": "🎥",
        "title": "NAUGHTY DECLARATION", "proof_required": True, "is_victory": False,
        "countdown_seconds": 3600,
        "text": "Record a **VIDEO of yourself saying something naughty** and post it within "
                "the hour. The Founding Fathers were freaks too. `!proof` or drop the clip. 🎥",
    },
    {
        "key": "m250", "threshold": 250, "emoji": "🏁",
        "title": "VICTORY", "proof_required": False, "is_victory": True,
        "countdown_seconds": 0,
        "text": "**250 BEERS. FREEDOM ACHIEVED.** Chill out, hydrate, and bask in glory — "
                "the AWARDS CEREMONY begins NOW. 🏁🎆",
    },
]


def milestone_threshold(m: dict) -> int:
    return m["threshold"]


def milestone_by_key(key: str) -> dict | None:
    for m in MILESTONES:
        if m["key"] == key:
            return m
    return None


# Awards ceremony. First award is automatic from the data; the rest are native polls.
POLL_HOURS = 12
AWARDS = [
    {"key": "washinghammered", "emoji": "🎖️", "title": "GEORGE WASHINGHAMMERED MEDAL",
     "desc": "Most beers logged", "poll": False,
     "question": ""},
    {"key": "dranklin", "emoji": "🧪", "title": "BENJAMIN DRANKLIN MEDAL",
     "desc": "Most fucked up", "poll": True,
     "question": "🧪 BENJAMIN DRANKLIN MEDAL — who got the most fucked up?"},
    {"key": "rebeer", "emoji": "💥", "title": "PAUL REBEER MEDAL",
     "desc": "Best shotgun", "poll": True,
     "question": "💥 PAUL REBEER MEDAL — who had the best shotgun?"},
    {"key": "liberty", "emoji": "🗽", "title": "LADY LIBERTY AWARD",
     "desc": "Most patriotic fit", "poll": True,
     "question": "🗽 LADY LIBERTY AWARD — most patriotic fit?"},
    {"key": "eagle", "emoji": "🦅", "title": "BALD EAGLE AWARD",
     "desc": "Best drunken 4th of July story", "poll": True,
     "question": "🦅 BALD EAGLE AWARD — best drunken 4th of July story?"},
]


def award_by_key(key: str) -> dict | None:
    for a in AWARDS:
        if a["key"] == key:
            return a
    return None


def _default_data() -> dict:
    return {
        "submissions": [],        # {id, user_id, count, type, ts}
        "next_id": 1,
        "milestones_fired": [],   # milestone keys already announced (idempotency)
        "quarters_fired": [],     # ints (25, 75, ...) already small-hyped
        "medals": {},             # award_key -> {"user_id": int, "ts": float}
        "polls": {},              # award_key -> {message_id, channel_id, close_ts, resolved}
        "home_channel_id": None,  # where announcements/reminders/ceremony post
        "countdown": None,        # {key, deadline_ts, reminder_sent, resolved}
        "proof_submitters": [],   # user_ids who posted proof in the active window
    }


class FreedomStore:
    def __init__(self, data_file: str = FREEDOM250_FILE):
        self.data_file = data_file
        self._lock = asyncio.Lock()
        self._data = self._load()

    # ------------------------------------------------------------------
    # Persistence (atomic tempfile → os.replace, same convention as other stores)
    # ------------------------------------------------------------------
    def _load(self) -> dict:
        data = _default_data()
        try:
            with open(self.data_file, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                data.update({k: raw[k] for k in data if k in raw})
        except (OSError, json.JSONDecodeError, ValueError):
            pass
        return data

    def _save(self) -> None:
        target_dir = os.path.dirname(self.data_file) or "."
        os.makedirs(target_dir, exist_ok=True)
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile("w", dir=target_dir, suffix=".tmp",
                                             delete=False, encoding="utf-8") as tmp:
                tmp_path = tmp.name
                json.dump(self._data, tmp, indent=2)
            os.replace(tmp_path, self.data_file)
        except Exception:
            logger.exception("Failed to save freedom250 state to %s", self.data_file)
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    async def _persist(self) -> None:
        await asyncio.to_thread(self._save)

    # ------------------------------------------------------------------
    # Totals (always summed from submissions — never cached)
    # ------------------------------------------------------------------
    def _total_unlocked(self) -> int:
        return sum(int(s.get("count", 0)) for s in self._data["submissions"])

    def total(self) -> int:
        return self._total_unlocked()

    def per_user_totals(self) -> dict[int, int]:
        totals: dict[int, int] = {}
        for s in self._data["submissions"]:
            uid = int(s["user_id"])
            totals[uid] = totals.get(uid, 0) + int(s.get("count", 0))
        # Drop anyone who has netted to zero (e.g. after undos)
        return {uid: c for uid, c in totals.items() if c > 0}

    def participants(self) -> list[int]:
        """Distinct users with a net-positive contribution, in first-seen order."""
        positive = self.per_user_totals()
        seen: list[int] = []
        for s in self._data["submissions"]:
            uid = int(s["user_id"])
            if uid in positive and uid not in seen:
                seen.append(uid)
        return seen

    # ------------------------------------------------------------------
    # Submissions
    # ------------------------------------------------------------------
    async def add_submission(self, user_id: int, count: int, dtype: str | None) -> dict:
        """Append a submission and atomically compute what it crossed.

        Returns a dict with: submission_id, old_total, new_total,
        crossed_milestones (ordered milestone dicts, marked fired here so they never
        fire twice), and crossed_quarters (multiples of 25 that are NOT milestone
        thresholds and have not fired before).
        """
        async with self._lock:
            sid = self._data["next_id"]
            self._data["next_id"] = sid + 1
            old_total = self._total_unlocked()
            self._data["submissions"].append({
                "id": sid,
                "user_id": int(user_id),
                "count": int(count),
                "type": dtype,
                "ts": time.time(),
            })
            new_total = old_total + int(count)

            thresholds = {m["key"]: milestone_threshold(m) for m in MILESTONES}
            crossed_milestones = []
            for m in MILESTONES:
                thr = thresholds[m["key"]]
                if m["key"] not in self._data["milestones_fired"] and old_total < thr <= new_total:
                    self._data["milestones_fired"].append(m["key"])
                    crossed_milestones.append(m)

            milestone_values = set(thresholds.values())
            crossed_quarters = []
            q = ((old_total // QUARTER) + 1) * QUARTER
            while q <= new_total:
                if q not in milestone_values and q not in self._data["quarters_fired"]:
                    self._data["quarters_fired"].append(q)
                    crossed_quarters.append(q)
                q += QUARTER

            await self._persist()
            return {
                "submission_id": sid,
                "old_total": old_total,
                "new_total": new_total,
                "crossed_milestones": crossed_milestones,
                "crossed_quarters": crossed_quarters,
            }

    async def set_user_total(self, user_id: int, new_total: int,
                             dtype: str = "manual override") -> dict:
        """Admin override: set a user's NET total to new_total by appending a single
        correction submission for the difference (which may be negative).

        Any milestone/quarter thresholds at or below the new GROUP total are silently
        marked fired without being returned for announcement — a backfill after an
        outage must never replay mass-mention hype or open stale proof windows.
        Thresholds are never un-fired when a correction lowers the total (same rule
        as undo).
        """
        async with self._lock:
            old_user_total = sum(
                int(s.get("count", 0)) for s in self._data["submissions"]
                if int(s.get("user_id")) == int(user_id))
            delta = int(new_total) - old_user_total
            old_group_total = self._total_unlocked()
            sid = None
            if delta != 0:
                sid = self._data["next_id"]
                self._data["next_id"] = sid + 1
                self._data["submissions"].append({
                    "id": sid,
                    "user_id": int(user_id),
                    "count": delta,
                    "type": dtype,
                    "ts": time.time(),
                })
            new_group_total = old_group_total + delta

            marked_milestones = []
            for m in MILESTONES:
                if (milestone_threshold(m) <= new_group_total
                        and m["key"] not in self._data["milestones_fired"]):
                    self._data["milestones_fired"].append(m["key"])
                    marked_milestones.append(m["key"])
            milestone_values = {milestone_threshold(m) for m in MILESTONES}
            marked_quarters = []
            q = QUARTER
            while q <= new_group_total:
                if q not in milestone_values and q not in self._data["quarters_fired"]:
                    self._data["quarters_fired"].append(q)
                    marked_quarters.append(q)
                q += QUARTER

            await self._persist()
            return {
                "submission_id": sid,
                "delta": delta,
                "old_user_total": old_user_total,
                "new_user_total": int(new_total),
                "old_group_total": old_group_total,
                "new_group_total": new_group_total,
                "marked_milestones": marked_milestones,
                "marked_quarters": marked_quarters,
            }

    async def remove_submission(self, submission_id: int, user_id: int) -> int | None:
        """Undo: remove one submission owned by user_id. Returns the removed count, or
        None if not found. Fired milestones/quarters are intentionally NOT un-fired, so
        an undo can never re-trigger an announcement on re-cross."""
        async with self._lock:
            for i, s in enumerate(self._data["submissions"]):
                if s.get("id") == submission_id and int(s.get("user_id")) == int(user_id):
                    removed = int(s.get("count", 0))
                    del self._data["submissions"][i]
                    await self._persist()
                    return removed
            return None

    # ------------------------------------------------------------------
    # Home channel
    # ------------------------------------------------------------------
    def get_home_channel(self) -> int | None:
        cid = self._data.get("home_channel_id")
        return int(cid) if cid else None

    async def set_home_channel(self, channel_id: int) -> None:
        async with self._lock:
            self._data["home_channel_id"] = int(channel_id)
            await self._persist()

    # ------------------------------------------------------------------
    # Milestone proof countdown window
    # ------------------------------------------------------------------
    def get_countdown(self) -> dict | None:
        return self._data.get("countdown")

    async def start_countdown(self, key: str, deadline_ts: float,
                              kind: str = "proof") -> None:
        async with self._lock:
            self._data["countdown"] = {
                "key": key,
                "kind": kind,          # "proof" (milestone) or "beat" (final challenge)
                "deadline_ts": float(deadline_ts),
                "reminder_sent": False,
                "resolved": False,
            }
            self._data["proof_submitters"] = []
            await self._persist()

    async def mark_reminder_sent(self) -> None:
        async with self._lock:
            if self._data.get("countdown"):
                self._data["countdown"]["reminder_sent"] = True
                await self._persist()

    async def resolve_countdown(self) -> None:
        async with self._lock:
            if self._data.get("countdown"):
                self._data["countdown"]["resolved"] = True
                await self._persist()

    async def add_proof(self, user_id: int) -> bool:
        """Record a proof submission for the active window. Returns True if it counted
        (there is an unresolved window and the user hadn't already submitted)."""
        async with self._lock:
            cd = self._data.get("countdown")
            if not cd or cd.get("resolved"):
                return False
            if int(user_id) in self._data["proof_submitters"]:
                return False
            self._data["proof_submitters"].append(int(user_id))
            await self._persist()
            return True

    def get_proof_submitters(self) -> list[int]:
        return [int(u) for u in self._data.get("proof_submitters", [])]

    # ------------------------------------------------------------------
    # Awards / medals
    # ------------------------------------------------------------------
    async def record_medal(self, award_key: str, user_id: int) -> None:
        async with self._lock:
            self._data["medals"][award_key] = {"user_id": int(user_id), "ts": time.time()}
            await self._persist()

    def get_medals(self) -> dict[str, int]:
        return {k: int(v["user_id"]) for k, v in self._data.get("medals", {}).items()}

    def get_user_medal_emojis(self, user_id: int) -> list[str]:
        out = []
        for a in AWARDS:
            m = self._data.get("medals", {}).get(a["key"])
            if m and int(m["user_id"]) == int(user_id):
                out.append(a["emoji"])
        return out

    # ------------------------------------------------------------------
    # Ceremony polls
    # ------------------------------------------------------------------
    async def save_poll(self, award_key: str, message_id: int, channel_id: int,
                        close_ts: float, option_user_ids: list[int]) -> None:
        async with self._lock:
            self._data["polls"][award_key] = {
                "message_id": int(message_id),
                "channel_id": int(channel_id),
                "close_ts": float(close_ts),
                "option_user_ids": [int(u) for u in option_user_ids],
                "resolved": False,
            }
            await self._persist()

    def get_open_polls(self) -> list[tuple[str, dict]]:
        return [(k, v) for k, v in self._data.get("polls", {}).items()
                if not v.get("resolved")]

    async def mark_poll_resolved(self, award_key: str) -> None:
        async with self._lock:
            if award_key in self._data.get("polls", {}):
                self._data["polls"][award_key]["resolved"] = True
                await self._persist()

    # ------------------------------------------------------------------
    # Reset
    # ------------------------------------------------------------------
    async def reset(self) -> None:
        async with self._lock:
            self._data = _default_data()
            await self._persist()
