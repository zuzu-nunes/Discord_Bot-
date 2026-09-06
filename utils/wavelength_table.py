"""Multiplayer Wavelength table for the Discord Activity.

Party-game flow (modeled on the board game): each round one player is the
**Psychic** — they see a hidden target on a 0-100 dial between two opposing
concepts (a spectrum card) and write a one-line clue. Everyone else dials in
where they think the clue sits.

Two modes (lobby setting; FFA is the default):

* ``ffa`` — every non-psychic guesses with their own dial. Guesses stay
  EDITABLE until all guessers have locked, then a **counter phase** opens:
  each guesser calls whether the true target is LEFT or RIGHT of their own
  locked dial (the board game's counter-guess, adapted per-player). A correct
  call is +1 point and bonus Bucks.

* ``teams`` — the board game proper (needs 2+ per team). The active team's
  guessers turn ONE shared dial together (live ``move_dial`` updates; any of
  them can ``lock_dial``). Then the opposing team votes LEFT/RIGHT of the
  locked dial — a correct majority steals a point (tie = no steal). A
  bullseye (4) skips the counter, exactly like the physical game; the
  catch-up rule applies — a trailing team that lands a 4 keeps the next turn.

Scoring uses the authentic 2|3|4|3|2 wedge: zone points per round race to
``MATCH_TARGET`` (10). First past the post wins the match (ties at the top =
sudden death, play on) and banks a Bucks bonus. Bucks remain the arcade
payout layer on top of the points race — see the constants below.

Pure game logic (no networking / no balances): cogs/activity_api.py handles
the WebSocket transport and credits rewards at reveal. House-funded (no
stake), like the trivia tables.
"""

from __future__ import annotations

import random
import re

from utils.wavelength_cards import SPECTRUM_CARDS

# The authentic wedge: 2|3|4|3|2. (max_dist, zone points) on the 0-100 dial.
ZONES: list[tuple[int, int]] = [(4, 4), (12, 3), (20, 2)]
ZONE_BAND = {4: "bullseye", 3: "hot", 2: "warm", 0: "cold"}

# Bucks layer (house-funded).
ZONE_BUCKS = {4: 200, 3: 120, 2: 60, 0: 0}          # ffa, per guesser
TEAM_ZONE_BUCKS = {4: 100, 3: 60, 2: 30, 0: 0}      # teams, per active member
COUNTER_BUCKS = 40                                   # correct L/R call (both modes)
PSYCHIC_PER_SCORER = 50   # ffa psychic: per guesser who landed a band
WIN_BONUS = 500           # ffa match winner
TEAM_WIN_BONUS = 300      # per member of the winning team

MATCH_TARGET = 10         # first to this many points wins the match
MAX_CLUE_LEN = 120
MIN_PER_TEAM = 2
MAX_CARD_REROLLS = 3      # Psychic re-draws of the spectrum card per clue round

# Back-compat aliases (max_dist, band name, bucks) — kept for tests/imports.
GUESS_BANDS: list[tuple[int, str, int]] = [
    (dist, ZONE_BAND[pts], ZONE_BUCKS[pts]) for dist, pts in ZONES
]
MISS_BAND = "cold"

# The whole game is communicating a number without saying it — block clues
# containing digits or spelled-out numbers/positions (cheap anti-farm guard).
_BANNED_CLUE = re.compile(
    r"\d|\b(zero|ten|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred"
    r"|left|right|middle|center|percent)\b",
    re.IGNORECASE,
)


def score_zone(dist: int) -> int:
    """Zone points (4/3/2/0) for a distance on the dial."""
    for max_dist, pts in ZONES:
        if dist <= max_dist:
            return pts
    return 0


def score_guess(guess: int, target: int) -> tuple[str, int]:
    """Back-compat helper: (band, bucks) for an ffa dial guess."""
    pts = score_zone(abs(int(guess) - int(target)))
    return ZONE_BAND[pts], ZONE_BUCKS[pts]


def counter_correct(side: str, guess: int, target: int) -> bool:
    """Was a LEFT/RIGHT call correct relative to a dial position? A dead-on
    guess counts as correct either way (you can't be wrong about a bullseye)."""
    if target == guess:
        return True
    return (side == "left") == (target < guess)


class WavelengthTable:
    def __init__(self, rng: random.Random | None = None):
        self.players: list[dict] = []
        self.mode = "ffa"  # ffa | teams
        self.state = "waiting"  # waiting | clue | guessing | counter | reveal | gameover
        self.round_no = 0
        self.psychic_idx = -1             # ffa rotation
        self.team_psychic_idx = [-1, -1]  # per-team rotation (teams mode)
        self.active_team = 0
        self.team_points = [0, 0]
        self.card: tuple[str, str] | None = None
        self.target: int | None = None
        self.clue: str | None = None
        self.rerolls_left = 0                 # psychic spectrum re-draws this round
        self.guesses: dict[str, int] = {}
        self.counters: dict[str, str] = {}   # pid -> "left"/"right"
        self.shared_dial = 50                # teams: the one live dial
        self.locked_dial: int | None = None  # teams: position at lock
        self.last: dict | None = None        # reveal payload of the finished round
        self.winner: dict | None = None      # gameover payload
        self._rng = rng or random

    # ── seating / teams ─────────────────────────────────────────────────
    def seat(self, pid: str, name: str, uid: int) -> None:
        # Auto-balance: join the smaller team (only matters in teams mode). On a
        # tie, pick a side at random — otherwise the same join order always pins
        # the same people to the same team. Teams can also be shuffled in the lobby.
        s0, s1 = self._team_size(0), self._team_size(1)
        team = 0 if s0 < s1 else 1 if s1 < s0 else self._rng.randint(0, 1)
        self.players.append({
            "pid": pid, "name": name, "uid": uid,
            "session_bucks": 0, "points": 0, "team": team,
        })

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] == pid), None)

    def pid_for_uid(self, uid: int) -> str | None:
        """The seat pid already held by this Discord user, if any.

        Used to rebind a reconnecting socket to its existing seat instead of
        appending a duplicate (which would inflate len(players) and corrupt
        the psychic rotation modulo)."""
        return next((p["pid"] for p in self.players if p["uid"] == uid), None)

    def _team_size(self, team: int) -> int:
        return sum(1 for p in self.players if p["team"] == team)

    def _team_members(self, team: int) -> list[dict]:
        return [p for p in self.players if p["team"] == team]

    def set_mode(self, mode: str) -> dict:
        if self.state not in ("waiting", "gameover", "reveal"):
            return {"ok": False, "error": "Finish the round before changing mode."}
        if mode not in ("ffa", "teams"):
            return {"ok": False, "error": "Unknown mode."}
        if mode != self.mode:
            self.mode = mode
            self._reset_match()
            self.state = "waiting"
        return {"ok": True}

    def switch_team(self, pid: str) -> dict:
        if self.mode != "teams":
            return {"ok": False, "error": "Not a team game."}
        if self.state not in ("waiting", "gameover", "reveal"):
            return {"ok": False, "error": "You can only switch teams between rounds."}
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You're not seated."}
        seat["team"] = 1 - seat["team"]
        return {"ok": True}

    def shuffle_teams(self) -> dict:
        """Randomly reassign everyone to two balanced teams (lobby/between-rounds
        only). Lets a group re-roll the split instead of being stuck with whoever
        join order happened to pair up."""
        if self.mode != "teams":
            return {"ok": False, "error": "Not a team game."}
        if self.state not in ("waiting", "gameover", "reveal"):
            return {"ok": False, "error": "You can only shuffle teams between rounds."}
        order = list(self.players)
        self._rng.shuffle(order)
        half = len(order) // 2
        for i, p in enumerate(order):
            p["team"] = 0 if i < half else 1
        return {"ok": True}

    def remove(self, pid: str) -> None:
        seat = self.get(pid)
        if not seat:
            return
        idx = self.players.index(seat)
        psychic = self.psychic() if self.state in ("clue", "guessing", "counter") else None
        was_psychic = bool(psychic and psychic["pid"] == pid)
        self.players.remove(seat)
        if self.mode == "ffa" and idx <= self.psychic_idx:
            self.psychic_idx -= 1
        self.guesses.pop(pid, None)
        self.counters.pop(pid, None)

        if self.state in ("clue", "guessing", "counter"):
            broken = was_psychic or len(self.players) < 2 or (
                self.mode == "teams" and
                (self._team_size(0) < MIN_PER_TEAM or self._team_size(1) < MIN_PER_TEAM)
            )
            if broken:
                # Round can't continue — abandon it unscored.
                self.state = "waiting"
                self.card = self.target = self.clue = None
                self.guesses = {}
                self.counters = {}
                self.locked_dial = None
            elif self.state == "guessing" and self.mode == "ffa" and self._all_guessed():
                self._open_counter()
            elif self.state == "counter" and self._all_countered():
                self._resolve()

    # ── round lifecycle ──────────────────────────────────────────────────
    def psychic(self) -> dict | None:
        if self.mode == "teams":
            members = self._team_members(self.active_team)
            i = self.team_psychic_idx[self.active_team]
            if members and 0 <= i < len(members):
                return members[i]
            return None
        if 0 <= self.psychic_idx < len(self.players):
            return self.players[self.psychic_idx]
        return None

    def can_start(self) -> bool:
        if self.state not in ("waiting", "reveal", "gameover"):
            return False
        if self.mode == "teams":
            return self._team_size(0) >= MIN_PER_TEAM and self._team_size(1) >= MIN_PER_TEAM
        return len(self.players) >= 2

    def _reset_match(self) -> None:
        self.round_no = 0
        self.psychic_idx = -1
        self.team_psychic_idx = [-1, -1]
        self.active_team = 0
        self.team_points = [0, 0]
        self.winner = None
        self.last = None
        for p in self.players:
            p["points"] = 0

    def start_round(self) -> bool:
        if not self.can_start():
            return False
        if self.state == "gameover":
            self._reset_match()  # "start" from the podium begins a fresh match
        self.round_no += 1
        if self.mode == "teams":
            # active_team was advanced at resolve (catch-up rule may pin it).
            members = self._team_members(self.active_team)
            self.team_psychic_idx[self.active_team] = \
                (self.team_psychic_idx[self.active_team] + 1) % len(members)
        else:
            self.psychic_idx = (self.psychic_idx + 1) % len(self.players)
        self.card = self._rng.choice(SPECTRUM_CARDS)
        self.target = self._rng.randint(0, 100)
        self.clue = None
        self.rerolls_left = MAX_CARD_REROLLS
        self.guesses = {}
        self.counters = {}
        self.shared_dial = 50
        self.locked_dial = None
        self.state = "clue"
        return True

    def reroll_card(self, pid: str) -> dict:
        """Psychic swaps the spectrum card for a fresh one (the target stays
        hidden and unchanged — you're hunting for a scale you can clue, not a
        new number). Capped at ``MAX_CARD_REROLLS`` per round to keep the pace."""
        if self.state != "clue":
            return {"ok": False, "error": "You can only reroll while writing the clue."}
        psychic = self.psychic()
        if not psychic or psychic["pid"] != pid:
            return {"ok": False, "error": "Only the Psychic can reroll the spectrum."}
        if self.rerolls_left <= 0:
            return {"ok": False, "error": "No rerolls left this round."}
        # Draw a different card so a reroll always visibly changes something.
        choices = [c for c in SPECTRUM_CARDS if c != self.card] or list(SPECTRUM_CARDS)
        self.card = self._rng.choice(choices)
        self.rerolls_left -= 1
        return {"ok": True}

    def skip_clue(self) -> bool:
        """Abandon a clue round (psychic timed out). The round is unscored;
        the next start_round() rotates the psychic seat as usual."""
        if self.state != "clue":
            return False
        self.state = "waiting"
        self.card = self.target = self.clue = None
        self.guesses = {}
        self.counters = {}
        self.locked_dial = None
        return True

    def submit_clue(self, pid: str, text: str) -> dict:
        if self.state != "clue":
            return {"ok": False, "error": "No clue is being written right now."}
        psychic = self.psychic()
        if not psychic or psychic["pid"] != pid:
            return {"ok": False, "error": "Only the Psychic writes the clue."}
        clue = " ".join(str(text).split())[:MAX_CLUE_LEN]
        if not clue:
            return {"ok": False, "error": "Clue can't be empty."}
        if _BANNED_CLUE.search(clue):
            return {"ok": False, "error": "No numbers or positions in the clue — that's the whole game!"}
        self.clue = clue
        self.state = "guessing"
        return {"ok": True}

    # ── guessing (ffa: per-player editable; teams: one shared dial) ──────
    def _guessers(self) -> list[dict]:
        psychic = self.psychic()
        pool = self._team_members(self.active_team) if self.mode == "teams" else self.players
        return [p for p in pool if not psychic or p["pid"] != psychic["pid"]]

    def submit_guess(self, pid: str, value) -> dict:
        if self.state != "guessing":
            return {"ok": False, "error": "No round is taking guesses right now."}
        if self.mode == "teams":
            return {"ok": False, "error": "Team games use the shared dial (move/lock)."}
        psychic = self.psychic()
        if psychic and psychic["pid"] == pid:
            return {"ok": False, "error": "The Psychic doesn't guess."}
        if not self.get(pid):
            return {"ok": False, "error": "You're not seated."}
        try:
            guess = max(0, min(100, int(value)))
        except (TypeError, ValueError):
            return {"ok": False, "error": "Guess must be a number 0-100."}
        # Editable lock: re-submitting overwrites until EVERYONE is locked in.
        self.guesses[pid] = guess
        if self._all_guessed():
            self._open_counter()
        return {"ok": True}

    def move_dial(self, pid: str, value) -> dict:
        if self.mode != "teams" or self.state != "guessing":
            return {"ok": False, "error": "No shared dial to move right now."}
        if not self._can_drive_dial(pid):
            return {"ok": False, "error": "Only the active team's guessers move the dial."}
        try:
            self.shared_dial = max(0, min(100, int(value)))
        except (TypeError, ValueError):
            return {"ok": False, "error": "Dial must be a number 0-100."}
        return {"ok": True}

    def lock_dial(self, pid: str) -> dict:
        if self.mode != "teams" or self.state != "guessing":
            return {"ok": False, "error": "No shared dial to lock right now."}
        if not self._can_drive_dial(pid):
            return {"ok": False, "error": "Only the active team's guessers lock the dial."}
        self.locked_dial = self.shared_dial
        # A bullseye blocks the counter-guess (board-game rule) — straight to reveal.
        if score_zone(abs(self.locked_dial - self.target)) == 4:
            self._resolve()
        else:
            self._open_counter()
        return {"ok": True}

    def _can_drive_dial(self, pid: str) -> bool:
        seat = self.get(pid)
        psychic = self.psychic()
        return bool(seat and seat["team"] == self.active_team and
                    (not psychic or psychic["pid"] != pid))

    def _all_guessed(self) -> bool:
        guessers = self._guessers()
        return bool(guessers) and all(p["pid"] in self.guesses for p in guessers)

    def time_out_guessing(self) -> bool:
        """Guess clock expired — resolve the round now instead of waiting forever
        on a staller. FFA: anyone who never submitted simply scores 0 (the
        resolver skips missing guesses). Teams: the shared dial locks wherever it
        currently sits. No counter phase — the round just moves on. The transport
        drives this from the guess timer."""
        if self.state != "guessing":
            return False
        if self.mode == "teams" and self.locked_dial is None:
            self.locked_dial = self.shared_dial
        self._resolve()
        return True

    # ── counter phase (the LEFT/RIGHT call) ──────────────────────────────
    def _open_counter(self) -> None:
        self.counters = {}
        self.state = "counter"

    def _counter_voters(self) -> list[dict]:
        if self.mode == "teams":
            return self._team_members(1 - self.active_team)
        return self._guessers()

    def submit_counter(self, pid: str, side) -> dict:
        if self.state != "counter":
            return {"ok": False, "error": "No counter-guess is open right now."}
        side = str(side).lower()
        if side not in ("left", "right"):
            return {"ok": False, "error": "Call left or right."}
        if not any(p["pid"] == pid for p in self._counter_voters()):
            return {"ok": False, "error": "You don't get a counter-call this round."}
        # Editable until everyone has called it.
        self.counters[pid] = side
        if self._all_countered():
            self._resolve()
        return {"ok": True}

    def _all_countered(self) -> bool:
        voters = self._counter_voters()
        return bool(voters) and all(p["pid"] in self.counters for p in voters)

    # ── resolution ───────────────────────────────────────────────────────
    def _resolve(self) -> None:
        if self.mode == "teams":
            self._resolve_teams()
        else:
            self._resolve_ffa()
        self._check_match_end()

    def _resolve_ffa(self) -> None:
        psychic = self.psychic()
        results = []
        scorers = 0
        for p in self._guessers():
            guess = self.guesses.get(p["pid"])
            if guess is None:
                continue
            dist = abs(guess - self.target)
            pts = score_zone(dist)
            side = self.counters.get(p["pid"])
            c_ok = bool(side and counter_correct(side, guess, self.target))
            bucks = ZONE_BUCKS[pts] + (COUNTER_BUCKS if c_ok else 0)
            round_pts = pts + (1 if c_ok else 0)
            if pts > 0:
                scorers += 1
            p["session_bucks"] += bucks
            p["points"] += round_pts
            results.append({
                "pid": p["pid"], "name": p["name"], "uid": p["uid"],
                "guess": guess, "dist": dist,
                "band": ZONE_BAND[pts], "zone": pts,
                "counter_side": side, "counter_ok": c_ok if side else None,
                "points": round_pts, "bucks": bucks,
            })
        psychic_bucks = PSYCHIC_PER_SCORER * scorers if psychic else 0
        if psychic:
            psychic["session_bucks"] += psychic_bucks
        self.last = {
            "round_no": self.round_no, "mode": "ffa",
            "card": {"left": self.card[0], "right": self.card[1]},
            "target": self.target, "clue": self.clue,
            "psychic": {"pid": psychic["pid"], "name": psychic["name"], "uid": psychic["uid"],
                        "bucks": psychic_bucks} if psychic else None,
            "results": sorted(results, key=lambda r: r["dist"]),
            "bonuses": [],
        }
        self.state = "reveal"

    def _resolve_teams(self) -> None:
        psychic = self.psychic()
        active, other = self.active_team, 1 - self.active_team
        dist = abs(self.locked_dial - self.target)
        zone = score_zone(dist)

        # Opposing team's L/R call: majority vote on the locked dial. Tie = no steal.
        votes = list(self.counters.values())
        team_call: str | None = None
        if votes and votes.count("left") != votes.count("right"):
            team_call = "left" if votes.count("left") > votes.count("right") else "right"
        call_ok = bool(team_call and counter_correct(team_call, self.locked_dial, self.target))

        trailing = self.team_points[active] < self.team_points[other]
        self.team_points[active] += zone
        if call_ok:
            self.team_points[other] += 1

        results = []
        for p in self._team_members(active):
            if psychic and p["pid"] == psychic["pid"]:
                continue
            bucks = TEAM_ZONE_BUCKS[zone]
            p["session_bucks"] += bucks
            results.append({
                "pid": p["pid"], "name": p["name"], "uid": p["uid"],
                "guess": self.locked_dial, "dist": dist,
                "band": ZONE_BAND[zone], "zone": zone,
                "counter_side": None, "counter_ok": None,
                "points": zone, "bucks": bucks, "team": active,
            })
        for p in self._team_members(other):
            side = self.counters.get(p["pid"])
            ok = bool(side and side == team_call and call_ok)
            bucks = COUNTER_BUCKS if ok else 0
            p["session_bucks"] += bucks
            results.append({
                "pid": p["pid"], "name": p["name"], "uid": p["uid"],
                "guess": None, "dist": None,
                "band": None, "zone": 0,
                "counter_side": side, "counter_ok": (side == team_call and call_ok) if side else None,
                "points": 1 if ok else 0, "bucks": bucks, "team": other,
            })
        psychic_bucks = TEAM_ZONE_BUCKS[zone] if psychic and zone > 0 else 0
        if psychic and psychic_bucks:
            psychic["session_bucks"] += psychic_bucks

        # Catch-up rule: a trailing team that lands the 4 keeps the next turn.
        self.active_team = active if (zone == 4 and trailing) else other

        self.last = {
            "round_no": self.round_no, "mode": "teams",
            "card": {"left": self.card[0], "right": self.card[1]},
            "target": self.target, "clue": self.clue,
            "psychic": {"pid": psychic["pid"], "name": psychic["name"], "uid": psychic["uid"],
                        "bucks": psychic_bucks, "team": active} if psychic else None,
            "results": results,
            "team_round": {
                "team": active, "locked_dial": self.locked_dial, "zone": zone,
                "team_call": team_call, "call_ok": call_ok,
                "catch_up": zone == 4 and trailing,
                "team_points": list(self.team_points),
            },
            "bonuses": [],
        }
        self.state = "reveal"

    def _check_match_end(self) -> None:
        """First past MATCH_TARGET wins; ties at the top = sudden death (play on)."""
        bonuses: list[dict] = []
        if self.mode == "teams":
            a, b = self.team_points
            if max(a, b) >= MATCH_TARGET and a != b:
                team = 0 if a > b else 1
                self.winner = {"kind": "team", "team": team,
                               "points": self.team_points[team],
                               "names": [p["name"] for p in self._team_members(team)]}
                for p in self._team_members(team):
                    p["session_bucks"] += TEAM_WIN_BONUS
                    bonuses.append({"pid": p["pid"], "uid": p["uid"], "name": p["name"],
                                    "bucks": TEAM_WIN_BONUS})
                self.state = "gameover"
            elif max(a, b) >= MATCH_TARGET:
                self.last["sudden_death"] = True
        else:
            top = max((p["points"] for p in self.players), default=0)
            leaders = [p for p in self.players if p["points"] == top]
            if top >= MATCH_TARGET and len(leaders) == 1:
                w = leaders[0]
                self.winner = {"kind": "player", "pid": w["pid"], "name": w["name"],
                               "uid": w["uid"], "points": w["points"]}
                w["session_bucks"] += WIN_BONUS
                bonuses.append({"pid": w["pid"], "uid": w["uid"], "name": w["name"],
                                "bucks": WIN_BONUS})
                self.state = "gameover"
            elif top >= MATCH_TARGET:
                self.last["sudden_death"] = True
        if self.last is not None:
            self.last["bonuses"] = bonuses
            self.last["gameover"] = self.winner

    # ── serialization ─────────────────────────────────────────────────────
    def state_for(self, pid: str) -> dict:
        in_round = self.state in ("clue", "guessing", "counter")
        psychic = self.psychic() if in_round else None
        is_psychic = bool(psychic and psychic["pid"] == pid)
        me = self.get(pid)
        st = {
            "state": self.state,
            "mode": self.mode,
            "match_target": MATCH_TARGET,
            "round_no": self.round_no,
            "you": pid,
            "players": [
                {
                    "pid": p["pid"], "name": p["name"], "uid": p["uid"],
                    "is_psychic": bool(psychic and p["pid"] == psychic["pid"]),
                    "guessed": p["pid"] in self.guesses,
                    "countered": p["pid"] in self.counters,
                    "session_bucks": p["session_bucks"],
                    "points": p["points"],
                    "team": p["team"] if self.mode == "teams" else None,
                }
                for p in self.players
            ],
            "can_start": self.can_start(),
            "your_role": "psychic" if is_psychic else "guesser",
        }
        if self.mode == "teams":
            st["team_points"] = list(self.team_points)
            st["your_team"] = me["team"] if me else None
            if in_round:
                st["active_team"] = self.active_team
        if in_round and self.card:
            st["card"] = {"left": self.card[0], "right": self.card[1]}
            st["clue"] = self.clue
            if is_psychic:
                # The hidden target — for the Psychic's eyes only.
                st["target"] = self.target
                if self.state == "clue":
                    st["rerolls_left"] = self.rerolls_left
            if self.state == "guessing":
                if self.mode == "teams":
                    st["shared_dial"] = self.shared_dial
                    st["can_move"] = self._can_drive_dial(pid)
                else:
                    st["your_guess"] = self.guesses.get(pid)
                    st["can_edit"] = True  # editable until the last lock flips the phase
            if self.state == "counter":
                voters = {p["pid"] for p in self._counter_voters()}
                st["counter"] = {
                    "you_vote": pid in voters,
                    "your_call": self.counters.get(pid),
                    "your_guess": self.guesses.get(pid),
                    "locked_dial": self.locked_dial,  # teams; None in ffa
                }
        if self.state in ("reveal", "gameover"):
            st["last"] = self.last
        if self.state == "gameover":
            st["winner"] = self.winner
        return st
