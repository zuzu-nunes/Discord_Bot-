"""Pure-Python 1v1 wrestling/boxing ring engine for the Discord Activity.

A single bout between two fighters. Each round both fighters secretly pick a
move; the engine reveals them together and applies damage. It's a damage-backed
rock-paper-scissors:

    strike  beats  grapple   (you catch them lunging in)
    grapple beats  block     (you drag them out of their guard)
    block   beats  strike    (you guard and counter)

Same move = a clash (no damage). First fighter to 0 HP is knocked out; a round
cap decides on HP if nobody falls (no infinite bouts). Pure logic — no
networking, no balances, injectable rng for deterministic tests. The cog
(cogs/activity_api.py) owns the WebSocket ring, the waiting queue, spectators,
and the round-robin rotation between queued fighters.
"""

from __future__ import annotations

import random

MOVES: tuple[str, ...] = ("strike", "block", "grapple")
# move -> the move it beats
BEATS = {"strike": "grapple", "grapple": "block", "block": "strike"}

START_HP = 100
MAX_ROUNDS = 30          # safety cap; decided on HP if reached

# Damage ranges (min, max) by who-won-the-exchange.
DMG_STRIKE = (16, 24)    # strike lands on a grappler
DMG_GRAPPLE = (14, 22)   # grapple drags a blocker
DMG_COUNTER = (12, 18)   # block counters a striker

# Flavor verbs for the round log (winner_move -> phrase).
VERB = {
    "strike": "lands a clean strike",
    "grapple": "muscles through with a grapple",
    "block": "blocks and counters",
}


class WrestleMatch:
    def __init__(self, a_pid: str, a_name: str, b_pid: str, b_name: str,
                 rng: random.Random | None = None):
        self._rng = rng or random
        self.pids = (str(a_pid), str(b_pid))
        self.names = {str(a_pid): a_name, str(b_pid): b_name}
        self.hp = {str(a_pid): START_HP, str(b_pid): START_HP}
        self.round_no = 1
        self._moves: dict[str, str] = {}     # pid -> move this round
        self.phase = "choosing"              # choosing | over
        self.winner: str | None = None
        self.loser: str | None = None
        self.last: dict | None = None        # last resolved round payload
        self.ko = False

    # ── input ────────────────────────────────────────────────────────────
    def is_fighter(self, pid: str) -> bool:
        return pid in self.pids

    def choose(self, pid: str, move: str) -> dict:
        if self.phase != "choosing":
            return {"ok": False, "error": "The bout isn't taking moves right now."}
        if pid not in self.pids:
            return {"ok": False, "error": "You're not in the ring."}
        move = str(move).lower()
        if move not in MOVES:
            return {"ok": False, "error": "Pick strike, block, or grapple."}
        self._moves[pid] = move
        if self._both_chosen():
            self._resolve()
        return {"ok": True}

    def _both_chosen(self) -> bool:
        return all(p in self._moves for p in self.pids)

    def force_missing(self, default: str = "block") -> None:
        """Auto-pick for any fighter who didn't choose before the deadline, then
        resolve. Keeps the bout moving when someone is idle/backgrounded."""
        if self.phase != "choosing":
            return
        for p in self.pids:
            self._moves.setdefault(p, default)
        self._resolve()

    def forfeit(self, pid: str) -> None:
        """A fighter bailed — the other wins by default."""
        if self.phase == "over" or pid not in self.pids:
            return
        other = self.pids[1] if self.pids[0] == pid else self.pids[0]
        self.hp[pid] = 0
        self._end(winner=other, ko=True)

    # ── resolution ───────────────────────────────────────────────────────
    def _resolve(self) -> None:
        a, b = self.pids
        ma, mb = self._moves[a], self._moves[b]
        dealt = {a: 0, b: 0}
        note: str

        if ma == mb:
            note = "Both fighters clash — no clean hit."
        else:
            winner_pid, winner_move, loser_pid = (
                (a, ma, b) if BEATS[ma] == mb else (b, mb, a)
            )
            dmg = self._dmg_for(winner_move)
            self.hp[loser_pid] = max(0, self.hp[loser_pid] - dmg)
            dealt[loser_pid] = dmg
            note = f"{self.names[winner_pid]} {VERB[winner_move]} for {dmg}!"

        self.last = {
            "round_no": self.round_no,
            "moves": {a: ma, b: mb},
            "damage": dealt,
            "hp": dict(self.hp),
            "note": note,
        }
        self._moves = {}

        downed = [p for p in self.pids if self.hp[p] <= 0]
        if downed:
            # If both somehow fall in the same exchange, higher remaining HP (=0
            # both) → the one who dealt damage this round wins; fall back to a.
            winner = b if downed == [a] else a if downed == [b] else (
                a if dealt[b] >= dealt[a] else b
            )
            self._end(winner=winner, ko=True)
        elif self.round_no >= MAX_ROUNDS:
            winner = a if self.hp[a] >= self.hp[b] else b
            self._end(winner=winner, ko=False)
        else:
            self.round_no += 1

    def _dmg_for(self, winner_move: str) -> int:
        lo, hi = {"strike": DMG_STRIKE, "grapple": DMG_GRAPPLE, "block": DMG_COUNTER}[winner_move]
        return self._rng.randint(lo, hi)

    def _end(self, winner: str, ko: bool) -> None:
        self.phase = "over"
        self.winner = winner
        self.loser = self.pids[1] if self.pids[0] == winner else self.pids[0]
        self.ko = ko

    # ── serialization ────────────────────────────────────────────────────
    def state_for(self, pid: str) -> dict:
        a, b = self.pids
        you_chose = self._moves.get(pid) if pid in self.pids else None
        return {
            "round_no": self.round_no,
            "phase": self.phase,
            "fighters": [
                {"pid": a, "name": self.names[a], "hp": self.hp[a], "max_hp": START_HP,
                 "chosen": a in self._moves},
                {"pid": b, "name": self.names[b], "hp": self.hp[b], "max_hp": START_HP,
                 "chosen": b in self._moves},
            ],
            "your_move": you_chose,            # only your own pick is revealed pre-resolve
            "you_are_fighter": pid in self.pids,
            "last": self.last,
            "winner": self.winner,
            "loser": self.loser,
            "ko": self.ko,
        }
