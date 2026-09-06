"""Casino War for the Discord Activity. Pure logic.

One card each vs the dealer; higher rank wins even money, tie pushes (casual).
"""

from __future__ import annotations

import random

RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
SUITS = ["♠", "♥", "♦", "♣"]
RANK_VAL = {r: i + 2 for i, r in enumerate(RANKS)}


def play(bet: int, rng: random.Random | None = None) -> dict:
    r = rng or random
    deck = [{"rank": rk, "suit": s} for s in SUITS for rk in RANKS]
    r.shuffle(deck)
    player, dealer = deck.pop(), deck.pop()
    pv, dv = RANK_VAL[player["rank"]], RANK_VAL[dealer["rank"]]
    if pv > dv:
        outcome, net = "win", bet
    elif pv < dv:
        outcome, net = "loss", -bet
    else:
        outcome, net = "push", 0
    return {"player": player, "dealer": dealer, "outcome": outcome, "net": net}
