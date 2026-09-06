"""Single-player High-Low for the Discord Activity. Pure logic.

A base card is dealt; the player guesses whether the next card is higher or
lower. Even money; equal ranks push. (Casual rules — no odds-weighted payout.)
"""

from __future__ import annotations

import random

RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
SUITS = ["♠", "♥", "♦", "♣"]
RANK_VAL = {r: i + 2 for i, r in enumerate(RANKS)}


class HighLowGame:
    def __init__(self, bet: int, rng: random.Random | None = None):
        self.bet = int(bet)
        self.resolved = False
        self.result: dict | None = None
        r = rng or random
        self.deck = [{"rank": rk, "suit": s} for s in SUITS for rk in RANKS]
        r.shuffle(self.deck)
        self.base = self.deck.pop()

    def guess(self, direction: str) -> dict:
        if self.resolved:
            return {"ok": False, "error": "Already resolved."}
        if direction not in ("higher", "lower"):
            return {"ok": False, "error": "direction must be 'higher' or 'lower'."}
        nxt = self.deck.pop()
        bv = RANK_VAL[self.base["rank"]]
        nv = RANK_VAL[nxt["rank"]]
        if nv == bv:
            outcome, net = "push", 0
        elif (direction == "higher" and nv > bv) or (direction == "lower" and nv < bv):
            outcome, net = "win", self.bet
        else:
            outcome, net = "loss", -self.bet
        self.resolved = True
        self.result = {"outcome": outcome, "net": net, "direction": direction, "next": nxt, "base": self.base}
        return {"ok": True}

    def state(self) -> dict:
        st = {"bet": self.bet, "resolved": self.resolved, "base": self.base}
        if self.resolved:
            st["result"] = self.result
        return st
