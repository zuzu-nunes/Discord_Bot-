"""Orbital Golf server-side game state.

Pure logic — no networking. The physics simulation runs deterministically on every
client; the server only tracks turn order, stroke counts, and settlement.
"""

from __future__ import annotations

HOLES = 9
MAX_STROKES = 8   # cap per hole so games don't stall
MIN_PLAYERS = 2
MAX_PLAYERS = 4


class OrbitalGolfGame:
    def __init__(self) -> None:
        self.phase: str = "waiting"
        self.players: list[dict] = []        # {pid, name, uid}
        self.order: list[str] = []           # pid turn order
        self.current_hole: int = 0
        self.turn_idx: int = 0               # index into order for current hole
        self.scores: dict[str, list[int]] = {}      # pid → [strokes per completed hole]
        self.hole_done: set[str] = set()            # pids who finished current hole
        self.current_strokes: dict[str, int] = {}   # pid → strokes this hole
        self.awaiting_result: str | None = None     # pid whose result we're expecting

    # ── Lobby ──────────────────────────────────────────────────────────────────

    def seat(self, pid: str, name: str, uid: int) -> dict:
        if self.phase != "waiting":
            return {"ok": False, "error": "Game already started."}
        if any(p["pid"] == pid for p in self.players):
            return {"ok": False, "error": "Already seated."}
        if len(self.players) >= MAX_PLAYERS:
            return {"ok": False, "error": f"Room full ({MAX_PLAYERS} max)."}
        self.players.append({"pid": pid, "name": name, "uid": int(uid)})
        return {"ok": True}

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] == pid), None)

    def start_game(self) -> dict:
        if self.phase != "waiting":
            return {"ok": False, "error": "Game already started."}
        if len(self.players) < MIN_PLAYERS:
            return {"ok": False, "error": f"Need at least {MIN_PLAYERS} players."}
        self.order = [p["pid"] for p in self.players]
        for pid in self.order:
            self.scores[pid] = []
            self.current_strokes[pid] = 0
        self.current_hole = 0
        self.turn_idx = 0
        self.hole_done = set()
        self.awaiting_result = None
        self.phase = "playing"
        return {"ok": True}

    # ── Turn actions ───────────────────────────────────────────────────────────

    def _current_player(self) -> str | None:
        if not self.order:
            return None
        return self.order[self.turn_idx % len(self.order)]

    def shot(self, pid: str, angle: float, power: float) -> dict:
        """Record a shot attempt. Returns validated angle+power for broadcast."""
        if self.phase != "playing":
            return {"ok": False, "error": "Game not in progress."}
        if pid != self._current_player():
            return {"ok": False, "error": "Not your turn."}
        if self.awaiting_result is not None:
            return {"ok": False, "error": "Waiting for previous shot result."}
        try:
            angle = float(angle)
            power = float(power)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Invalid shot parameters."}
        if not (10 <= power <= 950):
            return {"ok": False, "error": "Power out of range (10–950)."}
        self.current_strokes[pid] = self.current_strokes.get(pid, 0) + 1
        self.awaiting_result = pid
        return {"ok": True, "angle": angle, "power": power,
                "strokes": self.current_strokes[pid]}

    def report_result(self, pid: str, outcome: str) -> dict:
        """outcome: 'sink' | 'miss'. Returns {'ok', 'hole_advanced', 'game_over'}."""
        if self.phase != "playing":
            return {"ok": False, "error": "Game not in progress."}
        if self.awaiting_result != pid:
            return {"ok": False, "error": "Not awaiting your result."}
        self.awaiting_result = None

        strokes = self.current_strokes.get(pid, 1)
        at_max = strokes >= MAX_STROKES

        if outcome == "sink" or at_max:
            self.scores[pid].append(strokes)
            self.hole_done.add(pid)
            self.current_strokes[pid] = 0
            all_done = all(p["pid"] in self.hole_done for p in self.players)
            if all_done:
                self._advance_hole()
                return {"ok": True, "hole_advanced": True,
                        "game_over": self.phase == "gameover"}
            self._next_player()
            return {"ok": True, "hole_advanced": False, "game_over": False}

        # miss, not at max — same player shoots again
        return {"ok": True, "hole_advanced": False, "game_over": False}

    def _next_player(self) -> None:
        n = len(self.order)
        for _ in range(n):
            self.turn_idx = (self.turn_idx + 1) % n
            if self.order[self.turn_idx] not in self.hole_done:
                return

    def _advance_hole(self) -> None:
        self.current_hole += 1
        self.hole_done = set()
        self.current_strokes = {pid: 0 for pid in self.order}
        self.awaiting_result = None
        if self.current_hole >= HOLES:
            self.phase = "gameover"
        else:
            self.turn_idx = 0

    # ── Disconnect ─────────────────────────────────────────────────────────────

    def remove_disconnected(self, pid: str) -> None:
        if pid not in self.order:
            return
        # Fill remaining holes with max strokes
        completed = len(self.scores.get(pid, []))
        for _ in range(HOLES - completed):
            self.scores.setdefault(pid, []).append(MAX_STROKES)
        self.hole_done.add(pid)
        if self.awaiting_result == pid:
            self.awaiting_result = None
        # If it was their turn, advance
        if self._current_player() == pid:
            all_done = all(p["pid"] in self.hole_done for p in self.players)
            if all_done:
                self._advance_hole()
            else:
                self._next_player()

    # ── Outcome ────────────────────────────────────────────────────────────────

    def _total(self, pid: str) -> int:
        s = self.scores.get(pid, [])
        missing = HOLES - len(s)
        return sum(s) + missing * MAX_STROKES

    def winner_pid(self) -> str | None:
        if self.phase != "gameover" or not self.order:
            return None
        return min(self.order, key=self._total)

    def result(self) -> dict | None:
        if self.phase != "gameover":
            return None
        wpid = self.winner_pid()
        w = self.get(wpid) if wpid else None
        return {
            "winner_pid": wpid,
            "winner_uid": w["uid"] if w else 0,
            "winner_name": w["name"] if w else "?",
        }

    # ── State ──────────────────────────────────────────────────────────────────

    def state_for(self, pid: str) -> dict:
        return {
            "phase": self.phase,
            "you": pid,
            "players": [
                {
                    "pid": p["pid"],
                    "name": p["name"],
                    "scores": self.scores.get(p["pid"], []),
                    "total": self._total(p["pid"]),
                    "current_strokes": self.current_strokes.get(p["pid"], 0),
                    "hole_done": p["pid"] in self.hole_done,
                }
                for p in self.players
            ],
            "current_hole": self.current_hole,
            "current_player": self._current_player(),
            "awaiting_result": self.awaiting_result,
            "is_your_turn": (
                self._current_player() == pid
                and self.awaiting_result is None
                and self.phase == "playing"
            ),
        }
