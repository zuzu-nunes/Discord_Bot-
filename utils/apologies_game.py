"""Pure-Python 2-4 player *Apologies* engine — a Sorry!-style race game.

Pure game logic (no networking / no balances): the cog owns transport and money.
Follows the conventions of ``utils/battleship_game.py`` / ``utils/xtreme_table.py``:

  * injectable RNG (``ApologiesGame(rng=...)``) for deterministic tests,
  * invalid actions return ``{"ok": False, "error": ...}`` rather than raising,
  * ``state_for(pid)`` returns a player-scoped view.

Unlike Battleship this game is **perfect information** — every pawn and the
drawn card are public — so ``state_for`` differs between players only in which
*legal moves* it offers. Nothing is hidden, so nothing can leak.

Board geometry
--------------
A 60-square outer ``track`` (indices 0..59) split into four 15-square
quadrants, one per colour. Each colour additionally owns a ``start`` pen, a
5-square ``safety`` lane and a ``home``::

    START_EXIT[c]  = 15*c + 4     # where a pawn enters the track from Start
    HOME_ENTRY[c]  = START_EXIT[c] - 2 (mod 60)   # last track square before safety

A pawn therefore travels 58 track squares + 5 safety squares + 1 into Home =
64 steps from Start to Home, and **must reach Home by exact count** — overshoots
are illegal, not truncated.

Each colour owns two slides, at quadrant offsets 1-4 (a 4-square slide) and
9-13 (a 5-square slide). Landing on the *first* square of a slide belonging to
**another** colour carries the pawn to the slide's end and bumps every pawn
along the way back to its Start — including the slider's own pawns, which is
the real rule.

Deck (45 cards, classic Sorry! distribution)
--------------------------------------------
1 x5, and 2/3/4/5/7/8/10/11/12/Sorry! x4 each.

  1       leave Start, or move a pawn forward 1
  2       leave Start, or move forward 2 — then **draw again**
  3       forward 3
  4       **backward** 4
  5       forward 5
  7       forward 7, or split the 7 between two pawns
  8       forward 8
  10      forward 10, or **backward** 1
  11      forward 11, or **swap** one of your track pawns with an opponent's
  Sorry!  move a pawn from your Start onto an opponent's track pawn, sending
          that pawn back to its Start

Deliberate rule rulings (all consistent with Hasbro's rules, spelled out here
because they are the ones an implementation has to choose explicitly):

  * Pawns never block — you may pass over anything. Only the *landing* square
    matters, and landing on your own pawn is illegal.
  * Safety and Start are sanctuaries: a pawn there can't be bumped, swapped
    with, or targeted by Sorry!.
  * A pawn in the safety lane only moves forward — no backward cards.
  * Backward moves are track-only, and wrap. Backing up past your own safety
    entrance is the classic shortcut and is fully supported.
  * Slides trigger on **any** landing — a normal move, a backward move, a
    Sorry! placement or either half of an 11-swap.
  * Drawing a 2 always grants another draw, even if the 2 was unplayable.
  * With no legal move you forfeit the turn (the card is still discarded).

Move objects
------------
The engine enumerates every legal move and hands the list to the client, which
only ever echoes a move's ``id`` back. The client decides nothing; an id that
isn't in the freshly-recomputed legal list is rejected. Move kinds:

    {"kind": "start",   "pawn": i}
    {"kind": "forward", "pawn": i, "steps": n}
    {"kind": "back",    "pawn": i, "steps": n}
    {"kind": "split",   "pawn": i, "steps": a, "pawn_b": j, "steps_b": b}
    {"kind": "swap",    "pawn": i, "target_pid": pid, "target_pawn": j}
    {"kind": "sorry",   "pawn": i, "target_pid": pid, "target_pawn": j}
"""

from __future__ import annotations

import random

TRACK = 60
QUADRANT = 15
SAFETY = 5
PAWNS = 4
MIN_PAWNS = 2
MAX_PLAYERS = 4
MIN_PLAYERS = 2

# Where each colour's pawns enter the track from Start.
START_EXIT = [QUADRANT * c + 4 for c in range(4)]
# Last track square before a colour turns off into its safety lane.
HOME_ENTRY = [(exit_sq - 2) % TRACK for exit_sq in START_EXIT]

# Colour seating plans. Two players sit opposite each other rather than in
# adjacent quadrants — purely cosmetic (every colour travels the same 64 steps),
# but a 2-player board looks lopsided otherwise.
COLOUR_PLAN = {2: [0, 2], 3: [0, 1, 2], 4: [0, 1, 2, 3]}

COLOUR_NAMES = ["Red", "Blue", "Yellow", "Green"]

# start square -> slide descriptor. Only the first square triggers a slide.
SLIDES: dict[int, dict] = {}
for _c in range(4):
    for _offset, _length in ((1, 4), (9, 5)):
        _start = QUADRANT * _c + _offset
        SLIDES[_start] = {
            "colour": _c,
            "start": _start,
            "end": (_start + _length - 1) % TRACK,
            "path": [(_start + k) % TRACK for k in range(_length)],
        }

CARD_COUNTS = {
    "1": 5, "2": 4, "3": 4, "4": 4, "5": 4,
    "7": 4, "8": 4, "10": 4, "11": 4, "12": 4, "sorry": 4,
}
DECK_SIZE = sum(CARD_COUNTS.values())  # 45

CARD_LABELS = {
    "1": "1 — start a pawn, or move 1",
    "2": "2 — start a pawn, or move 2, then draw again",
    "3": "3 — move 3",
    "4": "4 — move back 4",
    "5": "5 — move 5",
    "7": "7 — move 7, or split between two pawns",
    "8": "8 — move 8",
    "10": "10 — move 10, or back 1",
    "11": "11 — move 11, or swap with an opponent",
    "12": "12 — move 12",
    "sorry": "Sorry! — swap a pawn from Start onto an opponent",
}

# Cards that can bring a pawn out of Start with a plain move.
START_CARDS = ("1", "2")
# Plain forward distance for cards that only ever move forward.
FORWARD_STEPS = {"1": 1, "2": 2, "3": 3, "5": 5, "7": 7, "8": 8, "10": 10, "11": 11, "12": 12}


def _start_pos() -> dict:
    return {"zone": "start", "idx": 0}


def _forward(colour: int, pos: dict, steps: int) -> dict | None:
    """Destination of moving *steps* forward, or None if the move can't be made.

    Returns None for an overshoot past Home, which is an illegal move rather
    than a capped one.
    """
    if steps <= 0:
        return None
    zone = pos["zone"]
    if zone == "track":
        remaining = (HOME_ENTRY[colour] - pos["idx"]) % TRACK
        if steps <= remaining:
            return {"zone": "track", "idx": (pos["idx"] + steps) % TRACK}
        depth = steps - remaining - 1
    elif zone == "safety":
        depth = pos["idx"] + steps
    else:
        # Start and Home pawns can't take an ordinary forward move.
        return None
    if depth < SAFETY:
        return {"zone": "safety", "idx": depth}
    if depth == SAFETY:
        return {"zone": "home", "idx": 0}
    return None


def _backward(pos: dict, steps: int) -> dict | None:
    """Destination of moving *steps* backward. Track-only, and it wraps."""
    if steps <= 0 or pos["zone"] != "track":
        return None
    return {"zone": "track", "idx": (pos["idx"] - steps) % TRACK}


def _same_square(a: dict, b: dict) -> bool:
    # Home is not a square — any number of pawns share it.
    if a["zone"] == "home" or b["zone"] == "home":
        return False
    return a["zone"] == b["zone"] and a["idx"] == b["idx"]


class ApologiesGame:
    """A 2-4 player game of Apologies.

    Lifecycle: ``seat()`` players while ``phase == "waiting"``, then ``start()``
    to deal colours and begin. Each turn is ``draw(pid)`` followed by
    ``play(pid, move_id)``; a turn with no legal move is forfeited by ``draw``
    itself, which reports ``forfeit: True``.
    """

    def __init__(self, rng: random.Random | None = None, pawns: int = PAWNS):
        self._rng = rng or random
        # Classic Sorry! is 4 pawns. A 4-player, 4-pawn game runs ~190 moves,
        # which is a long time to have a wager locked up, so the host may drop
        # to 2 or 3 for a short table. Rules are otherwise identical.
        self.pawns = max(MIN_PAWNS, min(PAWNS, int(pawns)))
        self.players: list[dict] = []
        self.phase = "waiting"  # waiting | playing | gameover
        self.turn: str | None = None  # pid to act
        self.card: str | None = None  # card awaiting a move choice
        self.winner: str | None = None
        self.log: list[str] = []
        self.last_action: dict | None = None
        self.turns_taken = 0
        self._deck: list[str] = []
        self._discard: list[str] = []
        self._moves: list[dict] = []  # legal moves for the current card
        self._extra_turn = False

    # ── seating ─────────────────────────────────────────────────────────
    def seat(self, pid: str, name: str, uid: int) -> dict:
        if self.phase != "waiting":
            return {"ok": False, "error": "Game already started."}
        if self.get(pid):
            return {"ok": False, "error": "Already seated."}
        if len(self.players) >= MAX_PLAYERS:
            return {"ok": False, "error": "Table is full."}
        self.players.append({
            "pid": pid,
            "name": name,
            "uid": int(uid),
            "colour": None,          # assigned by start()
            "pawns": [_start_pos() for _ in range(self.pawns)],
            "out": False,            # left mid-game
            "bumps": 0,              # opponents' pawns sent home by this player
            "moves": 0,
        })
        return {"ok": True}

    def unseat(self, pid: str) -> dict:
        """Leave before the game starts."""
        if self.phase != "waiting":
            return {"ok": False, "error": "Game already started."}
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You are not seated."}
        self.players.remove(seat)
        return {"ok": True}

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] == pid), None)

    def _by_colour(self, colour: int) -> dict | None:
        return next((p for p in self.players if p["colour"] == colour), None)

    @property
    def active(self) -> list[dict]:
        return [p for p in self.players if not p["out"]]

    # ── start ───────────────────────────────────────────────────────────
    def start(self) -> dict:
        if self.phase != "waiting":
            return {"ok": False, "error": "Game already started."}
        if len(self.players) < MIN_PLAYERS:
            return {"ok": False, "error": "Need at least 2 players."}
        plan = COLOUR_PLAN[len(self.players)]
        for seat, colour in zip(self.players, plan):
            seat["colour"] = colour
        self._shuffle_deck()
        self.phase = "playing"
        starter = self._rng.choice(self.players)
        self.turn = starter["pid"]
        self.log.append(f"Game on — {starter['name']} ({self._colour_name(starter)}) draws first.")
        return {"ok": True, "turn": self.turn}

    def _colour_name(self, seat: dict) -> str:
        colour = seat.get("colour")
        return COLOUR_NAMES[colour] if colour is not None else "—"

    def _shuffle_deck(self) -> None:
        deck = [card for card, count in CARD_COUNTS.items() for _ in range(count)]
        self._rng.shuffle(deck)
        self._deck = deck
        self._discard = []

    def _draw_card(self) -> str:
        if not self._deck:
            self._shuffle_deck()
            self.log.append("Deck reshuffled.")
        card = self._deck.pop()
        self._discard.append(card)
        return card

    # ── occupancy ───────────────────────────────────────────────────────
    def _occupant(self, pos: dict) -> tuple[dict, int] | None:
        """The (seat, pawn_index) sitting on *pos*, or None. Home never blocks."""
        if pos["zone"] == "home":
            return None
        for seat in self.players:
            if seat["out"]:
                continue
            for idx, pawn in enumerate(seat["pawns"]):
                if _same_square(pawn, pos):
                    return seat, idx
        return None

    def _bump(self, seat: dict, pawn_idx: int, events: list) -> None:
        seat["pawns"][pawn_idx] = _start_pos()
        events.append({"type": "bump", "pid": seat["pid"], "pawn": pawn_idx})

    def _resolve_slide(self, seat: dict, pawn_idx: int, events: list) -> None:
        """Apply a slide if this pawn just landed on another colour's chute."""
        pos = seat["pawns"][pawn_idx]
        if pos["zone"] != "track":
            return
        slide = SLIDES.get(pos["idx"])
        if slide is None or slide["colour"] == seat["colour"]:
            return
        # Everything standing on the chute is swept back to Start — including
        # the slider's own pawns.
        for square in slide["path"]:
            occ = self._occupant({"zone": "track", "idx": square})
            if occ is None:
                continue
            occ_seat, occ_idx = occ
            if occ_seat is seat and occ_idx == pawn_idx:
                continue
            self._bump(occ_seat, occ_idx, events)
            if occ_seat is not seat:
                seat["bumps"] += 1
        seat["pawns"][pawn_idx] = {"zone": "track", "idx": slide["end"]}
        events.append({
            "type": "slide", "pid": seat["pid"], "pawn": pawn_idx,
            "from": slide["start"], "to": slide["end"],
        })

    def _land(self, seat: dict, pawn_idx: int, dest: dict, events: list) -> dict:
        """Move a pawn onto *dest*, bumping whoever is there. Validates first."""
        occ = self._occupant(dest)
        if occ is not None:
            occ_seat, occ_idx = occ
            if occ_seat is seat:
                return {"ok": False, "error": "Your own pawn is already there."}
            self._bump(occ_seat, occ_idx, events)
            seat["bumps"] += 1
        seat["pawns"][pawn_idx] = dict(dest)
        if dest["zone"] == "home":
            events.append({"type": "home", "pid": seat["pid"], "pawn": pawn_idx})
        self._resolve_slide(seat, pawn_idx, events)
        return {"ok": True}

    # ── move application ────────────────────────────────────────────────
    def _apply(self, seat: dict, move: dict, events: list) -> dict:
        """Mutate the board for *move*. Assumes the move came from the engine."""
        kind = move["kind"]

        if kind == "start":
            pawn = seat["pawns"][move["pawn"]]
            if pawn["zone"] != "start":
                return {"ok": False, "error": "That pawn is not in Start."}
            dest = {"zone": "track", "idx": START_EXIT[seat["colour"]]}
            return self._land(seat, move["pawn"], dest, events)

        if kind == "forward":
            pawn = seat["pawns"][move["pawn"]]
            dest = _forward(seat["colour"], pawn, move["steps"])
            if dest is None:
                return {"ok": False, "error": "That pawn can't move that far."}
            return self._land(seat, move["pawn"], dest, events)

        if kind == "back":
            pawn = seat["pawns"][move["pawn"]]
            dest = _backward(pawn, move["steps"])
            if dest is None:
                return {"ok": False, "error": "That pawn can't move backward."}
            return self._land(seat, move["pawn"], dest, events)

        if kind == "split":
            first = {"kind": "forward", "pawn": move["pawn"], "steps": move["steps"]}
            second = {"kind": "forward", "pawn": move["pawn_b"], "steps": move["steps_b"]}
            result = self._apply(seat, first, events)
            if not result["ok"]:
                return result
            return self._apply(seat, second, events)

        if kind == "swap":
            target = self.get(move["target_pid"])
            if target is None or target is seat or target["out"]:
                return {"ok": False, "error": "No such opponent."}
            mine = seat["pawns"][move["pawn"]]
            theirs = target["pawns"][move["target_pawn"]]
            if mine["zone"] != "track" or theirs["zone"] != "track":
                return {"ok": False, "error": "Both pawns must be out on the track."}
            seat["pawns"][move["pawn"]] = dict(theirs)
            target["pawns"][move["target_pawn"]] = dict(mine)
            events.append({
                "type": "swap", "pid": seat["pid"], "pawn": move["pawn"],
                "target_pid": target["pid"], "target_pawn": move["target_pawn"],
            })
            # Either pawn may have landed on a chute. Resolve the mover's first;
            # its sweep can bump the pawn it just swapped with, so re-check that
            # the opponent's pawn is still where the swap put it.
            self._resolve_slide(seat, move["pawn"], events)
            if target["pawns"][move["target_pawn"]]["zone"] == "track":
                self._resolve_slide(target, move["target_pawn"], events)
            return {"ok": True}

        if kind == "sorry":
            target = self.get(move["target_pid"])
            if target is None or target is seat or target["out"]:
                return {"ok": False, "error": "No such opponent."}
            mine = seat["pawns"][move["pawn"]]
            theirs = target["pawns"][move["target_pawn"]]
            if mine["zone"] != "start":
                return {"ok": False, "error": "That pawn is not in Start."}
            if theirs["zone"] != "track":
                return {"ok": False, "error": "That pawn can't be targeted."}
            events.append({
                "type": "sorry", "pid": seat["pid"],
                "target_pid": target["pid"], "target_pawn": move["target_pawn"],
            })
            return self._land(seat, move["pawn"], dict(theirs), events)

        return {"ok": False, "error": "Unknown move."}

    # ── legal move enumeration ──────────────────────────────────────────
    def _snapshot(self) -> list[tuple[list[dict], int]]:
        """Everything a dry-run can move. Bumps are per-seat and a swap's slide
        can credit the *opponent*, so every seat's counter is captured, not
        just the mover's."""
        return [([dict(p) for p in s["pawns"]], s["bumps"]) for s in self.players]

    def _restore(self, snap: list[tuple[list[dict], int]]) -> None:
        for seat, (pawns, bumps) in zip(self.players, snap):
            seat["pawns"] = [dict(p) for p in pawns]
            seat["bumps"] = bumps

    def _is_legal(self, seat: dict, move: dict) -> bool:
        """Dry-run a move against a snapshot of the board."""
        snap = self._snapshot()
        try:
            return self._apply(seat, move, [])["ok"]
        finally:
            self._restore(snap)

    def _effects(self, seat: dict, move: dict) -> dict:
        """What a legal move would actually do, for the client to preview.

        ``dest`` is where the mover's pawns END UP — after any slide — so the
        client highlights the real landing square, not the square that triggered
        the chute. ``bumps`` includes the mover's own pawns when a slide sweeps
        them, which is exactly the surprise a preview should warn about.
        """
        snap = self._snapshot()
        before = [dict(p) for p in seat["pawns"]]
        events: list[dict] = []
        try:
            self._apply(seat, move, events)
            dest = [
                {"pawn": i, "pos": dict(pawn)}
                for i, pawn in enumerate(seat["pawns"])
                if pawn != before[i]
            ]
            bumps = [
                {"pid": e["pid"], "pawn": e["pawn"], "mine": e["pid"] == seat["pid"]}
                for e in events if e["type"] == "bump"
            ]
            slide = any(e["type"] == "slide" for e in events)
        finally:
            self._restore(snap)
        return {"dest": dest, "bumps": bumps, "slide": slide}

    def _enumerate(self, seat: dict, card: str) -> list[dict]:
        moves: list[dict] = []

        def offer(move: dict, label: str) -> None:
            if self._is_legal(seat, move):
                move = dict(move)
                move["label"] = label
                move["id"] = _move_id(move)
                move["effects"] = self._effects(seat, move)
                moves.append(move)

        pawns = seat["pawns"]

        # Leaving Start (1 and 2 only; Sorry! has its own branch).
        if card in START_CARDS:
            for i, pawn in enumerate(pawns):
                if pawn["zone"] == "start":
                    offer({"kind": "start", "pawn": i}, f"Pawn {i + 1}: leave Start")
                    break  # pawns in Start are interchangeable — one option is enough

        # Plain forward moves.
        if card in FORWARD_STEPS:
            steps = FORWARD_STEPS[card]
            for i in range(self.pawns):
                offer({"kind": "forward", "pawn": i, "steps": steps},
                      f"Pawn {i + 1}: forward {steps}")

        # Backward moves.
        if card == "4":
            for i in range(self.pawns):
                offer({"kind": "back", "pawn": i, "steps": 4}, f"Pawn {i + 1}: back 4")
        if card == "10":
            for i in range(self.pawns):
                offer({"kind": "back", "pawn": i, "steps": 1}, f"Pawn {i + 1}: back 1")

        # 7-split across two pawns. Canonical on the pawn pair (i < j); if the
        # i-first ordering is illegal but j-first works, offer the j-first one —
        # the two orders can differ once bumps and slides are involved.
        if card == "7":
            for i in range(self.pawns):
                for j in range(i + 1, self.pawns):
                    for a in range(1, 7):
                        b = 7 - a
                        forward_ij = {"kind": "split", "pawn": i, "steps": a,
                                      "pawn_b": j, "steps_b": b}
                        forward_ji = {"kind": "split", "pawn": j, "steps": b,
                                      "pawn_b": i, "steps_b": a}
                        label = f"Split: pawn {i + 1} moves {a}, pawn {j + 1} moves {b}"
                        if self._is_legal(seat, forward_ij):
                            chosen = forward_ij
                        elif self._is_legal(seat, forward_ji):
                            chosen = forward_ji
                        else:
                            continue
                        chosen = dict(chosen)
                        chosen["label"] = label
                        chosen["id"] = f"split:{i}:{a}:{j}:{b}"
                        chosen["effects"] = self._effects(seat, chosen)
                        moves.append(chosen)

        # 11-swap with an opponent's track pawn.
        if card == "11":
            for i, pawn in enumerate(pawns):
                if pawn["zone"] != "track":
                    continue
                for other in self.players:
                    if other is seat or other["out"]:
                        continue
                    for j, their_pawn in enumerate(other["pawns"]):
                        if their_pawn["zone"] != "track":
                            continue
                        offer({"kind": "swap", "pawn": i, "target_pid": other["pid"],
                               "target_pawn": j},
                              f"Swap pawn {i + 1} with {other['name']}'s pawn {j + 1}")

        # Sorry! — one pawn out of Start onto an opponent.
        if card == "sorry":
            start_pawn = next((i for i, p in enumerate(pawns) if p["zone"] == "start"), None)
            if start_pawn is not None:
                for other in self.players:
                    if other is seat or other["out"]:
                        continue
                    for j, their_pawn in enumerate(other["pawns"]):
                        if their_pawn["zone"] != "track":
                            continue
                        offer({"kind": "sorry", "pawn": start_pawn,
                               "target_pid": other["pid"], "target_pawn": j},
                              f"Sorry! Bump {other['name']}'s pawn {j + 1}")

        return moves

    # ── turn flow ───────────────────────────────────────────────────────
    def draw(self, pid: str) -> dict:
        """Draw this turn's card. Forfeits the turn outright if nothing is playable."""
        if self.phase != "playing":
            return {"ok": False, "error": "Game is not running."}
        if self.turn != pid:
            return {"ok": False, "error": "Not your turn."}
        if self.card is not None:
            return {"ok": False, "error": "You already drew — play your card."}
        seat = self.get(pid)
        if seat is None or seat["out"]:
            return {"ok": False, "error": "You are not in this game."}

        card = self._draw_card()
        self.card = card
        self._moves = self._enumerate(seat, card)
        self._extra_turn = card == "2"
        self.last_action = {"type": "draw", "pid": pid, "card": card}

        if not self._moves:
            self.log.append(f"{seat['name']} drew {_card_name(card)} — no legal move.")
            self.card = None
            forfeited_card = card
            # A 2 grants another draw even when the 2 itself was unplayable.
            self._advance(extra_turn=self._extra_turn)
            return {"ok": True, "card": forfeited_card, "forfeit": True, "moves": []}

        self.log.append(f"{seat['name']} drew {_card_name(card)}.")
        return {"ok": True, "card": card, "forfeit": False, "moves": list(self._moves)}

    def play(self, pid: str, move_id: str) -> dict:
        if self.phase != "playing":
            return {"ok": False, "error": "Game is not running."}
        if self.turn != pid:
            return {"ok": False, "error": "Not your turn."}
        if self.card is None:
            return {"ok": False, "error": "Draw a card first."}
        seat = self.get(pid)
        if seat is None or seat["out"]:
            return {"ok": False, "error": "You are not in this game."}

        # Recompute rather than trusting the cached list — the board can only
        # have changed underneath it via a forfeit, but this keeps the client's
        # id the *only* thing it gets to choose.
        self._moves = self._enumerate(seat, self.card)
        move = next((m for m in self._moves if m["id"] == move_id), None)
        if move is None:
            return {"ok": False, "error": "That move isn't available."}

        events: list[dict] = []
        snap = self._snapshot()
        result = self._apply(seat, move, events)
        if not result["ok"]:
            # Enumeration already proved this legal, so we shouldn't get here —
            # but a half-applied 7-split would corrupt the board, so roll back.
            self._restore(snap)
            return result

        seat["moves"] += 1
        self.turns_taken += 1
        card = self.card
        self.card = None
        self._moves = []
        self.last_action = {
            "type": "move", "pid": pid, "card": card,
            "move": move, "events": events,
        }
        self.log.append(f"{seat['name']}: {move['label']}.")
        for event in events:
            if event["type"] == "bump":
                victim = self.get(event["pid"])
                if victim is not None and victim is not seat:
                    self.log.append(f"  ↳ {victim['name']}'s pawn {event['pawn'] + 1} goes back to Start.")
            elif event["type"] == "home":
                self.log.append(f"  ↳ {seat['name']} gets a pawn Home!")

        if self.home_count(seat) == self.pawns:
            self._finish(seat)
            return {"ok": True, "gameover": True, "winner": seat["pid"], "events": events}

        self._advance(extra_turn=self._extra_turn)
        return {"ok": True, "gameover": False, "events": events}

    def _advance(self, extra_turn: bool = False) -> None:
        """Hand the turn on — or leave it put when a 2 grants another draw."""
        if self.phase != "playing":
            return
        if extra_turn:
            self.log.append("  ↳ A 2 — draw again.")
            self._extra_turn = False
            return
        self._extra_turn = False
        active = self.active
        if not active:
            self.phase = "gameover"
            self.turn = None
            return
        if len(active) == 1:
            self._finish(active[0], reason="everyone else left")
            return
        order = [p["pid"] for p in self.players]
        try:
            start = order.index(self.turn)
        except ValueError:
            start = -1
        for step in range(1, len(order) + 1):
            candidate = self.players[(start + step) % len(order)]
            if not candidate["out"]:
                self.turn = candidate["pid"]
                return
        self.turn = None

    def _finish(self, seat: dict, reason: str = "") -> None:
        self.phase = "gameover"
        self.winner = seat["pid"]
        self.turn = None
        self.card = None
        self._moves = []
        if reason:
            self.log.append(f"{seat['name']} wins — {reason}.")
        else:
            self.log.append(f"{seat['name']} gets all four pawns Home and wins!")

    def auto_play(self) -> dict:
        """Play the current player's turn for them — the turn-timer backstop.

        Prefers a move that gets a pawn Home, then one that bumps someone, then
        the longest advance, so an auto-played turn is never obviously wasted.
        """
        if self.phase != "playing" or self.turn is None:
            return {"ok": False, "error": "Nothing to play."}
        pid = self.turn
        if self.card is None:
            drawn = self.draw(pid)
            if not drawn["ok"]:
                return drawn
            if drawn.get("forfeit"):
                return {"ok": True, "auto": True, "forfeit": True, "card": drawn["card"]}
        seat = self.get(pid)
        moves = self._enumerate(seat, self.card)
        if not moves:
            # Shouldn't happen — draw() forfeits an unplayable card — but never
            # leave the table wedged on a turn nobody can take.
            self.card = None
            self._advance()
            return {"ok": True, "auto": True, "forfeit": True, "card": None}
        best = max(moves, key=lambda m: self._move_score(seat, m))
        result = self.play(pid, best["id"])
        result["auto"] = True
        return result

    def _move_score(self, seat: dict, move: dict) -> tuple:
        """Rank a move for auto-play: Home > bumps > distance gained."""
        snap = self._snapshot()
        bumps_before = seat["bumps"]
        home_before = self.home_count(seat)
        progress_before = sum(self._progress(seat["colour"], p) for p in seat["pawns"])
        try:
            self._apply(seat, move, [])
            gained_home = self.home_count(seat) - home_before
            gained_bumps = seat["bumps"] - bumps_before
            gained_progress = sum(self._progress(seat["colour"], p) for p in seat["pawns"]) - progress_before
        finally:
            self._restore(snap)
        return (gained_home, gained_bumps, gained_progress)

    @staticmethod
    def _progress(colour: int, pos: dict) -> int:
        """How far along its 64-step journey a pawn is. 0 in Start, 64 at Home."""
        if pos["zone"] == "start":
            return 0
        if pos["zone"] == "home":
            return TRACK - 2 + SAFETY + 1
        if pos["zone"] == "safety":
            return TRACK - 2 + pos["idx"] + 1
        travelled = (pos["idx"] - START_EXIT[colour]) % TRACK
        return travelled + 1

    @staticmethod
    def home_count(seat: dict) -> int:
        return sum(1 for p in seat["pawns"] if p["zone"] == "home")

    # ── exit ────────────────────────────────────────────────────────────
    def remove(self, pid: str) -> dict:
        """A player leaves mid-game. Their pawns come off the board.

        With one player left standing they win by walkover; the cog decides what
        that means for the pot.
        """
        seat = self.get(pid)
        if not seat:
            return {"ok": False, "error": "You are not in this game."}
        if self.phase == "waiting":
            return self.unseat(pid)
        if self.phase == "gameover" or seat["out"]:
            return {"ok": True, "winner": self.winner}
        seat["out"] = True
        seat["pawns"] = [_start_pos() for _ in range(self.pawns)]
        self.log.append(f"{seat['name']} left the game.")
        remaining = self.active
        if len(remaining) == 1:
            self._finish(remaining[0], reason="everyone else left")
        elif not remaining:
            self.phase = "gameover"
            self.turn = None
        elif self.turn == pid:
            self.card = None
            self._moves = []
            self._advance()
        return {"ok": True, "winner": self.winner}

    # ── serialization ───────────────────────────────────────────────────
    def board_geometry(self) -> dict:
        """Static board description — the client renders from this, once."""
        return {
            "track": TRACK,
            "quadrant": QUADRANT,
            "safety": SAFETY,
            "pawns": self.pawns,
            "start_exit": START_EXIT,
            "home_entry": HOME_ENTRY,
            "colour_names": COLOUR_NAMES,
            "slides": [
                {"colour": s["colour"], "start": s["start"], "end": s["end"], "path": s["path"]}
                for s in sorted(SLIDES.values(), key=lambda s: s["start"])
            ],
        }

    def _public_seat(self, seat: dict) -> dict:
        return {
            "pid": seat["pid"],
            "name": seat["name"],
            "uid": seat["uid"],
            "colour": seat["colour"],
            "colour_name": self._colour_name(seat),
            "pawns": [dict(p) for p in seat["pawns"]],
            "home": self.home_count(seat),
            "bumps": seat["bumps"],
            "out": seat["out"],
        }

    def state_for(self, pid: str | None = None) -> dict:
        seat = self.get(pid) if pid else None
        moves: list[dict] = []
        if seat and self.turn == pid and self.card is not None and not seat["out"]:
            moves = self._enumerate(seat, self.card)
            self._moves = moves
        turn_seat = self.get(self.turn) if self.turn else None
        return {
            "phase": self.phase,
            "you": pid,
            "pawn_count": self.pawns,
            "players": [self._public_seat(p) for p in self.players],
            "turn": self.turn,
            "turn_name": turn_seat["name"] if turn_seat else None,
            "your_turn": bool(seat) and self.turn == pid,
            "card": self.card,
            "card_label": CARD_LABELS.get(self.card) if self.card else None,
            "your_moves": moves,
            "needs_draw": bool(seat) and self.turn == pid and self.card is None
                          and self.phase == "playing",
            "winner": self.winner,
            "winner_name": (self.get(self.winner) or {}).get("name") if self.winner else None,
            "last_action": self.last_action,
            "deck_left": len(self._deck),
            "turns_taken": self.turns_taken,
            "log": self.log[-40:],
        }

    def result(self) -> dict | None:
        """Final result, or None if the game is still going."""
        if self.phase != "gameover" or self.winner is None:
            return None
        winner = self.get(self.winner)
        return {
            "winner_pid": self.winner,
            "winner_uid": winner["uid"] if winner else None,
            "standings": [
                {
                    "pid": p["pid"], "uid": p["uid"], "name": p["name"],
                    "home": self.home_count(p), "bumps": p["bumps"],
                    "out": p["out"],
                }
                for p in sorted(self.players, key=lambda s: -self.home_count(s))
            ],
            "turns_taken": self.turns_taken,
        }


def _card_name(card: str) -> str:
    return "Sorry!" if card == "sorry" else card


def _move_id(move: dict) -> str:
    kind = move["kind"]
    if kind == "start":
        return f"start:{move['pawn']}"
    if kind == "forward":
        return f"fwd:{move['pawn']}:{move['steps']}"
    if kind == "back":
        return f"back:{move['pawn']}:{move['steps']}"
    if kind == "split":
        return f"split:{move['pawn']}:{move['steps']}:{move['pawn_b']}:{move['steps_b']}"
    if kind == "swap":
        return f"swap:{move['pawn']}:{move['target_pid']}:{move['target_pawn']}"
    if kind == "sorry":
        return f"sorry:{move['pawn']}:{move['target_pid']}:{move['target_pawn']}"
    return kind
