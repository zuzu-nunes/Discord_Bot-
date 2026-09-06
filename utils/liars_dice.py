"""Liar's Dice (Perudo) engine for 2-8 players.

Pure game logic (no networking / no balances): the cog handles transport and
any economy. Mirrors the conventions in ``utils/xtreme_table.py``:

* ``LiarsDiceTable(rng=None)`` — inject a ``random.Random`` for determinism.
* ``state_for(pid)`` hides every OTHER player's dice until a reveal.
* Invalid actions return ``{"ok": False, "error": ...}`` rather than raising.

Round lifecycle is explicit so a cog can stage the "reveal theatre":

    seat(...) x2-8  ->  start_game()
    [bidding]  bid(pid, q, f) / call(pid)  ...
    call() sets phase to "reveal" and stores ``last_reveal``.
    next_round()  re-rolls and starts the next round (only valid in "reveal").
    When one player remains -> phase "gameover", ``result()`` available.

Rules (classic Perudo):

* Each alive player rolls 5 d6 secretly at the start of every round; they lose a
  die each time they lose a call, and are eliminated at 0 dice.
* A bid ``(quantity, face)`` claims "across ALL dice on the table there are at
  least ``quantity`` dice showing ``face``". 1s ("aces") are WILD and count
  toward any face — EXCEPT in aces bids (face == 1), where only 1s count.
* A raise must strictly increase the bid: a higher quantity (any face), or the
  same quantity with a higher face. Switching TO aces requires
  ``quantity >= ceil(current_quantity / 2)``; switching FROM aces requires
  ``quantity >= current_quantity * 2 + 1``.
* CALL ("dudo") reveals all dice and counts the current bid's face (plus wild 1s
  unless it's an aces bid). If the bid stands (count >= quantity) the CALLER
  loses a die; otherwise the BIDDER loses a die. The loser starts the next round
  (or, if eliminated, the next alive player clockwise).
* Last player with dice wins. Elimination order drives the rankings.
"""

from __future__ import annotations

import math
import random

DICE_SIDES = 6
STARTING_DICE = 5
MIN_PLAYERS = 2
MAX_PLAYERS = 8
TURN_TIMEOUT = 30  # seconds before auto-raise on inaction


class LiarsDiceTable:
    def __init__(self, rng: random.Random | None = None, ones_wild: bool = True):
        self.players: list[dict] = []
        self.phase = "waiting"  # waiting | bidding | reveal | gameover
        self.round_no = 0
        self.current_bid: dict | None = None  # {"quantity", "face", "by"}
        self.turn: str | None = None          # pid whose turn it is
        self.last_reveal: dict | None = None
        self.winner: str | None = None        # pid of winner
        self.elimination_order: list[str] = []  # pids in order eliminated
        self.log: list[str] = []
        self._rng = rng or random
        self.ones_wild: bool = ones_wild

    # ── seating ─────────────────────────────────────────────────────────
    def seat(self, pid: str, name: str, uid: int) -> dict:
        if self.phase != "waiting":
            return {"ok": False, "error": "Game already started."}
        if self.get(pid):
            return {"ok": False, "error": "Already seated."}
        if len(self.players) >= MAX_PLAYERS:
            return {"ok": False, "error": "Table is full (max 8)."}
        self.players.append({
            "pid": pid, "name": name, "uid": int(uid),
            "dice": [], "dice_count": STARTING_DICE, "alive": True,
        })
        return {"ok": True}

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] == pid), None)

    def _alive(self) -> list[dict]:
        return [p for p in self.players if p["alive"]]

    # ── game lifecycle ───────────────────────────────────────────────────
    def start_game(self) -> dict:
        if self.phase != "waiting":
            return {"ok": False, "error": "Game already started."}
        if len(self.players) < MIN_PLAYERS:
            return {"ok": False, "error": "Need at least 2 players."}
        self.round_no = 0
        self.winner = None
        self.elimination_order = []
        self.log = []
        starter = self._rng.choice(self.players)
        self._begin_round(starter["pid"])
        self.log.append(f"Game started with {len(self.players)} players.")
        return {"ok": True}

    def _roll(self, n: int) -> list[int]:
        return [self._rng.randint(1, DICE_SIDES) for _ in range(n)]

    def _begin_round(self, starter_pid: str) -> None:
        """Re-roll all alive players' dice and open bidding with ``starter_pid``."""
        self.round_no += 1
        self.current_bid = None
        self.last_reveal = None
        self.phase = "bidding"
        for p in self.players:
            if p["alive"]:
                p["dice"] = self._roll(p["dice_count"])
            else:
                p["dice"] = []
        # If the intended starter is dead, hand off clockwise to next alive.
        if not self.get(starter_pid) or not self.get(starter_pid)["alive"]:
            starter_pid = self._next_alive(starter_pid)
        self.turn = starter_pid

    def _next_alive(self, pid: str) -> str | None:
        """Next alive player clockwise (by seating order) after ``pid``."""
        alive = self._alive()
        if not alive:
            return None
        order = self.players
        # Find index of pid in full seating; if not present, start from 0.
        idx = next((i for i, p in enumerate(order) if p["pid"] == pid), -1)
        n = len(order)
        for step in range(1, n + 1):
            cand = order[(idx + step) % n]
            if cand["alive"]:
                return cand["pid"]
        return None

    def total_dice(self) -> int:
        return sum(p["dice_count"] for p in self.players if p["alive"])

    # ── bid validation ──────────────────────────────────────────────────
    def _validate_raise(self, quantity: int, face: int) -> dict | None:
        """Return an error dict if the raise is illegal, else None."""
        if not isinstance(quantity, int) or not isinstance(face, int):
            return {"ok": False, "error": "Quantity and face must be integers."}
        if face < 1 or face > DICE_SIDES:
            return {"ok": False, "error": "Face must be 1-6."}
        if quantity < 1:
            return {"ok": False, "error": "Quantity must be at least 1."}
        if quantity > self.total_dice():
            return {"ok": False, "error": "Quantity exceeds total dice on the table."}

        cur = self.current_bid

        if not self.ones_wild:
            # Simplified: no aces special rules. Pure face-value bidding.
            if cur is None:
                return None
            cq, cf = cur["quantity"], cur["face"]
            if quantity > cq:
                return None
            if quantity == cq and face > cf:
                return None
            return {"ok": False,
                    "error": "Raise must increase quantity, or keep quantity and raise the face."}

        # Standard Perudo (ones wild) rules below.
        if cur is None:
            # Opening bid: aces cannot open.
            if face == 1:
                return {"ok": False, "error": "Cannot open the bidding with aces."}
            return None

        cq, cf = cur["quantity"], cur["face"]
        cur_is_aces = cf == 1
        new_is_aces = face == 1

        if new_is_aces and not cur_is_aces:
            # Switching TO aces: quantity >= ceil(current / 2).
            need = math.ceil(cq / 2)
            if quantity < need:
                return {"ok": False,
                        "error": f"Switching to aces needs quantity >= {need}."}
            return None
        if cur_is_aces and not new_is_aces:
            # Switching FROM aces: quantity >= current * 2 + 1.
            need = cq * 2 + 1
            if quantity < need:
                return {"ok": False,
                        "error": f"Leaving aces needs quantity >= {need}."}
            return None

        # Same category (both aces or both non-aces): standard raise.
        if quantity > cq:
            return None
        if quantity == cq and face > cf:
            return None
        return {"ok": False,
                "error": "Raise must increase quantity, or keep quantity and raise the face."}

    def min_raise(self) -> tuple[int, int]:
        """Return (quantity, face) for the minimum legal raise — used for auto-bid on timeout."""
        cur = self.current_bid
        if cur is None:
            return (1, 2 if self.ones_wild else 1)
        q, f = cur["quantity"], cur["face"]
        if not self.ones_wild:
            # Simple: same qty + next face, or bump qty
            if f < DICE_SIDES:
                return (q, f + 1)
            return (q + 1, 1)
        # Standard Perudo aces logic
        if f == 1:
            # Current is aces — leave aces: need 2q+1 × 2
            return (q * 2 + 1, 2)
        if f < DICE_SIDES:
            # Same qty, next face
            return (q, f + 1)
        # Face == 6: switch to aces (smaller commitment) or bump qty
        aces_qty = math.ceil(q / 2)
        return (max(1, aces_qty), 1)

    # ── actions ─────────────────────────────────────────────────────────
    def bid(self, pid: str, quantity: int, face: int) -> dict:
        if self.phase != "bidding":
            return {"ok": False, "error": "Not in a bidding phase."}
        if pid != self.turn:
            return {"ok": False, "error": "It is not your turn."}
        err = self._validate_raise(quantity, face)
        if err:
            return err
        self.current_bid = {"quantity": quantity, "face": face, "by": pid}
        nm = self.get(pid)["name"]
        self.log.append(f"{nm} bids {quantity} x {face}.")
        self.turn = self._next_alive(pid)
        return {"ok": True}

    def call(self, pid: str) -> dict:
        if self.phase != "bidding":
            return {"ok": False, "error": "Not in a bidding phase."}
        if pid != self.turn:
            return {"ok": False, "error": "It is not your turn."}
        if self.current_bid is None:
            return {"ok": False, "error": "Nothing to call — make the first bid."}

        bid = self.current_bid
        face = bid["face"]
        quantity = bid["quantity"]
        bidder_pid = bid["by"]
        # Aces are wild only in classic mode AND when the bid is on face=1
        aces_bid = (face == 1) and self.ones_wild

        counts = {}
        actual = 0
        for p in self.players:
            if not p["alive"]:
                continue
            if aces_bid:
                c = sum(1 for d in p["dice"] if d == 1)
            elif self.ones_wild:
                c = sum(1 for d in p["dice"] if d == face or d == 1)
            else:
                c = sum(1 for d in p["dice"] if d == face)
            counts[p["pid"]] = {"dice": list(p["dice"]), "matched": c}
            actual += c

        stood = actual >= quantity
        loser_pid = pid if stood else bidder_pid

        loser = self.get(loser_pid)
        loser["dice_count"] -= 1
        eliminated = loser["dice_count"] <= 0
        if eliminated:
            loser["alive"] = False
            loser["dice_count"] = 0
            self.elimination_order.append(loser_pid)

        self.last_reveal = {
            "bid": {"quantity": quantity, "face": face, "by": bidder_pid},
            "counts": counts,
            "actual_count": actual,
            "loser_pid": loser_pid,
            "stood": stood,
            "eliminated": eliminated,
        }
        self.phase = "reveal"

        caller_nm = self.get(pid)["name"]
        loser_nm = loser["name"]
        verdict = "stands" if stood else "fails"
        self.log.append(
            f"{caller_nm} calls! Bid of {quantity} x {face} {verdict} "
            f"(actual {actual}). {loser_nm} loses a die"
            + (" and is eliminated!" if eliminated else ".")
        )

        # Check for game over.
        alive = self._alive()
        if len(alive) <= 1:
            self.phase = "gameover"
            self.turn = None
            if alive:
                self.winner = alive[0]["pid"]
                self.elimination_order.append(self.winner)
                self.log.append(f"{alive[0]['name']} wins the game!")
        return {"ok": True}

    def next_round(self) -> dict:
        """Re-roll and start the next round. Only valid in the 'reveal' phase.

        The cog calls this after pausing for the reveal theatre.
        """
        if self.phase != "reveal":
            return {"ok": False, "error": "No reveal to advance from."}
        loser_pid = self.last_reveal["loser_pid"]
        loser = self.get(loser_pid)
        # Loser starts next round; if eliminated, next alive clockwise.
        if loser["alive"]:
            starter = loser_pid
        else:
            starter = self._next_alive(loser_pid)
        if starter is None:
            self.phase = "gameover"
            return {"ok": False, "error": "Game is over."}
        self._begin_round(starter)
        return {"ok": True}

    def remove(self, pid: str) -> dict:
        """Remove a player mid-game (e.g. disconnect). Their dice leave the table."""
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "Player not seated."}

        if self.phase == "waiting":
            self.players.remove(seat)
            return {"ok": True}

        was_turn = self.turn == pid
        was_alive = seat["alive"]
        if was_alive:
            seat["alive"] = False
            seat["dice"] = []
            seat["dice_count"] = 0
            if pid not in self.elimination_order:
                self.elimination_order.append(pid)
            self.log.append(f"{seat['name']} left the table.")

        alive = self._alive()
        if len(alive) <= 1:
            self.phase = "gameover"
            self.turn = None
            if alive and not self.winner:
                self.winner = alive[0]["pid"]
                if self.winner not in self.elimination_order:
                    self.elimination_order.append(self.winner)
                self.log.append(f"{alive[0]['name']} wins the game!")
            return {"ok": True}

        if self.phase == "bidding":
            # If the leaver held a live bid, it stays standing (their claim is
            # still on the table); only the turn pointer needs fixing.
            if was_turn:
                self.turn = self._next_alive(pid)
        return {"ok": True}

    # ── serialization ───────────────────────────────────────────────────
    def state_for(self, pid: str) -> dict:
        reveal_open = self.phase in ("reveal", "gameover")
        seat = self.get(pid)
        players = [
            {
                "pid": p["pid"], "name": p["name"], "uid": p["uid"],
                "dice_count": p["dice_count"], "alive": p["alive"],
            }
            for p in self.players
        ]
        st = {
            "phase": self.phase,
            "round_no": self.round_no,
            "your_dice": list(seat["dice"]) if (seat and seat["alive"]) else [],
            "players": players,
            "current_bid": dict(self.current_bid) if self.current_bid else None,
            "turn": self.turn,
            "total_dice": self.total_dice(),
            "last_reveal": self.last_reveal if reveal_open else None,
            "winner": self.winner,
            "log": list(self.log),
            "ones_wild": self.ones_wild,
        }
        return st

    def result(self) -> dict:
        """Final ranking. Winner first, then players in reverse elimination order."""
        winner_uid = None
        if self.winner:
            w = self.get(self.winner)
            winner_uid = w["uid"] if w else None
        # Rankings: best (winner / last alive) first. elimination_order ends
        # with the winner (appended on game over), earlier entries are knocked
        # out first, so reverse it for a leaderboard.
        ranked_pids = list(reversed(self.elimination_order))
        # Include any never-recorded survivors defensively.
        for p in self.players:
            if p["pid"] not in ranked_pids:
                ranked_pids.append(p["pid"])
        rankings = []
        for rank, rpid in enumerate(ranked_pids, start=1):
            p = self.get(rpid)
            if not p:
                continue
            rankings.append({
                "rank": rank, "pid": p["pid"], "name": p["name"], "uid": p["uid"],
            })
        return {"winner_uid": winner_uid, "rankings": rankings}
