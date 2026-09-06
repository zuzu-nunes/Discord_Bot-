"""Two-player Cribbage engine for the Discord Activity (classic, race to 121).

Pure game logic (no networking / no balance changes); the cog (cogs/activity_api.py)
handles WebSocket transport and money (a stake pot — winner takes both stakes,
skunk noted for a possible bonus). Mirrors the conventions of
``utils/xtreme_table.py`` and ``utils/xtreme_holdem_game.py``:

- Cards are ``{"rank": "A".."K"/"10", "suit": "♠♥♦♣"}`` dicts.
- Seats are dicts (``pid``, ``name``, ``uid``, ...).
- ``state_for(pid)`` serializes the public state and hides private info (the
  opponent's hand and the undealt deck).
- Invalid actions return ``{"ok": False, "error": ...}``.

Flow per hand:
  start_hand -> deal 6 each -> "discard" (each player discards exactly 2 to the
  crib, dealer owns it) -> cut a starter (Jack = dealer pegs 2, "his heels") ->
  "pegging" (the play) -> "show" (non-dealer hand, dealer hand, crib) -> next
  hand, or "gameover" the instant a player reaches 121.

Scoring order matters for win-by-pegging: heels -> pegging events in sequence ->
non-dealer show -> dealer show -> crib. We check for 121 after every scoring
event and end the game immediately if reached.

Go handling: ``play_card`` is the only move. If a player has no card that keeps
the running count <= 31 it is NOT their turn to choose — the engine auto-handles
"go" (the turn passes, and when neither can play the last-card/31 points are
awarded and the count resets). ``must_say_go(pid)`` is exposed for clients but
no explicit ``say_go`` call is required.
"""

from __future__ import annotations

import random

RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]
SUITS = ["♠", "♥", "♦", "♣"]

WINNING_SCORE = 121
SKUNK_LINE = 91  # loser below this at game's end is "skunked"


def _rank_index(rank: str) -> int:
    """0-based ordinal of a rank for run detection (A=0 .. K=12)."""
    return RANKS.index(rank)


def card_value(card: dict) -> int:
    """Pegging/fifteen value: A=1, 2-9 face value, 10/J/Q/K = 10."""
    rank = card["rank"]
    if rank == "A":
        return 1
    if rank in ("10", "J", "Q", "K"):
        return 10
    return int(rank)


def _combinations(items, k):
    """All k-combinations of a list (small N — hands are 5 cards)."""
    n = len(items)
    if k > n:
        return
    idx = list(range(k))
    while True:
        yield [items[i] for i in idx]
        for i in reversed(range(k)):
            if idx[i] != i + n - k:
                break
        else:
            return
        idx[i] += 1
        for j in range(i + 1, k):
            idx[j] = idx[j - 1] + 1


# ── hand scoring (the show) ──────────────────────────────────────────────
def score_hand(hand: list[dict], starter: dict, is_crib: bool = False) -> tuple[int, list[str]]:
    """Score a 4-card hand + starter (classic cribbage 'show' scoring).

    Returns ``(total, breakdown)`` where breakdown is a list of human strings.
    The crib differs only in the flush rule (crib needs all five same suit).
    """
    cards = list(hand) + [starter]
    total = 0
    breakdown: list[str] = []

    # Fifteens: any subset summing to 15 scores 2.
    fifteens = 0
    for size in range(2, 6):
        for combo in _combinations(cards, size):
            if sum(card_value(c) for c in combo) == 15:
                fifteens += 1
    if fifteens:
        pts = fifteens * 2
        total += pts
        breakdown.append(f"{fifteens} fifteen(s) for {pts}")

    # Pairs: each pair of equal-rank cards scores 2.
    pair_pts = 0
    rank_counts: dict[str, int] = {}
    for c in cards:
        rank_counts[c["rank"]] = rank_counts.get(c["rank"], 0) + 1
    for cnt in rank_counts.values():
        if cnt >= 2:
            pair_pts += (cnt * (cnt - 1) // 2) * 2
    if pair_pts:
        total += pair_pts
        breakdown.append(f"pairs for {pair_pts}")

    # Runs: longest run of consecutive ranks (length >= 3), times multiplicity.
    run_pts = _score_runs(rank_counts)
    if run_pts:
        total += run_pts
        breakdown.append(f"run(s) for {run_pts}")

    # Flush: 4 in hand (starter not required, +1 if starter matches);
    # crib needs all five the same suit.
    flush_pts = _score_flush(hand, starter, is_crib)
    if flush_pts:
        total += flush_pts
        breakdown.append(f"flush for {flush_pts}")

    # Nobs: Jack in hand matching the starter's suit scores 1.
    for c in hand:
        if c["rank"] == "J" and c["suit"] == starter["suit"]:
            total += 1
            breakdown.append("nobs for 1")
            break

    return total, breakdown


def _score_runs(rank_counts: dict[str, int]) -> int:
    """Score runs from a rank->count map (handles double/triple/quad runs)."""
    present = sorted((_rank_index(r) for r in rank_counts), key=lambda i: i)
    best = 0
    # Find maximal consecutive sequences; a run of length>=3 scores
    # length * product(multiplicities of its ranks).
    i = 0
    while i < len(present):
        j = i
        while j + 1 < len(present) and present[j + 1] == present[j] + 1:
            j += 1
        run_len = j - i + 1
        if run_len >= 3:
            mult = 1
            for k in range(i, j + 1):
                rank = RANKS[present[k]]
                mult *= rank_counts[rank]
            best += run_len * mult
        i = j + 1
    return best


def _score_flush(hand: list[dict], starter: dict, is_crib: bool) -> int:
    suits = {c["suit"] for c in hand}
    if len(suits) != 1:
        return 0
    hand_suit = next(iter(suits))
    if is_crib:
        # Crib only counts a flush if the starter matches too (all five).
        return 5 if starter["suit"] == hand_suit else 0
    # Regular hand: 4 for the four-card flush, +1 if the starter matches.
    return 5 if starter["suit"] == hand_suit else 4


class CribbageSeat:
    """A player's seat. Mutable dict-like via attributes for test injection."""

    def __init__(self, pid: str, name: str, uid: int):
        self.pid = pid
        self.name = name
        self.uid = uid
        self.score = 0
        self.hand: list[dict] = []        # current 4-card hand (after discard)
        self.dealt: list[dict] = []       # the 6 dealt cards (pre-discard)
        self.played: list[dict] = []      # cards this seat has played in pegging

    def as_public(self) -> dict:
        return {"pid": self.pid, "name": self.name, "score": self.score}


class CribbageGame:
    """Classic head-to-head cribbage, race to 121.

    Public API (driven by the WS cog):
      seat(pid, name, uid) / get(pid) / remove(pid)
      start_hand()
      discard(pid, [i, j])
      play_card(pid, index)   (auto-go; must_say_go(pid) for clients)
      state_for(pid)
      result()  (at gameover)
    """

    def __init__(self, stake: int, rng: random.Random | None = None):
        self.stake = int(stake)
        self._rng = rng or random
        self.seats: list[CribbageSeat] = []

        self.phase = "waiting"  # waiting | discard | pegging | show | gameover
        self.hand_no = 0
        self.dealer_pid: str | None = None
        self.crib: list[dict] = []
        self.deck: list[dict] = []
        self.starter: dict | None = None

        # Pegging state.
        self.count = 0                     # running count this segment (<=31)
        self.pile: list[dict] = []         # cards played in the CURRENT segment
        self.play_history: list[dict] = [] # every card played this hand (ordered)
        self.turn_pid: str | None = None
        self.go_said: set[str] = set()     # pids who have said "go" this segment

        self.log: list[str] = []           # per-event score log strings
        self.winner_pid: str | None = None
        self.skunk = False

    # ── seating ─────────────────────────────────────────────────────────
    def seat(self, pid: str, name: str, uid: int) -> dict:
        if self.get(pid):
            return {"ok": False, "error": "Already seated."}
        if len(self.seats) >= 2:
            return {"ok": False, "error": "Table is full (2 players)."}
        self.seats.append(CribbageSeat(pid, name, int(uid)))
        return {"ok": True}

    def get(self, pid: str) -> CribbageSeat | None:
        return next((s for s in self.seats if s.pid == pid), None)

    def remove(self, pid: str) -> dict | None:
        seat = self.get(pid)
        if not seat:
            return None
        self.seats.remove(seat)
        return seat.as_public()

    def _opponent(self, pid: str) -> CribbageSeat | None:
        return next((s for s in self.seats if s.pid != pid), None)

    # ── hand lifecycle ───────────────────────────────────────────────────
    def can_start(self) -> bool:
        return len(self.seats) == 2 and self.phase in ("waiting", "show")

    def start_hand(self) -> dict:
        if len(self.seats) != 2:
            return {"ok": False, "error": "Need exactly 2 players."}
        if self.phase not in ("waiting", "show"):
            return {"ok": False, "error": "A hand is already in progress."}
        if self.winner_pid is not None:
            return {"ok": False, "error": "Game is over."}

        self.hand_no += 1
        # Dealer: random on the first hand, then alternates.
        if self.dealer_pid is None:
            self.dealer_pid = self._rng.choice(self.seats).pid
        else:
            self.dealer_pid = self._opponent(self.dealer_pid).pid

        self.deck = [{"rank": rk, "suit": s} for s in SUITS for rk in RANKS]
        self._rng.shuffle(self.deck)
        for s in self.seats:
            s.dealt = [self.deck.pop() for _ in range(6)]
            s.hand = []
            s.played = []
        self.crib = []
        self.starter = None
        self.count = 0
        self.pile = []
        self.play_history = []
        self.go_said = set()
        self.turn_pid = None
        self.log = []
        self.phase = "discard"
        return {"ok": True, "dealer": self.dealer_pid}

    # ── discard phase ────────────────────────────────────────────────────
    def discard(self, pid: str, indexes: list[int]) -> dict:
        if self.phase != "discard":
            return {"ok": False, "error": "Not in the discard phase."}
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You are not seated."}
        if seat.hand:
            return {"ok": False, "error": "You have already discarded."}
        if not isinstance(indexes, (list, tuple)) or len(indexes) != 2:
            return {"ok": False, "error": "Discard exactly 2 cards."}
        if len(set(indexes)) != 2:
            return {"ok": False, "error": "Cannot discard the same card twice."}
        if any(not isinstance(i, int) or i < 0 or i >= len(seat.dealt) for i in indexes):
            return {"ok": False, "error": "Invalid card index."}

        to_crib = [seat.dealt[i] for i in indexes]
        seat.hand = [c for k, c in enumerate(seat.dealt) if k not in indexes]
        self.crib.extend(to_crib)

        # When both players have discarded, cut the starter and begin pegging.
        if all(s.hand for s in self.seats):
            self._cut_starter()
        return {"ok": True}

    def _cut_starter(self) -> None:
        self.starter = self.deck.pop()
        # His heels: if the cut is a Jack, the dealer pegs 2 immediately.
        if self.starter["rank"] == "J":
            dealer = self.get(self.dealer_pid)
            self._award(dealer, 2, f"{dealer.name} pegs 2 for his heels")
            if self.winner_pid is not None:
                return
        self.phase = "pegging"
        # Non-dealer leads the play.
        self.turn_pid = self._opponent(self.dealer_pid).pid

    # ── pegging (the play) ───────────────────────────────────────────────
    def _seat_pegging_cards(self, seat: CribbageSeat) -> list[dict]:
        """Cards still in this seat's hand that have not yet been played."""
        return [c for c in seat.hand if c not in seat.played]

    def _can_play(self, seat: CribbageSeat) -> bool:
        """True if the seat has any card playable under the 31 cap."""
        return any(self.count + card_value(c) <= 31 for c in self._seat_pegging_cards(seat))

    def must_say_go(self, pid: str) -> bool:
        """Client helper: True if it's this seat's turn but it has no legal card."""
        if self.phase != "pegging" or self.turn_pid != pid:
            return False
        return not self._can_play(self.get(pid))

    def _all_cards_played(self) -> bool:
        return all(len(s.played) == len(s.hand) for s in self.seats)

    def play_card(self, pid: str, index: int) -> dict:
        if self.phase != "pegging":
            return {"ok": False, "error": "Not in the pegging phase."}
        if self.turn_pid != pid:
            return {"ok": False, "error": "It is not your turn."}
        seat = self.get(pid)
        if seat is None:
            return {"ok": False, "error": "You are not seated."}

        remaining = self._seat_pegging_cards(seat)
        # If the player can't legally play, this is an auto-go situation.
        if not self._can_play(seat):
            return {"ok": False, "error": "You have no legal card (go)."}

        if not isinstance(index, int) or index < 0 or index >= len(seat.hand):
            return {"ok": False, "error": "Invalid card index."}
        card = seat.hand[index]
        if card in seat.played:
            return {"ok": False, "error": "Card already played."}
        if self.count + card_value(card) > 31:
            return {"ok": False, "error": "That card would exceed 31."}

        seat.played.append(card)
        self.pile.append(card)
        self.play_history.append(card)
        self.count += card_value(card)
        # A play clears this player's standing "go" (they were able to play).
        self.go_said.discard(pid)

        self._score_play(seat, card)
        if self.winner_pid is not None:
            return {"ok": True}

        # 31 exactly ends the segment and resets the count.
        if self.count == 31:
            self._reset_segment(last_player=None)
            return {"ok": True}

        if self._all_cards_played():
            # Last card of the hand: award the last-card point, then go to show.
            self._award_last_card(seat)
            if self.winner_pid is not None:
                return {"ok": True}
            self._begin_show()
            return {"ok": True}

        # Pass the turn; if the opponent can't play, auto-resolve go(s).
        self.turn_pid = self._opponent(pid).pid
        self._advance_after_play()
        return {"ok": True}

    def _advance_after_play(self) -> None:
        """After a normal play, hand off the turn. If neither player can play
        (everyone is on a go), award the last-card point and reset the segment."""
        # Loop because a go can cascade: the turn may bounce until someone plays.
        while True:
            if self.phase != "pegging" or self.winner_pid is not None:
                return
            cur = self.get(self.turn_pid)
            if self._can_play(cur):
                return  # current player has a legal move — wait for input
            # Current player must "go".
            self.go_said.add(self.turn_pid)
            other = self._opponent(self.turn_pid)
            if self._can_play(other):
                # Turn passes to the player who can still play.
                self.turn_pid = other.pid
                continue
            # Neither can play: the last player to lay a card scores the go.
            last_player = self.get(self._last_player_pid())
            self._award_last_card(last_player, go=True)
            if self.winner_pid is not None:
                return
            self._reset_segment(last_player=last_player)
            return

    def _last_player_pid(self) -> str | None:
        if not self.pile:
            return None
        last = self.pile[-1]
        for s in self.seats:
            if last in s.played:
                return s.pid
        return None

    def _award_last_card(self, seat: CribbageSeat, go: bool = False) -> None:
        """Award the last-card point (1), unless the segment ended on exactly 31
        (handled separately as 2 for 31). Then check for hand completion."""
        if self.count == 31:
            # 31 is scored in _score_play; no extra last-card point.
            return
        self._award(seat, 1, f"{seat.name} pegs 1 for last card")

    def _reset_segment(self, last_player: CribbageSeat | None) -> None:
        """Reset the running count for a new segment (after 31 or a double-go).
        If the whole hand is done, move to the show; otherwise the player who did
        NOT play the last card leads the next segment (per standard play)."""
        self.count = 0
        self.pile = []
        self.go_said = set()
        if self._all_cards_played():
            self._begin_show()
            return
        # The opponent of whoever played last leads the next segment.
        last_pid = self._last_player_pid_in_history()
        if last_pid is not None:
            self.turn_pid = self._opponent(last_pid).pid
        # Skip a player who has no cards left at all.
        cur = self.get(self.turn_pid)
        if cur and not self._seat_pegging_cards(cur):
            self.turn_pid = self._opponent(self.turn_pid).pid
        self._advance_after_play()

    def _last_player_pid_in_history(self) -> str | None:
        if not self.play_history:
            return None
        last = self.play_history[-1]
        for s in self.seats:
            if last in s.played:
                return s.pid
        return None

    def _score_play(self, seat: CribbageSeat, card: dict) -> None:
        """Score pegging points for the just-played card against the segment pile."""
        # 15 and 31.
        if self.count == 15:
            self._award(seat, 2, f"{seat.name} pegs 2 for fifteen")
            if self.winner_pid is not None:
                return
        if self.count == 31:
            self._award(seat, 2, f"{seat.name} pegs 2 for thirty-one")
            if self.winner_pid is not None:
                return

        # Pairs / three / four of a kind: trailing run of equal ranks in the pile.
        same = 1
        for prev in reversed(self.pile[:-1]):
            if prev["rank"] == card["rank"]:
                same += 1
            else:
                break
        if same == 2:
            self._award(seat, 2, f"{seat.name} pegs 2 for a pair")
        elif same == 3:
            self._award(seat, 6, f"{seat.name} pegs 6 for three of a kind")
        elif same >= 4:
            self._award(seat, 12, f"{seat.name} pegs 12 for four of a kind")
        if self.winner_pid is not None:
            return

        # Runs: longest trailing run of consecutive ranks (any order), length>=3.
        run = self._trailing_run_length()
        if run >= 3:
            self._award(seat, run, f"{seat.name} pegs {run} for a run of {run}")

    def _trailing_run_length(self) -> int:
        """Longest run formed by the most recent N pile cards (any order)."""
        best = 0
        for n in range(3, len(self.pile) + 1):
            tail = self.pile[-n:]
            idxs = sorted(_rank_index(c["rank"]) for c in tail)
            if len(set(idxs)) != len(idxs):
                continue  # a duplicate rank can't be part of a pegging run
            if idxs[-1] - idxs[0] == n - 1:
                best = n
        return best

    # ── scoring helper (single point of win-check) ────────────────────────
    def _award(self, seat: CribbageSeat, points: int, message: str) -> None:
        if points <= 0 or self.winner_pid is not None:
            return
        seat.score += points
        self.log.append(message)
        if seat.score >= WINNING_SCORE:
            self._end_game(seat)

    def _end_game(self, winner: CribbageSeat) -> None:
        self.winner_pid = winner.pid
        loser = self._opponent(winner.pid)
        self.skunk = loser.score < SKUNK_LINE
        self.phase = "gameover"
        self.log.append(
            f"{winner.name} wins with {winner.score}"
            + (f" — SKUNK! ({loser.name} had {loser.score})" if self.skunk else "")
        )

    # ── the show ───────────────────────────────────────────────────────────
    def _begin_show(self) -> None:
        self.phase = "show"
        non_dealer = self._opponent(self.dealer_pid)
        dealer = self.get(self.dealer_pid)

        # Order matters for win-by-pegging: non-dealer hand, dealer hand, crib.
        pts, bd = score_hand(non_dealer.hand, self.starter)
        self._award_show(non_dealer, pts, bd, "hand")
        if self.winner_pid is not None:
            return

        pts, bd = score_hand(dealer.hand, self.starter)
        self._award_show(dealer, pts, bd, "hand")
        if self.winner_pid is not None:
            return

        pts, bd = score_hand(self.crib, self.starter, is_crib=True)
        self._award_show(dealer, pts, bd, "crib")
        # Hand stays in "show" so the cog can display the breakdown; the cog
        # calls start_hand() to deal the next one (dealer alternates).

    def _award_show(self, seat: CribbageSeat, points: int, breakdown: list[str], what: str) -> None:
        detail = ", ".join(breakdown) if breakdown else "nothing"
        self.log.append(f"{seat.name}'s {what}: {detail} = {points}")
        if points:
            self._award(seat, points, f"{seat.name} scores {points} in the {what}")

    # ── serialization ─────────────────────────────────────────────────────
    def _scores(self) -> dict:
        return {s.pid: s.score for s in self.seats}

    def state_for(self, pid: str) -> dict:
        seat = self.get(pid)
        showdown = self.phase in ("show", "gameover")

        players = []
        for s in self.seats:
            row = s.as_public()
            row["played"] = list(s.played)
            row["is_dealer"] = s.pid == self.dealer_pid
            # Hands are private until the show (then both are revealed).
            if s.pid == pid or showdown:
                row["hand"] = list(s.hand)
                if self.phase == "discard":
                    row["dealt"] = list(s.dealt)
            else:
                row["hand_size"] = len(s.hand) if s.hand else len(s.dealt)
            players.append(row)

        st = {
            "phase": self.phase,
            "hand_no": self.hand_no,
            "stake": self.stake,
            "you": pid,
            "dealer": self.dealer_pid,
            "turn": self.turn_pid,
            "count": self.count,
            "pile": list(self.pile),
            "play_history": list(self.play_history),
            "crib_size": len(self.crib),
            "scores": self._scores(),
            "players": players,
            "log": list(self.log),
            "can_start": self.can_start(),
            "starter": self.starter,  # None until cut
        }

        # This player's private view.
        if seat:
            if self.phase == "discard":
                st["your_dealt"] = list(seat.dealt)
                st["your_discarded"] = bool(seat.hand)
            st["your_hand"] = list(seat.hand)
            st["your_playable"] = (
                [i for i, c in enumerate(seat.hand)
                 if c not in seat.played and self.count + card_value(c) <= 31]
                if self.phase == "pegging" and self.turn_pid == pid else []
            )
            st["must_go"] = self.must_say_go(pid)
        else:
            st["your_hand"] = []
            st["your_playable"] = []
            st["must_go"] = False

        # Crib + opponent hand revealed at the show.
        if showdown:
            st["crib"] = list(self.crib)

        if self.phase == "gameover":
            st["winner"] = self.winner_pid
            st["skunk"] = self.skunk

        return st

    def result(self) -> dict | None:
        """At gameover, the settle-ready summary for the cog (winner takes the pot;
        skunk noted for a possible bonus)."""
        if self.phase != "gameover" or self.winner_pid is None:
            return None
        winner = self.get(self.winner_pid)
        loser = self._opponent(self.winner_pid)
        return {
            "winner_uid": winner.uid,
            "loser_uid": loser.uid,
            "winner_pid": winner.pid,
            "loser_pid": loser.pid,
            "skunk": self.skunk,
            "scores": {s.pid: s.score for s in self.seats},
            "stake": self.stake,
        }
