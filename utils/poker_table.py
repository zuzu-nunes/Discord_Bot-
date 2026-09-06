"""Server-authoritative Texas Hold'em table for the Discord Activity.

Pure game-logic (no networking) so it can be unit-tested directly; the WebSocket
plumbing lives in cogs/activity_api.py. Hand evaluation uses ``treys`` (the same
library the prefix-command poker cog uses).

Chips are table-internal. Real "Bot Bucks" move only at buy-in (join) and
cash-out (leave), settled by the cog via ServerLeaderboard — this module never
touches balances.

v1 limitations (documented intentionally): a single main pot only — multi-way
all-ins for differing amounts are not split into side pots, so a short all-in
player can win the whole pot. Fine for a small friendly table; revisit later.
"""

from __future__ import annotations

from treys import Card, Deck, Evaluator

SMALL_BLIND = 10
BIG_BLIND = 20

PHASE_WAITING = "waiting"
PHASE_PREFLOP = "preflop"
PHASE_FLOP = "flop"
PHASE_TURN = "turn"
PHASE_RIVER = "river"
PHASE_SHOWDOWN = "showdown"

_NEXT_PHASE = {
    PHASE_PREFLOP: PHASE_FLOP,
    PHASE_FLOP: PHASE_TURN,
    PHASE_TURN: PHASE_RIVER,
    PHASE_RIVER: PHASE_SHOWDOWN,
}


def card_str(c: int) -> str:
    """treys int -> short string like 'Ah'. (Tolerates the test stub.)"""
    try:
        return Card.int_to_str(c)
    except Exception:
        return "??"


class PokerTable:
    def __init__(self, small_blind: int = SMALL_BLIND, big_blind: int = BIG_BLIND):
        self.sb = small_blind
        self.bb = big_blind
        self.players: list[dict] = []  # seats, in table order
        self.evaluator = Evaluator()
        self.phase = PHASE_WAITING
        self.dealer = -1
        self.hand_no = 0
        self.last_result: dict | None = None
        self._reset_hand_state()

    # ── seating ─────────────────────────────────────────────────────────
    def _reset_hand_state(self):
        self.board: list[int] = []
        self.pot = 0
        self.current_bet = 0
        self.min_raise = self.bb
        self.to_act: str | None = None
        self.deck: Deck | None = None

    def seat(self, pid: str, name: str, uid: int, stack: int) -> None:
        self.players.append({
            "pid": pid, "name": name, "uid": uid, "stack": int(stack),
            "hole": [], "bet": 0, "folded": False, "all_in": False,
            "acted": False, "in_hand": False,
        })

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.players if p["pid"] == pid), None)

    def unseat(self, pid: str) -> dict | None:
        """Remove a seat (e.g. on disconnect). Folds them from any live hand."""
        seat = self.get(pid)
        if not seat:
            return None
        seat["folded"] = True
        was_to_act = self.to_act == pid
        self.players.remove(seat)
        if self.phase != PHASE_WAITING:
            # If their departure ends the hand or it was their turn, resolve.
            if len(self._contesting()) <= 1:
                self._finish_by_folds()
            elif was_to_act:
                self._advance_action(from_removed=True)
        return seat

    # ── helpers ─────────────────────────────────────────────────────────
    def _in_hand(self) -> list[dict]:
        return [p for p in self.players if p["in_hand"]]

    def _contesting(self) -> list[dict]:
        """Players still able to win (in hand, not folded)."""
        return [p for p in self.players if p["in_hand"] and not p["folded"]]

    def _can_act(self, p: dict) -> bool:
        return p["in_hand"] and not p["folded"] and not p["all_in"]

    def _order_from(self, start_idx: int) -> list[dict]:
        n = len(self.players)
        return [self.players[(start_idx + i) % n] for i in range(n)]

    def can_start(self) -> bool:
        return self.phase in (PHASE_WAITING, PHASE_SHOWDOWN) and \
            len([p for p in self.players if p["stack"] > 0]) >= 2

    # ── hand lifecycle ───────────────────────────────────────────────────
    def start_hand(self) -> bool:
        if not self.can_start():
            return False
        self.hand_no += 1
        self.phase = PHASE_PREFLOP
        self.last_result = None
        self._reset_hand_state()
        self.deck = Deck()

        eligible = [p for p in self.players if p["stack"] > 0]
        for p in self.players:
            p["hole"] = []
            p["bet"] = 0
            p["folded"] = False
            p["all_in"] = False
            p["acted"] = False
            p["in_hand"] = p["stack"] > 0

        # Move the dealer button to the next eligible seat.
        self.dealer = self._next_eligible_index((self.dealer + 1) % len(self.players))
        order = [i for i in range(len(self.players))]
        # Determine blind seats (heads-up: dealer is SB).
        in_hand_idx = [i for i in order if self.players[i]["in_hand"]]
        d_pos = in_hand_idx.index(self.dealer)
        if len(in_hand_idx) == 2:
            sb_idx = self.dealer
            bb_idx = in_hand_idx[(d_pos + 1) % 2]
            first = sb_idx  # dealer/SB acts first preflop heads-up
        else:
            sb_idx = in_hand_idx[(d_pos + 1) % len(in_hand_idx)]
            bb_idx = in_hand_idx[(d_pos + 2) % len(in_hand_idx)]
            first = in_hand_idx[(d_pos + 3) % len(in_hand_idx)]

        self._post_blind(self.players[sb_idx], self.sb)
        self._post_blind(self.players[bb_idx], self.bb)
        self.current_bet = self.bb
        self.min_raise = self.bb

        # Deal two hole cards each.
        for p in self.players:
            if p["in_hand"]:
                p["hole"] = self._draw(2)

        self.to_act = self.players[first]["pid"]
        return True

    def _next_eligible_index(self, start: int) -> int:
        n = len(self.players)
        for i in range(n):
            idx = (start + i) % n
            if self.players[idx]["stack"] > 0:
                return idx
        return start

    def _draw(self, n: int) -> list[int]:
        """Draw n cards, always as a list (treys returns a scalar for n==1)."""
        cards = self.deck.draw(n)
        return cards if isinstance(cards, list) else [cards]

    def _post_blind(self, p: dict, amount: int) -> None:
        amt = min(amount, p["stack"])
        p["stack"] -= amt
        p["bet"] += amt
        self.pot += amt
        if p["stack"] == 0:
            p["all_in"] = True

    # ── actions ───────────────────────────────────────────────────────────
    def act(self, pid: str, action: str, amount: int = 0) -> dict:
        """Apply a betting action. Returns {ok, error?}."""
        if self.phase in (PHASE_WAITING, PHASE_SHOWDOWN):
            return {"ok": False, "error": "No hand in progress."}
        if self.to_act != pid:
            return {"ok": False, "error": "Not your turn."}
        p = self.get(pid)
        if not p or not self._can_act(p):
            return {"ok": False, "error": "You cannot act."}

        to_call = self.current_bet - p["bet"]

        if action == "fold":
            p["folded"] = True
            p["acted"] = True
        elif action == "check":
            if to_call > 0:
                return {"ok": False, "error": "Cannot check facing a bet."}
            p["acted"] = True
        elif action == "call":
            pay = min(to_call, p["stack"])
            self._put_in(p, pay)
            p["acted"] = True
        elif action == "raise":
            # `amount` is the total this-street bet the player wants to make.
            total = int(amount)
            if total <= self.current_bet:
                return {"ok": False, "error": "Raise must exceed the current bet."}
            need = total - p["bet"]
            if need > p["stack"]:
                return {"ok": False, "error": "Not enough chips."}
            raise_by = total - self.current_bet
            # A full raise is >= the current min raise; an all-in for less is
            # allowed but is an INCOMPLETE raise.
            is_full_raise = raise_by >= self.min_raise
            if not is_full_raise and need < p["stack"]:
                return {"ok": False, "error": f"Min raise is {self.min_raise}."}
            self._put_in(p, need)
            self.current_bet = p["bet"]
            if is_full_raise:
                self.min_raise = raise_by
                # Only a full raise re-opens action for everyone else. An
                # incomplete all-in does NOT — players who already acted just
                # owe the call (enforced by `bet < current_bet` in
                # _needs_to_act), they don't get a fresh re-raise.
                for o in self.players:
                    if o is not p and self._can_act(o):
                        o["acted"] = False
            p["acted"] = True
        else:
            return {"ok": False, "error": "Unknown action."}

        # Resolve end-of-hand by folds.
        if len(self._contesting()) <= 1:
            self._finish_by_folds()
            return {"ok": True}

        self._advance_action()
        return {"ok": True}

    def _put_in(self, p: dict, amt: int) -> None:
        amt = max(0, min(amt, p["stack"]))
        p["stack"] -= amt
        p["bet"] += amt
        self.pot += amt
        if p["stack"] == 0:
            p["all_in"] = True

    def _needs_to_act(self, p: dict) -> bool:
        return self._can_act(p) and (not p["acted"] or p["bet"] < self.current_bet)

    def _advance_action(self, from_removed: bool = False) -> None:
        # If nobody still needs to act, the betting round is complete.
        if not any(self._needs_to_act(p) for p in self.players):
            self._end_betting_round()
            return
        # Find the next seat (after the current actor) that needs to act.
        if self.to_act is None or self.get(self.to_act) is None:
            start = 0
        else:
            start = (self.players.index(self.get(self.to_act)) + 1) % len(self.players)
        for p in self._order_from(start):
            if self._needs_to_act(p):
                self.to_act = p["pid"]
                return
        self._end_betting_round()

    def _end_betting_round(self) -> None:
        # Reset per-street betting; chips already live in the pot.
        for p in self.players:
            p["bet"] = 0
            if not p["all_in"]:
                p["acted"] = False
        self.current_bet = 0
        self.min_raise = self.bb

        nxt = _NEXT_PHASE.get(self.phase, PHASE_SHOWDOWN)
        if nxt == PHASE_SHOWDOWN or len([p for p in self._contesting() if not p["all_in"]]) <= 1:
            # Deal remaining board then go to showdown if betting can't continue.
            self._deal_to_river_if_needed()
            self._showdown()
            return
        self.phase = nxt
        if nxt == PHASE_FLOP:
            self.board += self._draw(3)
        elif nxt in (PHASE_TURN, PHASE_RIVER):
            self.board += self._draw(1)
        # First to act post-flop: first contesting seat left of the dealer.
        self._set_first_to_act_postflop()

    def _deal_to_river_if_needed(self) -> None:
        # When everyone is all-in, run the board out to 5 cards.
        while len(self.board) < 5 and self.deck is not None:
            need = 3 if not self.board else 1
            self.board += self._draw(need)

    def _set_first_to_act_postflop(self) -> None:
        start = (self.dealer + 1) % len(self.players)
        for p in self._order_from(start):
            if self._can_act(p):
                self.to_act = p["pid"]
                return
        self.to_act = None

    def _finish_by_folds(self) -> None:
        winners = self._contesting()
        if winners:
            winners[0]["stack"] += self.pot
            self.last_result = {
                "type": "folds",
                "winners": [{"pid": winners[0]["pid"], "name": winners[0]["name"], "amount": self.pot}],
                "board": [card_str(c) for c in self.board],
                "shown": {},
            }
        self._end_hand()

    def _showdown(self) -> None:
        contenders = self._contesting()
        scored = []
        shown = {}
        for p in contenders:
            score = self.evaluator.evaluate(self.board, p["hole"])
            scored.append((score, p))
            shown[p["pid"]] = [card_str(c) for c in p["hole"]]
        best = min(s for s, _ in scored)
        winners = [p for s, p in scored if s == best]
        share = self.pot // len(winners)
        remainder = self.pot - share * len(winners)
        for i, p in enumerate(winners):
            p["stack"] += share + (remainder if i == 0 else 0)
        self.last_result = {
            "type": "showdown",
            "winners": [{"pid": p["pid"], "name": p["name"], "amount": share} for p in winners],
            "board": [card_str(c) for c in self.board],
            "shown": shown,
        }
        self._end_hand()

    def _end_hand(self) -> None:
        self.phase = PHASE_SHOWDOWN
        self.pot = 0
        self.current_bet = 0
        self.to_act = None
        for p in self.players:
            p["in_hand"] = False

    # ── serialization ─────────────────────────────────────────────────────
    def public_state(self) -> dict:
        return {
            "phase": self.phase,
            "pot": self.pot,
            "board": [card_str(c) for c in self.board],
            "current_bet": self.current_bet,
            "to_act": self.to_act,
            "dealer": self.players[self.dealer]["pid"] if 0 <= self.dealer < len(self.players) else None,
            "hand_no": self.hand_no,
            "players": [
                {
                    "pid": p["pid"], "name": p["name"], "stack": p["stack"],
                    "bet": p["bet"], "folded": p["folded"], "all_in": p["all_in"],
                    "in_hand": p["in_hand"],
                }
                for p in self.players
            ],
            "result": self.last_result,
        }

    def state_for(self, pid: str) -> dict:
        """Public state plus this player's private hole cards + legal actions."""
        st = self.public_state()
        me = self.get(pid)
        st["you"] = pid
        st["your_hole"] = [card_str(c) for c in me["hole"]] if me and me["in_hand"] else []
        if me and self.to_act == pid and self._can_act(me):
            to_call = self.current_bet - me["bet"]
            st["your_actions"] = {
                "to_call": to_call,
                "can_check": to_call == 0,
                "min_raise_to": self.current_bet + self.min_raise,
                "max_raise_to": me["bet"] + me["stack"],
                "stack": me["stack"],
            }
        else:
            st["your_actions"] = None
        return st
