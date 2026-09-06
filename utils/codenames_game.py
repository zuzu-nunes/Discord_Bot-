"""Codenames-style party game engine for the Discord Activity.

Two teams (red / blue), each with one **spymaster** and one or more
**guessers**. 25 word cards sit on a 5x5 board. A hidden key card (visible only
to spymasters) marks each card as belonging to the starting team (9 cards), the
other team (8), a neutral bystander (7) or the lone assassin (1).

A spymaster gives a one-word clue plus a number; their guessers then tap cards
trying to reveal their own team's words. Revealing your own word lets you keep
going (up to number + 1 guesses); revealing a neutral or an enemy word ends the
turn (enemy reveals help the enemy); revealing the assassin loses the game
instantly. First team to reveal all of its words wins.

Pure game logic — no networking, no balances. The transport layer (the activity
API / a cog) drives it and credits any rewards. Conventions mirror
`utils/wavelength_table.py`: injectable rng, `state_for(pid)` hides the key from
guessers, and invalid actions return `{"ok": False, "error": ...}`.
"""

from __future__ import annotations

import random

from utils.codenames_words import WORDS

TEAMS = ("red", "blue")
BOARD_SIZE = 25
# Card colors on the key. STARTING team gets 9, OTHER team gets 8.
NEUTRAL = "neutral"
ASSASSIN = "assassin"
NEUTRAL_COUNT = 7
ASSASSIN_COUNT = 1
STARTING_TEAM_CARDS = 9
SECOND_TEAM_CARDS = 8


def _other(team: str) -> str:
    return "blue" if team == "red" else "red"


class CodenamesTable:
    def __init__(self, rng: random.Random | None = None):
        self.players: list[dict] = []  # {pid, name, uid, team, is_spymaster}
        self.phase = "setup"  # setup | clue | guessing | gameover
        self.board: list[dict] = []  # {word, color, revealed}
        self.turn_team: str | None = None
        self.starting_team: str | None = None
        self.clue: dict | None = None  # {word, number, guesses_left}
        self.winner: str | None = None
        self.assassin_hit = False
        self.log: list[str] = []
        # Monotonic counter bumped each time a fresh clue phase opens (game start +
        # every turn handover). The transport uses it as a stable key for the
        # spymaster clue timer so it re-arms per turn and a stale timer is ignored.
        self.turns_started = 0
        self._aborted = False
        self._rng = rng or random

    # ── seating / teams ──────────────────────────────────────────────────
    def get(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] == pid), None)

    def seat(self, pid: str, name: str, uid: int) -> dict:
        if self.phase != "setup":
            return {"ok": False, "error": "Game already started."}
        if self.get(pid):
            return {"ok": False, "error": "Already seated."}
        if len(self.players) >= 8:
            return {"ok": False, "error": "Table is full (max 8)."}
        self.players.append({
            "pid": pid, "name": name, "uid": uid,
            "team": None, "is_spymaster": False,
        })
        return {"ok": True}

    def set_team(self, pid: str, team: str) -> dict:
        if self.phase != "setup":
            return {"ok": False, "error": "Can only pick teams before the game starts."}
        if team not in TEAMS:
            return {"ok": False, "error": "Team must be 'red' or 'blue'."}
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You're not seated."}
        if seat["team"] != team and seat["is_spymaster"]:
            # Switching teams drops the spymaster role.
            seat["is_spymaster"] = False
        seat["team"] = team
        return {"ok": True}

    def set_spymaster(self, pid: str) -> dict:
        if self.phase != "setup":
            return {"ok": False, "error": "Can only pick spymasters before the game starts."}
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You're not seated."}
        if not seat["team"]:
            return {"ok": False, "error": "Pick a team first."}
        existing = next((p for p in self.players
                         if p["team"] == seat["team"] and p["is_spymaster"]
                         and p["pid"] != pid), None)
        if existing:
            return {"ok": False, "error": f"{existing['name']} is already {seat['team']}'s spymaster."}
        seat["is_spymaster"] = True
        return {"ok": True}

    def auto_teams(self) -> dict:
        """Randomly assign a balanced split with random spymasters per team."""
        if self.phase != "setup":
            return {"ok": False, "error": "Can only auto-team before the game starts."}
        if len(self.players) < 4:
            return {"ok": False, "error": "Need at least 4 players (2 per team)."}
        order = list(self.players)
        self._rng.shuffle(order)
        half = len(order) // 2
        for i, p in enumerate(order):
            p["team"] = "red" if i < half else "blue"
            p["is_spymaster"] = False
        for team in TEAMS:
            members = [p for p in self.players if p["team"] == team]
            self._rng.choice(members)["is_spymaster"] = True
        return {"ok": True}

    def _team_players(self, team: str) -> list[dict]:
        return [p for p in self.players if p["team"] == team]

    def _spymaster(self, team: str) -> dict | None:
        return next((p for p in self.players if p["team"] == team and p["is_spymaster"]), None)

    def _guessers(self, team: str) -> list[dict]:
        return [p for p in self.players if p["team"] == team and not p["is_spymaster"]]

    def _validate_setup(self) -> str | None:
        for team in TEAMS:
            members = self._team_players(team)
            if len(members) < 2:
                return f"Team {team} needs at least 2 players."
            if not self._spymaster(team):
                return f"Team {team} needs a spymaster."
            if not self._guessers(team):
                return f"Team {team} needs at least one guesser."
        return None

    # ── game lifecycle ───────────────────────────────────────────────────
    def start_game(self) -> dict:
        if self.phase != "setup":
            return {"ok": False, "error": "Game already started."}
        err = self._validate_setup()
        if err:
            return {"ok": False, "error": err}

        words = self._rng.sample(WORDS, BOARD_SIZE)
        self.starting_team = self._rng.choice(TEAMS)
        second = _other(self.starting_team)
        colors = (
            [self.starting_team] * STARTING_TEAM_CARDS
            + [second] * SECOND_TEAM_CARDS
            + [NEUTRAL] * NEUTRAL_COUNT
            + [ASSASSIN] * ASSASSIN_COUNT
        )
        self._rng.shuffle(colors)
        self.board = [
            {"word": w, "color": c, "revealed": False}
            for w, c in zip(words, colors)
        ]
        self.turn_team = self.starting_team
        self.phase = "clue"
        self.clue = None
        self.winner = None
        self.assassin_hit = False
        self.turns_started = 1
        self.log = [f"Game started — {self.starting_team} goes first."]
        return {"ok": True}

    def _remaining(self, team: str) -> int:
        return sum(1 for c in self.board if c["color"] == team and not c["revealed"])

    # ── clue phase ───────────────────────────────────────────────────────
    def give_clue(self, pid: str, word: str, number) -> dict:
        if self.phase != "clue":
            return {"ok": False, "error": "Not waiting for a clue right now."}
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You're not seated."}
        if seat["team"] != self.turn_team or not seat["is_spymaster"]:
            return {"ok": False, "error": "Only your team's spymaster gives the clue on its turn."}
        clue_word = str(word).strip()
        if not clue_word:
            return {"ok": False, "error": "Clue can't be empty."}
        if len(clue_word.split()) != 1:
            return {"ok": False, "error": "Clue must be a single word."}
        upper = clue_word.upper()
        for card in self.board:
            if not card["revealed"] and card["word"].upper() == upper:
                return {"ok": False, "error": "Clue can't be a word on the board."}
        try:
            num = int(number)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Number must be an integer 0-9."}
        if not (0 <= num <= 9):
            return {"ok": False, "error": "Number must be between 0 and 9."}
        self.clue = {
            "word": clue_word,
            "number": num,
            "guesses_left": num + 1,
        }
        self.phase = "guessing"
        self.log.append(f"{self.turn_team} spymaster: \"{clue_word}\" {num}")
        return {"ok": True}

    def skip_clue(self) -> bool:
        """Hand the turn to the other team because the current spymaster didn't
        give a clue in time. No-op unless we're actually waiting on a clue. The
        transport drives this from the per-turn clue timer."""
        if self.phase != "clue" or self.turn_team is None:
            return False
        self.log.append(f"{self.turn_team} spymaster ran out of time — turn skipped.")
        self._end_turn()
        return True

    # ── guessing phase ───────────────────────────────────────────────────
    def _end_turn(self) -> None:
        self.clue = None
        self.turn_team = _other(self.turn_team)
        self.phase = "clue"
        self.turns_started += 1

    def _check_win(self) -> bool:
        """Set winner/gameover if a team has all its words revealed. Returns True if game over."""
        for team in TEAMS:
            if self._remaining(team) == 0:
                self._finish(team)
                return True
        return False

    def _finish(self, winner: str) -> None:
        self.winner = winner
        self.phase = "gameover"
        self.clue = None
        self.turn_team = None
        self.log.append(f"{winner} wins!")

    def guess(self, pid: str, word_index) -> dict:
        if self.phase != "guessing":
            return {"ok": False, "error": "No clue to guess on right now."}
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You're not seated."}
        if seat["team"] != self.turn_team:
            return {"ok": False, "error": "It's not your team's turn."}
        if seat["is_spymaster"]:
            return {"ok": False, "error": "Spymasters don't guess."}
        try:
            idx = int(word_index)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Pick a valid card."}
        if not (0 <= idx < len(self.board)):
            return {"ok": False, "error": "Card index out of range."}
        card = self.board[idx]
        if card["revealed"]:
            return {"ok": False, "error": "That card is already revealed."}

        card["revealed"] = True
        team = seat["team"]
        color = card["color"]
        self.log.append(f"{team} revealed {card['word']} → {color}")

        if color == ASSASSIN:
            self.assassin_hit = True
            self._finish(_other(team))
            return {"ok": True, "color": color, "result": "assassin", "turn_ended": True}

        # A reveal of any team's word may complete a win (own words, or the
        # enemy's words via a mis-reveal that helps them).
        if self._check_win():
            return {"ok": True, "color": color, "result": "gameover", "turn_ended": True}

        if color == team:
            self.clue["guesses_left"] -= 1
            if self.clue["guesses_left"] <= 0:
                self._end_turn()
                return {"ok": True, "color": color, "result": "correct", "turn_ended": True}
            return {"ok": True, "color": color, "result": "correct", "turn_ended": False}

        # Neutral or enemy word — turn ends. Enemy reveal already counted toward
        # their remaining via the board state.
        self._end_turn()
        result = "enemy" if color in TEAMS else "neutral"
        return {"ok": True, "color": color, "result": result, "turn_ended": True}

    def pass_turn(self, pid: str) -> dict:
        if self.phase != "guessing":
            return {"ok": False, "error": "Nothing to pass right now."}
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You're not seated."}
        if seat["team"] != self.turn_team:
            return {"ok": False, "error": "It's not your team's turn."}
        if seat["is_spymaster"]:
            return {"ok": False, "error": "Spymasters don't pass — they give clues."}
        self.log.append(f"{seat['team']} passed.")
        self._end_turn()
        return {"ok": True}

    # ── leaving ──────────────────────────────────────────────────────────
    def remove(self, pid: str) -> dict:
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "Not seated."}
        if self.phase == "setup":
            self.players.remove(seat)
            return {"ok": True}
        if self.phase == "gameover":
            self.players.remove(seat)
            return {"ok": True}

        team = seat["team"]
        was_spymaster = seat["is_spymaster"]
        self.players.remove(seat)
        if was_spymaster:
            # A spymaster mid-game cannot be replaced — abort with no outcome.
            self._abort(f"{seat['name']} (spymaster) left — game aborted.")
            return {"ok": True, "aborted": True}
        if not self._guessers(team):
            # No guessers left on that team — abort.
            self._abort(f"{team} has no guessers left — game aborted.")
            return {"ok": True, "aborted": True}
        return {"ok": True}

    def _abort(self, reason: str) -> None:
        self._aborted = True
        self.phase = "gameover"
        self.winner = None
        self.clue = None
        self.turn_team = None
        self.log.append(reason)

    # ── results ──────────────────────────────────────────────────────────
    def result(self) -> dict | None:
        if self.phase != "gameover":
            return None
        if self._aborted or self.winner is None:
            return None
        winners = self._team_players(self.winner)
        losers = self._team_players(_other(self.winner))
        return {
            "winner_team": self.winner,
            "winner_uids": [p["uid"] for p in winners],
            "loser_uids": [p["uid"] for p in losers],
            "assassin_hit": self.assassin_hit,
        }

    # ── serialization ────────────────────────────────────────────────────
    def state_for(self, pid: str) -> dict:
        seat = self.get(pid)
        is_spymaster = bool(seat and seat["is_spymaster"])
        reveal_all = self.phase == "gameover"

        board = []
        for c in self.board:
            cell = {"word": c["word"], "revealed": c["revealed"]}
            if c["revealed"] or reveal_all:
                cell["color"] = c["color"]
            board.append(cell)

        teams = {}
        for team in TEAMS:
            teams[team] = [
                {
                    "pid": p["pid"], "name": p["name"],
                    "is_spymaster": p["is_spymaster"],
                    "is_you": p["pid"] == pid,
                }
                for p in self._team_players(team)
            ]

        st = {
            "phase": self.phase,
            "you": pid,
            "your_team": seat["team"] if seat else None,
            "your_role": ("spymaster" if is_spymaster else "guesser") if seat else None,
            "board": board,
            "teams": teams,
            "turn_team": self.turn_team,
            "clue": dict(self.clue) if self.clue else None,
            "remaining": {t: self._remaining(t) for t in TEAMS} if self.board else {t: 0 for t in TEAMS},
            "starting_team": self.starting_team,
            "winner": self.winner,
            "assassin_hit": self.assassin_hit,
            "log": list(self.log),
        }

        # Spymasters see the full key during play; everyone sees it at gameover.
        if is_spymaster or reveal_all:
            st["key"] = [c["color"] for c in self.board]
        if reveal_all and self.board:
            st["full_key"] = [c["color"] for c in self.board]
        return st
