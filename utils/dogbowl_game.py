"""Dogbowl game engine — a digital version of the pub game "Fingers".

Pure game logic (no networking, no balances). The cog handles transport and
economy. Follows the same conventions as utils/liars_dice.py:

* ``DogbowlGame(rng=None)`` — inject a ``random.Random`` for determinism.
* ``state_for(pid)`` hides other players' choices until reveal phase.
* Invalid actions return ``{"ok": False, "error": ...}`` rather than raising.

Round lifecycle:
    seat(...) x3-8  →  start_game()
    [countdown]  submit_choice(pid, "keep"|"pull")  ... (ALL players including guesser)
                 submit_guess(guesser_pid, N)            (guesser pre-submits guess)
    advance_to_guessing()  (server watchdog calls after countdown_deadline)
      → if guesser pre-submitted guess: resolve_round() immediately
      → else: phase "guessing", then submit_guess / auto_guess → resolve_round()
    resolve_round()  →  phase "reveal" (≥2 active) or "gameover" (1 active)
    next_round()   →  loops back to countdown

Game rules:
* 3+ players. Players take turns as guesser in a fixed circle.
* During the 3-2-1 countdown ALL players (including guesser) secretly choose
  KEEP or PULL. The guesser ALSO locks in their number guess during countdown.
* The guesser's own finger counts toward the total on the bowl.
* Reveal: if guess == fingers still on bowl → guesser goes SAFE permanently.
* Players who pulled rejoin the bowl next round (not eliminated).
* Safe players leave the active circle; last one standing is the LOSER.
* Defaults if guesser fails to lock in: finger stays on (keep), no guess = miss.
* Disconnected players are treated as safe (removed).
"""

from __future__ import annotations

import random
import time

MIN_PLAYERS = 3
MAX_PLAYERS = 8
COUNTDOWN_SECONDS = 4   # duration of the 3-2-1 phase
GUESS_SECONDS = 12      # how long guesser has to submit


class DogbowlGame:
    def __init__(self, rng: random.Random | None = None):
        self.phase = "waiting"          # waiting|countdown|guessing|reveal|gameover
        self.players: list[dict] = []   # {pid, name, uid, safe, animal}
        self.active_order: list[str] = []  # pids of players still in game
        self.guesser_idx: int = 0       # index into active_order
        self.round_no: int = 0
        self.choices: dict[str, str] = {}    # pid → "keep"|"pull"
        self.guess: int | None = None
        self.last_reveal: dict | None = None
        self.loser: str | None = None
        self.log: list[str] = []
        self.countdown_deadline: float = 0.0  # unix seconds
        self.guess_deadline: float = 0.0
        self._rng = rng or random

    # ── seating ─────────────────────────────────────────────────────────────
    def seat(self, pid: str, name: str, uid: int, animal: str = "🐕") -> dict:
        if self.phase != "waiting":
            return {"ok": False, "error": "Game already started."}
        if self.get(pid):
            return {"ok": False, "error": "Already seated."}
        if len(self.players) >= MAX_PLAYERS:
            return {"ok": False, "error": f"Table is full ({MAX_PLAYERS})."}
        if animal not in ANIMAL_OPTIONS:
            animal = "🐕"
        self.players.append({"pid": pid, "name": name, "uid": int(uid),
                              "safe": False, "animal": animal})
        return {"ok": True}

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] == pid), None)

    def _active_players(self) -> list[dict]:
        return [p for p in self.players if not p["safe"]]

    def _guesser_pid(self) -> str | None:
        if not self.active_order:
            return None
        return self.active_order[self.guesser_idx % len(self.active_order)]

    # ── game lifecycle ───────────────────────────────────────────────────────
    def start_game(self) -> dict:
        if self.phase != "waiting":
            return {"ok": False, "error": "Game already started."}
        if len(self.players) < MIN_PLAYERS:
            return {"ok": False, "error": f"Need at least {MIN_PLAYERS} players."}
        self.active_order = [p["pid"] for p in self.players]
        self.guesser_idx = 0
        self.round_no = 0
        self.log = [f"Game started with {len(self.players)} players."]
        self._begin_round()
        return {"ok": True}

    def _begin_round(self) -> None:
        self.round_no += 1
        self.choices = {}
        self.guess = None
        self.last_reveal = None
        self.phase = "countdown"
        self.countdown_deadline = time.time() + COUNTDOWN_SECONDS
        self.guess_deadline = 0.0
        gname = self._guesser_name()
        self.log.append(f"Round {self.round_no}: {gname} is guessing.")

    def _guesser_name(self) -> str:
        pid = self._guesser_pid()
        p = self.get(pid) if pid else None
        return p["name"] if p else "?"

    # ── player actions ───────────────────────────────────────────────────────
    def submit_choice(self, pid: str, choice: str) -> dict:
        if self.phase != "countdown":
            return {"ok": False, "error": "Not in countdown phase."}
        if choice not in ("keep", "pull"):
            return {"ok": False, "error": "Choice must be 'keep' or 'pull'."}
        if pid not in self.active_order:
            return {"ok": False, "error": "You are not in the active player list."}
        self.choices[pid] = choice
        return {"ok": True}

    def advance_to_guessing(self) -> dict:
        """Server watchdog calls this after countdown_deadline expires.

        All choices (including guesser's) default to 'keep' if not submitted.
        If guesser pre-submitted a guess during countdown, resolves immediately.
        Otherwise enters the fallback 'guessing' phase (auto-miss on timeout).
        """
        if self.phase != "countdown":
            return {"ok": False, "error": "Not in countdown phase."}
        # Default ALL missing choices to "keep" (including guesser)
        for pid in self.active_order:
            if pid not in self.choices:
                self.choices[pid] = "keep"
        if self.guess is not None:
            # Guesser pre-submitted their guess during countdown → resolve now
            return self.resolve_round()
        # No guess submitted during countdown → fallback guessing phase
        # (auto_guess will be called on timeout, resulting in an automatic miss)
        self.phase = "guessing"
        self.guess_deadline = time.time() + GUESS_SECONDS
        return {"ok": True}

    def submit_guess(self, pid: str, guess: int) -> dict:
        """Submit a number guess. Accepted during both 'countdown' and 'guessing' phases.

        During countdown: stores the guess but does not resolve yet (deferred=True).
        During guessing: resolves the round immediately.
        """
        guesser = self._guesser_pid()
        if pid != guesser:
            return {"ok": False, "error": "It is not your turn to guess."}
        max_guess = len(self.active_order)
        if not isinstance(guess, int) or guess < 0 or guess > max_guess:
            return {"ok": False, "error": f"Guess must be 0–{max_guess}."}
        if self.phase == "countdown":
            # Store guess for simultaneous reveal at end of countdown
            self.guess = guess
            return {"ok": True, "deferred": True}
        if self.phase == "guessing":
            self.guess = guess
            return self.resolve_round()
        return {"ok": False, "error": "Not in an active phase."}

    def auto_guess(self) -> dict:
        """Called when guesser goes AFK during the fallback guessing phase.

        self.guess is None here (no submission), so resolve_round() treats it
        as an automatic miss (None != any finger count).
        """
        if self.phase != "guessing":
            return {"ok": False, "error": "Not in guessing phase."}
        # self.guess remains None → automatic miss in resolve_round()
        return self.resolve_round()

    def resolve_round(self) -> dict:
        """Count fingers, determine safe or continue, advance phase.

        The guesser's own choice (keep/pull) counts toward fingers_on_bowl.
        self.guess == None is treated as an automatic miss.
        """
        guesser_pid = self._guesser_pid()
        # Count all active players' choices (guesser included)
        fingers_on_bowl = 0
        for pid in self.active_order:
            if self.choices.get(pid, "keep") == "keep":
                fingers_on_bowl += 1

        guesser_safe = (self.guess is not None and self.guess == fingers_on_bowl)

        # Build reveal choices dict (all actual values now exposed)
        reveal_choices = dict(self.choices)
        # Ensure guesser has an entry even if they didn't submit (defaulted to keep)
        if guesser_pid not in reveal_choices:
            reveal_choices[guesser_pid] = "keep"

        self.last_reveal = {
            "choices": reveal_choices,
            "guess": self.guess,
            "count": fingers_on_bowl,
            "guesser_pid": guesser_pid,
            "guesser_safe": guesser_safe,
        }

        gname = self._guesser_name()
        if guesser_safe:
            self.log.append(
                f"Round {self.round_no}: {gname} guessed {self.guess} "
                f"({fingers_on_bowl} on bowl) — SAFE! 🎉"
            )
            # Mark safe
            p = self.get(guesser_pid)
            if p:
                p["safe"] = True
            self.active_order = [pid for pid in self.active_order if pid != guesser_pid]
            # Don't advance guesser_idx — next active player is already at same index
            if self.guesser_idx >= len(self.active_order) and self.active_order:
                self.guesser_idx = 0
        else:
            self.log.append(
                f"Round {self.round_no}: {gname} guessed {self.guess} "
                f"({fingers_on_bowl} on bowl) — wrong."
            )
            # Advance to next player in circle
            if self.active_order:
                self.guesser_idx = (self.guesser_idx + 1) % len(self.active_order)

        # Check win/lose condition
        if len(self.active_order) == 1:
            self.loser = self.active_order[0]
            loser_name = self.get(self.loser)
            lname = loser_name["name"] if loser_name else "?"
            self.log.append(f"💀 {lname} is the LOSER!")
            self.phase = "gameover"
        elif len(self.active_order) == 0:
            # Edge case: everyone safe simultaneously (shouldn't happen in normal play)
            self.phase = "gameover"
        else:
            self.phase = "reveal"

        return {"ok": True}

    def next_round(self) -> dict:
        """Advance from reveal to next countdown."""
        if self.phase != "reveal":
            return {"ok": False, "error": "Not in reveal phase."}
        # Guard: if somehow only 1 player remains, end the game now
        if len(self.active_order) <= 1:
            if self.active_order:
                self.loser = self.active_order[0]
            self.phase = "gameover"
            return {"ok": False, "error": "Game is already over."}
        self._begin_round()
        return {"ok": True}

    def remove_disconnected(self, pid: str) -> None:
        """Treat a disconnected mid-game player as safe and remove them."""
        p = self.get(pid)
        if p and not p["safe"]:
            p["safe"] = True
        if pid in self.active_order:
            idx = self.active_order.index(pid)
            self.active_order.remove(pid)
            # Adjust guesser_idx if needed
            if idx < self.guesser_idx:
                self.guesser_idx -= 1
            if self.active_order:
                self.guesser_idx = self.guesser_idx % len(self.active_order)
            else:
                self.guesser_idx = 0
        # Check if game should end
        if self.phase not in ("gameover", "waiting") and len(self.active_order) == 1:
            self.loser = self.active_order[0]
            self.phase = "gameover"
            p2 = self.get(self.loser)
            lname = p2["name"] if p2 else "?"
            self.log.append(f"💀 {lname} is the LOSER (others disconnected)!")
        elif self.phase not in ("gameover", "waiting") and len(self.active_order) == 0:
            self.phase = "gameover"

    def result(self) -> dict | None:
        """Returns loser info once gameover, else None."""
        if self.phase != "gameover" or self.loser is None:
            return None
        p = self.get(self.loser)
        if not p:
            return None
        return {"loser_pid": self.loser, "loser_uid": p["uid"], "loser_name": p["name"]}

    # ── state serialisation ──────────────────────────────────────────────────
    def state_for(self, pid: str) -> dict:
        """Full public state merged with this player's private view."""
        guesser_pid = self._guesser_pid()
        is_guesser = (pid == guesser_pid)

        players_out = []
        for p in self.players:
            entry = {
                "pid": p["pid"],
                "name": p["name"],
                "safe": p["safe"],
                "animal": p["animal"],
            }
            # Reveal choices only in reveal/gameover
            if self.phase in ("reveal", "gameover") and self.last_reveal:
                entry["choice"] = self.last_reveal["choices"].get(p["pid"], "keep")
            elif p["pid"] == pid:
                # Your own choice during countdown (visible to yourself only)
                entry["choice"] = self.choices.get(pid, None)
            else:
                # All other players (including guesser) are "hidden" until reveal
                entry["choice"] = "hidden" if p["pid"] in self.choices else None
            players_out.append(entry)

        state: dict = {
            "phase": self.phase,
            "you": pid,
            "round_no": self.round_no,
            "players": players_out,
            "active_pids": list(self.active_order),
            "guesser": guesser_pid,
            "countdown_deadline": self.countdown_deadline if self.phase == "countdown" else None,
            "guess_deadline": self.guess_deadline if self.phase == "guessing" else None,
            "log": self.log[-6:],
            # Absolute index of the first windowed entry, so the client can key
            # log rows by stable identity instead of sliding-window position.
            "log_base": max(0, len(self.log) - 6),
        }

        if self.phase in ("reveal", "gameover") and self.last_reveal:
            state["last_reveal"] = self.last_reveal
            state["guess"] = self.last_reveal.get("guess")
            state["fingers_on_bowl"] = self.last_reveal.get("count")
            state["guesser_safe"] = self.last_reveal.get("guesser_safe")

        if self.phase == "gameover":
            state["loser"] = self.loser

        # Private: your own submitted choice during countdown (all players including guesser)
        if self.phase == "countdown":
            state["your_choice"] = self.choices.get(pid)
        else:
            state["your_choice"] = None

        # Private: guesser's pre-submitted guess during countdown (None if not yet submitted)
        if self.phase == "countdown" and is_guesser:
            state["your_guess"] = self.guess
        else:
            state["your_guess"] = None

        # Is the active player count
        state["active_count"] = len(self.active_order)

        return state


# Animal options for finger tokens
ANIMAL_OPTIONS: list[str] = ["🐕", "🐱", "🦊", "🐼", "🐻", "🐰"]
