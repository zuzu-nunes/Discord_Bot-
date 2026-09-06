"""Imposter (Spyfall-style) party-game engine for the Discord Activity.

Pure game logic (no networking / no balances). 3-8 players sit at a table. Each
round one random player becomes the **Imposter** (they get no location, only the
public list of all locations); everyone else learns the secret location plus a
distinct role from the card. Discussion happens in voice — the engine tracks the
phase only, never a timer. Crew try to sniff out the Imposter; the Imposter
tries to blend in or correctly guess the location.

Win conditions:
  * Crew vote out the Imposter → Imposter gets a last-chance location guess
    (classic Spyfall). Right guess steals the win; wrong → crew win.
  * Crew vote out an innocent (or tie/no-ejection) → Imposter wins.
  * Imposter may guess the location at any time during discussion:
    right → Imposter wins; wrong → crew win (self-destruct).
  * Imposter leaves mid-round → crew win ("imposter fled").

cogs/activity_api.py handles the WebSocket transport and pays the pot at reveal:
Imposter win → Imposter takes the pot; crew win → crew split it evenly, with the
remainder going to the player who called the deciding vote (the vote_caller).

Conventions mirror utils/wavelength_table.py: pure logic, injectable rng,
`state_for(pid)` hides secret info, and invalid actions return
`{"ok": False, "error": ...}`.
"""

from __future__ import annotations

import random

from utils.imposter_cards import ALL_LOCATIONS, LOCATION_CARDS

MIN_PLAYERS = 3
MAX_PLAYERS = 8


class ImposterTable:
    def __init__(self, rng: random.Random | None = None):
        self.players: list[dict] = []
        # waiting | discussion | voting | last_guess | reveal
        self.state = "waiting"
        self.round_no = 0
        self._rng = rng or random
        self.card: dict | None = None
        self.location: str | None = None
        self.imposter_pid: str | None = None
        self.votes: dict[str, str] = {}       # voter_pid -> target_pid
        self.vote_caller: str | None = None    # pid who called the deciding vote
        self.last: dict | None = None          # reveal payload of the finished round
        self.events: list[str] = []            # human-readable event log

    # ── seating ─────────────────────────────────────────────────────────
    def seat(self, pid: str, name: str, uid: int) -> dict:
        if self.state != "waiting":
            return {"ok": False, "error": "Can't join mid-round."}
        if self.get(pid):
            return {"ok": False, "error": "Already seated."}
        if len(self.players) >= MAX_PLAYERS:
            return {"ok": False, "error": f"Table is full ({MAX_PLAYERS} max)."}
        self.players.append({
            "pid": pid, "name": name, "uid": uid,
            "role": None, "is_imposter": False,
        })
        self._log(f"{name} sat down.")
        return {"ok": True}

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] == pid), None)

    def remove(self, pid: str) -> dict:
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "Not seated."}
        in_round = self.state in ("discussion", "voting", "last_guess")
        was_imposter = in_round and pid == self.imposter_pid
        self.players.remove(seat)
        self.votes.pop(pid, None)
        # Drop any votes cast *at* the departed player.
        for voter, target in list(self.votes.items()):
            if target == pid:
                self.votes.pop(voter, None)
        if self.vote_caller == pid:
            self.vote_caller = None
        self._log(f"{seat['name']} left the table.")

        if in_round:
            if was_imposter:
                self._finish("crew_win", "imposter_fled")
            elif len(self.players) < MIN_PLAYERS:
                self._abort()
            elif self.state == "voting" and self._all_voted():
                self._tally()
        return {"ok": True}

    # ── round lifecycle ──────────────────────────────────────────────────
    def can_start(self) -> bool:
        return self.state in ("waiting", "reveal") and MIN_PLAYERS <= len(self.players) <= MAX_PLAYERS

    def start_round(self) -> dict:
        if not self.can_start():
            return {"ok": False, "error": "Need 3-8 players and no active round."}
        self.round_no += 1
        self.card = self._rng.choice(LOCATION_CARDS)
        self.location = self.card["location"]
        self.votes = {}
        self.vote_caller = None
        self.last = None
        self.events = []

        imposter = self._rng.choice(self.players)
        self.imposter_pid = imposter["pid"]
        roles = list(self.card["roles"])
        self._rng.shuffle(roles)
        for p in self.players:
            if p["pid"] == self.imposter_pid:
                p["is_imposter"] = True
                p["role"] = None
            else:
                p["is_imposter"] = False
                p["role"] = roles.pop()
        self.state = "discussion"
        self._log(f"Round {self.round_no} began at the {self.location}.")
        return {"ok": True}

    def call_vote(self, pid: str) -> dict:
        if self.state != "discussion":
            return {"ok": False, "error": "Can only call a vote during discussion."}
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You're not seated."}
        self.state = "voting"
        self.vote_caller = pid
        self.votes = {}
        self._log(f"{seat['name']} called a vote.")
        return {"ok": True}

    def vote(self, pid: str, target_pid: str) -> dict:
        if self.state != "voting":
            return {"ok": False, "error": "No vote is in progress."}
        voter = self.get(pid)
        if not voter:
            return {"ok": False, "error": "You're not seated."}
        if pid == target_pid:
            return {"ok": False, "error": "You can't vote for yourself."}
        if not self.get(target_pid):
            return {"ok": False, "error": "That player isn't seated."}
        self.votes[pid] = target_pid
        self._log(f"{voter['name']} voted.")
        if self._all_voted():
            self._tally()
        return {"ok": True}

    def guess_location(self, pid: str, location: str) -> dict:
        """Imposter guesses the location. Valid during discussion (self-destruct
        gamble) or last_guess (after being accused)."""
        if self.state not in ("discussion", "last_guess"):
            return {"ok": False, "error": "Can't guess the location right now."}
        if pid != self.imposter_pid:
            return {"ok": False, "error": "Only the Imposter can guess the location."}
        if location not in ALL_LOCATIONS:
            return {"ok": False, "error": "Not a valid location from the list."}
        correct = location == self.location
        if self.state == "discussion":
            if correct:
                self._finish("imposter_win", "guessed_location")
            else:
                self._finish("crew_win", "failed_guess")
        else:  # last_guess — accused imposter's last chance
            if correct:
                self._finish("imposter_win", "guessed_location")
            else:
                self._finish("crew_win", "caught")
        return {"ok": True}

    # ── internals ─────────────────────────────────────────────────────────
    def _all_voted(self) -> bool:
        return bool(self.players) and all(p["pid"] in self.votes for p in self.players)

    def _tally(self) -> None:
        counts: dict[str, int] = {}
        for target in self.votes.values():
            counts[target] = counts.get(target, 0) + 1
        if not counts:
            self._finish("imposter_win", "survived_vote")
            return
        top = max(counts.values())
        leaders = [pid for pid, c in counts.items() if c == top]
        if len(leaders) != 1:
            # Tie → no ejection → imposter survives and wins.
            self._finish("imposter_win", "survived_vote")
            return
        accused = leaders[0]
        accused_seat = self.get(accused)
        name = accused_seat["name"] if accused_seat else "Someone"
        if accused == self.imposter_pid:
            # Caught — but the imposter gets a last-chance location guess.
            self.state = "last_guess"
            self._log(f"{name} was accused — and IS the Imposter! Last guess...")
        else:
            self._finish("imposter_win", "wrong_accusation")
            self._log(f"{name} was wrongly accused. The Imposter wins.")

    def _finish(self, outcome: str, reason: str) -> None:
        imposter = self.get(self.imposter_pid)
        self.last = {
            "round_no": self.round_no,
            "imposter_pid": self.imposter_pid,
            "imposter_name": imposter["name"] if imposter else None,
            "imposter_uid": imposter["uid"] if imposter else None,
            "location": self.location,
            "outcome": outcome,
            "reason": reason,
            "vote_caller": self.vote_caller,
        }
        self.state = "reveal"
        self._log(f"Round over: {outcome} ({reason}).")

    def _abort(self) -> None:
        self.state = "waiting"
        self.card = None
        self.location = None
        self.imposter_pid = None
        self.votes = {}
        self.vote_caller = None
        self.last = None
        for p in self.players:
            p["role"] = None
            p["is_imposter"] = False
        self._log("Round aborted — too few players.")

    def _log(self, msg: str) -> None:
        self.events.append(msg)
        if len(self.events) > 50:
            self.events = self.events[-50:]

    # ── results / serialization ─────────────────────────────────────────
    def result(self) -> dict | None:
        """Payout payload for the cog, or None if no resolved round."""
        if not self.last:
            return None
        imposter_uid = self.last["imposter_uid"]
        crew_uids = [p["uid"] for p in self.players if p["pid"] != self.last["imposter_pid"]]
        return {
            "outcome": self.last["outcome"],
            "imposter_uid": imposter_uid,
            "crew_uids": crew_uids,
            "vote_caller": self.last["vote_caller"],
        }

    def state_for(self, pid: str) -> dict:
        in_round = self.state in ("discussion", "voting", "last_guess")
        you = self.get(pid)
        your_role: object = None
        if in_round and you:
            if you["is_imposter"]:
                your_role = "imposter"
            else:
                your_role = {"location": self.location, "role": you["role"]}
        st = {
            "state": self.state,
            "round_no": self.round_no,
            "you": pid,
            "players": [
                {
                    "pid": p["pid"], "name": p["name"], "uid": p["uid"],
                    "has_voted": p["pid"] in self.votes,
                }
                for p in self.players
            ],
            "your_role": your_role,
            "all_locations": ALL_LOCATIONS,
            "votes_cast": len(self.votes),
            "can_start": self.can_start(),
            "events": list(self.events),
        }
        if self.state == "reveal":
            st["reveal"] = self.last
        return st
