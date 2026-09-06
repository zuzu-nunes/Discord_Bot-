"""Pure-Python server-validated Klondike Solitaire engine with deterministic
daily deals.

Conventions mirror ``utils/xtreme_holdem_game.py`` / ``xtreme_table.py``:
cards are ``{"rank": ..., "suit": ...}`` dicts, seeding is injectable, invalid
moves return ``{"ok": False, "error": ...}``, and ``state()`` serializes only
what the client renders (stock contents are hidden).

Variant notes
-------------
Classic Klondike is usually dealt **draw-3** (turn three stock cards at a time),
which is harsher. For accessibility this engine uses **draw-1**: each ``draw``
turns a single card from the stock to the waste, and only the single top card of
the waste is playable / serialized. Recycling the waste back into the stock is
unlimited but counted (``recycle_count``).

Daily deals are per-user (``daily_seed(user_id)``) and are **not guaranteed to
be winnable** — like physical solitaire, some deals are dead. ``is_stuck()``
offers a best-effort signal so the client can present a "give up" option.

Cards
-----
``rank`` is one of ``A 2 3 4 5 6 7 8 9 10 J Q K`` and ``suit`` is one of
``♠ ♥ ♦ ♣``. Rank order for foundations/tableau is A(1) .. K(13).
"""

from __future__ import annotations

import hashlib
import random
from datetime import date

RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]
SUITS = ["♠", "♥", "♦", "♣"]

# Rank -> 1..13 value used for ascending/descending comparisons.
RANK_VALUE = {r: i + 1 for i, r in enumerate(RANKS)}

RED_SUITS = frozenset({"♥", "♦"})
BLACK_SUITS = frozenset({"♠", "♣"})

NUM_TABLEAU = 7
NUM_FOUNDATIONS = 4


def _is_red(card: dict) -> bool:
    return card["suit"] in RED_SUITS


def _color(card: dict) -> str:
    return "red" if _is_red(card) else "black"


def _seed_to_int(seed: str) -> int:
    """Stable cross-platform integer from a seed string via sha256.

    Python's built-in ``hash()`` is salted per-process for strings, so we use a
    sha256 digest so the same seed always produces the same deal everywhere.
    """
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return int(digest, 16)


def daily_seed(user_id) -> str:
    """Per-user daily deal seed, e.g. ``"2026-06-06:1234"``.

    Every user gets their own deal each day. Deals are NOT guaranteed winnable.
    """
    return f"{date.today().isoformat()}:{user_id}"


class SolitaireGame:
    """A draw-1 Klondike Solitaire game with full server-side validation.

    Move API — a single dispatcher ``move(spec)`` where ``spec`` is a dict:

      - ``{"type": "draw"}``
            Turn one card from stock to waste. If the stock is empty, recycle
            the waste back into the stock (preserving order) and increment
            ``recycle_count``.
      - ``{"type": "waste_to_tableau", "tableau": t}``
      - ``{"type": "waste_to_foundation"}``
            Foundation is chosen automatically by suit.
      - ``{"type": "tableau_to_tableau", "from": f, "to": t, "count": n}``
            Move the top ``n`` face-up cards (a valid descending,
            alternating-colour run) from pile ``f`` to pile ``t``.
            ``count`` defaults to 1.
      - ``{"type": "tableau_to_foundation", "tableau": t}``
      - ``{"type": "foundation_to_tableau", "suit": s, "tableau": t}``
            Classic back-move: pull the top foundation card back to a tableau.

    Convenience methods (``draw()``, ``waste_to_tableau(t)`` …) wrap ``move``.

    Every move returns ``{"ok": True, ...}`` or ``{"ok": False, "error": ...}``.
    Newly exposed tableau cards are flipped face-up automatically.
    """

    def __init__(self, seed: str, *, rng: random.Random | None = None):
        self.seed = seed
        self.rng = rng or random.Random(_seed_to_int(seed))

        # Foundations keyed by suit; each is a list (bottom..top) of cards.
        self.foundations: dict[str, list[dict]] = {s: [] for s in SUITS}
        # Tableau piles: list of {"card": {...}, "face_up": bool}.
        self.tableau: list[list[dict]] = [[] for _ in range(NUM_TABLEAU)]
        self.stock: list[dict] = []   # face-down draw pile (top = end of list)
        self.waste: list[dict] = []   # face-up; only the last is playable

        self.move_count = 0
        self.recycle_count = 0
        self.won = False

        # is_stuck heuristic bookkeeping: number of draws taken since the last
        # board-changing (non-draw) move. Once this exceeds a full stock cycle
        # (one card per stock+waste slot) with no legal non-draw move, the deal
        # is treated as stuck.
        self._draws_since_progress = 0

        self._deal()

    # ── dealing ────────────────────────────────────────────────────────────
    def _deal(self) -> None:
        deck = [{"rank": r, "suit": s} for s in SUITS for r in RANKS]
        self.rng.shuffle(deck)

        # Classic deal: pile i gets i+1 cards, only the top one face-up.
        for i in range(NUM_TABLEAU):
            for j in range(i + 1):
                card = deck.pop()
                face_up = j == i  # last card placed on the pile is face-up
                self.tableau[i].append({"card": card, "face_up": face_up})

        # Remaining 24 cards form the stock (face-down).
        self.stock = deck  # 52 - (1+2+...+7) = 52 - 28 = 24

    # ── helpers ──────────────────────────────────────────────────────────--
    @staticmethod
    def _valid_tableau_index(idx) -> bool:
        return isinstance(idx, int) and 0 <= idx < NUM_TABLEAU

    def _face_up_run(self, pile_idx: int) -> list[dict]:
        """Return the contiguous face-up cards at the top of a pile (in order)."""
        pile = self.tableau[pile_idx]
        run = [slot for slot in pile if slot["face_up"]]
        return run

    @staticmethod
    def _is_valid_run(cards: list[dict]) -> bool:
        """True if ``cards`` (top-of-pile order) descend by rank w/ alternating colors."""
        for upper, lower in zip(cards, cards[1:]):
            if RANK_VALUE[lower["rank"]] != RANK_VALUE[upper["rank"]] - 1:
                return False
            if _color(upper) == _color(lower):
                return False
        return True

    def _can_stack_on_tableau(self, moving: dict, dest_idx: int) -> bool:
        """Can ``moving`` (the bottom card of a run) sit on tableau ``dest_idx``?"""
        dest = self.tableau[dest_idx]
        if not dest:
            return moving["rank"] == "K"  # only a King onto an empty column
        top = dest[-1]
        if not top["face_up"]:
            return False
        top_card = top["card"]
        return (
            _color(top_card) != _color(moving)
            and RANK_VALUE[moving["rank"]] == RANK_VALUE[top_card["rank"]] - 1
        )

    def _can_place_on_foundation(self, card: dict) -> bool:
        f = self.foundations[card["suit"]]
        if not f:
            return card["rank"] == "A"
        return RANK_VALUE[card["rank"]] == RANK_VALUE[f[-1]["rank"]] + 1

    def _auto_flip(self, pile_idx: int) -> None:
        """Flip the newly exposed top card of a pile face-up, if needed."""
        pile = self.tableau[pile_idx]
        if pile and not pile[-1]["face_up"]:
            pile[-1]["face_up"] = True

    def _check_win(self) -> None:
        self.won = all(
            len(self.foundations[s]) == len(RANKS) for s in SUITS
        )

    def _after_progress(self) -> None:
        """Bookkeeping after a successful non-draw (board-changing) move."""
        self.move_count += 1
        self._draws_since_progress = 0
        self._check_win()

    # ── move dispatch ────────────────────────────────────────────────────--
    def move(self, spec: dict) -> dict:
        if self.won:
            return {"ok": False, "error": "Game already won."}
        if not isinstance(spec, dict) or "type" not in spec:
            return {"ok": False, "error": "Invalid move spec."}

        handler = {
            "draw": lambda: self._draw(),
            "waste_to_tableau": lambda: self._waste_to_tableau(spec.get("tableau")),
            "waste_to_foundation": lambda: self._waste_to_foundation(),
            "tableau_to_tableau": lambda: self._tableau_to_tableau(
                spec.get("from"), spec.get("to"), spec.get("count", 1)
            ),
            "tableau_to_foundation": lambda: self._tableau_to_foundation(
                spec.get("tableau")
            ),
            "foundation_to_tableau": lambda: self._foundation_to_tableau(
                spec.get("suit"), spec.get("tableau")
            ),
        }.get(spec["type"])

        if handler is None:
            return {"ok": False, "error": f"Unknown move type: {spec['type']!r}"}
        return handler()

    # ── convenience wrappers ─────────────────────────────────────────────--
    def draw(self) -> dict:
        return self.move({"type": "draw"})

    def waste_to_tableau(self, tableau: int) -> dict:
        return self.move({"type": "waste_to_tableau", "tableau": tableau})

    def waste_to_foundation(self) -> dict:
        return self.move({"type": "waste_to_foundation"})

    def tableau_to_tableau(self, src: int, dst: int, count: int = 1) -> dict:
        return self.move({"type": "tableau_to_tableau", "from": src, "to": dst, "count": count})

    def tableau_to_foundation(self, tableau: int) -> dict:
        return self.move({"type": "tableau_to_foundation", "tableau": tableau})

    def foundation_to_tableau(self, suit: str, tableau: int) -> dict:
        return self.move({"type": "foundation_to_tableau", "suit": suit, "tableau": tableau})

    # ── move implementations ─────────────────────────────────────────────--
    def _draw(self) -> dict:
        if not self.stock:
            if not self.waste:
                return {"ok": False, "error": "Stock and waste are both empty."}
            # Recycle: waste back into stock, preserving the cycle order so the
            # next draw turns the card that was at the bottom of the waste.
            self.stock = list(reversed(self.waste))
            self.waste = []
            self.recycle_count += 1
            self.move_count += 1
            self._draws_since_progress += 1
            return {"ok": True, "recycled": True}

        self.waste.append(self.stock.pop())
        self.move_count += 1
        self._draws_since_progress += 1
        return {"ok": True}

    def _waste_to_tableau(self, dest_idx) -> dict:
        if not self._valid_tableau_index(dest_idx):
            return {"ok": False, "error": "Invalid tableau index."}
        if not self.waste:
            return {"ok": False, "error": "Waste is empty."}
        card = self.waste[-1]
        if not self._can_stack_on_tableau(card, dest_idx):
            return {"ok": False, "error": "Card does not stack on that tableau pile."}
        self.waste.pop()
        self.tableau[dest_idx].append({"card": card, "face_up": True})
        self._after_progress()
        return {"ok": True}

    def _waste_to_foundation(self) -> dict:
        if not self.waste:
            return {"ok": False, "error": "Waste is empty."}
        card = self.waste[-1]
        if not self._can_place_on_foundation(card):
            return {"ok": False, "error": "Card cannot go to its foundation yet."}
        self.waste.pop()
        self.foundations[card["suit"]].append(card)
        self._after_progress()
        return {"ok": True}

    def _tableau_to_tableau(self, src_idx, dst_idx, count) -> dict:
        if not self._valid_tableau_index(src_idx) or not self._valid_tableau_index(dst_idx):
            return {"ok": False, "error": "Invalid tableau index."}
        if src_idx == dst_idx:
            return {"ok": False, "error": "Source and destination are the same."}
        if not isinstance(count, int) or count < 1:
            return {"ok": False, "error": "Invalid run length."}

        src = self.tableau[src_idx]
        run = self._face_up_run(src_idx)
        if count > len(run):
            return {"ok": False, "error": "Not enough face-up cards to move."}

        moving_slots = run[-count:]              # top `count` face-up cards
        moving_cards = [s["card"] for s in moving_slots]
        if not self._is_valid_run(moving_cards):
            return {"ok": False, "error": "Selected cards are not a valid run."}
        if not self._can_stack_on_tableau(moving_cards[0], dst_idx):
            return {"ok": False, "error": "Run does not stack on that tableau pile."}

        # Detach and move.
        del src[len(src) - count:]
        for card in moving_cards:
            self.tableau[dst_idx].append({"card": card, "face_up": True})
        self._auto_flip(src_idx)
        self._after_progress()
        return {"ok": True}

    def _tableau_to_foundation(self, src_idx) -> dict:
        if not self._valid_tableau_index(src_idx):
            return {"ok": False, "error": "Invalid tableau index."}
        src = self.tableau[src_idx]
        if not src:
            return {"ok": False, "error": "Tableau pile is empty."}
        top = src[-1]
        if not top["face_up"]:
            return {"ok": False, "error": "Top card is face-down."}
        card = top["card"]
        if not self._can_place_on_foundation(card):
            return {"ok": False, "error": "Card cannot go to its foundation yet."}
        src.pop()
        self.foundations[card["suit"]].append(card)
        self._auto_flip(src_idx)
        self._after_progress()
        return {"ok": True}

    def _foundation_to_tableau(self, suit, dst_idx) -> dict:
        if suit not in self.foundations:
            return {"ok": False, "error": "Invalid foundation suit."}
        if not self._valid_tableau_index(dst_idx):
            return {"ok": False, "error": "Invalid tableau index."}
        f = self.foundations[suit]
        if not f:
            return {"ok": False, "error": "Foundation is empty."}
        card = f[-1]
        if not self._can_stack_on_tableau(card, dst_idx):
            return {"ok": False, "error": "Card does not stack on that tableau pile."}
        f.pop()
        self.tableau[dst_idx].append({"card": card, "face_up": True})
        self._after_progress()
        return {"ok": True}

    # ── stuck detection ──────────────────────────────────────────────────--
    def _has_legal_non_draw_move(self) -> bool:
        """True if any board-changing (non-draw) move is currently legal."""
        # waste -> foundation / tableau
        if self.waste:
            card = self.waste[-1]
            if self._can_place_on_foundation(card):
                return True
            for t in range(NUM_TABLEAU):
                if self._can_stack_on_tableau(card, t):
                    return True

        # tableau -> foundation
        for t in range(NUM_TABLEAU):
            pile = self.tableau[t]
            if pile and pile[-1]["face_up"] and self._can_place_on_foundation(pile[-1]["card"]):
                return True

        # tableau -> tableau: consider moving any valid sub-run (top n cards).
        for src in range(NUM_TABLEAU):
            run = self._face_up_run(src)
            if not run:
                continue
            pile = self.tableau[src]
            has_face_down = len(pile) > len(run)  # a hidden card underneath
            for n in range(1, len(run) + 1):
                sub = [s["card"] for s in run[-n:]]
                # Moving the entire run onto an empty column is pointless unless
                # it exposes a face-down card (just shuffling a K-stack around).
                whole_run = n == len(run)
                for dst in range(NUM_TABLEAU):
                    if src == dst:
                        continue
                    if not self._can_stack_on_tableau(sub[0], dst):
                        continue
                    if whole_run and not self.tableau[dst] and not has_face_down:
                        continue  # would just move a K-run between empty columns
                    return True

        return False

    def is_stuck(self) -> bool:
        """Best-effort: is the deal dead?

        Heuristic: there is **no** legal non-draw move available right now, AND
        the player has drawn through at least a full stock cycle (``stock`` +
        ``waste`` cards' worth of draws) without making any board-changing move.
        A full cycle without progress means cycling the stock exposes nothing
        new and playable, so the board is treated as stuck. This is a heuristic,
        not a solver — it can be conservative (rarely flags a winnable board).
        """
        if self.won:
            return False
        if self._has_legal_non_draw_move():
            return False
        cycle_len = len(self.stock) + len(self.waste)
        if cycle_len == 0:
            # No stock/waste left and no non-draw move: definitively stuck.
            return True
        return self._draws_since_progress >= cycle_len

    # ── serialization ────────────────────────────────────────────────────--
    def state(self) -> dict:
        """Serialize only what the client renders. Stock contents are hidden."""
        tableau = []
        for pile in self.tableau:
            face_down = sum(1 for s in pile if not s["face_up"])
            face_up = [s["card"] for s in pile if s["face_up"]]
            tableau.append({"face_down": face_down, "face_up": face_up})

        return {
            "tableau": tableau,
            "waste_top": self.waste[-1] if self.waste else None,
            "waste_count": len(self.waste),
            "stock_count": len(self.stock),
            "foundations": {
                s: (self.foundations[s][-1] if self.foundations[s] else None)
                for s in SUITS
            },
            "foundation_counts": {s: len(self.foundations[s]) for s in SUITS},
            "move_count": self.move_count,
            "recycle_count": self.recycle_count,
            "won": self.won,
        }
